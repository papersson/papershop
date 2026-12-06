"""frames: SVG frames to a chapter's mp4, a still, chapter audio, and the join into one film."""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from film import cast
from film.pictures import frames
from film.pictures.stage import Timeline

for tool in ("film-raster", "ffmpeg", "ffprobe"):
    if not shutil.which(tool):
        pytest.fail(f"{tool} is not on PATH: run the tests inside `nix develop .#visually-explain`", pytrace=False)

LOOK = cast.Look(colours={"paper": "#f6f3ec", "ink": "#1d2433"}, stroke=3.0, seed=1)


def timeline(n: int) -> Timeline:
    return Timeline(seconds=n / frames.FPS, sentences=(), keys=(), look=LOOK, tracks=())


def scene(tl: Timeline, drawings: dict, i: int) -> str:
    """A ball that rolls for a second and rests, under a title and a line of code; most frames after the
    first second repeat the one before."""
    x = 300 + 40 * min(i, 30)
    return ('<svg xmlns="http://www.w3.org/2000/svg" width="1920" height="1080" viewBox="0 0 1920 1080">'
            '<rect width="1920" height="1080" fill="#f6f3ec"/>'
            f'<circle cx="{x}" cy="700" r="90" fill="#e4572e" stroke="#1d2433" stroke-width="6"/>'
            '<text x="120" y="180" font-family="Geist" font-weight="600" font-size="72" fill="#1d2433">'
            'A ball rolls, then rests</text>'
            '<text x="120" y="280" font-family="Geist" font-weight="400" font-size="40" fill="#1d2433">'
            f'frame {i // 45}</text>'
            '<text x="120" y="380" font-family="Geist Mono" font-weight="500" font-size="36" fill="#1d2433">'
            'def roll(ball): return ball.x + 40</text></svg>')


def probe(path) -> dict:
    r = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-show_entries", "packet=pts,dts,flags",
                        "-of", "json", str(path)], capture_output=True, text=True, check=True)
    return json.loads(r.stdout)


def decodes_clean(path) -> bool:
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-f", "null", "-"], capture_output=True, text=True)
    return r.returncode == 0 and not r.stderr.strip()


def test_a_chapter_is_exact_constant_rate_and_the_same_every_time(tmp_path):
    n = 200  # four segments, the last one short
    a, b = tmp_path / "a.mp4", tmp_path / "b.mp4"
    frames.render(timeline(n), {}, a, frame=scene)
    frames.render(timeline(n), {}, b, frame=scene)
    assert hashlib.sha256(a.read_bytes()).hexdigest() == hashlib.sha256(b.read_bytes()).hexdigest()
    assert sorted(p.name for p in tmp_path.iterdir()) == ["a.mp4", "b.mp4"]  # no work left behind
    info = probe(a)
    (v,) = info["streams"]
    assert (v["codec_name"], v["width"], v["height"], v["pix_fmt"]) == ("h264", 1920, 1080, "yuv420p")
    assert (v["r_frame_rate"], v["avg_frame_rate"], int(v["nb_frames"])) == ("30/1", "30/1", n)
    assert (v["color_space"], v["color_primaries"], v["color_transfer"], v["color_range"]) == ("bt709",) * 3 + ("tv",)
    pts = [int(p["pts"]) for p in info["packets"]]
    step = pts[1] - pts[0]
    assert pts[0] == 0 and all(q - p == step for p, q in zip(pts, pts[1:]))
    assert decodes_clean(a)


def test_the_driver_keeps_bt709_limited_range_and_repeats_a_frame_as_it_was():
    def solid(colour):
        b = (f'<svg xmlns="http://www.w3.org/2000/svg" width="1920" height="1080">'
             f'<rect width="1920" height="1080" fill="{colour}"/></svg>').encode()
        return len(b).to_bytes(4, "little") + b
    out = subprocess.run(["film-raster", str(frames.FONTS)], input=solid("#ffffff") + solid("#000000") * 2,
                         capture_output=True, check=True).stdout
    size = 1920 * 1080 * 3 // 2
    assert len(out) == 3 * size
    white, black, again = (np.frombuffer(out[k * size:(k + 1) * size], np.uint8) for k in range(3))
    assert set(white[:1920 * 1080]) == {235} and set(white[1920 * 1080:]) == {128}
    assert set(black[:1920 * 1080]) == {16} and set(black[1920 * 1080:]) == {128}
    assert np.array_equal(black, again)


def test_a_still_draws_both_typefaces(tmp_path):
    out = tmp_path / "still.png"
    frames.still(timeline(60), {}, 1.0, out, frame=scene)
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(out), "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                         capture_output=True, check=True).stdout
    img = np.frombuffer(raw, np.uint8).reshape(1080, 1920)
    for top, bottom in ((110, 200), (240, 295), (340, 395)):  # title, label, code
        assert (img[top:bottom, 120:900] < 100).mean() > 0.02, f"no text drawn between y={top} and {bottom}"


