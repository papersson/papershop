"""Dense box checks: what happens between the check samples. Synthetic boxes, no film's content."""
from studio_kit import check, dense
from test_live_engine import live_video, needs_engine
from test_render import make_video

LAY = {"width": 1920, "height": 1080}


def text(name, x, y, w=200, h=40, **kw):
    return {"name": name, "key": name, "kind": "text", "x": x, "y": y, "w": w, "h": h, "opacity": 1, **kw}


def frames(*boxes_per_sample, clip="s1", step=5):
    return LAY, [{"clip": clip, "t": round(i * step / 30, 4), "frame": i * step, "boxes": b} for i, b in enumerate(boxes_per_sample)]


def test_dense_samples_are_every_fifth_frame_and_each_sentence_end(tmp_path):
    t = make_video(tmp_path)
    got = dense.times(t, {"s1"})
    assert [r["frame"] for r in got][:4] == [0, 5, 10, 15] and 45 in [r["frame"] for r in got]     # s1_01 ends at 1.5 s


def test_text_sliding_over_text_is_one_look_with_its_range():
    a, b = text("label a", 100, 100), text("label b", 900, 100)
    rows = dense.overlap_dense(None, frames([a, b], [a, {**b, "x": 150}], [a, {**b, "x": 160}], [a, b]))
    assert len(rows) == 1 and check.tier(rows[0]) == "look" and rows[0]["t"] == round(5 / 30, 3) and rows[0]["end"] == round(10 / 30, 3)
    faint = dense.overlap_dense(None, frames([a, {**b, "x": 150, "opacity": 0.1}]))
    assert all(check.tier(r) is None for r in faint)


def test_text_cut_by_the_edge_counts_even_under_a_moved_camera():
    rows = dense.cutoff(None, frames([text("edge", 1800, 100, camera=True), text("gone", 2500, 100), text("in", 100, 100)]))
    assert [r["detail"].split()[0] for r in rows] == ["'edge'"]


def test_small_text_is_measured_against_the_films_setting(tmp_path):
    (tmp_path / "video.json").write_text('{"min_text_px": 26}')
    rows = dense.legible_dense(tmp_path, frames([text("small", 100, 100, h=22), text("big", 100, 300, h=30)]))
    assert len(rows) == 1 and "'small' is 22 px tall, under 26 px" in rows[0]["detail"]
    (tmp_path / "video.json").write_text('{"min_text_px": 18}')
    assert all(check.tier(r) is None for r in dense.legible_dense(tmp_path, frames([text("small", 100, 100, h=22)])))


def test_an_arrow_in_place_of_a_word(tmp_path):
    (tmp_path / "video.json").write_text("{}")
    rows = dense.symbols(tmp_path, frames([text("flow", 100, 100, text="query → result"), text("plain", 100, 300, text="query becomes result")]))
    assert len(rows) == 1 and "→" in rows[0]["detail"]


def test_a_highlight_that_moves_its_neighbour():
    a, b = text("item", 100, 100, fill="rgb(1, 1, 1)"), text("next", 100, 160, fill="rgb(2, 2, 2)")
    rows = dense.layout_shift(None, frames([a, b], [{**a, "fill": "rgb(9, 9, 9)"}, {**b, "y": 180}]))
    assert len(rows) == 1 and "'item' changes colour while 'next' moves" in rows[0]["detail"]
    still = dense.layout_shift(None, frames([a, b], [{**a, "fill": "rgb(9, 9, 9)"}, b]))
    assert all(check.tier(r) is None for r in still)


def test_a_pop_is_confirmed_frame_by_frame(tmp_path):
    make_video(tmp_path)

    class Engine:
        def __init__(self, at):
            self.at = at

        def boxes_at(self, reqs):
            return [{**r, "boxes": [text("x", 0, 0, opacity=1.0)] if r["t"] * 30 >= self.at - 1e-6 else []} for r in reqs]
    lay, fs = frames([], [], [text("x", 0, 0)], [text("x", 0, 0)])
    rows = dense.pops(tmp_path, (lay, fs), Engine(at=8))
    assert len(rows) == 1 and rows[0]["t"] == round(8 / 30, 3)

    class Fading(Engine):
        def boxes_at(self, reqs):
            return [{**r, "boxes": [text("x", 0, 0, opacity=min(1, max(0, (r["t"] * 30 - 5) / 4)))]} for r in reqs]
    assert all(check.tier(r) is None for r in dense.pops(tmp_path, (lay, fs), Fading(0)))


def test_the_dense_checks_are_off_for_a_film_without_a_kind(tmp_path):
    (tmp_path / "video.json").write_text('{"engine": "live"}')
    assert not {"overlap-dense", "cutoff", "legible-dense", "symbols", "layout-shift", "pops"} & set(check.chapter_checks(tmp_path))


@needs_engine
def test_a_text_box_carries_its_text_and_key(tmp_path):
    from studio_kit.engine import Engine
    live_video(tmp_path)
    title = next(b for b in Engine(tmp_path).boxes_at([{"clip": "s1", "t": 1.5}])[0]["boxes"] if b["name"] == "title")
    assert title["text"] == "Keys and values" and title["key"] == "title"
