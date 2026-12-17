"""Word-picture checks 1-3: unshown_value, named_offscreen, shown_unnamed."""
from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal, TYPE_CHECKING, assert_never

from .. import cast, figure as notation, story
from ..direction import (
    Dim,
    Draw,
    Exit,
    Hide,
    Hold,
    Light,
    LightInDiagram,
    Link,
    Mark,
    Move,
    MoveInDiagram,
    Pose,
    Show,
    Tint,
    Type,
    Write,
)
from ..pictures import figure as runtime, stage

from .numbers import (
    Quantity,
    SpokenNumber,
    _WORD_RE,
    _canon,
    _is_approx_intro,
    _match_spoken_to_screen,
    extract_screen_numbers,
    extract_screen_quantities,
    film_data_values,
    is_refusal_value,
    parse_spoken_numbers,
    plan_x_numbers,
    spoken_values,
)
from .screen import (
    _SentRef,
    _film_sentences,
    _member_exited_before,
    _member_visible_at,
    _part_visible_at,
    _sentence_samples,
    _visible_text_entries_at,
    _visible_texts_at,
)
from .types import SyncFinding, VALUE_BEAT_LEAD, VIS_FLOOR

if TYPE_CHECKING:
    from ..lint import Seen


# Check 1: unshown_value -------------------------------------------------------------------------

def _figure_as_digits(sn: SpokenNumber) -> str:
    """Format `sn` as digits for an example direction value (e.g. `point eight` -> `0.8`, `192 dot 0 dot 2 dot 7` -> `192.0.2.7`)."""
    if sn.dotted:
        return sn.dotted
    num_s = format(sn.value, "f")
    if sn.raw.startswith("+") and not num_s.startswith(("+", "-")):
        num_s = f"+{num_s}"
    if sn.unit == "percent":
        return f"{num_s}%"
    if sn.unit == "degrees":
        return f"{num_s}°"
    if sn.unit:
        return f"{num_s} {sn.unit}"
    return num_s

def _cue_for_span(text: str, start: int, end: int) -> str:
    """A valid `@word` cue (without `@`) for the word of `text` that `[start, end)` ends on."""
    words_with_spans: list[tuple[int, int, str]] = []
    for m in re.finditer(r"\S+", text):
        w = str(m.group(0)).strip(story.PUNCT)
        if w:
            words_with_spans.append((m.start(), m.end(), w))
    chosen_idx: int | None = None
    for idx, (ws, we, _) in enumerate(words_with_spans):
        if ws < end and we > start:
            chosen_idx = idx
    if chosen_idx is None:
        for idx, (ws, _, _) in enumerate(words_with_spans):
            if ws <= end:
                chosen_idx = idx
    if chosen_idx is not None:
        word = words_with_spans[chosen_idx][2]
        nth = sum(1 for _, _, prev_w in words_with_spans[:chosen_idx + 1] if story._same(prev_w, word))
        return f"{word}#{nth}" if nth > 1 else word
    parts = text[start:end].split()
    last = parts[-1] if parts else text[start:end]
    return last.strip(story.PUNCT) or last

def _visible_part_for_actor(
    s: Seen,
    a: stage.Actor,
    d: cast.Drawing,
    samples: Sequence[float],
    preferred_parts: Sequence[str] = (),
) -> str | None:
    """Pick a visible part on drawing actor `a` during `samples`, preferring `preferred_parts` then its label."""
    member = s.plan.cast.get(a.member)
    cands: list[str] = []
    for p in preferred_parts:
        if p in d.parts and p not in cands:
            cands.append(p)
    if d.label is not None and d.label[0] in d.parts and d.label[0] not in cands:
        cands.append(d.label[0])
    if member is not None:
        for p in member.parts:
            if p in d.parts and p not in cands:
                cands.append(p)
    for p in d.parts:
        if p and p not in cands:
            cands.append(p)
    for p in cands:
        if any(
            not s.covered(t) and stage.presence(a, t) > VIS_FLOOR and stage._rendered_opacity(a, t, d, p) > VIS_FLOOR
            for t in samples
        ):
            return p
    return None

def _example_target(ref: _SentRef, samples: Sequence[float]) -> tuple[str, bool]:
    """Pick a real visible `(target, is_figure)` for the example direction in `unshown_value`.

    Prefers a visible drawing member and part named in this sentence's own changes, then any other
    visible drawing member and part, then a visible figure text part, falling back to `member.part`.
    """
    s = ref.seen
    sen = s.ch.sentences[ref.local_k]
    lit_parts_by_actor: dict[str, list[str]] = {}
    named_order: list[str] = []
    for c in sen.changes:
        for aid in stage._named(c):
            if aid not in named_order:
                named_order.append(aid)
        match c:
            case Light(who=who, part=part):
                aid = str(who)
                lit_parts_by_actor.setdefault(aid, []).append(str(part))
            case (
                Pose()
                | Move()
                | Link()
                | Exit()
                | Type()
                | Mark()
                | Hold()
                | Show()
                | Hide()
                | Dim()
                | LightInDiagram()
                | Draw()
                | MoveInDiagram()
                | Tint()
                | Write()
            ):
                pass
            case _ as never:
                assert_never(never)

    by_id: dict[str, stage.Actor] = {a.id: a for a in s.tl.tracks if a.kind == "drawing"}

    # 1. Prefer a visible drawing actor named in this sentence's own changes.
    for aid in named_order:
        a = by_id.get(aid)
        if a is None:
            continue
        d = s.drawings.get(a.member)
        if d is None or d.screen is not None:
            continue
        part = _visible_part_for_actor(s, a, d, samples, lit_parts_by_actor.get(aid, ()))
        if part is not None:
            return f"{a.id}.{part}", False

    # 2. Otherwise pick the first visible drawing actor on screen during this sentence.
    for a in s.tl.tracks:
        if a.kind != "drawing":
            continue
        d = s.drawings.get(a.member)
        if d is None or d.screen is not None:
            continue
        part = _visible_part_for_actor(s, a, d, samples)
        if part is not None:
            return f"{a.id}.{part}", False

    # 3. Otherwise, if a figure overlay is visible, pick a visible `<text id="...">` part of it.
    tl = s.tl
    if isinstance(tl, runtime.Timeline):
        figs = dict(tl.figures)
        trs = dict(tl.tracks_of)
        for t in samples:
            for ov in tl.overlays:
                if ov.kind != "figure" or ov.alpha(t) <= VIS_FLOOR or ov.what not in figs or ov.what not in trs:
                    continue
                fig = figs[ov.what]
                tr = trs[ov.what]
                mo = runtime.moment(fig, tr, t)
                shown_map = {p: mo.shown[p] * mo.level[p] for p in fig.parts}
                for tn in fig.texts:
                    tid = tn.get("id")
                    if tid is not None and tid != "" and notation.visible(fig, tn, shown_map) > VIS_FLOOR:
                        return f"{ov.what} {tid}", True

    return "member.part", False

