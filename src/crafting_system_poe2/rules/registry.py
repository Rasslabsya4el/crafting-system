"""The PoE2 rules registry: every claim about a Path of Exile 2 mechanic, with its source and how sure it is.

A copy, reworked, of PoE1's `crafting_system/rules/registry.py` (ADR-0066: PoE2 copies PoE1's game modules, never imports them). The
claims live in YAML files in the `claims` folder next to this module, one file per mechanic family. Each entry has an id
`<family>.<name>` (lowercase snake_case), where `<family>` is the file name without `.yaml`.

Every claim carries:

- `statement`: what the claim says, in one or a few sentences;
- `confidence`: how sure it is (`Confidence`): `stated` (a source says it in words: item text, patch notes, a wiki or poe2db page),
  `measured` (a named community test), `owner` (the owner's decision, e.g. that Craft of Exile's weights are taken as they are),
  `assumed` (nobody stated it; an in-game check settles it);
- `source`: a URL, or a source key of the research note the first claims were written from (`[PN050]`, `[WIKI:Crafting]`,
  `[DB:Stackable_Currency]` ...; `SOURCE_KEY_PATTERN`);
- `patch`: the live patch on the day the source was read (`"0.5.5h"`), and `date_read`: that day (an unquoted YYYY-MM-DD).

A `stated`, `measured` or `owner` claim quotes its source (`quote`, at most `MAX_QUOTE_LENGTH` characters). An `assumed` claim
carries instead the open `question` it rests on and the `in_game_check` that settles it (it may quote a source that half says it).
So when the game is checked, or 1.0 changes a rule, one claim file changes, not code. `value` is what code reads, when the claim has
one; `history` lists what the claim said before a patch changed it, oldest first.

Code refers to a rule by `get_rule("<id>")` with a string literal, usually as a module constant; `rule_by_id` is for an id held in
a variable. `get_rule` reads this package's own registry, loaded once, never PoE1's.
"""

import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from functools import cache
from importlib.resources import files
from pathlib import Path
from types import MappingProxyType
from typing import Any

import yaml

ID_PATTERN = re.compile(r"([a-z][a-z0-9_]*)\.([a-z][a-z0-9_]*)")
PATCH_PATTERN = re.compile(r"[0-9]+(\.[0-9]+){2,3}[a-z]?")
MAX_QUOTE_LENGTH = 400
URL_PATTERN = re.compile(r"https?://\S+")  # a scheme, then something, and no whitespace
SOURCE_KEY_PATTERN = re.compile(r"\[(PN040|PN050|PN055|FORUM|REPOE|COE|(WIKI|DB):[A-Za-z0-9_%'().:-]+)\]")
CLAIMS_SUFFIX = ".yaml"


class RegistryError(ValueError):
    """A claims file or the claims folder is not valid."""


class UnknownRuleError(KeyError):
    """Code asked for a rule id that is not in the registry."""


class Confidence(StrEnum):
    """How sure a claim is."""

    STATED = "stated"  # a source says it in words (item text, patch notes, a wiki or poe2db page)
    MEASURED = "measured"  # a named community test
    OWNER = "owner"  # the owner's decision
    ASSUMED = "assumed"  # nobody stated it; an in-game check settles it


class FrozenMap(Mapping):
    """A read-only, hashable mapping: the form a YAML mapping takes in `Rule.value`."""

    def __init__(self, items: Mapping) -> None:
        self._items = dict(items)

    def __getitem__(self, key: Any) -> Any:
        return self._items[key]

    def __iter__(self) -> Iterator:
        return iter(self._items)

    def __len__(self) -> int:
        return len(self._items)

    def __hash__(self) -> int:
        return hash(frozenset(self._items.items()))

    def __repr__(self) -> str:
        return f"FrozenMap({self._items!r})"


def _freeze(value: Any) -> Any:
    """Mappings become `FrozenMap`, lists tuples and sets frozensets, all the way down."""
    if isinstance(value, dict):
        return FrozenMap({key: _freeze(item) for key, item in value.items()})
    if isinstance(value, list):
        return tuple(_freeze(item) for item in value)
    if isinstance(value, set):
        return frozenset(_freeze(item) for item in value)
    return value


