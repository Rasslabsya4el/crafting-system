"""How an answer says what it is: exact, or approximate within a certified gap (ADR-0023, ticket #127).

This is the one place that words and serialises the marking, in text and in JSON. It is also the home of the
approximate inputs (ADR-0028, ticket #143): the claims marked `approximate` that the actions of a policy read.
Those are an uncertainty in the model; the certified gap below is the solver's error given the model. They are
independent (an exact answer can read an approximate claim, an approximate one can read none) and never joined
into one percentage: the lines and the JSON key of one have nothing to do with those of the other.

An exact answer prints nothing extra in the text and
`{"approximate": false}` in the JSON; an approximate one prints its words, the two bounds, the level and the block
count, and puts `approximate: true`, `lower`, `upper`, `gap`, `level` (and `blocks`, `tolerance`,
`within_tolerance`, `message`) in the JSON. Bounds are totals, the price of the start item included, like the mean
of an exact answer; the gap is the solver's own, of the cost still to pay, which is the larger and so the safe one.

`--verify` of an approximate answer (ticket #128) is worded here too: the policy of blocks is run on concrete items,
and its mean, p90 and CVaR are simulated numbers, each shown with the words `SIMULATED`, never next to a certified
figure that looks like them. The certified interval of the mean is the only certified number of the block.
"""

import math
from collections.abc import Mapping
from dataclasses import dataclass
from fractions import Fraction

from crafting_system.abstraction import CompressedState, Status
from crafting_system.actions import grants_extra_crafted_slot
from crafting_system.data import GameData
from crafting_system.items import Metamod, spawn_weight
from crafting_system.prices.price_marks import chaos_text, uses_text
from crafting_system.rules import get_rule, rule_by_id
from crafting_system.simulator import SampledEstimate
from crafting_system.solver import Action
from crafting_system.planner import PERCENTILE_WORDS, Approximation, Plan, figures

from ._price_marks import PriceUse, price_uses
from ._reach import policy_states
from ._verify import CVAR_LEVEL, SIGMAS, Verification

SIMULATED = "simulated, not certified"
CERTIFIED = "approximate (certified within {gap} of the exact mean)"
UNCERTIFIED = "approximate (the certified gap is {gap}, above the {tolerance} tolerance)"
RISK_FIGURES = ("success", "p50", "p90", "CVaR")  # the keys of `_limits.PERCENTILE_WORDS` an approximate answer does not give
NO_RISK = "an approximate answer solves merged groups of item states, so the spread of one whole run cannot be worked out exactly"


def percent(value: float) -> str:
    """A gap as a percentage: never rounded down to look smaller than it is."""
    if math.isinf(value):
        return "unbounded"
    places = 2 if value >= 1e-4 else 4
    return f"{math.ceil(Fraction(value) * 100 * 10**places) / 10**places:.{places}f}%"


def headline(approximation: Approximation) -> str:
    """The words that mark the answer."""
    if approximation.within_tolerance:
        return CERTIFIED.format(gap=percent(approximation.gap))
    return UNCERTIFIED.format(gap=percent(approximation.gap), tolerance=f"{approximation.tolerance:.0%}")


def marking_lines(approximation: Approximation | None, shift: float, divine: float) -> list[str]:
    """The text lines that mark an answer (none for an exact one). `shift` is the start item's price, `divine` Chaos per Divine."""
    if approximation is None:
        return []

    def chaos(value: float) -> str:
        return "never" if math.isinf(value) else f"{value + shift:,.2f}"

    lines = [
        f"Answer: {headline(approximation)}",
        f"  The exact mean cost, the start item included, is between {chaos(approximation.lower)} and {chaos(approximation.upper)} Chaos",
        f"  ({(approximation.lower + shift) / divine:.3g} to {(approximation.upper + shift) / divine:.3g} Divine); the policy below costs no more than the upper figure.",
        f"  Level: {approximation.level}; {approximation.blocks:,} blocks solved"
        + (f", {approximation.expanded:,} of them exact states expanded by the tail cut." if approximation.expanded else "."),
    ]
    if approximation.message:
        lines.append(f"  {approximation.message}")
    return lines


