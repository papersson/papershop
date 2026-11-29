"""Every module-level number in a module that makes check rows carries its reason and origin on the
same line (the rule on numbers, DESIGN.md): a number that stops work or says "look here" must say why."""
import ast
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src" / "studio_kit"
# The modules written under the rule; the older ones are listed in DESIGN.md's inventory to follow.
MODULES = ["intended.py", "roles.py", "pixels.py", "dense.py", "lifetimes.py", "world.py", "watch.py", "blind.py", "polish.py", "voice_drift.py", "patterns.py"]


def numbers_without_reason(path):
    lines = path.read_text().splitlines()
    bad = []
    for node in ast.parse(path.read_text()).body:
        if isinstance(node, ast.Assign) and all(isinstance(t, ast.Name) and t.id.isupper() for t in node.targets):
            if any(isinstance(n, ast.Constant) and isinstance(n.value, (int, float)) and not isinstance(n.value, bool)
                   for n in ast.walk(node.value)):
                if "#" not in lines[node.lineno - 1]:
                    bad.append(f"{path.name}:{node.lineno}")
    return bad


def test_every_new_number_says_why_on_its_line():
    assert [b for m in MODULES for b in numbers_without_reason(SRC / m)] == []
