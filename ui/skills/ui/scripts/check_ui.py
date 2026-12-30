#!/usr/bin/env python3
"""Render a UI page or URL in headless Chromium across desktop light, desktop dark,
and 390x844 coarse-pointer mobile states, capture optional PNG screenshots, and run
deterministic ergonomic and anti-slop floor checks.

Standard library only; safe to run with `python3 -I`.
"""
import argparse
import base64
import hashlib
import json
import os
import platform
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from contextlib import contextmanager
from pathlib import Path

NO_BROWSER = (
    "no headless browser found: install Chromium or Google Chrome, "
    "or set UI_CHROME to the browser executable"
)

VIEWPORTS = (
    ("desktop-light", 1280, 840, False, "light"),
    ("desktop-dark", 1280, 840, False, "dark"),
    ("mobile-390", 390, 844, True, "light"),
)


def find_chrome():
    """Locate a headless-capable Chromium/Chrome binary without disturbing personal sessions."""
    for env_key in ("UI_CHROME", "AGENT_BROWSER_EXECUTABLE_PATH", "WALK_CHROME"):
        val = os.environ.get(env_key)
        if val and os.path.isfile(os.path.expanduser(val)):
            return os.path.expanduser(val)

    system = platform.system()
    candidates = []
    if system == "Darwin":
        # Prefer standalone Chrome for Testing / Chromium before personal Google Chrome.app
        candidates.extend([
            "/Applications/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing",
            "/Applications/Chromium.app/Contents/MacOS/Chromium",
            "~/Applications/Chromium.app/Contents/MacOS/Chromium",
        ])
        pw_cache = Path.home() / "Library/Caches/ms-playwright"
        if pw_cache.is_dir():
            for match in sorted(pw_cache.glob("chromium-*/chrome-mac*/Chromium.app/Contents/MacOS/Chromium"), reverse=True):
                candidates.append(str(match))
        candidates.extend([
            "chromium",
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            "~/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
        ])
    elif system == "Windows":
        candidates.extend([
            "chrome",
            "msedge",
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        ])
    else:
        candidates.extend([
            "chromium",
            "chromium-browser",
            "google-chrome",
            "google-chrome-stable",
            "chrome",
            "microsoft-edge",
        ])
        pw_cache = Path.home() / ".cache/ms-playwright"
        if pw_cache.is_dir():
            for match in sorted(pw_cache.glob("chromium-*/chrome-linux/chrome"), reverse=True):
                candidates.append(str(match))

    for item in candidates:
        if "/" in item or "\\" in item:
            expanded = os.path.expanduser(item)
            if os.path.isfile(expanded):
                return expanded
        else:
            found = shutil.which(item)
            if found:
                return found
    return None


class CDPClient:
    """Minimal RFC 6455 WebSocket client over 127.0.0.1 for Chrome DevTools Protocol."""

    def __init__(self, ws_url, timeout=20.0):
        parsed = urllib.parse.urlparse(ws_url)
        host = parsed.hostname or "127.0.0.1"
        port = parsed.port
        path = parsed.path or "/"
        if parsed.query:
            path += "?" + parsed.query

        self.sock = socket.create_connection((host, port), timeout=timeout)
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        handshake = (
            f"GET {path} HTTP/1.1\r\n"
            f"Host: {host}:{port}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n"
        )
        self.sock.sendall(handshake.encode("ascii"))
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise RuntimeError("CDP WebSocket handshake closed prematurely")
            buf += chunk
            if len(buf) > 65536:
                raise RuntimeError("CDP WebSocket handshake header exceeded limit")
        header, self._rx = buf.split(b"\r\n\r\n", 1)
        if b"101" not in header.splitlines()[0]:
            raise RuntimeError(f"CDP WebSocket handshake rejected: {header.splitlines()[0]!r}")
        expected = base64.b64encode(
            hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode("ascii")).digest()
        )
        if expected.lower() not in header.lower():
            raise RuntimeError("CDP WebSocket Sec-WebSocket-Accept mismatch")
        self._next_id = 0
        self.events = []

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass

    def _read_exact(self, n):
        while len(self._rx) < n:
            chunk = self.sock.recv(max(65536, n - len(self._rx)))
            if not chunk:
                raise ConnectionError("CDP WebSocket closed while reading frame")
            self._rx += chunk
        out, self._rx = self._rx[:n], self._rx[n:]
        return out

    def _recv_message(self):
        fragments = []
        while True:
            b0, b1 = self._read_exact(2)
            fin = bool(b0 & 0x80)
            opcode = b0 & 0x0F
            masked = bool(b1 & 0x80)
            length = b1 & 0x7F
            if length == 126:
                length = struct.unpack("!H", self._read_exact(2))[0]
            elif length == 127:
                length = struct.unpack("!Q", self._read_exact(8))[0]
            if length > 64 * 1024 * 1024:
                raise RuntimeError("CDP frame exceeded 64 MiB limit")
            mask_key = self._read_exact(4) if masked else None
            payload = self._read_exact(length)
            if mask_key:
                payload = bytes(b ^ mask_key[i & 3] for i, b in enumerate(payload))
            if opcode == 0x8:
                raise ConnectionError("CDP WebSocket closed by browser")
            if opcode == 0x9:
                self._send_frame(0xA, payload)
                continue
            if opcode == 0xA:
                continue
            fragments.append(payload)
            if fin:
                return b"".join(fragments).decode("utf-8")

    def _send_frame(self, opcode, payload_bytes):
        mask = os.urandom(4)
        header = bytearray([0x80 | opcode])
        n = len(payload_bytes)
        if n < 126:
            header.append(0x80 | n)
        elif n < 65536:
            header.append(0x80 | 126)
            header.extend(struct.pack("!H", n))
        else:
            header.append(0x80 | 127)
            header.extend(struct.pack("!Q", n))
        header.extend(mask)
        masked = bytes(b ^ mask[i & 3] for i, b in enumerate(payload_bytes))
        self.sock.sendall(bytes(header) + masked)

    def call(self, method, params=None):
        self._next_id += 1
        req_id = self._next_id
        msg = {"id": req_id, "method": method}
        if params is not None:
            msg["params"] = params
        self._send_frame(0x1, json.dumps(msg).encode("utf-8"))
        for _ in range(10000):
            raw = self._recv_message()
            data = json.loads(raw)
            if data.get("id") == req_id:
                if "error" in data:
                    raise RuntimeError(f"CDP {method} error: {data['error']}")
                return data.get("result", {})
            if "method" in data:
                self.events.append(data)
        raise RuntimeError(f"CDP {method} timed out after 10000 events")


