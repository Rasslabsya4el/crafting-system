"""A group of methods the caller names to be searched first: the method hint (#1927; OR-39, OR-40, OR-46, OR-59).

A hint is a list of methods in the words of the run's methods setting (kinds of the catalog such as `exalted-orb`, or labels of single
actions such as "Essence of Insanity"): the methods of a stored route of the same item, or the user's own choice. With a hint the planner's
entry (`_entry.plan_target`) searches that group alone first, under the share of the craft's time this module states (`HINT_SHARE`), and
tells its plan as the run's first plan; then it runs the usual search over every method in the time left, the same search a run with no
hint makes (its own groups and growth, nothing of it narrowed or seeded by the hint), and answers with the cheaper of the two plans,
saying which gave it and what the other cost (`hint_record`). A hint never narrows the search: the usual search still holds every method
(OR-46, the all-methods bar). A plan that comes from the hint's group is never said to be proved (OR-59): it is proved, at most, over the
methods of that group (`_proof_words`).

What the hint may name is checked before anything is searched (`check_hint`), each fault by name: a method the catalog does not know for
this item, a known method the model offers nothing of on this item (its filters leave it out), a method none of whose offers has a price, and a method the run's own methods setting leaves out (with no setting, a method
offered only when a setting names it, such as a deferred kind): the hint would otherwise make the answer use a method the run may not.
"""

from __future__ import annotations

import math
from collections.abc import Sequence

from crafting_system.abstraction import Goal
from crafting_system.actions import kinds
from crafting_system.data import GameData
from crafting_system.prices import PriceFile
from crafting_system.targets import Target

from . import _limits
from ._finish import split_names
from ._limits import Limit
from ._offers import LOCK_KIND, offers_for, price_offers
from ._plan import PlanError

# The share of the craft's time (the second time limit when the run has one, else its first) the hint's group may take before the usual
# search starts (#1927). Half: a hint's group of a few methods that finishes in a minute (R04's and R24's guide groups, 1 minute) gives its
# time back at once, while a group whose search is long still gets time to finish where the craft's time allows it (R17's guide group needs
# 94 minutes: half of the launch's 4-hour limit holds it, a smaller share would cut it to a plan not proved even over its group); and the
# usual search keeps at least the other half, so a hint costs a craft whose usual search wins at most half of its time. A setting of the
# run (`PlanSettings.hint_share`), never a constant sized for one machine (OR-40).
HINT_SHARE = 0.5

KEPT, BEATEN = _limits.HINT_KEPT, _limits.HINT_BEATEN  # `Limit.what` of `hint_record`: the answer is the hint's group's plan, or the usual search's


def hint_names(hint: Sequence[str]) -> tuple[str, ...]:
    """The hint's names, stripped and each once, in the order given; raises `PlanError` for a hint that names nothing or is no list of names."""
    if isinstance(hint, str) or not hint or not all(isinstance(name, str) and name.strip() for name in hint):
        raise PlanError(f"a method hint names at least one method (a kind such as exalted-orb, or the label of one action), got {str(hint)[:80]!r}")
    return tuple(dict.fromkeys(name.strip() for name in hint))