def risk_lines() -> list[str]:
    """What the result block says in place of the odds and the percentiles."""
    return [f"  Not given for an approximate answer: {figures(*RISK_FIGURES)} ({NO_RISK})"]


def marking_document(approximation: Approximation | None, shift: float) -> dict:
    """The JSON marking: `approximate`, and for an approximate answer its interval, gap and level."""
    if approximation is None:
        return {"approximate": False}

    def number(value: float) -> float | None:
        return None if math.isinf(value) or math.isnan(value) else value + shift

    return {
        "approximate": True,
        "lower": number(approximation.lower),
        "upper": number(approximation.upper),
        "gap": None if math.isinf(approximation.gap) else approximation.gap,
        "level": approximation.level,
        "blocks": approximation.blocks,
        "expanded": approximation.expanded,
        "tolerance": approximation.tolerance,
        "within_tolerance": approximation.within_tolerance,
        "message": approximation.message,
        **({"detail": approximation.detail} if approximation.detail else {}),
    }


# --- the approximate inputs (ADR-0028) -------------------------------------------------------------------------

APPROXIMATE_HEADING = "Approximate inputs (claims that no other source settles):"
CRAFTED_LIMIT_CLAIM = "bench_craft.one_crafted_mod_by_default"  # read by every action that checks the limit of crafted mods
STACKING_CLAIM = "enchantment.crafted_slot_with_multimod_takes_the_larger"


JEWEL_ITEM_CLASSES = get_rule("affix_count.rare_jewel_max_per_side").value["item_classes"]
JEWEL_CLAIMS = "jewel."  # the ids of the claims about jewels: they count for an answer on a jewel base only


HARVEST_TAG_METAMOD_CLAIM = "metamods.harvest_filters_first_added_mod"  # what a kept Attack/Caster metamod does to a Harvest reforge (#1868)
TAG_METAMODS = frozenset({Metamod.NO_ATTACK_MODS, Metamod.NO_CASTER_MODS})


def may_hold_tag_metamod(plan: Plan, actions, data: GameData) -> bool:
    """Whether the item of `plan` can carry `Cannot roll Attack Modifiers` or `Cannot roll Caster Modifiers` while `actions` are taken.

    It can when the start item holds one, or when an action may put one on: a bench craft of one (its `Adds.named`), or an action that
    adds a crafted mod it does not name (the Wild Bristle Matron). An action whose `adds` cannot be read counts as one that may: the
    test leans to naming the claim too often, never too seldom.
    """
    if TAG_METAMODS & plan.target.start_item.metamods(data):
        return True
    families = {metamod.value for metamod in TAG_METAMODS}
    for action in actions:
        craft = plan.offer_of(action).offer.action  # type: ignore[attr-defined]
        try:
            adds = craft.adds(data)
        except Exception:  # noqa: BLE001 - an action that needs more than the data to say what it adds is taken as one that may
            return True
        if adds.named is None:
            if adds.crafted:
                return True
            continue
        if any(families & set(data.mods[mod_id].families) for mod_id in adds.named if mod_id in data.mods):
            return True
    return False


def is_jewel(data: GameData, base_id: str) -> bool:
    """Whether `base_id` is a jewel base (the item classes of `affix_count.rare_jewel_max_per_side`)."""
    base = data.base_items.get(base_id)
    return base is not None and base.item_class in JEWEL_ITEM_CLASSES


@dataclass(frozen=True)
class ApproximateInput:
    """A claim marked `approximate` that an action of the policy reads, with the reason it is marked and what a person reads of it.

    `interval` is the claim's own spread where the answer carries one (ADR-0028, ticket #221): the low, the point the plan uses
    and the high of a cost, the grid of an exponent, the difference between two tables; `words` says it in plain words. Both
    are empty for a claim with no interval, and then the text and the JSON are what they were without them.
    """

    claim: str
    reason: str
    interval: Mapping[str, object] | None = None
    words: str = ""
    statement: str = ""  # what the page and the text report say is approximate, in a player's words (`Rule.page_statement`, #553)
    source: str = ""  # the kind of evidence, in plain words (`Rule.page_source`)


