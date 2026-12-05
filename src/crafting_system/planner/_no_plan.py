"""The answer of a run that ends with no plan a player can use, in a player's words (#1760, OR-13, OR-59).

A run can end in three ways that give the user no plan: the best plan found needs more uses of one step than a player can follow
(`UnusablePlan`, #1628), the time limit ended before any plan was complete (`budget.NO_PLAN`, OR-33), or the target asks for something
the planner does not plan yet (`NotPlannedYet`, a deferred method of OR-37). Until #1760 the answer was the search's own account of
itself: a proof sentence and an error that could run to thousands of characters of rounds and internal names, and none of twelve readers
could tell from it what had happened or what to do next.

`no_plan_answer(error, target)` turns any `PlanError` into a `NoPlanAnswer`, the same rules for every target:

1. **What happened**, one plain sentence (`said`).
2. **Why**, only what the search's own record holds (`why`): the wanted mod whose best single use is least likely to give it, from the
   growth table the rounds read before they search (`WantedOdds`, read by `wanted_odds` on `_growth.OfferTable`: each offer's chance of
   making each wanted mod in one use; nothing is searched for it), and the step of the best plan found with the most uses
   (`_usable.DominantStep`). A run whose search had no such table (one group of methods, a refusal before the search) says nothing of the
   wanted mods and says that it does not (OR-13).
3. **What the user can change**, each only where it is true of this target and this record (`to_do`): fewer wanted mods (the target
   asks for more than one); a lower tier of the hardest mod (the target asks a tier, and the base has lower ones); a bought base that
   already holds the hardest mod, fractured (it is a prefix or a suffix and the start item holds no fractured mod); more time (the search
   stopped at its limit before it had checked every group of methods); and for a method not planned yet, the target line to take out and
   what the player does instead.
4. **The search's own account** stays, after the plain part (`detail`): the text the answer was before, word for word.

It changes nothing in the search: it reads what the search already kept.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from crafting_system.budget import MEMORY, NO_PLAN, TIME
from crafting_system.data import GameData
from crafting_system.items.tiers import tier_table

from ._plan import NotPlannedYet, PlanError
from ._proof_words import ASKED, CAN_USE
from ._usable import UnusablePlan

UNUSABLE, NO_PLAN_YET, NOT_PLANNED_YET, REFUSED = "unusable plan", "no plan found yet", "not planned yet", "refused"
DETAIL_HEADING = "The search's own account (technical):"
_SIDES = ("prefix", "suffix")


@dataclass(frozen=True)
class WantedOdds:
    """One wanted mod as the growth table read it before the search (`wanted_odds`): `mod` in the game's words with the tier asked;
    `chance` the best chance one use of one craft has of leaving it on the item, and `method` that craft (0 and None: no craft the table
    read makes it in one use); `makers` how many crafts make it at all; `lower_tier` whether the base has a lower tier than the target
    asks; `side` its affix side (prefix, suffix) or None."""

    mod: str
    chance: float
    method: str | None
    makers: int
    lower_tier: bool
    side: str | None


def _mod_words(data: GameData, mod_id: str) -> str:
    mod = data.mods.get(mod_id)
    text = getattr(mod, "text", None) or mod_id
    return " / ".join(" ".join(line.split()) for line in str(text).splitlines() if line.strip())


def wanted_odds(table, data: GameData, base_id: str) -> tuple[WantedOdds, ...]:
    """The wanted mods open at the start, each with its best one-use chance over the offers of `table` (`_growth.OfferTable`), hardest
    first (the lowest best chance; a tie by name). Read from the table the rounds already built: nothing is searched."""
    tiers = tier_table(data, base_id)
    found: list[WantedOdds] = []
    for leaf in table.open:
        wanted = table.goal.leaves[leaf]
        best, method, makers = 0.0, None, 0
        for entry in table.entries:
            chances = [float(chance) for (_shape, each), chance in entry.chance.items() if each == leaf and chance > 0]
            if not chances:
                continue
            makers += 1
            if max(chances) > best:
                best, method = max(chances), entry.label
        accepted = sorted(wanted.tier_ok if wanted.tier_ok is not None else wanted.mod_ids)
        tiered = [(tiers[mod_id], mod_id) for mod_id in accepted if mod_id in tiers]
        if tiered:
            tier, mod_id = max(tiered)  # the lowest tier the target accepts: its words are what is asked at least
            words = _mod_words(data, mod_id)
            if wanted.tier_ok is not None:
                words += f" (tier {tier})" if tier == 1 else f" (tier {tier} or better)"
        else:
            mod_id = accepted[0] if accepted else ""
            words = _mod_words(data, mod_id) if mod_id else "a wanted mod"
        lower = wanted.tier_ok is not None and any(each in tiers for each in wanted.mod_ids - wanted.tier_ok)
        mod = data.mods.get(mod_id)
        side = getattr(mod, "generation_type", None)
        found.append(WantedOdds(words, best, method, makers, lower, side if side in _SIDES else None))
    return tuple(sorted(found, key=lambda odds: (odds.chance, odds.mod)))


def chance_words(chance: float) -> str:
    """How often one use gives a mod, as a player reads it: "about 1 time in 4,300" below one in two, "60% of the time", "every time"."""
    if chance <= 0:
        return "never"
    if chance >= 1 - 1e-12:
        return "every time"
    if chance >= 0.5:
        return f"{chance:.0%} of the time"
    one_in = 1.0 / chance
    if not math.isfinite(one_in):
        return "almost never"
    digits = max(0, int(math.floor(math.log10(one_in))) - 1)  # two significant figures
    rounded = round(one_in, -digits) if digits else round(one_in)
    return f"about 1 time in {rounded:,.0f}"


def _duration(seconds: float) -> str:
    if seconds >= 3600:
        hours = seconds / 3600
        return f"{hours:,.1f} hours".replace(".0 hours", " hours")
    if seconds >= 120:
        return f"{seconds / 60:,.0f} minutes"
    return f"{seconds:,.0f} seconds"


@dataclass(frozen=True)
class NoPlanAnswer:
    """The answer of a run with no plan to show (module text): `kind` one of `UNUSABLE`, `NO_PLAN_YET`, `NOT_PLANNED_YET`, `REFUSED`;
    `said` what happened, one sentence; `why` what the search's record says of why; `to_do` what the user can change; `detail` the
    search's own account, as the answer was before #1760; `longer` whether more time may give a plan."""

    kind: str
    said: str
    why: tuple[str, ...]
    to_do: tuple[str, ...]
    detail: str
    longer: bool = False

    def text(self, how_longer: str = "", detail: bool = True) -> str:
        """The answer as text: what happened, why, what to change, then the search's own account (left out with `detail` False, for a
        caller that prints that account itself). `how_longer` is the caller's way to give a run more time (the command line's option),
        added to the advice of more time."""
        lines = [self.said]
        if self.why:
            lines += ["", "Why:", *(f"- {each}" for each in self.why)]
        if self.to_do:
            lines += ["", "What you can change:"]
            for each in self.to_do:
                if how_longer and each.startswith(MORE_TIME):
                    each = f"{each} ({how_longer})"
                lines.append(f"- {each}")
        if detail and self.detail:
            lines += ["", DETAIL_HEADING, self.detail]
        return "\n".join(lines)

    def document(self) -> dict:
        """What a JSON record or the site keeps of it."""
        return {"kind": self.kind, "said": self.said, "why": list(self.why), "to_do": list(self.to_do), "detail": self.detail, "longer": self.longer}


