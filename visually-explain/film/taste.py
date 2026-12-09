"""Single-source taste rules loaded from visually-explain/taste.toml.

Writers receive their rules at every run by expanding `{taste}` in their prompt template
from `TASTE_FILE`; changing one rule's `say` in `taste.toml` takes effect on the next call
with no code or prompt file edited.
"""
from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

type PromptName = Literal["plan", "chapter", "figure", "drawing"]
type Home = Literal["stage", "plan", "chapter", "figure", "drawing", "none"]
type Covers = Literal["all", "part"]

TASTE_FILE: Path = Path(__file__).resolve().parent.parent / "taste.toml"
PLACEHOLDER: str = "{taste}"
PROMPT_HOMES: tuple[PromptName, ...] = ("plan", "chapter", "figure", "drawing")
HOMES: tuple[Home, ...] = ("stage", "plan", "chapter", "figure", "drawing", "none")
COVERS: tuple[Covers, ...] = ("all", "part")

_PROMPT_MAP: dict[str, PromptName] = {
    "plan": "plan",
    "chapter": "chapter",
    "figure": "figure",
    "drawing": "drawing",
}
_HOME_MAP: dict[str, Home] = {
    "stage": "stage",
    "plan": "plan",
    "chapter": "chapter",
    "figure": "figure",
    "drawing": "drawing",
    "none": "none",
}
_COVERS_MAP: dict[str, Covers] = {
    "all": "all",
    "part": "part",
}
_ALLOWED_KEYS: frozenset[str] = frozenset(
    {"id", "principle", "rule", "home", "covers", "also", "say", "where", "why_not", "status"}
)


class TasteError(ValueError):
    """Raised when taste.toml is malformed or a prompt template lacks its placeholder."""


@dataclass(frozen=True)
class Rule:
    """One numbered taste rule from taste.toml."""

    id: str
    principle: str
    rule: str
    home: Home
    covers: Covers | None = None
    also: tuple[PromptName, ...] = ()
    say: tuple[tuple[PromptName, str], ...] = ()
    where: str | None = None
    why_not: str | None = None
    status: str | None = None

    @property
    def prompts(self) -> tuple[PromptName, ...]:
        """Prompt names that carry this rule, in declaration order."""
        home_prompt = _PROMPT_MAP.get(self.home)
        if home_prompt is None:
            return self.also
        return (home_prompt, *self.also)

    def say_for(self, name: PromptName) -> str | None:
        """Return the writer wording for `name`, or None if this rule does not live in `name`."""
        for prompt_name, text in self.say:
            if prompt_name == name:
                return text
        return None


def _one_line(text: str) -> str:
    return " ".join(text.split())


def _non_empty_str(entry: dict[str, object], key: str, rid: str) -> str:
    val: object = entry.get(key)
    if not isinstance(val, str) or not val.strip():
        raise TasteError(f"rule {rid}: missing or empty {key!r}")
    return val.strip()


def _parse_also(entry: dict[str, object], home: Home, rid: str) -> tuple[PromptName, ...]:
    raw_also: object = entry.get("also")
    if raw_also is None:
        return ()
    if not isinstance(raw_also, list):
        raise TasteError(f"rule {rid}: 'also' must be a list of prompt names")
    out: list[PromptName] = []
    seen: set[PromptName] = set()
    for item in raw_also:
        if not isinstance(item, str):
            raise TasteError(f"rule {rid}: 'also' entry must be a string, got {item!r}")
        prompt_name = _PROMPT_MAP.get(item)
        if prompt_name is None:
            raise TasteError(
                f"rule {rid}: unknown prompt {item!r} in 'also'; expected one of {', '.join(PROMPT_HOMES)}"
            )
        if prompt_name == home:
            raise TasteError(f"rule {rid}: 'also' repeats home {home!r}")
        if prompt_name in seen:
            raise TasteError(f"rule {rid}: duplicate prompt {prompt_name!r} in 'also'")
        seen.add(prompt_name)
        out.append(prompt_name)
    return tuple(out)


def _parse_say(
    entry: dict[str, object],
    home: Home,
    targets: tuple[PromptName, ...],
    rid: str,
) -> tuple[tuple[PromptName, str], ...]:
    raw_say: object = entry.get("say")
    if not targets:
        if raw_say is not None:
            raise TasteError(f"rule {rid}: unexpected 'say' for home {home!r}")
        return ()
    if raw_say is None:
        raise TasteError(f"rule {rid}: missing 'say' for prompt-homed rule")
    if isinstance(raw_say, str):
        text = raw_say.strip()
        if not text:
            raise TasteError(f"rule {rid}: empty 'say' for prompt-homed rule")
        if "{" in text or "}" in text:
            raise TasteError(f"rule {rid}: 'say' must not contain '{{' or '}}'")
        return tuple((p, text) for p in targets)
    if isinstance(raw_say, dict):
        target_set = set(targets)
        by_prompt: dict[PromptName, str] = {}
        for raw_k, raw_v in raw_say.items():
            if not isinstance(raw_k, str):
                raise TasteError(f"rule {rid}: 'say' key must be a prompt name, got {raw_k!r}")
            prompt_name = _PROMPT_MAP.get(raw_k)
            if prompt_name is None or prompt_name not in target_set:
                raise TasteError(f"rule {rid}: 'say' has prompt {raw_k!r} not in rule's prompts")
            if not isinstance(raw_v, str) or not raw_v.strip():
                raise TasteError(f"rule {rid}: missing or empty 'say' for {prompt_name!r}")
            text = raw_v.strip()
            if "{" in text or "}" in text:
                raise TasteError(f"rule {rid}: 'say' for {prompt_name!r} must not contain '{{' or '}}'")
            by_prompt[prompt_name] = text
        for p in targets:
            if p not in by_prompt:
                raise TasteError(f"rule {rid}: missing 'say' for {p!r}")
        return tuple((p, by_prompt[p]) for p in targets)
    raise TasteError(f"rule {rid}: 'say' must be a string or table of strings")


