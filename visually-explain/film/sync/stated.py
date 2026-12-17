"""Stated-step sync checks and extra lint rules (spoken_letter, small_subject)."""
from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from decimal import Decimal
from typing import TYPE_CHECKING, assert_never

from .. import cast, story
from ..direction import (
    Dim,
    Direction,
    Draw,
    Exit,
    Hide,
    Hold,
    Home,
    Light,
    LightInDiagram,
    Link,
    Mark,
    Move,
    MoveInDiagram,
    Pose,
    Show,
    Target,
    Tint,
    Type,
    Write,
)
from ..pictures import figure as runtime, stage

from .numbers import (
    Quantity,
    SpokenNumber,
    _SCALES,
    _TEENS,
    _TENS,
    _UNITS,
    _UNIT_WORDS,
    _counts_following_noun,
    _direction_texts,
    _is_approx_intro,
    _is_ordering_label,
    _is_pronoun_one,
    _is_set_aside,
    _match_spoken_to_screen,
    _non_refusal_spans,
    extract_screen_quantities,
    parse_spoken_numbers,
)
from .screen import (
    _SentRef,
    _film_sentences,
    _member_exited_before,
    _member_visible_at,
    _sentence_samples,
    _visible_text_entries_at,
    _visible_texts_at,
)
from .types import STATED_REFUSALS, SyncFinding, VIS_FLOOR, _NUMBERED_PART_RE
from .values import (
    _COMMON_ONE_WORD_NAMES,
    _clause_spans,
    _cue_for_span,
    _example_target,
    _figure_as_digits,
    _is_plural_of,
    _name_tokens,
    _says_name,
    _words_of,
    named_offscreen,
)

if TYPE_CHECKING:
    from ..lint import Seen


# Stated-step checks (`STATED_IDS`; refusal vs lint-only controlled by `STATED_REFUSALS`) --------

_STATED_MIN_WORDS = 6

_UNCHANGED_LEAD = 0.12  # s before t0: < GAP - FADE (0.20) so prior Light fade ends, < FOCUS/ENTER so uncued entrances/focus shifts show

_DOING_VERB_RE = re.compile(
    r"\b(?:"
    r"add(?:s|ed|ing)?|build(?:s|ing)?|built|calculat(?:e|es|ed|ing)|check(?:s|ed|ing)?|"
    r"compar(?:e|es|ed|ing)|comput(?:e|es|ed|ing)|count(?:s|ed|ing)?|divid(?:e|es|ed|ing)|"
    r"enter(?:s|ed|ing)?|feed(?:s|ing)?|fed|find(?:s|ing)?|found|grow(?:s|ing)?|"
    r"hash(?:es|ed|ing)?|hunt(?:s|ed|ing)?|jump(?:s|ed|ing)?|keep(?:s|ing)?|kept|"
    r"land(?:s|ed|ing)?|learn(?:s|ed|ing)?|link(?:s|ed|ing)?|look(?:s|ed|ing)?|lookup|"
    r"map(?:s|ped|ping)?|match(?:es|ed|ing)?|measur(?:e|es|ed|ing)|mov(?:e|es|ed|ing)|"
    r"multipl(?:y|ies|ied|ying)|open(?:s|ed|ing)?|overwrit(?:e|es|ing)|pack(?:s|ed|ing)?|"
    r"pil(?:e|es|ed|ing)|plac(?:e|es|ed|ing)|plot(?:s|ted|ting)?|point(?:s|ed|ing)?|"
    r"promis(?:e|es|ed|ing)|pull(?:s|ed|ing)?|push(?:es|ed|ing)?|put(?:s|ting)?|"
    r"rank(?:s|ed|ing)?|read(?:s|ing)?|return(?:s|ed|ing)?|run(?:s|ning)?|"
    r"scan(?:s|ned|ning)?|scor(?:e|es|ed|ing)|search(?:es|ed|ing)?|send(?:s|ing)?|sent|"
    r"shar(?:e|es|ed|ing)|shift(?:s|ed|ing)?|show(?:s|ed|ing|n)?|sort(?:s|ed|ing)?|"
    r"split(?:s|ting)?|stor(?:e|es|ed|ing)|subtract(?:s|ed|ing)?|sum(?:s|med|ming)?|"
    r"swap(?:s|ped|ping)?|tak(?:e|es|ing)|took|tell(?:s|ing)?|turn(?:s|ed|ing)?|"
    r"walk(?:s|ed|ing)?|writ(?:e|es|ing)|wrote"
    r")\b",
    re.IGNORECASE,
)

_REST_VERB_RE = re.compile(
    r"\b(?:rest(?:s|ed|ing)?|idl(?:e|es|ed|ing)|reset(?:s|ting)?|stop(?:s|ped|ping)?|"
    r"finish(?:es|ed|ing)?|clear(?:s|ed|ing)?|wait(?:s|ed|ing)?|calm(?:s|ed|ing)?|"
    r"settl(?:e|es|ed|ing)|done)\b",
    re.IGNORECASE,
)

_EXIT_EXCUSE_RE = re.compile(
    r"\b(?:leav(?:e|es|ing)|left\s+the|exit(?:s|ed|ing)?|disappear(?:s|ed|ing)?|"
    r"vanish(?:es|ed|ing)?|clear(?:s|ed|ing)?|go(?:es)?\s+away|step(?:s|ped|ping)?\s+aside|"
    r"drop(?:s|ped|ping)?\s+out|out\s+of\s+the\s+way|mov(?:e|es|ed|ing)\s+aside|"
    r"fad(?:e|es|ed|ing)\s+out|remov(?:e|es|ed|ing)|gone)\b",
    re.IGNORECASE,
)

_SINGLE_NEGATED_ACTION_RE = re.compile(
    r"\b(?:does(?:n['’]t|\s+not)|do(?:n['’]t|\s+not)|never)\s+[A-Za-z]+\b",
    re.IGNORECASE,
)

_MULTI_CLAUSE_RE = re.compile(
    r"[,;:—–]|\b(?:and|but|or|so|yet|while|whereas|although|though|because|since|then)\b",
    re.IGNORECASE,
)

_ARITH_BINARY_OP_RE = re.compile(
    r"\b(?:times|multipl(?:y|ies|ied|ying)|plus|minus|"
    r"divid(?:e|es|ed|ing)|mod|modulo|remainder|subtract(?:s|ed|ing)?)\b",
    re.IGNORECASE,
)

_ARITH_OP_RE = re.compile(
    r"\b(?:times|multipl(?:y|ies|ied|ying)|plus|minus|"
    r"divid(?:e|es|ed|ing)|mod|modulo|remainder|subtract(?:s|ed|ing)?|"
    r"add(?:s|ed|ing)?|sum(?:s|med|ming)?|total(?:s|led|ling)?|equals?|products?|quotients?)\b",
    re.IGNORECASE,
)

_NUM_WORD_SET: frozenset[str] = (
    frozenset(_UNITS) | frozenset(_TEENS) | frozenset(_TENS) | frozenset(_SCALES)
)

_NUM_ATOM_PAT: str = (
    r"(?:\d+(?:\.\d+)?|"
    + "|".join(sorted(_NUM_WORD_SET, key=len, reverse=True))
    + r")"
)

_RATIO_TIMES_RE = re.compile(
    rf"\b{_NUM_ATOM_PAT}\s+times\s+(?:in|out\s+of)\s+{_NUM_ATOM_PAT}\b",
    re.IGNORECASE,
)

_SCREEN_ARITH_OP_RE = re.compile(
    r"[+×*÷=·]|(?:\d\s*[-−/]\s*\d)|\bmod\b|\bremainder\b",
    re.IGNORECASE,
)

_COORD_PAIR_RE = re.compile(
    r"^\s*[\(\[]\s*[+\-−]?\d+(?:\.\d+)?(?:\s*,\s*[+\-−]?\d+(?:\.\d+)?)+\s*[\)\]]\s*$"
)

_EXPLICIT_STEP_RE = re.compile(
    r"\b(?:"
    r"one\s+(?:[A-Za-z]+\s+)?at\s+a\s+time|"
    r"one\s+by\s+one|"
    r"step\s+by\s+step|"
    r"in\s+turn|"
    r"one\s+behind\s+the\s+other|"
    r"one\s+after\s+(?:the\s+other|another)|"
    r"same\s+steps?|"
    r"for\s+each\s+[A-Za-z]+"
    r")\b",
    re.IGNORECASE,
)

_EACH_NOUN_STEP_RE = re.compile(
    r"\beach\s+(?:letter|entry|entries|key|word|number|item|document|slot|bucket|one|text|dimension|arrow|vector|step|pair)\b",
    re.IGNORECASE,
)

_SEQUENCE_STEP_RE = re.compile(r"\b(?:then|first|next|steps?)\b", re.IGNORECASE)