def unshown_value(seens: Sequence[Seen]) -> list[SyncFinding]:
    """Flag each spoken concrete data value not visibly present on screen during its sentence.

    Written figures (decimal, scientific notation, scale suffix, sign, unit, or 2+ digits),
    spelled-out decimals, and non-version spoken dotted numbers outside set-aside non-quantity spans
    are refusal-class (`lint_only=False`); number words, single unsigned unitless non-decimal digits,
    numbers in set-aside spans that appear in the plan's X line, and ambiguous quantity conversions
    stay lint-only (`lint_only=True`, marked `"(lint only)"`).
    """
    if not seens:
        return []
    data_nums = film_data_values(seens)
    x_nums = plan_x_numbers(seens[0].plan)
    refs = _film_sentences(seens)
    out: list[SyncFinding] = []

    for ref in refs:
        sen = ref.seen.ch.sentences[ref.local_k]
        vals = spoken_values(
            ref.text, data_nums, x_line_numbers=x_nums, extra_terms=sen.introduces
        )
        if not vals:
            continue
        samples = _sentence_samples(ref)
        vis_texts: list[str] = []
        seen_txt: set[str] = set()
        screen_quants: list[Quantity] = []
        for t in samples:
            for txt, _ in _visible_text_entries_at(ref.seen, t):
                if txt not in seen_txt:
                    seen_txt.add(txt)
                    vis_texts.append(txt)
                    screen_quants.extend(extract_screen_quantities(txt))

        reported: set[tuple[Decimal | str, str]] = set()
        example_target: tuple[str, bool] | None = None
        for sn in vals:
            dedup_key: tuple[Decimal | str, str] = (sn.dotted if sn.dotted else sn.value, sn.unit)
            if dedup_key in reported:
                continue
            status = _match_spoken_to_screen(
                sn, vis_texts, screen_quants, is_approx=_is_approx_intro(ref.text, sn)
            )
            if status == "match":
                continue
            reported.add(dedup_key)
            refusal = (
                status == "miss"
                and is_refusal_value(
                    ref.text, sn, data_nums, x_line_numbers=x_nums, extra_terms=sen.introduces
                )
            )
            if refusal:
                if example_target is None:
                    example_target = _example_target(ref, samples)
                target, is_fig = example_target
                fig_digits = _figure_as_digits(sn)
                cue_w = _cue_for_span(ref.text, sn.start, sn.end)
                if is_fig:
                    fid, _, tid = target.partition(" ")
                    example = f"> {fid}.write {tid} ({fig_digits}) @{cue_w}"
                else:
                    example = f"> {target} ({fig_digits}) @{cue_w}"
                says = f'"{ref.text}" says {sn.raw}, which is not shown on screen during this sentence'
                fix = (
                    f"put {fig_digits} on a visible member or part with a value "
                    f"(e.g. `{example}`), or drop the figure from the narration"
                )
            else:
                says = f'"{sn.raw}" is spoken here but not shown on screen during this sentence (lint only)'
                fix = (
                    f"add a value showing {sn.raw} on a visible member or part during this sentence, "
                    f"or drop the figure from the narration"
                )
            out.append(SyncFinding(
                chapter=ref.chapter_n,
                sentence=ref.global_idx + 1,
                seconds=ref.film_t0,
                rule="unshown_value",
                who=sn.raw,
                says=says,
                fix=fix,
                lint_only=not refusal,
            ))
    return out

# Check 2: named_offscreen -----------------------------------------------------------------------

_ABSENCE_RE = re.compile(
    r"\b(?:"
    r"absent|gone|missing|missed|misses|omitted|excluded|dropped|removed|vanished|vanishes|"
    r"disappears?|disappeared|leaves|leaving|exits?|exited|departs?|departed|"
    r"never\s+(?:shows?\s+up|appears?|arrives?)|"
    r"not\s+(?:here|present|shown|visible|found|on\s+screen)|"
    r"no\s+longer\s+(?:here|present|shown|visible|on\s+screen)|"
    r"off[\s-]screen"
    r")\b",
    re.IGNORECASE,
)

_CLAUSE_SPLIT_RE = re.compile(
    r"[,;:—–()\[\]]|\b(?:while|whereas|although|though|but|yet|however)\b",
    re.IGNORECASE,
)

_NAME_TOK_RE = re.compile(r"[A-Za-z0-9]+(?:['’]s)?")

