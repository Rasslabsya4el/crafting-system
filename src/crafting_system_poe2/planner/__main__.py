"""`python -m crafting_system_poe2.planner TARGET PRICES [--start FILE] [--[no-]desecration] [--[no-]fracturing]
[--[no-]replacing-essences] [--memory-mb N] [--seconds N]`: print a PoE2 plan (#2035).

The command only reads its arguments and prints: the plan is `plan_target`'s (`entry.py`), its words `text.py`'s.

    TARGET   a target file (below), or the name of a reference target (`targets.REFERENCE_TARGETS`, e.g. poe2-r01-movement-speed-boots)
    PRICES   a price file (`prices.price_file`, written by `python -m crafting_system_poe2.prices`)
    --start FILE    begin at an item bought with mods on it, at the price the file states (`start.BoughtStart`, #2016); without it the
                    plan begins at a normal base priced from the price file
    --desecration, --fracturing, --replacing-essences (and --no-... of each)
                    offer, or not, the goods of `plan_target`'s `desecration`, `fracturing` and `replacing_essences`: the bones,
                    the reveal and Omen of Light; the Fracturing Orb; the Perfect and Corrupted essences. Without the option,
                    `plan_target`'s default stands. A plan names the option of each group it left out (`text.ASKING_OPTIONS`, #2056)
    --seconds N     the run's time limit; --memory-mb N its memory limit. Without them, the planner settings of this machine
                    (`limits.machine_budget`, the `[planner]` table of `crafting.toml`; OR-40)

The game data is the pinned export in the cache (`data.load_game_data`, `CRAFTING_CACHE_DIR`; `python -m crafting_system_poe2.data
fetch` fills it). Exit 0 with a plan, 1 with a refusal (its reason printed), 2 on bad arguments or a file that cannot be read.

The package had no file format for a target or a bought start before this command; these are the smallest ones (#2035), JSON:

    target: {"base": "Tasalian Greaves", "item_level": 82, "rarity": "rare",
             "requirements": [{"groups": ["MovementVelocity"]}, {"groups": ["ChaosResistance"], "worst_tier": 3}],
             "raised": {"prefix": 0, "suffix": 0, "crafted": 0, "tags": []}}
    start:  {"base": "Tasalian Greaves", "item_level": 82, "rarity": "magic",
             "mods": ["MovementVelocity6", {"id": "ColdResist8", "fractured": true}], "unrevealed": ["suffix"],
             "quality": {"percent": 20, "catalyst": null}, "raised": {...},
             "price": {"exalted": 20, "source": "a trade listing read on 2026-12-04"}}

A base is its id or English name; a requirement's `worst_tier` left out is the top tier the item level allows (OR-1), `ladder` names
a ladder where a group has several; `raised`, `unrevealed` and `quality` may be left out. A key the format does not have is refused.
"""

import argparse
import json
import sys
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any, TextIO

from crafting_system_poe2.data import GameData, load_game_data
from crafting_system_poe2.items import ExplicitMod, LimitRaise, Quality
from crafting_system_poe2.prices.price_file import load_price_file
from crafting_system_poe2.targets import REFERENCE_TARGETS, Requirement, Target, TargetError

from .entry import PlanRefused, plan_target
from .limits import machine_budget
from .offers import StatedPrice
from .start import BoughtStart
from .text import plan_text, refusal_text

PLAN, REFUSED, BAD_ARGUMENTS = 0, 1, 2
MAX_QUALITY = 100  # a file's quality above it is a typo; whether the item may hold it is the item model's check (`Item.validate`)

_TARGET_KEYS = {"base", "item_level", "rarity", "requirements", "raised"}
_REQUIREMENT_KEYS = {"groups", "worst_tier", "ladder"}
_RAISE_KEYS = {"prefix", "suffix", "crafted", "tags"}
_START_KEYS = {"base", "item_level", "rarity", "mods", "unrevealed", "quality", "raised", "price"}
_MOD_KEYS = {"id", "fractured", "crafted", "desecrated"}
_ASKING = {  # `plan_target`'s options for goods offered only when asked, each with its goods in words (#2056)
    "desecration": "the bones, the reveal and Omen of Light",
    "fracturing": "the Fracturing Orb",
    "replacing_essences": "the Perfect and Corrupted essences",
}