_SEQUENCE_IDIOM_RE = re.compile(
    r"\b(?:next\s+to|at\s+first|first\s+(?:time|place|of\s+all)|(?:in\s+)?(?:a\s+)?(?:one|single)\s+step)\b",
    re.IGNORECASE,
)

_ABSENT_CLAUSE_RE = re.compile(
    r"\b(?:"
    r"absent|gone|missing|missed|misses|omitted|excluded|dropped|removed|vanished|vanishes|"
    r"disappears?|disappeared|leaves|leaving|exits?|exited|departs?|departed|"
    r"never\s+(?:shows?\s+up|appears?|arrives?|opened|touched|checked|visited|looked|used)|"
    r"not\s+(?:here|present|shown|visible|found|on\s+screen)|"
    r"no\s+longer\s+(?:here|present|shown|visible|on\s+screen)|"
    r"off[\s-]screen|without"
    r")\b",
    re.IGNORECASE,
)

_ABSENT_STOP_WORDS: frozenset[str] = frozenset({
    "the", "and", "for", "with", "from", "into", "onto", "over", "under", "that", "this",
    "these", "those", "here", "there", "where", "when", "what", "which", "while", "about",
    "plain", "small", "wide", "medium", "tall", "short", "long", "simple", "empty", "full",
    "holding", "titled", "labelled", "labeled", "drawn", "showing", "shows", "stands",
    "document", "documents", "entry", "entries", "card", "cards", "note", "notes",
    "text", "texts", "file", "files", "item", "items", "word", "words", "line", "lines",
    "box", "boxes", "row", "rows", "pair", "pairs", "group", "groups", "part", "parts",
    "member", "members", "label", "labels", "shape", "shapes", "thing", "things",
})

_GENERIC_ID_WORDS: frozenset[str] = frozenset({
    "card", "box", "doc", "item", "text", "word", "node", "part", "step", "line", "row",
    "data", "code", "note", "file", "page", "pair", "unit", "mark", "ring", "link", "edge",
    "path", "side", "base", "core", "main", "form", "view", "case", "type", "kind", "name",
    "size", "rate", "time", "band", "zone", "area", "spot", "key", "keys", "tag", "tags",
    "film", "model",
})

_LEADING_SHAPE_WORDS: frozenset[str] = frozenset({
    "plain", "small", "medium", "wide", "tall", "short", "long", "simple", "clean",
    "vertical", "horizontal", "row", "pair", "group", "set", "box", "boxes", "labelled",
    "labeled", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
    "2", "3", "4", "8", "single", "double", "second", "first", "document", "card",
})

_ID_TOKEN_EXPAND: dict[str, str] = {
    "fn": "function",
    "func": "function",
    "tbl": "table",
    "doc": "document",
    "idx": "index",
    "val": "value",
    "num": "number",
}

_REFERRING_DET: frozenset[str] = frozenset({"the", "this", "that", "our", "its", "each"})

_REFERRING_HEAD: frozenset[str] = frozenset({
    "document", "documents", "card", "cards", "note", "notes", "entry", "entries",
    "vector", "vectors", "arrow", "arrows", "point", "points", "box", "boxes",
    "tag", "tags", "key", "keys", "fix", "tip", "query", "score",
})

_SMALL_NUM_WORDS: dict[str, int] = {
    **_UNITS,
    **_TEENS,
    "twenty": 20,
}

_SMALL_NUM_PAT = "|".join(sorted(_SMALL_NUM_WORDS, key=len, reverse=True))

_SPOKEN_PART_NUM_RE = re.compile(
    rf"\b(?P<stem>[A-Za-z]{{3,}})\s+(?P<num>\d+|{_SMALL_NUM_PAT})\b",
    re.IGNORECASE,
)

def _is_card_covered(ref: _SentRef) -> bool:
    """Whether `ref` is covered throughout by a non-figure overlay (a title/summary card)."""
    s = ref.seen
    sen = s.ch.sentences[ref.local_k]
    is_fig = bool(s.ch.figures and sen.beat < len(s.ch.figures) and s.ch.figures[sen.beat])
    return not is_fig and s.covered(ref.t0) and s.covered(ref.t1)

def _actor_visible_before(s: Seen, actor_id: str, ref: _SentRef) -> bool:
    """Whether `actor_id` was already visibly on screen before `ref`'s entrance window and remains visible at `t0`."""
    if ref.local_k == 0 or s.covered(ref.t0):
        return False
    t_before = max(0.0, ref.t0 - stage.ENTER)
    for a in s.tl.tracks:
        if (
            a.kind != "link"
            and a.id == actor_id
            and stage.presence(a, ref.t0) > VIS_FLOOR
            and stage.presence(a, t_before) > VIS_FLOOR
        ):
            return True
    return False

def _member_or_figure_visible_at(s: Seen, member_id: str, t: float) -> bool:
    """Whether `member_id` is visibly on screen as a stage actor or as a figure overlay at `t`."""
    if _member_visible_at(s, member_id, t):
        return True
    tl = s.tl
    if isinstance(tl, runtime.Timeline):
        for ov in tl.overlays:
            if ov.kind == "figure" and ov.what == member_id and ov.alpha(t) > VIS_FLOOR:
                return True
    return False

def _is_hold_dir(c: Direction) -> bool:
    """Whether `c` is a `Hold` direction."""
    match c:
        case Hold():
            return True
        case (
            Pose()
            | Light()
            | Move()
            | Link()
            | Exit()
            | Type()
            | Mark()
            | Show()
            | Hide()
            | Dim()
            | LightInDiagram()
            | Draw()
            | MoveInDiagram()
            | Tint()
            | Write()
        ):
            return False
        case _ as never:
            assert_never(never)