def test_the_film_joins_every_chapter_on_its_own_sample(tmp_path):
    rng = np.random.default_rng(7)
    lengths = [frames.ALIGN * 2, 50]  # every chapter but the last a whole number of ALIGN frames
    ideal = []
    chapters, audio = [], []
    for k, n in enumerate(lengths):
        frames.render(timeline(n), {}, tmp_path / f"ch{k}.mp4", frame=scene)
        samples = np.zeros(n * frames.SAMPLES_PER_FRAME, np.float32)
        for at in (0.3, 0.9, 1.4)[: 2 + (k == 0)]:  # bursts of noise, like keys
            i = int(at * frames.SR)
            samples[i:i + 240] = rng.uniform(-0.5, 0.5, 240)
        frames.encode_audio(samples, tmp_path / f"ch{k}.m4a")
        chapters.append(tmp_path / f"ch{k}.mp4")
        audio.append(tmp_path / f"ch{k}.m4a")
        ideal.append(samples)
    film = tmp_path / "film.mp4"
    frames.join(chapters, audio, film)
    info = probe(film)
    assert sorted(s["codec_type"] for s in info["streams"]) == ["audio", "video"]
    v = next(s for s in info["streams"] if s["codec_type"] == "video")
    assert int(v["nb_frames"]) == sum(lengths) and v["avg_frame_rate"] == "30/1"
    assert decodes_clean(film)
    heard = np.frombuffer(subprocess.run(["ffmpeg", "-v", "error", "-i", str(film), "-map", "0:a", "-f", "f32le",
                                          "-ac", "1", "-ar", str(frames.SR), "-"],
                                         capture_output=True, check=True).stdout, np.float32)
    ideal = np.concatenate(ideal)
    assert abs(len(heard) - len(ideal)) < frames.AAC
    start = 0
    for n in lengths:  # each chapter's sound lines up with the ideal track at lag 0 (3 ms: a tenth of a frame)
        end = start + n * frames.SAMPLES_PER_FRAME
        want = ideal[start:end]
        lags = range(-200, 201)
        score = [np.dot(want, heard[start + lag:end + lag]) if start + lag >= 0 and end + lag <= len(heard) else 0
                 for lag in lags]
        assert abs(lags[int(np.argmax(score))]) <= 0.003 * frames.SR
        start = end


def test_a_chapter_that_would_shift_the_sound_is_refused(tmp_path):
    for k, n in enumerate([40, 40]):
        frames.render(timeline(n), {}, tmp_path / f"ch{k}.mp4", frame=scene)
        frames.encode_audio(np.zeros(n * frames.SAMPLES_PER_FRAME, np.float32), tmp_path / f"ch{k}.m4a")
    with pytest.raises(ValueError, match="multiple of 32 frames"):
        frames.join([tmp_path / "ch0.mp4", tmp_path / "ch1.mp4"], [tmp_path / "ch0.m4a", tmp_path / "ch1.m4a"],
                    tmp_path / "film.mp4")


def test_a_folder_with_an_apostrophe_and_a_bar_renders_and_joins(tmp_path):
    folder = tmp_path / "Patrik's | films"
    folder.mkdir()
    n = frames.ALIGN * 3  # two segments, so the segments' join reads more than one path
    frames.render(timeline(n), {}, folder / "ch.mp4", frame=scene)
    frames.encode_audio(np.zeros(n * frames.SAMPLES_PER_FRAME, np.float32), folder / "ch.m4a")
    frames.join([folder / "ch.mp4"], [folder / "ch.m4a"], folder / "film.mp4")
    assert int(probe(folder / "film.mp4")["streams"][0]["nb_frames"]) == n


def broken(tl, drawings, i):
    return scene(tl, drawings, i) if i < 70 else "<svg"  # the second segment fails


def test_a_failed_render_leaves_nothing_behind(tmp_path):
    with pytest.raises(RuntimeError, match="not valid SVG"):
        frames.render(timeline(150), {}, tmp_path / "ch.mp4", frame=broken)
    with pytest.raises(RuntimeError, match="not valid SVG"):
        frames.still(timeline(150), {}, 3.0, tmp_path / "still.png", frame=broken)
    frames.render(timeline(40), {}, tmp_path / "ok.mp4", frame=scene)
    frames.encode_audio(np.zeros(40, np.float32), tmp_path / "ok.m4a")
    with pytest.raises(ValueError, match="holds"):  # too little sound for the picture
        frames.join([tmp_path / "ok.mp4"], [tmp_path / "ok.m4a"], tmp_path / "film.mp4")
    assert sorted(p.name for p in tmp_path.iterdir()) == ["ok.m4a", "ok.mp4"]


def _render_in_child(target, args, seconds):
    """Run target in a forked process; its exit code, or None if it was still running after `seconds`."""
    import multiprocessing as mp
    p = mp.get_context("fork").Process(target=target, args=args)
    p.start()
    p.join(seconds)
    if p.is_alive():
        p.kill()
        p.join()
        return None
    return p.exitcode


def killer(tl, drawings, i):
    import os
    import signal
    if i == 70:
        os.kill(os.getpid(), signal.SIGKILL)  # as the kernel's OOM killer would
    return scene(tl, drawings, i)


def test_a_killed_worker_fails_the_render_instead_of_hanging(tmp_path):
    out = tmp_path / "ch.mp4"
    code = _render_in_child(frames.render, (timeline(150), {}, out, killer), 60)
    assert code is not None, "the render was still waiting a minute after its worker died"
    assert code != 0 and not out.exists()