class FileError(ValueError):
    """A target or start file that cannot be read; the message names the file and what is wrong."""


def main(argv: Sequence[str] | None = None, *, data: GameData | None = None, out: TextIO | None = None) -> int:
    """Run the command on `argv` (the process's own without it) and print to `out` (standard output without it). `data` is the
    game data; without it, the pinned export in the cache."""
    if out is None:
        out = sys.stdout
        if hasattr(out, "reconfigure"):  # a mod's text and "·" print on a Windows console too (OR-57)
            out.reconfigure(encoding="utf-8")
    parser = _parser()
    args = parser.parse_args(argv)
    try:
        target = load_target(args.target)
        prices = load_price_file(Path(args.prices))
        start = None if args.start is None else load_start(Path(args.start))
    except (OSError, ValueError) as error:  # a FileError, a TargetError and a bad price file are ValueErrors
        parser.exit(BAD_ARGUMENTS, f"{parser.prog}: error: {error}\n")
    budget = machine_budget()
    if args.seconds is not None:
        budget = replace(budget, seconds=args.seconds)
    if args.memory_mb is not None:
        budget = replace(budget, memory_mb=args.memory_mb)
    if data is None:
        try:
            data = load_game_data()
        except Exception as error:  # a missing, changed or malformed export: no plan can be made, and the reason says so
            print(*refusal_text(f"the pinned PoE2 game data cannot be read ({error}); python -m crafting_system_poe2.data fetch "
                                "fills the cache"), sep="\n", file=out)  # fmt: skip
            return REFUSED
    try:
        asked = {name: getattr(args, name) for name in _ASKING if getattr(args, name) is not None}  # absent: `plan_target`'s default
        plan = plan_target(target, prices, data, budget=budget, start=start, **asked)
    except PlanRefused as refused:
        print(*refusal_text(str(refused)), sep="\n", file=out)
        return REFUSED
    print(*plan_text(plan, data), sep="\n", file=out)
    return PLAN


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m crafting_system_poe2.planner",
        description="Print the PoE2 planner's plan for a target at a price file.",
    )
    parser.add_argument("target", help="a target file (JSON) or the name of a reference target: " + ", ".join(REFERENCE_TARGETS))
    parser.add_argument("prices", help="a price file (JSON, python -m crafting_system_poe2.prices)")
    parser.add_argument("--start", metavar="FILE", help="an item bought with mods on it to begin at, with its price (JSON)")
    for name, goods in _ASKING.items():
        option = "--" + name.replace("_", "-")
        parser.add_argument(option, action=argparse.BooleanOptionalAction, help=f"use {goods}, or not (default: the planner's)")
    parser.add_argument("--memory-mb", type=_positive, metavar="N", help="the run's memory limit in MB (default: this machine's)")
    parser.add_argument("--seconds", type=_positive, metavar="N", help="the run's time limit in seconds (default: this machine's)")
    return parser


def _positive(text: str) -> float:
    try:
        value = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text!r} is not a number") from None
    if not value > 0 or value == float("inf"):
        raise argparse.ArgumentTypeError(f"{text!r} is not a number above zero")
    return value


def load_target(name: str) -> Target:
    """The target of a file, or the reference target of that name; `FileError` or `TargetError` with what is wrong."""
    path = Path(name)
    if not path.exists() and name in REFERENCE_TARGETS:
        return REFERENCE_TARGETS[name]
    document = _document(path)
    where = str(path)
    _keys(document, _TARGET_KEYS, {"base", "item_level", "rarity", "requirements"}, where)
    raw = document["requirements"]
    if not isinstance(raw, list):
        raise FileError(f"{where}: requirements must be a list")
    requirements = []
    for index, requirement in enumerate(raw):
        at = f"{where}: requirement {index}"
        _keys(requirement, _REQUIREMENT_KEYS, {"groups"}, at)
        groups = requirement["groups"]
        if not isinstance(groups, list) or not all(isinstance(group, str) for group in groups):
            raise FileError(f"{at}: groups must be a list of mod group names")
        try:
            requirements.append(Requirement(tuple(groups), requirement.get("worst_tier"), requirement.get("ladder")))
        except TargetError as error:
            raise FileError(f"{at}: {error}") from error
    try:
        return Target(
            _text(document["base"], f"{where}: base"), document["item_level"], document["rarity"], tuple(requirements),
            _raise(document.get("raised"), f"{where}: raised"),
        )  # fmt: skip
    except TargetError as error:
        raise FileError(f"{where}: {error}") from error


