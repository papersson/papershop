"""Declarative shared series basis overlay (`--basis DIR`, `basis.txt`, `.basis_snapshot/`).

A basis folder holds shared series assets that outlive a single film:
- optional `cast/` (`.txt` drawings and `.svg` figures)
- optional `pronunciations.txt` (word-level and/or occurrence-level Kokoro phoneme overrides)
- optional `terms.txt` (shared standing names and glossary notes for writers)

Precedence & reproducibility invariants:
- Film-local files ALWAYS win over basis files (file-by-file for `cast/<id>.{txt,svg}`,
  entry-by-entry for `pronunciations.txt` and `terms.txt`).
- The effective `digest` hashes ONLY the surviving basis inputs that this episode inherits
  (not shadowed locally), giving early cutoff when an edited basis asset is overridden locally.
- Resolved surviving basis inputs are materialized atomically into `<film>/.basis_snapshot/`
  with per-file SHA-256 checksums in `manifest.json`. If a film folder is moved and its live
  basis path is unreachable, it reproduces deterministically from `.basis_snapshot/` with a
  clear warning rather than failing silently or dropping assets.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from . import story, words

BASIS_FILE = "basis.txt"
SNAPSHOT_DIR = ".basis_snapshot"
MANIFEST_FILE = "manifest.json"
TERMS_FILE = "terms.txt"
PRONUNCIATIONS_FILE = words.PRONUNCIATIONS
SCHEMA_VERSION = 1

BasisSource = Literal["live", "snapshot"]
AssetOrigin = Literal["local", "basis", "snapshot"]

_CAST_STEM_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")
_WORD_RE = re.compile(r"^[^\s\[\]()/]+$")


class BasisError(ValueError):
    """Refusal for an invalid, missing, unconfined, or corrupted basis or snapshot."""


@dataclass(frozen=True)
class TermEntry:
    """One standing name or glossary note from `terms.txt`."""
    key: str
    term: str
    note: str
    origin: AssetOrigin


@dataclass(frozen=True)
class PronunciationSet:
    """Parsed phoneme overrides: word-level (series-wide) and occurrence-level (sentence-exact)."""
    word_readings: tuple[tuple[str, str], ...] = ()
    occurrence_readings: tuple[tuple[words.Occurrence, str], ...] = ()

    def word_map(self) -> dict[str, str]:
        return dict(self.word_readings)

    def occurrence_map(self) -> dict[words.Occurrence, str]:
        return dict(self.occurrence_readings)

    def is_empty(self) -> bool:
        return not self.word_readings and not self.occurrence_readings

    def resolve_for_sentence(
        self,
        chapter: int,
        sentence: int,
        text: str,
    ) -> dict[words.Occurrence, str]:
        """Expand word-level overrides for one sentence, then overlay exact occurrence overrides."""
        resolved: dict[words.Occurrence, str] = {}
        if self.word_readings:
            for word, sounds in self.word_readings:
                if word not in text:
                    continue
                for offset in sorted(words.word_offsets(text, word)):
                    occ = words.Occurrence(
                        chapter=chapter,
                        sentence=sentence,
                        text=text,
                        offset=offset,
                        word=word,
                    )
                    resolved[occ] = sounds
        for occ, sounds in self.occurrence_readings:
            if occ.chapter == chapter and occ.sentence == sentence and occ.text == text:
                # Exact occurrence override wins over any word-level override at the same offset.
                for existing in list(resolved):
                    if existing.offset == occ.offset and existing.word == occ.word:
                        del resolved[existing]
                resolved[occ] = sounds
        return resolved

    def resolve_for_chapter(self, ch: story.Chapter) -> dict[words.Occurrence, str]:
        """Resolve every sentence of `ch` into exact `words.Occurrence` phoneme entries."""
        merged: dict[words.Occurrence, str] = {}
        for idx, sent in enumerate(ch.sentences, 1):
            merged.update(self.resolve_for_sentence(ch.n, idx, sent.text))
        return merged

    def format_canonical(self) -> str:
        """Canonical deterministic text representation (JSONL for occurrences and word overrides)."""
        lines: list[str] = []
        for word, sounds in sorted(self.word_readings):
            lines.append(json.dumps({"word": word, "sounds": sounds}, ensure_ascii=False, sort_keys=True))
        for occ, sounds in sorted(self.occurrence_readings):
            lines.append(
                json.dumps(
                    {
                        "chapter": occ.chapter,
                        "sentence": occ.sentence,
                        "text": occ.text,
                        "offset": occ.offset,
                        "word": occ.word,
                        "sounds": sounds,
                    },
                    ensure_ascii=False,
                    sort_keys=True,
                )
            )
        return "".join(line + "\n" for line in lines)


@dataclass(frozen=True)
class BasisAssets:
    """Raw assets loaded from one basis directory (live or snapshot)."""
    cast_drawings: tuple[tuple[str, str], ...]
    cast_figures: tuple[tuple[str, str], ...]
    pronunciations: PronunciationSet
    terms: tuple[TermEntry, ...]
    raw_digest: str


@dataclass(frozen=True)
class ResolvedBasis:
    """Effective overlay resolved for one specific film folder (local ALWAYS wins)."""
    source: BasisSource
    declared_path: str
    resolved_dir: Path | None
    cast_drawings: tuple[tuple[str, str], ...]
    cast_figures: tuple[tuple[str, str], ...]
    pronunciations: PronunciationSet
    basis_pronunciations: PronunciationSet
    terms: tuple[TermEntry, ...]
    basis_terms: tuple[TermEntry, ...]
    overridden_locally: tuple[str, ...]
    digest: str
    basis_digest: str
    warning: str | None = None

    def drawing_map(self) -> dict[str, str]:
        return dict(self.cast_drawings)

    def figure_map(self) -> dict[str, str]:
        return dict(self.cast_figures)


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    """Write `data` atomically if the file does not already have identical bytes."""
    try:
        st = path.lstat()
        if stat.S_ISREG(st.st_mode) and st.st_size == len(data) and path.read_bytes() == data:
            return
    except OSError:
        pass
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, path)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


def _atomic_write_text(path: Path, text: str) -> None:
    _atomic_write_bytes(path, text.encode("utf-8"))


def _confined_regular_file(root: Path, path: Path, *, label: str) -> bytes:
    """Read `path` only if it resolves inside `root` as a regular file."""
    resolved_root = root.resolve()
    try:
        resolved = path.resolve(strict=True)
    except OSError as exc:
        raise BasisError(f"cannot read {label} ({path}): {exc}") from None
    try:
        resolved.relative_to(resolved_root)
    except ValueError:
        raise BasisError(f"{label} escapes basis directory: {path}") from None
    try:
        st = resolved.stat()
    except OSError as exc:
        raise BasisError(f"cannot inspect {label} ({path}): {exc}") from None
    if not stat.S_ISREG(st.st_mode):
        raise BasisError(f"expected a regular file at {path}")
    try:
        return resolved.read_bytes()
    except OSError as exc:
        raise BasisError(f"cannot read {label} ({path}): {exc}") from None


def _decode_utf8(raw: bytes, path: Path) -> str:
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        line = raw[:exc.start].count(10) + 1
        raise BasisError(f"{path} line {line}: not UTF-8 text") from None


def parse_pronunciations(text: str, *, label: str = PRONUNCIATIONS_FILE) -> PronunciationSet:
    """Parse word-level and/or occurrence-level phoneme overrides.

    Accepted non-empty, non-comment lines:
    1. JSONL Occurrence (exact `film.words` format):
       `{"chapter": 1, "sentence": 1, "text": "...", "offset": 0, "word": "...", "sounds": "..."}`
    2. JSONL word override:
       `{"word": "Kokoro", "sounds": "koʊˈkɔɹoʊ"}`
    3. Plain word override (`word: phonemes`, `word = phonemes`, or `word\\tphonemes`):
       `Kokoro: koʊˈkɔɹoʊ`
    """
    word_map: dict[str, str] = {}
    occ_map: dict[words.Occurrence, str] = {}
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("{"):
            try:
                parsed_obj: object = json.loads(line)
            except ValueError:
                raise BasisError(f"{label} line {lineno}: invalid JSON pronunciation entry") from None
            if not isinstance(parsed_obj, dict):
                raise BasisError(f"{label} line {lineno}: expected JSON object")
            keys = set(parsed_obj)
            if keys == {"word", "sounds"}:
                w = parsed_obj["word"]
                ps = parsed_obj["sounds"]
                if (
                    not isinstance(w, str)
                    or not isinstance(ps, str)
                    or not _WORD_RE.fullmatch(w)
                    or not words.valid_sounds(ps)
                ):
                    raise BasisError(f"{label} line {lineno}: expected valid word and Kokoro phonemes")
                if w in word_map:
                    raise BasisError(f"{label} line {lineno}: duplicate pronunciation for word {w!r}")
                word_map[w] = ps
                continue
            expected_occ = {"chapter", "sentence", "text", "offset", "word", "sounds"}
            if keys == expected_occ:
                ch = parsed_obj["chapter"]
                sent = parsed_obj["sentence"]
                sent_text = parsed_obj["text"]
                offset = parsed_obj["offset"]
                w = parsed_obj["word"]
                ps = parsed_obj["sounds"]
                if (
                    type(ch) is not int
                    or ch <= 0
                    or type(sent) is not int
                    or sent <= 0
                    or type(offset) is not int
                    or offset < 0
                    or not isinstance(sent_text, str)
                    or not isinstance(w, str)
                    or not w
                    or not isinstance(ps, str)
                    or not sent_text.startswith(w, offset)
                    or not words.valid_sounds(ps)
                ):
                    raise BasisError(f"{label} line {lineno}: expected one occurrence and Kokoro phonemes")
                occ = words.Occurrence(chapter=ch, sentence=sent, text=sent_text, offset=offset, word=w)
                if occ in occ_map:
                    raise BasisError(f"{label} line {lineno}: duplicate occurrence pronunciation")
                occ_map[occ] = ps
                continue
            raise BasisError(
                f"{label} line {lineno}: JSON pronunciation must have keys "
                f"(word, sounds) or (chapter, sentence, text, offset, word, sounds)"
            )
        sep_match = re.match(r"^([^\s:=#]+)\s*(?::|=|\t)\s*(.+)$", line)
        if sep_match is None:
            raise BasisError(f"{label} line {lineno}: expected 'word: phonemes' or JSON pronunciation entry")
        w = sep_match.group(1).strip()
        ps = sep_match.group(2).strip()
        if not _WORD_RE.fullmatch(w) or not words.valid_sounds(ps):
            raise BasisError(f"{label} line {lineno}: expected valid word and Kokoro phonemes")
        if w in word_map:
            raise BasisError(f"{label} line {lineno}: duplicate pronunciation for word {w!r}")
        word_map[w] = ps
    return PronunciationSet(
        word_readings=tuple(sorted(word_map.items())),
        occurrence_readings=tuple(sorted(occ_map.items())),
    )


def merge_pronunciations(
    basis_set: PronunciationSet,
    local_set: PronunciationSet,
) -> tuple[PronunciationSet, PronunciationSet, tuple[str, ...]]:
    """Merge basis and local pronunciations (local ALWAYS wins).

    Returns `(effective, surviving_basis, overridden_keys)`.
    """
    local_words = local_set.word_map()
    local_occs = local_set.occurrence_map()
    overridden: list[str] = []

    surviving_words: dict[str, str] = {}
    for w, ps in basis_set.word_readings:
        if w in local_words:
            overridden.append(f"pronunciation:word:{w}")
        else:
            surviving_words[w] = ps

    surviving_occs: dict[words.Occurrence, str] = {}
    for occ, ps in basis_set.occurrence_readings:
        if occ in local_occs:
            overridden.append(f"pronunciation:occ:ch{occ.chapter}:s{occ.sentence}:{occ.offset}:{occ.word}")
        else:
            surviving_occs[occ] = ps

    effective_words = {**surviving_words, **local_words}
    effective_occs = {**surviving_occs, **local_occs}

    return (
        PronunciationSet(
            word_readings=tuple(sorted(effective_words.items())),
            occurrence_readings=tuple(sorted(effective_occs.items())),
        ),
        PronunciationSet(
            word_readings=tuple(sorted(surviving_words.items())),
            occurrence_readings=tuple(sorted(surviving_occs.items())),
        ),
        tuple(sorted(overridden)),
    )


def parse_terms(
    text: str,
    *,
    origin: AssetOrigin = "basis",
    label: str = TERMS_FILE,
) -> tuple[TermEntry, ...]:
    """Parse standing names / glossary notes from `terms.txt`."""
    seen: dict[str, TermEntry] = {}
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        sep = re.match(r"^([^:=]+?)\s*(?::|=)\s*(.+)$", line)
        if sep is not None:
            term = sep.group(1).strip()
            note = sep.group(2).strip()
        else:
            term = line
            note = ""
        key = term.casefold()
        if not key:
            raise BasisError(f"{label} line {lineno}: empty term name")
        if key in seen:
            raise BasisError(f"{label} line {lineno}: duplicate term {term!r}")
        seen[key] = TermEntry(key=key, term=term, note=note, origin=origin)
    return tuple(seen.values())


def format_terms(entries: Sequence[TermEntry]) -> str:
    """Format `TermEntry` records deterministically for `terms.txt` or snapshots."""
    lines: list[str] = []
    for entry in sorted(entries, key=lambda item: item.key):
        if entry.note:
            lines.append(f"{entry.term}: {entry.note}\n")
        else:
            lines.append(f"{entry.term}\n")
    return "".join(lines)


def format_terms_for_writers(entries: Sequence[TermEntry]) -> str:
    """Format standing names and glossary notes as a concise reference block for writers."""
    if not entries:
        return ""
    lines = ["Shared series terms and standing names:"]
    for entry in entries:
        if entry.note:
            lines.append(f"- {entry.term}: {entry.note}")
        else:
            lines.append(f"- {entry.term}")
    return "\n".join(lines) + "\n"


def merge_terms(
    basis_terms: Sequence[TermEntry],
    local_terms: Sequence[TermEntry],
) -> tuple[tuple[TermEntry, ...], tuple[TermEntry, ...], tuple[str, ...]]:
    """Merge basis and local terms (local ALWAYS wins for the same case-folded key).

    Returns `(effective_terms, surviving_basis_terms, overridden_keys)`.
    """
    local_by_key = {entry.key: entry for entry in local_terms}
    overridden: list[str] = []
    surviving_basis: list[TermEntry] = []
    merged: list[TermEntry] = []

    for entry in basis_terms:
        if entry.key in local_by_key:
            overridden.append(f"term:{entry.key}")
            merged.append(local_by_key[entry.key])
        else:
            surviving_basis.append(entry)
            merged.append(entry)

    basis_keys = {entry.key for entry in basis_terms}
    for entry in local_terms:
        if entry.key not in basis_keys:
            merged.append(entry)

    return tuple(merged), tuple(surviving_basis), tuple(sorted(overridden))


def _compute_assets_digest(
    cast_drawings: Sequence[tuple[str, str]],
    cast_figures: Sequence[tuple[str, str]],
    pronunciations: PronunciationSet,
    terms: Sequence[TermEntry],
) -> str:
    """Canonical SHA-256[:32] over exact surviving basis bytes (content-addressed)."""
    h = hashlib.sha256()
    for stem, text in sorted(cast_drawings):
        h.update(b"cast_txt\0" + stem.encode("utf-8") + b"\0" + text.encode("utf-8") + b"\0")
    for stem, svg in sorted(cast_figures):
        h.update(b"cast_svg\0" + stem.encode("utf-8") + b"\0" + svg.encode("utf-8") + b"\0")
    pron_canon = pronunciations.format_canonical()
    if pron_canon:
        h.update(b"pronunciations\0" + pron_canon.encode("utf-8") + b"\0")
    terms_canon = format_terms(terms)
    if terms_canon:
        h.update(b"terms\0" + terms_canon.encode("utf-8") + b"\0")
    return h.hexdigest()[:32]


def load_basis_dir(basis_dir: Path, *, origin: AssetOrigin = "basis") -> BasisAssets:
    """Load and validate all optional assets inside `basis_dir`."""
    if not basis_dir.exists() or not basis_dir.is_dir():
        raise BasisError(f"basis directory not found: {basis_dir}")
    resolved_root = basis_dir.resolve()

    drawings: dict[str, str] = {}
    figures: dict[str, str] = {}
    cast_dir = basis_dir / "cast"
    if cast_dir.exists():
        resolved_cast = cast_dir.resolve()
        try:
            resolved_cast.relative_to(resolved_root)
        except ValueError:
            raise BasisError(f"cast/ escapes basis directory: {cast_dir}") from None
        if not resolved_cast.is_dir():
            raise BasisError(f"expected directory at {cast_dir}")
        for entry in sorted(cast_dir.iterdir(), key=lambda p: p.name):
            if entry.name.startswith("."):
                continue
            if entry.is_dir():
                raise BasisError(f"unexpected subdirectory in basis cast/: {entry}")
            suffix = entry.suffix.lower()
            if suffix not in (".txt", ".svg"):
                continue
            stem = entry.stem
            if not _CAST_STEM_RE.fullmatch(stem):
                raise BasisError(f"invalid basis cast identifier {entry.name!r} in {cast_dir}")
            raw = _confined_regular_file(basis_dir, entry, label=f"basis cast/{entry.name}")
            text = _decode_utf8(raw, entry)
            if suffix == ".txt":
                drawings[stem] = text
            else:
                figures[stem] = text

    pronunciations = PronunciationSet()
    pron_path = basis_dir / PRONUNCIATIONS_FILE
    if pron_path.exists() or pron_path.is_symlink():
        raw_p = _confined_regular_file(basis_dir, pron_path, label=PRONUNCIATIONS_FILE)
        pronunciations = parse_pronunciations(_decode_utf8(raw_p, pron_path), label=str(pron_path))

    terms: tuple[TermEntry, ...] = ()
    terms_path = basis_dir / TERMS_FILE
    if terms_path.exists() or terms_path.is_symlink():
        raw_t = _confined_regular_file(basis_dir, terms_path, label=TERMS_FILE)
        terms = parse_terms(_decode_utf8(raw_t, terms_path), origin=origin, label=str(terms_path))

    drawings_t = tuple(sorted(drawings.items()))
    figures_t = tuple(sorted(figures.items()))
    raw_digest = _compute_assets_digest(drawings_t, figures_t, pronunciations, terms)
    return BasisAssets(
        cast_drawings=drawings_t,
        cast_figures=figures_t,
        pronunciations=pronunciations,
        terms=terms,
        raw_digest=raw_digest,
    )


def read_basis_marker(film_root: Path) -> str | None:
    """Read the declared basis path from `<film_root>/basis.txt`, or None if absent."""
    marker = film_root / BASIS_FILE
    if not marker.exists() and not marker.is_symlink():
        return None
    try:
        st = marker.lstat()
    except OSError as exc:
        raise BasisError(f"cannot inspect {marker}: {exc}") from None
    if not stat.S_ISREG(st.st_mode):
        raise BasisError(f"expected a regular file at {marker}")
    raw = _decode_utf8(marker.read_bytes(), marker)
    paths = [ln.strip() for ln in raw.splitlines() if ln.strip() and not ln.strip().startswith("#")]
    if not paths:
        return None
    if len(paths) > 1:
        raise BasisError(f"{marker}: expected a single basis path, found {len(paths)} lines")
    return paths[0]


def write_basis_marker(film_root: Path, basis_dir: Path) -> Path:
    """Persist the resolved basis directory path into `<film_root>/basis.txt`."""
    if not basis_dir.exists() or not basis_dir.is_dir():
        raise BasisError(f"basis directory not found: {basis_dir}")
    marker = film_root / BASIS_FILE
    _atomic_write_text(marker, f"{basis_dir.resolve()}\n")
    return marker


def _read_local_overlay(film_root: Path) -> tuple[frozenset[str], frozenset[str], PronunciationSet, tuple[TermEntry, ...]]:
    """Read local cast stems, local pronunciations, and local terms from `film_root`."""
    local_drawings: set[str] = set()
    local_figures: set[str] = set()
    cast_dir = film_root / "cast"
    if cast_dir.is_dir():
        for p in cast_dir.iterdir():
            if not p.is_file() or p.name.startswith("."):
                continue
            if p.suffix.lower() == ".txt":
                local_drawings.add(p.stem)
            elif p.suffix.lower() == ".svg":
                local_figures.add(p.stem)

    local_prons = PronunciationSet()
    pron_path = film_root / PRONUNCIATIONS_FILE
    if pron_path.is_file():
        local_prons = parse_pronunciations(
            _decode_utf8(pron_path.read_bytes(), pron_path),
            label=str(pron_path),
        )

    local_terms: tuple[TermEntry, ...] = ()
    terms_path = film_root / TERMS_FILE
    if terms_path.is_file():
        local_terms = parse_terms(
            _decode_utf8(terms_path.read_bytes(), terms_path),
            origin="local",
            label=str(terms_path),
        )

    return frozenset(local_drawings), frozenset(local_figures), local_prons, local_terms


def _resolve_assets(
    film_root: Path,
    assets: BasisAssets,
    *,
    source: BasisSource,
    declared_path: str,
    resolved_dir: Path | None,
    basis_digest: str,
    warning: str | None = None,
) -> ResolvedBasis:
    local_drawings, local_figures, local_prons, local_terms = _read_local_overlay(film_root)

    overridden: list[str] = []
    surviving_drawings: list[tuple[str, str]] = []
    for stem, text in assets.cast_drawings:
        if stem in local_drawings:
            overridden.append(f"cast/{stem}.txt")
        else:
            surviving_drawings.append((stem, text))

    surviving_figures: list[tuple[str, str]] = []
    for stem, svg in assets.cast_figures:
        if stem in local_figures:
            overridden.append(f"cast/{stem}.svg")
        else:
            surviving_figures.append((stem, svg))

    eff_prons, surv_prons, pron_overridden = merge_pronunciations(assets.pronunciations, local_prons)
    eff_terms, surv_terms, term_overridden = merge_terms(assets.terms, local_terms)
    overridden.extend(pron_overridden)
    overridden.extend(term_overridden)

    effective_digest = _compute_assets_digest(
        surviving_drawings,
        surviving_figures,
        surv_prons,
        surv_terms,
    )
    return ResolvedBasis(
        source=source,
        declared_path=declared_path,
        resolved_dir=resolved_dir,
        cast_drawings=tuple(sorted(surviving_drawings)),
        cast_figures=tuple(sorted(surviving_figures)),
        pronunciations=eff_prons,
        basis_pronunciations=surv_prons,
        terms=eff_terms,
        basis_terms=surv_terms,
        overridden_locally=tuple(sorted(overridden)),
        digest=effective_digest,
        basis_digest=basis_digest,
        warning=warning,
    )


def _snapshot_file_payloads(resolved: ResolvedBasis) -> dict[str, bytes]:
    payloads: dict[str, bytes] = {}
    for stem, text in resolved.cast_drawings:
        payloads[f"cast/{stem}.txt"] = text.encode("utf-8")
    for stem, svg in resolved.cast_figures:
        payloads[f"cast/{stem}.svg"] = svg.encode("utf-8")
    pron_text = resolved.basis_pronunciations.format_canonical()
    if pron_text:
        payloads[PRONUNCIATIONS_FILE] = pron_text.encode("utf-8")
    terms_text = format_terms(resolved.basis_terms)
    if terms_text:
        payloads[TERMS_FILE] = terms_text.encode("utf-8")
    return payloads


def write_snapshot(film_root: Path, resolved: ResolvedBasis) -> Path:
    """Materialize surviving basis inputs and manifest digest into `<film_root>/.basis_snapshot/`."""
    snap_dir = film_root / SNAPSHOT_DIR
    payloads = _snapshot_file_payloads(resolved)
    manifest: dict[str, object] = {
        "schema": SCHEMA_VERSION,
        "source_path": resolved.declared_path,
        "digest": resolved.digest,
        "basis_digest": resolved.basis_digest,
        "files": {
            rel: {"sha256": _sha256_bytes(data), "bytes": len(data)}
            for rel, data in sorted(payloads.items())
        },
        "overridden_locally": list(resolved.overridden_locally),
    }
    manifest_bytes = (json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8")

    # Fast-path idempotency: if existing snapshot verifies with exact same manifest bytes, skip writes.
    manifest_path = snap_dir / MANIFEST_FILE
    if manifest_path.is_file():
        try:
            if manifest_path.read_bytes() == manifest_bytes and _verify_snapshot_files(snap_dir, manifest):
                return snap_dir
        except OSError:
            pass

    snap_dir.mkdir(parents=True, exist_ok=True)
    for rel, data in sorted(payloads.items()):
        _atomic_write_bytes(snap_dir / rel, data)

    # Remove stale snapshotted files no longer part of the surviving basis inputs.
    expected_rels = set(payloads) | {MANIFEST_FILE}
    for existing in sorted(snap_dir.rglob("*"), reverse=True):
        if existing.is_dir():
            if existing != snap_dir and not any(existing.iterdir()):
                existing.rmdir()
            continue
        rel = existing.relative_to(snap_dir).as_posix()
        if rel not in expected_rels:
            existing.unlink(missing_ok=True)

    _atomic_write_bytes(manifest_path, manifest_bytes)
    return snap_dir


def _verify_snapshot_files(snap_dir: Path, manifest: Mapping[str, object]) -> bool:
    files_obj = manifest.get("files")
    if not isinstance(files_obj, dict):
        return False
    for rel, meta in files_obj.items():
        if not isinstance(rel, str) or not isinstance(meta, dict):
            return False
        expected_sha = meta.get("sha256")
        if not isinstance(expected_sha, str):
            return False
        target = snap_dir / rel
        if not target.is_file():
            return False
        try:
            data = _confined_regular_file(snap_dir, target, label=f"snapshot {rel}")
        except BasisError:
            return False
        if _sha256_bytes(data) != expected_sha:
            return False
    return True


def read_snapshot_manifest(film_root: Path) -> dict[str, object] | None:
    """Read `<film_root>/.basis_snapshot/manifest.json` if present, else None."""
    manifest_path = film_root / SNAPSHOT_DIR / MANIFEST_FILE
    if not manifest_path.is_file():
        return None
    try:
        parsed: object = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise BasisError(f"corrupt basis snapshot manifest at {manifest_path}: {exc}") from None
    if not isinstance(parsed, dict) or parsed.get("schema") != SCHEMA_VERSION:
        raise BasisError(f"unsupported basis snapshot manifest at {manifest_path}")
    return {str(k): v for k, v in parsed.items()}


def load_snapshot(film_root: Path, *, declared_path: str, warning: str | None = None) -> ResolvedBasis:
    """Load and SHA-256-verify `<film_root>/.basis_snapshot/` as a fallback basis."""
    snap_dir = film_root / SNAPSHOT_DIR
    manifest = read_snapshot_manifest(film_root)
    if manifest is None:
        raise BasisError(
            f"basis directory not found ({declared_path}) and no {SNAPSHOT_DIR}/{MANIFEST_FILE} in {film_root}"
        )
    if not _verify_snapshot_files(snap_dir, manifest):
        raise BasisError(
            f"basis snapshot in {snap_dir} failed checksum verification (missing or modified files)"
        )
    recorded_basis_digest = manifest.get("basis_digest")
    assets = load_basis_dir(snap_dir, origin="snapshot")
    basis_digest = recorded_basis_digest if isinstance(recorded_basis_digest, str) else assets.raw_digest
    resolved = _resolve_assets(
        film_root,
        assets,
        source="snapshot",
        declared_path=declared_path,
        resolved_dir=None,
        basis_digest=basis_digest,
        warning=warning,
    )
    recorded_digest = manifest.get("digest")
    if isinstance(recorded_digest, str) and not resolved.overridden_locally:
        # When local overrides haven't changed since snapshotting, the digest matches verbatim.
        if resolved.digest != recorded_digest:
            raise BasisError(
                f"basis snapshot digest mismatch in {snap_dir}: "
                f"expected {recorded_digest}, got {resolved.digest}"
            )
    return resolved


def resolve_basis_path(film_root: Path, declared: str) -> Path:
    """Resolve `declared` path (relative paths are resolved relative to `film_root`)."""
    p = Path(declared)
    return p.resolve() if p.is_absolute() else (film_root / p).resolve()


def attach_basis(film_root: Path, basis_dir: Path) -> ResolvedBasis:
    """Validate `basis_dir`, persist `basis.txt`, and materialize `.basis_snapshot/`."""
    if not basis_dir.exists() or not basis_dir.is_dir():
        raise BasisError(f"basis directory not found: {basis_dir}")
    film_root.mkdir(parents=True, exist_ok=True)
    write_basis_marker(film_root, basis_dir)
    resolved_dir = basis_dir.resolve()
    assets = load_basis_dir(resolved_dir, origin="basis")
    resolved = _resolve_assets(
        film_root,
        assets,
        source="live",
        declared_path=str(resolved_dir),
        resolved_dir=resolved_dir,
        basis_digest=assets.raw_digest,
    )
    write_snapshot(film_root, resolved)
    return resolved


def load_for_film(
    film_root: Path,
    explicit_basis: Path | None = None,
    *,
    refresh_snapshot: bool = False,
) -> ResolvedBasis | None:
    """Resolve the active basis for `film_root`, or None if the film uses no basis.

    - If `explicit_basis` is passed, it MUST exist as a directory (fail fast).
    - Else if `film_root/basis.txt` exists:
      - If its target directory exists, load live basis (and refresh `.basis_snapshot/` if requested).
      - If its target directory is missing (e.g. film folder moved), verify and load
        `.basis_snapshot/` with a clear warning, or fail fast if no valid snapshot exists.
    - Else if `.basis_snapshot/manifest.json` exists alone (e.g. basis.txt removed), load snapshot
      with a warning rather than silently dropping assets.
    """
    if explicit_basis is not None:
        if not explicit_basis.exists() or not explicit_basis.is_dir():
            raise BasisError(f"basis directory not found: {explicit_basis}")
        resolved_dir = explicit_basis.resolve()
        assets = load_basis_dir(resolved_dir, origin="basis")
        resolved = _resolve_assets(
            film_root,
            assets,
            source="live",
            declared_path=str(resolved_dir),
            resolved_dir=resolved_dir,
            basis_digest=assets.raw_digest,
        )
        if refresh_snapshot:
            write_snapshot(film_root, resolved)
        return resolved

    declared = read_basis_marker(film_root)
    if declared is None:
        manifest_path = film_root / SNAPSHOT_DIR / MANIFEST_FILE
        if manifest_path.is_file():
            manifest = read_snapshot_manifest(film_root)
            orig = str(manifest.get("source_path", "")) if manifest is not None else ""
            warn = (
                f"basis.txt missing in {film_root}; reproducing from {SNAPSHOT_DIR} "
                f"(original basis: {orig or 'unknown'})"
            )
            return load_snapshot(film_root, declared_path=orig, warning=warn)
        return None

    target = resolve_basis_path(film_root, declared)
    if target.is_dir():
        assets = load_basis_dir(target, origin="basis")
        resolved = _resolve_assets(
            film_root,
            assets,
            source="live",
            declared_path=declared,
            resolved_dir=target,
            basis_digest=assets.raw_digest,
        )
        if refresh_snapshot:
            write_snapshot(film_root, resolved)
        return resolved

    warn = f"basis directory {target} not found; reproducing from {SNAPSHOT_DIR}"
    return load_snapshot(film_root, declared_path=declared, warning=warn)


def effective_cast_drawing(
    film_root: Path,
    member_id: str,
    resolved: ResolvedBasis | None,
) -> tuple[str, AssetOrigin] | None:
    """Return `(text, origin)` for `cast/<member_id>.txt` (local wins over basis/snapshot)."""
    local = film_root / "cast" / f"{member_id}.txt"
    if local.is_file():
        return _decode_utf8(local.read_bytes(), local), "local"
    if resolved is not None:
        text = resolved.drawing_map().get(member_id)
        if text is not None:
            origin: AssetOrigin = "basis" if resolved.source == "live" else "snapshot"
            return text, origin
    return None


def effective_cast_figures(
    film_root: Path,
    resolved: ResolvedBasis | None,
) -> dict[str, tuple[str, AssetOrigin]]:
    """Return `{stem: (svg_text, origin)}` merging basis/snapshot underneath local `cast/*.svg`."""
    merged: dict[str, tuple[str, AssetOrigin]] = {}
    if resolved is not None:
        origin: AssetOrigin = "basis" if resolved.source == "live" else "snapshot"
        for stem, svg in resolved.cast_figures:
            merged[stem] = (svg, origin)
    cast_dir = film_root / "cast"
    if cast_dir.is_dir():
        for p in sorted(cast_dir.glob("*.svg")):
            if p.is_file():
                merged[p.stem] = (_decode_utf8(p.read_bytes(), p), "local")
    return merged


def cache_digest(resolved: ResolvedBasis | None) -> str:
    """Stable short digest for cache-key inclusion (`""` when no basis is active)."""
    return resolved.digest if resolved is not None else ""
