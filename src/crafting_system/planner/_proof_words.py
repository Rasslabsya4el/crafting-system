"""The one sentence that says how sure a plan is, in a player's words (#1576, OR-59): the route page's "How sure" and "Against the guide"
lines, the text report's "Proof:" line and the JSON's `proof` say it from here, word for word, and nothing else words the answer's proof
(#2147: the page no longer rewords it). The sentence names no count of the planner's crafts (a player has no meaning for "all 10,873
crafts"): what was considered is said by the methods, and the methods searched to the end are named here too (`searched_methods`, by their
game names, `method_name`), so the page's "Other ways, searched to the end", the text report's "Methods searched to the end" and the JSON's
`proof.methods_searched` name them the same. The counts stay as figures of the JSON (`actions_open`, `actions_tried_together`).

Four cases, no more:

* **Proved** (`PROVED`): the search held every action open to the craft together and finished, and its plan is proved within 1% of the
  cheapest (`budget.PROOF_GAP`; exact when the gap is 0). Only then does the sentence say "proved" without a qualifier.
* **Best found, not proved** (`BEST_FOUND`): any other plan, and always the plan of a group of methods the caller named to be searched
  first (a method hint, `_hint`, #1927), which is proved at most over that group's methods, and always the plan of a run whose methods
  setting left methods out (`PlanSettings.methods`, `--methods`, the site's `methods.allowed`, a reference that names its methods: the
  limits "Not offered" and "Offered only as named", #2090), which is proved at most over the methods it was asked to use, and says so. A
  search that ran out of time or memory says so, and that the methods it did not check to the end are listed. With a guide's route, its
  cost beside the plan's (`ProofWords.against`).
* **No plan** (`NO_PLAN`): the search stopped before any plan reached the target; that is not a proof that none does (OR-33).
* **No usable plan** (`NO_USABLE`, #1628): the search ended with a plan one of whose steps expects more uses than the run's setting
  (`_usable`, OR-12's stop-and-say-so net): the answer is no plan, and the sentence gives that plan's cost, the step, its uses and what was
  considered (`unusable_words`).

`tried_together` (a figure, not words): the most actions of a group of methods that finished with the plan in hand, from the group whose
plan the run ended with on; a group that finished early because it could not beat the plan counts, a group that showed only that its methods
alone do not reach the target does not (it did not hold the plan's actions).

The rule (OR-59, owner 2026-11-24): a craft is shown as proved only when the plan is proved within 1% over every method; otherwise "best plan
found, not proved", what was considered, and the cost against the guide. The words carry no search term (round, bound, key, envelope); "a group
of methods" is the most technical phrase they use.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

from crafting_system.actions import DRAW_LABEL
from crafting_system.budget import PROOF_GAP

from . import _limits
from ._envelope_plan import SOLVE_WITHIN_HEAD, certificate_gap
from ._limits import kind_title
from ._offers import RESTART
from ._rounds import BEATEN, CLOSED, NONE, WITHIN

PROVED, BEST_FOUND, NO_PLAN = "proved", "best found, not proved", "no plan"
HELD = "the search goes on: this is the plan it holds so far, told before its answer"  # the search record of a plan told meanwhile (#1759)
NO_USABLE = "no usable plan"  # the search ended with a plan no player would follow (`_usable`, #1628)
NO_PLAN_SENTENCE = (
    "No plan found: the search stopped before it found any way to reach the target. That does not mean there is none; a longer run may find one."
)
OUT_OF_TIME = "ran out of time or memory"  # the reason of a search a time or memory net stopped, in its sentences (#2014)
_SAME = 1e-9  # two costs of a round's plan and the plan shown read the same within this share
_ALLOWS = re.compile(r"the gap this run allows is ([0-9.]+)%")
_AT_MOST = re.compile(r"at most ([0-9.]+)% above it")


@dataclass(frozen=True)
class ProofWords:
    """How sure the plan is: `case` one of `PROVED`, `BEST_FOUND`, `NO_PLAN`, `NO_USABLE`; `sentence` the one sentence every output prints
    (the page's "How sure" and "Against the guide", the text report's "Proof:" line, the JSON's `proof.sentence`), with no count of the
    planner's crafts (#2147); `open` the actions open to the craft; `tried_together` how many of them were searched to the end together with
    the plan (all of them when proved); `guide` the guide's route's cost with the start item, when one was given; `searched` the methods
    searched to the end by their game names (`searched_methods`), which every output names the same; `against` the sentence's last part, the
    plan's cost against the guide's ("" with no guide)."""

    case: str
    sentence: str
    open: int = 0
    tried_together: int = 0
    guide: float | None = None
    searched: tuple[str, ...] = ()
    against: str = ""

    @property
    def said(self) -> str:
        """The sentence without its part against the guide: how sure the plan is (the page says the two parts on two lines)."""
        return self.sentence.removesuffix(self.against) if self.against else self.sentence

    def document(self) -> dict:
        """The JSON's `proof`."""
        return {
            "case": self.case,
            "sentence": self.sentence,
            "methods_searched": list(self.searched),
            "actions_open": self.open,
            "actions_tried_together": self.tried_together,
            "guide_cost": self.guide,
        }


def _chaos(value: float) -> str:
    return f"{value:,.2f} Chaos"


RECORDED = " (the figure recorded for it: its steps as written do not finish on this item)"
# what was added to the guide's words to price them when they do not finish and the reference has a completed route (#1584): the page's block
# against the guide says it in these words, and the proof sentence marks the guide's figure with them (#1677)
COMPLETED_READING = "its steps as written do not finish on this item: priced with steps added where its words stop, which the guide does not name"
COMPLETED = f" ({COMPLETED_READING})"


def _guide_words(cost: float, guide: float | None, recorded: bool = False, completed: bool = False) -> str:
    """The plan's cost against the guide's, said in plain words: dearer or cheaper, and how many times when dearer (#1596, OR-59).
    `recorded`: the guide's figure is the one its route file records, since its rules do not finish here. `completed`: the figure is the guide's
    steps priced with steps added where its words stop (the reference's completed route, #1677), which the guide never states as its cost."""
    if guide is None or not math.isfinite(guide) or not math.isfinite(cost):
        return ""
    mark = RECORDED if recorded else COMPLETED if completed else ""
    where = f"the guide's route at {_chaos(guide)}{mark}"
    if _chaos(cost) == _chaos(guide):
        return f" It costs {_chaos(cost)} in all, the same as the guide's route{mark}."
    if cost > guide:
        if guide <= 0 or f"{cost / guide:,.2f}" == "1.00":  # no ratio of a free guide; a hair dearer reads by its difference (#1597)
            more = f"{_chaos(cost - guide)} more than {where}" + (f" ({(cost - guide) / guide:.2%} more)" if guide > 0 else "")
            return f" It costs {_chaos(cost)} in all, {more}: this plan is dearer than the guide's."
        return f" It costs {_chaos(cost)} in all, {cost / guide:,.2f} times {where}: this plan is dearer than the guide's."
    return f" It costs {_chaos(cost)} in all, less than {where}: this plan is cheaper than the guide's."


def _proved_gap(plan) -> float | None:
    """The share above the cheapest the plan is proved within over every action open to it, or None when it is not proved over them all."""
    info = plan.search
    if plan.approximation is not None:
        return None
    if info is None:  # a plan with no search record: its limits say whether every group of methods finished (`_plan.py`, the Lock's rewrite)
        stopped = any(limit.kind == _limits.UNTRIED for limit in plan.limits) or any(
            limit.kind == _limits.ROUNDS and "not every round finished" in limit.what for limit in plan.limits
        )
        solve_stopped = any(
            (limit.kind == _limits.SOLVE and limit.what == "The search was stopped") or limit.kind == _limits.REACHED for limit in plan.limits
        )
        if stopped or solve_stopped:
            return None
        for limit in plan.limits:  # stopped by itself at the run's gap: one search's own limit, or the rounds' limit when every round closed
            if limit.kind == _limits.SOLVE and limit.what.startswith(SOLVE_WITHIN_HEAD) and (found := _ALLOWS.search(limit.why)) is not None:
                return float(found.group(1)) / 100
            if limit.kind == _limits.ROUNDS and (found := _AT_MOST.search(limit.guarantee)) is not None:
                return float(found.group(1)) / 100
        return None if any(_limits.WITHIN_GAP in limit.guarantee for limit in plan.limits) else 0.0
    if info.exact:
        return 0.0
    if info.within is None:
        return None
    gap = certificate_gap(info)
    return info.within if gap is None else gap


def _open(plan) -> int:
    """The actions open to the craft: every action offered over the groups of methods, or the plan's offers for one search; 0 when unknown (a
    plan saved before the planner kept the count: no group need hold every action, so none of their counts is the total)."""
    info = plan.search
    if info is None:  # the Lock's rewrite dropped the search record (`_plan.py`): its plan's offers are one round's, not the total
        return 0
    if info.widening:
        return getattr(info, "offered", 0)
    return len(plan.offers)


CAN_USE = "offered on this item"  # every method open to the craft (a player reads the methods, never the planner's count of its crafts, #2147)
ASKED = "this run was asked to use"  # the methods of a run whose methods setting left methods out (#2090)
NAMED_OUT = (
    " The other methods were left out by the run's own setting (listed below as not offered or offered only as named), so a plan that "
    "uses them may be cheaper."
)
NOT_PROVED = "Best plan found, not proved to be the cheapest"  # the head of every plan's sentence that is not proved (OR-59)


def named_only(plan) -> bool:
    """Whether the run's methods setting left methods out (#2090, OR-5): its limits hold "Not offered" (kinds it does not name) or "Offered
    only as named" (kinds it names single actions of). Such a plan is proved, at most, over the methods it was asked to use (OR-59)."""
    return any(limit.kind in (_limits.NOT_NAMED, _limits.NAMED_IN_PART) for limit in plan.limits)


def _every(named: bool = False) -> str:
    """ "every method offered on this item", or of a run whose methods setting left methods out "every method this run was asked to use"
    (#2090): what was considered is said by the methods, which the outputs name (`searched_methods`), never by a count of crafts (#2147)."""
    return f"every method {ASKED if named else CAN_USE}"


_LEFT_OUT = " Methods it cannot use yet are listed below, and one of them could be cheaper."
_ORB_OF = frozenset({"alchemy", "alteration", "augmentation", "transmutation", "scouring", "annulment", "dominance", "chance", "regret", "binding", "horizons"})
_CATALOG_ID = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)+$|^[a-z]+$")  # `fossil-set`, `essence`: a kind of the catalog, not a game name
_FINISHED = (CLOSED, WITHIN, BEATEN, NONE)  # a group of methods that ended on its own: what it proves holds