def test_two_renders_to_one_file_publish_one_whole_render(tmp_path):
    import threading
    a, b = timeline(150), timeline(151)
    frames.render(a, {}, tmp_path / "a.mp4", frame=scene)
    frames.render(b, {}, tmp_path / "b.mp4", frame=scene)
    whole = {(tmp_path / x).read_bytes() for x in ("a.mp4", "b.mp4")}
    out, errors = tmp_path / "out" / "ch.mp4", []
    out.parent.mkdir()

    def go(tl):
        try:
            frames.render(tl, {}, out, frame=scene)
        except Exception as e:  # noqa: BLE001 - the test reports it below
            errors.append(e)
    threads = [threading.Thread(target=go, args=(tl,)) for tl in (a, b)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors
    assert out.read_bytes() in whole
    assert [p.name for p in out.parent.iterdir()] == ["ch.mp4"]


def _children() -> list[str]:
    import os
    pid = os.getpid()
    found = []
    for tid in os.listdir(f"/proc/{pid}/task"):
        with open(f"/proc/{pid}/task/{tid}/children") as f:
            found += f.read().split()
    return found


def test_a_raster_failure_reaps_both_children(tmp_path):
    with pytest.raises(RuntimeError, match="not valid SVG"):
        frames.still(timeline(30), {}, 0.0, tmp_path / "still.png", frame=lambda tl, d, i: "<svg")
    assert _children() == []

    def svgs():  # a stage that fails on its second frame, with both children running
        yield scene(timeline(30), {}, 0)
        raise KeyError("a frame its stage cannot draw")
    with pytest.raises(KeyError):
        frames._draw(svgs(), [], [*frames.RAW, "-pix_fmt", "yuv420p", "-i", "-", "-f", "null", "-"])
    assert _children() == []


def test_audio_cuts_respect_silence_grid_and_key_clicks():
    """Step 4: cuts sit on the 1,024-sample grid in inter-sentence silence and stay >= 1,024 samples from key clicks."""
    sentences = ((0.5, 2.0), (2.6, 4.1), (4.7, 6.2))
    n_samples = 224 * frames.SAMPLES_PER_FRAME  # 224 = 7 * ALIGN -> exact multiple of 1024
    cuts = frames.audio_cuts(sentences, (), n_samples)
    assert len(cuts) == 3
    for a, b in cuts[:-1]:
        assert b % frames.AAC == 0
    for (_, s_end), (s_start, _), (_, cut) in zip(sentences, sentences[1:], cuts[:-1]):
        assert round(s_end * frames.SR) + frames.AAC <= cut <= round(s_start * frames.SR) - frames.AAC

    # Place a key click squarely on the first gap's midpoint: cut must move clear of [k_start, k_end) +/- AAC
    mid1 = (sentences[0][1] + sentences[1][0]) / 2.0
    cuts_k = frames.audio_cuts(sentences, (mid1,), n_samples)
    k_start = round(mid1 * frames.SR)
    k_end = k_start + frames.KEY_SAMPLES
    for _, cut in cuts_k[:-1]:
        assert cut % frames.AAC == 0
        assert cut <= k_start - frames.AAC or cut >= k_end + frames.AAC

    # Fill the entire first gap with dense key clicks so no safe cut exists in gap 1 -> only gap 2 is cut
    dense_keys = tuple(sentences[0][1] + 0.05 * i for i in range(13))
    cuts_dense = frames.audio_cuts(sentences, dense_keys, n_samples)
    assert len(cuts_dense) == 2


def test_parallel_adts_encode_is_deterministic_click_free_and_joins_directly(tmp_path):
    """Step 4: parallel silence-cut ADTS encode produces deterministic click-free sound that joins without _adts."""
    rng = np.random.default_rng(123)
    n_frames = frames.ALIGN * 6  # 192 frames = 6.4 s = 153,600 samples = 150 AAC packets
    n_samples = n_frames * frames.SAMPLES_PER_FRAME
    samples = np.zeros(n_samples, np.float32)
    sentences = ((0.3, 1.5), (2.2, 3.6), (4.4, 5.8))
    for a, b in sentences:
        i0, i1 = round(a * frames.SR), round(b * frames.SR)
        t = np.arange(i1 - i0) / frames.SR
        samples[i0:i1] = (0.25 * np.sin(2 * np.pi * 220 * t) + 0.05 * rng.standard_normal(i1 - i0)).astype(np.float32)
    cuts = frames.audio_cuts(sentences, (), n_samples)
    assert len(cuts) == 3

    aac1, aac2 = tmp_path / "s1.aac", tmp_path / "s2.aac"
    frames.encode_audio(samples, aac1, cuts=cuts)
    frames.encode_audio(samples, aac2, cuts=cuts)
    assert aac1.read_bytes() == aac2.read_bytes()
    assert len(frames._parse_adts(aac1.read_bytes())) == n_samples // frames.AAC

    pic = tmp_path / "pic.mp4"
    frames.render(timeline(n_frames), {}, pic, frame=scene)
    out_adts = tmp_path / "out_adts.mp4"
    frames.join([pic], [aac1], out_adts, frame_counts=[n_frames])
    assert decodes_clean(out_adts)

    # Compare decoded PCM around interior cuts against a single-chunk reference m4a: 0 clicks
    ref_m4a = tmp_path / "ref.m4a"
    frames.encode_audio(samples, ref_m4a)
    out_ref = tmp_path / "out_ref.mp4"
    frames.join([pic], [ref_m4a], out_ref)

    def decode(path):
        raw = subprocess.run(
            ["ffmpeg", "-v", "error", "-i", str(path), "-map", "0:a", "-f", "f32le", "-ar", str(frames.SR), "-ac", "1", "-"],
            capture_output=True, check=True,
        ).stdout
        return np.frombuffer(raw, "<f4")

    pcm_adts, pcm_ref = decode(out_adts), decode(out_ref)
    assert len(pcm_adts) == len(pcm_ref)
    for _, cut in cuts[:-1]:
        lo, hi = max(0, cut - frames.AAC), min(len(pcm_adts), cut + frames.AAC)
        assert float(np.abs(pcm_adts[lo:hi] - pcm_ref[lo:hi]).max()) < 1e-3


def test_piece_ranges_cut_at_sentence_starts_and_at_most_60_frames():
    """Piece boundaries sit only at sentence starts (plus lead-in and ALIGN padding tail) and every
    60 frames counted from each sentence's start — no speech/pause cuts and no single-frame splits."""
    # lead [0, 18); s0 [18, 113) -> [18, 78), [78, 113); s1 [113, 158) -> [113, 158);
    # s2 [158, 278) (218 + 2.0*30) -> [158, 218), [218, 278); tail [278, 288)
    sents = ((18 / 30, 96 / 30), (113 / 30, 141 / 30), (158 / 30, 218 / 30))
    tl = Timeline(seconds=288 / frames.FPS, sentences=sents, keys=(), look=LOOK, tracks=())
    body, tail = frames.piece_ranges(tl)
    assert body == [
        (0, 18),
        (18, 78), (78, 113),
        (113, 158),
        (158, 218), (218, 278),
    ]
    assert tail == (278, 288)
    all_ranges = [*body, tail]
    assert all(0 < hi - lo <= frames.SEGMENT for lo, hi in all_ranges)
    assert all(a[1] == b[0] for a, b in zip(all_ranges, all_ranges[1:]))
    assert all_ranges[0][0] == 0 and all_ranges[-1][1] == 288
    assert len(all_ranges) <= len(sents) + 288 // 60 + 2

    # Inter-beat pause (75 frames) stays part of s0 and cuts only at 60-frame multiples from s0 start
    tl_beat = Timeline(seconds=192 / frames.FPS, sentences=((18 / 30, 48 / 30), (123 / 30, 130 / 30)),
                       keys=(), look=LOOK, tracks=())
    body_b, tail_b = frames.piece_ranges(tl_beat)
    assert body_b == [(0, 18), (18, 78), (78, 123), (123, 183), (183, 190)]
    assert tail_b == (190, 192)


def test_fixture_chapters_satisfy_keyframe_bound(tmp_path):
    """Brief 19 #1: for every chapter of the three fixtures, keyframes <= sentences + frames // 60 + 2,
    and an encoded chapter's actual ffprobe keyframe count matches its piece count."""
    from pathlib import Path
    from film import folder, make, screens, story, words
    from film.pictures import stage

    fix_root = Path(__file__).parents[1] / "incremental" / "fixtures"
    if not fix_root.is_dir():
        pytest.skip("incremental fixtures not present")

    def fake_speak(text: str) -> words.Spoken:
        ws = story.split_words(text)
        starts = tuple(0.05 + 0.25 * k for k in range(len(ws)))
        ends = tuple(0.05 + 0.25 * k + 0.2 for k in range(len(ws)))
        return words.Spoken(np.zeros(int((0.1 + 0.25 * len(ws)) * words.RATE), np.float32), starts, ends)

    checked = 0
    for fname in ("five-chapter", "five-chapter-screen", "figure"):
        f = folder.Folder(fix_root / fname)
        plan, chs, drawn = make.from_disk(f)
        look = cast.look(plan)
        every = make._every(chs) if plan.screens else None
        for n, (ch, _) in sorted(chs.items()):
            ids = sorted(story.named(ch) & set(plan.cast))
            drawings = {
                i: screens.drawing(plan.screens[i]) if i in plan.screens else f.drawing(drawn[i], plan.cast[i])
                for i in ids
            }
            spoken = [fake_speak(s.text) for s in ch.sentences]
            tl = stage.stage(ch, plan, drawings, spoken, look, *((every,) if every else ()))
            body, tail = frames.piece_ranges(tl)
            n_pieces = len(body) + (1 if tail else 0)
            nf = frames.frame_count(tl)
            limit = len(tl.sentences) + nf // 60 + 2
            assert n_pieces <= limit, f"{fname} ch{n}: {n_pieces} > {limit}"
            checked += 1
    assert checked == 11

    # Also verify actual ffprobe keyframe count on a rendered multi-sentence chapter
    sents = ((18 / 30, 96 / 30), (113 / 30, 141 / 30), (158 / 30, 218 / 30))
    tl = Timeline(seconds=288 / frames.FPS, sentences=sents, keys=(), look=LOOK, tracks=())
    body, tail = frames.piece_ranges(tl)
    n_pieces = len(body) + (1 if tail else 0)
    out = tmp_path / "kf.mp4"
    svg = '<svg xmlns="http://www.w3.org/2000/svg" width="1920" height="1080"><rect width="1920" height="1080" fill="#fff"/></svg>'
    frames.render(tl, {}, out, frame=lambda t, d, i: svg)
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-skip_frame", "nokey",
         "-show_entries", "frame=pts_time", "-of", "csv=p=0", str(out)],
        capture_output=True, text=True, check=True,
    )
    keyframes = len([line for line in r.stdout.splitlines() if line.strip()])
    assert keyframes == n_pieces <= len(sents) + 288 // 60 + 2