# the claims whose spread the answer shows: value keys of (point, low, high) and the unit in plain words
RANGE_CLAIMS = {
    "recombinator_cost.dust_per_combine_reports_3_26": (("point", "low", "high"), "Thaumaturgic Dust per combine"),
    "recombinator_cost.gold_per_combine_reports_3_26": (("point", "low", "high"), "Gold per combine"),
    "recombinator_cost.junk_craft_halves_dust_3_26": (
        ("factor_point", "factor_low", "factor_high"),
        "factor on the Dust when each input carries a junk craft",
    ),
}
GRID_CLAIMS = {"recombinator.selection_weighted_formula_unknown": "the selection exponent alpha"}
TABLE_CLAIMS = {
    "recombinator.count_table": "recombinator.count_table_wiki",
    "recombinator.count_table_wiki": "recombinator.count_table",
}


def number_text(value: float) -> str:
    """A claim's number in words: whole numbers with thousands separators, others with their digits (`0.11`, `1.3`)."""
    return f"{value:,.0f}" if float(value).is_integer() else f"{value:g}"


def claim_interval(rule) -> tuple[Mapping[str, object], str] | None:
    """The spread of an approximate claim and its words, or None when the answer shows none for this claim (a fixed list of claims)."""
    if rule.id in RANGE_CLAIMS:
        keys, unit = RANGE_CLAIMS[rule.id]
        point, low, high = (float(rule.value[key]) for key in keys)
        words = f"the planner uses {number_text(point)}; reports range from {number_text(low)} to {number_text(high)} ({unit})"
        return {"kind": "range", "point": point, "low": low, "high": high, "unit": unit}, words
    if rule.id in GRID_CLAIMS:
        plan, grid = float(rule.value["plan"]), [float(x) for x in rule.value["grid"]]
        shown = ", ".join(number_text(x) for x in grid)
        words = f"the planner is run at {number_text(plan)}; its cost is read at {shown}"
        return {"kind": "grid", "plan": plan, "grid": grid}, words
    if rule.id in TABLE_CLAIMS:
        other = TABLE_CLAIMS[rule.id]
        a, b = rule.value, rule_by_id(other).value
        gap = max(abs(float(a[row][n]) - float(b[row][n])) for row in a for n in a[row])
        words = f"the guide's table is used; the wiki's rounding of the same table differs by up to {number_text(round(gap, 1))} points in a row"
        return {"kind": "alternative_table", "other": other, "largest_difference_points": round(gap, 1)}, words
    return None


def approximate_inputs(
    plan: Plan,
    policy: Mapping[CompressedState, Action[CompressedState]],
    data: GameData,
    uses: tuple[PriceUse, ...] | None = None,
) -> tuple[ApproximateInput, ...]:
    """The approximate claims read by the actions `policy` takes in the states it reaches from the start, by claim id.

    The marked prices the policy buys with are listed too (`price_inputs`, #616); pass `uses` (`price_uses`) when the caller has them already.
    An action the plan offers but the policy never takes is not listed (ADR-0028). The limit of crafted mods with the enchantment
    of the extra crafted slot is the exception: that claim is not a constant of any action (it would be listed on every bench
    craft), so it is named here when the start item holds the enchantment and an action of the policy checks the limit; it leans
    to naming too many (the unsourced case is only the enchantment together with the multimod, ADR-0053).
    """
    actions, taken = [], []
    for state in policy_states(plan.start, policy, plan.is_goal):
        action = policy.get(state)
        if plan.is_goal(state) or action is None:
            continue
        actions.append(action)
        taken.append((state, action))
    unread = unread_claims(plan, taken, data)
    found = tuple(item for item in approximate_inputs_of(plan, actions, data) if item.claim not in unread)
    return (*found, *price_inputs(uses if uses is not None else price_uses(plan, policy)))


