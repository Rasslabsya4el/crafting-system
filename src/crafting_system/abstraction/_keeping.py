"""Whether a pattern model built on one abstraction serves a round of other offers (#2051, board #1434 H94).

The planner's growth (`planner._rounds`, `planner._kept`) builds one pattern model a round. Most rounds offer what the round before offered and
a few offers more or fewer, and their abstraction keeps the same kind of state; their model is then the kept one with the new offers built in
(`PatternBuilder.extend`) and the dropped ones masked. Whether that holds is decided here, by the abstraction, from what it produces: never from
a list of names held by the caller, which goes stale without a sound when a setting is added (the shadow harness's `KIND_FLAGS`).

The kept abstraction `kept` serves a round whose own abstraction is `round` when enabling the round's actions on it changes no key and no
kernel it made. Two abstractions are made afresh for the test, `mine` with the kept one's actions and `joined` with the union of both action
sets and the round's settings (goal, item, metamods, readings), and they must produce the same:

* settings: every attribute either constructor derived (from the goal, the item and the actions) that has value equality: a bool, a set, a
  number, a mapping of values. An object with no value equality is a helper or a memo (the kinds, the type numbers, the caches), not a
  setting; the action lists are what differs by design. The same for the kinds (`Kinds`) of every influence set the kept one met, but for
  the memo of the actions' reads and the families an action names (`Kinds._distinct`), which only `Kinds.of` reads, so it is judged by
  what `of` gives (a family no pool mod has, a bench metamod's, changes no kind: R20's round 3, R04's round 6);
* kinds: `Kinds.of` of every ordinary mod of the data, in each of those influence sets;
* the pattern's universe of each of those influence sets (`_pattern._Universe`): its relevant slots, its pure junk types and classes, and the
  families only veiled actions name (they depend on the enabled actions, #828).

Equal, the verdict is `SAME` when the round's own abstraction made afresh also equals `mine` (the round's states are the kept ones), and `FINER`
when it does not (the kept one tells apart more than the round needs, say a fracture an earlier round offered; the round then runs on the kept
one, an exact model of its offers on finer states, so its bound and its plan are those of its offers). Anything else is `None` with the first
difference: a metamod, a pool weight, a draw level or an implicit changes the kind of mods the kept states hold.
"""

from collections.abc import Iterable, Mapping, Sequence
from typing import NamedTuple

from crafting_system.actions import Action, OutOfScopeError

from ._kernel import Abstraction
from ._pattern import Pattern

SAME = "same"
FINER = "finer"
_SKIP_ABSTRACTION = frozenset({"_actions", "_made_with"})  # the actions themselves: what differs by design
# `actions` as above; `_reads` the memo of each action's reads; `_distinct` read by `of` alone (`_listed_families`, the family types), so it is
# judged by the kinds `of` gives
_SKIP_KINDS = frozenset({"actions", "_reads", "_distinct"})
_UNIVERSE = ("relevant", "pure", "classes", "folded")  # what a universe holds (`_Universe.__init__`): its slots and classes


class Keeping(NamedTuple):
    """The verdict of `keeps`: `SAME`, `FINER` or None (the kept model cannot be mapped), and the first difference for None."""

    verdict: str | None
    why: str = ""


def fresh(like: Abstraction, actions: Iterable[Action]) -> Abstraction:
    """A new abstraction with the settings `like` was made with and `actions` enabled; the caller's public switches (bools set after it was made:
    `share_items`, `imprints_worth_saving`, ...) are copied, since they are not the actions'."""
    _, metamods, enchantment, reading, allow_inputs, weights = like._made_with
    made = Abstraction(
        like.data, like.goal, like.base_id, like.item_level, tuple(actions), metamods=metamods, enchantment=enchantment, reading=reading,
        allow_inputs=allow_inputs, weights=weights, alike=like._alike,
    )  # fmt: skip
    for name, value in vars(like).items():
        if not name.startswith("_") and isinstance(value, bool):
            setattr(made, name, value)
    return made


def _valued(value) -> bool:
    return type(value).__eq__ is not object.__eq__