def test_render_pieces_reuses_shifted_later_sentences_and_matches_clean_build_byte_for_byte(tmp_path):
    """Shifting sentence 1 by an integer number of frames reuses all of sentence 1 with zero
    re-encoding, and joining incremental pieces is byte-equal to a clean build."""
    env_key = frames.piece_env_key("code_v1", "fonts_v1")
    assert env_key != frames.piece_env_key("code_v2", "fonts_v1")
    assert env_key != frames.piece_env_key("code_v1", "fonts_v2")

    def svg_for(label: str, offset: int) -> str:
        return (
            '<svg xmlns="http://www.w3.org/2000/svg" width="1920" height="1080" viewBox="0 0 1920 1080">'
            '<rect width="1920" height="1080" fill="#f6f3ec"/>'
            f'<circle cx="{200 + 8 * min(offset, 40)}" cy="540" r="80" fill="#e4572e"/>'
            f'<text x="120" y="180" font-family="Geist" font-size="64" fill="#1d2433">{label}</text></svg>'
        )

    def mk_frame(s0_label: str):
        def _frame(tl: Timeline, drawings: dict, i: int) -> str:
            s0 = round(tl.sentences[0][0] * frames.FPS)
            s1 = round(tl.sentences[1][0] * frames.FPS)
            if i < s0:
                return svg_for("lead", i)
            if i < s1:
                return svg_for(s0_label, i - s0)
            return svg_for("sentence-two", min(i - s1, 45))
        return _frame

    # Base: lead [0, 18), s0 [18, 88) -> [18, 78), [78, 88); s1 [88, 178) -> [88, 148), [148, 178); tail [178, 192)
    tl_base = Timeline(seconds=192 / 30, sentences=((18 / 30, 71 / 30), (88 / 30, 118 / 30)), keys=(), look=LOOK, tracks=())
    # Edited: s0 grew by +17f -> s0 [18, 105) -> [18, 78), [78, 105); s1 [105, 195) -> [105, 165), [165, 195); tail [195, 224)
    tl_edit = Timeline(seconds=224 / 30, sentences=((18 / 30, 88 / 30), (105 / 30, 135 / 30)), keys=(), look=LOOK, tracks=())

    inc_cache = tmp_path / "inc_segments"
    keys_base, rendered_base = frames.render_pieces(tl_base, {}, inc_cache, env_key, frame=mk_frame("s0-old"))
    assert rendered_base  # cold build rendered everything

    # Incremental build after editing s0: only s0's pieces [18, 78), [78, 105) and the resized tail [195, 224) render!
    keys_inc, rendered_inc = frames.render_pieces(tl_edit, {}, inc_cache, env_key, frame=mk_frame("s0-new"))
    assert rendered_inc == [(18, 78), (78, 105), (195, 224)]
    # Lead-in [0, 18) and both pieces of sentence 1 are reused verbatim despite +17f shift
    assert keys_inc[0] == keys_base[0]
    assert keys_inc[3:5] == keys_base[3:5]
    assert len(keys_inc) == 6

    # Clean build of tl_edit into a fresh cache must yield identical piece keys and byte-identical joined MP4
    clean_cache = tmp_path / "clean_segments"
    keys_clean, _ = frames.render_pieces(tl_edit, {}, clean_cache, env_key, frame=mk_frame("s0-new"))
    assert keys_inc == keys_clean

    aac = tmp_path / "sound.aac"
    frames.encode_audio(np.zeros(224 * frames.SAMPLES_PER_FRAME, np.float32), aac)
    out_inc, out_clean = tmp_path / "inc.mp4", tmp_path / "clean.mp4"
    frames.join([[inc_cache / f"{k}.h264" for k in keys_inc]], [aac], out_inc, frame_counts=[224])
    frames.join([[clean_cache / f"{k}.h264" for k in keys_clean]], [aac], out_clean, frame_counts=[224])
    assert hashlib.sha256(out_inc.read_bytes()).hexdigest() == hashlib.sha256(out_clean.read_bytes()).hexdigest()
    assert int(probe(out_inc)["streams"][0]["nb_frames"]) == 224
    assert decodes_clean(out_inc)


