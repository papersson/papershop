"""The two marketplace plugins must both work when installed alone, offline."""
import hashlib
import re
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]

# Exact publisher images reviewed in references/screens.md. Recheck the visual
# observations before accepting different bytes, even at the same source URL.
IMAGES = {
    "claude-artifact.png": "6f5bec24b9a5ce54611c946607438b376e6c1f67608f6b751d07d3a2bc32faf0",
    "claude-cowork.png": "d49042706e358aba5f1391a0db5686582dff391e7b770a85e4ce8536b8348a37",
    "figma-after.png": "a58666b6fabf713d795959f045a92e697e1b568d89ac8abe68ecaa92648998eb",
    "figma-before.png": "398414b10766e4a7bcecc0c182df26098f2543612ed76ec68afc2fad5ba9b52f",
    "figma-canvas.png": "d9f0013e535c0cead3d66fa96b491ee75d81002d1b00662303327519b3ab8289",
    "linear-inbox.png": "6505e76a1528e3a6723ac58eca509a9689cb7726b4c5e3d9bcd91f3633e79872",
    "linear-sidebar.png": "6fb6510bd02a70b5d888d5125e40a3046a2783a4414b3e91ddfa3a3999105090",
    "moon-phases.png": "68f64b3e71071593ecee3d64a82bdf9a277827683bd0ccf8b2e7c9d1c5b58cd7",
    "tide-guide.webp": "63027139314b8df835a5e26943889e95c84eb37a6627e0b44e93870c4ebac7ea",
    "tide-tables.webp": "fac1e479a23060a8bf6bc7871e29a596ec3a13f5e2cbb2c212eecea0ad1504c2",
}


def local_links(document, skill):
    """Resolve the relative links an agent gets from this file, inside its own skill."""
    paths = set()
    for href in re.findall(r"\]\(([^)]+)\)", document.read_text(encoding="utf-8")):
        if href.startswith("https://"):
            continue
        path = (document.parent / href).resolve(strict=True)
        path.relative_to(skill.resolve())
        paths.add(path)
    return paths


class ReferenceTests(unittest.TestCase):
    def test_installed_images(self):
        for name in ("ui", "fix-visual"):
            skill = ROOT / name / "skills" / name
            guide = skill / "references" / "screens.md"
            with self.subTest(skill=name):
                links = local_links(skill / "SKILL.md", skill)
                self.assertIn(guide, links)
                pictures = local_links(guide, skill)
                self.assertEqual(pictures, {guide.parent / "screens" / f for f in IMAGES})
                if name == "ui":
                    for anchor in ("linear-inbox.png", "figma-canvas.png"):
                        self.assertIn(guide.parent / "screens" / anchor, links)
                else:
                    self.assertTrue(links & pictures, "No image reachable directly from the skill")
                for path in pictures:
                    with self.subTest(image=path.name):
                        self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), IMAGES[path.name])

    def test_same_guide(self):
        def guide(name):
            return (ROOT / name / "skills" / name / "references" / "screens.md").read_bytes()
        self.assertEqual(guide("ui"), guide("fix-visual"))


if __name__ == "__main__":
    unittest.main()