CRAFTED_REROLL_CLAIM = get_rule("divine_orb.rerolls_crafted_mods").id
HYBRID_REROLL_CLAIM = get_rule("divine_orb.hybrid_stats_roll_independently").id
ODDS_CLAIMS = frozenset({get_rule("beastcraft.metamod_odds_uniform").id})  # how often each of several results comes: read only where there are several


def unread_claims(plan: Plan, taken, data: GameData) -> set[str]:
    """The claims an action cites that none of the items it is taken on reads (#1952, #1717): a Divine Orb's rule of crafted mods where no
    such item holds a crafted mod, its rule of hybrid mods where none holds a hybrid one, and a rule of the odds among several results where
    every such item has one result only (R24's Wild Bristle Matron, whose one metamod with room is Suffixes Cannot Be Changed: its page said
    "cannot miss here" beside "adds each of them equally often ... a guess"). `taken` are the policy's (state, action) pairs."""
    by_claim: dict[str, list] = {}
    for state, action in taken:
        craft = plan.offer_of(action).offer.action  # type: ignore[attr-defined]
        for claim in craft.claims(data) & ({CRAFTED_REROLL_CLAIM, HYBRID_REROLL_CLAIM} | ODDS_CLAIMS):
            by_claim.setdefault(claim, []).append((state, craft))
    unread: set[str] = set()
    for claim, pairs in by_claim.items():
        if claim == CRAFTED_REROLL_CLAIM and not any(slot.crafted for state, _ in pairs for slot in state.slots):
            unread.add(claim)
        elif claim == HYBRID_REROLL_CLAIM and not any(_holds_hybrid(plan, state, data) for state, _ in pairs):
            unread.add(claim)
        elif claim in ODDS_CLAIMS and all(_one_result(plan, state, craft) for state, craft in pairs):
            unread.add(claim)
    return unread


def _holds_hybrid(plan: Plan, state: CompressedState, data: GameData) -> bool:
    """Whether an item of `state` may hold a mod of two or more stats (a hybrid): a mod it names, a fractured one, or a wanted mod it holds
    whose mods include one, at the tier asked or below it (a Divine Orb rerolls either). A mod held only as a count (one the target does not ask) is not read: its values decide nothing."""
    def hybrid(mod_id: str) -> bool:
        mod = data.mods.get(mod_id)
        return mod is not None and len(mod.stats) > 1

    if any(hybrid(slot.kind) for slot in state.slots) or any(hybrid(entry.mod_id) for entry in state.fractured):
        return True
    leaves = plan.abstraction.goal.leaves
    base = data.base_items.get(plan.abstraction.base_id)
    tags = base.tags if base is not None else ()

    def rolls_here(mod_id: str) -> bool:  # a hybrid of the leaf's family that this base can roll (R06's belt rolls no Armour hybrid)
        return hybrid(mod_id) and (base is None or spawn_weight(data.mods[mod_id], tags) > 0)

    return any(status in (Status.PASSING, Status.BELOW) and any(rolls_here(mod_id) for mod_id in (getattr(leaves[i], "mod_ids", None) or ())) for i, status in enumerate(state.status))


def _one_result(plan: Plan, state: CompressedState, craft) -> bool:
    """Whether `craft` has one result on an item of `state` (an action the abstraction cannot run there counts as one of several)."""
    try:
        return len(plan.abstraction.kernel(state, craft)) == 1
    except Exception:  # noqa: BLE001 - leans to naming the claim
        return False


PRICE_CLAIM = "price:"  # the id of an approximate input that is a price: "price:" and the price's name (#616, OR-23)