def test_cross_boundary_typing_redraws_later_sentence_and_matches_clean_build(tmp_path: Path) -> None:
    """A4: when typing from an earlier sentence runs past its sentence boundary into the next
    sentence, changing the earlier sentence's duration legitimately changes the later sentence's
    frames; incremental rendering redraws the affected pieces and matches a clean build byte for byte."""
    from film import direction, story, words
    from film.pictures import stage

    long_line = "x = " + "a" * 116
    plan = story.Plan("Typing boundary", "one rule", "example", "warm / loose / ink",
                      {}, {"editor": story.Code("editor", "python", (long_line,))}, ())
    ch = story.Chapter(1, ("one",), (
        story.Sentence("Short first sentence.", ("Short", "first", "sentence"), (),
                       (direction.Type(direction.InstanceName(direction.MemberId("editor")), 1, 1, "1", cue=1),), 0),
        story.Sentence("Hold second sentence.", ("Hold", "second", "sentence"), (), (), 0),
    ))
    look = cast.look(plan)
    sp0_a = words.Spoken(np.zeros(int(1.0 * words.RATE), np.float32), (0.1, 0.4, 0.7), (0.3, 0.6, 0.9))
    sp0_b = words.Spoken(np.zeros(int(1.5 * words.RATE), np.float32), (0.1, 0.5, 0.9), (0.4, 0.8, 1.3))
    sp1 = words.Spoken(np.zeros(int(2.0 * words.RATE), np.float32), (0.1, 0.6, 1.2), (0.5, 1.0, 1.8))

    tl_a = stage.stage(ch, plan, {}, [sp0_a, sp1], look)
    tl_b = stage.stage(ch, plan, {}, [sp0_b, sp1], look)
    s1_a, s1_b = round(tl_a.sentences[1][0] * frames.FPS), round(tl_b.sentences[1][0] * frames.FPS)
    # Confirm typing spans the boundary so s1's frames genuinely differ
    assert stage.frame(tl_a, {}, s1_a) != stage.frame(tl_b, {}, s1_b)

    env_key = frames.piece_env_key("a4code", "a4fonts")
    inc_cache, clean_cache = tmp_path / "inc", tmp_path / "clean"
    frames.render_pieces(tl_a, {}, inc_cache, env_key)
    keys_inc, rendered_inc = frames.render_pieces(tl_b, {}, inc_cache, env_key)
    keys_clean, _ = frames.render_pieces(tl_b, {}, clean_cache, env_key)

    assert rendered_inc  # changed pieces in s0 and s1 were redrawn
    assert keys_inc == keys_clean
    aac = tmp_path / "sound.aac"
    nf = frames.frame_count(tl_b)
    frames.encode_audio(np.zeros(nf * frames.SAMPLES_PER_FRAME, np.float32), aac)
    out_inc, out_clean = tmp_path / "inc.mp4", tmp_path / "clean.mp4"
    frames.join([[inc_cache / f"{k}.h264" for k in keys_inc]], [aac], out_inc, frame_counts=[nf])
    frames.join([[clean_cache / f"{k}.h264" for k in keys_clean]], [aac], out_clean, frame_counts=[nf])
    assert out_inc.read_bytes() == out_clean.read_bytes()