AUDIT_JS = r"""
(() => {
  const mode = __MODE_JSON__;
  const errors = [];
  const warnings = [];

  const canvas = document.createElement('canvas');
  canvas.width = 1;
  canvas.height = 1;
  const ctx = canvas.getContext('2d', { willReadFrequently: true });

  function parseColor(str, scheme) {
    if (!str || str === 'transparent' || str === 'rgba(0, 0, 0, 0)') return [0, 0, 0, 0];
    ctx.clearRect(0, 0, 1, 1);
    ctx.fillStyle = scheme === 'dark' ? '#000000' : '#ffffff';
    ctx.clearRect(0, 0, 1, 1);
    ctx.fillStyle = str;
    ctx.fillRect(0, 0, 1, 1);
    const d = ctx.getImageData(0, 0, 1, 1).data;
    return [d[0], d[1], d[2], d[3] / 255];
  }

  function blend(fg, bg) {
    const a = fg[3] + bg[3] * (1 - fg[3]);
    if (a <= 0) return [255, 255, 255, 0];
    return [
      (fg[0] * fg[3] + bg[0] * bg[3] * (1 - fg[3])) / a,
      (fg[1] * fg[3] + bg[1] * bg[3] * (1 - fg[3])) / a,
      (fg[2] * fg[3] + bg[2] * bg[3] * (1 - fg[3])) / a,
      a
    ];
  }

  function relLum(rgb) {
    const chan = rgb.slice(0, 3).map(v => {
      const s = v / 255;
      return s <= 0.04045 ? s / 12.92 : Math.pow((s + 0.055) / 1.055, 2.4);
    });
    return 0.2126 * chan[0] + 0.7152 * chan[1] + 0.0722 * chan[2];
  }

  function contrastRatio(c1, c2) {
    const l1 = relLum(c1);
    const l2 = relLum(c2);
    return (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
  }

  function describe(el) {
    const tag = el.tagName.toLowerCase();
    const id = el.id ? '#' + el.id : '';
    const cls = (typeof el.className === 'string' && el.className.trim())
      ? '.' + el.className.trim().split(/\s+/).slice(0, 2).join('.')
      : '';
    const label = tag === 'select' ? el.selectedOptions[0]?.label : el.innerText || el.textContent;
    const txt = (label || '').replace(/\s+/g, ' ').trim().slice(0, 42);
    return `${tag}${id}${cls}` + (txt ? ` (${JSON.stringify(txt)})` : '');
  }

  function isHiddenOrInert(el) {
    let cur = el;
    while (cur && cur.nodeType === 1) {
      if (cur.inert || cur.getAttribute('aria-hidden') === 'true') return true;
      const cs = getComputedStyle(cur);
      if (cs.display === 'none' || cs.visibility === 'hidden') return true;
      cur = cur.parentElement;
    }
    return false;
  }

  function effectiveOpacity(el) {
    let op = 1;
    let cur = el;
    while (cur && cur.nodeType === 1) {
      op *= parseFloat(getComputedStyle(cur).opacity || '1');
      cur = cur.parentElement;
    }
    return op;
  }

  // Transparent pages use the browser's Canvas color for the document's actual scheme.
  // A detached canvas always resolves system colors as light in Chromium.
  canvas.style.cssText = 'display:none !important; color-scheme:inherit !important; color:Canvas !important';
  document.documentElement.appendChild(canvas);
  const base = parseColor(getComputedStyle(canvas).color, mode.scheme);
  canvas.remove();

  function effectiveBg(el) {
    const chain = [];
    let cur = el;
    while (cur && cur.nodeType === 1) {
      chain.push(cur);
      cur = cur.parentElement;
    }
    let acc = base;
    for (let i = chain.length - 1; i >= 0; i--) {
      const cs = getComputedStyle(chain[i]);
      if (cs.backgroundImage && cs.backgroundImage !== 'none') {
        const m = cs.backgroundImage.match(/rgba?\([^)]+\)|#[0-9a-fA-F]{3,8}|oklch\([^)]+\)|oklab\([^)]+\)/);
        if (m) {
          const gc = parseColor(m[0], mode.scheme);
          if (gc[3] > 0) acc = blend(gc, acc);
        }
      }
      const c = parseColor(cs.backgroundColor, mode.scheme);
      if (c[3] > 0) acc = blend(c, acc);
    }
    return acc;
  }

  // 1. Horizontal overflow and mobile viewport zoom-out check
  const docW = document.documentElement.scrollWidth;
  const winW = window.innerWidth;
  if (mode.expectedWidth && Math.abs(winW - mode.expectedWidth) > 2) {
    errors.push(`viewport scaled to ${winW}px instead of ${mode.expectedWidth}px (check <meta name="viewport"> and min-width: 0 on grid/flex tracks)`);
  } else if (docW > winW + 1) {
    errors.push(`horizontal overflow: document scrollWidth is ${docW}px at ${winW}px viewport`);
  }

  // 1b. Author CSS display overriding HTML [hidden]
  for (const hEl of document.querySelectorAll('[hidden]')) {
    let ancHidden = false;
    let p = hEl.parentElement;
    while (p && p.nodeType === 1) {
      const pcs = getComputedStyle(p);
      if (pcs.display === 'none' || pcs.visibility === 'hidden') { ancHidden = true; break; }
      p = p.parentElement;
    }
    if (!ancHidden && getComputedStyle(hEl).display !== 'none') {
      errors.push(`author CSS display overrides [hidden] attribute on ${describe(hEl)}; add [hidden] { display: none !important }`);
    }
  }

  // 1c. Mobile sub-16px text-entry inputs (checked even inside initially collapsed [hidden]/inert disclosures)
  if (mode.mobile) {
    for (const field of document.querySelectorAll('input, textarea, select')) {
      if (field.disabled) continue;
      if (field.tagName === 'INPUT' && ['radio', 'checkbox', 'range', 'button', 'submit', 'reset', 'color', 'file', 'hidden'].includes((field.type || 'text').toLowerCase())) {
        continue;
      }
      let ancNone = false;
      let p = field;
      while (p && p.nodeType === 1) {
        if (p.hasAttribute('aria-hidden') && p.getAttribute('aria-hidden') === 'true') { ancNone = true; break; }
        p = p.parentElement;
      }
      if (ancNone) continue;
      const fs = parseFloat(getComputedStyle(field).fontSize || '16');
      if (fs < 16) {
        errors.push(`mobile input font-size is ${fs}px (<16px triggers mobile browser auto-zoom): ${describe(field)}`);
      }
    }
  }

  // 2. aria-hidden removes content from the accessibility tree, not the Tab order.
  // A candidate can redirect focus. Only the opt-in keyboard pass observes stops.
  const focusables = document.querySelectorAll(
    'a[href], button, input, select, textarea, summary, iframe, audio[controls], video[controls], [tabindex], [contenteditable]'
  );
  for (const el of focusables) {
    const editingHost = el.isContentEditable && !el.parentElement?.isContentEditable && !el.hasAttribute('tabindex');
    if (el.tabIndex < 0 && !editingHost) continue;
    if (el.matches(':disabled') || el.closest('[inert]')) continue;
    const style = getComputedStyle(el);
    // Closed details can retain client rectangles even though their contents can't be tabbed to.
    if (style.interactivity === 'inert' || style.visibility !== 'visible' ||
        !(el.checkVisibility?.() ?? el.getClientRects().length)) continue;
    if (el.closest('[aria-hidden="true" i]')) {
      if (!mode.tabOrder) {
        warnings.push(`possible Tab stop hidden by aria-hidden: ${describe(el)} (verify with Tab on a test page)`);
      }
      continue;
    }
    let anc = el.parentElement;
    while (anc && anc !== document.body && anc !== document.documentElement) {
      if (anc.tagName === 'LABEL') { anc = anc.parentElement; continue; }
      const cs = getComputedStyle(anc);
      const rect = anc.getBoundingClientRect();
      const zeroClipped = (rect.height === 0 || rect.width === 0) && (cs.overflowY === 'hidden' || cs.overflowY === 'clip' || cs.overflow === 'hidden');
      if (parseFloat(cs.opacity || '1') === 0 || zeroClipped) {
        errors.push(`focus trap in hidden container: ${describe(el)} remains focusable inside ${describe(anc)} without inert or visibility:hidden`);
        break;
      }
      anc = anc.parentElement;
    }
  }

  // SVG font-size is in local units. A responsive viewBox can shrink a perfectly
  // ordinary label to half its intended size. Check visible ink even in charts
  // hidden from assistive technology in favor of a separate text alternative.
  const smallLabels = new Set();
  for (const el of document.querySelectorAll('svg text, svg tspan, svg textPath')) {
    if (!(el instanceof SVGTextContentElement)) continue;
    const label = el.closest('text');
    if (!label || smallLabels.has(label)) continue;
    if (![...el.childNodes].some(n => n.nodeType === 3 && n.nodeValue.trim())) continue;
    const cs = getComputedStyle(el);
    if (cs.visibility !== 'visible' || effectiveOpacity(el) < 0.25) continue;
    const rect = el.getBoundingClientRect();
    if (!rect.width || !rect.height) continue;
    const m = el.getScreenCTM();
    if (!m) continue;
    // Length of the local em's height vector in viewport CSS pixels, including rotation.
    const scale = cs.writingMode.startsWith('horizontal') ? Math.hypot(m.c, m.d) : Math.hypot(m.a, m.b);
    const size = parseFloat(cs.fontSize) * scale;
    if (size > 0 && size < 10) {
      warnings.push(`small SVG label (~${size.toFixed(1)}px after scaling): ${describe(el)}`);
      smallLabels.add(label);
      if (smallLabels.size === 3) break;
    }
  }

  // 3. Walk visible HTML elements for contrast, truncation, mobile ergonomics, emoji-in-chrome, nesting
  const emojiRe = /\p{Extended_Pictographic}/u;
  const chromeTags = new Set(['BUTTON', 'A', 'H1', 'H2', 'H3', 'NAV', 'SUMMARY', 'LABEL']);
  const primaryTextTags = new Set(['H1', 'H2', 'H3', 'H4', 'P', 'BUTTON', 'LABEL', 'LI', 'TD', 'TH']);

  let contrastFailures = 0;
  let truncationHits = 0;
  let pinchedHits = 0;
  let deepNestHits = 0;

  function hasBoxVisual(el, cs) {
    const bg = parseColor(cs.backgroundColor, mode.scheme);
    const sides = ['Top', 'Right', 'Bottom', 'Left'].filter(
      side => parseFloat(cs[`border${side}Width`] || '0') >= 0.5 && parseColor(cs[`border${side}Color`], mode.scheme)[3] > 0.03
    );
    const fourSidedBorder = sides.length === 4;
    const hasShadow = cs.boxShadow && cs.boxShadow !== 'none';
    const radius = parseFloat(cs.borderTopLeftRadius || '0');
    return fourSidedBorder || hasShadow || (radius > 0 && (sides.length > 0 || bg[3] > 0.03));
  }

  const allEls = document.querySelectorAll('body *');
  for (const el of allEls) {
    if (el instanceof SVGElement) continue;
    if (isHiddenOrInert(el)) continue;
    const rect = el.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) continue;
    const op = effectiveOpacity(el);
    if (op < 0.25) continue;
    const cs = getComputedStyle(el);

    // Direct text check
    let directText = '';
    for (const node of el.childNodes) {
      if (node.nodeType === 3) directText += node.nodeValue;
    }
    directText = directText.replace(/\s+/g, ' ').trim();

    if (directText && chromeTags.has(el.tagName) && emojiRe.test(directText)) {
      warnings.push(`emoji in UI chrome: ${describe(el)}`);
    }

    // Contrast check on direct readable text (skip disabled controls)
    const isDisabled = el.matches(':disabled, [aria-disabled="true"]') || el.closest('[disabled], [aria-disabled="true"]');
    if (directText && /[\p{L}\p{N}]/u.test(directText) && !isDisabled && op >= 0.8 && contrastFailures < 6) {
      const bg = effectiveBg(el);
      const fg = blend(parseColor(cs.color, mode.scheme), bg);
      const ratio = contrastRatio(fg, bg);
      const fontSize = parseFloat(cs.fontSize || '16');
      const fontWeight = parseInt(cs.fontWeight || '400', 10) || 400;
      // 18pt regular or 14pt bold at 96 CSS px per inch. Compare before rounding.
      const isLarge = fontSize >= 24 || (fontSize >= 14 * 96 / 72 && fontWeight >= 700);
      const minRatio = isLarge ? 3 : 4.5;
      if (ratio < 1.5) {
        errors.push(`invisible text (${ratio.toFixed(2)}:1 contrast): ${describe(el)}`);
        contrastFailures++;
      } else if (ratio < minRatio) {
        const rounded = ratio.toFixed(2);
        const reading = Number(rounded) >= minRatio
          ? `just below ${minRatio}:1`
          : `${rounded}:1, target >=${minRatio}:1`;
        warnings.push(`low text contrast (${reading}): ${describe(el)}`);
        contrastFailures++;
      }
    }

    // Closed selects can clip their own value without overflowing the document. Allow
    // the full content width here, since the native arrow varies between platforms.
    if (el.tagName === 'SELECT' && !el.multiple && el.size <= 1 && el.selectedOptions.length &&
        cs.writingMode === 'horizontal-tb' && cs.textTransform === 'none' && cs.font &&
        cs.textIndent === '0px' && op >= 0.8 && truncationHits < 6) {
      ctx.font = cs.font;
      ctx.letterSpacing = cs.letterSpacing === 'normal' ? '0px' : cs.letterSpacing;
      const available = el.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
      const needed = ctx.measureText(el.selectedOptions[0].label).width;
      if (needed > available + 2) {
        warnings.push(`selected option may be clipped (~${Math.round(needed)}px in ${Math.round(available)}px): ${describe(el)}`);
        truncationHits++;
      }
    }

    // Text can spill into a neighboring choice while the page itself still fits.
    if (el.tagName === 'LABEL' && directText && ['radio', 'checkbox'].includes(el.control?.type) &&
        parseFloat(cs.borderLeftWidth) && parseFloat(cs.borderRightWidth) && truncationHits < 6) {
      const range = new Range();
      const outside = [...el.childNodes].some(node => {
        if (node.nodeType !== Node.TEXT_NODE || !node.data.trim()) return false;
        range.setStart(node, node.data.length - node.data.trimStart().length);
        range.setEnd(node, node.data.trimEnd().length);
        return [...range.getClientRects()].some(r => r.left < rect.left - 2 || r.right > rect.right + 2);
      });
      if (outside) {
        warnings.push(`choice text extends outside its label: ${describe(el)}`);
        truncationHits++;
      }
    }

    // Artificial prose truncation check
    const clipsX = (cs.overflowX === 'hidden' || cs.overflowX === 'clip') && cs.textOverflow === 'ellipsis';
    const lineClamp = cs.webkitLineClamp && cs.webkitLineClamp !== 'none' && parseInt(cs.webkitLineClamp, 10) > 0;
    const isClippedX = clipsX && (el.scrollWidth > el.clientWidth + 2);
    const isClippedY = lineClamp && (el.scrollHeight > el.clientHeight + 3);
    if ((isClippedX || isClippedY) && truncationHits < 6) {
      const hasEscape = Boolean(el.getAttribute('title') || el.getAttribute('aria-label'));
      if (primaryTextTags.has(el.tagName) || !hasEscape) {
        errors.push(`artificially truncated text without full visibility: ${describe(el)}`);
      } else {
        warnings.push(`truncated secondary text: ${describe(el)}`);
      }
      truncationHits++;
    } else if (
      directText.length > 24 &&
      /(?:[a-zA-Z]{3,})(?:\.\.\.|\u2026)$/.test(directText) &&
      !/(?:Loading|Saving|Copying|Searching|Generating|Connecting|Filling)(?:\.\.\.|\u2026)$/i.test(directText) &&
      el.tagName !== 'CODE' && el.tagName !== 'PRE' &&
      truncationHits < 6
    ) {
      warnings.push(`hardcoded trailing ellipsis on prose: ${describe(el)}`);
      truncationHits++;
    }

    // Nested card depth and concentric radius check (desktop-light pass only to avoid duplicate warnings)
    if (mode.name === 'desktop-light' && hasBoxVisual(el, cs) && el.tagName !== 'BUTTON' && el.tagName !== 'INPUT' && el.tagName !== 'LABEL') {
      let boxDepth = 1;
      let p = el.parentElement;
      let nearestBox = null;
      while (p && p !== document.body) {
        const pcs = getComputedStyle(p);
        if (hasBoxVisual(p, pcs) && p.tagName !== 'MAIN') {
          if (!nearestBox) nearestBox = p;
          boxDepth++;
        }
        p = p.parentElement;
      }
      if (boxDepth >= 3 && deepNestHits < 3) {
        warnings.push(`3+ nested bordered/shadowed containers around ${describe(el)}; flatten passive layers`);
        deepNestHits++;
      }
      if (nearestBox && pinchedHits < 3) {
        const rChild = parseFloat(cs.borderTopLeftRadius || '0');
        const pcs = getComputedStyle(nearestBox);
        const rParent = parseFloat(pcs.borderTopLeftRadius || '0');
        const pad = parseFloat(pcs.paddingTop || '0');
        if (rChild < 200 && rParent < 200 && pad >= 4 && pad <= 20 && rChild >= rParent && rParent >= 8) {
          warnings.push(`pinched nested border-radius (${rChild}px inside ${rParent}px with ${pad}px padding) on ${describe(el)}`);
          pinchedHits++;
        }
      }
    }

    // Mobile coarse-pointer tap-target checks (inputs font-size already checked globally in 1c)
    if (mode.mobile) {
      const isTapControl =
        el.matches('button, a[href], summary, [role="button"], [role="switch"], [role="tab"], [role="radio"], input[type="range"]') ||
        (el.tagName === 'LABEL' && el.querySelector('input[type="radio"], input[type="checkbox"]')) ||
        (el.tagName === 'SELECT' && parseFloat(cs.opacity || '1') > 0.05);
      if (isTapControl) {
        const h = Math.round(rect.height);
        const w = Math.round(rect.width);
        if (h < 30 || w < 30) {
          errors.push(`undersized mobile tap target (${w}x${h}px): ${describe(el)}`);
        } else if (h < 40) {
          warnings.push(`compact mobile tap target (${w}x${h}px, prefer >=44px): ${describe(el)}`);
        }
      }
    }
  }

  // 3b. Opening-viewport task reachability check (warn if all body controls are pushed below the fold)
  if (mode.name === 'desktop-light' || mode.name === 'mobile-390') {
    const taskControls = [...document.querySelectorAll(
      'button, input:not([type="hidden"]), select, textarea, [role="button"], [role="switch"], [role="tab"], [role="radio"]'
    )].filter(el => !isHiddenOrInert(el) && !el.closest('nav, header.site-header'));
    if (taskControls.length > 0) {
      const anyAboveFold = taskControls.some(el => {
        const r = el.getBoundingClientRect();
        const target = (r.height > 0 && r.width > 0) ? r : (el.closest('label')?.getBoundingClientRect() || r);
        return target.height > 0 && target.top < window.innerHeight - 20 && target.bottom > 0;
      });
      if (!anyAboveFold) {
        warnings.push(`no interactive task controls visible in opening ${window.innerWidth}x${window.innerHeight} viewport; start directly in the work`);
      }
    }
  }

  // 4. Restatement eyebrow check & stylesheet motion check on first pass
  if (mode.name === 'desktop-light') {
    const headings = document.querySelectorAll('h1, h2, h3');
    const stopWords = new Set(['the', 'and', 'for', 'with', 'your', 'this', 'that', 'from', 'into', 'how', 'what', 'when', 'where', 'should']);
    for (const h of headings) {
      if (isHiddenOrInert(h)) continue;
      const prev = h.previousElementSibling;
      if (!prev || isHiddenOrInert(prev) || /^H[1-6]$/.test(prev.tagName)) continue;
      const pText = (prev.innerText || '').trim();
      const hText = (h.innerText || '').trim();
      if (pText && pText.length <= 48 && hText) {
        const pTokens = (pText.toLowerCase().match(/[a-z]{3,}/g) || []).filter(w => !stopWords.has(w));
        const hTokens = new Set((hText.toLowerCase().match(/[a-z]{3,}/g) || []).filter(w => !stopWords.has(w)));
        const shared = pTokens.filter(w => hTokens.has(w));
        if (shared.length > 0 && pTokens.length <= 6) {
          warnings.push(`eyebrow restates adjacent heading (${JSON.stringify(pText)} above ${JSON.stringify(hText)})`);
        }
      }
    }

    let transAllHits = 0;
    let easeInHits = 0;
    for (const sheet of document.styleSheets) {
      let rules;
      try { rules = sheet.cssRules; } catch (_) { continue; }
      if (!rules) continue;
      for (const rule of rules) {
        const cssText = rule.cssText || '';
        if (/transition\s*:\s*all\b/i.test(cssText) && !/transition\s*:\s*all\s+0s\b/i.test(cssText) && transAllHits < 2) {
          warnings.push(`stylesheet uses "transition: all" (${(rule.selectorText || 'rule').slice(0, 48)}); scope to specific properties`);
          transAllHits++;
        }
        if (/transition[^;]*\bease-in\b(?!-out)/i.test(cssText) && easeInHits < 2) {
          warnings.push(`stylesheet uses "ease-in" on "${(rule.selectorText || 'rule').slice(0, 48)}"; use ease-out or ease-in-out`);
          easeInHits++;
        }
      }
    }

    // Repeated instructions deserve review. A data provenance label can be essential.
    const hintRe = /\b(?:drag|click|tap|use|move|adjust)\s+(?:the|any|a)\s+(?:slider|line|button|handle|toggle|knob|controls?)\s+to\b/i;
    let hintHits = 0;
    for (const el of document.querySelectorAll('p, div, span, small, figcaption')) {
      if (isHiddenOrInert(el) || el.closest('details:not([open])')) continue;
      let txt = '';
      for (const n of el.childNodes) { if (n.nodeType === 3) txt += n.nodeValue; }
      txt = txt.replace(/\s+/g, ' ').trim();
      if (!txt || txt.length < 12) continue;
      if (hintHits < 2 && hintRe.test(txt)) {
        warnings.push(`instructional hint prose (${JSON.stringify(txt.slice(0, 60))}); make controls self-evident instead`);
        hintHits++;
      }
    }
  }

  const visibleText = (document.body ? document.body.innerText : '').replace(/\s+/g, ' ').trim();
  const wordCount = visibleText ? visibleText.split(' ').length : 0;

  return { errors, warnings, wordCount, innerWidth: window.innerWidth, innerHeight: window.innerHeight };
})()
"""