class _UniqueKeyLoader(yaml.SafeLoader):
    """`safe_load` that refuses a mapping with a repeated key instead of keeping the last one."""

    def construct_mapping(self, node, deep=False):  # noqa: ANN001, ANN201
        if isinstance(node, yaml.MappingNode):
            seen = set()
            for key_node, _ in node.value:
                key = self.construct_object(key_node, deep=True)
                try:
                    repeated = key in seen
                    seen.add(key)
                except TypeError:  # an unhashable key: the parent class reports it
                    break
                if repeated:
                    raise yaml.constructor.ConstructorError(None, None, f"duplicate key {key!r}", key_node.start_mark)
        return super().construct_mapping(node, deep)


@dataclass(frozen=True)
class HistoryEntry:
    """What a claim said before a patch changed it. `held_until` is the last patch the old text or value held on."""

    held_until: str
    source: str
    quote: str
    statement: str | None = None
    value: Any = None


@dataclass(frozen=True)
class Rule:
    """One claim. `value` is frozen on load (mappings read-only, lists tuples), so a rule is hashable and cannot be changed."""

    id: str
    statement: str
    confidence: Confidence
    source: str
    patch: str
    date_read: date
    quote: str = ""
    question: str = ""  # an assumed claim: the open question it rests on
    in_game_check: str = ""  # an assumed claim: what to do in the game to settle it
    value: Any = None
    history: tuple[HistoryEntry, ...] = ()


REQUIRED_FIELDS = ("id", "statement", "confidence", "source", "patch", "date_read")
ALLOWED_FIELDS = (*REQUIRED_FIELDS, "quote", "question", "in_game_check", "value", "history")
HISTORY_REQUIRED_FIELDS = ("held_until", "source", "quote")
HISTORY_FIELDS = (*HISTORY_REQUIRED_FIELDS, "statement", "value")
_ASSUMED_WORDS = re.compile(r"\b(assumed|unknown|unverified)\b", re.IGNORECASE)


def patch_order_key(patch: str) -> tuple[tuple[int, ...], str]:
    """Sort key of a patch name: `0.5.5` and `0.5.5.0` are the same patch, `0.5.5h` follows `0.5.5`."""
    number = patch[:-1] if patch[-1].isalpha() else patch
    numbers = [int(part) for part in number.split(".")]
    return tuple(numbers + [0] * (4 - len(numbers))), patch[len(number) :]


def _check_text(field: str, value: object) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return f"{field} must be a non-empty string"
    if field == "quote" and len(value) > MAX_QUOTE_LENGTH:
        return f"quote must be a short quote of at most {MAX_QUOTE_LENGTH} characters, got {len(value)}"
    return None


def _check_confidence(value: object) -> str | None:
    allowed = [mark.value for mark in Confidence]
    if not isinstance(value, str) or value not in allowed:
        return f"confidence must be one of {', '.join(allowed)}, got {value!r}"
    return None


def _check_source(value: object) -> str | None:
    if isinstance(value, str) and (URL_PATTERN.fullmatch(value) or SOURCE_KEY_PATTERN.fullmatch(value)):
        return None
    return f"source must be a URL (https://...) or a source key such as [PN050] or [WIKI:Crafting], got {value!r}"


def _check_patch(value: object, field: str = "patch") -> str | None:
    if isinstance(value, float):
        return f"{field} {value!r} was read as a number; quote it, like \"{value}\""
    if not isinstance(value, str) or not PATCH_PATTERN.fullmatch(value):
        return f"{field} must be a quoted patch like \"0.5.5h\", got {value!r}"
    return None


def _check_date(value: object) -> str | None:
    if type(value) is not date:  # a datetime is a date subclass, and not accepted
        return f"date_read must be an unquoted YYYY-MM-DD date, got {value!r}"
    return None


_CHECKS = {
    "statement": lambda value: _check_text("statement", value),
    "confidence": _check_confidence,
    "source": _check_source,
    "patch": _check_patch,
    "date_read": _check_date,
}


def _check_id(value: object, family: str) -> str | None:
    match = ID_PATTERN.fullmatch(value) if isinstance(value, str) else None
    if match is None:
        return f"id must look like <family>.<name> in lowercase snake_case, got {value!r}"
    if match.group(1) != family:
        return f"id family {match.group(1)!r} must equal the file name {family + CLAIMS_SUFFIX!r}"
    return None


