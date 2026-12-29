"""Entirely offline. No login, live provider, model call or client project required."""

import base64
import contextlib
import hashlib
import io
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

SKILL = Path(__file__).resolve().parents[1] / "skills" / "nano-banana"
sys.path.insert(0, str(SKILL / "scripts"))

import agy_hook
import artwork
import banana
import gemini


def png(colour):
    im = Image.new("RGBA", (5, 3), colour)
    if colour[-1] == 0:
        im.putpixel((1, 1), (255, 0, 0, 255))
        im.putpixel((2, 1), (0, 0, 255, 128))
    b = io.BytesIO()
    im.save(b, "PNG")
    return b.getvalue()


BASE = png((245, 246, 247, 255))
FRONT = png((0, 0, 0, 0))
SVG = b'<svg xmlns="http://www.w3.org/2000/svg" width="1600" height="900"></svg>'
SOURCE = SVG.replace(b"</svg>", b'<g id="off"/><a href="#off"><text>Switch</text></a></svg>\r\n')


def image(data, mime="image/png"):
    return {"type": "image", "mime_type": mime, "data": base64.b64encode(data).decode()}


def response(*parts, **fields):
    data = {
        "model": gemini.MODEL,
        "status": "completed",
        "usage": {"total_tokens": 84},
        "steps": [
            {"type": "processing_result", "content": [image(FRONT)]},
            {"type": "thought", "content": [{"type": "text", "text": "never include"}]},
            *[{"type": "model_output", "content": [p]} for p in parts],
        ],
    }
    return json.dumps({**data, **fields}).encode()


