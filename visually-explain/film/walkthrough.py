"""Click-through HTML compiler: lower a typed film folder to a single offline interactive page.

Reuses the film's parser (`film.story`), cast/screen compilers (`film.cast`, `film.screens`),
staged timeline (`film.pictures.stage`, `film.pictures.figure`), and SVG frame renderer with
read-only cached or estimated speech timings (zero LLM calls, zero paid voice spend, and zero
writes into the film folder).
"""
from __future__ import annotations

import argparse
import base64
import dataclasses
import functools
import html
import json
import math
import re
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from . import cast, folder, screens, story, words
from .direction import Direction
from .folder import Folder
from .pictures import figure as pic_figure, frames, stage

type Granularity = Literal["sentence", "beat"]
type StepKind = Literal["sentence", "beat", "card"]
type Theme = Literal["night", "film"]

DEFAULT_NIGHT_GROUND: str = "#131519"
DEFAULT_NIGHT_INK: str = "#edf0f3"
DEFAULT_NIGHT_MUTED: str = "#a3acb8"

_PLACEHOLDER_CARD_SECONDS: float = (
    math.ceil(3.0 * stage.FPS / frames.ALIGN) * frames.ALIGN / stage.FPS
)

_SVG_OPEN_TAG_RE: re.Pattern[str] = re.compile(r"^<svg\b([^>]*)>")
_SVG_DIM_ATTR_RE: re.Pattern[str] = re.compile(r'\s+(?:width|height)="[^"]*"')
_SVG_ID_ATTR_RE: re.Pattern[str] = re.compile(r'\bid="([^"]+)"')
_SVG_URL_REF_RE: re.Pattern[str] = re.compile(r"url\(#([^)\"'\s]+)\)")
_SVG_HREF_REF_RE: re.Pattern[str] = re.compile(r'\b((?:xlink:)?href)="#([^"]+)"')

_FONT_SPECS: tuple[tuple[str, str, int], ...] = (
    ("Geist-Regular.otf", "Geist", 400),
    ("Geist-Medium.otf", "Geist", 500),
    ("Geist-SemiBold.otf", "Geist", 600),
    ("GeistMono-Regular.otf", "Geist Mono", 400),
    ("GeistMono-Medium.otf", "Geist Mono", 500),
)


@dataclass(frozen=True)
class WalkthroughPalette:
    """Resolved colour tokens for the rendered HTML shell."""

    page_bg: str
    stage_bg: str
    ink: str
    muted: str
    accent: str
    accent_ink: str
    border: str
    stage_seamless: bool


@dataclass(frozen=True)
class WalkthroughStep:
    """One settled click-through step lowered from a staged chapter timeline."""

    index: int
    kind: StepKind
    chapter: int
    chapter_title: str
    beat: int | None
    beat_heading: str
    sentence: int | None
    caption: str
    card_text: str
    settled_seconds: float
    frame_index: int
    svg: str


@dataclass(frozen=True)
class WalkthroughDeck:
    """Complete compiled walkthrough IR ready to render to standalone HTML."""

    title: str
    granularity: Granularity
    theme: Theme
    look_name: str
    palette: WalkthroughPalette
    chapters: tuple[str, ...]
    steps: tuple[WalkthroughStep, ...]
    sandbox_html: str = ""


class WalkthroughError(ValueError):
    """Raised when a film folder cannot be compiled into a walkthrough."""


# Colour & contrast helpers ------------------------------------------------------------------------

def _parse_hex(color: str) -> tuple[int, int, int]:
    s = color.strip().lstrip("#")
    if len(s) == 3:
        s = "".join(ch * 2 for ch in s)
    if len(s) != 6:
        raise WalkthroughError(f"unsupported hex colour: {color!r}")
    return int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)


def _format_hex(rgb: tuple[int, int, int]) -> str:
    r, g, b = (max(0, min(255, c)) for c in rgb)
    return f"#{r:02x}{g:02x}{b:02x}"


def _mix_hex(a: str, b: str, t: float) -> str:
    ar, ag, ab = _parse_hex(a)
    br, bg, bb = _parse_hex(b)
    u = max(0.0, min(1.0, t))
    return _format_hex((
        round(ar + (br - ar) * u),
        round(ag + (bg - ag) * u),
        round(ab + (bb - ab) * u),
    ))


def _rel_luma(color: str) -> float:
    def channel(v: int) -> float:
        s = v / 255.0
        return s / 12.92 if s <= 0.04045 else math.pow((s + 0.055) / 1.055, 2.4)

    r, g, b = _parse_hex(color)
    return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)