DEAD_CONTROL_CANDIDATES_JS = r"""
(() => {
  function isHiddenOrInert(el) {
    let cur = el;
    while (cur && cur.nodeType === 1) {
      if (cur.inert || cur.getAttribute('aria-hidden') === 'true') return true;
      const cs = getComputedStyle(cur);
      if (cs.display === 'none' || cs.visibility === 'hidden') return true;
      cur = cur.parentElement;
    }
    return false;
  }
  function describe(el) {
    const tag = el.tagName.toLowerCase();
    const id = el.id ? '#' + el.id : '';
    const txt = (el.innerText || el.textContent || el.getAttribute('aria-label') || '').replace(/\s+/g, ' ').trim().slice(0, 40);
    return `${tag}${id}` + (txt ? ` (${JSON.stringify(txt)})` : '');
  }
  const deadAnchors = [];
  for (const a of document.querySelectorAll('a')) {
    if (isHiddenOrInert(a)) continue;
    const href = (a.getAttribute('href') || '').trim();
    if (href === '#' || href === '' || /^javascript:\s*(void\(0\)|;)?$/i.test(href)) {
      deadAnchors.push({ desc: describe(a), el: a });
    }
  }
  const buttons = [];
  for (const b of document.querySelectorAll('button, [role="button"], [role="tab"], [role="switch"]')) {
    if (isHiddenOrInert(b)) continue;
    if (b.matches(':disabled, [aria-disabled="true"]')) continue;
    if (b.tagName === 'BUTTON' && b.form && (b.type === 'submit' || b.type === 'reset')) continue;
    if (b.tagName === 'LABEL' || b.closest('label')) continue;
    const txt = (b.innerText || b.textContent || '').trim();
    const placeholderLabel = /\b(todo|coming soon|not implemented)\b/i.test(txt);
    buttons.push({ desc: describe(b), placeholderLabel });
  }
  window.__uiAuditButtons = [...document.querySelectorAll('button, [role="button"], [role="tab"], [role="switch"]')].filter(
    b => !isHiddenOrInert(b) && !b.matches(':disabled, [aria-disabled="true"]') &&
      !(b.tagName === 'BUTTON' && b.form && (b.type === 'submit' || b.type === 'reset')) &&
      !(b.tagName === 'LABEL' || b.closest('label'))
  );
  window.__uiAuditAnchors = deadAnchors.map(x => x.el);
  return {
    buttons,
    anchors: deadAnchors.map(x => x.desc),
  };
})()
"""