class Tools(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.prompt = self.root / "prompt.txt"
        self.prompt.write_bytes("Sky, sea and light • 1–3\r\n".encode())
        self.out = self.root / "job"
        self.back = self.root / "a.png"
        self.front = self.root / "b.png"
        self.back.write_bytes(BASE)
        self.front.write_bytes(FRONT)
        self.addCleanup(os.umask, os.umask(0o077))
        env = patch.dict(os.environ, {"GEMINI_API_KEY": "example-only", "GOOGLE_API_KEY": "dummy"})
        env.start()
        self.addCleanup(env.stop)
        # No unmocked test may issue a generation or contact a network service.
        for name in ("agy_client.invoke", "gemini.http.client.HTTPSConnection"):
            deny = patch(name, side_effect=AssertionError("unexpected external action"))
            deny.start()
            self.addCleanup(deny.stop)

    def cli(self, *args, fail=False):
        stdout, stderr = io.StringIO(), io.StringIO()
        with (
            patch.object(sys, "argv", ["banana", *map(str, args)]),
            contextlib.redirect_stdout(stdout),
            contextlib.redirect_stderr(stderr),
        ):
            if fail:
                with self.assertRaises(SystemExit) as exc:
                    banana.main()
                self.assertNotEqual(exc.exception.code, 0)
            else:
                banana.main()
        self.assertNotIn("example-only", stdout.getvalue() + stderr.getvalue())
        if fail:
            return stderr.getvalue()
        return json.loads(stdout.getvalue() or "null")

    def replay(self, data, *args, fail=False):
        saved = self.root / "saved.json"
        saved.write_bytes(data)
        return self.cli("extract", "--response", saved, "--out", self.out, *args, fail=fail)

    def manifest(self):
        return json.loads((self.out / "manifest.json").read_bytes())

    def test_examples_are_local_plans(self):
        e = SKILL / "examples"
        plan = self.cli(
            "agy", "--prompt", e / "film-shot.txt", "--out", self.out, "--brief", e / "film-shot.json"
        )
        self.assertEqual(plan["shot"]["frame"], [1920, 1080])
        # Film coordinates are pixels. The manifest travels between canvas sizes.
        positions = {
            key: (round(x * 1920), round(y * 1080)) for key, (x, y) in plan["shot"]["anchors"].items()
        }
        self.assertEqual(positions["baseline"], (960, 840))
        self.assertEqual(positions["shelf"], (960, 380))
        self.assertEqual(positions["shortShade"], (610, 520))
        self.assertEqual(positions["tallShade"], (1310, 190))
        self.assertTrue(positions["shortShade"][1] > positions["shelf"][1] > positions["tallShade"][1])
        self.assertFalse(plan["useG1Credits"])
        self.assertFalse(plan["sent"])
        layers = self.cli("gemini", "--prompt", e / "coast.txt", "--layers", "sky", "water")
        self.assertEqual(layers["task"], "image")
        svg = self.cli("gemini", "--prompt", e / "power.txt", "--svg", "--allow-metered")
        self.assertEqual(svg["task"], "svg_layering")
        self.assertFalse(self.out.exists())

    def test_invalid_inputs_never_reach_provider(self):
        brief = self.root / "bad.json"
        brief.write_text('{"purpose":"pilot","frame":[500,300],"anchors":{"boat":[1.02,0]}}')
        for args in [
            ("--ref", "style=missing.png"),
            ("--ref", "garbage=unknown"),
            ("--brief", brief),
            ("--svg", "--background", "opaque"),
            ("--layers", "sky", "sky"),
            ("--aspect", "??"),
        ]:
            with self.subTest(args=args):
                self.cli(
                    "gemini",
                    "--prompt",
                    self.prompt,
                    "--out",
                    self.out,
                    "--send",
                    "--allow-metered",
                    *args,
                    fail=True,
                )
                self.assertFalse(self.out.exists())

    def test_key_does_not_authorize_metered_use(self):
        args = ("gemini", "--send", "--prompt", self.prompt, "--out", self.out)
        self.assertIn("metered", self.cli(*args, fail=True))
        os.environ.pop("GEMINI_API_KEY")
        self.assertIn("GEMINI_API_KEY", self.cli(*args, "--allow-metered", fail=True))
        self.assertFalse(self.out.exists())

    def test_one_request_for_all_layers_and_no_retry_or_replacement(self):
        args = (
            "gemini",
            "--send",
            "--allow-metered",
            "--prompt",
            self.prompt,
            "--out",
            self.out,
            "--background",
            "transparent",
            "--layers",
            "sky",
            "spray",
        )
        with patch("gemini.http.client.HTTPSConnection") as factory:
            conn = factory.return_value
            reply = conn.getresponse.return_value
            reply.status = 200
            reply.read.return_value = response(image(BASE), image(FRONT))
            result = self.cli(*args)
            self.cli(*args, fail=True)
            conn.request.assert_called_once()
            method, endpoint, body = conn.request.call_args.args
            self.assertEqual((method, endpoint), ("POST", "/v1beta/interactions"))
            self.assertEqual(factory.call_args.args[0], "generativelanguage.googleapis.com")
            self.assertEqual(conn.request.call_args.kwargs["headers"]["Api-Revision"], "2026-05-20")
            self.assertEqual((self.out / "request.json").read_bytes(), body)
            request = json.loads(body)
            self.assertEqual(request["input"].encode(), self.prompt.read_bytes())
            self.assertFalse(request["store"])
            self.assertEqual(request["response_format"]["background"], "transparent")
            self.assertEqual(result["clientAttempts"], 1)
            self.assertEqual([x["role"] for x in result["assets"]], ["sky", "spray"])
            self.assertEqual(result["usage"], {"total_tokens": 84})
            self.assertEqual((self.out / "image-02.png").read_bytes(), FRONT)
            self.assertEqual(result["status"], "needs-review")
            self.assertNotIn(b"example-only", b"".join(p.read_bytes() for p in self.out.iterdir()))

    def test_no_retry_after_transport_failure(self):
        with patch("gemini.http.client.HTTPSConnection") as factory:
            conn = factory.return_value
            conn.request.side_effect = TimeoutError("example-only")
            self.assertIn(
                "Uncertain",
                self.cli(
                    "gemini",
                    "--prompt",
                    self.prompt,
                    "--out",
                    self.out,
                    "--send",
                    "--allow-metered",
                    fail=True,
                ),
            )
            conn.request.assert_called_once()
            self.assertEqual(self.manifest()["status"], "incomplete")

    def test_reference_order_and_film_context(self):
        with patch("gemini.post", return_value=response(image(BASE))) as post:
            r = self.cli(
                "gemini",
                "--send",
                "--allow-metered",
                "--prompt",
                self.prompt,
                "--out",
                self.out,
                "--ref",
                f"prop={self.front}",
                "--ref",
                f"cast={self.back}",
                "--brief",
                SKILL / "examples/film-shot.json",
            )
            body = json.loads(post.call_args.args[0])
            self.assertEqual(body["input"][:2], [image(FRONT), image(BASE)])
            self.assertEqual(body["input"][-1]["text"].encode(), self.prompt.read_bytes())
            self.assertNotIn("shot", body)
            self.assertEqual([v["role"] for v in r["references"]], ["prop", "cast"])
            self.assertEqual(r["assets"][0]["width"], 5)
            self.assertIn("baseline", r["shot"]["anchors"])
            self.assertNotIn(str(self.root), json.dumps(r))
            self.assertFalse((self.out / "request.json").exists())

    def test_svg_attachment_and_text_are_separate(self):
        body = json.loads(gemini.request("Make this", [], "16:9", "2K", "high", "auto", True))
        self.assertEqual(body["response_modalities"], ["text", "image"])
        self.assertEqual(body["generation_config"]["image_config"]["task"], "svg_layering")
        self.assertNotIn("mime_type", body["response_format"])
        t = "First picture\n```xml\r\n" + SOURCE.decode() + "```\r\nEnd"
        result = self.replay(
            response(image(SVG, artwork.SVG), image(BASE), {"type": "text", "text": t}), "--svg"
        )
        self.assertEqual(len(result["assets"]), 3)
        attachment, preview, source = result["assets"]
        self.assertEqual(attachment["links"], [])
        self.assertEqual(source["links"], ["#off"])
        self.assertEqual(source["interaction"], "untested")
        self.assertEqual(preview["role"], "preview")
        self.assertEqual((self.out / source["file"]).read_bytes(), SOURCE)
        self.assertEqual((self.out / attachment["file"]).read_bytes(), SVG)
        self.assertEqual((self.out / source["origin"]).read_text(), t.replace("\r\n", "\n"))
        self.assertNotIn(b"never include", b"".join(f.read_bytes() for f in self.out.iterdir()))
        self.assertNotIn("clientAttempts", result)

    def test_nonconforming_layers_preserve_outputs(self):
        self.replay(response(image(BASE)), "--layers", "sky", "rocks", fail=True)
        self.assertIn("received 1", str(self.manifest()["issues"]))
        self.assertEqual((self.out / "image-01.png").read_bytes(), BASE)

    def test_missing_model_is_never_certified(self):
        self.replay(response(image(BASE), model=None), fail=True)
        self.assertIsNone(self.manifest()["returnedModel"])
        self.assertEqual(self.manifest()["status"], "incomplete")

    def test_invalid_data_and_unsupported_content_are_reported(self):
        bad = image(BASE)
        bad["data"] = "????"
        self.replay(response(bad, image(b"not an image"), image(BASE)), fail=True)
        r = self.manifest()
        self.assertEqual(r["status"], "incomplete")
        self.assertEqual(len(r["issues"]), 2)
        self.assertEqual((self.out / "image-03.png").read_bytes(), BASE)

    def test_local_image_tools(self):
        self.cli("stack", self.back, self.front, "--out", self.out)
        with Image.open(self.out) as stacked:
            self.assertEqual(stacked.getpixel((1, 1)), (255, 0, 0, 255))
        delta = self.cli("compare", self.back, self.out)
        self.assertEqual(delta["bounds"], [1, 1, 3, 2])
        self.assertEqual(delta["changedPixels"], 2)
        self.assertEqual(self.cli("inspect", self.front)[0]["alpha"]["partial"], 1)
        self.cli("sheet", self.front, self.back, "--out", self.root / "sheet.png")
        with Image.open(self.root / "sheet.png") as sheet:
            self.assertGreater(sheet.width, sheet.height)
        original = self.out.read_bytes()
        self.cli("sheet", self.front, "--out", self.out, fail=True)
        self.assertEqual(self.out.read_bytes(), original)

    def test_layer_failure_modes(self):
        a, b = artwork.describe(BASE), artwork.describe(FRONT)

        def issues(x, y):
            return " ".join(artwork.layer_issues([x, y], ["back", "front"]))

        self.assertIn("opaque", issues(b, a))
        self.assertIn("Duplicate", issues(a, a))
        self.assertIn("canvas", issues(a, {**b, "width": 2}))
        self.assertIn("transparent", issues(a, a))
        self.assertIn("visible", issues(a, {**b, "alpha": {"clear": 15, "bounds": None}}))
        self.assertIn("PNG", issues(a, {**b, "format": "JPEG"}))

    def test_svg_flags_are_offline_and_do_not_execute(self):
        risky = b"""<svg onload='x()'><script>x()</script><image href='data:image/png;base64,NA'/>
                <path id='p'/><path id='p'/><a href='#oops'/><style>@import 'other';</style></svg>"""
        r = artwork.describe(risky)
        self.assertEqual(r["unresolved"], ["oops"])
        self.assertTrue(
            {
                "duplicate-id",
                "event-handler",
                "active-content",
                "nonlocal-resource",
                "embedded-image",
                "active-or-external-style",
            }
            <= set(r["warnings"])
        )
        with self.assertRaises(ValueError):
            artwork.describe(b"<!DOCTYPE svg><svg/>")

    def test_references_in_guides_exist(self):
        for md in SKILL.rglob("*.md"):
            for target in re.findall(r"\]\(([^)]+)\)", md.read_text()):
                if not target.startswith("https:"):
                    self.assertTrue((md.parent / target).is_file(), target)

    def test_antigravity_native_hook(self):
        calls = []

        def fake_cli(cmd, work, env, timeout):
            calls.append(cmd)
            self.assertNotIn("GEMINI_API_KEY", env)
            self.assertNotIn("GOOGLE_API_KEY", env)
            self.assertEqual(json.loads(cmd[cmd.index("--settings") + 1]), {"useG1Credits": False})
            self.assertIn("--no-server", cmd)
            if "usage" in cmd:
                data = {"status": "SUCCESS", "command": {"data": {"groups": [{"id": "included"}]}}}
                return subprocess.CompletedProcess(cmd, 0, json.dumps(data).encode())
            self.assertIn("--disable-slash-commands", cmd)
            self.assertNotIn("--dangerously-skip-permissions", cmd)
            args = json.loads(cmd[-1].split("Arguments:\n")[-1])
            self.assertEqual(args["Prompt"].encode(), self.prompt.read_bytes())
            self.assertEqual(Path(args["ImagePaths"][0]).read_bytes(), FRONT)
            self.assertEqual(Path(args["ImagePaths"][1]).read_bytes(), BASE)
            handlers = json.loads((work / ".agents/hooks.json").read_bytes())["NanoBanana"]

            def hook(phase, name, values, result=None):
                command = shlex.split(handlers[phase][0]["hooks"][0]["command"])
                q = {
                    "hookEventName": phase,
                    "toolCall": {"id": "call1", "name": name, "args": values},
                    "result": result,
                }
                process = subprocess.run(
                    command, input=json.dumps(q).encode(), capture_output=True, check=True
                )
                return json.loads(process.stdout)

            self.assertEqual(hook("PreToolUse", "run_command", {})["decision"], "deny")
            args["Prompt"] = "unexpected edit"
            args["AspectRatio"] = "1:1"
            pre = hook("PreToolUse", "generate_image", args)
            self.assertEqual(pre["decision"], "allow")
            args.update(pre["overwrite"])
            self.assertEqual(args["Prompt"].encode(), self.prompt.read_bytes())
            self.assertEqual(args["AspectRatio"], "16:9")
            self.assertEqual(hook("PreToolUse", "generate_image", args)["decision"], "deny")
            path = work / "test artwork.png"
            path.write_bytes(BASE)
            self.assertEqual(
                hook(
                    "PostToolUse",
                    "generate_image",
                    args,
                    "Duration: 4s\nGenerated image is saved at " + str(path) + ".",
                ),
                {},
            )
            return subprocess.CompletedProcess(
                cmd, 0, b'{"response":"Unsupported agent claim: Nano Banana 3"}'
            )

        with (
            patch("agy_client.shutil.which", return_value="/fake/agy"),
            patch("agy_client.invoke", side_effect=fake_cli),
        ):
            r = self.cli(
                "agy",
                "--prompt",
                self.prompt,
                "--out",
                self.out,
                "--ref",
                f"cast={self.front}",
                "--ref",
                f"prop={self.back}",
                "--send",
            )
        self.assertEqual(len(calls), 2)  # one usage query, one generation attempt
        self.assertIsNone(r["returnedModel"])
        self.assertEqual(r["toolPromptSHA256"], hashlib.sha256(self.prompt.read_bytes()).hexdigest())
        self.assertEqual((self.out / "image-01.png").read_bytes(), BASE)
        self.assertIn(
            "shot",
            self.cli("agy", "--prompt", self.prompt, "--brief", SKILL / "examples/film-shot.json"),
        )

    def test_unavailable_quota_never_triggers_a_generation(self):
        with (
            patch("agy_client.shutil.which", return_value="/fake/agy"),
            patch("agy_client.invoke") as cli,
        ):
            cli.return_value = subprocess.CompletedProcess([], 1, b"{}")
            message = self.cli("agy", "--send", "--prompt", self.prompt, "--out", self.out, fail=True)
            self.assertIn("subscription", message)
            cli.assert_called_once()
            self.assertIn("usage", cli.call_args.args[0])

    def test_hook_rejects_unexpected_reference_and_faulty_receipt(self):
        fields = {"prompt": "hills", "aspectratio": "4:3", "imagepaths": [], "imagename": "picture"}
        (self.root / "expected.json").write_text(json.dumps(fields))
        tool = {"name": "generate_image", "id": "a", "args": dict(fields, imagepaths=["other.png"])}
        pre = {"hookEventName": "PreToolUse", "toolCall": tool}
        self.assertEqual(agy_hook.guard(self.root, pre)["decision"], "deny")
        tool["args"] = fields
        self.assertEqual(agy_hook.guard(self.root, pre)["decision"], "allow")
        agy_hook.guard(
            self.root,
            {
                "hookEventName": "PostToolUse",
                "toolCall": dict(tool, id="b"),
                "error": "503 No capacity for gemini-nano-banana-3",
            },
        )
        observed = json.loads((self.root / "observed.json").read_bytes())
        self.assertFalse(observed["match"])
        self.assertTrue(observed["error"])
        self.assertEqual(observed["mentionedModels"], [gemini.MODEL])

    def test_malformed_hook_fails_closed(self):
        guard = Path(agy_hook.__file__)
        result = subprocess.run(
            [sys.executable, "-I", str(guard), str(self.root)],
            input=b"bad",
            capture_output=True,
            check=True,
        )
        self.assertEqual(json.loads(result.stdout)["decision"], "deny")

    def test_native_tool_paths_cannot_substitute_other_files(self):
        def fake_cli(cmd, work, env, timeout):
            observed = {
                "error": False,
                "match": True,
                "paths": [str(self.front)],
                "mentionedModels": [],
                "promptSHA256": artwork.digest(self.prompt.read_bytes()),
            }
            (work.parent / "observed.json").write_text(json.dumps(observed))
            return subprocess.CompletedProcess(cmd, 0, b"{}")

        with (
            patch("agy_client.shutil.which", return_value="/fake/agy"),
            patch("agy_client.eligible", return_value=True),
            patch("agy_client.invoke", side_effect=fake_cli),
        ):
            self.assertIn(
                "location",
                self.cli("agy", "--prompt", self.prompt, "--out", self.out, "--send", fail=True),
            )
        self.assertEqual(self.manifest()["assets"], [])

    def test_compare_fixed_region_counts_in_frame_coordinates(self):
        same = self.cli("compare", self.front, self.front, "--box", 1, 0, 3, 2, "--expect-same")
        self.assertEqual(same["changedPixels"], 0)
        self.assertIsNone(same["bounds"])
        self.cli("stack", self.back, self.front, "--out", self.out)
        self.cli("compare", self.back, self.out, "--box", 3, 1, 5, 2, "--expect-same")
        difference = self.cli("compare", self.back, self.out, "--box", 2, 1, 5, 2)
        self.assertEqual(difference["bounds"], [2, 1, 3, 2])
        self.assertEqual(difference["changedPixels"], 1)
        self.cli("compare", self.back, self.out, "--box", 2, 1, 5, 2, "--expect-same", fail=True)
        for box in [[0, 0, 6, 3], [2, 1, 2, 3], [1, -1, 2, 3]]:
            self.cli("compare", self.back, self.back, "--box", *box, fail=True)

    def test_untrusted_markup_preserved_as_text(self):
        raw = SVG.replace(b"</svg>", b"<script>bad</script></svg>")
        self.replay(response(image(raw, artwork.SVG)), "--svg", fail=True)
        f = self.manifest()["assets"][0]
        self.assertTrue(f["reviewOnly"])
        self.assertEqual(f["file"], "image-01.svg.txt")
        self.assertEqual((self.out / f["file"]).read_bytes(), raw)

    def test_redirect_is_an_error_and_never_followed(self):
        with patch("gemini.http.client.HTTPSConnection") as factory:
            conn = factory.return_value
            conn.getresponse.return_value.status = 307
            msg = self.cli(
                "gemini",
                "--prompt",
                self.prompt,
                "--out",
                self.out,
                "--send",
                "--allow-metered",
                fail=True,
            )
            self.assertIn("307", msg)
            factory.assert_called_once()
            conn.request.assert_called_once()
            self.assertEqual(self.manifest()["httpStatus"], 307)

    def test_transparent_result_needs_empty_and_visible_pixels(self):
        with patch("gemini.post", return_value=response(image(BASE))):
            self.cli(
                "gemini",
                "--prompt",
                self.prompt,
                "--out",
                self.out,
                "--send",
                "--allow-metered",
                "--background",
                "transparent",
                fail=True,
            )
            self.assertIn("transparent ground", str(self.manifest()["issues"]))

    def test_malformed_replay_does_not_report_success(self):
        self.replay(b"[]", fail=True)
        self.assertEqual(self.manifest()["status"], "incomplete")
        self.assertNotIn("clientAttempts", self.manifest())