MORE_TIME = "Give the search more time"


def _odds_lines(wanted: tuple[WantedOdds, ...]) -> list[str]:
    if not wanted:
        return []
    hard = wanted[0]
    if hard.chance <= 0:
        first = (
            f"The hardest wanted mod is {hard.mod}: in the search's first reading of the crafts, none of them puts it on the item in one use, "
            "so it can come only from a longer chain of crafts, if at all."
        )
    elif hard.chance >= 1 - 1e-12:
        first = (
            "In the search's first reading of the crafts, each wanted mod alone comes every time from one craft (an essence or a bench craft, "
            "for example): no single mod is the hard one; the hard part is having all of them on one item at once."
        )
    else:
        first = (
            f"The hardest wanted mod is {hard.mod}: in the search's first reading of the crafts, the best single craft for it, {hard.method}, "
            f"gives it {chance_words(hard.chance)}"
            + (f" ({hard.makers:,} crafts can give it at all)." if hard.makers > 1 else " (it is the only craft that can give it).")
        )
    lines = [first]
    others = list(wanted[1:])
    if others:
        lines.append(
            "The other wanted mods, by the best single craft for each in the same reading: "
            + "; ".join(f"{each.mod}: {chance_words(each.chance)}" + (f" ({each.method})" if each.method else "") for each in others)
            + "."
        )
    lines.append(
        "That first reading is a quick figure the search uses to choose which crafts to try first, made before it searched, not an exact chance; "
        "and a plan has to have every wanted mod on the same item at once."
    )
    return lines


