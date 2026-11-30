// film-raster: SVG frames in, pixels out, for frames.py.
//
//   film-raster FONTDIR [--rgba]
//
// stdin: frames, each a 4-byte little-endian length and that many bytes of an SVG document of
// 1920x1080. stdout: each frame as yuv420p (BT.709, limited range), or as RGBA with --rgba. One
// thread: frames.py runs one driver per segment, so parallelism lives in the process pool.
#define _GNU_SOURCE
#include <dirent.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <resvg.h>

enum { W = 1920, H = 1080 };

static void die(const char *what, const char *detail) {
    fprintf(stderr, "film-raster: %s%s\n", what, detail);
    exit(1);
}

// Every font file in the folder, read into memory once at start. Handing resvg the path instead makes
// it map and parse the file again for every text run: 50 % slower in all.
static resvg_options *options(const char *dir) {
    resvg_options *opt = resvg_options_create();
    resvg_options_set_font_family(opt, "Geist");
    resvg_options_set_monospace_family(opt, "Geist Mono");
    DIR *d = opendir(dir);
    if (!d) die("no font folder at ", dir);
    int n = 0;
    char path[4096];
    for (struct dirent *e; (e = readdir(d));) {
        size_t len = strlen(e->d_name);
        if (len < 5 || (strcmp(e->d_name + len - 4, ".otf") && strcmp(e->d_name + len - 4, ".ttf"))) continue;
        snprintf(path, sizeof path, "%s/%s", dir, e->d_name);
        FILE *f = fopen(path, "rb");
        if (!f || fseek(f, 0, SEEK_END)) die("cannot read font ", path);
        long size = ftell(f);
        char *data = malloc(size);  // kept for the life of the process
        rewind(f);
        if (fread(data, 1, size, f) != (size_t)size) die("cannot read font ", path);
        fclose(f);
        resvg_options_load_font_data(opt, data, size);
        n++;
    }
    closedir(d);
    if (!n) die("no .otf or .ttf fonts in ", dir);
    return opt;
}

// Opaque RGBA to yuv420p, BT.709 limited range; chroma is the mean of each 2x2 block. Coefficients in
// 8-bit fixed point keep the sums in 16-bit lanes, which the compiler vectorises (16-bit coefficients
// cost 3 ms more a frame); each chroma row sums to zero, so greys stay exactly neutral.
static inline uint8_t luma(const uint8_t *p) {
    return (uint8_t)((47 * p[0] + 157 * p[1] + 16 * p[2] + (16 << 8) + 128) >> 8);
}
static void to_yuv(const uint8_t *restrict px, uint8_t *restrict out) {
    uint8_t *Y = out, *U = out + W * H, *V = U + W * H / 4;
    for (int y = 0; y < H; y += 2) {
        const uint8_t *restrict a = px + (size_t)y * W * 4, *restrict b = a + W * 4;
        uint8_t *restrict ya = Y + (size_t)y * W, *restrict yb = ya + W;
        uint8_t *restrict u = U + (size_t)y / 2 * W / 2, *restrict v = V + (size_t)y / 2 * W / 2;
        for (int x = 0; x < W / 2; x++, a += 8, b += 8) {
            ya[2 * x] = luma(a), ya[2 * x + 1] = luma(a + 4), yb[2 * x] = luma(b), yb[2 * x + 1] = luma(b + 4);
            int r = a[0] + a[4] + b[0] + b[4], g = a[1] + a[5] + b[1] + b[5], bl = a[2] + a[6] + b[2] + b[6];
            u[x] = (uint8_t)((-26 * r - 86 * g + 112 * bl + (128 << 10) + 512) >> 10);
            v[x] = (uint8_t)((112 * r - 102 * g - 10 * bl + (128 << 10) + 512) >> 10);
        }
    }
}

int main(int argc, char **argv) {
    if (argc < 2) die("usage: film-raster FONTDIR [--rgba]", "");
    int rgba = argc > 2 && !strcmp(argv[2], "--rgba");
    resvg_options *opt = options(argv[1]);
#ifdef F_SETPIPE_SZ
    fcntl(1, F_SETPIPE_SZ, 1 << 20);  // a frame is 3 MB; the default 64 KB pipe costs a wakeup per 64 KB
#endif
    size_t size = rgba ? (size_t)W * H * 4 : (size_t)W * H * 3 / 2;
    uint8_t *px = malloc((size_t)W * H * 4), *out = rgba ? px : malloc(size);
    char *svg = NULL, *prev = NULL;
    size_t cap = 0, prev_cap = 0;
    uint32_t n, prev_n = UINT32_MAX;
    while (fread(&n, 4, 1, stdin) == 1) {
        if (n > cap) svg = realloc(svg, cap = n);
        if (fread(svg, 1, n, stdin) != n) die("stdin ended inside a frame", "");
        // A frame that repeats the one before is sent again as it is: same bytes, same pixels.
        if (n != prev_n || memcmp(svg, prev, n)) {
            resvg_render_tree *tree = NULL;
            if (resvg_parse_tree_from_data(svg, n, opt, &tree) != RESVG_OK) die("a frame is not valid SVG", "");
            memset(px, 0, (size_t)W * H * 4);
            resvg_render(tree, resvg_transform_identity(), W, H, (char *)px);
            resvg_tree_destroy(tree);
            if (!rgba) to_yuv(px, out);
            char *t = prev; prev = svg; svg = t;
            size_t c = prev_cap; prev_cap = cap; cap = c;
            prev_n = n;
        }
        if (fwrite(out, 1, size, stdout) != size) die("cannot write to stdout", "");
    }
    return fflush(stdout) ? 1 : 0;
}