def _same(a, b) -> bool:
    """Equal as settings: containers element by element, two helpers of one type alike (they are no setting), any other value by `==`."""
    if a is b:
        return True
    if isinstance(a, Mapping) and isinstance(b, Mapping):
        return a.keys() == b.keys() and all(_same(a[k], b[k]) for k in a)
    if isinstance(a, (tuple, list)) and isinstance(b, (tuple, list)):
        return type(a) is type(b) and len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b))
    if not (_valued(a) and _valued(b)):
        return type(a) is type(b)
    try:
        return bool(a == b)
    except Exception:  # a value whose `==` is not a truth (an array): unequal unless the same object
        return False


def _settings(a, b, skip: frozenset[str]) -> str | None:
    """The first attribute of `a` and `b` (each made afresh) that differs as a setting, None when none does."""
    missing = object()
    for name in sorted(set(vars(a)) | set(vars(b))):
        if name in skip:
            continue
        if not _same(getattr(a, name, missing), getattr(b, name, missing)):
            return name
    return None


def _of(kinds, mod):
    try:
        return kinds.of(mod)
    except Exception as error:  # noqa: BLE001  (a mod the kinds refuse: refused alike, or not)
        return type(error)


def _differ(a: Abstraction, b: Abstraction, influences: Sequence[frozenset]) -> str | None:
    """Why `a` and `b` (made afresh) do not produce the same states, None when they do."""
    if (name := _settings(a, b, _SKIP_ABSTRACTION)) is not None:
        return f"the abstraction's {name}"
    try:
        pa, pb = Pattern(a), Pattern(b)
    except OutOfScopeError as error:
        return f"no pattern: {error}"
    mods = [mod for mod in a.data.mods.values() if mod.domain != "crafted"]
    for each in influences:
        ka, kb = a._context(each).kinds, b._context(each).kinds
        if (name := _settings(ka, kb, _SKIP_KINDS)) is not None:
            return f"the kinds' {name}" + (f" (influences {sorted(each)})" if each else "")
        for mod in mods:
            if _of(ka, mod) != _of(kb, mod):
                return f"the kind of {mod.id}: {_of(ka, mod)} -> {_of(kb, mod)}"
        ua, ub = pa.universe(each), pb.universe(each)
        for name in _UNIVERSE:
            if not _same(getattr(ua, name), getattr(ub, name)):
                return f"the universe's {name}" + (f" (influences {sorted(each)})" if each else "")
    return None


def met(abstraction: Abstraction) -> list[frozenset]:
    """The influence sets `abstraction` made kinds for, in the order it made them (the plain one first): those its states may hold."""
    return [frozenset(), *(each for each in abstraction._contexts if each)]


def keeps(kept: Abstraction, round_: Abstraction) -> Keeping:
    """Whether `kept`, with the actions of `round_` enabled, keeps every key and kernel it made (see the module text)."""
    union = tuple(dict.fromkeys((*kept._actions, *round_._actions)))
    influences = met(kept)
    why = _differ(fresh(kept, kept._actions), fresh(round_, union), influences)  # each comparison on new ones: a comparison fills their memos
    if why is not None:
        return Keeping(None, why)
    return Keeping(SAME if _differ(fresh(kept, kept._actions), fresh(round_, round_._actions), influences) is None else FINER)


def enable(abstraction: Abstraction, actions: Iterable[Action]) -> int:
    """Enable `actions` on `abstraction`, which `keeps` showed changes no key or kernel it made: the actions it lets through grow, nothing else
    (its kinds, of every influence set, list them too). Returns how many were new."""
    new = tuple(action for action in dict.fromkeys(actions) if action not in abstraction._actions)
    if not new:
        return 0
    abstraction._actions = abstraction._actions + new
    abstraction._made_with = (abstraction._actions, *abstraction._made_with[1:])
    kinds = {id(context.kinds): context.kinds for context in abstraction._contexts.values()}
    kinds[id(abstraction._kinds)] = abstraction._kinds
    for each in kinds.values():
        each.actions = (*each.actions, *(action for action in new if action not in each.actions))
    return len(new)