# Common single-word English nouns, adjectives, verbs, and generic diagram words:
# a one-word standing name in this set is ambiguous in prose and reported lint-only, never refused.
_COMMON_ONE_WORD_NAMES: frozenset[str] = frozenset({
    "flat", "white", "black", "red", "blue", "green", "yellow", "orange", "grey", "gray",
    "key", "card", "box", "table", "slot", "row", "line", "bar", "tag", "word", "text",
    "code", "data", "file", "page", "note", "list", "map", "set", "tree", "node", "root",
    "leaf", "link", "edge", "path", "step", "turn", "beat", "part", "mark", "ring", "gate",
    "pipe", "lock", "flag", "host", "port", "user", "item", "unit", "pair", "head", "tail",
    "left", "right", "top", "back", "side", "base", "core", "main", "open", "close", "read",
    "write", "send", "load", "save", "push", "pull", "call", "wait", "hold", "move", "drop",
    "copy", "pass", "fail", "true", "false", "high", "low", "long", "short", "wide", "full",
    "empty", "plain", "clean", "clear", "fast", "slow", "hot", "cold", "warm", "cool", "dark",
    "light", "new", "old", "same", "next", "last", "first", "second", "third", "good", "bad",
    "real", "half", "zero", "one", "two", "three", "four", "five", "six", "seven", "eight",
    "nine", "ten", "check", "match", "order", "point", "score", "count", "value", "level",
    "index", "query", "search", "model", "space", "gauge", "meter", "frame", "panel", "clock",
    "timer", "cache", "queue", "stack", "array", "graph", "chart", "label", "title", "input",
    "output", "state", "event", "error", "reply", "split", "merge", "shift", "scale", "slice",
    "chunk", "block", "batch", "token", "layer", "stage", "phase", "round", "group", "class",
    "field", "entry", "arrow", "curve", "angle", "plane", "chain", "store", "proxy", "route",
    "build", "patch", "watch", "serve", "print", "parse", "fetch", "share", "limit", "range",
    "bound", "drift", "noise", "pulse", "spark", "flash", "focus", "brush", "paint", "paper",
    "stone", "glass", "metal", "water", "earth", "plant", "bread", "fruit", "sweet", "fresh",
    "sharp", "rough", "small", "large", "great", "minor", "major", "extra", "inner", "outer",
    "upper", "lower", "front", "under", "above", "below", "still", "total", "final", "local",
    "quick", "brief", "exact", "simple", "single", "double", "triple", "normal", "common",
    "custom", "active", "static", "global", "public", "shared", "hidden", "silent", "broken",
    "closed", "locked", "packed", "sorted", "ranked", "scored", "cached", "queued", "linked",
    "nested", "hashed", "parsed", "signed", "sealed", "coffee", "tyre", "tire", "bike", "door",
    "wall", "room", "book", "desk", "hand", "face", "eye", "body", "wing", "foot", "road",
    "lane", "track", "train", "ship", "boat", "cart", "lamp", "bell", "coin", "dice", "ball",
    "cube", "cone", "disk", "disc", "wire", "cord", "tape", "film", "lens", "grid", "mesh",
    "hole", "plug", "jack", "knob", "dial", "gear", "pump", "tank", "tube", "coil", "cell",
    "atom", "ion", "wave", "beam", "ray", "arc", "dot", "bit", "byte", "char", "sign", "pin",
    "tab", "pad", "cap", "lid", "lip", "rim", "tip", "hub", "arm", "leg", "jaw", "fin", "pod",
    "bin", "bag", "cup", "jar", "pot", "pan", "can", "tin", "jug", "mug", "hat", "tie", "bow",
    "web", "net", "pen", "ink", "dye", "oil", "gas", "ice", "air", "sun", "sky", "sea", "bay",
    "log", "cat", "dog", "owl", "ant", "bee", "fox", "bat", "rat", "pig", "cow", "hen", "bug",
    "fly", "elk", "ram", "ape", "guy", "man", "boy", "kid", "son", "dad", "mom", "age", "day",
    "end", "way", "job", "law", "tax", "fee", "pay", "sum", "add", "sub", "mul", "div", "mod",
    "min", "max", "avg", "std", "var", "err", "res", "req", "ack", "syn", "fin", "rst", "get",
    "put", "run", "use", "try", "ask", "say", "see", "cut", "fit", "hit", "mix", "fix", "let",
    "win", "won", "aid", "aim", "act", "art", "encoder", "decoder", "server", "client",
    "worker", "leader", "router", "switch", "bridge", "broker", "driver", "parser", "reader",
    "writer", "sender", "master", "player", "viewer", "helper", "filter", "sensor", "buffer",
    "stream", "socket", "packet", "signal", "beacon", "cursor", "anchor", "marker", "banner",
    "button", "window", "screen", "canvas", "border", "margin", "header", "footer", "column",
    "widget", "drawer", "folder", "bucket", "record", "object", "vector", "matrix", "tensor",
    "scalar", "number", "string", "symbol", "letter", "phrase", "clause", "source", "target",
    "result", "answer", "metric", "weight", "radius", "height", "length", "volume", "energy",
    "charge", "spring", "piston", "handle", "funnel", "needle", "magnet", "mirror", "prism",
    "engine", "boiler", "fridge", "heater", "cooler", "runner", "walker", "keeper", "judge",
    "puncture",
})

@dataclass(frozen=True)
class _NameToken:
    raw: str
    low: str
    start: int
    end: int
    possessive: bool

@dataclass(frozen=True)
class _NameMatch:
    mid: str
    member: story.Member
    standing: str
    tok_start: int
    tok_end: int
    char_start: int
    char_end: int
    lint_only: bool

def _words_of(text: str) -> tuple[str, ...]:
    return tuple(str(m.group(0)) for m in _WORD_RE.finditer(text.casefold()))