def test_incremental_matches_clean_across_fixtures_and_edits(monkeypatch, tmp_path):
    """Build each of the three incremental fixtures incrementally (warm cache) vs cleanly (fresh
    folder, no cache) after each of the 11 edits across all edit kinds the fixtures allow (a word,
    a pose line, a drawing in cast/, the plan's look, a figure SVG, a code block). Every chapter's
    piece/frame SVG hashes and final chN.mp4 bytes must match identically."""
    import asyncio
    import json
    import shutil
    from pathlib import Path
    from film import folder, make, words

    fix_root = Path(__file__).parents[1] / "incremental" / "fixtures"
    if not fix_root.is_dir():
        pytest.skip("incremental fixtures not present")

    def fake_speak(text, ws, keep, **kw):
        ws = tuple(ws)
        starts = tuple(0.05 + 0.22 * k for k in range(len(ws)))
        ends = tuple(0.05 + 0.22 * k + 0.17 for k in range(len(ws)))
        n_samp = max(1, int((0.1 + 0.22 * len(ws)) * words.RATE))
        return words.Spoken(np.zeros(n_samp, np.float32), starts, ends)

    monkeypatch.setattr(words, "start", lambda: None)
    monkeypatch.setattr(words, "speak", fake_speak)

    def copy_sources(src: Path, dst: Path) -> None:
        shutil.copytree(
            src,
            dst,
            ignore=shutil.ignore_patterns(".cache", "*.mp4", "film.json", "sfx.wav", "times.jsonl"),
        )

    def chapter_files(root: Path) -> list[Path]:
        return sorted(root.glob("ch*.mp4"), key=lambda p: int(p.stem[2:]))

    def chapter_pieces(root: Path, chs: list[Path]) -> dict[int, list[str]]:
        f = folder.Folder(root)
        out: dict[int, list[str]] = {}
        for p in chs:
            n = int(p.stem[2:])
            ref = f.made_from(n)
            assert ref is not None
            meta = f.frames_meta(ref)
            assert meta is not None and "pieces" in meta
            out[n] = list(meta["pieces"])
        return out

    def assert_equal_outputs(label: str, inc_dir: Path, clean_dir: Path) -> dict[int, bytes]:
        inc_chs = chapter_files(inc_dir)
        clean_chs = chapter_files(clean_dir)
        assert [p.name for p in inc_chs] == [p.name for p in clean_chs], label
        inc_pcs = chapter_pieces(inc_dir, inc_chs)
        clean_pcs = chapter_pieces(clean_dir, clean_chs)
        assert inc_pcs == clean_pcs and len(inc_pcs) == len(inc_chs), f"{label}: piece/frame SVG hashes differ"
        out_bytes: dict[int, bytes] = {}
        for p_inc, p_clean in zip(inc_chs, clean_chs):
            b_inc = p_inc.read_bytes()
            b_clean = p_clean.read_bytes()
            assert b_inc == b_clean, f"{label}: {p_inc.name} bytes differ"
            out_bytes[int(p_inc.stem[2:])] = b_inc
        return out_bytes

    def apply_edit(root: Path, rel: str, old: str, new: str) -> None:
        p = root / rel
        txt = p.read_text()
        assert old in txt, f"{rel} missing {old!r}"
        p.write_text(txt.replace(old, new, 1))

    scenarios = [
        (
            "figure",
            [
                ("word", "ch1.txt", "Say you want to open", "Say you really want to open"),
                ("pose_line", "ch1.txt", "> dns.look resolver, resolver_label @asking", "> dns.look resolver @asking"),
                ("figure_svg", "cast/dns.svg", 'rx="40"', 'rx="20"'),
                ("look", "plan.txt", "L night | quiet, precise", "L paper | quiet, precise"),
            ],
        ),
        (
            "five-chapter",
            [
                ("word", "ch1.txt", "A finished film waits", "A finished explainer film waits"),
                ("pose_line", "ch1.txt", "> film.changed @change", "> film.kept @change"),
                ("cast_drawing", "cast/film.txt", "circle 90 90 6", "circle 95 90 8"),
                ("look", "plan.txt", "L | precise, nocturnal climb", "L paper | warm, crisp"),
            ],
        ),
        (
            "five-chapter-screen",
            [
                ("word", "ch1.txt", "This one command asks", "This single short command asks"),
                ("pose_line", "ch1.txt", "> model.writing @write", "> model.rewriting @write"),
                ("code_block", "plan.txt", "  --minutes 1 --out /tmp/f", "  --minutes 2 --out /tmp/f"),
            ],
        ),
    ]

    for fname, edits in scenarios:
        inc_dir = tmp_path / f"{fname}_inc"
        copy_sources(fix_root / fname, inc_dir)
        asyncio.run(make.render(inc_dir))
        idx_data = json.loads((inc_dir / ".cache" / "frames" / "index.json").read_text())
        assert "sentences" not in idx_data, f"{fname}: unexpected sentences table in frames index"
        prev_bytes = {int(p.stem[2:]): p.read_bytes() for p in chapter_files(inc_dir)}

        for edit_idx, (edit_name, rel, old, new) in enumerate(edits):
            apply_edit(inc_dir, rel, old, new)
            asyncio.run(make.render(inc_dir))
            clean_dir = tmp_path / f"{fname}_clean_{edit_idx}_{edit_name}"
            copy_sources(inc_dir, clean_dir)
            asyncio.run(make.render(clean_dir))
            cur_bytes = assert_equal_outputs(f"{fname}:{edit_name}", inc_dir, clean_dir)
            assert cur_bytes != prev_bytes, f"{fname}:{edit_name} produced no change"
            prev_bytes = cur_bytes