def method_name(label: str) -> str:
    """A method as the game names it: a catalog kind (`harvest-reforge-likelihood`) by its title ("Orb of Alchemy" for `alchemy-orb`, as the
    game writes it), a label as it is (a fossil set by its fossils' game names, #1514). Every output names a method by this (#2147)."""
    if not _CATALOG_ID.match(label):
        return label.removeprefix("Fossils ")
    if label.endswith("-orb") and label.removesuffix("-orb") in _ORB_OF:
        return f"Orb of {label.removesuffix('-orb').capitalize()}"
    return kind_title(label)


def method_of(priced) -> str:
    """The method of an offered action (`PricedOffer`): its catalog kind, or its own label for an action offered by hand with no kind (a
    fixture's offers, #2148 F2), by its game name (`method_name`)."""
    return method_name(getattr(priced.offer, "kind", "") or priced.label)


def searched_methods(plan) -> tuple[str, ...]:
    """The methods the search checked to the end, by their game names (`method_name`), the plan's own among them: the kinds of the groups of
    methods that finished (a group grown from the plan in hand names single crafts, not methods, and is not read), or every method offered of
    a single search that ended on its own (a stopped one proves none; a restart is no method). The page, the text report and the JSON name them from here (#2147)."""
    info = plan.search
    records = tuple(info.widening) if info is not None else ()
    if records:
        kinds = [kind for record in records if record.status in _FINISHED and getattr(record, "growth", None) is None for kind in record.kinds]
        return tuple(sorted({method_name(kind) for kind in kinds if kind}))
    ended = (info.exact or info.within is not None) if info is not None else _proved_gap(plan) is not None
    if not ended:
        return ()
    # a restart and a listing's draw are no method (the page names their steps by what they do)
    return tuple(sorted({method_of(priced) for priced in getattr(plan, "offers", ()) if priced.label not in (RESTART, DRAW_LABEL)}))