def _exit_who(c: Direction) -> str | None:
    """If `c` is an `Exit` direction, return `str(c.who)`; otherwise `None`."""
    match c:
        case Exit(who=who):
            return str(who)
        case (
            Pose()
            | Light()
            | Move()
            | Link()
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
            return None
        case _ as never:
            assert_never(never)

def _resting_revert_who(c: Direction, s: Seen, ref: _SentRef) -> str | None:
    """If `c` is a value-less `Pose` reverting an already-visible actor to `member.poses[0]`, return `who.pose`."""
    match c:
        case Pose(who=who, pose=pose, value=value):
            if value:
                return None
            member = s.plan.cast.get(str(who.member))
            if member is None or not member.poses:
                return None
            if str(pose) == member.poses[0] and _actor_visible_before(s, str(who), ref):
                return f"{who}.{pose}"
            return None
        case (
            Light()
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
            return None
        case _ as never:
            assert_never(never)

def _is_resting_revert(c: Direction, s: Seen, ref: _SentRef) -> bool:
    """Whether `c` is a value-less `Pose` reverting an already-visible actor to `member.poses[0]`."""
    return _resting_revert_who(c, s, ref) is not None

def _pose_light_key(c: Direction) -> tuple[str, str, str, bool] | None:
    """For `Pose` or `Light`, return `(kind, actor_id, target_name, has_value)`; else `None`."""
    match c:
        case Pose(who=who, pose=pose, value=value):
            return ("pose", str(who), str(pose), bool(value))
        case Light(who=who, part=part, value=value):
            return ("light", str(who), str(part), bool(value))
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
            | Write()
        ):
            return None
        case _ as never:
            assert_never(never)

def _direction_change_key(c: Direction, s: Seen, ref: _SentRef) -> tuple[object, ...] | None:
    """Canonical key for one substantive visual change, or `None` for `Hold` / resting revert."""
    if _is_resting_revert(c, s, ref):
        return None
    match c:
        case Hold():
            return None
        case Pose(who=who, pose=pose, value=value):
            return ("pose", str(who), str(pose), value)
        case Light(who=who, part=part, value=value):
            return ("light", str(who), str(part), value)
        case Move(who=who, to=to):
            return ("move", str(who), str(to))
        case Link(who=who, other=other):
            return ("link", str(who), str(other))
        case Exit(who=who):
            return ("exit", str(who))
        case Type(who=who, first=first, last=last):
            return ("type", str(who), first, last)
        case Mark(who=who, line=line):
            return ("mark", str(who), line)
        case Show(diagram=d, parts=parts):
            return ("show", str(d), parts)
        case Hide(diagram=d, parts=parts):
            return ("hide", str(d), parts)
        case Dim(diagram=d, parts=parts):
            return ("dim", str(d), parts)
        case LightInDiagram(diagram=d, parts=parts):
            return ("look", str(d), parts)
        case Draw(diagram=d, parts=parts):
            return ("draw", str(d), parts)
        case MoveInDiagram(diagram=d, part=part, to=to, peers=peers):
            return ("move_d", str(d), str(part), str(to), peers)
        case Tint(diagram=d, part=part, colour=colour):
            return ("tint", str(d), str(part), str(colour))
        case Write(diagram=d, part=part, text=text):
            return ("write", str(d), str(part), text)
        case _ as never:
            assert_never(never)

def _has_stated_content(text: str) -> bool:
    """Whether `text` states a concrete number (excluding pronoun `one`), a quoted phrase, or a doing verb."""
    if story._QUOTED.search(text) is not None:
        return True
    if _DOING_VERB_RE.search(text) is not None:
        return True
    for sn in parse_spoken_numbers(text):
        if not _is_pronoun_one(text, sn) and not _is_ordering_label(text, sn):
            return True
    return False

def bare_sentence(seens: Sequence[Seen]) -> list[SyncFinding]:
    """Flag sentences that state a number, quoted phrase, or action while making no substantive visual change.

    Catches:
    - empty directions or `Hold`-only sentences (including repeat poses dropped by `story._still`);
    - value-less `Pose` directions that only revert an already-visible actor to its resting pose (`poses[0]`);
    - value-less `Pose`/`Light` directions that repeat targets already posed/lit in the immediately preceding
      sentence of the same chapter while those actors are already visible.

    Excuses:
    - card-covered sentences;
    - sentences with no concrete number (excluding pronoun `one`), no quoted phrase, and no doing verb;
    - first-time entrances into `poses[0]` (actor not yet visible at sentence start);
    - resting/resetting narration (`rest`, `idle`, `reset`, `stop`, `clear`, `finish`, `wait`) on a revert to `poses[0]`;
    - any sentence containing a value write, move, link, type, mark, or diagram direction.
    """
    out: list[SyncFinding] = []
    for ref in _film_sentences(seens):
        if _is_card_covered(ref):
            continue
        if not _has_stated_content(ref.text):
            continue
        s = ref.seen
        sen = s.ch.sentences[ref.local_k]
        changes = sen.changes

        reason: str | None = None
        who = "stage"

        if not changes or all(_is_hold_dir(c) for c in changes):
            reason = "holds the picture still"
        else:
            revert_whos = [_resting_revert_who(c, s, ref) for c in changes]
            if all(rw is not None for rw in revert_whos):
                if _REST_VERB_RE.search(ref.text) is None:
                    first_rw = revert_whos[0]
                    assert first_rw is not None
                    who = first_rw
                    reason = f"only reverts visible `{who}` to its resting pose with no value"
            elif ref.local_k > 0:
                prev_changes = s.ch.sentences[ref.local_k - 1].changes
                prev_keys: set[tuple[str, str, str]] = set()
                for pc in prev_changes:
                    pk = _pose_light_key(pc)
                    if pk is not None:
                        prev_keys.add((pk[0], pk[1], pk[2]))
                cur_keys = [_pose_light_key(c) for c in changes]
                if (
                    prev_keys
                    and all(k is not None and not k[3] for k in cur_keys)
                    and all(
                        k is not None
                        and (k[0], k[1], k[2]) in prev_keys
                        and _actor_visible_before(s, k[1], ref)
                        for k in cur_keys
                    )
                ):
                    first_k = cur_keys[0]
                    assert first_k is not None
                    who = f"{first_k[1]}.{first_k[2]}"
                    reason = f"repeats `{who}` from the previous sentence with no value"

        if reason is not None:
            out.append(SyncFinding(
                chapter=ref.chapter_n,
                sentence=ref.global_idx + 1,
                seconds=ref.film_t0,
                rule="bare_sentence",
                who=who,
                says=f'"{ref.text}" {reason} while stating an action or value (lint only)',
                fix="give this sentence a new pose, lit part, move, or value that shows what it says",
                lint_only=True,
            ))
    return out

def _example_direction(ref: _SentRef, samples: Sequence[float], val: str, cue_w: str) -> str:
    """Format a concrete example direction targeting a visible member/part (or figure text) on `ref`."""
    target, is_fig = _example_target(ref, samples)
    if is_fig:
        fid, _, tid = target.partition(" ")
        return f"> {fid}.write {tid} ({val}) @{cue_w}" if val else f"> {fid}.look {tid} @{cue_w}"
    return f"> {target} ({val}) @{cue_w}" if val else f"> {target} @{cue_w}"

def exit_only(seens: Sequence[Seen]) -> list[SyncFinding]:
    """Flag sentences whose only direction(s) are `Exit`.

    Catches any sentence with one or more directions where every direction is `Exit`.

    Excuses:
    - card-covered sentences;
    - sentences whose narration describes leaving, clearing, disappearing, or stepping aside;
    - single-clause negated-action sentences (`doesn't`/`don't`/`never` + verb, with no positive
      clause) while at least one other cast member remains visibly on screen during `[t0, t1]`.
    """
    is_refusal = "exit_only" in STATED_REFUSALS
    suffix = "" if is_refusal else " (lint only)"
    out: list[SyncFinding] = []
    for ref in _film_sentences(seens):
        if _is_card_covered(ref):
            continue
        sen = ref.seen.ch.sentences[ref.local_k]
        exits: list[str] = []
        for c in sen.changes:
            ew = _exit_who(c)
            if ew is None:
                exits = []
                break
            exits.append(ew)
        if not exits:
            continue
        if _EXIT_EXCUSE_RE.search(ref.text) is not None:
            continue
        samples = _sentence_samples(ref)
        if (
            _MULTI_CLAUSE_RE.search(ref.text) is None
            and _SINGLE_NEGATED_ACTION_RE.search(ref.text) is not None
        ):
            exit_set = set(exits)
            quiet_floor = ref.seen.tl.look.quiet - 1e-6
            other_lit = bool(samples) and any(
                a.kind != "link"
                and a.id not in exit_set
                and all(
                    not ref.seen.covered(t)
                    and stage.presence(a, t) > VIS_FLOOR
                    and stage.light(a, t) >= quiet_floor
                    for t in samples
                )
                for a in ref.seen.tl.tracks
            )
            if other_lit:
                continue
        who = ", ".join(exits)
        cue_w = _cue_for_span(ref.text, 0, 1)
        example = _example_direction(ref, samples, "", cue_w)
        out.append(SyncFinding(
            chapter=ref.chapter_n,
            sentence=ref.global_idx + 1,
            seconds=ref.film_t0,
            rule="exit_only",
            who=who,
            says=f'"{ref.text}" only exits `{who}` and shows nothing new for what it says{suffix}',
            fix=f"pair the exit with a direction that shows what this sentence explains (e.g. `{example}`)",
            lint_only=not is_refusal,
        ))
    return out

def _sentence_authored_non_hold(text: str) -> dict[int, bool]:
    """Map 0-based sentence index in raw chapter text to whether it authored any non-`hold` `>` line."""
    out: dict[int, bool] = {}
    sent_idx = -1
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("S "):
            sent_idx += 1
            out[sent_idx] = False
        elif line.startswith("> ") and sent_idx >= 0:
            body = re.sub(r"\s@\S+$", "", line[2:].strip()).strip()
            if body and body != "hold":
                out[sent_idx] = True
    return out

def _has_authored_non_hold(ref: _SentRef, authored_by_ch: Mapping[int, dict[int, bool]]) -> bool:
    """Whether `ref` authored at least one non-`Hold` direction (using raw chapter text when supplied)."""
    ch_map = authored_by_ch.get(ref.chapter_n)
    if ch_map is not None and ref.local_k in ch_map:
        return ch_map[ref.local_k]
    changes = ref.seen.ch.sentences[ref.local_k].changes
    return bool(changes) and not all(_is_hold_dir(c) for c in changes)

def _frame_is_unchanged(ref: _SentRef, step: int) -> bool:
    """Whether `checked._state` is identical across `ref`'s full sentence span."""
    from .. import checked

    s = ref.seen
    if ref.t1 <= ref.t0 or _is_card_covered(ref):
        return False
    n = round(s.tl.seconds * stage.FPS)
    if n <= 0:
        return False
    t_start = max(0.0, ref.t0 - _UNCHANGED_LEAD)
    i0 = min(max(round(t_start * stage.FPS), 0), n - 1)
    next_begun = min((r[1] for r in s.tl.rests[ref.local_k + 1:]), default=math.inf)
    started_k = s.tl.rests[ref.local_k][2] if ref.local_k < len(s.tl.rests) else ref.t0
    cap = max(next_begun, started_k + 2.0 / stage.FPS)
    if cap < ref.t1:
        i1 = min(max(math.floor((cap - 1e-6) * stage.FPS), 0), n - 1)
    else:
        i1 = min(max(round(ref.t1 * stage.FPS), 0), n - 1)
    if i1 <= i0:
        return False
    st0 = checked._state(s, i0)
    if checked._state(s, i1) != st0:
        return False
    first_mid = ((i0 // step) + 1) * step
    mids = list(range(first_mid, i1, step))
    if not mids and i1 - i0 >= 2:
        mids = [(i0 + i1) // 2]
    return all(checked._state(s, i) == st0 for i in mids)

def unchanged_picture(
    seens: Sequence[Seen],
    *,
    chapter_texts: Mapping[int, str] | None = None,
) -> list[SyncFinding]:
    """Flag sentences after sentence 1 with authored non-`Hold` directions whose staged frame state never changes.

    Catches explicit directions that silently produce zero frame change (acting on an exited actor
    or repeating an already-active pose). General `> hold` sentences and chapter-opening sentence 1
    are reported separately under lint-only `held_picture`.
    """
    from .. import checked

    is_refusal = "unchanged_picture" in STATED_REFUSALS
    suffix = "" if is_refusal else " (lint only)"
    authored_by_ch: dict[int, dict[int, bool]] = (
        {ch_n: _sentence_authored_non_hold(txt) for ch_n, txt in chapter_texts.items()}
        if chapter_texts is not None
        else {}
    )
    out: list[SyncFinding] = []
    step = checked.STEP
    for ref in _film_sentences(seens):
        sen = ref.seen.ch.sentences[ref.local_k]
        if len(sen.words) < _STATED_MIN_WORDS or ref.local_k == 0:
            continue
        if not _has_authored_non_hold(ref, authored_by_ch):
            continue
        if not _frame_is_unchanged(ref, step):
            continue
        samples = _sentence_samples(ref)
        cue_w = _cue_for_span(ref.text, 0, 1)
        example = _example_direction(ref, samples, "", cue_w)
        out.append(SyncFinding(
            chapter=ref.chapter_n,
            sentence=ref.global_idx + 1,
            seconds=ref.film_t0,
            rule="unchanged_picture",
            who="picture",
            says=(
                f'"{ref.text}" authors a direction that leaves the picture unchanged from '
                f"{ref.film_t0:.2f} s to {ref.film_t0 + (ref.t1 - ref.t0):.2f} s{suffix}"
            ),
            fix=(
                f"replace the no-op direction with a new pose, lit part, or value on a visible member "
                f"(e.g. `{example}`), or use `> hold` if the picture should stay still"
            ),
            lint_only=not is_refusal,
        ))
    return out

def held_picture(
    seens: Sequence[Seen],
    *,
    chapter_texts: Mapping[int, str] | None = None,
) -> list[SyncFinding]:
    """Flag 6+ word sentences whose staged frame state never changes while holding or opening a chapter (lint only).

    Broad lint-only remainder of `unchanged_picture`: covers intentional `> hold` sentences and
    sentence-1 establishing shots whose frame state stays constant across the sentence.
    """
    from .. import checked

    authored_by_ch: dict[int, dict[int, bool]] = (
        {ch_n: _sentence_authored_non_hold(txt) for ch_n, txt in chapter_texts.items()}
        if chapter_texts is not None
        else {}
    )
    out: list[SyncFinding] = []
    step = checked.STEP
    for ref in _film_sentences(seens):
        sen = ref.seen.ch.sentences[ref.local_k]
        if len(sen.words) < _STATED_MIN_WORDS:
            continue
        if ref.local_k > 0 and _has_authored_non_hold(ref, authored_by_ch):
            continue
        if not _frame_is_unchanged(ref, step):
            continue
        out.append(SyncFinding(
            chapter=ref.chapter_n,
            sentence=ref.global_idx + 1,
            seconds=ref.film_t0,
            rule="held_picture",
            who="picture",
            says=(
                f'"{ref.text}" holds an unchanged picture from '
                f"{ref.film_t0:.2f} s to {ref.film_t0 + (ref.t1 - ref.t0):.2f} s (lint only)"
            ),
            fix="change something visible on screen during this sentence if it introduces a new point",
            lint_only=True,
        ))
    return out

def _is_binary_sign_op(text: str, op_start: int) -> bool:
    """Whether `minus`/`plus` at `op_start` is preceded by a number/operand token (not a preposition, comma, or clause start)."""
    before = text[:op_start]
    if not before or not before[-1].isspace():
        return False
    trimmed = before.rstrip()
    if not trimmed:
        return False
    if trimmed[-1] == ")" or trimmed[-1].isdigit():
        return True
    m = re.search(r"([A-Za-z]+(?:-[A-Za-z]+)?)$", trimmed)
    if m is None:
        return False
    last_w = str(m.group(1)).casefold()
    parts = last_w.split("-")
    if all(p in _NUM_WORD_SET for p in parts):
        return True
    if last_w in _UNIT_WORDS:
        head = trimmed[:m.start()].rstrip()
        if head and head[-1].isdigit():
            return True
        hm = re.search(r"([A-Za-z]+(?:-[A-Za-z]+)?)$", head)
        if hm is not None and all(p in _NUM_WORD_SET for p in str(hm.group(1)).casefold().split("-")):
            return True
    return False

def _has_arith_op(text: str, *, binary_only: bool) -> bool:
    """Whether `text` contains an arithmetic operator word (excluding unary `minus`/`plus` and `<N> times in|out of <M>`)."""
    ratio_spans = [(m.start(), m.end()) for m in _RATIO_TIMES_RE.finditer(text)]
    pat = _ARITH_BINARY_OP_RE if binary_only else _ARITH_OP_RE
    for m in pat.finditer(text):
        word = str(m.group(0)).casefold()
        if word == "times" and any(rs <= m.start() and m.end() <= re_ for rs, re_ in ratio_spans):
            continue
        if word in ("minus", "plus") and not _is_binary_sign_op(text, m.start()):
            continue
        return True
    return False

def _arith_example_expr(text: str, nums: Sequence[SpokenNumber]) -> str:
    """Build a short (<= `story.MOST_VALUE`) example calculation value for refusal messages."""
    low = text.casefold()
    d0 = _figure_as_digits(nums[0])
    d1 = _figure_as_digits(nums[1]) if len(nums) >= 2 else ""
    op = "+"
    if "mod" in low or "remainder" in low:
        op = "mod"
    elif "divid" in low or "quotient" in low:
        op = "÷"
    elif "times" in low or "multipl" in low or "product" in low:
        op = "×"
    elif "minus" in low or "subtract" in low:
        op = "-"
    cand = f"{d0} {op} {d1}" if d1 else d0
    return cand if len(cand) <= story.MOST_VALUE else d0

def unshown_arithmetic(seens: Sequence[Seen]) -> list[SyncFinding]:
    """Flag sentences stating an arithmetic calculation whose operands or working are missing on screen.

    Catches sentences containing an arithmetic operation word (requiring binary `minus`/`plus`
    preceded by a number/operand, and excluding `<N> times (in|out of) <M>`) and at least two
    concrete spoken numbers when either:
    - at least one distinct spoken number is not visibly shown on screen during the sentence; or
    - the sentence uses an explicit binary operator, all spoken numbers come from at most two
      distinct operand values, no visible text carries an arithmetic operator symbol, and no value
      written by this sentence's directions shows a computed number distinct from those operands.
    """
    if not seens:
        return []
    is_refusal = "unshown_arithmetic" in STATED_REFUSALS
    suffix = "" if is_refusal else " (lint only)"
    out: list[SyncFinding] = []
    for ref in _film_sentences(seens):
        if _is_card_covered(ref):
            continue
        if not _has_arith_op(ref.text, binary_only=False):
            continue
        sen = ref.seen.ch.sentences[ref.local_k]
        hard_spans, odds_spans = _non_refusal_spans(ref.text, sen.introduces)
        ratio_spans = [(m.start(), m.end()) for m in _RATIO_TIMES_RE.finditer(ref.text)]
        arith_nums: list[SpokenNumber] = []
        for sn in parse_spoken_numbers(ref.text):
            if any(rs <= sn.start and sn.end <= re_ for rs, re_ in ratio_spans):
                continue
            if _is_pronoun_one(ref.text, sn) or _is_ordering_label(ref.text, sn):
                continue
            if _is_set_aside(ref.text, sn, hard_spans, odds_spans):
                continue
            if not (sn.is_decimal or sn.has_sign or bool(sn.unit) or bool(sn.dotted) or sn.is_scaled):
                if _counts_following_noun(ref.text, sn):
                    continue
            arith_nums.append(sn)
        if len(arith_nums) < 2:
            continue

        samples = _sentence_samples(ref)
        vis_texts: list[str] = []
        txt_quants: dict[str, list[Quantity]] = {}
        screen_quants: list[Quantity] = []
        for t in samples:
            for txt, _ in _visible_text_entries_at(ref.seen, t):
                quants = txt_quants.get(txt)
                if quants is None:
                    quants = extract_screen_quantities(txt)
                    txt_quants[txt] = quants
                    vis_texts.append(txt)
                    screen_quants.extend(quants)

        missing: list[SpokenNumber] = []
        seen_missing: set[Decimal] = set()
        for sn in arith_nums:
            if sn.value in seen_missing:
                continue
            status = _match_spoken_to_screen(
                sn, vis_texts, screen_quants, is_approx=_is_approx_intro(ref.text, sn)
            )
            if status != "match":
                seen_missing.add(sn.value)
                missing.append(sn)

        if missing:
            miss_s = ", ".join(sn.raw for sn in missing)
            miss_digits = ", ".join(_figure_as_digits(sn) for sn in missing)
            ex_val = _arith_example_expr(ref.text, arith_nums)
            cue_w = _cue_for_span(ref.text, missing[0].start, missing[0].end)
            example = _example_direction(ref, samples, ex_val, cue_w)
            out.append(SyncFinding(
                chapter=ref.chapter_n,
                sentence=ref.global_idx + 1,
                seconds=ref.film_t0,
                rule="unshown_arithmetic",
                who=miss_s,
                says=(
                    f'"{ref.text}" states arithmetic whose number(s) ({miss_s}) are not shown '
                    f"on screen during this sentence{suffix}"
                ),
                fix=(
                    f"write the calculation or missing number(s) ({miss_digits}) on a visible member or part "
                    f"(e.g. `{example}`), or drop the unshown numbers from the narration"
                ),
                lint_only=not is_refusal,
            ))
            continue

        if _has_arith_op(ref.text, binary_only=True):
            spoken_vals = {sn.value for sn in arith_nums}
            has_op = any(_SCREEN_ARITH_OP_RE.search(txt) is not None for txt in vis_texts)
            written_vals: set[Decimal] = set()
            for c in sen.changes:
                for dtxt in _direction_texts(c):
                    if _COORD_PAIR_RE.match(dtxt) is None:
                        for sq in extract_screen_quantities(dtxt):
                            written_vals.add(sq.value)
            has_result_val = bool(written_vals - spoken_vals)
            if len(spoken_vals) <= 2 and not has_op and not has_result_val:
                ops_s = ", ".join(dict.fromkeys(sn.raw for sn in arith_nums))
                ex_val = _arith_example_expr(ref.text, arith_nums)
                cue_w = _cue_for_span(ref.text, arith_nums[0].start, arith_nums[0].end)
                example = _example_direction(ref, samples, ex_val, cue_w)
                out.append(SyncFinding(
                    chapter=ref.chapter_n,
                    sentence=ref.global_idx + 1,
                    seconds=ref.film_t0,
                    rule="unshown_arithmetic",
                    who=ops_s,
                    says=(
                        f'"{ref.text}" states a calculation over ({ops_s}) but only bare operands appear '
                        f"on screen with no operator or result{suffix}"
                    ),
                    fix=(
                        f"write the operation or its computed result on a visible member or part "
                        f"(e.g. `{example}`), or drop the calculation from the narration"
                    ),
                    lint_only=not is_refusal,
                ))
    return out

def _leading_role_phrase(stands_for: str) -> tuple[str, ...]:
    """Extract a short leading noun phrase (2-4 words) before the first clause break in `stands_for`."""
    head = re.split(r"[,;:.—–(]", stands_for, maxsplit=1)[0].strip()
    ws = list(_words_of(head))
    while ws and ws[0] in ("a", "an", "the"):
        ws.pop(0)
    if not (2 <= len(ws) <= 4):
        return ()
    if ws[0] in _LEADING_SHAPE_WORDS:
        return ()
    return tuple(ws)

def _member_numbered_stems(plan: story.Plan, drawings: dict[str, cast.Drawing], mid: str) -> set[str]:
    """Distinct alphabetical stems of numbered parts (e.g. `slot` from `slot_4`) owned by `mid`."""
    stems: set[str] = set()
    parts: set[str] = set()
    member = plan.cast.get(mid)
    if member is not None:
        parts.update(member.parts)
    d = drawings.get(mid)
    if d is not None:
        parts.update(d.parts)
    for p in parts:
        m = _NUMBERED_PART_RE.match(p)
        if m is not None and len(m.group(1)) >= 3:
            stems.add(str(m.group(1)).casefold())
    return stems

def _absent_exempt_span(text: str, start: int, end: int) -> bool:
    """Whether `[start, end)` lies in a clause containing an absence/negation phrase."""
    for cs, ce in _clause_spans(text):
        if cs <= start and end <= ce:
            return _ABSENT_CLAUSE_RE.search(text[cs:ce]) is not None
    return False

def absent_member(seens: Sequence[Seen]) -> list[SyncFinding]:
    """Flag sentences that refer to an off-screen cast member by short standing name, cast id, or role phrase.

    Complements `named_offscreen` (which checks full quoted standing names) by catching:
    - distinctive single-word tokens (length >= 4, unique to one member) from a multi-word standing name
      when used in a referring noun phrase (`the tube document`, `the recipe`) or when non-common;
    - unique multi-word role phrases from an unquoted member's `C` line (`the slow way`, `hash function`,
      `hash table`) or expanded cast id (`hash_fn` -> `hash function`), excluding indefinite `a`/`an` definitions;
    - unique single-word cast ids (`the query`, `the table`, `the list`, `the plane`) and unique
      numbered-part stems (`the bucket`, `the slot`) used with a definite referring determiner.

    Excuses:
    - chapter 1 sentence 1 (opening foreshadowing before a member has entered);
    - any `(sentence, member)` already reported by `named_offscreen`;
    - card-covered sentences and absence/negation clauses (`without`, `gone`, `never opened`);
    - members visibly on screen (stage actor or figure overlay) or whose standing name or bare
      matched noun (without its leading determiner in Pass C) appears visibly in on-screen text.
    """
    if not seens:
        return []
    plan = seens[0].plan
    if not plan.cast:
        return []

    is_refusal = "absent_member" in STATED_REFUSALS
    suffix = "" if is_refusal else " (lint only)"

    already_named: set[tuple[int, str]] = {
        (f.sentence, f.who) for f in named_offscreen(seens)
    }

    # Gather all standing-name words and cast-id words per member for uniqueness filtering.
    standing_by_mid: dict[str, tuple[str, tuple[str, ...]]] = {}
    all_member_tokens: dict[str, set[str]] = {}
    for mid, member in plan.cast.items():
        st = story.standing_name(member)
        st_words = _words_of(st) if st else ()
        standing_by_mid[mid] = (st, st_words)
        toks_set = set(st_words) | set(_words_of(mid.replace("_", " ")))
        all_member_tokens[mid] = toks_set

    # 1. Distinctive short standing-name tokens (from multi-word standing names).
    # Maps token -> mid only when unique across all members.
    short_token_owners: dict[str, set[str]] = {}
    for mid, (_, st_words) in standing_by_mid.items():
        if len(st_words) < 2:
            continue
        for w in st_words:
            if len(w) < 4 or w in _ABSENT_STOP_WORDS or w.isdigit():
                continue
            if any(w in other_toks for other_mid, other_toks in all_member_tokens.items() if other_mid != mid):
                continue
            short_token_owners.setdefault(w, set()).add(mid)
    unique_short_tokens: dict[str, str] = {
        w: next(iter(mids)) for w, mids in short_token_owners.items() if len(mids) == 1
    }

    # 2. Multi-word phrases for unquoted members (leading C-line phrase + expanded cast id).
    phrase_owners: dict[tuple[str, ...], set[str]] = {}
    for mid, member in plan.cast.items():
        st, _ = standing_by_mid[mid]
        if st:
            continue
        lead = _leading_role_phrase(member.stands_for)
        if lead:
            phrase_owners.setdefault(lead, set()).add(mid)
        id_parts = [p.casefold() for p in mid.split("_") if p]
        expanded = tuple(_ID_TOKEN_EXPAND.get(p, p) for p in id_parts)
        if len(expanded) >= 2:
            phrase_owners.setdefault(expanded, set()).add(mid)
        if len(id_parts) >= 2:
            phrase_owners.setdefault(tuple(id_parts), set()).add(mid)
    unique_phrases: list[tuple[tuple[str, ...], str]] = sorted(
        [(ph, next(iter(mids))) for ph, mids in phrase_owners.items() if len(mids) == 1],
        key=lambda item: (-len(item[0]), item[1]),
    )

    # 3. Single-word cast ids and unique numbered-part stems (definite determiner required).
    def_word_owners: dict[str, set[str]] = {}
    drawings = seens[0].drawings
    for mid in plan.cast:
        st, _ = standing_by_mid[mid]
        if "_" not in mid and len(mid) >= 4:
            low_id = mid.casefold()
            if low_id not in _GENERIC_ID_WORDS and low_id not in _ABSENT_STOP_WORDS:
                def_word_owners.setdefault(low_id, set()).add(mid)
        if not st:
            for stem in _member_numbered_stems(plan, drawings, mid):
                if stem not in _GENERIC_ID_WORDS and stem not in _ABSENT_STOP_WORDS:
                    def_word_owners.setdefault(stem, set()).add(mid)
    unique_def_words: dict[str, str] = {
        w: next(iter(mids)) for w, mids in def_word_owners.items() if len(mids) == 1
    }

    out: list[SyncFinding] = []
    for ref in _film_sentences(seens):
        if ref.chapter_n == 1 and ref.local_k == 0:
            continue
        if _is_card_covered(ref):
            continue
        toks = _name_tokens(ref.text)
        if not toks:
            continue

        # Collect candidate mid -> (matched_label, check_label, char_start, char_end) hits.
        hits: dict[str, tuple[str, str, int, int]] = {}
        claimed: list[bool] = [False] * len(toks)

        # Pass A: unique multi-word role / cast-id phrases for unquoted members.
        for phrase, mid in unique_phrases:
            m_len = len(phrase)
            if m_len > len(toks):
                continue
            for i in range(len(toks) - m_len + 1):
                if any(claimed[i:i + m_len]):
                    continue
                if all(toks[i + k].low == phrase[k] for k in range(m_len - 1)):
                    last_tok = toks[i + m_len - 1]
                    if last_tok.low == phrase[-1] or _is_plural_of(last_tok.low, phrase[-1]):
                        prev_adj = i > 0 and ref.text[toks[i - 1].end:toks[i].start].strip() == ""
                        prev_low = toks[i - 1].low if prev_adj else ""
                        if prev_low in ("a", "an"):
                            continue
                        for k in range(m_len):
                            claimed[i + k] = True
                        if mid not in hits:
                            ph_text = " ".join(phrase)
                            hits[mid] = (ph_text, ph_text, toks[i].start, last_tok.end)

        # Pass B: unique short standing-name tokens (with referring NP guard for common words).
        for i, tok in enumerate(toks):
            if claimed[i]:
                continue
            mid = unique_short_tokens.get(tok.low)
            if mid is None or mid in hits:
                continue
            prev_adj = i > 0 and ref.text[toks[i - 1].end:tok.start].strip() == ""
            prev2_adj = i > 1 and re.search(r"[,;:.!?—–()]", ref.text[toks[i - 2].end:tok.start]) is None
            next_adj = i + 1 < len(toks) and ref.text[tok.end:toks[i + 1].start].strip() == ""
            prev_low = toks[i - 1].low if prev_adj else ""
            prev2_low = toks[i - 2].low if prev2_adj else ""
            next_low = toks[i + 1].low if next_adj else ""
            is_referring = (
                tok.possessive
                or prev_low in _REFERRING_DET
                or prev2_low in _REFERRING_DET
                or prev_low == "for"
                or next_low in _REFERRING_HEAD
                or tok.low not in _COMMON_ONE_WORD_NAMES
            )
            if is_referring:
                claimed[i] = True
                hits[mid] = (tok.raw, tok.raw, tok.start, tok.end)

        # Pass C: unique single-word cast id or numbered-part stem with definite determiner.
        # Match bare noun (`tok.raw`, without determiner) against visible on-screen text.
        for i, tok in enumerate(toks):
            if claimed[i] or tok.possessive:
                continue
            mid = unique_def_words.get(tok.low)
            if mid is None or mid in hits:
                continue
            prev_adj = i > 0 and ref.text[toks[i - 1].end:tok.start].strip() == ""
            prev_low = toks[i - 1].low if prev_adj else ""
            if prev_low in _REFERRING_DET:
                claimed[i] = True
                hits[mid] = (f"{toks[i - 1].raw} {tok.raw}", tok.raw, toks[i - 1].start, tok.end)

        if not hits:
            continue

        samples = _sentence_samples(ref)
        vis_texts: list[str] | None = None
        sent_num = ref.global_idx + 1

        for mid, (matched_label, check_label, c_start, c_end) in hits.items():
            if (sent_num, mid) in already_named:
                continue
            if _absent_exempt_span(ref.text, c_start, c_end):
                continue
            if any(_member_or_figure_visible_at(ref.seen, mid, t) for t in samples):
                continue
            if vis_texts is None:
                vis_texts = [
                    txt for t in samples for txt in _visible_texts_at(ref.seen, t)
                ]
            st, _ = standing_by_mid[mid]
            if st and any(_says_name(st, txt) for txt in vis_texts):
                continue
            if any(_says_name(check_label, txt) for txt in vis_texts):
                continue
            member_obj = plan.cast.get(mid)
            cue_w = _cue_for_span(ref.text, c_start, c_end)
            if _member_exited_before(ref.seen, mid, ref.t0):
                bring_back = (
                    f"pose `> {mid}.{member_obj.poses[0]} @{cue_w}`"
                    if member_obj is not None and member_obj.poses
                    else f"bring `{mid}` back on screen"
                )
                keep_repair = (
                    f"keep `{mid}` on screen (remove or move `> {mid}.exit` after this sentence, or {bring_back})"
                )
            elif member_obj is not None and member_obj.poses:
                keep_repair = f"bring `{mid}` onto the stage (e.g. `> {mid}.{member_obj.poses[0]} @{cue_w}`)"
            else:
                keep_repair = f"bring `{mid}` onto the stage"
            target, is_fig = _example_target(ref, samples)
            label_val = st if (st and (is_fig or len(st) <= story.MOST_VALUE)) else check_label
            if is_fig:
                fid, _, tid = target.partition(" ")
                write_ex = f"> {fid}.write {tid} ({label_val}) @{cue_w}"
            else:
                write_ex = f"> {target} ({label_val}) @{cue_w}"
            out.append(SyncFinding(
                chapter=ref.chapter_n,
                sentence=sent_num,
                seconds=ref.film_t0,
                rule="absent_member",
                who=mid,
                says=(
                    f'"{ref.text}" refers to `{mid}` ("{matched_label}") while neither `{mid}` '
                    f"nor its words appear on screen during this sentence{suffix}"
                ),
                fix=(
                    f'{keep_repair}, write "{label_val}" on a visible part (e.g. `{write_ex}`), '
                    f"or refer only to what is on screen"
                ),
                lint_only=not is_refusal,
            ))
    return out

def _distinct_substantive_changes(sen: story.Sentence, s: Seen, ref: _SentRef) -> int:
    """Count distinct substantive directions on `sen` (excluding `Hold` and bare reverts to `poses[0]`)."""
    distinct_changes: set[tuple[object, ...]] = set()
    for c in sen.changes:
        ck = _direction_change_key(c, s, ref)
        if ck is not None:
            distinct_changes.add(ck)
    return len(distinct_changes)

def step_without_motion(seens: Sequence[Seen]) -> list[SyncFinding]:
    """Flag sentences using an explicit one-at-a-time sequential-iteration phrase with fewer than two distinct visual changes.

    Catches only explicit sequential-iteration phrases (`one [word] at a time`, `one by one`,
    `step by step`, `in turn`, `one behind the other`, `one after another`/`the other`,
    `same steps`, `for each <x>`). Broader `each <noun>` and loose sequence words (`then`, `first`,
    `next`, `step`) are reported separately under lint-only `loose_step_word`.
    """
    is_refusal = "step_without_motion" in STATED_REFUSALS
    suffix = "" if is_refusal else " (lint only)"
    out: list[SyncFinding] = []
    for ref in _film_sentences(seens):
        if _is_card_covered(ref):
            continue
        s = ref.seen
        sen = s.ch.sentences[ref.local_k]

        it_m = _EXPLICIT_STEP_RE.search(ref.text)
        if it_m is None:
            continue
        n_changes = _distinct_substantive_changes(sen, s, ref)
        if n_changes >= 2:
            continue

        cue_phrase = str(it_m.group(0))
        samples = _sentence_samples(ref)
        cue_w = _cue_for_span(ref.text, it_m.start(), it_m.end())
        example = _example_direction(ref, samples, "", cue_w)
        out.append(SyncFinding(
            chapter=ref.chapter_n,
            sentence=ref.global_idx + 1,
            seconds=ref.film_t0,
            rule="step_without_motion",
            who=cue_phrase,
            says=(
                f'"{ref.text}" narrates a multi-step sequence ("{cue_phrase}") with only '
                f"{n_changes} visual change(s){suffix}"
            ),
            fix=(
                f"show at least two distinct steps with two timed directions (e.g. add `{example}`), "
                f"or narrow the sentence to one step"
            ),
            lint_only=not is_refusal,
        ))
    return out

def loose_step_word(seens: Sequence[Seen]) -> list[SyncFinding]:
    """Flag sentences with static `each <noun>` or loose sequence words (`then`, `first`, `next`, `step`)
    and fewer than two distinct visual changes (lint only).

    Broad lint-only remainder of `step_without_motion`: skips any sentence already matched by
    `_EXPLICIT_STEP_RE` and excuses short (`< 6` word) sequence-word sentences and non-sequential
    idioms (`next to`, `at first`, `first time`, `one step`, etc.).
    """
    out: list[SyncFinding] = []
    for ref in _film_sentences(seens):
        if _is_card_covered(ref):
            continue
        if _EXPLICIT_STEP_RE.search(ref.text) is not None:
            continue
        s = ref.seen
        sen = s.ch.sentences[ref.local_k]

        cue_phrase: str | None = None
        each_m = _EACH_NOUN_STEP_RE.search(ref.text)
        if each_m is not None:
            cue_phrase = str(each_m.group(0))
        elif len(sen.words) >= _STATED_MIN_WORDS:
            scrubbed = _SEQUENCE_IDIOM_RE.sub(" ", ref.text)
            seq_m = _SEQUENCE_STEP_RE.search(scrubbed)
            if seq_m is not None:
                cue_phrase = str(seq_m.group(0))
        if cue_phrase is None:
            continue

        n_changes = _distinct_substantive_changes(sen, s, ref)
        if n_changes >= 2:
            continue

        out.append(SyncFinding(
            chapter=ref.chapter_n,
            sentence=ref.global_idx + 1,
            seconds=ref.film_t0,
            rule="loose_step_word",
            who=cue_phrase,
            says=(
                f'"{ref.text}" uses a sequence/iteration phrase ("{cue_phrase}") with only '
                f"{n_changes} visual change(s) (lint only)"
            ),
            fix="show at least two distinct steps (two timed directions) or narrow the sentence to one step",
            lint_only=True,
        ))
    return out

def _targeted_parts(changes: Sequence[Direction]) -> set[tuple[str, str]]:
    """Every `(owner_id, part_name)` explicitly targeted by a direction in `changes`."""
    out: set[tuple[str, str]] = set()
    for c in changes:
        match c:
            case Light(who=who, part=part):
                out.add((str(who.member), str(part)))
            case Move(to=to):
                match to:
                    case Target(host=host, part=part):
                        if part is not None:
                            out.add((str(host.member), str(part)))
                    case Home():
                        pass
                    case _ as never:
                        assert_never(never)
            case Show(diagram=d, parts=parts) | Hide(diagram=d, parts=parts) | Dim(diagram=d, parts=parts) | LightInDiagram(diagram=d, parts=parts) | Draw(diagram=d, parts=parts):
                for p in parts:
                    out.add((str(d), str(p)))
            case MoveInDiagram(diagram=d, part=part, to=to, peers=peers):
                for p, dest in ((part, to), *peers):
                    out.add((str(d), str(p)))
                    match dest:
                        case Home():
                            pass
                        case str():
                            out.add((str(d), str(dest)))
                        case _ as never:
                            assert_never(never)
            case Tint(diagram=d, part=part) | Write(diagram=d, part=part):
                out.add((str(d), str(part)))
            case Pose() | Link() | Exit() | Type() | Mark() | Hold():
                pass
            case _ as never:
                assert_never(never)
    return out

def _is_accent_or_lift(sh: cast.Shift) -> bool:
    """Whether a drawing pose shift gives a part a non-dimming accent colour or lift/scale transform."""
    if sh.opacity < 0.99:
        return False
    return (
        sh.fill == "accent"
        or abs(sh.x) > 1e-6
        or abs(sh.y) > 1e-6
        or abs(sh.scale - 1.0) > 1e-6
    )

def _targeted_parts_for_sentence(
    changes: Sequence[Direction],
    drawings: Mapping[str, cast.Drawing],
) -> set[tuple[str, str]]:
    """Every `(owner_id, part_name)` targeted by `changes`, including:
    - direct part targets (`Light`, `Move -> owner.part`, diagram part directions);
    - ancestor parts containing a targeted child part via `drawings[owner].nesting`;
    - numbered parts uniquely accented or lifted by a `Pose(owner, pose)` in `drawings[owner]`.
    """
    out = _targeted_parts(changes)

    # (a) Walk nesting upward so targeting a child part counts as targeting its containing part.
    ancestors: set[tuple[str, str]] = set()
    for owner, part in out:
        d = drawings.get(owner)
        if d is None:
            continue
        cur = d.nesting.get(part, "")
        visited: set[str] = {part}
        while cur and cur not in visited:
            visited.add(cur)
            ancestors.add((owner, cur))
            cur = d.nesting.get(cur, "")
    out.update(ancestors)

    # (b) Poses whose drawing definition uniquely accents/lifts a numbered part.
    for c in changes:
        match c:
            case Pose(who=who, pose=pose):
                owner = str(who.member)
                d = drawings.get(owner)
                if d is None:
                    continue
                pose_shifts = d.poses.get(str(pose), {})
                if not pose_shifts:
                    continue
                by_stem: dict[str, list[str]] = {}
                for p in d.parts:
                    m = _NUMBERED_PART_RE.match(p)
                    if m is not None and len(m.group(1)) >= 3:
                        by_stem.setdefault(str(m.group(1)).casefold(), []).append(p)
                default_shift = cast.Shift()
                for parts_in_stem in by_stem.values():
                    for p in parts_in_stem:
                        sh = pose_shifts.get(p, default_shift)
                        if not _is_accent_or_lift(sh):
                            continue
                        siblings = [other for other in parts_in_stem if other != p]
                        if not any(pose_shifts.get(other, default_shift) == sh for other in siblings):
                            out.add((owner, p))
            case (
                Light()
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

    return out

def _is_excused_part_mention(text: str, start: int, end: int) -> bool:
    """Whether a spoken `<stem> <N>` mention is directly negated or explicitly skipped."""
    before = text[max(0, start - 32):start]
    after = text[end:min(len(text), end + 40)]
    if re.search(
        r"\b(?:not\s+(?:in|at)|instead\s+of|rather\s+than|other\s+than|"
        r"skip(?:s|ped|ping)?|never\s+(?:open(?:s|ed|ing)?|touch(?:es|ed|ing)?|check(?:s|ed|ing)?|visit(?:s|ed|ing)?))\s+$",
        before,
        re.IGNORECASE,
    ) is not None:
        return True
    if re.match(
        r"^\s+(?:is|are|stays?|remains?)?\s*(?:never\s+(?:opened|touched|checked|visited)|untouched|skipped|closed|ignored)\b",
        after,
        re.IGNORECASE,
    ) is not None:
        return True
    return False

def unlit_numbered_part(seens: Sequence[Seen]) -> list[SyncFinding]:
    """Flag sentences naming a declared numbered part (`slot 6`, `bucket two`) without targeting it.

    Matches `<stem> <N>` (digits or number words `zero`..`twenty`) against numbered parts
    (`<stem>_<N>` or `<stem><N>`) declared on any cast member, drawing, or figure in the film, and
    reports when no direction on that sentence lights, moves to, acts on, targets a nested child
    of, or sets a pose uniquely accenting/lifting that part.
    """
    if not seens:
        return []
    is_refusal = "unlit_numbered_part" in STATED_REFUSALS
    suffix = "" if is_refusal else " (lint only)"
    plan = seens[0].plan
    declared: dict[tuple[str, int], set[tuple[str, str]]] = {}

    def _register(owner: str, part: str) -> None:
        m = _NUMBERED_PART_RE.match(part)
        if m is not None and len(m.group(1)) >= 3:
            declared.setdefault((str(m.group(1)).casefold(), int(m.group(2))), set()).add((owner, part))

    for mid, member in plan.cast.items():
        for p in member.parts:
            _register(mid, p)
    for s in seens:
        for mid, d in s.drawings.items():
            for p in d.parts:
                _register(mid, p)
    for fid, fig in plan.figures.items():
        for p in fig.parts:
            _register(fid, p)

    if not declared:
        return []

    out: list[SyncFinding] = []
    for ref in _film_sentences(seens):
        if _is_card_covered(ref):
            continue
        sen = ref.seen.ch.sentences[ref.local_k]
        targets = _targeted_parts_for_sentence(sen.changes, ref.seen.drawings)
        reported: set[tuple[str, int]] = set()
        for m in _SPOKEN_PART_NUM_RE.finditer(ref.text):
            stem_low = str(m.group("stem")).casefold()
            raw_num = str(m.group("num")).casefold()
            n_val = int(raw_num) if raw_num.isdigit() else _SMALL_NUM_WORDS.get(raw_num, -1)
            if n_val < 0:
                continue
            key = (stem_low, n_val)
            if key in reported:
                continue
            owners = declared.get(key)
            if owners is None or not owners:
                continue
            if _is_excused_part_mention(ref.text, m.start(), m.end()):
                continue
            if owners & targets:
                continue
            reported.add(key)
            first_owner, first_part = sorted(owners)[0]
            who = f"{first_owner}.{first_part}"
            cue_w = _cue_for_span(ref.text, m.start(), m.end())
            out.append(SyncFinding(
                chapter=ref.chapter_n,
                sentence=ref.global_idx + 1,
                seconds=ref.film_t0,
                rule="unlit_numbered_part",
                who=who,
                says=(
                    f'"{ref.text}" names "{m.group(0)}" (`{who}`) but no direction on this '
                    f"sentence targets `{who}`{suffix}"
                ),
                fix=f"light or move to `{who}` on this sentence (e.g. `> {who} @{cue_w}`)",
                lint_only=not is_refusal,
            ))
    return out

_LETTER_UNIT: str = r"""(?:['"‘“][A-Za-z]['"’”]|[A-Za-z])"""

_LETTER_BOUND_L: str = r"""(?<![A-Za-z0-9_'’\-])(?<![A-Za-z]\.)"""

_LETTER_BOUND_R: str = r"""(?![A-Za-z0-9_'’\-])(?!\.[A-Za-z])"""

_LETTER_SINGLE: str = rf"{_LETTER_BOUND_L}{_LETTER_UNIT}{_LETTER_BOUND_R}"

_LETTER_SEP: str = r"(?:\s*,\s*(?:(?:and|or)\s+)?|\s+(?:and|or)\s+)"

_LETTER_INTRO_RE: re.Pattern[str] = re.compile(
    rf"\b(?:letters?|spelled|spell)\b(?:\s*:\s*|\s+){_LETTER_SINGLE}(?:{_LETTER_SEP}{_LETTER_SINGLE})*",
    re.IGNORECASE,
)

_LETTER_LIST_RE: re.Pattern[str] = re.compile(
    rf"{_LETTER_SINGLE}(?:{_LETTER_SEP}{_LETTER_SINGLE})+"
)

_LETTER_TOK_RE: re.Pattern[str] = re.compile(_LETTER_SINGLE)

_INTRO_HEAD_RE: re.Pattern[str] = re.compile(r"[A-Za-z]+")

_NEXT_WORD_RE: re.Pattern[str] = re.compile(r"\s+[A-Za-z]+")

_A_NON_ARTICLE_NEXT: frozenset[str] = frozenset({
    "is",
    "was",
    "are",
    "were",
    "be",
    "becomes",
    "equals",
    "gives",
    "makes",
    "counts",
    "maps",
    "means",
    "represents",
    "denotes",
    "sits",
    "stands",
    "goes",
    "comes",
    "turns",
    "adds",
    "gets",
    "has",
    "takes",
    "starts",
    "ends",
    "plus",
    "minus",
    "times",
    "divided",
    "over",
    "squared",
    "cubed",
    "and",
    "or",
    "to",
    "so",
    "then",
    "which",
    "that",
    "while",
    "when",
    "where",
    "if",
    "as",
    "than",
    "in",
    "on",
    "at",
    "for",
    "from",
    "by",
    "with",
    "into",
    "onto",
    "after",
    "before",
    "until",
    "without",
})

_SPOKEN_NUM_WORD: str = (
    r"(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|"
    r"eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|"
    r"twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|"
    r"hundred|thousand|million|half|quarter)\b"
)

_VAR_LET_A_RE: re.Pattern[str] = re.compile(r"\b[Ll]et\s+a\s+be\b")

_VAR_A_EQUALS_RE: re.Pattern[str] = re.compile(rf"(?:^A|{_LETTER_BOUND_L}a)\s+equals\b")

_VAR_A_IS_NUM_RE: re.Pattern[str] = re.compile(
    rf"(?:^A|{_LETTER_BOUND_L}a)\s+is\s+(?:(?:minus|negative)\s+)?(?:-?\d+(?:\.\d+)?|{_SPOKEN_NUM_WORD})"
)

_VAR_OP_A_RE: re.Pattern[str] = re.compile(rf"\b(?:[Tt]imes|[Pp]lus)\s+a{_LETTER_BOUND_R}")

_VAR_OF_A_RE: re.Pattern[str] = re.compile(r"\b[Oo]f\s+a\s*[.!?]+\s*$")

def _is_article_or_pronoun_tail(
    text: str,
    end_pos: int,
    letter: str,
    quoted: bool,
) -> bool:
    """Whether an unquoted trailing `a` or `I` is acting as an English article or pronoun."""
    if quoted:
        return False
    nm = _NEXT_WORD_RE.match(text, end_pos)
    if nm is None:
        return False
    nxt = nm.group(0).strip().casefold()
    if letter == "a" or letter == "I":
        return nxt not in _A_NON_ARTICLE_NEXT
    return False

def _extract_letter_tokens(seq_text: str, seq_offset: int) -> list[tuple[str, bool, int]]:
    """Extract `(letter, quoted, abs_end)` for each single-letter token in `seq_text`."""
    tokens: list[tuple[str, bool, int]] = []
    for tm in _LETTER_TOK_RE.finditer(seq_text):
        raw_tok = tm.group(0)
        quoted = len(raw_tok) == 3
        ch = raw_tok[1] if quoted else raw_tok
        tokens.append((ch, quoted, seq_offset + tm.end()))
    return tokens

def _speaks_bare_a(text: str) -> bool:
    """Whether `text` uses bare lowercase `a` as a spoken letter or variable."""
    # (b) right after `letter`/`letters`/`spelled`/`spell`, whatever follows
    for m in _LETTER_INTRO_RE.finditer(text):
        raw_m = m.group(0)
        head_m = _INTRO_HEAD_RE.match(raw_m)
        if head_m is None:
            continue
        seq_offset = m.start() + head_m.end()
        tokens = _extract_letter_tokens(raw_m[head_m.end():], seq_offset)
        if tokens and tokens[0][0] == "a":
            return True
        while tokens and _is_article_or_pronoun_tail(
            text, tokens[-1][2], tokens[-1][0], tokens[-1][1]
        ):
            tokens.pop()
        if len(tokens) >= 2 and any(ch == "a" for ch, _, _ in tokens):
            return True

    # (a) inside a list of single letters (`p, a, and y`)
    for m in _LETTER_LIST_RE.finditer(text):
        tokens = _extract_letter_tokens(m.group(0), m.start())
        while tokens and _is_article_or_pronoun_tail(
            text, tokens[-1][2], tokens[-1][0], tokens[-1][1]
        ):
            tokens.pop()
        if len(tokens) >= 2 and any(ch == "a" for ch, _, _ in tokens):
            return True

    # (c) as a variable: Let a be..., a equals..., a is <number>, times a, plus a, of a.
    if _VAR_LET_A_RE.search(text) is not None:
        return True
    if _VAR_A_EQUALS_RE.search(text) is not None:
        return True
    if _VAR_A_IS_NUM_RE.search(text) is not None:
        return True
    for m in _VAR_OP_A_RE.finditer(text):
        nm = _NEXT_WORD_RE.match(text, m.end())
        if nm is None or nm.group(0).strip().casefold() in _A_NON_ARTICLE_NEXT:
            return True
    if _VAR_OF_A_RE.search(text) is not None:
        return True
    return False

def spoken_letter(seens: Sequence[Seen]) -> list[SyncFinding]:
    """Flag narrated bare `a` used as a letter or variable (lint only).

    The local voice says a bare `a` as `uh`. Never flags the article `a` before a noun or
    adjective, `I`, `x and y`, or any other letter. Never a refusal.
    """
    out: list[SyncFinding] = []
    for ref in _film_sentences(seens):
        if _is_card_covered(ref):
            continue
        text = ref.text
        if not _speaks_bare_a(text):
            continue
        out.append(SyncFinding(
            chapter=ref.chapter_n,
            sentence=ref.global_idx + 1,
            seconds=ref.film_t0,
            rule="spoken_letter",
            who="a",
            says=f'"{text}" speaks a bare `a` as a letter or variable (lint only)',
            fix="the voice says a bare 'a' as 'uh': name it another way",
            lint_only=True,
        ))
    return out

def small_subject(seens: Sequence[Seen]) -> list[SyncFinding]:
    """Flag consecutive runs of sentences where the lit subject is narrower than `share.WIDTH_FLOOR`
    and lower than `share.HEIGHT_FLOOR` (lint only). Never a refusal."""
    from .. import share

    rows = share.measure_film(seens)
    runs = share.small_subject_runs(rows)
    return [
        SyncFinding(
            chapter=run.chapter,
            sentence=run.start_sentence,
            seconds=run.seconds,
            rule="small_subject",
            who=run.who(),
            says=run.says(),
            fix=(
                "frame the lit subject larger (at least 40% of the frame's width or height) "
                "by widening the part, lighting a larger group, or moving closer"
            ),
            lint_only=True,
        )
        for run in runs
    ]
