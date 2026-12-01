"""frames: SVG frames to a chapter's mp4, a still, chapter audio, and the join into one film."""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess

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
    for n in lengths:  # each chapter's sound lines up with the ideal track at lag 0 (3 ms is the verifier's limit)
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