def _mod_changes(wanted: tuple[WantedOdds, ...], target) -> list[str]:
    if not wanted:
        return []
    hard, changes = wanted[0], []
    if len(wanted) > 1:
        changes.append(
            f"Ask for fewer wanted mods: this target asks for {len(wanted)} that the start item does not hold yet, and every plan has to hit all "
            f"of them on one item. Without {hard.mod} the craft is easier; you could add it afterwards or settle for the item without it."
        )
    if hard.chance >= 1 - 1e-12:  # every wanted mod comes every time from one craft alone: no mod is the hard one, the changes of one mod help nothing
        return changes
    if hard.lower_tier:
        changes.append(f"Accept a lower tier of {hard.mod}: each lower tier the target accepts gives every craft that can roll it a better chance to hit.")
    fractured = target is not None and any(getattr(mod, "fractured", False) for mod in getattr(target.start_item, "mods", ()))
    if hard.side is not None and not fractured:
        changes.append(
            f"Start from a bought base that already has {hard.mod} as a fractured mod: a fractured mod never changes, so the craft only has to "
            "make the others (in the target file, the start item's mods, with `fractured: true`)."
        )
    return changes


def _unusable(error: UnusablePlan, target, wanted: tuple[WantedOdds, ...], limit: float | None) -> NoPlanAnswer:
    step, cost, proved, longer = error.step, error.cost, error.proved, error.longer
    named = getattr(error, "named", False)  # the run's methods setting left methods out (#2090): proved over the methods it named only
    crafts = f"every method {ASKED if named else CAN_USE}"  # what was considered, as the proof sentence names it (`_proof_words`, #2147)
    if proved:
        said = (
            f"No usable plan: the cheapest plan among {crafts} would need about {step.uses:,.0f} uses of "
            f"{step.label} on one step, more than a player can follow (the line is {error.line:,.0f}), so it is not shown."
        )
    else:
        said = (
            f"No usable plan was found{' in ' + _duration(limit) if limit else ''}: the best plan found would need about {step.uses:,.0f} uses "
            f"of {step.label} on one step, more than a player can follow (the line is {error.line:,.0f}), so it is not shown."
        )
    why = [*_odds_lines(wanted)]
    why.append(f"The best plan found costs {cost:,.2f} Chaos; its step with the most uses is {step.label}, about {step.uses:,.0f} uses.")
    if not wanted:
        why.append("The search kept no reading of which wanted mod is the hard one for this target.")
    if proved:
        why.append(
            (
                f"The search finished over every method {ASKED} (the run's setting left the others out, and a "
                "plan that uses them may be cheaper or need fewer uses): more time would not give a cheaper plan of those methods, and a plan "
                "of them with fewer uses of that step, if there is one, costs more."
            )
            if named
            else (
                f"The search finished over every method {CAN_USE} (the methods it cannot use yet are not among them): more time would not "
                "give a cheaper plan, and a plan with fewer uses of that step, if there is one, costs more."
            )
        )
    elif longer:
        why.append("The search stopped at its time or memory limit before it had checked every group of methods together, so a better plan may exist.")
    to_do = _mod_changes(wanted, target)
    if longer:
        to_do.append(f"{MORE_TIME} (or memory): it stopped before it had tried every group of methods, so a longer run may find a usable plan.")
    return NoPlanAnswer(UNUSABLE, said, tuple(why), tuple(to_do), _unusable_detail(error), longer)


def _unusable_detail(error: UnusablePlan) -> str:
    return f"Proof: {error.words.sentence}\nError: no usable plan found within the limit"


def _listed(parts: list[str]) -> str:
    return parts[0] if len(parts) == 1 else f"{'; '.join(parts[:-1])}; and {parts[-1]}"