def target_to_url(target):
    if re.match(r"^https?://", target, re.IGNORECASE) or target.startswith("file://"):
        return target
    path = Path(target).resolve()
    if path.is_dir():
        index = path / "index.html"
        if index.is_file():
            return index.as_uri()
        raise SystemExit(f"{path}: directory has no index.html")
    if not path.is_file():
        raise SystemExit(f"{path}: file does not exist")
    return path.as_uri()


def check_dead_controls(cdp):
    """Use CDP DOMDebugger.getEventListeners so addEventListener handlers are visible."""
    errors = []
    info = cdp.call("Runtime.evaluate", {
        "expression": DEAD_CONTROL_CANDIDATES_JS,
        "returnByValue": True,
    }).get("result", {}).get("value", {})

    interactive_types = {"click", "pointerdown", "pointerup", "mousedown", "mouseup", "keydown", "keyup", "change", "input"}

    def node_or_ancestor_has_listener(expr):
        obj = cdp.call("Runtime.evaluate", {"expression": expr}).get("result", {})
        obj_id = obj.get("objectId")
        if not obj_id:
            return False
        listeners = cdp.call("DOMDebugger.getEventListeners", {"objectId": obj_id, "depth": 1}).get("listeners", [])
        if any(l.get("type") in interactive_types for l in listeners):
            return True
        # Walk ancestors (excluding bare window; check if an app root or parent delegates clicks)
        anc_count = cdp.call("Runtime.evaluate", {
            "expression": f"(() => {{ const a = []; let p = ({expr}).parentElement; while (p) {{ a.push(p); p = p.parentElement; }} window.__uiAnc = a; return a.length; }})()",
            "returnByValue": True,
        }).get("result", {}).get("value", 0)
        for idx in range(anc_count):
            a_obj = cdp.call("Runtime.evaluate", {"expression": f"window.__uiAnc[{idx}]"}).get("result", {})
            a_id = a_obj.get("objectId")
            if not a_id:
                continue
            a_list = cdp.call("DOMDebugger.getEventListeners", {"objectId": a_id, "depth": 1}).get("listeners", [])
            if any(l.get("type") in {"click", "pointerdown", "mousedown"} for l in a_list):
                return True
        doc_obj = cdp.call("Runtime.evaluate", {"expression": "document"}).get("result", {})
        if doc_obj.get("objectId"):
            d_list = cdp.call("DOMDebugger.getEventListeners", {"objectId": doc_obj["objectId"], "depth": 1}).get("listeners", [])
            if any(l.get("type") in {"click", "pointerdown", "mousedown"} for l in d_list):
                return True
        return False

    for i, desc in enumerate(info.get("anchors", [])):
        if not node_or_ancestor_has_listener(f"window.__uiAuditAnchors[{i}]"):
            errors.append(f"inert placeholder link: {desc}")

    for i, item in enumerate(info.get("buttons", [])):
        if item.get("placeholderLabel"):
            errors.append(f"placeholder control label: {item['desc']}")
        elif not node_or_ancestor_has_listener(f"window.__uiAuditButtons[{i}]"):
            errors.append(f"decorative/inert control with no event handler: {item['desc']}")

    cdp.call("Runtime.evaluate", {"expression": "delete window.__uiAuditButtons; delete window.__uiAuditAnchors; delete window.__uiAnc;"})
    return errors


