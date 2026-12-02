"""Breaker 1 on the looks, finding 3: a drawing started while the plan is written is keyed by the look line; when
writers.plan writes that line in the form it keeps (cast.look_line), the drawing must not be made a second time.
The fake plan writer here does what the real writers.plan does with its text (named_look) and streams the lines as
written; make.Reading reads the look line as it will be kept, so each member is drawn once."""
import sys

import pytest

from film import make, story, writers
from test_make import Film, run


@pytest.mark.parametrize("slip, kept", [("**night** | cool", "night | cool"), ("night. | cool", "night | cool"),
                                        ("night: | cool", "night | cool"), ("the night | cool", "night | cool"),
                                        ("neon | calm", "{pick} | calm"), ("night | cool", "night | cool")])
def test_a_slip_in_the_look_line_is_read_and_costs_nothing(monkeypatch, tmp_path, capsys, slip, kept):
    """Breaker 1, round two, C: a slip was refused, repaired by a second writer turn, and every member drawn twice.
    Now writers.plan reads it (cast.read_head) or, for a look that does not exist, takes the title's pick, before the
    plan is parsed: no refusal, and the drawings started while the slip streamed are for the line the film keeps."""
    from film import cast
    f = Film(monkeypatch, tmp_path)
    old = next(x for x in f.plan_text.splitlines() if x.startswith("L "))
    f.plan_text = f.plan_text.replace(old, f"L {slip}", 1)
    title = next(x[2:] for x in f.plan_text.splitlines() if x.startswith("T "))

    def plan(request, minutes, source=None, log=print, on_line=None, audience=None):
        for line in f.plan_text.splitlines():  # streams the slipped lines, as the writer wrote them
            on_line(line)
        text = writers.look_named(f.plan_text)  # what writers.plan returns: no refusal, no repair turn
        return story.parse_plan(text, f.chapters), text

    monkeypatch.setattr(writers, "plan", plan)
    run(make.make("hash collisions", 1, tmp_path / "film"), capsys)
    starts = [e for _, e in f.events if e.startswith("draw ")]
    assert len(starts) == len(set(starts)), f"L {slip!r}: {starts}"
    assert f"\nL {kept.format(pick=cast.pick(title))}\n" in (tmp_path / "film" / "plan.txt").read_text()


@pytest.mark.parametrize("line", ["warm, mechanical", "night | cool", "Night | cool", "night, cool", " | calm"])
def test_each_member_is_drawn_once(monkeypatch, tmp_path, capsys, line):
    f = Film(monkeypatch, tmp_path)
    old = next(x for x in f.plan_text.splitlines() if x.startswith("L "))
    f.plan_text = f.plan_text.replace(old, f"L {line}", 1)
    plain = f.plan

    def plan(*a, **k):
        plain(*a, **k)
        got = writers.named_look(story.parse_plan(f.plan_text, f.chapters), f.plan_text, f.chapters)
        print("KEPT", next(x for x in got[1].splitlines() if x.startswith("L ")), file=sys.stderr)
        return got

    monkeypatch.setattr(writers, "plan", plan)
    run(make.make("hash collisions", 1, tmp_path / "film"), capsys)
    starts = [e for _, e in f.events if e.startswith("draw ")]
    assert len(starts) == len(set(starts)), f"L {line!r}: {starts}"