def load(path: Path | None = None) -> tuple[Rule, ...]:
    """Read and validate every rule in `path` (default `TASTE_FILE`), returning them in file order."""
    target = TASTE_FILE if path is None else path
    try:
        with target.open("rb") as fh:
            loaded: object = tomllib.load(fh)
    except OSError as exc:
        raise TasteError(f"{target}: cannot read taste file ({_one_line(str(exc))})") from None
    except tomllib.TOMLDecodeError as exc:
        raise TasteError(f"{target}: invalid TOML ({_one_line(str(exc))})") from None

    if not isinstance(loaded, dict):
        raise TasteError(f"{target}: expected a TOML table with [[rule]] entries")

    raw_rules: object = loaded.get("rule")
    if not isinstance(raw_rules, list) or not raw_rules:
        raise TasteError(f"{target}: expected non-empty [[rule]] list")

    rules: list[Rule] = []
    seen_ids: set[str] = set()
    for idx, raw_entry in enumerate(raw_rules, 1):
        if not isinstance(raw_entry, dict):
            raise TasteError(f"rule #{idx}: expected a table")
        entry: dict[str, object] = {}
        for k, v in raw_entry.items():
            if not isinstance(k, str):
                raise TasteError(f"rule #{idx}: non-string key {k!r}")
            entry[k] = v

        raw_id: object = entry.get("id")
        if not isinstance(raw_id, str) or not raw_id.strip():
            raise TasteError(f"rule #{idx}: missing or empty 'id'")
        rid = raw_id.strip()
        if rid in seen_ids:
            raise TasteError(f"rule {rid}: duplicate id")
        seen_ids.add(rid)

        unknown = sorted(k for k in entry if k not in _ALLOWED_KEYS)
        if unknown:
            raise TasteError(f"rule {rid}: unknown field(s) {', '.join(unknown)}")

        principle = _non_empty_str(entry, "principle", rid)
        rule_text = _non_empty_str(entry, "rule", rid)

        raw_home: object = entry.get("home")
        if not isinstance(raw_home, str):
            raise TasteError(f"rule {rid}: missing or invalid 'home'")
        home = _HOME_MAP.get(raw_home)
        if home is None:
            raise TasteError(
                f"rule {rid}: unknown home {raw_home!r}; expected one of {', '.join(HOMES)}"
            )

        covers: Covers | None = None
        raw_covers: object = entry.get("covers")
        if home == "stage":
            if not isinstance(raw_covers, str) or raw_covers not in _COVERS_MAP:
                raise TasteError(
                    f"rule {rid}: missing or invalid 'covers' for home 'stage'; expected one of {', '.join(COVERS)}"
                )
            covers = _COVERS_MAP[raw_covers]
        elif raw_covers is not None:
            raise TasteError(f"rule {rid}: 'covers' is only allowed when home = 'stage'")

        also = _parse_also(entry, home, rid)
        if home == "stage" and covers == "all" and also:
            raise TasteError(f"rule {rid}: 'also' is not allowed when covers = 'all'")
        home_prompt = _PROMPT_MAP.get(home)
        targets: tuple[PromptName, ...] = also if home_prompt is None else (home_prompt, *also)
        say = _parse_say(entry, home, targets, rid)

        where: str | None = None
        raw_where: object = entry.get("where")
        if home == "stage":
            where = _non_empty_str(entry, "where", rid)
        elif raw_where is not None:
            raise TasteError(f"rule {rid}: 'where' is only allowed when home = 'stage'")

        why_not: str | None = None
        raw_why_not: object = entry.get("why_not")
        if home == "none":
            why_not = _non_empty_str(entry, "why_not", rid)
        elif raw_why_not is not None:
            raise TasteError(f"rule {rid}: 'why_not' is only allowed when home = 'none'")

        status: str | None = None
        raw_status: object = entry.get("status")
        if raw_status is not None:
            if not isinstance(raw_status, str) or not raw_status.strip():
                raise TasteError(f"rule {rid}: 'status' must be a non-empty string")
            status = raw_status.strip()

        rules.append(
            Rule(
                id=rid,
                principle=principle,
                rule=rule_text,
                home=home,
                covers=covers,
                also=also,
                say=say,
                where=where,
                why_not=why_not,
                status=status,
            )
        )

    return tuple(rules)


def for_prompt(name: PromptName, path: Path | None = None) -> str:
    """Return the taste rules homed in prompt `name` as a bulleted list in file order."""
    prompt_name = _PROMPT_MAP.get(name)
    if prompt_name is None:
        raise TasteError(f"unknown prompt {name!r}; expected one of {', '.join(PROMPT_HOMES)}")
    lines: list[str] = []
    for rule in load(path):
        text = rule.say_for(prompt_name)
        if text is not None:
            lines.append(f"- {text}")
    return "\n".join(lines)


def fill_prompt(template: str, name: PromptName, path: Path | None = None) -> str:
    """Replace the single `{taste}` placeholder in `template` with the rules for `name`."""
    count = template.count(PLACEHOLDER)
    if count != 1:
        raise TasteError(f"prompt {name!r} must contain {PLACEHOLDER} once, found {count}")
    filled = template.replace(PLACEHOLDER, for_prompt(name, path), 1)
    assert PLACEHOLDER not in filled, f"prompt {name!r} still contains {PLACEHOLDER} after fill"
    return filled