def parse_viewports(widths_arg):
    """Parse --widths WxH,... into viewport tuples. Width <= 480 enables mobile coarse emulation."""
    if not widths_arg:
        return VIEWPORTS
    out = []
    for raw in widths_arg.split(","):
        token = raw.strip().lower()
        if not token:
            continue
        m = re.match(r"^(\d+)x(\d+)(?::(light|dark))?$", token)
        if not m:
            raise SystemExit(f"invalid --widths entry {raw!r}; expected WxH or WxH:light|dark")
        w, h, scheme = int(m.group(1)), int(m.group(2)), m.group(3)
        is_mobile = w <= 480
        if scheme:
            out.append((f"{'mobile' if is_mobile else 'view'}-{w}-{scheme}", w, h, is_mobile, scheme))
        elif is_mobile:
            out.append((f"mobile-{w}", w, h, True, "light"))
        else:
            out.append((f"desktop-{w}-light", w, h, False, "light"))
            out.append((f"desktop-{w}-dark", w, h, False, "dark"))
    if not out:
        raise SystemExit("--widths produced no viewports")
    return tuple(out)


TAB_STOP_JS = r"""
async function () {
  // Give synchronous redirects and the next paint a chance to move focus.
  await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
  const hidden = '[aria-hidden="true" i]';
  let el = document.activeElement;
  if (el?.closest(hidden)) {
    // A dialog sentinel can redirect focus asynchronously (W3C ACT rule 6cfa84).
    await new Promise(resolve => setTimeout(resolve, 1000));
    el = document.activeElement;
  }
  if (!el || !document.hasFocus() || (el === document.body && el.tabIndex < 0)) return {outside: true};
  if (this.has(el)) return null;
  this.add(el);
  const name = (el.getAttribute('aria-label') || el.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 42);
  const desc = el.localName + (el.id ? '#' + el.id : '') + (name ? ' (' + name + ')' : '');
  return {desc, hidden: Boolean(el.closest(hidden))};
}
"""