def _phrase_in_words(needle: tuple[str, ...], haystack: tuple[str, ...]) -> bool:
    if not needle or len(needle) > len(haystack):
        return False
    m = len(needle)
    for i in range(len(haystack) - m + 1):
        if haystack[i:i + m] == needle:
            return True
    return False

def _says_name(standing: str, text: str) -> bool:
    """Whole-word, case- and punctuation-insensitive check that `text` speaks `standing`."""
    return _phrase_in_words(_words_of(standing), _words_of(text))

def _name_tokens(text: str) -> list[_NameToken]:
    out: list[_NameToken] = []
    for m in _NAME_TOK_RE.finditer(text):
        raw = str(m.group(0))
        if raw.endswith(("'s", "’s")):
            base = raw[:-2].casefold()
            out.append(_NameToken(raw=raw, low=base, start=m.start(), end=m.end(), possessive=True))
        else:
            out.append(_NameToken(raw=raw, low=raw.casefold(), start=m.start(), end=m.end(), possessive=False))
    return out

def _is_plural_of(tok_low: str, word_low: str) -> bool:
    if len(word_low) < 2:
        return False
    if tok_low == word_low + "s":
        return True
    if tok_low == word_low + "es" and word_low.endswith(("s", "x", "z", "ch", "sh")):
        return True
    if word_low.endswith("y") and len(word_low) >= 3 and word_low[-2] not in "aeiou":
        if tok_low == word_low[:-1] + "ies":
            return True
    return False

def _clause_spans(text: str) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    pos = 0
    for m in _CLAUSE_SPLIT_RE.finditer(text):
        if m.start() > pos:
            spans.append((pos, m.start()))
        pos = m.end()
    if pos < len(text):
        spans.append((pos, len(text)))
    return spans

def _exempt_match_indices(text: str, matches: Sequence[_NameMatch]) -> set[int]:
    """Return indices of `_NameMatch`es governed by an absence word in the same clause."""
    exempt: set[int] = set()
    for c_start, c_end in _clause_spans(text):
        clause = text[c_start:c_end]
        abs_matches = list(_ABSENCE_RE.finditer(clause))
        if not abs_matches:
            continue
        in_clause = [
            idx for idx, nm in enumerate(matches)
            if nm.char_start >= c_start and nm.char_end <= c_end
        ]
        if not in_clause:
            continue
        for am in abs_matches:
            a_start = c_start + am.start()
            a_end = c_start + am.end()

            def _dist(idx: int) -> int:
                nm = matches[idx]
                if nm.char_end <= a_start:
                    return a_start - nm.char_end
                if nm.char_start >= a_end:
                    return nm.char_start - a_end
                return 0

            def _between_abs(idx: int) -> str:
                nm = matches[idx]
                if nm.char_end <= a_start:
                    return text[nm.char_end:a_start]
                if nm.char_start >= a_end:
                    return text[a_end:nm.char_start]
                return ""

            direct = [
                idx for idx in in_clause
                if re.search(r"\b(?:and|or)\b", _between_abs(idx), re.IGNORECASE) is None
            ]
            cands = direct if direct else in_clause
            nearest = min(cands, key=_dist)
            exempt.add(nearest)
            nearest_nm = matches[nearest]
            if nearest_nm.char_end <= a_start:
                for other_idx in in_clause:
                    if other_idx == nearest:
                        continue
                    other_nm = matches[other_idx]
                    if other_nm.char_end <= nearest_nm.char_start:
                        between = text[other_nm.char_end:nearest_nm.char_start].strip().casefold()
                        if between in ("and", "or", "&"):
                            exempt.add(other_idx)
            elif nearest_nm.char_start >= a_end:
                for other_idx in in_clause:
                    if other_idx == nearest:
                        continue
                    other_nm = matches[other_idx]
                    if other_nm.char_start >= nearest_nm.char_end:
                        between = text[nearest_nm.char_end:other_nm.char_start].strip().casefold()
                        if between in ("and", "or", "&"):
                            exempt.add(other_idx)
    return exempt

def _resolve_name_matches(
    text: str,
    sorted_members: Sequence[tuple[str, story.Member, str, tuple[str, ...]]],
    other_name_words: dict[str, set[str]],
    duplicate_names: frozenset[tuple[str, ...]],
    x_quoted_words: frozenset[str],
) -> list[_NameMatch]:
    """Resolve declared standing names in `text` longest-first, classifying ambiguous one-word names as lint-only,
    and matching possessives/plurals only after exact longest-first resolution."""
    toks = _name_tokens(text)
    if not toks:
        return []
    claimed: list[bool] = [False] * len(toks)
    sent_quotes: list[tuple[int, int, tuple[str, ...]]] = [
        (qm.start(), qm.end(), _words_of(str(qm.group(0))[1:-1]))
        for qm in story._QUOTED.finditer(text)
    ]

    def _is_lint_only(mid: str, name_words: tuple[str, ...], tok_idx: int) -> bool:
        if len(name_words) >= 2:
            return name_words in duplicate_names
        w = name_words[0]
        if w in other_name_words[mid]:
            return True
        if w in x_quoted_words:
            return True
        if w in _COMMON_ONE_WORD_NAMES:
            return True
        tok = toks[tok_idx]
        raw_base = tok.raw[:-2] if tok.possessive else tok.raw
        if raw_base.islower() and raw_base.isalpha():
            for qs, qe, qwords in sent_quotes:
                if qs <= tok.start and tok.end <= qe and qwords != name_words:
                    return True
        return False

    matches: list[_NameMatch] = []

    # Pass 1: exact matches, longest declared name first.
    for mid, member, standing, name_words in sorted_members:
        m_len = len(name_words)
        if m_len == 0 or m_len > len(toks):
            continue
        for i in range(len(toks) - m_len + 1):
            if any(claimed[i:i + m_len]):
                continue
            if all(not toks[i + k].possessive and toks[i + k].low == name_words[k] for k in range(m_len)):
                for k in range(m_len):
                    claimed[i + k] = True
                matches.append(_NameMatch(
                    mid=mid,
                    member=member,
                    standing=standing,
                    tok_start=i,
                    tok_end=i + m_len,
                    char_start=toks[i].start,
                    char_end=toks[i + m_len - 1].end,
                    lint_only=_is_lint_only(mid, name_words, i),
                ))

    # Pass 2: possessives and plurals on remaining unclaimed tokens, longest declared name first.
    for mid, member, standing, name_words in sorted_members:
        m_len = len(name_words)
        if m_len == 0 or m_len > len(toks):
            continue
        last_w = name_words[-1]
        for i in range(len(toks) - m_len + 1):
            if any(claimed[i:i + m_len]):
                continue
            if not all(not toks[i + k].possessive and toks[i + k].low == name_words[k] for k in range(m_len - 1)):
                continue
            last_tok = toks[i + m_len - 1]
            if last_tok.possessive:
                ok = last_tok.low == last_w or _is_plural_of(last_tok.low, last_w)
            else:
                ok = _is_plural_of(last_tok.low, last_w)
            if ok:
                for k in range(m_len):
                    claimed[i + k] = True
                matches.append(_NameMatch(
                    mid=mid,
                    member=member,
                    standing=standing,
                    tok_start=i,
                    tok_end=i + m_len,
                    char_start=toks[i].start,
                    char_end=last_tok.end,
                    lint_only=_is_lint_only(mid, name_words, i),
                ))

    matches.sort(key=lambda nm: nm.char_start)
    return matches