def test_corrupt_or_empty_piece_is_missed_and_repaired(tmp_path):
    """Brief 27 #2 (review 18a finding 3): truncated (1-byte), empty (0-byte), or wrong-length
    pieces are treated as missing by both Folder.cached_frames and render_pieces, and _publish_piece
    replaces an existing invalid target instead of keeping it."""
    import os
    from film import folder

    def mk_svg(tl: Timeline, drawings: dict, i: int) -> str:
        return (
            '<svg xmlns="http://www.w3.org/2000/svg" width="1920" height="1080" viewBox="0 0 1920 1080">'
            '<rect width="1920" height="1080" fill="#f6f3ec"/>'
            f'<circle cx="{200 + 10 * i}" cy="540" r="80" fill="#e4572e"/></svg>'
        )

    f = folder.Folder(tmp_path / "film")
    seg_dir = f.cache / "segments"
    env_key = frames.piece_env_key("c1", "f1")
    tl = Timeline(seconds=64 / 30, sentences=((18 / 30, 50 / 30),), keys=(), look=LOOK, tracks=())
    keys, rendered = frames.render_pieces(tl, {}, seg_dir, env_key, frame=mk_svg)
    assert len(keys) >= 2 and rendered

    meta = {
        "frames": 64,
        "seconds": 64 / 30,
        "keys": [],
        "chapter": 1,
        "pieces": keys,
        "sentences": [{"text": "Hi.", "start": 18 / 30, "end": 50 / 30, "introduces": []}],
    }
    pic_entry = f.commit_frames_pieces("pic_corrupt", meta)
    assert f.cached_frames("pic_corrupt") == pic_entry

    p0 = seg_dir / f"{keys[0]}.h264"
    orig_bytes = p0.read_bytes()
    assert len(orig_bytes) > 10

    # 1. Nonempty truncation (1 byte): must fail completeness and be repaired by render_pieces
    os.truncate(p0, 1)
    assert f.cached_frames("pic_corrupt") is None
    keys_after, rendered_after = frames.render_pieces(tl, {}, seg_dir, env_key, frame=mk_svg)
    assert keys_after == keys
    assert rendered_after == [(0, 18)]
    assert p0.read_bytes() == orig_bytes
    assert f.cached_frames("pic_corrupt") == pic_entry

    # 2. Empty file (0 bytes): _publish_piece must replace the invalid empty target, not discard the good tmp
    os.truncate(p0, 0)
    assert f.cached_frames("pic_corrupt") is None
    keys_after, rendered_after = frames.render_pieces(tl, {}, seg_dir, env_key, frame=mk_svg)
    assert keys_after == keys
    assert rendered_after == [(0, 18)]
    assert p0.read_bytes() == orig_bytes
    assert f.cached_frames("pic_corrupt") == pic_entry

    # 3. Different-length replacement (e.g. another piece copied over p0): must be missed and repaired
    p0.write_bytes(orig_bytes + b"\x00")
    assert f.cached_frames("pic_corrupt") is None
    keys_after, rendered_after = frames.render_pieces(tl, {}, seg_dir, env_key, frame=mk_svg)
    assert keys_after == keys
    assert rendered_after == [(0, 18)]
    assert p0.read_bytes() == orig_bytes
    assert f.cached_frames("pic_corrupt") == pic_entry

    # 4. Wrong recorded frame count (or missing sidecar): must be missed and repaired
    import json
    p0_meta = seg_dir / f"{keys[0]}.json"
    p0_meta.write_text(json.dumps({"bytes": len(orig_bytes), "frames": 99}))
    assert f.cached_frames("pic_corrupt") is None
    keys_after, rendered_after = frames.render_pieces(tl, {}, seg_dir, env_key, frame=mk_svg)
    assert keys_after == keys
    assert rendered_after == [(0, 18)]
    assert p0.read_bytes() == orig_bytes
    assert json.loads(p0_meta.read_text()) == {"bytes": len(orig_bytes), "frames": 18}
    assert f.cached_frames("pic_corrupt") == pic_entry


