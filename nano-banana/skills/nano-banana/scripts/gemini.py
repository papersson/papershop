"""Gemini Interactions API. One POST, no client-side retries or redirects."""

import base64
import http.client
import json
import re
import ssl
import time

from artwork import MAX_BYTES, RASTER, SVG, digest

MODEL = "gemini-nano-banana-3"
HOST = "generativelanguage.googleapis.com"
ENDPOINT = "/v1beta/interactions"
REVISION = "2026-05-20"


def request(prompt, refs, aspect, size, thinking, background, svg):
    inputs = [
        {"type": "image", "mime_type": mime, "data": base64.b64encode(data).decode("ascii")}
        for mime, data in refs
    ]
    if inputs:
        inputs.append({"type": "text", "text": prompt})
    body = {"model": MODEL, "input": inputs or prompt, "stream": False, "store": False}
    if svg:
        if background != "auto":
            raise ValueError("Background selection applies only to raster requests")
        body["response_modalities"] = ["text", "image"]
        body["generation_config"] = {
            "image_config": {"task": "svg_layering"},
            "thinking_level": thinking,
        }
        body["response_format"] = {"type": "image", "aspect_ratio": aspect, "image_size": size}
    else:
        body["generation_config"] = {"thinking_level": thinking}
        body["response_format"] = {
            "type": "image",
            "background": background,
            "aspect_ratio": aspect,
            "image_size": size,
            "mime_type": "image/png",
        }
    return (json.dumps(body, ensure_ascii=False, indent=2) + "\n").encode()


def post(body, key, report):
    start = time.monotonic()
    conn = http.client.HTTPSConnection(HOST, timeout=600, context=ssl.create_default_context())
    try:
        conn.request(
            "POST",
            ENDPOINT,
            body,
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json",
                "x-goog-api-key": key,
                "Api-Revision": REVISION,
            },
        )
        result = conn.getresponse()
        report["httpStatus"] = result.status
        raw = result.read(4 * MAX_BYTES + 1) if result.status == 200 else b""
    except (OSError, http.client.HTTPException, ValueError) as exc:
        # HTTP exceptions can include a request header value. Never echo one.
        raise RuntimeError(
            f"Uncertain request outcome ({type(exc).__name__}). Check usage first."
        ) from None
    else:
        if result.status != 200:
            raise ValueError(
                f"Gemini returned HTTP {result.status}. Check usage before any new request."
            )
        if len(raw) > 4 * MAX_BYTES:
            raise ValueError("Response too large. Do not retry automatically.")
        if key.encode() in raw:
            raise ValueError("Unexpected credential in response. No output saved.")
        return raw
    finally:
        conn.close()
        report["elapsedSeconds"] = round(time.monotonic() - start, 3)


def svg_sources(text):
    """Preserve exact code bytes, including line endings, from complete final-text blocks."""
    fences = re.compile(
        r"^```(?:xml|svg)?[ \t]*\r?\n(.*?)^```[ \t]*\r?$", re.DOTALL | re.MULTILINE | re.IGNORECASE
    )
    for code in fences.findall(text) or [text]:
        if re.match(r"\s*(?:<\?xml[^>]*>\s*)?<svg(?:\s|>)", code) and code.rstrip().endswith("</svg>"):
            yield code.encode()


def unpack(raw, folder, report, save):
    data = json.loads(raw)
    if not isinstance(data, dict) or not isinstance(data.get("steps"), list):
        raise TypeError("Expected a Gemini Interactions response with steps")
    report["responseSHA256"] = digest(raw)
    report["returnedModel"] = data.get("model")
    report["providerStatus"] = data.get("status")
    if data.get("usage") is not None:
        report["usage"] = data["usage"]
    issues = report["issues"]
    if data.get("model") != MODEL:
        issues.append("Requested image model is not confirmed by this response")
    if data.get("status") != "completed":
        issues.append("No completed Gemini interaction")
    image_no = text_no = code_no = 0
    for step in data["steps"]:
        if not isinstance(step, dict) or step.get("type") != "model_output":
            continue
        if not isinstance(step.get("content"), list):
            issues.append("Unreadable model output")
            continue
        for part in step["content"]:
            if not isinstance(part, dict):
                issues.append("Unreadable response part")
                continue
            if part.get("type") == "image":
                image_no += 1
                mime = str(part.get("mime_type", "")).split(";")[0].lower().strip()
                suffix = {**{v: k.lower() for k, v in RASTER.items()}, SVG: "svg"}.get(mime)
                if not suffix or not part.get("data"):
                    issues.append(f"No supported inline data for image {image_no}")
                    continue
                try:
                    image = base64.b64decode(part["data"], validate=True)
                except (TypeError, ValueError):
                    issues.append(f"Invalid base64 for image {image_no}")
                    continue
                save(f"image-{image_no:02d}.{suffix}", image, mime, "image attachment")
            elif part.get("type") == "text":
                text_no += 1
                text = part.get("text")
                if not isinstance(text, str):
                    issues.append("Unreadable response text")
                    continue
                filename = f"response-{text_no:02d}.txt"
                (folder / filename).write_bytes(text.encode())
                report.setdefault("textFiles", []).append(filename)
                for code in svg_sources(text):
                    code_no += 1
                    save(f"source-{code_no:02d}.svg", code, SVG, filename)
    if not image_no and not code_no:
        issues.append("No image or SVG source in final model output")