def _check_by_confidence(entry: dict) -> str | None:
    """What a claim of its confidence must and must not carry, or None when it is right."""
    confidence = Confidence(entry["confidence"])
    if confidence is Confidence.ASSUMED:
        for field in ("question", "in_game_check"):
            if field not in entry:
                return f"an assumed claim needs a {field}"
            problem = _check_text(field, entry[field])
            if problem is not None:
                return problem
        if "quote" in entry:
            return _check_text("quote", entry["quote"])
        return None
    if "quote" not in entry:
        return f"{'an' if confidence is Confidence.OWNER else 'a'} {confidence} claim needs a quote of its source"
    problem = _check_text("quote", entry["quote"])
    if problem is not None:
        return problem
    for field in ("question", "in_game_check"):
        if field in entry:
            return f"{field} belongs to an assumed claim only; this one is {confidence}"
    word = _ASSUMED_WORDS.search(entry["statement"])
    if word is not None:
        return f"the statement says {word.group(0)!r} but the claim is {confidence}; mark it assumed, or reword the statement"
    return None


def _check_keys(value: object, field: str = "value") -> str | None:
    """A mapping key that is not a string, anywhere in `value`, or None.

    YAML 1.1 reads a bare `on`, `yes` or `no` key as a boolean and `20` as a number, so `{on: rare}` would silently hold `True`.
    """
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                return f"{field} has the key {key!r} ({type(key).__name__}); every key must be a string (quote it, or rename it)"
            problem = _check_keys(item, field)
            if problem is not None:
                return problem
    if isinstance(value, list):
        for item in value:
            problem = _check_keys(item, field)
            if problem is not None:
                return problem
    return None


def _parse_history(history: object, patch: str, where: str) -> tuple[HistoryEntry, ...]:
    if not isinstance(history, list) or not history:
        raise RegistryError(f"{where}: history must be a non-empty list of entries")
    parsed: list[HistoryEntry] = []
    for number, item in enumerate(history, start=1):

        def fail(problem: str) -> RegistryError:
            return RegistryError(f"{where}: history entry #{number}: {problem}")

        if not isinstance(item, dict):
            raise fail(f"a history entry must be a mapping, got {type(item).__name__}")
        unknown = sorted(str(key) for key in item if key not in HISTORY_FIELDS)
        if unknown:
            raise fail(f"unknown key {', '.join(unknown)} (allowed: {', '.join(HISTORY_FIELDS)})")
        for field in HISTORY_REQUIRED_FIELDS:
            if field not in item:
                raise fail(f"missing required field {field}")
        if "statement" not in item and item.get("value") is None:
            raise fail("give the old statement or the old value (or both)")
        checks = {
            "held_until": lambda value: _check_patch(value, "held_until"),
            "source": _check_source,
            "quote": lambda value: _check_text("quote", value),
        }
        if "statement" in item:
            checks["statement"] = lambda value: _check_text("statement", value)
        for field, check in checks.items():
            problem = check(item[field])
            if problem is not None:
                raise fail(problem)
        if parsed and patch_order_key(item["held_until"]) <= patch_order_key(parsed[-1].held_until):
            raise fail(f"held_until {item['held_until']} must be later than the entry before it: list the history oldest first")
        if patch_order_key(item["held_until"]) > patch_order_key(patch):
            raise fail(f"held_until {item['held_until']} must not be later than the claim's patch {patch}")
        parsed.append(
            HistoryEntry(
                held_until=item["held_until"],
                source=item["source"],
                quote=item["quote"],
                statement=item.get("statement"),
                value=_freeze(item.get("value")),
            )
        )
    return tuple(parsed)