def price_inputs(uses: tuple[PriceUse, ...]) -> tuple[ApproximateInput, ...]:
    """The marked prices as approximate inputs (OR-23): the claim is `price:<name>`, the reason the marks' words, the source where the price is from."""
    found = []
    for use in uses:
        if not use.marks:
            continue
        reason = "; ".join(mark.reason for mark in use.marks)
        bought = (
            "" if use.uses is None
            else f" The plan expects to buy about {uses_text(use.uses)} of it." if math.isfinite(use.uses)
            else " How many of it the plan buys could not be computed."  # never "about inf" (#1983)
        )  # fmt: skip
        statement = f"The price of {use.name} is {chaos_text(use.chaos)} Chaos, an approximate input: {reason}.{bought}"
        found.append(ApproximateInput(PRICE_CLAIM + use.name, reason, None, "", statement, use.source))
    return tuple(found)


def approximate_inputs_of(plan: Plan, actions, data: GameData) -> tuple[ApproximateInput, ...]:
    """The approximate claims read by `actions` (solver actions of the plan's offers), by claim id; see `approximate_inputs`.

    This is the list for a policy that is not a plain walk of outcomes, such as the policy of a product with inputs, whose
    caller walks it and hands over the actions it takes.
    """
    ids: set[str] = set()
    for action in actions:
        ids |= plan.offer_of(action).offer.action.claims(data)  # type: ignore[attr-defined]
    finish = getattr(plan, "quality_finish", None)  # the catalyst of the quality finish (#159) is no action of the policy, and its gain law is approximate
    if finish is not None and finish.catalyst is not None:
        ids |= finish.catalyst.offer.action.claims(data)
    implicit = getattr(plan, "implicit_finish", None)  # the Blessed Orb of the implicit finish (#1231) likewise: its roll law is approximate
    if implicit is not None and implicit.orb is not None:
        ids |= implicit.orb.offer.action.claims(data)
    starts = getattr(plan, "starts", None)  # a stand-in plan of a test has none
    if starts is not None:
        ids |= set(starts.claims)  # a recipe-made start item rests on claims no action of the policy cites (ADR-0059)
    if CRAFTED_LIMIT_CLAIM in ids and grants_extra_crafted_slot(data, plan.abstraction.enchantment):
        ids.add(STACKING_CLAIM)
    if not is_jewel(data, plan.target.base_id):
        ids = {claim for claim in ids if not claim.startswith(JEWEL_CLAIMS)}  # an action cites them for every item it takes
    if HARVEST_TAG_METAMOD_CLAIM in ids and not may_hold_tag_metamod(plan, actions, data):
        ids.discard(HARVEST_TAG_METAMOD_CLAIM)  # every Harvest reforge cites it, but it acts only under a kept Attack/Caster metamod (#1868)
    found = []
    for rule in (rule_by_id(claim) for claim in sorted(ids)):
        if not rule.approximate:
            continue
        spread = claim_interval(rule)
        found.append(ApproximateInput(rule.id, rule.approximate_reason, *(spread or (None, "")), rule.page_statement, rule.page_source))
    return tuple(found)


def approximate_lines(inputs: tuple[ApproximateInput, ...]) -> list[str]:
    """The text lines that name the approximate inputs of an answer (none when there are none)."""
    if not inputs:
        return []
    lines = [APPROXIMATE_HEADING]
    for text, words in dict.fromkeys((approximate_statement(item), item.words) for item in inputs):  # a text said twice is said once
        lines.append(f"  {text}")
        if words:
            lines.append(f"      spread: {words}")
    return lines


def approximate_statement(item: ApproximateInput) -> str:
    """What a person reads of one approximate input: the claim's plain statement and its source (#553, #481).

    Never the claim's id and never its `reason`: the id and the reason are for the JSON answer and the people who maintain the claim.
    The statement and the source are written for every approximate claim of the registry (`page_statement`, `page_source`).
    """
    return f"{item.statement} Source: {item.source}."


def approximate_page_line(item: ApproximateInput) -> str:
    """The line a page prints for one approximate input: its statement, its source, then its spread when the claim has one."""
    return approximate_statement(item) + (f" Spread: {item.words}." if item.words else "")