def _no_plan(error: PlanError, target, wanted: tuple[WantedOdds, ...], limit: float | None) -> NoPlanAnswer:
    from ._proof_words import no_plan_words

    seconds = getattr(error, "seconds", None) or limit
    kind = getattr(error, "stopped_by", None) or (MEMORY if "memory limit" in str(error) else TIME)
    if kind == MEMORY:
        said = (
            "No plan was found before the search reached its memory limit: it stopped before any way to make this item was complete. That does "
            "not mean there is none."
        )
        more = "Give the search more memory: it stopped at its memory limit, so a run with more memory may find a plan."
    else:
        said = (
            f"No plan was found{' after ' + _duration(seconds) + ' of search' if seconds else ' within the time limit'}: it stopped at its "
            f"{'time' if kind == TIME else kind} limit before any way to make this item was complete. That does not mean there is none."
        )
        more = f"{MORE_TIME}: it stopped at its time limit, so a longer run may find a plan."
    why = [*_odds_lines(wanted)]
    if not wanted:
        why.append("The search kept no reading of which wanted mod is the hard one for this target.")
    rounds = tuple(getattr(error, "rounds", ()) or ())
    if rounds:
        from ._rounds import NONE, STOPPED, UNTRIED

        none, stopped, untried = rounds.count(NONE), rounds.count(STOPPED), rounds.count(UNTRIED)
        said_counts = [
            *([f"{none:,} finished, showing that no plan of {'its' if none == 1 else 'their'} methods alone makes the item"] if none else []),
            *([f"{stopped:,} {'was' if stopped == 1 else 'were'} stopped by the time or memory limit"] if stopped else []),
            *([f"{untried:,} {'was' if untried == 1 else 'were'} not tried"] if untried else []),
        ]
        if said_counts:
            why.append(f"The search tries the methods in {len(rounds):,} groups, one after another: of them, {_listed(said_counts)}.")
    to_do = [
        more,
        "Or plan with fewer methods (the methods setting): a smaller search may finish where this one stopped.",
        *_mod_changes(wanted, target),
    ]
    detail = f"Proof: {no_plan_words().sentence}\nError: {error}"
    return NoPlanAnswer(NO_PLAN_YET, said, tuple(why), tuple(to_do), detail, True)


def _ranked(wanted) -> tuple[WantedOdds, ...]:
    return tuple(sorted(wanted or (), key=lambda odds: (odds.chance, odds.mod)))  # the hardest first, whatever order the record kept


def no_plan_answer(error: PlanError, target=None, time_limit_seconds: float | None = None) -> NoPlanAnswer:
    """The answer of `error`, a `PlanError` that `plan_target` raised (module text). `target` is the run's target (for what it asks and
    holds); `time_limit_seconds` the run's time limit when the caller knows it. The wanted mods' odds are the record's own: an
    `UnusablePlan`'s plan's `wanted`, or the `wanted` a stop with no plan carries; none when the search kept none."""
    if isinstance(error, UnusablePlan):
        return _unusable(error, target, _ranked(error.wanted), time_limit_seconds)
    if isinstance(error, NotPlannedYet):
        return NoPlanAnswer(
            NOT_PLANNED_YET, f"This item needs {error.method}, which the planner cannot plan yet.", tuple(error.why), tuple(error.to_do), f"Error: {error}"
        )  # fmt: skip
    if NO_PLAN in str(error):
        return _no_plan(error, target, _ranked(getattr(error, "wanted", ())), time_limit_seconds)
    text = str(error)
    cause = text[:1].upper() + text[1:]
    return NoPlanAnswer(REFUSED, "The planner cannot make this target as it is written.", (cause if cause.endswith(".") else cause + ".",), (), f"Error: {error}")


def answer_of(error: BaseException, target=None) -> NoPlanAnswer | None:
    """`no_plan_answer` for a caller's `except` clause: None for an error that is no `PlanError`, and None, never a new error, when the
    words cannot be made (the caller then says the refusal as before)."""
    if not isinstance(error, PlanError):
        return None
    try:
        return no_plan_answer(error, target)
    except Exception:  # noqa: BLE001  (the words of an answer must never hide the refusal they explain)
        return None


__all__ = ["answer_of", "DETAIL_HEADING", "MORE_TIME", "NOT_PLANNED_YET", "NO_PLAN_YET", "REFUSED", "UNUSABLE", "NoPlanAnswer", "WantedOdds", "chance_words", "no_plan_answer", "wanted_odds"]