def _tried_together(plan, total: int) -> int:
    """The most actions searched to the end together with the plan (see the module's text)."""
    info = plan.search
    records = tuple(info.widening) if info is not None else ()
    if not records:
        return 0
    costs = [record.upper for record in records if record.upper is not None and math.isfinite(record.upper)]
    if not costs:
        return 0
    best = min(costs)
    first = next(n for n, record in enumerate(records) if record.upper is not None and record.upper <= best * (1 + _SAME) + _SAME)
    made = records[first]
    # the rounds after the plan's own hold its actions only when its round closed and so joined the base of the later ones (`_rounds.widen`), or
    # when they are grown from the plan in hand (`RoundRecord.growth`); a round that stopped with the plan did not join it (checker, #1576)
    kept = made.status in (CLOSED, WITHIN) or getattr(made, "held_again", False)
    finished = [
        record.offers
        for n, record in enumerate(records[first:])
        if (record.status in (CLOSED, WITHIN, BEATEN) or getattr(record, "held_again", False)) and (n == 0 or kept or record.growth is not None)
    ]
    most = max(finished, default=0)
    return min(most, total) if total else most


def _words(case: str, said: str, against: str, total: int, tried: int, guide: float | None, plan) -> ProofWords:
    return ProofWords(case, said + against, total, tried, guide, searched_methods(plan), against)