def _contrast(a: str, b: str) -> float:
    la, lb = _rel_luma(a), _rel_luma(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def _ensure_contrast(fg: str, bg: str, minimum: float) -> str:
    if _contrast(fg, bg) >= minimum:
        return fg
    target = "#ffffff" if _rel_luma(bg) < 0.5 else "#111111"
    for step in range(1, 21):
        cand = _mix_hex(fg, target, step / 20.0)
        if _contrast(cand, bg) >= minimum:
            return cand
    return target


def resolve_palette(look: cast.Look, theme: Theme = "night") -> WalkthroughPalette:
    """Resolve page shell colours from `look` under `theme` (`night` dark ground by default)."""
    film_paper = look.colours["paper"]
    film_ink = look.colours["ink"]
    film_muted = look.colours["muted"]
    film_accent = look.colours["accent"]
    film_is_dark = stage.dark(look)

    if theme == "film" or film_is_dark:
        page_bg = film_paper
        stage_bg = film_paper
        stage_seamless = True
        ink = _ensure_contrast(film_ink, page_bg, 7.0)
        muted = _ensure_contrast(film_muted, page_bg, 5.0)
        accent = _ensure_contrast(film_accent, page_bg, 4.5)
        border = _mix_hex(page_bg, ink, 0.22)
    else:
        page_bg = DEFAULT_NIGHT_GROUND
        stage_bg = film_paper
        stage_seamless = False
        ink = DEFAULT_NIGHT_INK
        muted = DEFAULT_NIGHT_MUTED
        accent = _ensure_contrast(film_accent, page_bg, 4.5)
        border = _mix_hex(page_bg, ink, 0.20)

    accent_ink = "#111316" if _contrast("#111316", accent) >= _contrast("#ffffff", accent) else "#ffffff"
    return WalkthroughPalette(
        page_bg=page_bg,
        stage_bg=stage_bg,
        ink=ink,
        muted=muted,
        accent=accent,
        accent_ink=accent_ink,
        border=border,
        stage_seamless=stage_seamless,
    )


# Offline speech timing (read-only cache + calibrated deterministic estimator) ---------------------

def _estimate_sentence(text: str, ws: Sequence[str], wpm: int) -> words.Spoken:
    """Estimate word start/end times for one uncached sentence without calling any TTS engine."""
    if not ws:
        return words.Spoken(None, (), (), _n_samples=int(round(1.0 * words.RATE)))
    base_step = 60.0 / max(60, wpm)
    scale = base_step * 0.85
    starts: list[float] = []
    ends: list[float] = []
    t_cur = 0.0
    pos = 0
    last_idx = len(ws) - 1
    for idx, word in enumerate(ws):
        at = text.find(word, pos)
        if at == -1:
            at = pos
        end_at = at + len(word)
        pos = end_at
        after = text[end_at:end_at + 2]
        weight = max(0.45, 0.35 + 0.13 * len(word))
        pause = 0.0
        if idx < last_idx:
            if any(ch in after for ch in ".?!"):
                pause = 0.35
            elif any(ch in after for ch in ",;:—–"):
                pause = 0.18
        starts.append(t_cur)
        t_cur += scale * weight
        ends.append(t_cur)
        t_cur += pause
    dur = max(1.0, t_cur)
    return words.Spoken(None, tuple(starts), tuple(ends), _n_samples=int(round(dur * words.RATE)))


def _resolve_chapter_spoken(
    root: Path,
    ch: story.Chapter,
    voice: words.VoiceConfig,
) -> list[words.Spoken]:
    """Read-only cached speech timings when already present on disk, else deterministic estimates."""
    cache_dir = root / ".cache" / "voice"
    local_cache = root / words.LOCAL_CACHE if voice.is_local else None
    eleven_cache = None if voice.is_local else root / "elevenlabs_cache"
    corrected: set[tuple[int, int, str]] = (
        {(k.chapter, k.sentence, k.text) for k in words.read_pronunciations(root)}
        if voice.is_local
        else set()
    )
    out: list[words.Spoken] = []
    for idx, s in enumerate(ch.sentences):
        prev_text: str | None = None
        position: words.Position | None = None
        if voice.is_local:
            if (ch.n, idx + 1, s.text) in corrected:
                position = (ch.n, idx + 1)
        elif idx > 0:
            prev_text = ch.sentences[idx - 1].text
        hit = words.load_cached_speech(
            s.text,
            story.split_words(s.text),
            cache_dir,
            voice=voice,
            previous_text=prev_text,
            local_cache=local_cache,
            eleven_cache=eleven_cache,
            position=position,
        )
        if hit is not None:
            out.append(hit)
        else:
            out.append(_estimate_sentence(s.text, s.words, voice.wpm))
    return out


# Film folder loading (strictly read-only) ---------------------------------------------------------

def _read_utf8(path: Path) -> str:
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        raise WalkthroughError(f"{path} is missing") from None
    except OSError as exc:
        raise WalkthroughError(f"{path} cannot be read: {exc.strerror}") from None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as exc:
        line = data[:exc.start].count(10) + 1
        raise WalkthroughError(f"{path} line {line}: not UTF-8 text") from None


def _placeholder_card_timeline(card_text: str, look: cast.Look, text_min: int) -> pic_figure.Timeline:
    overlay = pic_figure.Overlay(
        kind="card",
        what=card_text,
        t0=0.0,
        fade_in=0.0,
        t1=math.inf,
        fade_out=stage.EXIT,
    )
    return pic_figure.Timeline(
        seconds=_PLACEHOLDER_CARD_SECONDS,
        sentences=(),
        keys=(),
        look=look,
        tracks=(),
        text_min=text_min,
        overlays=(overlay,),
    )


def _load_film_readonly(
    root: Path,
    only_chapter: int | None = None,
) -> tuple[story.Plan, dict[int, story.Chapter], dict[str, str], int, words.VoiceConfig]:
    if not root.is_dir():
        raise WalkthroughError(f"there is no film directory at {root}")
    try:
        floor = stage.read_floor(root)
    except (OSError, ValueError) as exc:
        raise WalkthroughError(str(exc)) from None
    try:
        voice = words.read_voice(root)
    except words.VoiceError as exc:
        raise WalkthroughError(str(exc)) from None

    cast_dir = root / "cast"
    figures: dict[str, str] = (
        {p.stem: _read_utf8(p) for p in sorted(cast_dir.glob("*.svg"))}
        if cast_dir.is_dir()
        else {}
    )
    scenes: dict[str, str] = (
        {p.stem: _read_utf8(p) for p in sorted(cast_dir.glob("*.py"))}
        if cast_dir.is_dir()
        else {}
    )
    plan_text = _read_utf8(root / "plan.txt")
    head_count = sum(1 for ln in plan_text.splitlines() if ln.startswith("H "))
    try:
        plan = story.parse_plan(plan_text, head_count, figures, scenes=scenes, text_min=floor, on_disk=True)
    except story.Refusal as exc:
        raise WalkthroughError(f"{root / 'plan.txt'}: {exc}") from None

    if only_chapter is not None and not (1 <= only_chapter <= len(plan.heads)):
        raise WalkthroughError(f"the film has chapters 1 to {len(plan.heads)}, not {only_chapter}")

    refused_map = folder.read_refused(root)
    chapters: dict[int, story.Chapter] = {}
    chapter_nums = range(1, len(plan.heads) + 1)
    for n in chapter_nums:
        ch_path = root / f"ch{n}.txt"
        raw_txt = _read_utf8(ch_path)
        rc = refused_map.get(n)
        if rc is not None and rc.kind == "placeholder_card":
            nonempty = [ln.strip() for ln in raw_txt.splitlines() if ln.strip()]
            if nonempty and all(ln.startswith("T ") for ln in nonempty):
                card_lines = [ln[2:].strip() for ln in nonempty if ln[2:].strip()]
                card_lbl = "\n".join(card_lines) or (rc.card or f"Chapter {n} couldn't be drawn")
                chapters[n] = story.Chapter(n=n, beats=(), sentences=(), cards=((0, card_lbl),))
                continue
        try:
            chapters[n] = story.parse_chapter(
                raw_txt, plan, n, "", on_disk=True, text_min=floor, lenient=(rc is not None),
            )
        except story.Refusal as exc:
            raise WalkthroughError(f"{ch_path}: {exc}") from None

    selected = {only_chapter: chapters[only_chapter]} if only_chapter is not None else chapters
    used = {m for ch in selected.values() for m in story.named(ch)} & set(plan.cast)
    drawn = {i: _read_utf8(root / f"cast/{i}.txt") for i in sorted(used - set(plan.screens))}
    return plan, chapters, drawn, floor, voice


# Settled keyframe extraction ----------------------------------------------------------------------

def _settled_time(stopped_tl: stage.Timeline, base_t: float) -> float:
    """Latest completion time of every active transition in `stopped_tl` (always >= `base_t`)."""
    t_settle = base_t
    for when, _ in stopped_tl.camera:
        t_settle = max(t_settle, when + stage.CAMERA)
    for actor in stopped_tl.tracks:
        t_settle = max(t_settle, actor.enter + stage.ENTER)
        if math.isfinite(actor.leave):
            t_settle = max(t_settle, actor.leave)
        for move in actor.moves:
            t_settle = max(t_settle, move.t1)
        for start, _, _ in actor.poses:
            if start >= 0.0:
                t_settle = max(t_settle, start + stage.POSE)
        for s_t, _, _ in actor.values:
            t_settle = max(t_settle, s_t + stage.FADE)
        for s_t, _, _, _ in actor.points:
            t_settle = max(t_settle, s_t + stage.FADE)
        for at, _ in actor.light:
            t_settle = max(t_settle, at)
        for s_t, _, _ in actor.fills:
            t_settle = max(t_settle, s_t + stage.TYPE_FIELD)
        for _, until in actor.away:
            if math.isfinite(until):
                t_settle = max(t_settle, until)
        if actor.kind == "link":
            t_settle = max(t_settle, actor.enter + stage.LINK)
        for mark in actor.marks:
            t_settle = max(t_settle, mark[0] + stage.FADE)
        for typed_row in actor.typed:
            for frame_no in typed_row:
                if frame_no < 10**8:
                    t_settle = max(t_settle, frame_no / stage.FPS)
    if isinstance(stopped_tl, pic_figure.Timeline):
        for overlay in stopped_tl.overlays:
            t_settle = max(t_settle, overlay.t0 + overlay.fade_in)
        for event in stopped_tl.events:
            if math.isfinite(event.t1):
                t_settle = max(t_settle, event.t1)
            t_settle = max(t_settle, event.t0 + stage.FOCUS)
    return t_settle


def _settled_sentence_frame(
    tl: stage.Timeline,
    drawings: dict[str, cast.Drawing],
    sentence_idx: int,
) -> tuple[str, int, float]:
    """Render sentence `sentence_idx` at its fully settled frame after all transitions land."""
    stopped_tl, base_i = stage.still(tl, sentence_idx)
    b = tl.sentences[sentence_idx][1]
    fps = tl.fps
    has_procedural = isinstance(stopped_tl, pic_figure.Timeline) and any(
        fig.scene is not None for _, fig in stopped_tl.figures
    )
    if has_procedural:
        settled_i = base_i
        settled_t = float(settled_i / fps)
    else:
        t_settle = _settled_time(stopped_tl, base_i / fps)
        settled_i = max(base_i, math.ceil(t_settle * fps - 1e-6))
        settled_t = float(settled_i / fps)
        if settled_i > base_i:
            hold_spans = tuple(
                (hs, math.inf if hs - stage.EPS <= b <= he + stage.EPS else he)
                for hs, he in stopped_tl.hold_spans
            )
            stopped_tl = dataclasses.replace(
                stopped_tl,
                seconds=max(stopped_tl.seconds, settled_t + 0.1),
                hold_spans=hold_spans,
            )
    svg = _normalize_svg(stage.frame(stopped_tl, drawings, settled_i))
    return svg, settled_i, settled_t


def _settled_card_frame(
    tl: stage.Timeline,
    drawings: dict[str, cast.Drawing],
    overlay: pic_figure.Overlay,
) -> tuple[str, int, float]:
    """Render a `T` title card at its settled full-opacity moment."""
    max_t = max(0.0, (frames.frame_count(tl) - 1) / stage.FPS)
    t_card = min(max_t, overlay.t0 + overlay.fade_in + 0.1)
    if math.isfinite(overlay.t1):
        t_card = min(t_card, max(overlay.t0 + overlay.fade_in, (overlay.t0 + overlay.fade_in + overlay.t1) / 2.0))
    frame_i = max(0, min(frames.frame_count(tl) - 1, math.ceil(t_card * stage.FPS - 1e-6)))
    svg = _normalize_svg(stage.frame(tl, drawings, frame_i))
    return svg, frame_i, frame_i / stage.FPS


def _scope_svg_ids(svg: str, prefix: str) -> str:
    """Prefix internal SVG `id` attributes and local `#id` references (`url(#...)`, `href="#..."`)
    so multiple inline SVGs (e.g. `<clipPath>` in the light-table grid) never collide in the DOM."""
    ids = set(_SVG_ID_ATTR_RE.findall(svg))
    if not ids:
        return svg
    scoped = _SVG_ID_ATTR_RE.sub(lambda m: f'id="{prefix}{m.group(1)}"', svg)
    scoped = _SVG_URL_REF_RE.sub(
        lambda m: f"url(#{prefix}{m.group(1)})" if m.group(1) in ids else m.group(0),
        scoped,
    )
    scoped = _SVG_HREF_REF_RE.sub(
        lambda m: f'{m.group(1)}="#{prefix}{m.group(2)}"' if m.group(2) in ids else m.group(0),
        scoped,
    )
    return scoped


def _load_optional_sandbox(root: Path) -> str:
    """Load an optional authored interactive sandbox HTML fragment (`sandbox.html` or `cast/*_sandbox.html`)."""
    direct = root / "sandbox.html"
    if direct.is_file():
        return _read_utf8(direct).strip()
    cast_dir = root / "cast"
    if cast_dir.is_dir():
        for cand in sorted(cast_dir.glob("*_sandbox.html")):
            if cand.is_file():
                return _read_utf8(cand).strip()
    return ""


def _normalize_svg(svg: str) -> str:
    """Keep `viewBox` and remove fixed pixel `width`/`height` so the SVG fills its responsive stage."""
    def _clean(match: re.Match[str]) -> str:
        attrs = _SVG_DIM_ATTR_RE.sub("", match.group(1))
        if "preserveAspectRatio=" not in attrs:
            attrs = f'{attrs} preserveAspectRatio="xMidYMid meet"'
        return f"<svg{attrs}>"

    return _SVG_OPEN_TAG_RE.sub(_clean, svg, count=1)


def _match_card_overlay(
    tl: stage.Timeline,
    card_text: str,
    used_indices: set[int],
) -> pic_figure.Overlay | None:
    if not isinstance(tl, pic_figure.Timeline):
        return None
    for idx, overlay in enumerate(tl.overlays):
        if idx not in used_indices and overlay.kind == "card" and overlay.what == card_text:
            used_indices.add(idx)
            return overlay
    return None


def compile_film(
    root: Path,
    *,
    granularity: Granularity = "sentence",
    theme: Theme = "night",
    only_chapter: int | None = None,
) -> WalkthroughDeck:
    """Compile a typed film directory into a `WalkthroughDeck` of settled SVG keyframes."""
    if granularity not in ("sentence", "beat"):
        raise WalkthroughError(f"unsupported granularity {granularity!r}; expected 'sentence' or 'beat'")
    if theme not in ("night", "film"):
        raise WalkthroughError(f"unsupported theme {theme!r}; expected 'night' or 'film'")

    plan, all_chapters, drawn_texts, floor, voice = _load_film_readonly(root, only_chapter=only_chapter)
    look = cast.look(plan)
    palette = resolve_palette(look, theme=theme)
    every: tuple[Direction, ...] = tuple(
        c for ch in all_chapters.values() for s in ch.sentences for c in s.changes
    )
    f = Folder(root)

    selected_nums = [only_chapter] if only_chapter is not None else list(range(1, len(plan.heads) + 1))
    multi_chapter = len(selected_nums) > 1
    chapter_titles = tuple(plan.heads[n - 1].point for n in selected_nums)

    steps: list[WalkthroughStep] = []
    for n in selected_nums:
        ch = all_chapters[n]
        ch_title = plan.heads[n - 1].point
        used = sorted(story.named(ch) & set(plan.cast))
        drawings: dict[str, cast.Drawing] = {}
        for cid in used:
            if cid in plan.screens:
                drawings[cid] = screens.drawing(plan.screens[cid])
            else:
                try:
                    drawings[cid] = f.drawing(drawn_texts[cid], plan.cast[cid], cache=False)
                except story.Refusal as exc:
                    raise WalkthroughError(f"{root / f'cast/{cid}.txt'}: {exc}") from None

        if not ch.sentences and ch.cards:
            tl: stage.Timeline = _placeholder_card_timeline(ch.cards[0][1], look, floor)
        else:
            spoken = _resolve_chapter_spoken(root, ch, voice)
            try:
                tl = stage.stage(
                    ch,
                    plan,
                    drawings,
                    spoken,
                    look,
                    every if (every and plan.screens) else (),
                    text_min=floor,
                    allow_shortfall=True,
                )
            except story.Refusal as exc:
                raise WalkthroughError(f"{root / f'ch{n}.txt'}: {exc}") from None

        used_overlays: set[int] = set()
        cards_by_beat: dict[int, list[str]] = {}
        for card_beat, card_text in ch.cards:
            cards_by_beat.setdefault(card_beat, []).append(card_text)

        def _append_cards(before_beat: int) -> None:
            for card_text in cards_by_beat.get(before_beat, ()):
                overlay = _match_card_overlay(tl, card_text, used_overlays)
                if overlay is None:
                    continue
                svg, frame_i, settled_t = _settled_card_frame(tl, drawings, overlay)
                steps.append(
                    WalkthroughStep(
                        index=len(steps),
                        kind="card",
                        chapter=n,
                        chapter_title=ch_title,
                        beat=None,
                        beat_heading="",
                        sentence=None,
                        caption="",
                        card_text=card_text,
                        settled_seconds=round(settled_t, 4),
                        frame_index=frame_i,
                        svg=svg,
                    )
                )

        if not ch.beats:
            _append_cards(0)
            continue

        sentences_by_beat: dict[int, list[int]] = {}
        for k, sent in enumerate(ch.sentences):
            sentences_by_beat.setdefault(sent.beat, []).append(k)

        for beat_idx, beat_text in enumerate(ch.beats):
            _append_cards(beat_idx)
            beat_sents = sentences_by_beat.get(beat_idx, [])
            if not beat_sents:
                continue
            if granularity == "sentence":
                for k in beat_sents:
                    svg, frame_i, settled_t = _settled_sentence_frame(tl, drawings, k)
                    steps.append(
                        WalkthroughStep(
                            index=len(steps),
                            kind="sentence",
                            chapter=n,
                            chapter_title=ch_title,
                            beat=beat_idx,
                            beat_heading=beat_text,
                            sentence=k,
                            caption=ch.sentences[k].text,
                            card_text="",
                            settled_seconds=round(settled_t, 4),
                            frame_index=frame_i,
                            svg=svg,
                        )
                    )
            else:
                k_last = beat_sents[-1]
                svg, frame_i, settled_t = _settled_sentence_frame(tl, drawings, k_last)
                header = ch_title if (multi_chapter and ch_title != beat_text) else ""
                steps.append(
                    WalkthroughStep(
                        index=len(steps),
                        kind="beat",
                        chapter=n,
                        chapter_title=ch_title,
                        beat=beat_idx,
                        beat_heading=header,
                        sentence=k_last,
                        caption=beat_text,
                        card_text="",
                        settled_seconds=round(settled_t, 4),
                        frame_index=frame_i,
                        svg=svg,
                    )
                )

        _append_cards(len(ch.beats))

    if not steps:
        raise WalkthroughError(f"film at {root} produced zero walkthrough steps")

    scoped_steps = tuple(
        dataclasses.replace(s, svg=_scope_svg_ids(s.svg, f"wt_s{s.index}_"))
        for s in steps
    )

    return WalkthroughDeck(
        title=plan.title,
        granularity=granularity,
        theme=theme,
        look_name=plan.look,
        palette=palette,
        chapters=chapter_titles,
        steps=scoped_steps,
        sandbox_html=_load_optional_sandbox(root),
    )


# Self-contained HTML rendering --------------------------------------------------------------------

@functools.cache
def _font_face_rule(filename: str, family: str, weight: int) -> str:
    font_path = screens.FONTS / filename
    if not font_path.is_file():
        return ""
    encoded = base64.b64encode(font_path.read_bytes()).decode("ascii")
    return (
        f"@font-face{{font-family:'{family}';font-style:normal;font-weight:{weight};"
        f"font-display:swap;src:url('data:font/otf;base64,{encoded}') format('opentype');}}"
    )


def _embedded_fonts_css(steps: Sequence[WalkthroughStep]) -> str:
    uses_mono = any("Geist Mono" in step.svg for step in steps)
    rules: list[str] = []
    for filename, family, weight in _FONT_SPECS:
        if family == "Geist Mono" and not uses_mono:
            continue
        rule = _font_face_rule(filename, family, weight)
        if rule:
            rules.append(rule)
    return "\n".join(rules)


def _safe_json_for_script(payload: object) -> str:
    return (
        json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


_SCRIPT_BODY: str = """'use strict';
(() => {
  const dataEl = document.getElementById('walkthrough-data');
  if (!dataEl) return;
  const deck = JSON.parse(dataEl.textContent || '{}');
  const steps = Array.isArray(deck.steps) ? deck.steps : [];
  if (!steps.length) return;

  const stageEl = document.getElementById('stage');
  const headerEl = document.getElementById('beat-header');
  const captionEl = document.getElementById('caption');
  const prevBtn = document.getElementById('prev');
  const nextBtn = document.getElementById('next');
  const playBtn = document.getElementById('play-toggle');
  const gridBtn = document.getElementById('grid-toggle');
  const soundBtn = document.getElementById('sound-toggle');
  const sandboxBtn = document.getElementById('sandbox-toggle');
  const stageWrap = document.getElementById('stage-wrap');
  const gridView = document.getElementById('grid-view');
  const sandboxPanel = document.getElementById('sandbox-panel');
  const progressFill = document.getElementById('progress-fill');
  const progressBar = document.getElementById('progress');
  const parser = new DOMParser();

  let current = 0;
  let mode = 'stage';
  let playTimer = null;
  let gridBuilt = false;

  // Layered zero-asset Web Audio cue synth (ruido-inspired: emphasis rearranges layers + seeded micro-variation).
  const uiSound = (() => {
    let ctx = null;
    let noiseBuf = null;
    let enabled = true;
    const counts = Object.create(null);
    try {
      const saved = localStorage.getItem('wt_sound');
      if (saved === 'off') enabled = false;
    } catch (_) {}

    function syncBtn() {
      if (!soundBtn) return;
      soundBtn.setAttribute('aria-pressed', String(enabled));
      soundBtn.setAttribute('aria-label', enabled ? 'Mute step sounds (M)' : 'Enable step sounds (M)');
      soundBtn.title = enabled ? 'Sound on (M to mute)' : 'Sound muted (M to unmute)';
      soundBtn.classList.toggle('is-muted', !enabled);
    }
    function ensure() {
      const AC = window.AudioContext || window.webkitAudioContext;
      if (!AC) return null;
      if (!ctx) ctx = new AC();
      if (ctx.state === 'suspended') ctx.resume().catch(() => {});
      if (!noiseBuf && ctx) {
        const len = Math.floor(ctx.sampleRate * 0.25);
        noiseBuf = ctx.createBuffer(1, len, ctx.sampleRate);
        const ch = noiseBuf.getChannelData(0);
        let s = 2463534242;
        for (let i = 0; i < len; i++) {
          s ^= s << 13; s ^= s >>> 17; s ^= s << 5;
          ch[i] = ((s >>> 0) / 4294967295) * 2 - 1;
        }
      }
      return ctx;
    }
    function jitter(cue) {
      const n = (counts[cue] = (counts[cue] || 0) + 1);
      let h = 2166136261 ^ n;
      for (let i = 0; i < cue.length; i++) h = Math.imul(h ^ cue.charCodeAt(i), 16777619);
      const u1 = ((h >>> 0) % 1000) / 1000;
      const u2 = (((h >>> 10) >>> 0) % 1000) / 1000;
      return { pitch: 0.985 + u1 * 0.03, gain: 0.88 + u2 * 0.24 };
    }
    function noiseLayer(c, t, freq, q, decay, peak, ftype) {
      if (!noiseBuf) return;
      const src = c.createBufferSource();
      src.buffer = noiseBuf;
      const flt = c.createBiquadFilter();
      flt.type = ftype || 'bandpass';
      flt.frequency.setValueAtTime(freq, t);
      flt.Q.setValueAtTime(q, t);
      const g = c.createGain();
      g.gain.setValueAtTime(0.0001, t);
      g.gain.linearRampToValueAtTime(peak, t + 0.002);
      g.gain.exponentialRampToValueAtTime(0.0001, t + decay);
      src.connect(flt).connect(g).connect(c.destination);
      src.start(t);
      src.stop(t + decay + 0.02);
    }
    function toneLayer(c, t, f0, f1, glide, decay, peak, wave) {
      const osc = c.createOscillator();
      osc.type = wave || 'sine';
      osc.frequency.setValueAtTime(f0, t);
      if (f1 && glide > 0) osc.frequency.exponentialRampToValueAtTime(f1, t + glide);
      const g = c.createGain();
      g.gain.setValueAtTime(0.0001, t);
      g.gain.linearRampToValueAtTime(peak, t + 0.002);
      g.gain.exponentialRampToValueAtTime(0.0001, t + decay);
      osc.connect(g).connect(c.destination);
      osc.start(t);
      osc.stop(t + decay + 0.02);
    }
    function play(cue, emphasis) {
      if (!enabled) return;
      const c = ensure();
      if (!c) return;
      const em = emphasis || 'normal';
      const rank = em === 'strong' ? 2 : em === 'normal' ? 1 : 0;
      const j = jitter(cue);
      const t = c.currentTime + 0.003;
      const p = j.pitch;
      const gl = j.gain;
      if (cue === 'tap') {
        noiseLayer(c, t, 2600 * p, 2.2, 0.012, 0.032 * gl, 'highpass');
        if (rank >= 1) toneLayer(c, t, 420 * p, 190 * p, 0.028, 0.045, 0.045 * gl, 'triangle');
        if (rank >= 2) toneLayer(c, t, 145 * p, 72 * p, 0.045, 0.075, 0.060 * gl, 'sine');
      } else if (cue === 'step') {
        noiseLayer(c, t, 1450 * p, 2.6, 0.014, 0.028 * gl, 'bandpass');
        toneLayer(c, t, 580 * p, 360 * p, 0.024, 0.042, 0.034 * gl, 'sine');
        if (rank >= 1) noiseLayer(c, t, 3100 * p, 1.8, 0.009, 0.022 * gl, 'highpass');
        if (rank >= 2) {
          toneLayer(c, t, 392 * p, 392 * p, 0, 0.13, 0.040 * gl, 'sine');
          toneLayer(c, t + 0.028, 587 * p, 587 * p, 0, 0.14, 0.034 * gl, 'sine');
          toneLayer(c, t, 165 * p, 120 * p, 0.05, 0.09, 0.042 * gl, 'sine');
        }
      } else if (cue === 'select') {
        noiseLayer(c, t, 2200 * p, 2.4, 0.010, 0.024 * gl, 'bandpass');
        if (rank >= 1) toneLayer(c, t, 520 * p, 780 * p, 0.032, 0.055, 0.036 * gl, 'sine');
        if (rank >= 2) toneLayer(c, t + 0.022, 1040 * p, 1040 * p, 0, 0.085, 0.028 * gl, 'sine');
      } else if (cue === 'toggle') {
        noiseLayer(c, t, 2800 * p, 2.0, 0.010, 0.026 * gl, 'bandpass');
        if (rank >= 1) toneLayer(c, t, 440 * p, 660 * p, 0.030, 0.055, 0.038 * gl, 'triangle');
        else toneLayer(c, t, 560 * p, 360 * p, 0.030, 0.050, 0.032 * gl, 'triangle');
      }
    }
    function toggle() {
      enabled = !enabled;
      try { localStorage.setItem('wt_sound', enabled ? 'on' : 'off'); } catch (_) {}
      syncBtn();
      if (enabled) play('tap', 'subtle');
    }
    syncBtn();
    return { play, toggle, syncBtn };
  })();

  function clamp(index) {
    return Math.max(0, Math.min(steps.length - 1, index));
  }

  function stepFromHash() {
    const match = /^#(?:step=)?(\\d+)$/.exec(location.hash);
    if (!match) return null;
    const n = Number(match[1]);
    if (!Number.isInteger(n) || n < 1 || n > steps.length) return null;
    return n - 1;
  }

  function parseSvgNode(svgText) {
    const doc = parser.parseFromString(svgText, 'image/svg+xml');
    const root = doc.documentElement;
    if (!root || root.nodeName.toLowerCase() !== 'svg') return null;
    return document.importNode(root, true);
  }

  function mountSvg(svgText) {
    const imported = parseSvgNode(svgText);
    if (imported) stageEl.replaceChildren(imported);
  }

  function stopPlay() {
    if (playTimer !== null) {
      clearInterval(playTimer);
      playTimer = null;
    }
    if (playBtn) {
      playBtn.textContent = 'Play all';
      playBtn.setAttribute('aria-pressed', 'false');
    }
  }

  function togglePlay() {
    if (playTimer !== null) {
      stopPlay();
      uiSound.play('toggle', 'subtle');
      return;
    }
    if (mode !== 'stage') setMode('stage');
    if (current >= steps.length - 1) render(0, true);
    uiSound.play('toggle', 'normal');
    if (playBtn) {
      playBtn.textContent = 'Pause';
      playBtn.setAttribute('aria-pressed', 'true');
    }
    playTimer = setInterval(() => {
      if (current >= steps.length - 1) {
        stopPlay();
        return;
      }
      const prevStep = steps[current];
      render(current + 1, true);
      const nextStep = steps[current];
      const chTurn = prevStep && nextStep && (prevStep.chapter !== nextStep.chapter || nextStep.kind === 'card');
      uiSound.play('step', chTurn ? 'strong' : 'subtle');
    }, 3200);
  }

  function buildGrid() {
    if (gridBuilt || !gridView) return;
    gridBuilt = true;
    const frag = document.createDocumentFragment();
    steps.forEach((step, idx) => {
      const card = document.createElement('button');
      card.type = 'button';
      card.className = 'grid-card';
      card.dataset.index = String(idx);
      const thumb = document.createElement('div');
      thumb.className = 'grid-thumb';
      const svgNode = parseSvgNode(step.svg);
      if (svgNode) thumb.appendChild(svgNode);
      const meta = document.createElement('div');
      meta.className = 'grid-meta';
      const num = document.createElement('span');
      num.className = 'grid-num';
      num.textContent = String(idx + 1);
      const lbl = document.createElement('span');
      lbl.className = 'grid-label';
      lbl.textContent = step.caption || step.beat_heading || step.card_text || ('Step ' + (idx + 1));
      meta.append(num, lbl);
      card.append(thumb, meta);
      card.addEventListener('click', () => {
        uiSound.play('select', 'normal');
        render(idx, true);
        setMode('stage');
      });
      frag.appendChild(card);
    });
    gridView.replaceChildren(frag);
  }

  function syncGridActive() {
    if (!gridView || !gridBuilt) return;
    gridView.querySelectorAll('.grid-card').forEach((card) => {
      card.classList.toggle('is-active', Number(card.dataset.index) === current);
    });
  }

  function setMode(nextMode) {
    if (nextMode !== 'stage') stopPlay();
    mode = nextMode;
    document.body.dataset.mode = mode;
    if (stageWrap) stageWrap.hidden = mode !== 'stage';
    if (gridView) {
      if (mode === 'grid') {
        buildGrid();
        syncGridActive();
      }
      gridView.hidden = mode !== 'grid';
    }
    if (sandboxPanel) sandboxPanel.hidden = mode !== 'sandbox';
    if (gridBtn) gridBtn.setAttribute('aria-pressed', String(mode === 'grid'));
    if (sandboxBtn) sandboxBtn.setAttribute('aria-pressed', String(mode === 'sandbox'));
  }

  function render(index, syncHash) {
    current = clamp(index);
    const step = steps[current];
    mountSvg(step.svg);
    document.body.dataset.step = String(current + 1);
    document.body.dataset.kind = step.kind;

    if (step.beat_heading) {
      headerEl.textContent = step.beat_heading;
      headerEl.classList.remove('is-empty');
      headerEl.removeAttribute('aria-hidden');
    } else {
      headerEl.textContent = '';
      headerEl.classList.add('is-empty');
      headerEl.setAttribute('aria-hidden', 'true');
    }

    if (step.caption) {
      captionEl.textContent = step.caption;
      captionEl.classList.remove('is-empty');
      captionEl.removeAttribute('aria-hidden');
    } else {
      captionEl.textContent = '';
      captionEl.classList.add('is-empty');
      captionEl.setAttribute('aria-hidden', 'true');
    }

    stageEl.setAttribute('aria-label', step.card_text || step.caption || deck.title || 'Diagram');

    prevBtn.disabled = current === 0;
    nextBtn.disabled = current === steps.length - 1;

    const pct = ((current + 1) / steps.length) * 100;
    progressFill.style.width = pct.toFixed(4) + '%';
    progressBar.setAttribute('aria-valuenow', String(current + 1));
    syncGridActive();

    if (syncHash) {
      const targetHash = current === 0 ? '' : '#step=' + (current + 1);
      if (location.hash !== targetHash) {
        try {
          history.replaceState(null, '', targetHash || (location.pathname + location.search));
        } catch (_) {}
      }
    }
  }

  function go(delta) {
    stopPlay();
    const target = clamp(current + delta);
    if (target !== current) {
      const prevStep = steps[current];
      const nextStep = steps[target];
      render(target, true);
      if (delta < 0) {
        uiSound.play('tap', 'subtle');
      } else {
        const chTurn = prevStep && nextStep && (prevStep.chapter !== nextStep.chapter || nextStep.kind === 'card');
        uiSound.play('step', chTurn ? 'strong' : 'normal');
      }
    }
  }

  prevBtn.addEventListener('click', () => go(-1));
  nextBtn.addEventListener('click', () => go(1));
  if (playBtn) playBtn.addEventListener('click', togglePlay);
  if (gridBtn) gridBtn.addEventListener('click', () => {
    const next = mode === 'grid' ? 'stage' : 'grid';
    uiSound.play('select', next === 'grid' ? 'normal' : 'subtle');
    setMode(next);
  });
  if (soundBtn) soundBtn.addEventListener('click', () => uiSound.toggle());
  if (sandboxBtn) sandboxBtn.addEventListener('click', () => {
    const next = mode === 'sandbox' ? 'stage' : 'sandbox';
    uiSound.play('select', next === 'sandbox' ? 'normal' : 'subtle');
    setMode(next);
  });

  document.addEventListener('keydown', (event) => {
    if (event.isComposing || event.metaKey || event.ctrlKey || event.altKey) return;
    const tag = event.target && event.target.tagName ? event.target.tagName.toLowerCase() : '';
    if (tag === 'input' || tag === 'textarea' || tag === 'select') return;
    if (event.key === 'm' || event.key === 'M') {
      event.preventDefault();
      uiSound.toggle();
      return;
    }
    if (event.key === 'g' || event.key === 'G') {
      event.preventDefault();
      setMode(mode === 'grid' ? 'stage' : 'grid');
      return;
    }
    if (event.key === 'Escape' && mode !== 'stage') {
      event.preventDefault();
      setMode('stage');
      return;
    }
    if (mode !== 'stage') return;
    if (event.key === 'ArrowRight' || event.key === ' ') {
      event.preventDefault();
      go(1);
    } else if (event.key === 'ArrowLeft') {
      event.preventDefault();
      go(-1);
    } else if (event.key === 'Home') {
      event.preventDefault();
      stopPlay();
      if (current !== 0) render(0, true);
    } else if (event.key === 'End') {
      event.preventDefault();
      stopPlay();
      if (current !== steps.length - 1) render(steps.length - 1, true);
    }
  });

  let touchStartX = null;
  let touchStartY = null;
  let touchMoved = false;
  let lastTouchAt = 0;

  stageEl.addEventListener('touchstart', (event) => {
    if (event.touches.length !== 1) {
      touchStartX = null;
      return;
    }
    touchStartX = event.touches[0].clientX;
    touchStartY = event.touches[0].clientY;
    touchMoved = false;
  }, { passive: true });

  stageEl.addEventListener('touchmove', (event) => {
    if (touchStartX === null || event.touches.length !== 1) return;
    const dx = event.touches[0].clientX - touchStartX;
    const dy = event.touches[0].clientY - touchStartY;
    if (Math.abs(dx) > 10 || Math.abs(dy) > 10) touchMoved = true;
  }, { passive: true });

  stageEl.addEventListener('touchend', (event) => {
    if (touchStartX === null || event.changedTouches.length !== 1) return;
    const dx = event.changedTouches[0].clientX - touchStartX;
    const dy = event.changedTouches[0].clientY - touchStartY;
    const wasDrag = touchMoved;
    touchStartX = null;
    touchStartY = null;
    lastTouchAt = Date.now();
    if (Math.abs(dx) >= 40 && Math.abs(dx) > Math.abs(dy) * 1.3) {
      go(dx < 0 ? 1 : -1);
      return;
    }
    if (!wasDrag) {
      const rect = stageEl.getBoundingClientRect();
      const relX = (event.changedTouches[0].clientX - rect.left) / Math.max(1, rect.width);
      go(relX < 0.3 ? -1 : 1);
    }
  }, { passive: true });

  stageEl.addEventListener('click', (event) => {
    if (Date.now() - lastTouchAt < 500) return;
    const sel = window.getSelection();
    if (sel && String(sel).length > 0) return;
    const rect = stageEl.getBoundingClientRect();
    const relX = (event.clientX - rect.left) / Math.max(1, rect.width);
    go(relX < 0.3 ? -1 : 1);
  });

  window.addEventListener('hashchange', () => {
    const fromHash = stepFromHash();
    if (fromHash !== null && fromHash !== current) {
      render(fromHash, false);
    }
  });

  const initial = stepFromHash();
  render(initial !== null ? initial : 0, false);
})();"""


def render_html(deck: WalkthroughDeck, *, embed_fonts: bool = True) -> str:
    """Render a compiled `WalkthroughDeck` to a single self-contained HTML5 document."""
    if not deck.steps:
        raise WalkthroughError("cannot render an empty WalkthroughDeck")
    p = deck.palette
    first = deck.steps[0]
    total = len(deck.steps)
    first_pct = f"{(1.0 / total) * 100.0:.4f}%"
    fonts_css = _embedded_fonts_css(deck.steps) if embed_fonts else ""
    stage_radius = "0px" if p.stage_seamless else "10px"
    stage_shadow = "none" if p.stage_seamless else "0 12px 36px rgba(0, 0, 0, 0.38)"
    btn_hover = _mix_hex(p.page_bg, p.ink, 0.10)
    next_bg = _mix_hex(p.page_bg, p.accent, 0.16)
    next_hover = _mix_hex(p.page_bg, p.accent, 0.26)
    track_bg = _mix_hex(p.page_bg, p.ink, 0.14)
    card_bg = _mix_hex(p.page_bg, p.ink, 0.04)

    scoped_steps = [
        dataclasses.replace(s, svg=s.svg if f"wt_s{s.index}_" in s.svg else _scope_svg_ids(s.svg, f"wt_s{s.index}_"))
        for s in deck.steps
    ]
    first = scoped_steps[0]

    payload: dict[str, object] = {
        "title": deck.title,
        "granularity": deck.granularity,
        "theme": deck.theme,
        "steps": [
            {
                "index": s.index,
                "kind": s.kind,
                "chapter": s.chapter,
                "beat": s.beat,
                "beat_heading": s.beat_heading,
                "sentence": s.sentence,
                "caption": s.caption,
                "card_text": s.card_text,
                "svg": s.svg,
            }
            for s in scoped_steps
        ],
    }
    json_blob = _safe_json_for_script(payload)
    escaped_title = html.escape(deck.title, quote=True)
    escaped_header = html.escape(first.beat_heading)
    escaped_caption = html.escape(first.caption)
    stage_aria = html.escape(first.card_text or first.caption or deck.title, quote=True)
    header_attrs = "" if first.beat_heading else ' class="is-empty" aria-hidden="true"'
    caption_attrs = "" if first.caption else ' class="is-empty" aria-hidden="true"'
    next_disabled = " disabled" if total <= 1 else ""
    color_scheme = "dark" if _rel_luma(p.page_bg) < 0.5 else "light"
    sandbox_btn_html = (
        '        <button id="sandbox-toggle" class="tool-btn" type="button" aria-pressed="false">Sandbox</button>\n'
        if deck.sandbox_html
        else ""
    )
    sandbox_panel_html = (
        f'    <section id="sandbox-panel" aria-label="Interactive sandbox" hidden>{deck.sandbox_html}</section>\n'
        if deck.sandbox_html
        else ""
    )

    return (
        "<!doctype html>\n"
        '<html lang="en">\n'
        "<head>\n"
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>{escaped_title}</title>\n"
        "<style>\n"
        f"{fonts_css}\n"
        ":root{\n"
        f"  color-scheme:{color_scheme};\n"
        f"  --bg:{p.page_bg};\n"
        f"  --stage-bg:{p.stage_bg};\n"
        f"  --card-bg:{card_bg};\n"
        f"  --ink:{p.ink};\n"
        f"  --muted:{p.muted};\n"
        f"  --accent:{p.accent};\n"
        f"  --border:{p.border};\n"
        f"  --btn-hover:{btn_hover};\n"
        f"  --next-bg:{next_bg};\n"
        f"  --next-hover:{next_hover};\n"
        f"  --track:{track_bg};\n"
        "}\n"
        "*,*::before,*::after{box-sizing:border-box}\n"
        "html,body{height:100%;margin:0;scrollbar-color:var(--border) transparent;scrollbar-width:thin}\n"
        "body{\n"
        "  background:var(--bg);\n"
        "  color:var(--ink);\n"
        "  font-family:'Geist',system-ui,-apple-system,'Segoe UI',sans-serif;\n"
        "  -webkit-font-smoothing:antialiased;\n"
        "  text-rendering:optimizeLegibility;\n"
        "}\n"
        "#progress{\n"
        "  position:fixed;top:0;left:0;right:0;height:3px;\n"
        "  background:var(--track);z-index:10;\n"
        "}\n"
        "#progress-fill{\n"
        "  height:100%;background:var(--accent);\n"
        "  transition:width 160ms ease-out;\n"
        "}\n"
        "main{\n"
        "  min-height:100dvh;\n"
        "  display:flex;\n"
        "  flex-direction:column;\n"
        "  align-items:center;\n"
        "  justify-content:center;\n"
        "  padding:clamp(18px,3vh,36px) clamp(16px,4vw,44px) clamp(16px,2.5vh,28px);\n"
        "}\n"
        ".deck{\n"
        "  width:min(100%,calc(66dvh * 16 / 9),1120px);\n"
        "  display:flex;\n"
        "  flex-direction:column;\n"
        "  gap:clamp(10px,1.8vh,18px);\n"
        "}\n"
        ".deck-top{\n"
        "  display:flex;\n"
        "  align-items:center;\n"
        "  justify-content:space-between;\n"
        "  gap:12px;\n"
        "  min-height:30px;\n"
        "}\n"
        ".toolbar{\n"
        "  flex:0 0 auto;\n"
        "  display:flex;\n"
        "  align-items:center;\n"
        "  gap:8px;\n"
        "}\n"
        ".tool-btn{\n"
        "  font:inherit;\n"
        "  font-size:13px;\n"
        "  font-weight:500;\n"
        "  min-height:30px;\n"
        "  min-width:auto;\n"
        "  padding:4px 10px;\n"
        "  border-radius:6px;\n"
        "  border:1px solid var(--border);\n"
        "  background:transparent;\n"
        "  color:var(--muted);\n"
        "  cursor:pointer;\n"
        "}\n"
        ".tool-btn:hover{color:var(--ink);background:var(--btn-hover)}\n"
        '.tool-btn[aria-pressed="true"]{color:var(--ink);border-color:var(--accent);background:var(--next-bg)}\n'
        ".tool-btn.is-icon{display:inline-flex;align-items:center;justify-content:center;width:30px;padding:0}\n"
        ".tool-btn.is-icon svg{width:14px;height:14px;stroke:currentColor;fill:none;stroke-width:2;stroke-linecap:round;stroke-linejoin:round}\n"
        ".tool-btn.is-icon .snd-off{display:none}\n"
        ".tool-btn.is-icon.is-muted .snd-on{display:none}\n"
        ".tool-btn.is-icon.is-muted .snd-off{display:inline}\n"
        "#beat-header{\n"
        "  margin:0;\n"
        "  flex:1 1 auto;\n"
        "  min-width:0;\n"
        "  min-height:1.35em;\n"
        "  font-size:clamp(13px,1.25vw,15px);\n"
        "  font-weight:500;\n"
        "  letter-spacing:0.01em;\n"
        "  color:var(--muted);\n"
        "  line-height:1.35;\n"
        "  overflow:hidden;\n"
        "  display:-webkit-box;\n"
        "  -webkit-line-clamp:2;\n"
        "  -webkit-box-orient:vertical;\n"
        "}\n"
        "#stage-wrap{display:flex;flex-direction:column;gap:clamp(10px,1.8vh,18px)}\n"
        "#stage-wrap[hidden],#grid-view[hidden],#sandbox-panel[hidden]{display:none}\n"
        "#stage{\n"
        "  position:relative;\n"
        "  width:100%;\n"
        "  aspect-ratio:16 / 9;\n"
        "  background:var(--stage-bg);\n"
        f"  border-radius:{stage_radius};\n"
        f"  box-shadow:{stage_shadow};\n"
        "  overflow:hidden;\n"
        "  cursor:pointer;\n"
        "  user-select:none;\n"
        "  -webkit-tap-highlight-color:transparent;\n"
        "  touch-action:pan-y;\n"
        "}\n"
        "#stage svg{\n"
        "  width:100%;\n"
        "  height:100%;\n"
        "  display:block;\n"
        "}\n"
        "#grid-view{\n"
        "  display:grid;\n"
        "  grid-template-columns:repeat(4,minmax(0,1fr));\n"
        "  gap:14px;\n"
        "  max-height:74dvh;\n"
        "  overflow-y:auto;\n"
        "  padding:2px 4px 6px 2px;\n"
        "}\n"
        ".grid-card{\n"
        "  display:flex;\n"
        "  flex-direction:column;\n"
        "  gap:8px;\n"
        "  padding:8px;\n"
        "  min-height:auto;\n"
        "  min-width:0;\n"
        "  text-align:left;\n"
        "  border-radius:10px;\n"
        "  border:1px solid var(--border);\n"
        "  background:var(--card-bg);\n"
        "}\n"
        ".grid-card.is-active{border-color:var(--accent)}\n"
        ".grid-thumb{width:100%;aspect-ratio:16/9;overflow:hidden;border-radius:6px;background:var(--stage-bg)}\n"
        ".grid-thumb svg{width:100%;height:100%;display:block}\n"
        ".grid-meta{display:flex;gap:8px;align-items:baseline;font-size:12px;line-height:1.35;color:var(--muted)}\n"
        ".grid-num{font-variant-numeric:tabular-nums;color:var(--accent);font-weight:600;flex:0 0 auto}\n"
        ".grid-label{overflow:hidden;text-overflow:ellipsis;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical}\n"
        "#sandbox-panel{width:100%;border-radius:10px;border:1px solid var(--border);background:var(--card-bg);padding:16px}\n"
        ".footer{\n"
        "  display:flex;\n"
        "  align-items:flex-start;\n"
        "  justify-content:space-between;\n"
        "  gap:16px 28px;\n"
        "}\n"
        "#caption{\n"
        "  margin:0;\n"
        "  flex:1 1 auto;\n"
        "  min-width:0;\n"
        "  max-width:62ch;\n"
        "  min-height:2.9em;\n"
        "  font-size:clamp(16px,1.65vw,20px);\n"
        "  font-weight:400;\n"
        "  line-height:1.45;\n"
        "  color:var(--ink);\n"
        "  text-wrap:pretty;\n"
        "}\n"
        "nav{\n"
        "  flex:0 0 auto;\n"
        "  display:flex;\n"
        "  align-items:center;\n"
        "  gap:10px;\n"
        "}\n"
        "nav button{\n"
        "  font:inherit;\n"
        "  font-size:15px;\n"
        "  font-weight:500;\n"
        "  min-height:44px;\n"
        "  min-width:96px;\n"
        "  padding:10px 18px;\n"
        "  border-radius:8px;\n"
        "  border:1px solid var(--border);\n"
        "  background:transparent;\n"
        "  color:var(--ink);\n"
        "  cursor:pointer;\n"
        "  transition:background-color 120ms ease,border-color 120ms ease,opacity 120ms ease;\n"
        "}\n"
        "button:hover:not(:disabled){background:var(--btn-hover)}\n"
        "#next:not(:disabled){\n"
        "  border-color:var(--accent);\n"
        "  background:var(--next-bg);\n"
        "}\n"
        "#next:hover:not(:disabled){background:var(--next-hover)}\n"
        "button:disabled{opacity:0.32;cursor:default}\n"
        "button:focus-visible{outline:2px solid var(--accent);outline-offset:2px}\n"
        ".is-empty{visibility:hidden}\n"
        "@media (max-width:960px){\n"
        "  #grid-view{grid-template-columns:repeat(2,minmax(0,1fr))}\n"
        "}\n"
        "@media (max-width:720px){\n"
        "  main{justify-content:flex-start;padding:24px 16px 28px}\n"
        "  .deck{width:100%;gap:14px}\n"
        "  #beat-header{min-height:2.7em}\n"
        "  .footer{flex-direction:column;align-items:stretch;gap:18px}\n"
        "  #caption{max-width:none;min-height:4.5em;font-size:17px;line-height:1.5}\n"
        "  nav{display:grid;grid-template-columns:1fr 1fr;gap:12px}\n"
        "  nav button{width:100%;min-height:48px}\n"
        "  #grid-view{grid-template-columns:1fr}\n"
        "}\n"
        "@media (prefers-reduced-motion:reduce){\n"
        "  #progress-fill,button{transition:none}\n"
        "}\n"
        "</style>\n"
        "</head>\n"
        f'<body data-step="1" data-kind="{first.kind}" data-mode="stage">\n'
        f'<div id="progress" role="progressbar" aria-label="Progress" aria-valuemin="1" '
        f'aria-valuemax="{total}" aria-valuenow="1">'
        f'<div id="progress-fill" style="width:{first_pct}"></div></div>\n'
        "<main>\n"
        '  <div class="deck">\n'
        '    <div class="deck-top">\n'
        f'      <p id="beat-header"{header_attrs}>{escaped_header}</p>\n'
        '      <div class="toolbar" role="toolbar" aria-label="View controls">\n'
        '        <button id="play-toggle" class="tool-btn" type="button" aria-pressed="false">Play all</button>\n'
        '        <button id="grid-toggle" class="tool-btn" type="button" aria-pressed="false">Grid</button>\n'
        '        <button id="sound-toggle" class="tool-btn is-icon" type="button" aria-pressed="true" aria-label="Mute step sounds (M)" title="Sound on (M to mute)"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M11 5 6 9H2v6h4l5 4V5z"/><path class="snd-on" d="M15.54 8.46a5 5 0 0 1 0 7.07"/><path class="snd-off" d="m22 9-6 6M16 9l6 6"/></svg></button>\n'
        f"{sandbox_btn_html}"
        "      </div>\n"
        "    </div>\n"
        '    <div id="stage-wrap">\n'
        f'      <div id="stage" role="img" aria-label="{stage_aria}">{first.svg}</div>\n'
        '      <div class="footer">\n'
        f'        <p id="caption" aria-live="polite"{caption_attrs}>{escaped_caption}</p>\n'
        '        <nav aria-label="Step navigation">\n'
        '          <button id="prev" type="button" disabled>Previous</button>\n'
        f'          <button id="next" type="button"{next_disabled}>Next</button>\n'
        "        </nav>\n"
        "      </div>\n"
        "    </div>\n"
        '    <div id="grid-view" aria-label="Light-table overview" hidden></div>\n'
        f"{sandbox_panel_html}"
        "  </div>\n"
        "</main>\n"
        f'<script id="walkthrough-data" type="application/json">{json_blob}</script>\n'
        f"<script>\n{_SCRIPT_BODY}\n</script>\n"
        "</body>\n"
        "</html>\n"
    )


def build_walkthrough(
    root: Path,
    out: Path | None = None,
    *,
    granularity: Granularity = "sentence",
    theme: Theme = "night",
    only_chapter: int | None = None,
    embed_fonts: bool = True,
) -> Path:
    """Compile `root` and write the resulting self-contained HTML file to `out`."""
    deck = compile_film(root, granularity=granularity, theme=theme, only_chapter=only_chapter)
    target = out if out is not None else root / "walkthrough.html"
    if target.is_dir():
        raise WalkthroughError(f"--out {target} is a directory; provide an HTML file path")
    html_text = render_html(deck, embed_fonts=embed_fonts)
    folder.put(target, html_text)
    return target


# CLI ----------------------------------------------------------------------------------------------

def _parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="film-walkthrough",
        description="Compile a visually-explain film folder into a self-contained click-through HTML page.",
    )
    parser.add_argument("film", type=Path, help="Path to the film folder (containing plan.txt, chN.txt, cast/)")
    parser.add_argument(
        "-o",
        "--out",
        type=Path,
        default=None,
        help="Output HTML path (defaults to <film>/walkthrough.html)",
    )
    parser.add_argument(
        "--granularity",
        choices=("sentence", "beat"),
        default="sentence",
        help="One settled keyframe per sentence (default) or per beat",
    )
    parser.add_argument(
        "--theme",
        choices=("night", "film"),
        default="night",
        help="Page ground theme: night dark ground (default) or the film's own ground",
    )
    parser.add_argument(
        "--chapter",
        type=int,
        default=None,
        help="Compile only chapter N (1-based)",
    )
    parser.add_argument(
        "--no-embed-fonts",
        action="store_true",
        help="Do not inline Geist/Geist Mono font files into the HTML",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = _parse_args(argv)
    granularity: Granularity = "beat" if args.granularity == "beat" else "sentence"
    theme: Theme = "film" if args.theme == "film" else "night"
    try:
        out_path = build_walkthrough(
            args.film,
            args.out,
            granularity=granularity,
            theme=theme,
            only_chapter=args.chapter,
            embed_fonts=not args.no_embed_fonts,
        )
    except WalkthroughError as exc:
        print(f"film-walkthrough: {exc}", file=sys.stderr)
        return 1
    print(f"walkthrough {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