def approximate_page_lines(inputs: tuple[ApproximateInput, ...]) -> list[str]:
    """The page lines of the inputs, one line a text: two claims that say the same thing to a person are said once."""
    return list(dict.fromkeys(approximate_page_line(item) for item in inputs))


def approximate_inputs_document(inputs: tuple[ApproximateInput, ...]) -> list[dict]:
    """The JSON `approximate_inputs`: one `{claim, reason}` per input (and its `interval` when it has one), an empty list when there are none."""
    return [
        {"claim": item.claim, "reason": item.reason, **({"interval": {**item.interval, "words": item.words}} if item.interval else {})}
        for item in inputs
    ]


# --- --verify of an approximate answer -------------------------------------------------------------------------


def _chaos(value: float) -> str:
    return "never" if math.isinf(value) else f"{value:,.2f}"


def _shown(estimate: SampledEstimate) -> str:
    return f"{_chaos(estimate.value)} Chaos, interval {_chaos(estimate.low)} to {_chaos(estimate.high)}"


def verification_lines(check: Verification) -> list[str]:
    """The text of `--verify` for an approximate answer: every number of the cost 9 runs in 10 stay under and of the average of the worst tenth carries the words `SIMULATED`."""
    report = check.report
    cost = report.cost
    lower, upper = check.bounds
    verdict = (
        "AGREES: the simulated mean is consistent with the certified interval"
        if check.agrees
        else f"DOES NOT AGREE: {check.reason}"
    )
    return [
        f"Verification by simulation, not certified ({check.runs:,} runs, seed {check.seed}, at most {check.max_steps:,} uses per run)",
        "  The policy of blocks was run on concrete items: each item is compressed, mapped to its block and given that block's action.",
        f"  simulated mean cost {_chaos(cost.value)} Chaos, {report.confidence:.0%} interval {_chaos(cost.low)} to {_chaos(cost.high)} "
        f"(normal approximation), {SIMULATED}",
        f"  certified interval for the exact mean {_chaos(lower)} to {_chaos(upper)} Chaos",
        f"  {PERCENTILE_WORDS['p90']}: simulated {_shown(check.p90)} ({SIMULATED})",
        f"  {PERCENTILE_WORDS['CVaR']}: simulated {_shown(check.cvar)} ({SIMULATED})",
        f"  detectable error    a mean off by more than {check.detectable_error:.1%} is rejected "
        f"({SIGMAS:g} standard errors); a smaller error passes; more --runs see smaller ones",
        f"  successes {report.successes:,} of {report.runs:,}, mean uses per run {report.mean_steps:.1f}",
        "  " + verdict,
    ]


def _sampled(estimate: SampledEstimate) -> dict:
    return {
        "value": _number(estimate.value),
        "standard_error": _number(estimate.standard_error),
        "low": _number(estimate.low),
        "high": _number(estimate.high),
    }


def _number(value: float) -> float | None:
    return None if math.isinf(value) or math.isnan(value) else value


def verification_document(check: Verification) -> dict:
    """The JSON `verification` block of an approximate answer: simulated numbers labelled as such, no computed p90."""
    report = check.report
    lower, upper = check.bounds
    return {
        "label": SIMULATED,
        "runs": check.runs,
        "seed": check.seed,
        "max_steps": check.max_steps,
        "interval": f"{report.confidence:.0%}, normal approximation",
        "simulated_mean_cost": _sampled(report.cost),
        "certified_interval": {"lower": _number(lower), "upper": _number(upper)},
        "simulated_p90": _sampled(check.p90),
        "simulated_cvar": {"level": CVAR_LEVEL, **_sampled(check.cvar)},
        "successes": report.successes,
        "unfinished": report.unfinished,
        "stopped": report.stopped,
        "detectable_relative_error": _number(check.detectable_error),
        "agrees": check.agrees,
        "reason": check.reason,
    }