def _parse_entry(entry: object, number: int, file_name: str, seen: set[str]) -> Rule:
    family = file_name.removesuffix(CLAIMS_SUFFIX)
    where = f"{file_name}: entry #{number}"
    if not isinstance(entry, dict):
        raise RegistryError(f"{where}: an entry must be a mapping, got {type(entry).__name__}")
    if isinstance(entry.get("id"), str):
        where = f"{file_name}: rule {entry['id']}"

    def fail(problem: str) -> RegistryError:
        return RegistryError(f"{where}: {problem}")

    unknown = sorted(str(key) for key in entry if key not in ALLOWED_FIELDS)
    if unknown:
        raise fail(f"unknown key {', '.join(unknown)} (allowed: {', '.join(ALLOWED_FIELDS)})")
    for field in REQUIRED_FIELDS:
        if field not in entry:
            raise fail(f"missing required field {field}")
    problem = _check_id(entry["id"], family)
    if problem is None:
        for field, check in _CHECKS.items():
            problem = check(entry[field])
            if problem is not None:
                break
    if problem is None:
        problem = _check_by_confidence(entry)
    if problem is None:
        problem = _check_keys(entry.get("value"))
    if problem is None:
        for number, item in enumerate(entry.get("history") or [], start=1):
            problem = _check_keys(item.get("value") if isinstance(item, dict) else None, f"history entry #{number} value")
            if problem is not None:
                break
    if problem is not None:
        raise fail(problem)
    if entry["id"] in seen:
        raise fail("duplicate id, it is already used by an earlier entry")
    seen.add(entry["id"])
    fields = {**entry, "confidence": Confidence(entry["confidence"])}
    if "value" in fields:
        fields["value"] = _freeze(fields["value"])
    if "history" in fields:
        fields["history"] = _parse_history(fields["history"], entry["patch"], where)
    return Rule(**fields)


def _parse_file(text: str, file_name: str, seen: set[str]) -> list[Rule]:
    loader = _UniqueKeyLoader(text)
    try:
        data = loader.get_single_data()
    except (yaml.YAMLError, ValueError) as error:  # ValueError: a date such as 2026-02-30
        raise RegistryError(f"{file_name}: invalid YAML: {error}") from error
    finally:
        loader.dispose()
    if not isinstance(data, dict) or "rules" not in data:
        raise RegistryError(f"{file_name}: the top level must be a mapping with a `rules` key")
    if set(data) != {"rules"}:
        extra = sorted(str(key) for key in data if key != "rules")
        raise RegistryError(f"{file_name}: unknown top-level key {', '.join(extra)}")
    if not isinstance(data["rules"], list) or not data["rules"]:
        raise RegistryError(f"{file_name}: `rules` must be a non-empty list")
    return [_parse_entry(entry, number, file_name, seen) for number, entry in enumerate(data["rules"], start=1)]


def load_registry(directory: Path | None = None) -> Mapping[str, Rule]:
    """Read and validate every claims file; return a read-only mapping from id to rule.

    Without an argument it reads the PoE2 claims shipped inside this package (through `importlib.resources`, so it works from an
    installed wheel). Files are read in name order.
    """
    folder = directory if directory is not None else files("crafting_system_poe2.rules") / "claims"
    try:
        children = sorted(folder.iterdir(), key=lambda child: child.name)
    except OSError as error:
        raise RegistryError(f"cannot read the claims folder {folder.name!r}: {error}") from error
    claim_files = [child for child in children if child.is_file()]
    stray = [child.name for child in claim_files if not child.name.endswith(CLAIMS_SUFFIX)]
    if stray:
        raise RegistryError(f"the claims folder may hold only {CLAIMS_SUFFIX} files, found: {', '.join(stray)}")
    if not claim_files:
        raise RegistryError(f"no {CLAIMS_SUFFIX} files in the claims folder {folder.name!r} (is the package data missing?)")
    rules: dict[str, Rule] = {}
    seen: set[str] = set()
    for child in claim_files:
        try:
            text = child.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as error:
            raise RegistryError(f"{child.name}: cannot read the file as UTF-8: {error}") from error
        for rule in _parse_file(text, child.name, seen):
            rules[rule.id] = rule
    return MappingProxyType(rules)


@cache
def _default_registry() -> Mapping[str, Rule]:
    return load_registry()


def get_rule(rule_id: str) -> Rule:
    """The PoE2 rule with this id from the shipped PoE2 registry (loaded once). Call it with a string literal."""
    return rule_by_id(rule_id)


def rule_by_id(rule_id: str) -> Rule:
    """The PoE2 rule with this id, for code that holds the id in a variable."""
    try:
        return _default_registry()[rule_id]
    except KeyError:
        raise UnknownRuleError(f"unknown PoE2 rule id {rule_id!r}") from None


def rules_by_confidence() -> Mapping[Confidence, tuple[Rule, ...]]:
    """The shipped PoE2 rules grouped by their confidence mark, each group in id order."""
    registry = _default_registry()
    return MappingProxyType(
        {mark: tuple(registry[key] for key in sorted(registry) if registry[key].confidence is mark) for mark in Confidence}
    )