def named_offscreen(seens: Sequence[Seen]) -> list[SyncFinding]:
    """Flag each sentence that speaks a member's standing name while neither the member nor its
    standing name's words appear visibly on screen during the sentence.

    Resolves longest declared name first; refuses only unambiguous references (2+ word standing
    names, or 1-word names that are not common words, not part of another member's standing name or
    X-line quoted phrase, and not lower-case words inside another quoted phrase in the sentence).
    An absence word exempts only the member it governs in the same clause.
    """
    if not seens:
        return []
    plan = seens[0].plan
    named_members: list[tuple[str, story.Member, str, tuple[str, ...]]] = []
    for mid, member in plan.cast.items():
        standing = story.standing_name(member)
        if standing:
            nwords = _words_of(standing)
            if nwords:
                named_members.append((mid, member, standing, nwords))
    if not named_members:
        return []

    sorted_members = sorted(named_members, key=lambda item: (-len(item[3]), item[0]))
    other_name_words: dict[str, set[str]] = {}
    name_counts: dict[tuple[str, ...], int] = {}
    for mid, _, _, nwords in named_members:
        name_counts[nwords] = name_counts.get(nwords, 0) + 1
    duplicate_names = frozenset(nw for nw, cnt in name_counts.items() if cnt > 1)
    for mid, _, _, _ in named_members:
        words_set: set[str] = set()
        for other_mid, _, _, other_nw in named_members:
            if other_mid != mid:
                words_set.update(other_nw)
        other_name_words[mid] = words_set

    x_quoted_set: set[str] = set()
    for qm in story._QUOTED.finditer(plan.example):
        qwords = _words_of(str(qm.group(0))[1:-1])
        if len(qwords) >= 2:
            x_quoted_set.update(qwords)
    x_quoted_words = frozenset(x_quoted_set)

    out: list[SyncFinding] = []
    for ref in _film_sentences(seens):
        matches = _resolve_name_matches(
            ref.text, sorted_members, other_name_words, duplicate_names, x_quoted_words
        )
        if not matches:
            continue
        exempt = _exempt_match_indices(ref.text, matches)
        active = [nm for idx, nm in enumerate(matches) if idx not in exempt]
        if not active:
            continue

        # Collapse multiple active mentions of the same member in one sentence:
        # refusal if any active mention is unambiguous, else lint-only.
        by_mid: dict[str, tuple[story.Member, str, bool]] = {}
        for nm in active:
            prev = by_mid.get(nm.mid)
            if prev is None:
                by_mid[nm.mid] = (nm.member, nm.standing, nm.lint_only)
            else:
                by_mid[nm.mid] = (prev[0], prev[1], prev[2] and nm.lint_only)

        samples = _sentence_samples(ref)
        vis_texts: list[str] | None = None
        for mid, (member, standing, is_lint_only) in by_mid.items():
            if any(_member_visible_at(ref.seen, mid, t) for t in samples):
                continue
            if vis_texts is None:
                seen_t: set[str] = set()
                vis_texts = []
                for t in samples:
                    for txt in _visible_texts_at(ref.seen, t):
                        if txt not in seen_t:
                            seen_t.add(txt)
                            vis_texts.append(txt)
            if any(_says_name(standing, txt) for txt in vis_texts):
                continue
            if _member_exited_before(ref.seen, mid, ref.t0):
                keep_repair = f"keep `{mid}` on screen (remove or move `> {mid}.exit` after this sentence, or bring it back)"
            elif member.poses:
                keep_repair = f"keep `{mid}` on screen (pose `> {mid}.{member.poses[0]}` before naming it)"
            else:
                keep_repair = f"keep `{mid}` on screen (bring it on before naming it)"
            fix = (
                f'{keep_repair}, write "{standing}" on the visible part that stands for it '
                f'(e.g. `> member.part ({standing})`), or drop "{standing}" from the sentence'
            )
            suffix = " (lint only)" if is_lint_only else ""
            out.append(SyncFinding(
                chapter=ref.chapter_n,
                sentence=ref.global_idx + 1,
                seconds=ref.film_t0,
                rule="named_offscreen",
                who=mid,
                says=(
                    f'"{ref.text}" names `{mid}` ("{standing}"), but neither `{mid}` nor "{standing}" '
                    f"is visibly on screen during this sentence{suffix}"
                ),
                fix=fix,
                lint_only=is_lint_only,
            ))
    return out