def load_start(path: Path) -> BoughtStart:
    """The bought start of a file; `FileError` with what is wrong."""
    document = _document(path)
    where = str(path)
    _keys(document, _START_KEYS, {"base", "item_level", "rarity", "mods", "price"}, where)
    mods = document["mods"]
    if not isinstance(mods, list):
        raise FileError(f"{where}: mods must be a list")
    explicit = []
    for index, mod in enumerate(mods):
        if isinstance(mod, str):
            explicit.append(ExplicitMod(mod))
            continue
        at = f"{where}: mod {index}"
        _keys(mod, _MOD_KEYS, {"id"}, at)
        marks = {mark: mod.get(mark, False) for mark in ("fractured", "crafted", "desecrated")}
        if not all(isinstance(value, bool) for value in marks.values()):
            raise FileError(f"{at}: fractured, crafted and desecrated are true or false")
        explicit.append(ExplicitMod(_text(mod["id"], f"{at}: id"), **marks))
    price = document["price"]
    _keys(price, {"exalted", "source"}, {"exalted", "source"}, f"{where}: price")
    quality = document.get("quality", {})
    _keys(quality, {"percent", "catalyst"}, set(), f"{where}: quality")
    percent, catalyst = quality.get("percent", 0), quality.get("catalyst")
    if type(percent) is not int or not 0 <= percent <= MAX_QUALITY:
        raise FileError(f"{where}: quality percent must be a whole number from 0 to {MAX_QUALITY}, not {percent!r}")
    if catalyst is not None and not isinstance(catalyst, str):
        raise FileError(f"{where}: quality catalyst must be a tag name or null")
    item_level = document["item_level"]
    if type(item_level) is not int:
        raise FileError(f"{where}: item_level must be a whole number")
    try:
        return BoughtStart(
            _text(document["base"], f"{where}: base"), item_level, document["rarity"], tuple(explicit),
            StatedPrice(price["exalted"], _text(price["source"], f"{where}: price source")),
            unrevealed=tuple(document.get("unrevealed", ())),
            quality=Quality(percent, catalyst),
            raised=_raise(document.get("raised"), f"{where}: raised"),
        )  # fmt: skip
    except (TypeError, ValueError) as error:
        raise FileError(f"{where}: {error}") from error


def _document(path: Path) -> Any:
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError as error:
        raise FileError(f"{path}: cannot be read: {error.strerror or error}") from error
    try:
        return json.loads(text)
    except (json.JSONDecodeError, RecursionError) as error:  # a nesting too deep for the reader is not a target either
        raise FileError(f"{path}: not valid JSON: {error}") from error


def _keys(document: Any, allowed: set[str], needed: set[str], where: str) -> None:
    if not isinstance(document, dict):
        raise FileError(f"{where}: must be a JSON object")
    unknown = sorted(set(document) - allowed)
    if unknown:
        raise FileError(f"{where}: unknown key {unknown[0]!r} (the keys are {', '.join(sorted(allowed))})")
    missing = sorted(needed - set(document))
    if missing:
        raise FileError(f"{where}: missing key {missing[0]!r}")


def _text(value: Any, where: str) -> str:
    if not isinstance(value, str):
        raise FileError(f"{where} must be a string")
    return value


def _raise(raw: Any, where: str) -> LimitRaise:
    if raw is None:
        return LimitRaise()
    _keys(raw, _RAISE_KEYS, set(), where)
    try:
        return LimitRaise(raw.get("prefix", 0), raw.get("suffix", 0), raw.get("crafted", 0), frozenset(raw.get("tags", ())))
    except Exception as error:  # a negative raise, an unknown tag: the item model's own error
        raise FileError(f"{where}: {error}") from error


if __name__ == "__main__":
    sys.exit(main())