def check_tab_order(cdp, warnings, limit=50):
    """Sample real forward Tab stops in the main document of a trusted test page."""
    seen = cdp.call("Runtime.evaluate", {"expression": "new WeakSet()"})["result"]["objectId"]
    stops = []
    wrapped = False
    try:
        for _ in range(limit):
            for event in ("rawKeyDown", "keyUp"):
                cdp.call("Input.dispatchKeyEvent", {
                    "type": event, "key": "Tab", "code": "Tab", "windowsVirtualKeyCode": 9,
                })
            result = cdp.call("Runtime.callFunctionOn", {
                "objectId": seen, "functionDeclaration": TAB_STOP_JS,
                "awaitPromise": True, "returnByValue": True,
            })
            if "exceptionDetails" in result:
                raise RuntimeError(f"Tab probe failed: {result['exceptionDetails']['text']}")
            stop = result["result"]["value"]
            if not stop:
                break
            if stop.get("outside"):
                # Autofocus may have started us halfway down the page. Allow one wrap.
                if wrapped:
                    break
                wrapped = True
                continue
            stops.append(stop["desc"])
            if stop["hidden"]:
                warnings.append(f"Tab reached a control hidden by aria-hidden at stop {len(stops)}: {stop['desc']}")
        else:
            warnings.append(f"Tab sample stopped at {limit} steps. Check the remaining controls manually.")
    finally:
        cdp.call("Runtime.releaseObject", {"objectId": seen})
    return stops