# Check 3: shown_unnamed -------------------------------------------------------------------------

_STOP_WORDS: frozenset[str] = frozenset({
    "a",
    "an",
    "the",
    "of",
    "to",
    "in",
    "on",
    "at",
    "by",
    "for",
    "is",
    "it",
    "vs",
    "and",
    "or",
})

_COMPOUND_EXPR_RE = re.compile(r"\bvs\b|\+|\s[-−]\s", re.IGNORECASE)

def _subsequence_in(needle: Sequence[Decimal], haystack: Sequence[Decimal]) -> bool:
    """Whether `needle` appears as a contiguous ordered subsequence of `haystack`."""
    m = len(needle)
    if m == 0 or m > len(haystack):
        return False
    for i in range(len(haystack) - m + 1):
        if list(haystack[i:i + m]) == list(needle):
            return True
    return False

def _word_matches(word: str, sentence_words: frozenset[str]) -> bool:
    if word in sentence_words:
        return True
    if word + "s" in sentence_words or word + "es" in sentence_words:
        return True
    if len(word) > 3 and word.endswith("s") and word[:-1] in sentence_words:
        return True
    return False

def _first_spoken_index(
    val: str,
    sent_words: Sequence[frozenset[str]],
    sent_nums: Sequence[tuple[Decimal, ...]],
) -> int | None:
    """Earliest global sentence index where `val` is named by the narration, or None if never spoken."""
    nums = extract_screen_numbers(val)
    if nums:
        if len(nums) == 1:
            target = nums[0]
            for g, snums in enumerate(sent_nums):
                if target in snums:
                    return g
            return None
        # Compound expression / comparison ("0.48 + 0.48", "0.48 - 0.48", "0.96 vs 0.00"):
        # satisfied once every constituent number has been spoken in the film.
        if _COMPOUND_EXPR_RE.search(val) is not None:
            needed = set(nums)
            seen_so_far: set[Decimal] = set()
            for g, snums in enumerate(sent_nums):
                seen_so_far.update(snums)
                if needed <= seen_so_far:
                    return g
            return None
        # Coordinate / ordered multi-number value like "(0.8, 0.6)" or "SYN-ACK 5000, ack 1001":
        # require ordered contiguous match in one sentence so "(0.6, 0.8)" does not satisfy "(0.8, 0.6)".
        for g, snums in enumerate(sent_nums):
            if _subsequence_in(nums, snums):
                return g
        return None

    # Pure-word value (e.g. "cosine", "multiply, add"): match all content words in one sentence.
    cwords = [w for w in _words_of(val) if len(w) >= 2 and w not in _STOP_WORDS]
    if not cwords:
        return None
    for g, sw in enumerate(sent_words):
        if all(_word_matches(w, sw) for w in cwords):
            return g
    return None

def _allow_early(
    first_shown: int,
    first_named: int,
    refs: Sequence[_SentRef],
    *,
    allow_same_beat_lead: bool,
) -> bool:
    """Whether showing at `first_shown` before naming at `first_named` is within the allowed lead."""
    if first_shown >= first_named:
        return True
    same_beat = refs[first_shown].beat_key == refs[first_named].beat_key
    if first_shown == 0 and same_beat:
        return True
    if allow_same_beat_lead and same_beat and first_named - first_shown <= VALUE_BEAT_LEAD:
        return True
    return False

def _part_shows_value_in(ref: _SentRef, member_id: str, part: str, val: str, samples: Sequence[float]) -> bool:
    """Whether `member_id.part` displays `val` at some sample time during `ref`."""
    d = ref.seen.drawings.get(member_id)
    if d is None or d.screen is not None:
        return False
    want_nums = extract_screen_numbers(val)
    for t in samples:
        if ref.seen.covered(t):
            continue
        for a in ref.seen.tl.tracks:
            if a.kind != "drawing" or a.member != member_id or stage.presence(a, t) <= VIS_FLOOR:
                continue
            for pl in stage._part_value_placements(a, t, d, stage.place(a, t), ref.seen.text_min):
                if pl.part == part and pl.u > 0.0:
                    if pl.inside and stage._rendered_opacity(a, t, d, part) <= VIS_FLOOR:
                        continue
                    if pl.text == val or (want_nums and extract_screen_numbers(pl.text) == want_nums):
                        return True
    return False

type _OwnerKind = Literal["actor", "part", "diagram"]