def check_hint(
    data: GameData, target: Target, prices: PriceFile, hint: Sequence[str], methods: Sequence[str] | None, price_source: str
) -> tuple[str, ...]:
    """The hint's names, once each, after the checks of the module's text; raises `PlanError` naming each method refused and why."""
    names = hint_names(hint)
    mod_names, _ = split_names(data, target.start_item, list(names)) if target.sockets is not None else (list(names), None)
    asked = [name for name in mod_names if name != LOCK_KIND]
    if LOCK_KIND in names and (methods is None or LOCK_KIND not in methods):
        raise PlanError(_outside([LOCK_KIND]))
    opt_in = {entry.name for entry in kinds(planner_only=True) if entry.opt_in}
    deferred = [name for name in asked if (name in opt_in and methods is None) or (methods is not None and name in _kind_names() and name not in methods)]
    if deferred:
        raise PlanError(_outside(deferred))
    if not asked:
        return names
    try:
        listed = offers_for(data, Goal.from_target(target), target.base_id, target.start_item, asked)
    except ValueError as error:
        raise PlanError(f"the method hint cannot be used: {error}") from error
    priced, dropped = price_offers(listed.offers, prices, price_source)

    def bears(name: str, label: str, kind: str) -> bool:
        return name == label or name == kind

    empty = [name for name in asked if not any(bears(name, offer.label, offer.kind) for offer in listed.offers)]
    if empty:  # a known method the model offers nothing of on this item (its filters leave it out): the group would not hold it
        raise PlanError(f"the method hint names methods the planner offers nothing of on this item: {', '.join(empty)}")
    unpriced = []
    for name in asked:
        if any(bears(name, entry.label, entry.offer.kind) for entry in priced):
            continue
        missing = sorted({part for drop in dropped if bears(name, drop.label, drop.kind) for part in drop.missing})
        if missing:
            unpriced.append(f"{name} (no price for {', '.join(missing)})")
    if unpriced:
        raise PlanError(f"the method hint names methods with no price in this run's prices: {'; '.join(unpriced)}")
    if methods is None:
        outside = [name for name in asked if any(bears(name, entry.label, entry.offer.kind) and entry.offer.kind in opt_in for entry in priced)]
    else:
        allowed = set(methods)
        outside = [
            name for name in asked
            if any(bears(name, entry.label, entry.offer.kind) and entry.label not in allowed and entry.offer.kind not in allowed for entry in priced)
        ]  # fmt: skip
    if outside:
        raise PlanError(_outside(outside))
    return names


def _kind_names() -> set[str]:
    return {entry.name for entry in kinds()}


def _outside(names: Sequence[str]) -> str:
    return f"the method hint names {', '.join(names)}, which this run's methods setting does not offer; a hint never adds a method to the run"


def hint_seconds(craft_seconds: float | None, share: float) -> float | None:
    """The seconds the hint's group may take: `share` of the craft's seconds (None: no time net, the group runs to its end). Raises
    `PlanError` for a share that is not above zero and below one: the usual search must keep some of the craft's time."""
    if isinstance(share, bool) or not isinstance(share, (int, float)) or not (math.isfinite(share) and 0 < share < 1):
        raise PlanError(f"the share of the craft's time a method hint may take is a number above 0 and below 1, got {str(share)[:40]!r}")
    return None if craft_seconds is None else craft_seconds * share


def _chaos(value: float) -> str:
    return f"{value:,.2f} Chaos"


def hint_record(names: Sequence[str], kept: bool, hint_cost: float | None, hint_said: str, usual_cost: float | None, usual_said: str) -> Limit:
    """The record the answer carries when a hint was given: which of the two searches gave the plan and what the other's best plan cost.
    `hint_said` / `usual_said` say how each ended when it gave no plan."""
    group = f"the group of methods {', '.join(names)}"
    first = f"its plan cost {_chaos(hint_cost)}" if hint_cost is not None else f"it gave no plan ({hint_said})"
    then = f"its best plan cost {_chaos(usual_cost)}" if usual_cost is not None else f"it gave no plan ({usual_said})"
    if kept:
        end = "so the plan of the group searched first is kept" if usual_cost is not None else "so the plan of the group searched first is the answer"
    else:
        end = "so its plan is kept" if hint_cost is not None else "so its plan is the answer"
    why = f"this run was asked to search {group} first, and {first}; then the search over every method ran in the time left, and {then}; {end}"
    guarantee = (
        "The search over every method ran after the group searched first with none of its methods left out; a plan of that group is proved, "
        "at most, over that group's own methods, never over every method."
    )
    return Limit(_limits.HINT, KEPT if kept else BEATEN, why, guarantee)