@contextmanager
def chromium_environment():
    """Shorten Linux socket paths without moving files outside the caller's temp directory."""
    tmp = tempfile.gettempdir()
    # Chromium adds a private directory and /SingletonSocket to the 108-byte Unix path.
    if not sys.platform.startswith("linux") or len(os.fsencode(tmp)) <= 60:
        yield None
        return
    fd = os.open(tmp, os.O_RDONLY | os.O_DIRECTORY)
    try:
        alias = f"/proc/{os.getpid()}/fd/{fd}"
        if not os.path.samefile(tmp, alias):
            raise RuntimeError("Cannot shorten Chromium's temporary socket path")
        yield dict(os.environ, TMPDIR=alias)
    finally:
        os.close(fd)


def connect_page(proc, profile, log):
    port_file = Path(profile) / "DevToolsActivePort"
    deadline = time.monotonic() + 15
    while proc.poll() is None and time.monotonic() < deadline:
        if port_file.is_file():
            lines = port_file.read_text().splitlines()
            if len(lines) >= 2:
                port = int(lines[0])
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=5) as response:
                    pages = json.load(response)
                for page in pages:
                    if page.get("type") == "page":
                        return CDPClient(page["webSocketDebuggerUrl"])
        time.sleep(0.05)
    log.seek(0)
    reason = log.read().decode(errors="replace")[-1200:].strip()
    raise RuntimeError(f"Chromium failed to open an inspectable page. {reason}")


@contextmanager
def browser_session(chrome):
    """Keep the browser, DevTools client and disposable profile together."""
    headless = "--headless" if "headless" in Path(chrome).name else "--headless=new"
    cmd = [
        chrome,
        headless,
        "--disable-gpu",
        "--hide-scrollbars",
        "--mute-audio",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-extensions",
        "--allow-file-access-from-files",
        "--remote-debugging-port=0",
        "about:blank",
    ]
    if platform.system() == "Linux":
        cmd.append("--no-sandbox")

    with tempfile.TemporaryDirectory(prefix="ui-") as profile, chromium_environment() as env:
        cmd.insert(1, f"--user-data-dir={profile}")
        with tempfile.TemporaryFile() as log:
            proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=log, env=env)
            try:
                cdp = connect_page(proc, profile, log)
                try:
                    yield cdp
                finally:
                    # Let Chromium flush and stop its profile writers before removing the directory.
                    try:
                        cdp.call("Browser.close")
                    except ConnectionError:
                        pass  # The browser can close the socket before acknowledging Browser.close.
                    finally:
                        cdp.close()
                    proc.wait(timeout=10)
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait(timeout=5)


def navigate(cdp, url):
    result = cdp.call("Page.navigate", {"url": url})
    if result.get("errorText"):
        raise RuntimeError(f"Navigation failed: {result['errorText']}")
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        state = cdp.call("Runtime.evaluate", {"expression": "document.readyState", "returnByValue": True})
        if state.get("result", {}).get("value") == "complete":
            break
        time.sleep(0.05)
    else:
        raise RuntimeError("Page did not finish loading within 15 seconds")
    cdp.call("Runtime.evaluate", {
        "expression": "new Promise(r => requestAnimationFrame(() => setTimeout(r, 60)))",
        "awaitPromise": True,
    })