def proof_words(plan, guide: float | None = None, *, recorded: bool = False, completed: bool = False) -> ProofWords:
    """The proof sentence of `plan` (a `Plan`); `guide` is the cost of the guide's route with the start item, when one was given, and
    `recorded` says it is the figure its route file records, since the route's rules do not finish (#1596), `completed` that it is the guide's
    steps priced with steps added where its words stop (#1677). The sentence names no count of the planner's crafts (#2147): what was
    considered is said by the methods (`searched_methods`, the outputs' lists)."""
    total = _open(plan)
    cost = plan.start_price.chaos + (plan.risk.mean.value if plan.risk is not None else plan.craft_mean)  # the mods and the finish steps (#1234)
    against = _guide_words(cost, guide, recorded, completed)
    if plan.search is not None and plan.search.stopped == HELD:  # a plan told while the search goes on (`_entry`, #1759): not its answer yet
        said = (
            "Best plan found so far, not proved to be the cheapest: the search is still running, and this is the cheapest plan it holds now; "
            "a cheaper plan it finds replaces it, and its answer says what it proved."
        )
        return _words(BEST_FOUND, said, against, total, 0, guide, plan)
    named = named_only(plan)
    tail = NAMED_OUT if named else ""
    if any(limit.kind == _limits.HINT and limit.what == _limits.HINT_KEPT for limit in plan.limits):  # the hint's group's plan (#1927)
        said = (
            f"{NOT_PROVED}: it comes from the group of methods this run was asked to search first, and it was checked only against them; "
            f"the search over {_every(named)}, run after it, ended with no cheaper plan, so a cheaper plan that uses other methods may exist."
        )
        return _words(BEST_FOUND, said + tail, against, total, _tried_together(plan, total), guide, plan)
    gap = _proved_gap(plan)
    if gap is not None and any(limit.kind == _limits.IMPRINTS for limit in plan.limits):  # the search left imprints out by its rule (#1567, #1580)
        said = (
            f"{NOT_PROVED}: the search checked {_every(named)} together to the end, but it would imprint only an item worth coming back to, "
            "so a plan that imprints the item elsewhere may be cheaper."
        )
        return _words(BEST_FOUND, said + tail, against, total, total, guide, plan)
    within = "" if gap is None or gap == 0.0 else f", to within {PROOF_GAP * 100:g}% of the crafting cost,"
    if gap is not None and gap <= PROOF_GAP + 1e-12 and named:  # proved, but only over the methods the run was asked to use (#2090, OR-59)
        said = f"{NOT_PROVED} over every method: no cheaper plan exists{within} among {_every(named)}, each checked to the end."
        return _words(BEST_FOUND, said + tail, against, total, total, guide, plan)
    if gap is not None and gap <= PROOF_GAP + 1e-12:
        said = f"Proved: no cheaper plan exists{within} among {_every()}, each checked to the end." + _LEFT_OUT
        return _words(PROVED, said, against, total, total, guide, plan)
    if gap is not None:  # every action held and finished, but only within a gap wider than 1%
        said = (
            f"{NOT_PROVED}: the search checked {_every(named)} together to the end, but it proved this plan only to within {gap * 100:.2f}% "
            f"of the cheapest, not {PROOF_GAP * 100:g}%."
        )
        return _words(BEST_FOUND, said + tail, against, total, total, guide, plan)
    if plan.approximation is not None:
        said = f"{NOT_PROVED}: the search worked on a simplified model of the craft, so a cheaper plan may exist."
        return _words(BEST_FOUND, said, against, total, 0, guide, plan)
    said = (
        f"{NOT_PROVED}: the search {OUT_OF_TIME} before it finished checking {_every(named)} together with this plan, so a cheaper plan "
        "may exist; the methods it did not check to the end are listed below."
    )
    return _words(BEST_FOUND, said + tail, against, total, _tried_together(plan, total), guide, plan)