def test_render_pieces_refreshes_reused_piece_mtime(tmp_path):
    """Brief 27 #3 + Brief 31: reusing an unreferenced orphan piece in render_pieces refreshes
    both its `.h264` and sidecar `.json` mtimes so concurrent tidy cannot age it out before commit;
    once a committed entry in `.cache/frames/index.json` references the piece, reusing it leaves
    its inode, size, and mtime_ns unchanged while tidy still keeps it."""
    import os
    import time
    from film import folder

    def mk_svg(tl: Timeline, drawings: dict, i: int) -> str:
        return (
            '<svg xmlns="http://www.w3.org/2000/svg" width="1920" height="1080" viewBox="0 0 1920 1080">'
            '<rect width="1920" height="1080" fill="#f6f3ec"/>'
            f'<circle cx="{200 + 8 * i}" cy="540" r="80" fill="#e4572e"/></svg>'
        )

    f = folder.Folder(tmp_path / "film")
    seg_dir = f.cache / "segments"
    env_key = frames.piece_env_key("c1", "f1")
    tl = Timeline(seconds=32 / 30, sentences=((18 / 30, 30 / 30),), keys=(), look=LOOK, tracks=())
    keys, rendered = frames.render_pieces(tl, {}, seg_dir, env_key, frame=mk_svg)
    assert keys and rendered

    # 1. Orphan case (not referenced in frames/index.json): reuse refreshes mtime and survives tidy
    ancient = time.time() - 3600
    for k in keys:
        os.utime(seg_dir / f"{k}.h264", (ancient, ancient))
        os.utime(seg_dir / f"{k}.json", (ancient, ancient))

    keys2, rendered2 = frames.render_pieces(tl, {}, seg_dir, env_key, frame=mk_svg)
    assert keys2 == keys
    assert rendered2 == []
    for k in keys:
        assert (seg_dir / f"{k}.h264").stat().st_mtime > ancient + 1000
        assert (seg_dir / f"{k}.json").stat().st_mtime > ancient + 1000
    f.tidy(chapters=1, keep=3, old=600)
    for k in keys:
        assert (seg_dir / f"{k}.h264").is_file()
        assert (seg_dir / f"{k}.json").is_file()

    # 2. Committed case (referenced in frames/index.json): reuse must NOT touch inode, size, or mtime_ns
    meta = {
        "frames": 32,
        "seconds": 32 / frames.FPS,
        "keys": [],
        "chapter": 1,
        "pieces": list(keys),
        "sentences": [{"text": "Hi.", "start": 18 / 30, "end": 30 / 30, "introduces": []}],
    }
    f.commit_frames_pieces("pic_committed", meta)
    for k in keys:
        os.utime(seg_dir / f"{k}.h264", (ancient, ancient))
        os.utime(seg_dir / f"{k}.json", (ancient, ancient))
    before = {
        (k, ext): (
            (seg_dir / f"{k}.{ext}").stat().st_ino,
            (seg_dir / f"{k}.{ext}").stat().st_size,
            (seg_dir / f"{k}.{ext}").stat().st_mtime_ns,
        )
        for k in keys
        for ext in ("h264", "json")
    }

    keys3, rendered3 = frames.render_pieces(tl, {}, seg_dir, env_key, frame=mk_svg)
    assert keys3 == keys
    assert rendered3 == []
    after = {
        (k, ext): (
            (seg_dir / f"{k}.{ext}").stat().st_ino,
            (seg_dir / f"{k}.{ext}").stat().st_size,
            (seg_dir / f"{k}.{ext}").stat().st_mtime_ns,
        )
        for k in keys
        for ext in ("h264", "json")
    }
    assert after == before
    f.tidy(chapters=1, keep=3, old=600)
    for k in keys:
        assert (seg_dir / f"{k}.h264").is_file()
        assert (seg_dir / f"{k}.json").is_file()


