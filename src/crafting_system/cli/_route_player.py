"""The top of a route page as a player reads it (#1709): "In short", the shopping list, the prices that are estimates, the rules taken on
trust, how to read a card, and the one list of what the plan does not cover.

Rules, never per-craft text (the hand pages of `.claude/scratch/readable/`, two fresh readers each called them followable):

* rule 1: the page opens with "In short": the mean cost split into the bought start and the crafting, the 9-in-10 figure, how sure in one
  sentence, and the play as numbered one-line steps (each row's `short`);
* rule 2: the cost line says what it holds ("the 1% is of the crafting");
* rule 3: a cost that rests on a stand-in price says so beside the total, with the share and the count;
* rule 4: the search log leaves the player page; "not covered" is one plain list in two groups, tried but not fully checked and not tried,
  a method the plan itself uses said to be in the first group;
* rule 16: a rule taken on trust is listed with the steps that read it;
* rule 17: the prices are a shopping list (each thing bought, its price, how many on average, which step), each date with its age against
  the newest price of the page.

Nothing here computes a number of the plan: every figure is the plan's, as the rest of the page says it.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import date

from crafting_system.planner import KINDS_NOT_BUILT, KINDS_NOT_TRIED, SEARCH_KEPT, STRANDS, method_of, proof_words
CORRUPTING, OPT_IN = "corrupting", "kinds-opt-in"  # the kinds of `planner._limits` (no public name of the planner holds them)
from crafting_system.prices.price_marks import units_text, uses_text
from crafting_system.targets import plain_base_names

from ._limit_words import STAGE_OPENINGS
from ._marking import PRICE_CLAIM, approximate_inputs, approximate_page_line
from ._price_marks import PriceUse
from crafting_system.actions import DRAW_LABEL

from ._route import RESTART
from ._route_proof import method_name, untried_names


def _field_of(fields, label: str):
    return next((field for field in fields if field.label == label), None)


THEN = "Then"

LOWER_NEVER = "a veiled mod and a lower tier of a wanted mod are never one of them"
LOWER_SEE_BELOW = "and a veiled mod are never one of them (a lower tier of a wanted mod: the next line)"
HOW_TO_READ = (
    'Green lines are the mods the target asks for. "any mod" is any other mod (the chances count every one); "empty" is a free slot; '
    '"any mod or empty" can be either. A card may stand for several items that play the same way. "Unwanted" mods in a step\'s list are the '
    "rolled mods the target does not ask for: a mod the target asks, a crafted mod, a veiled mod and a lower tier of a wanted mod are never "
    'one of them, and a row names them where it matters. An "attack mod" or "caster mod" is one the game tags so (the tags a "Cannot roll Attack Modifiers" or '
    '"Cannot roll Caster Modifiers" craft blocks); a card says "any attack mod" where the next line reads it.'
)
NOT_COVERED = "What this plan does not cover"
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
NAMED_UNREACHED = "labels-not-reached"  # `planner._limits.NAMED_UNREACHED`
_NOT_TRIED = (OPT_IN, KINDS_NOT_BUILT, STRANDS, "kinds-model-gap", "kinds-not-named")  # "unpriced" keeps its own sentence: which price it lacks (OR-23)
_DROPPED = ("rounds", "display", "state-line", "crafts", "fixed-mod", "quality-type", "proved-unneeded", "quality-finish")  # the search log, said nowhere a player reads (rule 4)
GUARANTEE_WORDS = re.compile(r"\b(the plan|the answer|the odds|the mean)\b", re.I)  # what a "not covered" line says the answer still guarantees (OR-13)
_GAPS = ("model-gap", "kinds-model-gap")  # what the planner cannot work out: always said, whatever its words
# a purchase with no market count behind its price that carries this share of the mean cost is marked as one (#1501; the 5% cut of
# `resting_line`'s parts): a player buying that much of a good no reading saw for sale cannot count on its price
UNPRICED_SHARE = 0.05
PAST_MARKET = "more than the market showed on the day of the prices, so you will pay more or wait for it to refill"  # #1501, option A
STAND_IN_SHARE = 0.2  # a stand-in price behind at least this share of the mean cost is said beside the total (rule 3)


@dataclass(frozen=True)
class PlayerTop:
    """The top of a route section as a player reads it: the "In short" sentences, the facts card's fields (label, lines), and the plain
    list of what the plan does not cover."""

    short: tuple[str, ...]
    facts: tuple[tuple[str, tuple[str, ...]], ...]
    not_covered: tuple[str, ...]


def _names(labels) -> str:
    labels = list(dict.fromkeys(labels))
    return labels[0] if len(labels) == 1 else f"{', '.join(labels[:-1])} and {labels[-1]}"


def _days(newer: str, older: str) -> int:
    return (date.fromisoformat(newer) - date.fromisoformat(older)).days


def how_sure(plan) -> str:
    """How sure the plan is: the planner's one proof sentence (`proof_words`, OR-59), word for word as the text report and the JSON say it
    (#2147); the plan's cost against the guide's, its last part, is the page's next line ("Against the guide")."""
    return f"How sure: {proof_words(plan).sentence}"


def player_top(view, rows) -> PlayerTop:
    """The "In short" sentences, the facts and the "not covered" list of one section (`_route_view._View`, its rows)."""
    plan, risk = view.plan, view.inp.risk
    shift, divine = plan.start_price.chaos, plan.prices.chaos_per_divine
    money, count = view.money, view.count
    short: list[str] = []
    mean = risk.mean.value
    if math.isfinite(mean):
        whole = mean + shift
        split = f": {money(shift)} for the item you buy plus {money(mean)} of crafting" if shift > 0 else ""
        share = whole / divine
        said = f"{share:,.0f}" if share >= 100 else f"{share:.2g}"  # "650 Divine", never "6.5e+02" (readers on R20)
        short.append(f"Average cost {money(whole)} ({said} Divine){split}.")
    if math.isfinite(risk.p90.value):
        short.append(f"9 runs in 10 cost {money(risk.p90.value + shift)} or less.")
    uses = view.price_uses()
    counted = _counts(view)
    if math.isfinite(mean):  # rule 3: a cost that rests on prices no market reading backs, or on more than a market holds
        market, named = market_line(view, uses, counted, mean + shift)  # a plan that buys past what the market showed: a lower figure (#1501)
        line = resting_line(view, uses, counted, mean + shift, said=named)
        if line:
            short.append(line)
        if market:
            short.append(market)
    if view.inp.label == view.planner_label:
        short.append(how_sure(plan))
        if view.inp.guide is not None:  # the plan's cost against the guide's, as the proof sentence says it (OR-59); the steps in the facts card
            against = proof_words(plan, view.inp.guide, recorded=view.inp.guide_recorded, completed=view.inp.guide_completed).against.strip()
            if against:
                short.append("Against the guide: " + against)
    path = usual_path(rows, imprint_ways(view))
    if path:
        short.append(path)
    facts: list[tuple[str, tuple[str, ...]]] = []
    facts.append(("Buy", tuple(shopping(view, rows, uses))))
    estimates = tuple(estimate_lines(view, uses))
    if estimates:
        facts.append(("Prices are estimates", estimates))
    trust = tuple(trust_lines(view))
    if trust:
        facts.append(("Rules taken on trust", trust))
    implicit = view.implicit_lines()
    if implicit and view.any_base() is not None and implicit[0].startswith("not asked: the base's own implicit ("):  # rule 15: any base keeps its own
        own = implicit[0].removeprefix("not asked: the base's own implicit (").removesuffix(") stays as it is")
        base = view.data.base_items[view.ab.base_id].name
        article = "an" if base[:1].lower() in "aeiou" else "a"
        implicit = [f"not asked: the item keeps the implicit of its own base ({article} {base}'s is {own}; another base has its own)"]
    if implicit:
        facts.append(("Implicit", tuple(implicit)))
    lower = getattr(view, "lower_tier_lines", lambda: [])()  # where the plan counts a lower tier as unwanted, the legend says so (R20, audit 102)
    legend = HOW_TO_READ.replace(LOWER_NEVER, LOWER_SEE_BELOW) if lower else HOW_TO_READ
    facts.append(("How to read a card", (legend, *lower, *getattr(view, "tagged_mods", lambda: [])())))
    return PlayerTop(tuple(short), tuple(facts), tuple(not_covered(view)))


def _beyond(use, units: float) -> str:
    """What the page knows of whether `units` of `use` can be bought: "" when the market reading holds them."""
    if use.paid_as is not None:
        return "no market count exists for them"
    if use.depth is not None and units > use.depth:
        return f"more than the market was seen to hold ({use.supply or units_text(use.depth) + ' units'})"
    if use.depth is None and use.marks:
        return "the market's count is not recorded"
    return ""


def market_line(view, uses, counted, whole: float) -> tuple[str, frozenset[str]]:
    """One plain line of "In short" (#1501, option A), and the goods it names: what the plan buys over a whole craft past its price's market
    reading (`PriceUse.depth`), and the large purchases with no market count behind their price, each with its count, and what that means
    to a player. No cost changes: the price of a unit stays the reading's.

    * Past a count the reading made (a day's trade, the listings of a trade search): more than the market showed, so a player pays more
      or waits; the average cost is then a lower figure.
    * Past a count the reading stopped at (poe.ninja's listings stop at 399: "at least 399"): the market may not hold that many.
    * No market count (a stand-in, a vendor recipe's share: a marked price, or goods paid as another resource) on a purchase that
      carries at least `UNPRICED_SHARE` of the mean cost `whole`: nothing says the market holds it. The Chaos Orb, the unit every price is
      in, has neither a mark nor a depth and is never one.
    The start item is bought one listing at a time and said at step 1. ("", empty) when the plan buys nothing so."""
    start = view.plan.start_price.name
    past, capped, unpriced = [], [], []
    for use in uses:
        units = units_of(use, counted)
        if use.name == start or not units or not math.isfinite(units) or units <= 0:
            continue
        name = (view.plan_name(use.name) or use.name).split(" (any rare beast")[0]
        cost = units * use.chaos
        if use.depth is not None and use.paid_as is None:
            market, supply = use.market()  # a hand-set price's search: judged against the listings it found (#2117)
            if units > market:
                (capped if supply.startswith("at least ") else past).append((cost, use.name, f"about {uses_text(units)} {name} against {supply}"))
        elif (use.paid_as is not None or use.marks) and cost >= UNPRICED_SHARE * whole:
            unpriced.append((cost, use.name, f"about {uses_text(units)} {name}"))
    if not past and not capped and not unpriced:
        return "", frozenset()
    order = lambda parts: [text for _, _, text in sorted(parts, key=lambda part: -part[0])]  # noqa: E731
    said = []
    if past:
        said.append(f"{_names(order(past))}: {PAST_MARKET}")
    if capped:
        said.append(f"{_names(order(capped))}: past the count of listings seen, which stops there, so the market may not hold that many")
    if unpriced:
        said.append(f"{_names(order(unpriced))}, whose price no market count backs: nothing shows the market holds that many")
    # the direction first: "may be a lower figure" was read as "may cost less" (crafter on R20, R17)
    # "too low, a lower figure" did not parse (crafter on R10, #2103): the figure's name in brackets, as a clause of its own
    head = "The average cost above is too low, so read it as a lower figure of the craft's cost" if past else "The average cost above may be too low, so read it as a lower figure of the craft's cost"
    tail = "the craft costs more than this page says" if past else "the craft may cost more than this page says"
    names = frozenset(name for parts in (past, capped, unpriced) for _, name, _ in parts)
    return f"{head}: over the whole craft the plan buys {'; and '.join(said)}. If so, {tail}, by an amount no price reading shows.", names


def resting_line(view, uses, counted, whole: float, said: frozenset[str] = frozenset()) -> str:
    """One plain line of "In short" (rule 3, #1695, #1680, #1655, #1682): when prices no market reading backs (a stand-in, a recipe's
    share of another price, a thin or wider reading: a marked price), or a count past what the market was seen to hold, carry at least
    `STAND_IN_SHARE` of the mean cost, the share and the count of each, and that the total moves with them. "" otherwise."""
    start = view.plan.start_price.name
    parts, carried, beyond = [], 0.0, []
    for use in uses:
        units = units_of(use, counted)
        if not units or not math.isfinite(units) or units <= 0 or (use.name == start and not use.marks):
            continue
        past = "" if use.name == start else _beyond(use, units)  # the start item is bought one at a time, its listings said at step 1
        if not use.marks and not past:
            continue
        cost = use.chaos * units
        if cost < 0.05 * whole:  # a small part says nothing of the total
            continue
        carried += cost
        name = view.start_words() if use.name == start else (view.plan_name(use.name) or use.name).split(" (any rare beast")[0]  # the short name: the shopping list says what it is
        why = player_text("; ".join(dict.fromkeys(mark.reason.split("; ")[0] for mark in use.marks))) if use.marks else "a market price"
        parts.append((cost, f"{uses_text(units)} {name} at {view.money(use.chaos)} each ({why})"))
        if past and use.name not in said:  # a good `market_line` names is said there (#1501)
            beyond.append(f"about {uses_text(units)} {name} in all ({past})")
    if not parts or carried < STAND_IN_SHARE * whole:
        return ""
    parts.sort(key=lambda part: -part[0])
    share = carried / whole
    lead = "Most of the cost" if share >= 0.5 else "Part of the cost"
    line = (
        f"{lead} rests on prices no market reading backs: {view.money(carried)} of {view.money(whole)} ({share:.0%}) is "
        f"{_names([text for _, text in parts])}."
    )
    if beyond:
        # a count used up one at a time over the craft, never a buy at once ("you can buy that many" read as nonsense, readers of w0256)
        line += f" Nothing shows the market holds that many over the whole craft: {_names(beyond)}."
    # whether the market holds that many is `market_line`'s own sentence when it names any good: said once (#2103)
    return line + (" If they cost more, the plan costs more." if said else " If they cost more, or cannot be had, the plan costs more.")


USUAL_PATH_STEPS = 5  # a page of more steps than this gets a "usual path" line (rule H3)


_STEP_ARROW = re.compile(r"→ step (\d+)$")


def onward_link(row) -> int | None:
    """The one step a row with no list of results sends its item to, as the rendered page shows it (#1753): the link of its "Then" field,
    else the "→ step N" of the caption inside its card (a way on to the row right below has no link in the field: the arrow between the
    rows shows it, #1442). None when the page shows neither."""
    then = _field_of(row.player or (), THEN)
    for text in (then.lines[0].anchor if then is not None and then.lines else "", getattr(row, "caption", "") or ""):
        found = _STEP_ARROW.search(text)
        if found:
            return int(found.group(1))
    return None


def _way(outcome) -> tuple:
    """Where a result sends the item: its link, or its words where it has none ("done")."""
    return (outcome.to, outcome.place if outcome.to is None else "")


@dataclass(frozen=True)
class ImprintWays:
    """What the usual path needs of a plan that imprints (#1758): the rows that make an imprint (`made`) and that restore one
    (`restores`), whether the item holds one imprint at most (`one_held`), and per row and per whether the item holds an imprint, the
    shares of its ways on (`ways[(row, held)]`: `(to, "")` for a step (the first finish step where the mods are made and the plan has
    finish steps), `(None, "done")` for the finished item, `(row, AGAIN)` for a use
    that stays), weighed over the items a use leaves that hold an imprint or not. The rows that make or restore an imprint have none:
    their way on is the row's own."""

    made: frozenset[int]
    restores: frozenset[int]
    one_held: bool
    ways: dict[tuple[int, bool], dict[tuple, float]]


AGAIN = "use it again"


def imprint_ways(view) -> ImprintWays | None:
    """`ImprintWays` of the page's plan, from its steps (`view.flow`); None for a plan that makes no imprint."""
    made, restores, held_counts = set(), set(), set()
    moves = {}
    for step in view.flow.steps:
        if step.action is None or step.action.label in (RESTART, DRAW_LABEL):
            continue
        move = view.plan.offer_of(step.action).offer.action.imprint_move()
        if move is None:
            continue
        moves[step.number] = move
        (restores if move.restore else made).add(step.number + 1)
        if not move.restore:
            held_counts.add(move.held)
    if not made:
        return None
    # the finished mods go on to the finish steps where the plan has any, as the row's own list says (`_View.outcomes`)
    finish = getattr(view, "finish_row", None)
    done = (finish, "") if finish is not None else (None, "done")
    ways: dict[tuple[int, bool], dict[tuple, float]] = {}
    for step in view.flow.steps:
        if step.action is None or step.number in moves or step.action.label == RESTART:
            continue
        if any(len(edge.shares) != len(edge.states) for edge in step.edges):  # no per-item shares: the ways as the page lists them
            continue
        for edge in step.edges:
            if edge.kind == "goal" or edge.to is None:
                key = done
            elif edge.to == step.number:
                key = (step.number + 1, AGAIN)
            else:
                key = (edge.to + 1, "")
            for state, share in zip(edge.states, edge.shares):
                held = bool(getattr(state, "imprints", ()))
                at = ways.setdefault((step.number + 1, held), {})
                at[key] = at.get(key, 0.0) + share
    # a restart keeps what the item holds of imprints as the planner holds them (its landings keep them): the path's item keeps its state
    return ImprintWays(frozenset(made), frozenset(restores), held_counts == {1}, ways)


def usual_path(rows, imprints: ImprintWays | None = None) -> str:
    """The chain of steps an item most often takes (rule H3): from step 2, each step's commonest way on (a step most uses of which stay is
    "again and again"), until the item is done or comes back to a step already named. "" for a page of few steps. Where the commonest way
    on gives the item up (a restart row), the path follows the commonest way that goes on, and the restart loop is said as such after the
    arrows (#2204: R04 read "steps 2 → 3 → 5 → back to 2", the Fracturing Orb's miss and the item bought again, and never showed the way
    an item that goes on takes).

    A plan that imprints (`imprints`, #1758): the item holds no imprint until the path passes a step that makes one, and none after a
    restore where the item holds one at most; at each step the commonest way on is the one of the items that hold an imprint or not as
    the path's item does, so the path never sends the item to restore an imprint it was not given yet. A step is named again when the
    item comes back holding an imprint where it held none (or the other way): "back to" a step is to it with the item as it was there."""
    if len(rows) <= USUAL_PATH_STEPS:
        return ""
    by_number = {row.number: row for row in rows}
    restarts = {row.number for row in rows if row.title.startswith(RESTART_TITLE)}
    restarted: list[tuple[int, int, float]] = []  # (step, its restart, the share of the step's ways on that go there)
    parts, seen, number = [], {}, 2
    knowns: list[dict | None] = []  # per step named, the ways of its items as the path's item holds an imprint or not (None: the row's list)
    held: bool | None = False if imprints is not None else None
    while number in by_number and (number, held) not in seen:
        seen[(number, held)] = len(parts)
        row = by_number[number]
        known = imprints.ways.get((number, held)) if imprints is not None and held is not None else None
        if known and math.fsum(known.values()) > 0:
            whole = math.fsum(known.values())
            stay = math.fsum(share for (to, place), share in known.items() if place == AGAIN) / whole
            ways = {way: share for way, share in known.items() if way[1] != AGAIN}
        else:
            stay = math.fsum(outcome.chance for outcome in row.outcomes if outcome.place == AGAIN)
            ways = None
        knowns.append(known if ways is not None else None)
        onward = [outcome for outcome in row.outcomes if outcome.place != AGAIN]
        parts.append(f"{number}" + (" again and again" if stay >= 0.5 else ""))
        if imprints is not None:  # the step's own move of the imprint: made, or restored and so used up
            if number in imprints.made:
                held = True
            elif number in imprints.restores:
                held = False if imprints.one_held else None
        if not row.outcomes:
            target = onward_link(row)
            if target is None:  # no way on that the page shows: the path stops here, with no arrow it could not resolve (#1753)
                break
            number = target
            continue
        if not onward:
            break
        if ways is None:
            # the commonest result is the way on most uses take, summed over the list lines that go there (crafter on R17: step 5 sent 53%
            # of its uses to step 11 over many lines and 43% to step 8, yet its single largest line, to step 8, named the arrow)
            ways = {}
            for outcome in onward:
                ways[_way(outcome)] = ways.get(_way(outcome), 0.0) + outcome.chance
        if not ways:
            break
        to, place = max(ways, key=lambda key: ways[key])
        going = {way: share for way, share in ways.items() if way[0] not in restarts}
        if to in restarts and going:  # the commonest result gives the item up: said as the restart loop, the path follows the item that goes on (#2204)
            share = math.fsum(value for way, value in ways.items() if way[0] in restarts) / math.fsum(ways.values())  # every restart way (checker)
            if all(said[0] != number for said in restarted):  # a step met again with another imprint held is said once (checker)
                restarted.append((number, to, share))
            to, place = max(going, key=lambda key: going[key])
        if to is None:  # no link: "done" only when the result is the end; another line with no link ends the path unsaid (#1753)
            if place == "done":
                parts.append("done")
            break
        number = to
    else:
        if (number, held) in seen:  # the walk came back to a step it named: "back to" that step, the arrow its link shows
            parts.append(f"back to {number}")
    said = "Usual path: steps " + " → ".join(parts) + "."
    # the restart loops the path left, after the arrows' own sentence and its note, which the page lint reads together (checker)
    gave_up = "".join(_restart_words(step, to, share, by_number) for step, to, share in restarted)
    arrows = "the commonest result of each step that does not give the item up" if restarted else "the commonest result of each step"
    if parts and parts[-1].startswith("back to "):  # a loop of commonest results never ends by itself: say what leaves it (crafter on R17)
        first = seen[(number, held)]
        loop = [by_number[int(part.split()[0])] for part in parts[first:-1]]
        ends = [row.number for row in rows if row.final]
        last = f" The item is finished at step{'s' if len(ends) > 1 else ''} {_names([str(n) for n in ends])}." if ends else ""
        # the arrow chain keeps its own sentence before "(The arrows", which the page lint reads (checker): the loop's words come after
        return said + f" (The arrows follow {arrows}, so this is not the whole play.){gave_up} The item goes round steps {_names([str(row.number) for row in loop])} until a result takes it out of them{loop_exits(loop, knowns[first:])}.{last}"
    return said + f" (The arrows follow {arrows}; the plan loops, so this is not the whole play.)" + gave_up


RESTART_TITLE = "Restart"  # the title a restart row begins with (`_View`'s restart rows: "Restart: buy ... again")


def _restart_words(step: int, restart: int, share: float, by_number) -> str:
    """The restart loop a usual path leaves (#2204): most of a step's results give the item up, and the path follows the one that goes on.
    R04 read "steps 2 → 3 → 5 → back to 2", the Fracturing Orb's miss, and never showed the way an item that finishes takes."""
    back = onward_link(by_number[restart]) if restart in by_number else None
    again = f" (it starts again at step {back})" if back is not None else ""
    return f" At step {step}, ≈{share:.0%} of the ways on give the item up for the restart at step {restart}{again}; the arrows follow the item that goes on."


LOOP_EXITS_NAMED = 4  # the most ways out of a usual path's loop its line names one by one; the rest are "another step"
LOOP_EXIT_SHARE = 0.01  # a way out under this share of the loop's exits is "another step"


def loop_exits(loop, knowns=None) -> str:
    """Where the rarer results of a usual path's loop send the item (crafter on R17: the loop named only the step that finishes the item,
    where almost every exit went to the imprint steps): each step a result outside the loop goes to, by its share of the loop's exits (a
    result's share of its step's uses times the step's expected uses in a run), commonest first. "" where the loop's rows show no way out. `knowns[i]`, where given and not None, are the ways of the items of
    `loop[i]` that hold an imprint or not as the path's item does there (`ImprintWays`, #1758): a share of all the step's uses, read in
    place of the row's list."""
    inside = {row.number for row in loop}
    weights: dict[str, float] = {}
    for at, row in enumerate(loop):
        known = knowns[at] if knowns is not None and at < len(knowns) else None
        if known is not None:
            for (to, place), share in known.items():
                if place == AGAIN or to in inside:
                    continue
                where = f"step {to}" if to is not None else FINISHED
                weights[where] = weights.get(where, 0.0) + share * (row.uses if row.uses else 1.0)
            continue
        for outcome in row.outcomes:
            if outcome.place == "use it again" or outcome.to in inside:
                continue
            where = f"step {outcome.to}" if outcome.to is not None else (FINISHED if outcome.final or outcome.place == "done" else None)
            if where is not None:
                weights[where] = weights.get(where, 0.0) + outcome.chance * (row.uses if row.uses else 1.0)
    whole = math.fsum(weights.values())
    if whole <= 0:
        return ""
    ranked = sorted(weights.items(), key=lambda item: -item[1])
    named = [(where, weight / whole) for rank, (where, weight) in enumerate(ranked[:LOOP_EXITS_NAMED]) if rank == 0 or weight / whole >= LOOP_EXIT_SHARE]
    if FINISHED in weights and all(where != FINISHED for where, _ in named):  # the way out that ends the craft is always named (checker)
        named.append((FINISHED, weights[FINISHED] / whole))
    left = [(where, weight) for where, weight in ranked if all(where != kept for kept, _ in named)]
    if len(left) == 1:  # one way out left: named, whatever its share
        named.append((left[0][0], left[0][1] / whole))
    elif left:
        named.append(("another step", math.fsum(weight for _, weight in left) / whole))
    texts = [f"{'< 1%' if share < 0.01 else f'≈{share:.0%}'} {'end with the item finished' if where == FINISHED else f'to {where}'}" for where, share in named]
    texts[0] = texts[0].replace(" end with", " of the times it leaves end with", 1) if named[0][0] == FINISHED else texts[0].replace(" to ", " of the times it leaves go to ", 1)
    return ": " + (texts[0] if len(texts) == 1 else f"{', '.join(texts[:-1])} and {texts[-1]}")


FINISHED = "finished"  # a way out of a loop that ends the craft (`loop_exits`)


def _steps_of(view, rows) -> dict[str, list[int]]:
    """Each priced resource by the rows that buy it."""
    found: dict[str, list[int]] = {}
    for step in view.flow.steps:
        if step.action is None or step.action.label in view.unpriced_labels:
            continue
        priced = view.plan.offer_of(step.action)
        stand_ins = priced.offer.action.stand_ins(view.data)
        # a start over's second orb is used in the start over's row, its own row only reads what it made (#1961)
        senders = view.wipe_senders(step)
        for name, *_ in priced.parts:
            for each in ([stand_ins[name].goods] if name in stand_ins else [name]):
                at = found.setdefault(each, [])
                at.extend(row for row in (senders or [step.number + 1]) if row not in at)
    for at, step in enumerate(view.finishing):
        for name, *_ in step.priced.parts:
            found.setdefault(name, []).append(view.finish_row + at)
    return found


def _counts(view) -> dict[str, float]:
    """The units of each priced resource a run uses on average, by the steps' mean uses (the page's own figures)."""
    found: dict[str, float] = {}
    for step in view.flow.steps:
        if step.action is None or step.action.label in view.unpriced_labels or step.uses is None:
            continue
        priced = view.plan.offer_of(step.action)
        stand_ins = priced.offer.action.stand_ins(view.data)  # goods paid as another resource: counted as the goods, not as that resource (R10's beasts)
        for name, units, *_ in priced.parts:
            if name not in stand_ins:
                # a step whose own uses are not finite makes its goods' count not computed (inf), never the sum of the other steps (#2004)
                found[name] = math.inf if not math.isfinite(step.uses) else found.get(name, 0.0) + step.uses * units
    for step in view.finishing:
        for name, units, *_ in step.priced.parts:
            found[name] = found.get(name, 0.0) + float(step.uses) * units
    start = view.plan.start_price.name
    if start:  # the start item, bought once and again at each restart (rule H9: the money line counts every purchase)
        again = math.fsum(step.uses for step in view.flow.steps if step.action is not None and step.action.label == view.restart_label and step.uses is not None)
        found[start] = 1.0 + again if math.isfinite(again) else math.inf  # a restart used without end: not computed, never "1" (#2004)
    return found


def units_of(use: PriceUse, counted: dict[str, float]) -> float | None:
    """The units of `use` a run buys on average: the plan's solved count where it is finite, else the steps' own count (`_counts`, a route
    whose visits have no finite mean still has finite uses of its steps), else what was solved (None, or not finite: "could not be computed").
    Since the page solves every good (#2004), a deep market's count is asked too, and an unsolved one must not hide the steps' figure."""
    if use.uses is not None and math.isfinite(use.uses):
        return use.uses
    return counted.get(use.name, use.uses)


def shopping(view, rows, uses: tuple[PriceUse, ...]) -> list[str]:
    """The shopping list (rule 17): each thing bought, its price, how many on average, which step."""
    steps = _steps_of(view, rows)
    counted = _counts(view)
    start = view.plan.start_price.name
    lines = []
    for use in uses:
        if use.name == view.divine_name and use.name not in steps:
            continue
        where = steps.get(use.name, [])
        units = units_of(use, counted)
        if not where and not units and any(other.paid_as == use.name for other in uses):  # the currency a stand-in is paid in, bought as that (#1747)
            continue
        many = (
            "" if units is None
            else f", you {'buy' if use.name == start else 'use'} about {uses_text(units)}" if math.isfinite(units)
            else ", how many you use could not be computed"  # the visits were not solved: never "about inf" (#1983)
        )  # fmt: skip
        at = " (step 1)" if use.name == start else f" (step{'s' if len(where) > 1 else ''} {_names(map(str, where))})" if where else ""
        name = view.start_words() if use.name == start else view.plan_name(use.name) or use.name
        lines.append(f"{name}: {view.money(use.chaos)} each{many}{at}")
    price = view.plan.start_price
    if start and price.bought and getattr(price, "made", None) is None and start not in {use.name for use in uses}:
        units = counted.get(start)  # a start price no price file holds (one given to the run): bought all the same (#891)
        many = "" if units is None else f", you buy about {uses_text(units)}"
        lines.insert(0, f"{view.start_words()}: {view.money(price.chaos)} each{many} (step 1)")
    return lines


_PLAYER_WORDS = (  # the planner's words in a price or rule note, as a player reads them (readers on R10, #1709)
    ("a fixed price the planner sets: no price list holds them", "a set price of about what the cheapest red beasts are said to sell for: no price list holds them and no listing was read"),
    ("a fixed price the planner sets", "a guess"),
    ("the planner's own default", "a guess"),
    ("the planner copies", "it is taken to work like"),
    ("the planner's", "the plan's"),
    ("the planner", "the plan"),  # "the plan uses 100,000", not "this page uses" (checker)
)


def player_text(text: str) -> str:
    for old, new in _PLAYER_WORDS:
        text = text.replace(old, new)
    return text


def estimate_lines(view, uses: tuple[PriceUse, ...]) -> list[str]:
    """The prices that are estimates, each with why, and the dates of the prices with their age against the newest (rule 17)."""
    lines = []
    price = view.plan.start_price
    start_listed = any(use.marks and use.name == price.name for use in uses)
    if price.name and price.bought and getattr(price, "made", None) is None and not start_listed:  # the start price's source and date, always (#891, #1046)
        lines.append(f"{view.start_words()} {view.money(price.chaos)} (the item you buy): {view.start_price_source()}.")
    for use in uses:
        if use.marks:
            name = view.start_words() if use.name == view.plan.start_price.name else view.plan_name(use.name) or use.name
            reasons = "; ".join(mark.reason for mark in use.marks)
            lines.append(plain_base_names(view.data, player_text(f"{name} {view.money(use.chaos)}: {reasons}. Source: {use.source}.")))  # no base id (#2260)
    dated: dict[str, list[str]] = {}
    for use in uses:
        found = _DATE.findall(use.source)
        if found:
            dated.setdefault(found[-1], []).append(view.plan_name(use.name) or use.name)
    if dated:
        newest = max(dated)
        for when in sorted(dated):
            if when == newest:
                continue
            names = dated[when]
            said = _names(names) if len(names) <= 4 else f"{_names(names[:3])} and {len(names) - 3} more"
            lines.append(f"Prices of {when} ({said}): {_days(newest, when)} days older than the newest price on this page ({newest}); check today's prices.")
    lines.append(f"Divine Orb = {view.money(view.plan.prices.chaos_per_divine).removeprefix('≈ ')}: the Divine figures of this page are at this rate.")
    return lines


def trust_lines(view) -> list[str]:
    """The approximate rules the plan's steps read, each with the steps that read it (rule 16); prices are under "Prices are estimates"."""
    plan, data = view.plan, view.data
    by_claim: dict[str, list[int]] = {}
    for step in view.flow.steps:
        if step.action is None or step.action.label in view.unpriced_labels:
            continue
        try:
            claims = view.plan.offer_of(step.action).offer.action.claims(data)
        except (AttributeError, ValueError):
            continue
        for claim in claims:
            by_claim.setdefault(claim, []).append(step.number + 1)
    for at, step in enumerate(view.finishing):
        for claim in step.priced.offer.action.claims(data):
            by_claim.setdefault(claim, []).append(view.finish_row + at)
    lines = []
    for item in approximate_inputs(plan, view.inp.policy, data, view.price_uses()):
        if item.claim.startswith(PRICE_CLAIM):
            continue
        rows = sorted(set(by_claim.get(item.claim, [])))
        head = f"Step{'s' if len(rows) > 1 else ''} {_names(map(str, rows))}: " if rows else ""
        lines.append(head + player_text(approximate_page_line(item)))
    rows = getattr(view, "lock_rule_steps", lambda: [])()
    if rows:  # a rule the plan rests on, checked against the game, not approximate (#1743)
        lines.append(
            f"Step{'s' if len(rows) > 1 else ''} {_names(map(str, rows))}: a side lock (Suffixes Cannot Be Changed, Prefixes Cannot Be Changed) is a "
            "mod of the other side, so a reroll keeps the locked side and takes the lock off; the plan crafts it again before each use "
            "(the wiki's metamod table and Craft of Exile's emulator)"
        )
    return list(dict.fromkeys(lines))


_SEARCH_LOG = re.compile(r"\bstates?\b|\bbuilt \d[\d,]* of the [\d,]+ actions\b|\bthe model\b")  # planner counts a player cannot use (checker)
BUDGET, RISK = "time-and-memory", "risk"  # the kinds of `planner._limits.budget_limit` and `risk_limits`
_RISK_WHY = re.compile(r" \(the run's time limit was reached[^()]*(?:\([^()]*\)[^()]*)*\)")
# what a stopped search keeps, as the page says it: the planner's words (`planner.SEARCH_KEPT`) name "the figure below which no plan can cost",
# a figure the stop note does not give (OR-59: a floor of the methods searched proves nothing over every method), and that the plan shown is
# the best found by then the note's own first sentence says: the page drops them (#1908, crafters on R13 and R09)
PAGE_KEPT = {SEARCH_KEPT: ""}
_LIMIT_FIGURE = re.compile(r"(time|memory) limit of ([\d,.]+ ?(?:s|GB|MB|KB|GiB|MiB))")


def budget_words(limit, timed: bool = False) -> str:
    """What a run's time or memory limit stopped, as a player reads it: which limit, its figure, and what the plan still is. `timed`: the page
    gives the run's whole search time in its own note (`stage_words`), so the time limit is named with no figure: one time figure for the run
    (#1953: R04's "stopped at its time limit (2,984 seconds)" beside "It searched for 60 minutes in all")."""
    found = list(dict.fromkeys(_LIMIT_FIGURE.findall(" ".join(limit.names))))
    said = (
        _names([f"its {kind} limit" + ("" if kind == "time" and timed else f" ({_seconds(figure) if kind == 'time' else figure})") for kind, figure in found])
        if found else "its time or memory limit"
    )  # fmt: skip
    kept = [name.split("): ", 1)[1] for name in limit.names if "): " in name]  # what each stopped part kept, by its own words (checker, OR-13)
    kept = [PAGE_KEPT.get(said, said) for said in kept if PAGE_KEPT.get(said, said)]
    tail = f" What each part that stopped kept: {'; '.join(dict.fromkeys(kept))}." if kept else ""
    return (
        f"The run stopped at {said}, before every method was checked: the plan shown is the best found by then, and its mean cost is "
        f"the exact mean of the plan shown.{tail}"
    )


def _seconds(figure: str) -> str:
    number = re.fullmatch(r"([\d,]+(?:\.\d+)?) ?s", figure.strip())
    if number is None:
        return figure
    seconds = float(number.group(1).replace(",", ""))
    if seconds >= 3600 and seconds % 3600 == 0:
        return f"{seconds / 3600:g} hour{'s' if seconds != 3600 else ''}"
    if seconds >= 60 and seconds % 60 == 0:
        return f"{seconds / 60:g} minutes"
    return f"{seconds:,.0f} seconds"


def searched_methods(view) -> set[str]:
    """The methods offered, other than the plan's own, that the search checked to the end, by their game names: the planner's list
    (`planner.searched_methods`, the one the text report and the JSON name, #2147) less the methods of the plan's steps (an action offered by
    hand with no kind by its label, #2148 F2); empty for a given route (#1521)."""
    if view.proof is None:
        return set()
    return set(proof_words(view.plan).searched) - own_methods(view)


def own_methods(view) -> set[str]:
    """The methods of the plan's steps, by their game names (`method_of`): the catalog kinds of `plan_kinds`, and the label of an action
    offered by hand with no kind (#2148 F2)."""
    own = {method_name(kind) for kind in view.plan_kinds()}
    for step in view.flow.steps:
        if step.action is not None and step.action.label not in (RESTART, DRAW_LABEL):
            own.add(method_of(view.plan.offer_of(step.action)))
    return own


def not_covered(view) -> list[str]:
    """What the plan does not cover, as one plain list (rule 4): the methods tried but not checked to the end (a kind the plan itself uses
    is said so), the methods not tried, the methods that cannot help this target, then the other limits a player needs, in their sentences."""
    used = {method_name(kind) for kind in view.plan_kinds()}
    proof = view.proof
    tried, untried, useless, other = [], [], [], []
    timed = any(limit.what.startswith(STAGE_OPENINGS) for limit in view.page_limit_list())  # the run's whole time is said there (#1953)
    for limit in view.page_limit_list():
        if limit.kind in _DROPPED:
            continue
        labels = [view.plain(label) for label in limit.labels]
        if limit.kind == KINDS_NOT_TRIED:
            names = untried_names(limit, proof) if proof is not None else tuple(method_name(label) for label in limit.labels)
            tried += [f"{name} (other uses than this plan's own)" if name in used else name for name in names]
        elif limit.kind == CORRUPTING:
            useless.append("corrupting crafts (the target takes no corrupted item)")
        elif limit.kind == NAMED_UNREACHED:  # named by the run's methods, never takeable from this start (#2120)
            useless += [f"{label} (no item made from this start item takes it)" for label in labels]
        elif limit.kind == KINDS_NOT_BUILT and "only the sockets" in limit.why:
            useless.append("socket crafts (the target asks for no sockets)")
        elif limit.kind in _NOT_TRIED:
            untried += labels
        elif limit.kind == BUDGET:  # the stages a time or memory limit stopped, in a player's words, not the planner's (22 readers of unseen pages)
            other.append(budget_words(limit, timed))
        else:
            text = player_text(view.limit_line(limit).text)
            if limit.kind == RISK and text.startswith("Not computed: "):
                text = _RISK_WHY.sub(" (the run's time ran out before they were worked out)", text, count=1)
            if limit.kind in _GAPS or not _SEARCH_LOG.search(text):  # a count of the planner's states or actions is search log (rule 4); a model gap never is
                other.append(text)
    lines = []
    # every other method offered was searched to the end: named, so a player sees what was considered (OR-59; #1521: R24's Veiled Exalted
    # Orb, offered, was in neither list); the plan's own methods are its steps
    # by method, as the other lists name them: a method also among those not fully checked is not said searched (checker: R13's beast
    # crafts and R24's picks were in both lists)
    said = {name.removesuffix(" (other uses than this plan's own)") for name in tried} | set(untried) | used
    searched = sorted(searched_methods(view) - said)
    if searched:
        lines.append(f"Other ways, searched to the end: {_names(searched)}. The plan shown is the best the search found with them too.")
    if tried:
        lines.append(f"Other ways, tried but not fully checked: {_names(tried)}. The plan shown is the best the search found; a plan that uses them may cost less.")
    if untried:
        lines.append(f"Not tried (not offered yet, or not set for this run): {_names(untried)}. The plan is the best among the methods offered; a method not tried could be cheaper.")
    if useless:
        lines.append(f"Cannot help this target: {_names(useless)}. The plan is unaffected: none of them could help.")
    lines += other
    return lines


__all__ = ["GUARANTEE_WORDS", "HOW_TO_READ", "NOT_COVERED", "PlayerTop", "how_sure", "player_top"]