def info_rounds(plan) -> bool:
    """Whether the methods were searched in groups (the rounds of `_rounds`)."""
    return plan.search is not None and bool(plan.search.widening)


def finished_over_offered(plan) -> bool:
    """Whether the search held every action offered together, finished and proved its plan within 1% of the cheapest of them (the imprint rule
    aside): `PROVED` for a run that left no method out, "proved over the methods it was asked to use" for one that did (#2090). More time
    would not give a cheaper plan of those actions."""
    gap = _proved_gap(plan)
    return gap is not None and gap <= PROOF_GAP + 1e-12 and not any(limit.kind == _limits.IMPRINTS for limit in plan.limits)


def unusable_words(plan, label: str, uses: float, line: float) -> ProofWords:
    """The proof sentence of a run whose best plan expects more than `line` uses of its step `label` (`_usable.check_usable`, #1628, OR-12):
    no usable plan, the figure and the step, and what the search considered, in the words of the plan it replaces (OR-59)."""
    best = proof_words(plan)
    cost = plan.start_price.chaos + (plan.risk.mean.value if plan.risk is not None else plan.craft_mean)
    said = (
        f"No usable plan found within the limit: the best plan found costs {_chaos(cost)} and expects about {uses:,.0f} uses of {label}, "
        f"more than the {line:,.0f} uses of one step a player can follow, so it is not shown as a plan."
    )
    named = named_only(plan)
    if best.case == PROVED or finished_over_offered(plan):  # a run that named its methods finished over them (#2090, checker)
        considered = f" No cheaper plan exists among {_every(named)}; a plan that uses one step fewer times, if there is one, costs more."
    else:
        considered = (
            f" The search ran out of time or memory before it finished checking {_every(named)} together with that plan; a longer run may "
            "find a usable plan."
        )
    return ProofWords(NO_USABLE, said + considered, best.open, best.tried_together, None, best.searched)


def no_plan_words() -> ProofWords:
    """The proof sentence of a run that stopped with no plan."""
    return ProofWords(NO_PLAN, NO_PLAN_SENTENCE)


__all__ = [
    "BEST_FOUND", "COMPLETED_READING", "NO_PLAN", "NO_PLAN_SENTENCE", "NO_USABLE", "PROVED", "ProofWords", "finished_over_offered", "method_name", "method_of", "named_only",
    "no_plan_words", "proof_words", "searched_methods", "unusable_words",
]