def audit_target(target, shots_dir=None, chrome=None, viewports=VIEWPORTS, tab_order=False, double_text=False):
    chrome = chrome or find_chrome()
    if not chrome:
        raise RuntimeError(NO_BROWSER)

    url = target_to_url(target)
    with browser_session(chrome) as cdp:
        cdp.call("Page.enable")
        cdp.call("Runtime.enable")
        cdp.call("Log.enable")
        cdp.call("DOM.enable")

        report = {
            "url": url,
            "errors": [],
            "warnings": [],
            "viewports": {},
            "shots": {},
        }
        if double_text:
            report["textScale"] = 2

        if shots_dir:
            Path(shots_dir).mkdir(parents=True, exist_ok=True)

        for vp_idx, (vp_name, width, height, is_mobile, scheme) in enumerate(viewports):
            cdp.call("Emulation.setDeviceMetricsOverride", {
                "width": width,
                "height": height,
                "deviceScaleFactor": 2,
                "mobile": is_mobile,
            })
            cdp.call("Emulation.setTouchEmulationEnabled", {"enabled": is_mobile})
            cdp.call("Emulation.setEmulatedMedia", {
                "features": [
                    {"name": "prefers-color-scheme", "value": scheme},
                    {"name": "pointer", "value": "coarse" if is_mobile else "fine"},
                    {"name": "hover", "value": "none" if is_mobile else "hover"},
                ]
            })
            # Start fresh after an interactive or enlarged sample to avoid compounding changes.
            if vp_idx == 0 or tab_order or double_text:
                navigate(cdp, url)
            # Flush any CSS color/surface transitions triggered by scheme or media switches
            # so static contrast checks and screenshots capture settled resting states.
            settled = cdp.call("Runtime.evaluate", {
                "expression": """new Promise(resolve => {
                  const freeze = document.createElement('style');
                  freeze.setAttribute('data-ui-audit-freeze', '');
                  freeze.textContent = '*, *::before, *::after { transition: none !important; }';
                  (document.head || document.documentElement).appendChild(freeze);
                  if (__DOUBLE_TEXT__) {
                    // Measure before writing. Otherwise nested elements inherit already enlarged text.
                    // Leave the root size (and rem breakpoints) alone.
                    const elements = [...document.querySelectorAll('body, body *')].filter(el =>
                      el instanceof HTMLElement && !el.matches('script, style, noscript, template'));
                    const sizes = elements.map(el => parseFloat(getComputedStyle(el).fontSize));
                    elements.forEach((el, i) => el.style.setProperty('font-size', sizes[i] * 2 + 'px', 'important'));
                  }
                  if (document.body) void document.body.offsetHeight;
                  for (const anim of document.getAnimations()) {
                    if (anim instanceof CSSTransition) {
                      try { anim.finish(); } catch (_) {}
                    }
                  }
                  requestAnimationFrame(() => {
                    freeze.remove();
                    requestAnimationFrame(resolve);
                  });
                })""".replace("__DOUBLE_TEXT__", json.dumps(double_text)),
                "awaitPromise": True,
            })
            if "exceptionDetails" in settled:
                raise RuntimeError(f"Could not prepare {vp_name}: {settled['exceptionDetails']['text']}")

            mode_cfg = json.dumps({
                "name": "desktop-light" if vp_idx == 0 else vp_name,
                "expectedWidth": width,
                "mobile": is_mobile,
                "scheme": scheme,
                "tabOrder": tab_order,
            })
            eval_res = cdp.call("Runtime.evaluate", {
                "expression": AUDIT_JS.replace("__MODE_JSON__", mode_cfg),
                "returnByValue": True,
            })
            if "exceptionDetails" in eval_res:
                desc = eval_res["exceptionDetails"].get("text", "audit script exception")
                report["errors"].append(f"[{vp_name}] {desc}")
                continue

            val = eval_res.get("result", {}).get("value", {})
            vp_errors = list(val.get("errors", []))
            vp_warnings = list(val.get("warnings", []))

            if vp_idx == 0:
                vp_errors.extend(check_dead_controls(cdp))

            report["viewports"][vp_name] = {
                "size": f"{val.get('innerWidth', width)}x{val.get('innerHeight', height)}",
                "words": val.get("wordCount", 0),
                "errors": vp_errors,
                "warnings": vp_warnings,
            }
            if vp_idx == 0:
                report["words"] = val.get("wordCount", 0)
            if shots_dir:
                shot = cdp.call("Page.captureScreenshot", {"format": "png"})
                suffix = "-2x-text" if double_text else ""
                shot_path = Path(shots_dir) / f"{vp_name}{suffix}.png"
                shot_path.write_bytes(base64.b64decode(shot["data"]))
                report["shots"][vp_name] = str(shot_path)

            if tab_order:
                report["viewports"][vp_name]["tabOrder"] = check_tab_order(cdp, vp_warnings)

            for e in vp_errors:
                tagged = f"[{vp_name}] {e}"
                if tagged not in report["errors"]:
                    report["errors"].append(tagged)
            for w in vp_warnings:
                tagged = f"[{vp_name}] {w}"
                if tagged not in report["warnings"]:
                    report["warnings"].append(tagged)

        # Collect uncaught JS exceptions & severe browser logs
        for ev in cdp.events:
            if ev.get("method") == "Runtime.exceptionThrown":
                details = ev.get("params", {}).get("exceptionDetails", {})
                desc = details.get("exception", {}).get("description") or details.get("text") or "Runtime exception"
                report["errors"].append(f"[runtime] {desc.splitlines()[0]}")
            elif ev.get("method") == "Log.entryAdded":
                entry = ev.get("params", {}).get("entry", {})
                if entry.get("level") == "error" and entry.get("source") != "favicon":
                    text = entry.get("text", "")
                    if "favicon.ico" not in text:
                        report["warnings"].append(f"[console] {text[:140]}")

        return report


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Render and check a UI page or URL across desktop light, desktop dark, and 390x844 mobile."
    )
    parser.add_argument("target", help="Path to an HTML file (or directory with index.html) or http(s):// URL")
    parser.add_argument("--shots", metavar="DIR", help="Directory to save PNG screenshots for each tested viewport")
    parser.add_argument("--widths", metavar="SPEC", help="Comma-separated WxH[:light|dark] viewports, e.g. 1280x840,728x800,390x844,320x720")
    parser.add_argument("--double-text", action="store_true", help=(
        "Stress a test page by doubling existing HTML body text at each viewport, keeping root units fixed. "
        "This synthetic check differs from browser zoom."
    ))
    parser.add_argument("--tab-order", action="store_true", help=(
        "Send up to 50 Tab presses per viewport after capture. Use only on trusted test pages "
        "where running keyboard and focus handlers is safe."
    ))
    parser.add_argument("--json", action="store_true", help="Print structured JSON report")
    args = parser.parse_args(argv)

    chrome = find_chrome()
    if not chrome:
        print(NO_BROWSER, file=sys.stderr)
        return 2

    viewports = parse_viewports(args.widths)
    report = audit_target(args.target, shots_dir=args.shots, chrome=chrome, viewports=viewports,
                          tab_order=args.tab_order, double_text=args.double_text)
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        if args.double_text:
            print("Synthetic 2× HTML text with the original root font size")
        if args.tab_order:
            for name, result in report["viewports"].items():
                print(f"TAB   [{name}] " + (" -> ".join(result["tabOrder"]) or "no stops observed"))
        for err in report["errors"]:
            print(f"ERROR {err}")
        for warn in report["warnings"]:
            print(f"WARN  {warn}")
        if not report["errors"] and not report["warnings"]:
            sizes = ", ".join(f"{k} ({v['size']})" for k, v in report["viewports"].items())
            words = report.get("words", 0)
            print(f"ok: 0 errors, 0 warnings, {words} words across {sizes}")
        elif not report["errors"]:
            print(f"ok with {len(report['warnings'])} warning(s); inspect rendered screenshots before shipping")
        if report["shots"]:
            print("shots:", ", ".join(report["shots"].values()))

    return 1 if report["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())
