"""Breaker 1 on the looks, finding 3: a drawing started while the plan is written is keyed by the look line; when
writers.plan writes that line in the form it keeps (cast.look_line), the drawing must not be made a second time.
The fake plan writer here does what the real writers.plan does with its text (named_look) and streams the lines as
written; make.Reading reads the look line as it will be kept, so each member is drawn once."""
import sys

import pytest

from film import make, story, writers
from test_make import Film, run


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