def _owner_texts_at(
    s: Seen,
    owner_kind: _OwnerKind,
    actor_id: str,
    part: str,
    t: float,
) -> list[str]:
    """Visible value texts currently displayed on the specific owner (`actor`, `actor.part`, or `diagram.part`)."""
    if owner_kind == "diagram":
        tl = s.tl
        if not isinstance(tl, runtime.Timeline):
            return []
        figs = dict(tl.figures)
        trs = dict(tl.tracks_of)
        out_fig: list[str] = []
        for ov in tl.overlays:
            if ov.kind != "figure" or ov.what != actor_id or ov.alpha(t) <= VIS_FLOOR:
                continue
            if actor_id not in figs or actor_id not in trs:
                continue
            fig = figs[actor_id]
            tr = trs[actor_id]
            mo = runtime.moment(fig, tr, t)
            shown_map = {p: mo.shown[p] * mo.level[p] for p in fig.parts}
            for tn in fig.texts:
                if tn.get("id") != part:
                    continue
                if notation.visible(fig, tn, shown_map) <= VIS_FLOOR:
                    continue
                if part in mo.text:
                    frm, to, u = mo.text[part]
                    if u < 0.6 and frm:
                        out_fig.append(frm)
                    if to:
                        out_fig.append(to)
                else:
                    txt = notation.content(tn)
                    if txt:
                        out_fig.append(txt)
        return out_fig

    if s.covered(t):
        return []

    out: list[str] = []
    for a in s.tl.tracks:
        if a.kind != "drawing" or a.id != actor_id or stage.presence(a, t) <= VIS_FLOOR:
            continue
        d = s.drawings.get(a.member)
        if d is None or d.screen is not None:
            continue
        if owner_kind == "actor":
            if d.label is not None:
                if stage._rendered_opacity(a, t, d, d.label[0]) > VIS_FLOOR:
                    lbl_name, lbl_val, lbl_u = stage._label_words(a, t, d, text_min=s.text_min)
                    if lbl_val and lbl_u > 0.5:
                        out.append(lbl_val)
                    elif lbl_name and a.name is None:
                        out.append(lbl_name)
            else:
                for s_t, e_t, val in a.values:
                    if val and s_t - stage.FADE < t < e_t + stage.FADE and stage._window(t, s_t, e_t) > VIS_FLOOR:
                        out.append(val)
        else:  # owner_kind == "part"
            if stage._in_label_value(d, part, s.text_min):
                if d.label is not None and stage._rendered_opacity(a, t, d, d.label[0]) > VIS_FLOOR:
                    lbl_name, lbl_val, lbl_u = stage._label_words(a, t, d, text_min=s.text_min)
                    if lbl_val and lbl_u > 0.5:
                        out.append(lbl_val)
                    elif lbl_name and a.name is None:
                        out.append(lbl_name)
            else:
                for pl in stage._part_value_placements(a, t, d, stage.place(a, t), s.text_min):
                    if pl.part == part and pl.text and pl.u > 0.0:
                        if pl.inside and stage._rendered_opacity(a, t, d, part) <= VIS_FLOOR:
                            continue
                        out.append(pl.text)
    return out

def _owner_shows_value_in(
    ref: _SentRef,
    owner_kind: _OwnerKind,
    actor_id: str,
    part: str,
    val: str,
    samples: Sequence[float],
) -> bool:
    """Whether the specific owner visibly displays `val` at some sample time during `ref`."""
    want_nums = extract_screen_numbers(val)
    want_words = _words_of(val)
    # Strip leading copy name (e.g. `ant 3` on `card:ant` is rendered as `3` beside `ant`).
    copy_name = actor_id.partition(":")[2] if ":" in actor_id else ""
    stripped = stage._strip(copy_name, val) if copy_name else val
    stripped_words = _words_of(stripped)
    for t in samples:
        for vt in _owner_texts_at(ref.seen, owner_kind, actor_id, part, t):
            if vt == val or vt == stripped:
                return True
            if want_nums:
                vt_nums = extract_screen_numbers(vt)
                if _subsequence_in(want_nums, vt_nums):
                    # If `val` also carries non-numeric words (beyond the copy name), check them too.
                    non_num_words = [w for w in stripped_words if not w.isdigit()]
                    if not non_num_words or all(w in _words_of(vt) for w in non_num_words):
                        return True
            elif want_words and _phrase_in_words(want_words, _words_of(vt)):
                return True
    return False

def _spoken_num_seq(text: str) -> tuple[Decimal, ...]:
    """Sequence of spoken numbers in `text`, expanding dotted numbers into their digit runs."""
    seq: list[Decimal] = []
    for sn in parse_spoken_numbers(text):
        if sn.dotted:
            seq.extend(_canon(Decimal(seg)) for seg in sn.dotted.split("."))
        else:
            seq.append(sn.value)
    return tuple(seq)

