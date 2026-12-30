"""The two marketplace plugins must both work when installed alone, offline."""
import hashlib
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# Publisher images, stills from launch videos and interaction clips reviewed in
# references/screens.md. Recheck the observations before accepting different bytes.
MEDIA = {
    "clips/notion-side-peek.mp4": "6f29f30968281f2d35800a3deec16f39106f0b2bd1b958fc6ed310b67eff3491",
    "clips/notion-sort.mp4": "913840c0c4728831c0942fd150fba3424963cda663a03d773e7a8bc1b1a52372",
    "clips/vercel-find.mp4": "cf1549641ad27a7b805c4469210d2ea24f52f3b13cd16a2485b9c251c833a732",
    "screens/airbnb-compare.png": "0ba994cdd37717ce3272e5086cad8b4ad4e5516fb85f466a8ef03193320a2595",
    "screens/attio-cell-history.png": "f61cabf177d30f1a45f39c6ef9715436b412f4abd7d3e517ce1ee1ebd2cca3a4",
    "screens/claude-artifact.png": "6f5bec24b9a5ce54611c946607438b376e6c1f67608f6b751d07d3a2bc32faf0",
    "screens/claude-cowork.png": "d49042706e358aba5f1391a0db5686582dff391e7b770a85e4ce8536b8348a37",
    "screens/droog-forecast.webp": "827ea91c8ae5a88263beddb9cb4e84904eb12c4f1e968ddccb6deca55c67f291",
    "screens/droog-lock-screen.webp": "c596466ce1362682018efb0e1a2d7fc508f5c9b169d76208de9b8830aaa9dc64",
    "screens/duolingo-profile.png": "83c2ee7766c5a1d0ce3ab18943daf99b5a005e4bdeea6adcc5b5cdf85a5a90a4",
    "screens/figma-after.png": "a58666b6fabf713d795959f045a92e697e1b568d89ac8abe68ecaa92648998eb",
    "screens/figma-before.png": "398414b10766e4a7bcecc0c182df26098f2543612ed76ec68afc2fad5ba9b52f",
    "screens/figma-canvas.png": "d9f0013e535c0cead3d66fa96b491ee75d81002d1b00662303327519b3ab8289",
    "screens/flighty-passport.jpg": "48774f07d16884fb4026c629c887138c106055300d2c11199f5668980a631cca",
    "screens/flighty-year.png": "e5e9e6d0ab2c0f84b359757020af7d21b1651186765eed54a3743bf94c304306",
    "screens/jitter-home.png": "49f01439d4061d4e06c86c9c4894a3b9850529bebd27655ad2ab351f1e0cda73",
    "screens/linear-inbox.png": "6505e76a1528e3a6723ac58eca509a9689cb7726b4c5e3d9bcd91f3633e79872",
    "screens/linear-sidebar.png": "6fb6510bd02a70b5d888d5125e40a3046a2783a4414b3e91ddfa3a3999105090",
    "screens/mela-cooking.png": "c5bbe1a57206ab1095bfec209306c4e306803e803b043324a023d8d80a0eb95a",
    "screens/mela-recipe.png": "22a40534b0c31bbacebe9f02eeb4ffe024fcb0cd93b5a79dd5a5dbaff2cef8b9",
    "screens/moon-phases.png": "68f64b3e71071593ecee3d64a82bdf9a277827683bd0ccf8b2e7c9d1c5b58cd7",
    "screens/notion-views.webp": "7f13082d8a14323e29b83134e83737d49d13a296cbf7cbcc98aa3a74816ff8ab",
    "screens/raycast-actions.jpg": "f7fcdb82e68a9b849d2c74c8ed058ff4ae8d6b9b7308d26a5f3051ba3e61d0e7",
    "screens/stripe-checkout.png": "fe7e4a78ff1806f23490e0effda5384755630a57b857716b9a8bca4f2d5e2c8d",
    "screens/stripe-currency.png": "324a8df1b823085d2add80f398cb4c0063d5b0526d5a3c0b49d2a87bb5b34aba",
    "screens/stripe-press-shelf.png": "8877d808020a34370bbcb7f6ca24bd6837d75689978fc985b2f2ad662bed62a1",
    "screens/tide-guide.webp": "63027139314b8df835a5e26943889e95c84eb37a6627e0b44e93870c4ebac7ea",
    "screens/tide-tables.webp": "fac1e479a23060a8bf6bc7871e29a596ec3a13f5e2cbb2c212eecea0ad1504c2",
    "screens/vercel-find.jpg": "b6cf145ce8057f2cdaafaa97ff7c298f1ba565025ed55c28f9b71ccb558659c8",
    "screens/vercel-trace.png": "7e5eb138ecc1785d9bdd4120d3f60695f733d098ed422d3c2cbb0b3391c0e6b7",
}


def local_links(document, skill):
    """Resolve the relative links an agent gets from this file, inside its own skill."""
    paths = set()
    for href in re.findall(r"\]\(([^)]+)\)", document.read_text(encoding="utf-8")):
        if href.startswith("https://"):
            continue
        path = (document.parent / href.split("#", 1)[0]).resolve(strict=True)
        path.relative_to(skill.resolve())
        paths.add(path)
    return paths


class ReferenceTests(unittest.TestCase):
    def test_local_links_resolve_in_the_skill_or_plugin_that_ships_them(self):
        plugin = ROOT / "ui"
        skill = plugin / "skills/ui"
        for guide in skill.rglob("*.md"):
            with self.subTest(guide=guide.name):
                local_links(guide, skill)
        for guide in [plugin / "README.md", *sorted((plugin / "evals").glob("*.md"))]:
            with self.subTest(guide=guide.name):
                local_links(guide, plugin)

    def test_installed_media(self):
        for name in ("ui", "fix-visual"):
            skill = ROOT / name / "skills" / name
            guide = skill / "references" / "screens.md"
            with self.subTest(skill=name):
                links = local_links(skill / "SKILL.md", skill)
                self.assertIn(guide, links)
                expected = {guide.parent / key for key in MEDIA}
                bundled = {
                    path
                    for folder in ("screens", "clips")
                    for path in (guide.parent / folder).rglob("*")
                    if path.is_file()
                }
                self.assertEqual(bundled, expected)
                self.assertEqual(local_links(guide, skill), expected)
                if name == "ui":
                    for anchor in ("linear-inbox.png", "figma-canvas.png"):
                        self.assertIn(guide.parent / "screens" / anchor, links)
                else:
                    self.assertTrue(any(p.parent.name == "screens" for p in links & expected))
                for key, digest in MEDIA.items():
                    with self.subTest(media=key):
                        path = guide.parent / key
                        self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), digest)

    def test_same_guide(self):
        def guide(name):
            return (ROOT / name / "skills" / name / "references" / "screens.md").read_bytes()
        self.assertEqual(guide("ui"), guide("fix-visual"))


if __name__ == "__main__":
    unittest.main()
