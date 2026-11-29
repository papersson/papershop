"""A variant renders another version of a chapter's scene in its work folder; the live scene is untouched."""
import pytest

from studio_kit import variant
from test_live_engine import live_video, needs_engine


@needs_engine
def test_two_variants_render_and_the_live_scene_stays(tmp_path):
    live_video(tmp_path)
    live = (tmp_path / "scenes" / "s1.js").read_text()
    folder = tmp_path / "data" / "s1" / "variants"
    folder.mkdir(parents=True)
    for i, colour in enumerate(("#F2A93B", "#3BA9F2"), 1):
        (folder / f"v{i}.js").write_text(f"export default function draw(c) {{ c.S.rect('r', 100, 100, 400, 200, {{ fill: '{colour}' }}) }}\n")
        out = variant.render(tmp_path, "s1", folder / f"v{i}.js", tmp_path / f"v{i}.mp4", span=(0.0, 0.5))
        assert out.stat().st_size > 0
    assert (tmp_path / "scenes" / "s1.js").read_text() == live
    assert (tmp_path / "v1.mp4").read_bytes() != (tmp_path / "v2.mp4").read_bytes()


def test_a_variant_must_live_in_the_chapters_own_folder(tmp_path):
    live_video(tmp_path)
    (tmp_path / "elsewhere.js").write_text("export default function draw(c) {}\n")
    with pytest.raises(SystemExit, match="data/s1/variants"):
        variant.render(tmp_path, "s1", tmp_path / "elsewhere.js", tmp_path / "v.mp4")