def shown_unnamed(seens: Sequence[Seen]) -> list[SyncFinding]:
    """Flag standing-named members, value-bearing hidden parts, and values shown before narration names them (lint only)."""
    if not seens:
        return []
    plan = seens[0].plan
    refs = _film_sentences(seens)
    if not refs:
        return []

    all_samples: list[list[float]] = [_sentence_samples(ref) for ref in refs]
    sent_words: list[frozenset[str]] = [frozenset(_words_of(ref.text)) for ref in refs]
    sent_nums: list[tuple[Decimal, ...]] = [_spoken_num_seq(ref.text) for ref in refs]

    out: list[SyncFinding] = []

    # 1. Standing-named members.
    for mid, member in plan.cast.items():
        standing = story.standing_name(member)
        if not standing:
            continue
        first_named = next((g for g, ref in enumerate(refs) if _says_name(standing, ref.text)), None)
        if first_named is None:
            continue  # backdrop: never spoken anywhere in the film
        first_shown = next(
            (g for g, ref in enumerate(refs) if any(_member_visible_at(ref.seen, mid, t) for t in all_samples[g])),
            None,
        )
        if first_shown is None:
            continue
        if not _allow_early(first_shown, first_named, refs, allow_same_beat_lead=False):
            ref = refs[first_shown]
            out.append(SyncFinding(
                chapter=ref.chapter_n,
                sentence=ref.global_idx + 1,
                seconds=ref.film_t0,
                rule="shown_unnamed",
                who=mid,
                says=(
                    f'`{mid}` ("{standing}") becomes visible here before the narration names it '
                    f"in sentence {first_named + 1} (lint only)"
                ),
                fix=f"delay bringing `{mid}` on screen until sentence {first_named + 1}, or name \"{standing}\" here",
                lint_only=True,
            ))

    # Collect every value assigned to drawing parts (and all direction values) across the film,
    # preserving full instance ids (`card:ant`, not `card`).
    part_values: dict[tuple[str, str], list[str]] = {}
    directed_values: list[tuple[_OwnerKind, str, str, str, str]] = []  # (kind, actor_id, part, owner, val)
    seen_directed: set[tuple[_OwnerKind, str, str, str]] = set()
    for s in seens:
        for sen in s.ch.sentences:
            for c in sen.changes:
                match c:
                    case Light(who=who, part=part, value=value):
                        if value:
                            key = (str(who.member), str(part))
                            vals = part_values.setdefault(key, [])
                            if value not in vals:
                                vals.append(value)
                            who_id = str(who)
                            part_s = str(part)
                            dkey: tuple[_OwnerKind, str, str, str] = ("part", who_id, part_s, value)
                            if dkey not in seen_directed:
                                seen_directed.add(dkey)
                                directed_values.append(("part", who_id, part_s, f"{who_id}.{part_s}", value))
                    case Pose(who=who, value=value):
                        if value:
                            who_id = str(who)
                            dkey = ("actor", who_id, "", value)
                            if dkey not in seen_directed:
                                seen_directed.add(dkey)
                                directed_values.append(("actor", who_id, "", who_id, value))
                    case Write(diagram=diagram, part=part, text=text):
                        if text:
                            diag_s = str(diagram)
                            part_s = str(part)
                            dkey = ("diagram", diag_s, part_s, text)
                            if dkey not in seen_directed:
                                seen_directed.add(dkey)
                                directed_values.append(("diagram", diag_s, part_s, f"{diag_s}.{part_s}", text))
                    case (
                        Move()
                        | Link()
                        | Exit()
                        | Type()
                        | Mark()
                        | Hold()
                        | Show()
                        | Hide()
                        | Dim()
                        | LightInDiagram()
                        | Draw()
                        | MoveInDiagram()
                        | Tint()
                    ):
                        pass
                    case _ as never:
                        assert_never(never)

    # 2. Hidden drawing parts carrying a single distinct value (e.g. arrows in a vector plane).
    # If such a part becomes visible naked (without its value) before the narration first names
    # its value, flag it with zero lead allowance.
    flagged_vals: set[tuple[str, str]] = set()
    drawings_all: dict[str, cast.Drawing] = {}
    for s in seens:
        for mid, drw in s.drawings.items():
            drawings_all.setdefault(mid, drw)

    for (mid, part), vals in part_values.items():
        if len(vals) != 1:
            continue
        member = plan.cast.get(mid)
        d = drawings_all.get(mid)
        if member is None or d is None or d.screen is not None or part not in d.parts:
            continue
        if stage._in_label(d, part):
            continue
        # Only parts that are hidden in at least one pose (newly-revealed elements, not permanent body parts).
        if not any(stage._part_opacity(d, p, part) <= 1e-6 for p in member.poses):
            continue
        val = vals[0]
        first_named = _first_spoken_index(val, sent_words, sent_nums)
        if first_named is None:
            continue
        first_part_vis = next(
            (g for g, ref in enumerate(refs) if any(_part_visible_at(ref.seen, mid, part, t) for t in all_samples[g])),
            None,
        )
        if first_part_vis is None:
            continue
        has_val_already = _part_shows_value_in(refs[first_part_vis], mid, part, val, all_samples[first_part_vis])
        if not _allow_early(first_part_vis, first_named, refs, allow_same_beat_lead=has_val_already):
            ref = refs[first_part_vis]
            flagged_vals.add((f"{mid}.{part}", val))
            out.append(SyncFinding(
                chapter=ref.chapter_n,
                sentence=ref.global_idx + 1,
                seconds=ref.film_t0,
                rule="shown_unnamed",
                who=f"{mid}.{part}",
                says=(
                    f"`{mid}.{part}` (carrying `{val}`) becomes visible here before the narration "
                    f"names it in sentence {first_named + 1} (lint only)"
                ),
                fix=(
                    f"keep `{part}` hidden in the pose used here and reveal `{mid}.{part}` in "
                    f"sentence {first_named + 1}, or introduce `{val}` here"
                ),
                lint_only=True,
            ))

    # 3. Values displayed on screen (from Pose, Light, Write) before narration names them,
    # checked strictly on the owner that displays the value.
    for owner_kind, actor_id, part, owner, val in directed_values:
        base_mid = actor_id.partition(":")[0]
        if (f"{base_mid}.{part}" if part else base_mid, val) in flagged_vals or (owner, val) in flagged_vals:
            continue
        # Skip a value that simply repeats its member's standing name (covered by category 1).
        base_member = plan.cast.get(base_mid)
        if base_member is not None:
            st_name = story.standing_name(base_member)
            if st_name and story.redundant_value(val, st_name):
                continue
        first_named = _first_spoken_index(val, sent_words, sent_nums)
        if first_named is None:
            continue
        first_vis = next(
            (
                g
                for g, ref in enumerate(refs)
                if _owner_shows_value_in(ref, owner_kind, actor_id, part, val, all_samples[g])
            ),
            None,
        )
        if first_vis is None:
            continue
        if not _allow_early(first_vis, first_named, refs, allow_same_beat_lead=True):
            ref = refs[first_vis]
            out.append(SyncFinding(
                chapter=ref.chapter_n,
                sentence=ref.global_idx + 1,
                seconds=ref.film_t0,
                rule="shown_unnamed",
                who=owner,
                says=(
                    f"value `{val}` on `{owner}` appears on screen here before the narration "
                    f"names it in sentence {first_named + 1} (lint only)"
                ),
                fix=(
                    f"move the value `({val})` on `{owner}` to sentence {first_named + 1} "
                    f"(or at most one sentence earlier in the same beat)"
                ),
                lint_only=True,
            ))

    return out
