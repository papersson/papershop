# film-raster, the native driver frames.py pipes SVG frames through: one C file over resvg's C library,
# both from the flake's pinned nixpkgs.
{ stdenv, resvg }:
stdenv.mkDerivation {
  pname = "film-raster";
  version = resvg.version;
  src = ./raster.c;
  dontUnpack = true;
  buildInputs = [ resvg ];
  buildPhase = "$CC -O3 -std=c11 -o film-raster $src -lresvg";
  installPhase = "install -Dm755 film-raster $out/bin/film-raster";
}
