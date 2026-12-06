"""The route view (ticket #78): a plan or a given route as the model of one HTML page.

`route_input(plan)` and `given_route_input(plan, route, result)` say what is drawn: the planner's own
policy, or a given route evaluated as a fixed policy. `build_section(inp, data, buy)` turns one of them
into a `RouteSection` (a goal card on top, then one row per step: the step card and the item card of the
state after it); `write_route_page(...)` builds the sections, renders them with `_route_html.render_page`
and writes the file. The model is plain frozen dataclasses so tests read it directly.

Rows. Row 1 is always the start: a buy of the start item (its trade search link when a buy spec is
given). The other rows are the steps of `_route_flow.build_flow` over the policy: one row per player action
(OR-18), the states on which the policy takes the same action, whatever their chances. Row number = flow
step number + 1. A step's card has these fields in this order, one that does not apply left out: Goal,
Accepts, Trade, Chance per use, Tier chances, Cost per use, Uses on average, Step cost, On failure. Chances
only, never how a mechanic works. A step with no action (the dead end of a policy, the gap of a given route)
is a row titled "No action" that says why.

The states of a row are item states. A plan shown by its lumped chain (R04, R14) still has its rows made from the item states of
its policy (`RouteInput.chain`, `_route_chain`), never from the shown member of a block: what a row says of an item (a mod lost, the
tiers a draw can add) is a fact about items, and a block's members can differ in it.

The chances of a row are the exact mixture of those of its states (OR-20): the sum over the states of (expected
visits x chance) over the expected visits of the row (`_route_flow`). Chance per use lists the outcomes that do not lose
a wanted mod, one line per place they lead to: the target, the same step again ("not yet, this step again"), another step, each
named by the item that goes there and the action it goes on with (", then Orb of Annulment", #1442), and by its step ("→ step 7"): only a
step whose one place is the row right below leaves it to the arrow between the rows, so that a loop back to an earlier step reads as one (a
sure step's one outcome included, under "Next step"). On failure lists the outcomes that
lose a wanted mod the item came to the step with (a leaf of the target that was met and no longer is; a mod only an earlier use of the same
step gave is a miss, not a loss, #889), or land in a step that restarts or has no action (PRES-6: never decided by what the item still costs
to finish). A restart's own row says where it goes under "Next step": buying the item again is that step, not its failure (#892). Uses on
average, when an item comes to a step more than once in a run (restarts, returns), says the uses each time, the times and the sum (#892).
A use that consumes nothing (an unveil, a pick, the draw of a bought listing) costs "free", never the planner's epsilon (#1442). A branch whose
landing items differ from the card after the step has its own item card under it. Tier chances (OR-31): when the step
can add a mod of a family the target wants, one line per family with the chance of each tier and of none (`_route_tiers`),
mixed the same way. Accepts, on a craft with several outcomes, says how many mods the accepted results may have (when
every mod is tracked) and that the rest is any. A step that cannot reach the target says "never finishes from here" in
place of its uses. An essence of level 5 or more has a last field, Note: it reforges a rare, keeping a fractured mod
only where the item holds one, so no Scouring.

Every mod line has one format, the game's text with its ranges and the tier (`+(100-114) to maximum Life · T1`,
see `_route_card`). The bought start item shows its known mods that way and the rest of a rare as `any mod or
empty`. A given route that does what the planner's policy does is not drawn again (`merge_sections`): the goal
card says so in a line; one that differs is drawn with its differing steps only, linking the shared ones.

Words about the item come from the compressed states of the step's outcomes: a requirement leaf that
becomes met or is lost, a mod fractured, crafted mods added or removed, else the wanted mods or open slots its items have and the
other branches' lack (`item_words`). When nothing tells two outcomes apart the line names the action the item goes on with.

Numbers: money is `≈ 12 c` (3 significant digits, thousands commas, `≈` only when rounded), chances
`37%`, `≈4.3%`, `0.093%`, uses `≈ 1.1`. A route that never finishes has no cost numbers at all.

The step cost of a row is uses x cost per use, so the buy plus the step costs add up to the risk run's
mean plus the start price (`StepRow.cost` holds the number for a test). Reaches into
`_route_card._StateReader` for the text of a goal leaf, and into the plan's abstraction only through
what `_route_card` already reads.
"""

import dataclasses
import functools
import json
import math
import re
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path

import numpy as np

from crafting_system.rules import get_rule
from crafting_system.items.tiers import below_on_ladder
from crafting_system.actions import (
    DRAW_LABEL,
    NotApplicableError,
    OutOfScopeError,
    expected_catalysts,
    forced_mod_id,
    gain_law,
    mean_gain,
    paid_opening,
    scoured_from,
)
from crafting_system.solver._packed import expand_ranges
from crafting_system.abstraction import AtLeast, CompressedState, Status, Wanted
from crafting_system.abstraction._kinds import kind_families, kind_tags, protected_tags
from crafting_system.data import GameData
from crafting_system.items import ExplicitMod, Item, Rarity, Side
from crafting_system.items.model import UNVEILED_DOMAIN, VEILED_DOMAIN
from crafting_system.prices.query_compare import searched_spec
from crafting_system.prices import BuySpec
from crafting_system.prices.trade_stats import TradeStats, parse_trade_stats, recorded_trade_stats
from crafting_system.risk import RiskReport
from crafting_system.solver import Action
from crafting_system.prices.price_names import canonical_influences
from crafting_system.targets import KOfN, Target, plain_base_names, start_mod_notes
from crafting_system.planner import PROOF_PROVED, guide_plan, proof_words
from crafting_system.planner import FINISH_QUALITY as QUALITY
from crafting_system.planner import KINDS_NOT_NAMED, kind_title
from crafting_system.planner import WipeToStart
from crafting_system.planner import GIVEN_SOURCE, REACHED, SHOWN_LABELS, STRANDS, Plan, grouped, limit_text, more_labels, not_shown, spent_kinds_named

from ._interval import IntervalAnswer
from ._marking import PRICE_CLAIM, approximate_inputs, approximate_page_lines, price_inputs
from ._route_wider import wider_changes
from crafting_system.prices.price_marks import provenance_of, significant_text, units_text, uses_text as count_words
from crafting_system.prices.price_file import DIVINE_ORB

from ._price_marks import RATE_WORDS, UNIT_WORDS, PriceUse, price_uses, supply_words, use_line
from ._report import Report
from ._report_net import ask
from ._route import RESTART, Route, RouteResult, finish_labels
from ._route_card import ANY_MOD, ANY_OR_EMPTY, EMPTY, FAMILY_TYPE_TEXT, ItemCard, Slot, _capacity, _StateReader, card_of_item, card_of_states, card_of_target, essence_notes, essence_scopes, mod_text
from ._route_card import _below_text, _spanned, eldritch_wishes, implicit_row_words, implicit_side_name, one_of_members, short_mod, with_group_slots, with_implicits, with_quality, with_shown
from ._route_chain import chain_of_packed_policy
from ._route_flow import _blocks as _route_flow_blocks
from ._route_flow import Chain, Edge, Flow, LossReader, Step, arrived, chain_of_policy, flow_limits, flow_of
from ._route_html import render_page
from ._route_recipe import RecipeView, with_start_row
from ._limit_words import display_text, fossil_name, group_words, page_limits, player_words, state_line_text
from ._route_proof import PROOF, Proof, group_title, page_line, page_words, proof_of
from ._route_tiers import TierLine, tier_lines
from ._route_purpose import added_crafts, again, purpose_lines
from ._route_reforge import either_rarity, link_spec, reforged_start
from ._route_unveil import joined_picks
from ._route_imprints import joined_imprints
from ._route_decide import SHOWN_ROWS, decision_list, staged_list
from ._route_player import PlayerTop, player_top
from ._route_trade import BuyStep, buy_step
from ._start_report import break_even_words
from ._start_step import ROLE_GEMS, FirstStep, first_step

UNPRICED = "Start items with no price"  # the goal card's field of the starts the planner could buy and has no price for (#354)

# the planner's route, by what it is; how far it is proved the cheapest is the "Proof" field beside it (`_route_proof`, #1161): a plan whose
# search a net stopped is never called the cheapest
PLANNER_LABEL = "The planner's plan"
RULES_ABOVE = "The rules the plan takes on trust are under \"Rules taken on trust\" above, each with the steps that read it."  # #1952: once
# beside the mean when the plan began as a walk toward the target and a net stopped its search (#1142, OR-33, OR-40): the reader sees at the top
# that this is a plan that works, not one shown near the best, before he reads the label above or the limit at the end of the card
NOT_NEAR_BEST = (
    "This route reaches the target, but the search was stopped before it found one close to the cheapest: its first plan was found by heading "
    "for the target, not by cost. Treat it as a fallback, not a recommendation; a crafter's own route may cost far less (the reason is under "
    "\"What this answer leaves out\")."
)
# the same fact of a walked plan that costs less than the guide's route (#1787's readers on R08 and R09, `read13/tally.md`): "a fallback, not a
# recommendation" beside "this plan is cheaper than the guide's" were two notes a player could not follow both of; a route a crafter writes
# down is the guide's, and this one costs less than it, so the page says what is not known, how close it is to the cheapest, and no more
NOT_NEAR_BEST_UNDER_GUIDE = (
    "This route reaches the target and costs less than the guide's route. Its first plan was found by heading for the target, not by cost, "
    "and the search was stopped before it could show how close this route is to the cheapest: a cheaper one may still exist (the reason is "
    "under \"What this answer leaves out\")."
)


class PageError(ValueError):
    """A page that cannot be drawn honestly from the plan it was given."""


NEVER_FINISHES = "never finishes from here"
SURE_NEXT = "Next step, by the item it is used on"  # the field of a sure action's branches, in place of "Chance per use" (#984)
GAPS = "never finishes: the route has gaps"
MADE_DRAW_TITLE = "Check the mods the Awakener's Orb gave"  # the same step when row 1 made the item by its recipe (#1523)
DRAW_TITLE = "Check the mods the bought item came with"  # the step of the draw of a bought listing (`DRAW_LABEL` is the planner's name for it, #1442)
# the same steps when every item goes on the same way, whatever it came with: nothing to check (R20 step 2 named no action to both readers of
# the second whole read, read13/tally2.md; one stopped there)
MADE_NO_CHECK_TITLE = "Nothing to check on the item the Awakener's Orb made"
NO_CHECK_TITLE = "Nothing to check on the bought item"
DECIDE = "Where the item goes"  # the field of a step's decision list (#1526)
AGAIN = "not yet, this step again"  # an outcome that leaves the item in the same step: the player uses the action again (#889)
NEXT = "Next step"  # the field of a restart, in place of "On failure": buying the item again is the step, not a failure of it (#892)
FREE = "free"  # the cost of a use that consumes nothing (an unveil, a pick): the planner's epsilon is no price a player pays (#1442)
NEVER = "never finishes"
REACHED_FROM = "Reached from"  # the rows that lead to a row the row above does not lead to (#1442)
DOES, COST = "What it does", "Cost"  # the player's fields a start over in two orbs adds its second orb to (#1885)
SECOND_ORB = ", the second orb of the start over of step "  # the title of the row of a start over's second orb, before its senders (#1885)
START_OVER = "Start over on the same item"  # a wipe that takes the item back to the start (OR-42; the words of #1595, #1600)
WIPE_WORDS = "Orb of Scouring, back to the start item"  # the restart of a given start, which wipes the same item (OR-42, #1691)

# --- the model of the page -------------------------------------------------------------------------------


@dataclass(frozen=True)
class Line:
    """One entry of a field. With `href` the line is a link: all of `text`, or, when `anchor` is set, that
    trailing part (`text` then a space and `anchor` as the link)."""

    text: str
    href: str | None = None
    anchor: str = ""
    more: tuple[str, ...] = ()  # entries the text does not name: the page holds them in a "details" element, closed by default
    more_title: str = ""  # the summary of that element; "" for "the other N"
    more_apart: bool = False  # the entries are sentences, each on a line of its own (the batches of the search, `_route_proof`), not a list joined by commas


@dataclass(frozen=True)
class Field:
    """A labelled field of a card; `tone` "warn" draws it in the warning colour."""

    label: str
    lines: tuple[Line, ...]
    tone: str = ""


@dataclass(frozen=True)
class Branch:
    """The item card of one branch of a step, under the card after the step: `caption` says which (its line and chance)."""

    caption: str
    card: ItemCard
    final: bool = False  # the branch ends in the target: its card, not the joined card above it, is drawn as the target (#1675)
    folded: bool = False  # the card of a row the step's list folds ("check the other N rows"): folded with it (crafter on R04: 26 cards)


@dataclass(frozen=True)
class Outcome:
    """One thing a player sees after a use, as the step's numbered list "After each use" says it (#1709 rules 6 and 7): what the item has
    (in item terms; "" for anything else), the share of uses, where to go (`place`, with `to` the row a link goes to), and its card."""

    words: str
    chance: float
    place: str
    to: int | None = None
    card: ItemCard | None = None
    final: bool = False  # the item is the finished target: its card is drawn as the target
    looks: tuple["Look", ...] = ()  # the kinds of item the result holds that the plan goes on with differently, each its card (#1725); () draws `card`
    stage: "Stage | None" = None  # the stage of a long list the row belongs to (#1664): its words head the stage's rows on the page


@dataclass(frozen=True)
class Stage:
    """The items of a long list that hold the same wanted mods at the asked tier (#1664, `_View._staged_list`): `words` says them, `share`
    is their share of the step's uses, `rare` marks a stage past the usual ones (folded on the page), `mask` the step's items it holds."""

    words: str
    share: float
    rare: bool
    mask: np.ndarray = field(repr=False, compare=False, default=None)


def _alone(outcomes, at: int) -> bool:
    """Whether outcome `at` is the only row of its group."""
    return sum(outcome.stage is outcomes[at].stage for outcome in outcomes) == 1


def _group_letter(index: int) -> str:
    """The name of the `index`-th group of a staged list: A to Z, then AA, AB, ..."""
    letters = ""
    index += 1
    while index:
        index, rest = divmod(index - 1, 26)
        letters = chr(ord("A") + rest) + letters
    return letters


def _and(parts: list[str], word: str = "and") -> str:
    return parts[0] if len(parts) == 1 else f"{', '.join(parts[:-1])} {word} {parts[-1]}"


def has_then_lacks(parts: list[str]) -> str:
    """A row's conditions joined as a player reads them: what the item has first, then what it lacks, each lack with its own "no" ("+(13-14)%
    chance to Suppress Spell Damage · T1, all three prefixes full and no (25-30)% increased Movement Speed · T1"). A lack said first read as
    the negation of the whole list, "no A, B and C" as "no A, no B and no C" (#1800, R24 step 6, a strict reader's NO)."""
    lacks = [part for part in parts if part.startswith(("no ", "none of "))]
    ordered = [part for part in parts if part not in lacks] + lacks
    return _and(ordered)


def loss_figures(step, edge) -> tuple[float, ...]:
    """The shares a loss line prints (`_View.loss_share`): its own, and where uses that lose no wanted mod go to the same step too, those and
    the sum ("in all"). One source for the line's words and for `_View.failure_tied`, which ties the line to the list by any of them (#2007)."""
    if edge.kind != "failure" or edge.to is None or edge.to == step.number:
        return (edge.chance,)
    there = [each for each in step.edges if each.to == edge.to]
    losing = [each for each in there if each.kind == "failure"]
    if max(losing, key=lambda each: each.chance) is not edge:  # several loss lines to one step: the others to it are said once, on the largest
        return (edge.chance,)
    other = math.fsum(each.chance for each in there if each.kind != "failure")
    if other < 1e-5:
        return (edge.chance,)
    return (edge.chance, other, math.fsum(each.chance for each in there))


def _rows_said(rows) -> str:
    """The end of a failure line tied to the step's list (`_View.failure_rows`): "; line 8 of the list above takes it"; "" for no line."""
    rows = list(rows)
    if not rows:
        return ""
    return FAILURE_ROW.format(rows=rows[0]) if len(rows) == 1 else FAILURE_ROWS.format(rows=_and([str(row) for row in rows], "and"))


@dataclass(frozen=True)
class Look:
    """One kind of item a result holds (#1725, the craft board's merge rule): items whose cost to finish and whose next result shares agree
    (within `LOOK_VALUE_TOL` and `LOOK_SHARE_TOL`) are one kind and share a card, drawn as their join; kinds that differ get a card each, so
    a slot the plan's next decision reads is never drawn as "any mod or empty" over items it treats apart (R14's "anything else" after the
    Annulment: junk left or not). `chance` is the kind's share of the step's uses; `place` where it goes when the result's items go on to
    several places ("" otherwise)."""

    chance: float
    card: ItemCard
    place: str = ""
    to: int | None = None
    folded: bool = False  # a rarer kind (under `LOOK_SHOWN` of its result): drawn in a closed element under the others


LOOK_VALUE_TOL = 0.01  # two kinds of item are one when their costs to finish are within 1% (the board's V_TOL)
LOOK_SHARE_TOL = 0.01  # and the shares of their next results within 1 point (the board's P_TOL)
NAMED_ON_CARD = 2  # the most mods a result card names in one slot as its sign (`named_cards`); more are the row's list, by reference
LOOK_SHOWN = 0.05  # a kind under 5% of its result's uses is drawn folded (the board draws classes at 5% of an action's uses or more)


@dataclass(frozen=True)
class StepRow:
    """One row: the step card (title, fields) and the item card after the step.

    `final` marks a row whose step can end in the target; `cost` is the step cost in Chaos (None when
    the step has none: no action, or it never finishes). `branches` are the cards of the branches whose landing items differ
    from `after` (only on a step with several branches).
    """

    number: int
    title: str
    fields: tuple[Field, ...]
    after: ItemCard
    anchor: str
    final: bool = False
    cost: float | None = None
    branches: tuple[Branch, ...] = ()
    uses: float | None = None  # the expected uses of the step in a run (`Step.uses`), None where the row has none (the start, no action)
    after_drawn: bool = True  # False where `branches` are drawn: each has its caption, and `after` would blend them uncaptioned (#1683)
    outcomes: tuple[Outcome, ...] = ()  # what a player sees after a use, numbered, each with its card (the page's list and cards, #1709)
    player: tuple[Field, ...] | None = None  # the fields the page draws for a player (#1709); None draws `fields`
    caption: str = ""  # the caption inside the card after the step when the step has no outcome list ("The ring you buy", "Finished item")
    short: str = ""  # the step as one line of the page's "In short" list (#1709 rule 1)
    price: str = ""  # one use's price as the "In short" list says it ("3.22 c"); "" for a step with no price
    # a start over in two orbs (#1912): the kind of its second orb's row and the Chaos of the second orbs it uses there, which the block
    # against the guide counts under this row's kind (the start over), not under the orb's own; None for any other row
    second: tuple[str, float] | None = None
    # an imprint or a restore that takes items of several kinds (#2058): a card to each kind, under its caption (what the imprint holds, its
    # share of the step's uses, the steps it comes from), in place of the one `after` card that blended them; () draws `after`
    kinds: tuple[Branch, ...] = ()


@dataclass(frozen=True)
class GoalCard:
    """The goal card: its fields, the target item, and the section "What this answer leaves out" (one field to a group of limits, OR-13)."""

    fields: tuple[Field, ...]
    target: ItemCard
    leaves_out: tuple[Field, ...] = ()


@dataclass(frozen=True)
class RouteSection:
    title: str
    goal: GoalCard
    rows: tuple[StepRow, ...]
    anchor: str = "route"
    top: PlayerTop | None = None  # the top of the section as a player reads it (#1709): "In short", the facts, what is not covered


@dataclass(frozen=True)
class Page:
    title: str
    sections: tuple[RouteSection, ...]
    recipe: RecipeView | None = None  # the short recipe above the plan, or the sentence that there is none (#2094); None: the page as before


# --- what is drawn -----------------------------------------------------------------------------------------


@dataclass(frozen=True)
class RouteInput:
    """What one drawn route needs: its policy, the risk of that policy and why some states have no action."""

    label: str
    plan: Plan
    policy: Mapping[CompressedState, Action[CompressedState]]
    risk: RiskReport
    reasons: Mapping[CompressedState, str] = field(default_factory=dict)
    interval: IntervalAnswer | None = None  # the plan's interval over a rule axis (ticket #221); only the planner's own policy has one
    chain: Chain | None = None  # the policy on item states as arrays, when `policy` is a lumped view (then the rows are made from this, not from the shown members of blocks)
    guide: float | None = None  # the guide's route's cost with the start item, when one was given: the proof sentence says the plan's against it (OR-59)
    guide_recorded: bool = False  # `guide` is the figure the route file records, since its rules do not finish (#1596)
    guide_completed: bool = False  # `guide` is the guide's steps priced with steps added where its words stop (#1677)


def route_input(
    plan: Plan, interval: IntervalAnswer | None = None, guide: float | None = None, guide_recorded: bool = False, guide_completed: bool = False
) -> RouteInput:
    """The planner's own policy, with the interval of the plan when the answer read a rule axis.

    A packed plan shown by its lumped chain (`Plan.lumped`) gets the chain of its item states too: the page is made from that.
    """
    chain = chain_of_packed_policy(plan.policy) if plan.lumped else None
    return RouteInput(
        PLANNER_LABEL, plan, plan.view_policy, plan.risk, interval=interval, chain=chain, guide=guide, guide_recorded=guide_recorded, guide_completed=guide_completed
    )


PLAN_SHOWN = "Best plan found"  # the planner's plan as the page heads it: no planner word (#1885, #1793)
GUIDE_SHOWN = "The guide's route"  # a given route as the page heads it
_REFERENCE_ID = re.compile(r"^R\d{2}\b[,:]?\s*")  # a reference craft's internal id at the head of a route's name ("R13, Reddit guide")


def guide_name(name: str) -> str:
    """A given route's name as a player reads it: without the reference craft's internal id ("R13, Reddit guide" -> "Reddit guide")."""
    return _REFERENCE_ID.sub("", name).strip() or name


def shown_label(label: str) -> str:
    """A section's label as its heading and its "Route" field say it (#1885): "Best plan found" for the planner's plan, "The guide's route
    (Reddit guide)" for a given route; the label itself stays the section's key."""
    if label == PLANNER_LABEL:
        return PLAN_SHOWN
    if label.startswith(GIVEN_PREFIX):
        name = guide_name(label.removeprefix(GIVEN_PREFIX))
        return f"{GUIDE_SHOWN} ({name})" if name else GUIDE_SHOWN
    return label


GIVEN_PREFIX = "Given route: "


def given_route_input(plan: Plan, route: Route, result: RouteResult) -> RouteInput:
    """A given route as a fixed policy; its gaps are states with no action and a reason."""
    name = route.name or Path(route.source).name
    reasons = {gap.state: gap.reason for gap in result.gaps}
    return RouteInput(f"{GIVEN_PREFIX}{name}", plan, result.policy, result.risk, reasons, chain=result.chain)


# --- numbers -----------------------------------------------------------------------------------------------


_significant = significant_text  # one rounding for the page's figures (`prices.price_marks`, #2014)


def money(chaos: float) -> str:
    text, exact = _significant(chaos, 3)
    return f"{'' if exact else '≈ '}{text} c"


def count(value: float) -> str:
    text, exact = _significant(value, 3)
    return f"{'' if exact else '≈ '}{text}"


def chance_text(chance: float) -> str:
    if chance >= 1 - 1e-12:
        return "100%"
    percent = chance * 100
    if percent < 0.001:
        return "< 0.001%"
    if percent >= 99.95:
        return "> 99.9%"
    text, exact = _significant(percent, 3 if percent >= 99 else 2)
    return f"{'' if exact else '≈'}{text}%"


def _divine(chaos: float, chaos_per_divine: float) -> str:
    text, _ = _significant(chaos / chaos_per_divine, 2)
    return f"{text} Divine"


# --- the lines of a card -------------------------------------------------------------------------------------


def _open(count_: int, side: str) -> str:
    """"no open prefix", "1 open suffix", "2 open prefixes"."""
    if count_ == 0:
        return f"no open {side}"
    return f"{count_} open {side}{'es' if count_ > 1 else ''}"


def _plain(label: str, *texts: str, tone: str = "") -> Field | None:
    return Field(label, tuple(Line(text) for text in texts), tone) if texts else None


def _fields(*candidates: Field | None) -> tuple[Field, ...]:
    return tuple(candidate for candidate in candidates if candidate is not None)


def _lost_leaves(chain: Chain, src: np.ndarray, dst: np.ndarray) -> tuple[range, np.ndarray]:
    """For each edge `src -> dst` of the chain (item states), which leaves of the target the use stops meeting: the wanted mods it loses.

    A leaf is lost on an edge when the item before has it met (PASSING) and the item after has not. Read on item states, so an Augmentation
    never loses one and a Remove Crafted Mods loses only what a crafted mod gave. The flow counts the loss only on the uses where the item
    has just come to the step holding the mod (`_route_flow.arrived`): a mod that an earlier use of the same step gave and the next use rerolls
    away is a miss of that step, not a loss; an essence used again on boots never "loses" the Life only its last roll gave (#889).
    """
    width = len(chain.states[0].status)
    status = np.array([state.status for state in (*chain.states, *chain.goals)], dtype=np.int8).reshape(chain.m + len(chain.goals), width)
    met = int(Status.PASSING)
    return range(status.shape[1]), (status[src] == met) & (status[dst] != met)


def _leaves_met(chain: Chain) -> np.ndarray:
    """A number per state for the leaves of the target it meets: what a use loses depends on the state it starts from only through these (#689)."""
    width = len(chain.states[0].status)
    met = np.array([state.status for state in chain.states], dtype=np.int8).reshape(chain.m, width) == int(Status.PASSING)
    return np.unique(met, axis=0, return_inverse=True)[1].reshape(-1)


def _met(chain: Chain) -> np.ndarray:
    """The leaves of the target each state and each goal of `chain` meets (rows: states, then goals), kept on the chain."""
    cached = chain.__dict__.get("_met")
    if cached is None:
        width = len(chain.states[0].status)
        status = np.array([state.status for state in (*chain.states, *chain.goals)], dtype=np.int8).reshape(chain.m + len(chain.goals), width)
        cached = status == int(Status.PASSING)
        object.__setattr__(chain, "_met", cached)
    return cached


def _given(chain: Chain) -> np.ndarray:
    """Per key of `chain` (a step), the leaves a use of that step can make met on an item that stays in the step: what its own rolls give.

    Read once per (kernel, step, leaves met) triple, kept on the chain. An Annulment or a removal gives none; an essence, a Chaos Orb, a fossil
    give the leaves of the mods they can roll.
    """
    cached = chain.__dict__.get("_given")
    if cached is None:
        met = _met(chain)
        m = chain.m
        cached = np.zeros((len(chain.keys), met.shape[1]), dtype=bool)
        acting = np.flatnonzero(chain.kernel >= 0)
        if acting.size:
            classes = _leaves_met(chain)
            _, first = np.unique(np.stack([chain.kernel[acting], chain.key[acting], classes[acting]], axis=1), axis=0, return_index=True)
            reps = acting[first]
            table = chain.kernels
            sizes = table.kernel_sizes()[chain.kernel[reps]]
            for a, b in _route_flow_blocks(np.concatenate(([0], np.cumsum(sizes)))):
                ask()  # the report's memory net (#1381)
                src = np.repeat(reps[a:b], sizes[a:b])
                dst = table.k_succ[expand_ranges(table.k_ptr[chain.kernel[reps[a:b]]], sizes[a:b])].astype(np.int64)
                stays = (dst < m) & (chain.key[np.minimum(dst, m - 1)] == chain.key[src])
                gained = ~met[src] & met[dst] & stays[:, None]
                np.logical_or.at(cached, chain.key[src], gained)
        object.__setattr__(chain, "_given", cached)
    return cached


def _own_losses(chain: Chain, src: np.ndarray, dst: np.ndarray) -> np.ndarray:
    """Per edge `src -> dst`: whether every leaf it loses is one its step's own uses can give (`_given`), so that it may be the step's own roll (#889)."""
    met = _met(chain)
    lost = met[src] & ~met[dst]
    return ~(lost & ~_given(chain)[chain.key[src]]).any(axis=1)


LOST_LEAVES = LossReader(_lost_leaves, _leaves_met, arrived, _own_losses)


def steps_of_chain(chain: Chain) -> Flow:
    """The steps of a chain, as the page and the text report both draw them (`_route_flow.flow_of`): made once for a chain, then read from it.

    The chain of a lumped plan is made once per policy, so the page, the text report and the plan's limits all read the same solve.
    """
    cached = getattr(chain, "_steps", None)
    if cached is None:
        cached = flow_of(chain, is_restart=lambda action: action.label == RESTART, loss=LOST_LEAVES)
        object.__setattr__(chain, "_steps", cached)
    return cached


def _require_limits(plan: Plan) -> None:
    """A page is drawn only from a plan that carries the limits a planner's plan has; the steps of the text report are not a page and ask nothing."""
    if not any(limit.kind == STRANDS for limit in plan.limits):
        # Every plan the planner makes carries the limit "Memory Strands are not considered" (`strands_limit`, the first one `plan_for` writes), so a plan
        # without it is not one the planner made, and a page drawn from it would say "Cheapest policy of the planner" with no part "What this answer
        # leaves out", or a part that lacks what every real plan has (OR-13).
        raise PageError(
            "the plan has no limits of a planner's plan (not even the Memory Strands one), so the page would claim a guarantee it does not state (OR-13): "
            "a plan made by the planner always carries what it leaves out (`Plan.limits`); build this one with them"
        )


# every Harvest reforge rerolls the item's mods: by a tag, an influence's, or one that makes a tag more likely (#2121: R20 step 6's note left
# out the branch to the influence reforge, which `rerolls` did not count)
HARVEST_REFORGES = frozenset({"harvest-reforge", "harvest-reforge-influence", "harvest-reforge-likelihood"})
# the kinds whose use rerolls every mod the item has (`_View.rerolls`; an essence of level 5 or more is told by its level)
TAKES_OFF_KINDS = frozenset({"beast-side-swap", "annulment-orb", "eldritch-annulment-orb"})  # each use takes a random mod off (#1562)
REROLLING_KINDS = frozenset({"fossil-set", "chaos-orb", "alteration-orb", *HARVEST_REFORGES})


# --- telling the branches of a step apart by the item (#1442) ---------------------------------------------------

# the order of the conditions on an item: wanted mods first, a wanted family at too low a tier last
_ORDER = {
    "leaf": 0, "group": 0, "implicit": 0, "blocks": 1, "crafted": 1, "imprint": 1, "imprinted": 1, "fractured": 1, "rarity": 2, "eldritch": 2,
    "junk": 3, "tag": 3, "veiled": 3, "open": 4, "below": 5, "implicit-below": 5,
}
_BINARY = ("leaf", "group", "blocks", "imprint", "imprinted", "below", "fractured", "crafted", "rarity", "implicit", "implicit-below")
_DOES = {  # what one use of an orb does, in a player's words (#1709 rule 5)
    "Exalted Orb": "Adds one random mod.",
    "Chaos Orb": "Rerolls every mod of a rare item (a fractured mod stays).",
    "Orb of Alchemy": "Makes a normal item rare, with 4 to 6 random mods.",
    "Orb of Annulment": "Removes one random mod (never a fractured one).",
    "Orb of Scouring": "Removes every mod but a fractured one, and but the mods a 'Cannot Be Changed' craft locks: an item with nothing left becomes normal.",
    "Regal Orb": "Makes a magic item rare and adds one random mod.",
    "Orb of Augmentation": "Adds one random mod to a magic item that has a free slot.",
    "Orb of Transmutation": "Makes a normal item magic, with 1 or 2 random mods.",
    "Orb of Alteration": "Rerolls the mods of a magic item.",
    "Divine Orb": "Rerolls the values of the mods; no mod changes.",
    # the orb's own game text (base_items.json 3.29.3.3, CurrencyFractureRare), claims fracturing_orb.needs_four_mods and
    # .refused_on_influenced_or_fractured: R13's second reader stopped at step 9, taking it for an orb that needs 5 mods (read13)
    "Fracturing Orb": (
        "Fractures one random mod of a rare item with at least 4 mods (crafted mods count): that mod stays on the item for good. The game "
        "refuses it on an item with fewer than 4 mods, an influenced item and one that already has a fractured mod."
    ),
    "Remove Crafted Mods": "Removes every crafted mod.",
    "Beastcraft Add Prefix Remove Suffix": "A Bestiary recipe: adds one random prefix and removes one random suffix.",
    "Beastcraft Add Suffix Remove Prefix": "A Bestiary recipe: adds one random suffix and removes one random prefix.",
}
_TAGGED_REFORGES = frozenset(str(tag).lower() for tag in get_rule("harvest_reforge.tagged_rare_reforge_exists").value) - {"influence"}  # the tagged reforges of a rare: Influence guarantees no tag's mod
# what the plan guarantees on every item a step is used on, where the action needs it (#1718: readers took R13's Fracturing Orb and R11's bench
# craft for illegal steps, though no item the plan sends there breaks the rule)
FRACTURING_ORB = "Fracturing Orb"
FRACTURE_MIN_MODS = 4  # claim fracturing_orb.needs_four_mods, as the step's own words above say it (no concrete action is read outside `actions`)
FRACTURE_MET = "Every item that comes here holds {held} mods (the orb needs at least {need}) and no fractured mod."
BENCH_JOINED = "; every item that comes here has a free one."
ROOM_FOR_ONE = "Every item that comes here has a free prefix or suffix for the mod it adds."
_ADDS_ONE = ("Exalted Orb", "Regal Orb", "Orb of Augmentation")  # an orb that adds one mod: which side it takes, where the item leaves one (rule 20)


def _uses_words(text: str) -> str:
    """The uses of a step in a player's terms (#1709 rule 10): "≈ 18.8 in a whole craft on average: you come to this step ≈14.2 times,
    ≈1.32 uses each time"."""
    text = text.replace(" in all: an item comes to this step ", " uses in a whole craft on average: you come to this step ")
    text = text.replace(" times in a run that reaches it, ", " times, ")
    text = text.replace("an item comes to this step ", "you come to this step ")
    text = re.sub(r"^1 uses\b", "1 use", text)
    if not re.search(r"uses|use each|each time|\buse\b", text):
        lead = re.match(r"^(≈ )?[\d.,]+", text)
        if lead and lead.group(0) == "1":  # a one-use step (a bench craft made once, the opening orb of a bought item): no plural (#2115)
            return f"used once{text[lead.end():]}"
        unit = "use" if lead and lead.group(0) == "≈ 1" else "uses"
        text = f"{lead.group(0)} {unit} on average{text[lead.end():]}" if lead else text
    return text


# the item's imprint in a list's words (#2073 point 3: "an imprint of the item kept" stood on 86 lines of R17's page, defined nowhere); the
# legend says once what it is and what restoring does (`_View.imprint_lines`)
IMPRINT_SAVED = "an imprint saved"
IMPRINT_HOLDS = "an imprint that holds "
IMPRINT_LEGEND = (
    "In the lists, \"an imprint saved\" means the item has an imprint: a copy of the item as it was at {made}. \"An imprint that "
    "holds X\" names a wanted mod that copy holds; \"no imprint that holds X\" fits an item with no imprint and one whose imprint lacks X; "
    "\"no imprint saved\" an item that has none. {restore} brings the item back to that copy, whatever happened to it since, and uses the "
    "imprint up."
)


def _one_imprint(parts: list[str]) -> list[str]:
    """A row's conditions with what the one imprint holds said once: "an imprint that holds A, B and C", never "an imprint that holds A, an
    imprint that holds B and an imprint that holds C", which read as three imprints (#2073 point 3, crafter on R17)."""
    held = [part.removeprefix(IMPRINT_HOLDS) for part in parts if part.startswith(IMPRINT_HOLDS)]
    if len(held) < 2:
        return parts
    at = next(n for n, part in enumerate(parts) if part.startswith(IMPRINT_HOLDS))
    rest = [part for part in parts if not part.startswith(IMPRINT_HOLDS)]
    return [*rest[:at], IMPRINT_HOLDS + _and(held), *rest[at:]]


def _steps_list(rows: list[int]) -> str:
    """"3", "3 and 5", "3, 5 and 7"."""
    texts = [str(row) for row in rows]
    return texts[0] if len(texts) == 1 else f"{', '.join(texts[:-1])} and {texts[-1]}"


FIRST_MATCH = (  # the head of a step's numbered list (#1709 rules 6 and H1)
    "After each use look at the item, go down this list and take the first line that fits (the order matters). "
    "The figure after a line is the share of uses that end on it."
)
STAGED_MATCH = (  # the head of a long list said group by group (#1664): the wanted mods held first, then the group's own list
    "After each use look at the item. Find the group below for the wanted mods it has at the asked tier (a lower tier counts as not had), "
    "then go down that group's lines and take the first line that fits (the order matters). "
    "The figure after a group is its share of uses; after a line, the share of uses that end on it."
)
# said after a list's head where the step's items may hold a lower tier of a wanted mod (R20's second readers: a T2/T3 of Mine, Burning or
# Area Damage was named by no line of steps 6 and 11, neither "unwanted" nor "no ... mod of any roll", and one reader stopped there)
LOWER_TIER_RULE = (  # {names}: the wanted mods whose lower tiers (or rolls under the asked one) the plan holds as such on this step
    " An item that holds {names} has that mod \"of some roll\" and no \"unwanted\" mod "
    "in its place, so the lines that ask for either do not fit it: it takes the first other line that fits (often \"anything else\"), and "
    "the step there is the plan's way on for that item."
)
# said where the plan counts a lower tier of a wanted mod as one of the unwanted mods: a leaf that takes only the tiers it names (R20's T1 Mine,
# Burning and Area Damage) leaves the other tiers of its family to the family type the plan holds junk by (read13/trace/r20_lower.out: steps 3
# to 11 hold them so and send them by the "unwanted" lines; none is locked at step 6). The legend's "a lower tier ... never one of them" is then
# untrue on that page (audit 102)
LOWER_AS_UNWANTED = " Here a lower tier of {names} than the target asks counts as an unwanted mod: the lines that count unwanted mods count it."
# said in a row that says "no X T1" of items some of which hold a lower tier of X the plan counts unwanted (#1805: R20 step 4 read "no Mine Damage
# mod of any roll ... and exactly one unwanted suffix", and a reader holding a T2 Mine sent the item to the lock, which the plan never does)
LOWER_IN_ROW = " (a lower tier of {names} counts as an unwanted {side})"
# a failure line tied to the line of the step's list that takes its item (#1806, part B of #1805: R20 step 8's "one of these lost ... (≈16%) → step 4" was matched
# by its share to line 6, "no unwanted suffix and exactly one free suffix" (≈16%), the same item's other result; the list's line 8 takes it)
# a row of a step's list has a mark of its own, never a bare number a player reads as a step's ("4. ... go to step 4", #2205); every place
# that names a row says "row N" (the failure lines, the item cards' captions)
ROW_MARK = "Row {at}."
FAILURE_ROW = "; row {rows} of the list above takes it"
FAILURE_ROWS = "; rows {rows} of the list above take it"
KEPT_IN_ROW = " (such an item still holds {names})"
SHORT_NOT_UNWANTED = "{names} is no lower tier and not unwanted: it is the tier asked, rolled under the roll asked."
LOWER_AS_UNWANTED_LEGEND = (
    "On this page a lower tier of {names} than the target asks is one of the unwanted mods: the target takes no other tier of it, and the "
    "lists count such a mod with the other mods it does not need. A lower tier of any other wanted mod is not one of them."
)


def below_words(tiers: list[str], rolls: list[str], shorts: list[str] = ()) -> str:
    """What `LOWER_TIER_RULE` speaks of: "a lower tier of Life or Armour (or one under the roll asked)" for the leaves whose lower tiers the
    plan holds as such, and "an Attributes mod under the roll asked" for those whose lower tiers it counts unwanted (`LOWER_AS_UNWANTED`) and
    whose "below" is the roll only (audit 103: R06 said both of its Attributes)."""
    parts = [f"a lower tier of {_and(tiers, 'or')} (or one under the roll asked)"] if tiers else []
    if rolls:
        named = _and(rolls, "or")
        parts.append(f"{'an' if named[:1].lower() in 'aeiou' else 'a'} {named} mod under the roll asked")
    parts += list(shorts)  # the asked tier rolled short, said by its text (R06: "(10-12)% increased Attributes · T1, rolled 10 or 11")
    return " or ".join(parts)


def lower_tier_head(head: str, words: list[str], below: list[str]) -> str:
    """A list's head with `LOWER_TIER_RULE` naming `below`, the wanted mods a lower tier of which the step's items may hold as such (a "below"
    status), when a line asks for an "unwanted" mod or for "no … mod of any roll", the two kinds of line such an item does not fit; the head
    as it is otherwise. Naming them keeps one page from saying of one mod both this and `LOWER_AS_UNWANTED` (audit 103: R04, R06)."""
    asks = any(text and ("unwanted" in text or "of any roll" in text) for text in words)
    return head + LOWER_TIER_RULE.format(names=below) if below and asks else head


SURE_MATCH = (  # a sure craft's list: it always does the same; where the item goes depends on what it held (readers on R13)
    "This craft always does the same. Where the item goes depends on what it held: go down this list and take the first line that fits. "
    "The figure after a line is the share of the items that come here."
)
LOSER_PAIRS = 1_000_000  # the most (state, successor) pairs `_step_losers` reads at once: its memory stays near a few hundred MB
THEN = "Then"  # the field of a step's one way on (#1709)


def _field_of(fields, label: str):
    """The field of `fields` under `label`, or None."""
    return next((field for field in fields if field.label == label), None)


ONWARD_LISTS = ("After each use", "After it", THEN, DECIDE)  # the labels of a step's field that says where the item goes on to
_NAMED_FIELD = re.compile(r'(?:;\s*)?[^;]*\bunder "([^"]+)"[^;]*')  # a clause that sends the reader to a field of the step by its label


def _resolve_names(fields: tuple[Field, ...]) -> tuple[Field, ...]:
    """Each field a line of the step names (`under "X"`) resolved against the fields the step shows (#1753): kept when the step has a
    field of that label; the step's list of where the item goes (`DECIDE`, the name `pick_lines` writes) given the label that list has
    on the step ("After each use" on a player's step); a clause whose field the step does not show is not printed."""
    labels = {field.label for field in fields}
    onward = next((field.label for field in fields if field.label in ONWARD_LISTS), None)

    def resolve(found: re.Match) -> str:
        name = found.group(1)
        if name in labels:
            return found.group(0)
        if name == DECIDE and onward is not None:
            return found.group(0)[: found.start(1) - found.start(0)] + onward + '"'
        return ""

    def fixed(text: str) -> str:
        done = _NAMED_FIELD.sub(resolve, text)
        return done if done == text else done.removeprefix(";").strip()

    resolved = []
    for field in fields:
        lines = tuple(replace(line, text=fixed(line.text)) for line in field.lines)
        lines = tuple(line for line in lines if line.text or line.more)  # a line that was only the reference is not printed
        if lines:
            resolved.append(replace(field, lines=lines))
    return tuple(resolved)


SHORT_CASES = 5  # the most cases a step's line of "In short" names; past them it points at the step
_NUMBER_WORDS = {1: "one", 2: "two", 3: "three", 4: "four", 5: "five", 6: "six"}
KINDS = 4  # the most kinds of item one line names, and the most conditions that name one: past them a line no longer reads as a condition
KIND_WORDS = 4


@dataclass(frozen=True)
class _Column:
    """A condition a player checks on an item: "with" or "without" `noun`, or `noun` alone ("a magic item"); `order` ranks the words."""

    sign: str
    noun: str
    order: tuple[int, int]
    key: tuple = ()  # the trait the condition reads (`_View._traits`): the player's words of the row are made from it (`_View.player_words`)


@dataclass(frozen=True)
class _Table:
    """The conditions on the items one step's uses leave: `tests[c, i]` whether condition `c` holds on item `i`."""

    index: dict
    columns: tuple[_Column, ...]
    tests: np.ndarray

    def rows(self, states) -> np.ndarray:
        return np.unique(np.fromiter((self.index[state] for state in states), dtype=np.int64))

    @staticmethod
    def of(states: list, traits: list[dict[tuple, int]], noun) -> "_Table":
        keys = list(dict.fromkeys(key for each in traits for key in each))
        columns: list[_Column] = []
        tests: list[np.ndarray] = []
        seen: set[tuple[str, str]] = set()
        for key in sorted(keys, key=lambda key: _ORDER[key[0]]):
            if key[0] == "open" and any(key not in each for each in traits):  # an item whose open slots are not known
                continue
            values = np.fromiter((each.get(key, 0) for each in traits), dtype=np.int64, count=len(traits))
            for sign, words, test in _conditions(key, values, noun):
                if (sign, words) in seen or test.all() or not test.any():  # a crafted mod the target wants is its leaf too: one condition
                    continue
                seen.add((sign, words))
                columns.append(_Column(sign, words, (_ORDER[key[0]], len(columns)), key))
                tests.append(test)
        matrix = np.array(tests, dtype=bool).reshape(len(tests), len(states))
        return _Table({state: i for i, state in enumerate(states)}, tuple(columns), matrix)


def _conditions(key: tuple, values: np.ndarray, noun):
    """The conditions of one trait of the items (`_View._traits`), in words, each with where it holds."""
    kind = key[0]
    if kind in _BINARY:
        if kind == "rarity":
            yield "", f"a {key[1]} item", values == 1
            return
        words = noun(key)
        yield "with", words, values == 1
        yield "without", re.sub(r"^one of(:?) ", r"any of\1 ", words, count=1) if kind == "group" else words, values == 0
        return
    if kind == "eldritch":  # the grade of an Eldritch side's implicit, 0 for none (#1056): each grade found, then the ranges, by the grades held
        found = sorted(set(values.tolist()))
        held = [(values == grade, [grade]) for grade in found]
        held += [(values >= grade, [g for g in found if g >= grade]) for grade in found[1:]]
        held += [(values <= grade, [g for g in found if g <= grade]) for grade in found[:-1] if grade]
        for test, grades in held:
            yield ("without", noun((kind, key[1], ())), test) if grades == [0] else ("with", noun((kind, key[1], tuple(grades))), test)
        return
    side = key[1]
    what = f"open {side}" if kind == "open" else f"unwanted {side}" if kind == "junk" else f"veiled {side}" if kind == "veiled" else f"unwanted {side} mod"
    article = "an" if what[0] in "aeiou" else "a"

    def counted(count_: int) -> str:
        return f"{count_} {what}" if count_ == 1 else f"{count_} {what}{'es' if what.endswith('fix') else 's'}"

    found = sorted(set(values.tolist()))
    for count_ in found:  # a count first, then the ranges
        if kind == "open":
            yield "with", _open(count_, side), values == count_
        elif count_ == 0:
            yield "without", f"{article} {what}", values == 0
        else:
            yield "with", f"{article} {what}" if count_ == 1 else counted(count_), values == count_
    for count_ in found[1:]:
        yield "with", f"at least {counted(count_)}", values >= count_
    for count_ in found[:-1]:
        if count_:
            yield "with", f"at most {counted(count_)}", values <= count_


def _parted(on_others: np.ndarray, rest: np.ndarray, columns) -> int:
    """How many of the other items left (`rest`) the conditions `columns` together rule out."""
    held = rest.copy()
    for c in columns:
        held &= on_others[c]
    return int(rest.sum() - held.sum())


def _fewest(whole: list[int], on_others: np.ndarray, rest: np.ndarray) -> list[int] | None:
    """The fewest of the conditions `whole` (each holds on every item of the branch) that rule out every other item: one, else two, the
    earliest words first; None when two do not."""
    need = int(rest.sum())
    for c in whole:  # in the order of their words
        if _parted(on_others, rest, [c]) == need:
            return [c]
    best = sorted(whole, key=lambda c: -_parted(on_others, rest, [c]))[:24]
    pairs = [(a + b, a, [a, b]) for k, a in enumerate(best) for b in best[k + 1 :] if _parted(on_others, rest, [a, b]) == need]
    return min(pairs)[2] if pairs else None


def _kinds(table: _Table, on_mine: np.ndarray, on_others: np.ndarray, rest: np.ndarray) -> list[list[int]] | None:
    """The items of a branch as at most `KINDS` kinds, each told by at most `KIND_WORDS` conditions that hold on all its items and on no
    other item: a kind is grown one condition at a time, each the one that rules out the most other items for the items it keeps (the
    information gain of rule learning, FOIL), and the next kind is grown on the items no kind names yet. None when they do not cover them all."""
    left = np.ones(on_mine.shape[1], dtype=bool)
    kinds: list[list[int]] = []
    for _ in range(KINDS):
        kind: list[int] = []
        mine, theirs = left.copy(), rest.copy()
        while theirs.any() and len(kind) < KIND_WORDS:
            p, n = int(mine.sum()), int(theirs.sum())
            best, score = None, -math.inf
            for c in range(len(on_mine)):
                p1, n1 = int((mine & on_mine[c]).sum()), int((theirs & on_others[c]).sum())
                if p1 == 0 or n1 == n:
                    continue
                gain = p1 * (math.log(p1 / (p1 + n1)) - math.log(p / (p + n)))
                if gain > score + 1e-12:
                    best, score = c, gain
            if best is None:  # no condition rules out one more other item
                break
            kind.append(best)
            mine &= on_mine[best]
            theirs &= on_others[best]
        if theirs.any() or not kind:
            return None
        kinds.append(kind)
        left &= ~mine
        if not left.any():
            return kinds
    return None


def _words(columns: list[_Column]) -> str:
    """Conditions in words: those alone first, then "with ...", then "without ..." ("a rare item with Life T1 and without an unwanted prefix").

    No comma inside one item's conditions, so that the ", or " between the kinds of `_kinds` parts them, and "without A and without B" is an
    item that holds neither (the crafter read "without A; B" and "without A or B" two ways, #1597)."""
    ordered = sorted(columns, key=lambda column: column.order)
    signed = []
    for sign in ("with", "without"):
        if nouns := [column.noun for column in ordered if column.sign == sign]:
            signed.append(f"{sign} {f' and {sign} '.join(nouns) if sign == 'without' else ' and '.join(nouns)}")
    return " ".join(part for part in (" ".join(column.noun for column in ordered if column.sign == ""), " and ".join(signed)) if part)


ALIKE_PICKS = 0.01  # the most two picks' shares of a place may differ for the picks to be a free choice (#1644)
ONE_PLACE = 0.95  # a pick whose items go on to one place this often is said to go there (#1644)
# picks of one offer whose costs to the end, by the plan's own values, are within this share of the least are one choice: which is taken
# makes no difference (R24: the plan's picks among them are 0.04% apart at most, its real choices 100% or more)
PICK_TIE = 1e-3
PICK_HEAD = "the window shows up to three mods and one is taken, free; the plan takes, in this order:"
UNVEIL_DOES = "Unveils the veiled mod at the crafting bench: the window shows up to three mods for its place, and the one you take replaces the veiled mod; nothing is used"
PICK_ORDER_HEAD = "the window shows up to three mods and one is taken, free; take, in this order:"
REACHED_ALL = 0.9995  # a step this share of runs reaches is said as reached by all (no "reached in" figure)
FEW_RUNS = 0.5  # a step fewer runs than this come to says that share first (`_rare_uses`)
RUNS_COME = "of runs come to this step"  # the words of a step most runs never reach (`_rare_uses`)


from crafting_system.actions import RARE_BEAST  # noqa: E402  (the goods of a recipe's rare beasts, #1597)

COMMAND_LINE_SOURCE = "given on the command line"  # `planner._plan.resolve_start_price`: a start price the run was handed, no price file row
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_SOURCE_PLAYER_WORDS = (  # a price record's source words that a player would read as a market reading, said as what they are (#1046, #1706)
    ("hand price, ", "a price set by hand, read from no trade listing (a stand-in), "),
    ("default price, ", "a default price, read from no trade listing (a stand-in), "),
)


def _player_source(words: str) -> str:
    for old, new in _SOURCE_PLAYER_WORDS:
        if words.startswith(old):
            return new + words[len(old):]
    return words


_LACKS = re.compile(r"(?:^|, | and )(?=no |none of )")  # where a row's lacks begin: `has_then_lacks` says them last


def _joined_said(said: str, named: str) -> str:
    """A row's words with what parts it (`_View._split_by_mods`): "... and an unwanted prefix that is A or B"; where the row already counts
    the unwanted mods of that side, the named one is one of them: "an unwanted prefix, the unwanted prefix being A", "two unwanted
    prefixes, one of them A" (readers and checker: "an unwanted prefix ... and an unwanted prefix that is" read as two, three). What the
    row's items lack stays last, after what they have and the mod named (`has_then_lacks`): "no A and an unwanted prefix that is B" read as
    two negations (#1800, checker)."""
    lacks = _LACKS.search(said)
    if lacks is not None and named:
        has, lacked = said[: lacks.start()], said[lacks.end() :]
        commas = [m.start() for m in re.finditer(", ", has) if has.count("(", 0, m.start()) == has.count(")", 0, m.start())]
        if commas:  # what the item has, said alone: "A and B" (a comma inside a part's brackets is the part's own), the mod named then joined
            has = f"{has[: commas[-1]]} and {has[commas[-1] + 2 :]}"
        return f"{_joined_said(has, named)}, and {lacked}"
    if not said:
        return named
    pair = re.fullmatch(r"an unwanted (prefix|suffix) that is (.*) and another that is (.*)", named)
    if pair is not None and re.search(rf"\b(?:two|three|\d+) unwanted {pair.group(1)}es\b", said):  # the two named are two of those counted
        return f"{said}, two of the unwanted {pair.group(1)}es being {pair.group(2)} and {pair.group(3)}"
    if pair is not None:
        return f"{said} and {named}"
    found = re.search(r"an unwanted (prefix|suffix) that is (.*)$", named)
    if found is None:
        return f"{said} and {named}"
    side, names = found.group(1), found.group(2)
    wanted = named[: found.start()].removesuffix(" and ")
    head = f"{said} and {wanted}" if wanted else said
    if re.search(rf"\b(?:an|exactly one|at most one) unwanted {side}\b", said):  # "at most one" holding the named one holds it alone (#1768)
        return f"{head}, the unwanted {side} being {names}"
    if re.search(rf"\b(?:two|three|\d+) unwanted {side}es\b", said):
        return f"{head}, one of the unwanted {side}es being {names}"
    return f"{head} and an unwanted {side} that is {names}"


def _junk_count_words(side: str, count: int) -> str:
    """A count of the unwanted mods of a side as a row says it (`_View._player_noun`): "no unwanted prefix", "exactly one unwanted
    prefix", "two unwanted prefixes"."""
    if count == 0:
        return f"no unwanted {side}"
    if count == 1:
        return f"exactly one unwanted {side}"
    return f"{_NUMBER_WORDS.get(count, str(count))} unwanted {side}es"


def _or_names(names: list[str]) -> str:
    """"A, B or C"; "one of: A; B" when one is a hybrid, whose own lines are joined by " / "."""
    if len(names) == 1:
        return names[0]
    if any(" / " in name for name in names):
        return "one of: " + "; ".join(names)
    return f"{', '.join(names[:-1])} or {names[-1]}"


ALIKE_WORDS = "the page cannot say what tells these apart, and the plan sends them on different ways"  # #1661: said, not hidden


def _rare_uses(uses: float, reached: float, times: float, per: str) -> str:
    """The uses of a step that only some runs reach, the mean over every run first, then the share of runs that come and how often they come
    (#1597: "comes ≈215 times in a run that reaches it (reached in ≈0.026% of runs)" read as the craft's count beside a sure step)."""
    return f"{chance_text(reached)} {RUNS_COME}, and such a run brings an item here {count(times).replace('≈ ', '≈')} times, {per}; {count(uses).replace('≈ ', '≈')} in a run on average"


def _flags(spots, size: int) -> np.ndarray:
    """`size` flags, set at `spots`."""
    flags = np.zeros(size, dtype=bool)
    flags[np.asarray(spots, dtype=np.int64)] = True
    return flags


class _View:
    """What the rows of one section share: the plan, the data, the flow and the anchors."""

    def __init__(self, inp: RouteInput, data: GameData, buy: BuyStep | None, prefix: str, route_field: bool) -> None:
        self.inp, self.plan, self.data, self.buy, self.prefix = inp, inp.plan, data, buy, prefix
        self.route_field = route_field
        self.ab = self.plan.abstraction
        # an unveil and its pick are one action of a player: one step, its offers and picks kept for its lines (#1625)
        chain = inp.chain if inp.chain is not None else chain_of_policy(self.plan.start, inp.policy, self.ab.is_goal, inp.reasons)
        self.chain, self.picks = joined_picks(chain, lambda state: bool(state.offer))
        # an imprint and the imprint made over the one an item holds are one action of a player: one step (#2119)
        self.chain = joined_imprints(self.chain, lambda label: next((priced for priced in self.plan.offers if priced.label == label), None))
        self.flow = steps_of_chain(self.chain)
        # a start item made at a vendor (ADR-0059): row 1 is the recipe, not a buy
        starts = getattr(self.plan, "starts", None)  # a stand-in plan of a test has none
        self.first: FirstStep | None = None if starts is None else first_step(starts.chosen, data, self.plan.target)
        # the item the route starts from: its fractured mods are marked on the target card and on every card after a step (#895)
        self.start_item: Item = self.plan.target.start_item if starts is None else starts.chosen.item
        # the mods the essences of this route force, each with its essence's tier: a line that stands for one says where it comes from (#895)
        used = [step.action.label for step in self.flow.steps if step.action is not None]
        self.forced = essence_notes(data, self.ab.base_id, used)
        self.reader = _StateReader(self.ab, self.start_item, self.forced, self.plan.target.influences)
        self.reader.scopes = essence_scopes(data, self.ab.base_id, self.flow.steps, lambda action: action.label == RESTART)  # per step (#1778)
        # the finishes drawn as the last rows, after the mods (#1234): a mods' goal leads to the first of them, not to the target
        self.finishing = tuple(getattr(self.plan, "finish_steps", ()))  # a stand-in plan of a test has none
        self.finish_row = len(self.flow.steps) + 2 if self.finishing else None

    # -- anchors and links ---------------------------------------------------------------------------------

    def anchor(self, number: int) -> str:
        return f"{self.prefix}s{number}"

    # -- what `_route_player` reads of the view --------------------------------------------------------------

    planner_label = PLANNER_LABEL
    divine_name = DIVINE_ORB
    unpriced_labels = (RESTART, DRAW_LABEL)
    restart_label = RESTART

    @staticmethod
    def money(chaos: float) -> str:
        return money(chaos)

    @staticmethod
    def count(value: float) -> str:
        return count(value)

    def plain(self, label: str) -> str:
        return plain_base_names(self.data, label)

    def start_words(self) -> str:
        """The bought start item as step 1 names it ("any ring, item level 75 or more, ..."): one name for one purchase (readers on R05, R12)."""
        if "_start_title" not in self.__dict__:
            self.__dict__["_start_title"] = self.buy_row(final=False).title if self.first is None else ""
        title = self.__dict__["_start_title"]
        return title.removeprefix("Buy ") if title.startswith("Buy ") else (self.plan_name(self.plan.start_price.name) or "the start item")

    def plan_kinds(self) -> set[str]:
        """The catalog kinds of the actions the plan's steps use (a "not covered" line says a kind the plan uses is its own, rule 4); a pick
        from the unveil offer joined into its unveil's step (`joined_picks`) is one of them (#1521: R24's list named "Pick from the unveil
        offer" as left out beside its steps that pick)."""
        kinds = {
            kind
            for step in self.flow.steps
            if step.action is not None and step.action.label not in (RESTART, DRAW_LABEL)
            and (kind := getattr(self.plan.offer_of(step.action).offer, "kind", ""))
        }
        return kinds | ({"pick"} if self.picks else set())

    def page_limit_list(self) -> tuple:
        """The limits as the goal card groups them (`goal_card`), in the same order."""
        uses = self.price_uses()
        limits = self.plan.limits if self.inp.label == PLANNER_LABEL else flow_limits(self.chain)
        return page_limits(spent_kinds_named(limits, (use.name for use in uses)), self.plan.target)

    def link(self, text: str, number: int) -> Line:
        """`text` with a link to row `number` and its arrow ("→ step 7"). Every line that names a place a step leads to has one, but the one
        place of a step that is the row right below, which `chance_lines` leaves to the arrow between the rows (#1442)."""
        return Line(text, f"#{self.anchor(number)}", f"→ step {number}")

    # -- what changes ----------------------------------------------------------------------------------------

    def leaf_text(self, index: int) -> str:
        try:
            _, text, note = self.reader.leaf(index)
        except ValueError:
            return self.plan.leaf_labels[index]
        return f"{text} · {note}" if note else text

    def _passing(self, states) -> set[int]:
        return {i for state in states for i, status in enumerate(state.status) if status is Status.PASSING}

    def _passing_in_all(self, states) -> set[int]:
        return {i for i in range(len(self.plan.leaf_labels)) if all(state.status[i] is Status.PASSING for state in states)}

    def _fractured(self, state: CompressedState) -> set:
        """The fractured entries of a state: a mod held as its family type ("~3") is told by what it gives the goal, so a fractured Life T1
        and a fractured junk mod of one family type are two entries (#1442)."""
        return set(state.fractured)

    def _fractured_text(self, entry) -> str:
        """A fractured mod in words: the wanted mod it is when it gives the goal a leaf, even when the state holds it as a family type (#1442)."""
        if entry.mod_id in self.data.mods:
            return f"{self._mod(entry.mod_id)} · fractured"
        slot = self.reader.fractured(entry.mod_id, entry.contribution)[1]
        return f"{slot.text} · {slot.note} · fractured" if slot.note else f"{slot.text} · fractured"

    def _crafted(self, state: CompressedState) -> set[str]:
        return {slot.kind for slot in state.slots if slot.crafted}

    def _mod(self, mod_id: str) -> str:
        if mod_id not in self.data.mods:  # a fractured mod held as its family type ("~n"), ticket #70
            return FAMILY_TYPE_TEXT
        return mod_text(self.data.mods[mod_id])

    def gains(self, step: Step, edges: list[Edge]) -> list[str]:
        """What a step makes true in the states its forward edges lead to (a leaf met, a mod fractured or crafted).

        A leaf that only some of the step's states already meet still counts: the step aims at it for the others. The leaves of one k-of-n
        group are one line, said with the group (`_grouped`, #1622): a target that asks 2 of 3 resistances never reads as asking all three.
        """
        landing = [state for edge in edges for state in edge.states]
        if not landing:
            return []
        before_passing = self._passing_in_all(step.states)
        before_fractured = set().union(*(self._fractured(state) for state in step.states))
        before_crafted = set().union(*(self._crafted(state) for state in step.states))
        mods, explained = [], set()  # a new fractured or crafted mod with the leaves it meets, and those leaves (named once, as the mod)
        for state in landing:
            for entry in state.fractured:
                if entry not in before_fractured:
                    meets = frozenset(i for i, status in enumerate(entry.contribution) if status is Status.PASSING)
                    mods.append((self._fractured_text(entry), meets))
                    explained |= meets
            for slot in state.slots:
                if slot.crafted and slot.kind not in before_crafted:
                    meets = frozenset(i for i, status in enumerate(slot.contribution) if status is Status.PASSING)
                    mods.append((f"{self._mod(slot.kind)} · crafted", meets))
                    explained |= meets
        leaves = [
            (self.leaf_text(i), frozenset((i,)))
            for i in range(len(self.plan.leaf_labels))
            if i not in before_passing
            and i not in explained
            and any(state.status[i] is Status.PASSING for state in landing)
        ]
        found = self._grouped(leaves + mods)
        if before_crafted and all(not self._crafted(state) for state in landing):
            found.append("crafted mods removed")
        if all(state.flags.rarity.value == "normal" for state in step.states) and any(
            state.flags.rarity.value != "normal" for state in landing
        ):
            made = [rarity.value for rarity in (Rarity.MAGIC, Rarity.RARE) if any(state.flags.rarity is rarity for state in landing)]
            found.append(f"a {' or '.join(made)} item")  # the rarity the use makes: a Transmutation's is magic (crafter on R14 step 14)
        return list(dict.fromkeys(found))

    def leaf_group(self, index: int) -> tuple[int, tuple[int, ...]] | None:
        """The k-of-n group leaf `index` is a member of: its `k` and the leaf numbers of its members; None for a leaf the target asks by
        itself. Only a group of the target's top level made of plain leaves (the card refuses a nested one)."""
        groups = self.__dict__.get("_leaf_groups")
        if groups is None:
            groups, position = {}, 0
            for node in self.ab.goal.requirements:
                if isinstance(node, AtLeast) and all(isinstance(member, Wanted) for member in node.members):
                    members = tuple(range(position, position + len(node.members)))
                    groups.update({leaf: (node.k, members) for leaf in members})
                    position += len(node.members)
                else:
                    position += _leaf_count(node)
            self.__dict__["_leaf_groups"] = groups
        return groups.get(index)

    def _grouped(self, entries: list[tuple[str, frozenset[int]]]) -> list[str]:
        """The texts of `entries` (a text and the leaves it meets), those that meet members of one k-of-n group alone joined in one line that
        says the group (#1622): "2 of these 3: A / B / C" when every member is named, else "A / B, toward 2 of 3: Fire Resistance / Cold
        Resistance / Lightning Resistance". A text that meets no leaf, or leaves of no group or of two, stays as it is."""
        texts: list[str | list] = []
        open_: dict[tuple[int, ...], list] = {}
        for text, leaves in entries:
            groups = {self.leaf_group(leaf) for leaf in leaves}
            if len(groups) != 1 or None in groups:
                texts.append(text)
                continue
            ((k, members),) = groups
            if members not in open_:
                open_[members] = [k, members, [], set()]
                texts.append(open_[members])
            open_[members][2].append(text)
            open_[members][3] |= leaves
        said = []
        for entry in texts:
            if isinstance(entry, str):
                said.append(entry)
                continue
            k, members, named, met = entry
            named = list(dict.fromkeys(named))
            names = list(dict.fromkeys(self.leaf_name(leaf) for leaf in members))
            if len(names) == 1:  # every member reads as one mod (its forms): no group to say
                said.append(" / ".join(named))
            elif len(named) > 1 and met == set(members):
                said.append(f"{k} of these {len(members)}: {' / '.join(named)}")
            else:
                said.append(f"{' / '.join(named)}, toward {k} of {len(members)}: {' / '.join(names)}")
        return said

    def leaf_name(self, index: int) -> str:
        """A wanted mod as a row or a title names it in short (`short_mod`): its first line, or every line of a hybrid when another wanted
        mod has the same first line ("Armour" and "Armour / Stun and Block Recovery": a list read "no Armour mod of any roll, no Armour mod
        of any roll", #1747)."""
        names = self.__dict__.get("_leaf_names")
        if names is None:
            texts = [self._leaf_mod_text(i) for i in range(len(self.plan.leaf_labels))]
            firsts = [short_mod(text) for text in texts]
            names = []
            for text, first in zip(texts, firsts, strict=True):
                whole = " / ".join(short_mod(part) for part in text.split(" / "))
                names.append(whole if firsts.count(first) > 1 and whole != first else first)
            self._leaf_names = names
        return names[index] if 0 <= index < len(names) else short_mod(self._leaf_mod_text(index))

    def _leaf_mod_text(self, index: int) -> str:
        try:
            return self.reader.leaf(index)[1]
        except ValueError:
            return self.plan.leaf_labels[index]

    def lost(self, edge: Edge, removed: bool = False) -> list[str]:
        """What a failure edge costs the item, in words: the wanted mod its uses lose, or the list of those they may lose. A sure use
        (`removed`: Remove Crafted Mods, a Scouring) does not miss: it removes them, which is what it is used for (R13 step 13, #1442)."""
        texts = list(dict.fromkeys(self.leaf_text(i) for i in edge.lost))  # two leaves that read alike are one mod to a player (#984)
        if removed:
            return [f"{texts[0]} removed" if len(texts) == 1 else f"removed: {'; '.join(texts)}"] if texts else []
        if len(texts) <= 1:
            return [f"{text} lost" for text in texts]
        return [f"one of these lost: {'; '.join(texts)}"]

    def losers(self, step: Step, edge: Edge) -> set | None:
        """The states of `step` whose uses land in `edge` losing one of its wanted mods: the items its loss line speaks of (crafter on R04:
        a line to the Fracturing Orb named senders whose items never go there). None when the chain cannot say (a state it does not hold)."""
        if edge not in step.edges:  # an edge of no use of the step: the chain has nothing to say of it
            return None
        cache = self.__dict__.setdefault("_losers_cache", {})
        if step.number not in cache:
            cache[step.number] = self._step_losers(step)
        found = cache[step.number]
        return None if found is None else found.get(id(edge), set())

    def _step_losers(self, step: Step) -> dict | None:
        """`losers` of every edge of `step`, read in one pass over its states' successors (by their kernels, in chunks of `LOSER_PAIRS`
        pairs): R17 and R20 timed out reading them edge by edge and state by state. None when the chain cannot say (a state it does not hold)."""
        index = self.__dict__.get("_state_index")
        if index is None:
            index = self.__dict__["_state_index"] = {state: i for i, state in enumerate(self.chain.states)}
        chain, m = self.chain, self.chain.m
        goals = self.__dict__.get("_goal_index")
        if goals is None:
            goals = self.__dict__["_goal_index"] = {state: m + j for j, state in enumerate(chain.goals)}
        met = _met(chain)
        lost = np.zeros((len(step.edges), met.shape[1]), dtype=bool)
        aims: list[np.ndarray] = []  # per edge, the states it lands in (two edges may share one: "again" and a loss to the same step)
        for e, edge in enumerate(step.edges):
            lost[e, list(edge.lost)] = True
            targets = [index.get(state, goals.get(state)) for state in edge.states]
            if any(target is None for target in targets):
                return None
            aims.append(np.array(sorted(set(targets)), dtype=np.int64))
        rows = [index.get(state) for state in step.states]
        if any(row is None for row in rows):
            return None
        rows_ = np.array(rows, dtype=np.int64)
        kernels = chain.kernel[rows_].astype(np.int64)
        held = met[rows_][:, lost.any(axis=0)].any(axis=1) & (kernels >= 0)  # only the items that hold a mod some edge loses are read
        found: dict[int, set] = {id(edge): set() for edge in step.edges}
        if not held.any():
            return found
        positions = np.flatnonzero(held)
        rows_, kernels = rows_[held], kernels[held]
        # a use's losses depend on a state only through its kernel and the leaves it meets: read each such pair once (R17: many states share them)
        width = min(met.shape[1], 62)  # a pattern is a 64-bit number: past 62 leaves it groups by the first 62 and the kernel only, then reads each pair as before
        pattern = met[rows_][:, :width] @ (1 << np.arange(width, dtype=np.int64)) if met.shape[1] <= 62 else np.arange(rows_.size, dtype=np.int64)
        _, first, back = np.unique(np.stack([kernels, pattern], axis=1), axis=0, return_index=True, return_inverse=True)
        back = back.reshape(-1)
        groups = None
        if first.size < positions.size:
            order = np.argsort(back, kind="stable")
            groups = np.split(positions[order], np.cumsum(np.bincount(back, minlength=first.size))[:-1])
        if groups is not None:
            positions, rows_, kernels = positions[first], rows_[first], kernels[first]
        ptr = chain.kernels.k_ptr
        starts, ends = ptr[kernels].astype(np.int64), ptr[kernels + 1].astype(np.int64)
        ids = [id(edge) for edge in step.edges]
        at = 0
        while at < rows_.size:
            sizes = ends[at:] - starts[at:]
            upto = at + max(1, int(np.searchsorted(np.cumsum(sizes), LOSER_PAIRS, side="right")))
            sizes = sizes[: upto - at]
            owner = np.repeat(np.arange(at, upto), sizes)
            offsets = np.arange(int(sizes.sum())) - np.repeat(np.cumsum(sizes) - sizes, sizes)
            succ = chain.kernels.k_succ[np.repeat(starts[at:upto], sizes) + offsets].astype(np.int64)
            gone = met[rows_[owner]] & ~met[succ]  # the leaves each pair's use takes off
            for e in range(len(step.edges)):
                if not lost[e].any() or not aims[e].size:
                    continue
                there = np.isin(succ, aims[e], assume_unique=False)
                take = there & (gone & lost[e]).any(axis=1)
                if take.any():
                    for g in np.unique(owner[take]):
                        found[ids[e]].update(step.states[int(i)] for i in (groups[int(g)] if groups is not None else positions[int(g) : int(g) + 1]))
            at = upto
        return found

    def holders(self, step: Step, leaves, edge: Edge | None = None) -> list[int]:
        """The page numbers of the steps that send items into `step` holding one of the wanted mods `leaves` (and 1, the start, when the
        start item holds one): the items a loss line of `step` speaks of (#1590). Empty when no item comes in without them (then every item
        can lose them, as the plain line says) or when only `step`'s own uses send such items."""
        wanted = list(leaves)
        if not wanted:
            return []

        only = None if edge is None else self.losers(step, edge)  # the items that take this outcome losing a mod, when the chain says them

        def holds(state, among=wanted) -> bool:
            return any(state.status[i] is Status.PASSING for i in among)

        def loses(state) -> bool:
            return holds(state) if only is None else state in only

        found, bare = set(), False  # the senders of items that hold one; whether an item comes in holding none
        for other in self.flow.steps:
            for edge_ in other.edges:
                if other is step:  # an item the step keeps and uses again holding a mod its own uses cannot give: "this step itself" (checker)
                    if edge_.to == step.number and any(holds(state, self.foreign(step, wanted)) and loses(state) for state in edge_.states):
                        found.add(step.number + 1)
                    continue
                if edge_.to == step.number:
                    held = [holds(state) for state in edge_.states]
                    if any(loses(state) for state in edge_.states):
                        found.add(other.number + 1)
                    bare = bare or not all(held)
        if self.plan.start in step.states:
            if holds(self.plan.start) and loses(self.plan.start):
                found.add(1)
            else:
                bare = True
        return sorted(found) if bare and found - {step.number + 1} else []  # every item comes holding one: the plain "lost" line says it

    def foreign(self, step: Step, leaves: list) -> list:
        """The leaves of `leaves` the step's own uses cannot give (`_given`): an item it keeps holding one came with it, and a use that takes
        it off is a loss; a leaf its own roll gives and takes again is a miss of the step, never a loss (#889)."""
        index = self.__dict__.get("_state_index")
        if index is None:
            index = self.__dict__["_state_index"] = {state: i for i, state in enumerate(self.chain.states)}
        at = index.get(step.states[0]) if step.states else None
        if at is None:
            return list(leaves)
        gives = _given(self.chain)[self.chain.key[at]]
        return [i for i in leaves if not gives[i]]

    @staticmethod
    def _steps_words(numbers: list[int], own: int | None = None) -> str:
        names = [f"step {number}" for number in numbers if number != own] + (["this step itself"] if own in numbers else [])
        return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} or {names[-1]}"

    def appeared(self, step: Step, edge: Edge) -> list[str]:
        """What every state of a forward edge has that no state of the step has (a leaf met, a mod fractured or crafted).

        A leaf that a new fractured or crafted mod meets is named once, as the mod (as `gains` does), and no text twice (#984)."""
        before = self._passing(step.states)
        before_fractured = set().union(*(self._fractured(state) for state in step.states))
        before_crafted = set().union(*(self._crafted(state) for state in step.states))
        new_fractured = sorted(set.intersection(*(self._fractured(state) for state in edge.states)) - before_fractured, key=lambda entry: (entry.mod_id, entry.contribution))
        new_crafted = sorted(set.intersection(*(self._crafted(state) for state in edge.states)) - before_crafted)
        each = [self._fractured(state) - before_fractured for state in edge.states]  # what each item had fractured by this use
        mixed = not new_fractured and bool(edge.states) and all(each)  # every item had a mod fractured, not the same one (R13 step 10, #1442)
        explained = {
            i
            for state, new in zip(edge.states, each)
            for contribution in (
                *(entry.contribution for entry in new if mixed or entry in new_fractured),  # a fractured mod named below, alone or in a list
                *(slot.contribution for slot in state.slots if slot.crafted and slot.kind in new_crafted),
            )
            for i, status in enumerate(contribution)
            if status is Status.PASSING
        }
        found = [
            self.leaf_text(i)
            for i in range(len(self.plan.leaf_labels))
            if i not in before and i not in explained and all(state.status[i] is Status.PASSING for state in edge.states)
        ]
        found += [self._fractured_text(entry) for entry in new_fractured]
        if mixed:  # say which they may be
            texts = sorted({self._fractured_text(entry).removesuffix(" · fractured") for new in each for entry in new})
            found.append(f"{texts[0]} · fractured" if len(texts) == 1 else f"one of these fractured: {'; '.join(texts)}")
        found += [f"{self._mod(mod_id)} · crafted" for mod_id in new_crafted]
        return list(dict.fromkeys(found))

    # -- the fields of a step ----------------------------------------------------------------------------------

    def edge_phrase(self, step: Step, edge: Edge) -> tuple[str, bool]:
        """What happens on the item at an edge, in words and without its chance; `True` when the words only name the row it leads to.

        A goal edge is "the target", an edge to the same step is "not yet, this step again", a failure is the wanted mods a use loses (of
        those the item came to the step with, `_lost_leaves`), or the restart / the dead end it lands in; any other edge says what every
        landing item has that the step's items lack, else what its items have, or lack, that the items of the step's other branches do not
        (`item_words`): the item by which a player tells where it goes (#1442). Only when nothing tells them apart do the words name the row.
        """
        if edge.kind == "goal" or edge.to is None:
            if self.finish_row is not None:  # the mods are made: the finish steps follow (#1234)
                return f"every mod asked, then {finish_title(self.finishing[0])}", False
            return "the target", False
        if edge.kind == "failure" and step.action is not None and step.action.label == RESTART:
            if self.wiped():
                return "the same item, back to the start item", False
            again = "made again at the vendor" if self.first is not None else "made again" if self.plan.start_price.made is not None else "bought again"
            return f"the start item {again}", False
        if edge.kind == "again":  # the item a use leaves in the step, told from those it sends on to another step (R14 step 9's Exalted Orb)
            onward = any(other.kind != "goal" and other.to != edge.to for other in step.edges)  # beside the target alone, "not yet" says it
            tell = self.item_words(step, edge) if onward else ""
            return (f"{tell}, {AGAIN}" if tell else AGAIN), False
        removed = step.action is not None and self.sure(step.action)
        if edge.kind == "failure" and (lost := self.lost(edge, removed=removed)):
            tell = self.item_words(step, edge, given=tuple(("without", self.leaf_text(i)) for i in edge.lost))
            said = " and ".join(lost)
            senders = [] if removed else self.holders(step, edge.lost, edge)
            if senders:  # only the items that came holding them lose them: never the bought item that held none (#1590 point 3)
                texts = list(dict.fromkeys(self.leaf_text(i) for i in edge.lost))
                came = f"an item that comes from {self._steps_words(senders, step.number + 1)} holding"
                said = f"{came} {texts[0]} loses it" if len(texts) == 1 else f"{came} one of these loses it: {'; '.join(texts)}"
            return said + (f", {tell}" if tell else ""), False
        # what the use gave, and what parts the item from those of the step's other branches (the use may give the same on several)
        appeared = self.appeared(step, edge) if edge.states else []
        said = tuple(("with", text) for text in appeared)
        words = ", ".join(part for part in (" and ".join(appeared), self.item_words(step, edge, given=said)) if part)
        if edge.kind == "failure":
            there = self.flow.steps[edge.to - 1].action  # `edge.to` is a step number (from 1)
            lead = f"{words}, " if words else ""
            if there is None:
                return f"{lead}the route has no step for this item", True
            over = self.start_over(self.flow.steps[edge.to - 1])
            if over is not None:  # OR-42: the same item started over, with what its orbs cost
                return f"{lead}the item is started over: {over[0].removeprefix(START_OVER + ': ')} for {money(over[1])}", True
            if there.label == RESTART:  # with what the restart costs: its row may be far from this one (#1442), and the item that sends there
                return f"{lead}{self.lost_item()} for {self.cost_lines(there)[0]}", True
        if words:
            return words, False
        return f"the item of step {edge.to + 1}", True

    def _free_slots(self, state: CompressedState) -> tuple[int, int] | None:
        """The open prefixes and suffixes of an item state; None when the abstraction does not keep every mod (then they are not known)."""
        if not self.reader.tracked:
            return None
        rarity = state.flags.rarity
        if rarity is Rarity.NORMAL:
            return None
        held = Counter(slot.side for slot in state.slots)
        for entry in state.fractured:
            held[self.reader.fractured(entry.mod_id, entry.contribution)[0]] += 1
        sides = (Side.PREFIX, Side.SUFFIX)
        return tuple(max(0, _capacity(self.data, self.ab.base_id, side, rarity) - held[side]) for side in sides)  # type: ignore[return-value]

    def item_words(self, step: Step, edge: Edge, among: list[Edge] | None = None, given: tuple[tuple[str, str], ...] = ()) -> str:
        """The item of a branch, by what a player checks on it that tells it from every item of the step's other branches (or of `among`)
        (#1442): a wanted mod held or not, a crafted or a fractured mod, the rarity, the mods the target does not need on each side (and
        those of them with an attack or caster tag, which a metamod reads), the open prefixes and suffixes, a wanted family at too low a tier.

        The plan picks the next action by the item a use leaves, so the items of two branches are never the same: a few of these conditions
        that hold on every item of the branch and on none of the others' are what a player reads off his item ("with an unwanted attack mod,
        then Orb of Annulment"). The fewest that do, wanted mods first; when the branch holds items of several kinds, one set per kind joined
        by "or" (at most `KINDS`). `given` are the conditions the line says already, as ("with" or "without", words): what the use gave or
        lost, which part it from some others already.
        "" when nothing parts every item within those bounds (words that hold on some other branch's items too would send a player
        wrong), or when `given` says enough.
        """
        key = (step.number, id(edge), None if among is None else tuple(id(other) for other in among), given)
        cache = self.__dict__.setdefault("_words", {})
        if key not in cache or cache[key][0] is not edge:  # the edge kept with its words: its id is not taken by another while it lives
            cache[key] = (edge, among, self._item_words(step, edge, among, given))
        return cache[key][2]

    def _item_words(self, step: Step, edge: Edge, among: list[Edge] | None, given: tuple[tuple[str, str], ...]) -> str:
        if not edge.states:
            return ""
        if among is None and self.lists_branches and self.decisions(step):  # the step's decision field says which item goes where (#1526)
            return ""
        pool = [other for other in (step.edges if among is None else among) if other is not edge and other.to != edge.to]
        # the items of the branches that go on with another action (the target's too): a lost-and-back branch to the same step reads apart already
        table = self._table(step)
        if any(state not in table.index for each in (edge, *pool) for state in each.states):  # items the step's own branches do not hold
            states = list(dict.fromkeys(state for each in (edge, *pool) for state in each.states))
            table = _Table.of(states, [self._traits(state) for state in states], self._noun)
        mine = table.rows(edge.states)
        theirs = [table.rows(other.states) for other in pool]
        others = np.setdiff1d(np.concatenate(theirs) if theirs else np.zeros(0, dtype=np.int64), mine)
        if not others.size:
            return ""
        on_mine, on_others = table.tests[:, mine], table.tests[:, others]
        rest = np.ones(others.size, dtype=bool)
        for c, column in enumerate(table.columns):  # what the line says already
            if (column.sign, column.noun) in given and on_mine[c].all():
                rest &= on_others[c]
        if not rest.any():
            return ""
        whole = [c for c in range(len(table.columns)) if on_mine[c].all() and not on_others[c][rest].all()]
        chosen = _fewest(whole, on_others, rest)
        if chosen is not None:
            return _words([table.columns[c] for c in chosen])
        kinds = _kinds(table, on_mine, on_others, rest)  # several kinds of item, each told apart by its own conditions
        if kinds is not None:
            return ", or ".join(_words([table.columns[c] for c in kind]) for kind in kinds)
        return ""  # no words that hold on this branch's items alone: a condition some other branch's items share would send a player wrong

    def _table(self, step: Step) -> "_Table":
        return self.reader.at_step(step.number, self._step_table, step)  # its words as at that step, whichever row asks first (#1778)

    def _step_table(self, step: Step) -> "_Table":
        """The conditions of `_traits` on every item a use of `step` leaves, kept per step."""
        tables = self.__dict__.setdefault("_tables", {})
        if step.number not in tables:
            states = list(dict.fromkeys(state for edge in step.edges for state in edge.states))
            tables[step.number] = _Table.of(states, [self._traits(state) for state in states], self._noun)
        return tables[step.number]

    def _noun(self, key: tuple) -> str:
        kind = key[0]
        if kind == "leaf":
            return self.leaf_text(key[1])
        if kind == "below":
            below = self.reader.wanted([key[1]], Status.BELOW)
            return f"{below.text} · {below.note}"  # "tier too low", or "below roll 12" for a leaf that asks a roll (#1433)
        if kind == "crafted":
            return f"{self._mod(key[1])} · crafted"
        if kind == "imprint":
            return IMPRINT_SAVED
        if kind == "imprinted":
            return f"{IMPRINT_HOLDS}{self.leaf_text(key[1])}"
        if kind == "group":  # a k-of-n group of the target met (#1526): "one of Fire Resistance / Cold Resistance / Lightning Resistance · T2 or better"
            k, members = key[1]
            names = list(dict.fromkeys(self.leaf_name(leaf) for leaf in members))
            notes = {self.leaf_text(leaf).rpartition(" · ")[2] for leaf in members if " · " in self.leaf_text(leaf)}
            return f"{'one' if k == 1 else k} of {' / '.join(names)}" + (f" · {notes.pop()}" if len(notes) == 1 else "")
        if kind == "blocks":  # an unwanted mod of a wanted mod's family: it keeps the wanted one off (R24's natural Movement Speed, #1526)
            short = self.leaf_name(key[1])
            # an unwanted mod of the wanted one's family takes its place (readers on R06, R11: "it blocks" read as planner words)
            if self.crafted_leaf(key[1]):  # the asked mod is a bench craft: the bench refuses it beside a mod of its family (crafter on R13, #1885)
                why = f"of the family of the crafted {short} asked: the bench will not craft that while this one is on the item"
                return f"{key[2]} ({why})" if key[2] else f"a {short} mod of another tier than asked ({why})"
            return f"{key[2]} (it takes the place of the {short} asked)" if key[2] else f"a {short} mod of another tier than asked (it takes the place of the one asked)"
        if kind in ("implicit", "implicit-below"):  # a wanted Eldritch implicit, held as asked or below it (#1056): the card's words
            words = implicit_row_words(self.data, self.ab.goal.implicits[key[2]], key[1], "met" if kind == "implicit" else "below")
            if sum(index == key[2] for _, index, _ in self._eldritch_wishes) > 1:  # a wish of mods on both sides: which side holds it (checker)
                text, sep, note = words.partition(" · ")
                words = f"{text} ({implicit_side_name(key[1])}){sep}{note}"
            return words
        if kind == "eldritch":  # any implicit of a side at the grades held ("an Eater of Worlds implicit · grade 4 to 6 (Exceptional to Perfect)"); none: no grades
            return implicit_row_words(self.data, None, key[1], "side", key[2])
        return key[1]  # a fractured mod's words, a rarity

    @functools.cached_property
    def _eldritch_wishes(self) -> tuple:
        return eldritch_wishes(self.data, self.ab)

    def crafted_leaf(self, index: int) -> bool:
        """Whether the target asks wanted mod `index` as a bench craft (its line's note is "crafted")."""
        try:
            return self.reader.leaf(index)[2].split(", ")[0] == "crafted"
        except ValueError:
            return False

    def _traits(self, state: CompressedState) -> dict[tuple, int]:
        """What a player sees on an item, as numbers: the wanted mods it holds, at the tier or too low, its crafted and fractured mods, its
        rarity, the mods the target does not need on each side (with the attack or caster tag a metamod reads), its open prefixes and suffixes."""
        traits: dict[tuple, int] = {}
        for i, status in enumerate(state.status):
            traits[("leaf", i)] = int(status is Status.PASSING)
            traits[("below", i)] = int(status is Status.BELOW)
        for k, members in self._groups():
            traits[("group", (k, members))] = int(sum(state.status[i] is Status.PASSING for i in members) >= k)
        for entry in state.fractured:
            traits[("fractured", self._fractured_text(entry))] = 1
        traits[("rarity", state.flags.rarity.value)] = 1
        if len(state.implicits) >= 2:  # the Eldritch pair the state keeps (#1056): each side's grade, and each implicit asked of it as held
            for at in range(2):
                traits[("eldritch", at)] = state.implicits[at].grade
            for at, index, _ in self._eldritch_wishes:
                traits[("implicit", at, index)] = int(state.implicits[at].contribution[index] is Status.PASSING)
                traits[("implicit-below", at, index)] = int(state.implicits[at].contribution[index] is Status.BELOW)
        if self.plan_imprints:  # an imprint saved: what a Restore brings back (R17, H63's key)
            traits[("imprint", "")] = int(bool(state.imprints))
            for i in range(len(state.status)):  # what the imprint would bring back: a wanted mod it holds (a player knows what he imprinted)
                traits[("imprinted", i)] = int(any(kept.status[i] is Status.PASSING for kept in state.imprints))
        junk = {Side.PREFIX: 0, Side.SUFFIX: 0}
        veiled = {Side.PREFIX: 0, Side.SUFFIX: 0}
        tags: Counter = Counter()
        for slot in state.slots:
            if slot.crafted:
                traits[("crafted", slot.kind)] = 1
            elif self._veiled(slot.kind):  # a veiled mod is its own condition, not one of the unwanted mods (checker)
                veiled[slot.side] += 1
            elif not any(status is not Status.ABSENT for status in slot.contribution):
                junk[slot.side] += 1
                tags.update(kind_tags(slot.kind))
                for i in self._blocked_leaves(slot.kind):
                    if state.status[i] is not Status.PASSING:
                        family = self.reader.family(slot)
                        tier = self._other_tier(i, slot.kind) if family is ANY_MOD else None
                        traits[("blocks", i, tier or ("" if family is ANY_MOD else family.text))] = 1
        if self.reader.tracked:  # else the state keeps no mod the target does not need
            traits[("junk", "prefix")], traits[("junk", "suffix")] = junk[Side.PREFIX], junk[Side.SUFFIX]
            if any(veiled.values()) or self.plan_veils:  # a veiled mod the unveil turns into a pick (R24: the Unveil or a new Matron, H63)
                traits[("veiled", "prefix")], traits[("veiled", "suffix")] = veiled[Side.PREFIX], veiled[Side.SUFFIX]
            for tag in ("attack", "caster"):
                traits[("tag", tag)] = tags[tag]
            free = self._free_slots(state)
            if free is not None:
                traits[("open", "prefix")], traits[("open", "suffix")] = free
        return traits

    lists_branches = True  # the page says a step's branches in its "Where the item goes" list; the text report keeps them on each outcome

    def _groups(self) -> list[tuple[int, tuple[int, ...]]]:
        """The target's top-level k-of-n groups of plain leaves, as (k, member leaves)."""
        return sorted({group for i in range(len(self.plan.leaf_labels)) if (group := self.leaf_group(i)) is not None})

    def _blocked_leaves(self, kind: str) -> tuple[int, ...]:
        """The wanted leaves whose family a mod of slot `kind` holds (a family type "~n" names none): while it is on, they cannot be added."""
        cache = self.__dict__.setdefault("_blocked", {})
        if kind not in cache:
            if kind.startswith("~"):  # a family type names no family
                families: set[str] = set()
            elif kind in self.data.mods:
                families = set(self.data.mods[kind].families)
            elif kind.startswith("$") and kind[1:] in self.data.mods:  # a mod kind
                families = set(self.data.mods[kind[1:]].families)
            else:
                families = kind_families(kind)
            cache[kind] = tuple(
                i for i, leaf in enumerate(self.ab.goal.leaves)
                if any(families & set(self.data.mods[mod_id].families) for mod_id in leaf.mod_ids if mod_id in self.data.mods)
            )
        return cache[kind]

    def _veiled(self, kind: str) -> bool:
        """Whether a slot of this kind is a veiled mod (the placeholder an unveil reveals)."""
        mod = self.data.mods.get(kind)
        return mod is not None and mod.domain == VEILED_DOMAIN

    @property
    def plan_imprints(self) -> bool:
        """Whether any state of the plan's route keeps an imprint: then whether an item keeps one is a condition."""
        found = self.__dict__.get("_plan_imprints")
        if found is None:
            found = any(state.imprints for step in self.flow.steps for state in step.states)
            self.__dict__["_plan_imprints"] = found
        return found

    @property
    def plan_veils(self) -> bool:
        """Whether any state of the plan's route holds a veiled mod: then every item's count of them is a condition (0 included)."""
        found = self.__dict__.get("_plan_veils")
        if found is None:
            found = any(self._veiled(slot.kind) for step in self.flow.steps for state in step.states for slot in state.slots)
            self.__dict__["_plan_veils"] = found
        return found

    def decisions(self, step: Step) -> list[tuple[str, list[tuple[Edge, float]], tuple[int, ...], float]]:
        return self.reader.at_step(step.number, self._step_decisions, step)  # its words as at that step, whichever row asks first (#1778)

    def _step_decisions(self, step: Step) -> list[tuple[str, list[tuple[Edge, float]], tuple[int, ...], float]]:
        """Where the items a use of `step` leaves go next, as a list read from the top (`_route_decide`, #1526): each row the conditions that
        hold on its items ("" for any other item) and the branches they go on by, with each one's share of the row's items (one branch, or
        several when items a player sees alike go on differently: a question for the planner, never words that would send a player wrong), and
        the columns of the step's table (`_table`) the words say, and the share of the step's uses whose items the row takes.
        Empty when the items go on to fewer than two places besides the target (the target is told by its mods)."""
        cache = self.__dict__.setdefault("_decisions", {})
        if step.number in cache:
            return cache[step.number]
        places: dict[int, list[Edge]] = {}
        for edge in step.edges:
            if edge.kind != "goal" and edge.to is not None and edge.states:
                places.setdefault(edge.to, []).append(edge)
        if len(places) < 2:
            cache[step.number] = []
            return []
        table = self._table(step)
        mass: dict[int, dict[int, float]] = {}  # table row -> place -> visits
        held: dict[int, list] = {}  # table row -> its item states
        for to, edges in places.items():
            for edge in edges:
                shares = edge.shares or (edge.chance / len(edge.states),) * len(edge.states)
                for state, share in zip(edge.states, shares, strict=True):
                    row = table.index[state]
                    held.setdefault(row, []).append(state)
                    mass.setdefault(row, {})
                    mass[row][to] = mass[row].get(to, 0.0) + share
        rows = sorted(mass)
        tests = table.tests[:, rows] if table.tests.size else np.zeros((0, len(rows)), dtype=bool)
        views: dict[bytes, dict[int, float]] = {}  # what a player sees -> place -> visits
        for i, row in enumerate(rows):
            seen = views.setdefault(tests[:, i].tobytes(), {})
            for to, value in mass[row].items():
                seen[to] = seen.get(to, 0.0) + value
        sets: dict[tuple[int, ...], int] = {}  # the places items seen alike go on to -> its label
        labels = np.zeros(len(rows), dtype=np.int64)
        weight = np.zeros(len(rows), dtype=float)
        for i, row in enumerate(rows):
            went = views[tests[:, i].tobytes()]
            labels[i] = sets.setdefault(tuple(sorted(went)), len(sets))
            weight[i] = math.fsum(mass[row].values())
        alike: dict[int, dict[int, float]] = {}
        for i in range(len(rows)):
            went = views[tests[:, i].tobytes()]
            if len(went) > 1:
                into = alike.setdefault(int(labels[i]), {})
                for to, value in mass[rows[i]].items():
                    into[to] = into.get(to, 0.0) + value
        label_places = {label: places_ for places_, label in sets.items()}
        found = []
        items = []  # per row of the list, the item states it takes: its card (#1683)
        negative = np.array([column.sign == "without" for column in table.columns], dtype=bool)
        left = np.ones(len(rows), dtype=bool)
        said = []  # per row of the list, its conditions in a player's words (`player_words`)
        self.__dict__["_words_step_states"] = [state for row in rows for state in held[row]]  # every item the step's list sorts (#1741)
        flat = decision_list(tests, labels, weight, negative)
        staged = self._staged_list(table, flat, tests, labels, weight, negative, [held[row][0] for row in rows])
        stage_of: list[int | None] = []  # per row of the list, its stage (an index of `stages`); None in a list of one stage
        stages: list[Stage] = []
        if staged is None:
            plan_rows = [(conditions, label, None) for conditions, label in flat]
        else:
            plan_rows, stages = staged
        for conditions, label, stage in plan_rows:
            if stage is not None and (not stage_of or stage_of[-1] != stage):  # a stage's rows read only its own items, from its top
                left = stages[stage].mask.copy()
                # the items a row is said against are the group's: "no lower tier of X" under a group that holds X said nothing (readers, #1664)
                self.__dict__["_words_step_states"] = [state for i in np.flatnonzero(left) for state in held[rows[i]]]
            stage_of.append(stage)
            taken = left.copy()
            for c in conditions or ():
                taken &= tests[c]
            items.append(list(dict.fromkeys(state for i in np.flatnonzero(taken) for state in held[rows[i]])))
            said.append(self.player_words(table, tests, left, taken, conditions, items[-1]))
            share = float(weight[taken].sum())
            left &= ~taken
            words = "" if conditions is None else _words([table.columns[c] for c in conditions])
            columns = tuple(conditions or ())
            if stage is not None:  # the flat words of the row: its stage's words joined to its own, so that read from the top they hold alone
                words = stages[stage].words + (f", {words}" if words else "")
            went = alike.get(label)
            if went is None:
                (to,) = label_places[label]
                found.append((words, [(places[to][0], 1.0)], columns, share))
            else:
                whole = math.fsum(went.values())
                found.append((words, [(places[to][0], went[to] / whole) for to in sorted(went, key=lambda to: -went[to])], columns, share))
        state_to, weight, torn = {}, {}, set()
        for edge in step.edges:
            if edge.kind != "goal" and edge.to is not None:
                shares = edge.shares or (edge.chance / len(edge.states),) * len(edge.states)
                for state, part in zip(edge.states, shares, strict=True):
                    if state_to.get(state, edge.to) != edge.to:
                        torn.add(state)  # an item the plan sends two ways: no mod of it can say one place (checker)
                    state_to[state] = edge.to
                    weight[state] = weight.get(state, 0.0) + part
        for state in torn:
            state_to.pop(state, None)
        found, items, said, stage_of = self._part_alike(found, items, said, state_to, weight, stage_of)
        cache[step.number] = found
        self.__dict__.setdefault("_decision_items", {})[step.number] = items
        self.__dict__.setdefault("_decision_said", {})[step.number] = said
        self.__dict__.setdefault("_decision_stages", {})[step.number] = (stages, stage_of)
        return found

    def _junk_types(self, state) -> set[tuple[str, str]]:
        """The family types ("~n") of the unwanted mods `state` holds, by side: what the plan tells junk apart by (the weights of its
        family in the pool, `abstraction._kinds`), which the card draws as "any mod"."""
        return {
            (slot.side.value, slot.kind.split("%")[0].split("@")[0])
            for slot in state.slots
            if not slot.crafted and slot.kind and not slot.kind.startswith(("^", "=")) and not self._veiled(slot.kind)
            and (not slot.kind.startswith("$") or slot.kind.split("%")[0].split("@")[0][1:] in self.data.mods)
            and all(status is Status.ABSENT for status in slot.contribution)
        }

    def _part_alike(self, found, items, said, state_to, weight, stage_of=None):
        """Rows whose items a player was said to see alike and the plan sends on differently (#1661): where the unwanted mods part them
        (the plan tells junk apart by the weights of its family, or by a family it names, which the card draws as "any mod"), the row
        becomes a short list read from the top, each new row naming the mods it takes: "... and an unwanted suffix that is +# to Accuracy
        Rating: go to step 7", the row's own words last for the rest. A row no such mods part stays one, and its place says the page
        cannot tell its items apart."""
        out_f, out_i, out_s, out_g = [], [], [], []
        stage_of = list(stage_of) if stage_of else [None] * len(found)  # a split row stays in its group (#1664)
        for row, states, words_said, stage in zip(found, items, said, stage_of, strict=True):
            words, went, columns, share = row
            parts = self._split_by_mods(states, state_to) if len(went) > 1 else None
            if parts is None:
                out_f.append(row), out_i.append(states), out_s.append(words_said), out_g.append(stage)
                continue
            edges = {edge.to: edge for edge, _ in went}
            whole = math.fsum(weight.get(state, 0.0) for state in states) or 1.0
            for named, to, taken in parts:
                mass = math.fsum(weight.get(state, 0.0) for state in taken)
                out_f.append((words, [(edges[to], 1.0)], columns, share * mass / whole))
                out_i.append(taken)
                out_s.append(_joined_said(words_said, named) if named else words_said)
                out_g.append(stage)
        return out_f, out_i, out_s, out_g

    def _split_by_mods(self, states, state_to, most: int = 8):
        """The rows that part `states` by the unwanted mods they hold, read from the top: [(words, place, items)], the last with words ""
        for the rest; None when no such list of at most `most` named rows sends every item to one place. A row names a mod alone, a count
        of the unwanted mods of a side, or a mod beside a count, a wanted mod or another unwanted mod (#1768: R06's rows need the count,
        R11's step 8 a suffix beside a prefix); the mods one companion sends to one place are one row ("... that is A or B")."""
        if any(state not in state_to for state in states):  # an item sent two ways (or none): no row can name its one place
            return None
        left = list(states)
        if len({state_to[state] for state in left}) < 2:
            return None
        held = {state: self._junk_types(state) for state in left}
        places = sorted({state_to[state] for state in left})
        if len(places) == 2:  # first, one set of mods of one side that every item of one place holds and no other item does
            best = None
            for to in places:
                mine = [state for state in left if state_to[state] == to]
                rest = [state for state in left if state_to[state] != to]
                theirs = set().union(*(held[state] for state in rest))
                for side in ("prefix", "suffix"):
                    kinds = {kind for each, kind in set().union(*(held[state] for state in mine)) - theirs if each == side}
                    if kinds and all(any((side, kind) in held[state] for kind in kinds) for state in mine):
                        names = self._type_names(Side(side), kinds)
                        if names and (best is None or len(names) < len(best[0])):
                            best = (names, side, to, mine, rest)
            if best is not None:
                names, side, to, mine, rest = best
                return [(f"an unwanted {side} that is {_or_names(names)}", to, mine), ("", state_to[rest[0]], rest)]
        wanted = {state: {i for i, status in enumerate(state.status) if status is Status.PASSING} for state in left}
        counts = {state: self._junk_counts(state) for state in left}
        # a count of the unwanted mods of a side is a companion where the row's items differ in it (R06: one unwanted prefix that is
        # Mana or Energy Shield goes one way, two unwanted prefixes with one of them Mana or Energy Shield the other, #1768)
        counted = sorted({(side, counts[state][side]) for state in left for side in ("prefix", "suffix")})
        counted = [(side, n) for side, n in counted if len({counts[state][side] for state in left}) > 1]
        picks = []  # (the companion held with it or None, side, family type or None for the companion alone, place, items)
        named = 0  # the rows the picks read as so far
        while len({state_to[state] for state in left}) > 1:
            best = None
            # the items left as flags, one per distinct item, so that a pick is an AND of two rows of flags, not a check of every holder of every
            # mod beside every other mod (#2328: the pairs of unwanted mods read their holders again for each pair, minutes on large lists)
            at: dict = {}
            for state in left:
                at.setdefault(state, len(at))
            size = len(at)
            holding_at: dict[tuple[str, str], list[int]] = {}  # each unwanted mod -> the items left that hold it
            for state, i in at.items():
                for feature in held[state]:
                    holding_at.setdefault(feature, []).append(i)
            holding = {feature: _flags(spots, size) for feature, spots in holding_at.items()}
            features = sorted(holding)
            everyone = np.ones(size, dtype=bool)
            place_at: dict = {}
            for state, i in at.items():
                place_at.setdefault(state_to[state], []).append(i)
            place_flags = [(to, _flags(spots, size)) for to, spots in place_at.items()]
            having: dict[tuple | None, np.ndarray] = {None: everyone}  # each companion -> the items left that hold it, made when first asked
            levels = [  # one mod alone first, then a count alone, then with a count, a wanted mod held, another unwanted mod held
                [(None, feature) for feature in features],
                [(("count", side, n), None) for side, n in counted],
                [(("count", side, n), feature) for side, n in counted for feature in features if feature[0] == side],
                [(("leaf", i), feature) for i in sorted(set().union(*(wanted[state] for state in left))) for feature in features],
                [(("mod", *other), feature) for other in features for feature in features if other != feature],
            ]
            for level in levels:
                # the mods of one side that each take items of one place beside one companion are one row ("... that is A or B"): the
                # largest such union is the pick (R06: Mana and Energy Shield, each alone, read as two rows split by another between)
                unions: dict[tuple, list] = {}
                for leaf, feature in level:
                    # only the items that hold the mod are read for it, not every item left for every mod (#2226)
                    companions = having.get(leaf)
                    if companions is None:
                        if leaf[0] == "mod":
                            companions = holding.get(leaf[1:], np.zeros(size, dtype=bool))
                        else:
                            companions = _flags([i for state, i in at.items() if self._companion_holds(leaf, state, held, wanted, counts)], size)
                        having[leaf] = companions
                    takers = companions if feature is None else holding[feature] & companions
                    count = int(np.count_nonzero(takers))
                    if not count or count == size:
                        continue
                    places = [to for to, flags in place_flags if np.logical_and(takers, flags).any()]
                    if len(places) != 1:
                        continue
                    key = (leaf, None if feature is None else feature[0], places[0])
                    union = unions.setdefault(key, [set(), np.zeros(size, dtype=bool)])
                    if feature is not None:
                        union[0].add(feature[1])
                    union[1] |= takers
                for (leaf, side, to), (kinds, taken) in unions.items():
                    if (count := int(np.count_nonzero(taken))) < len(left) and (best is None or count > len(best[3])):
                        best = (leaf, side, kinds, [state for state in left if taken[at[state]]], to)
                if best is not None:
                    break
            if best is None:
                return None
            leaf, side, kinds, takers, to = best
            if not (picks and kinds and picks[-1][:2] == (leaf, side) and picks[-1][3] == to and picks[-1][2]):
                named += 1  # a pick that reads as a row of its own (the join below): past `most` of them the answer is None (#2226)
                if named > most:
                    return None
            picks.append((leaf, side, kinds, to, takers))
            gone = set(takers)  # by hash, not a scan of the list per item: a list of thousands of items took minutes (#2226)
            left = [state for state in left if state not in gone]
        rows = []
        for leaf, side, kinds, to, takers in picks:  # consecutive picks of one side and one place read as one row: "... that is A or B"
            if rows and kinds and rows[-1][0] == leaf and rows[-1][1] == side and rows[-1][3] == to and rows[-1][2]:
                rows[-1][2].update(kinds)
                rows[-1][4].extend(takers)
            else:
                rows.append([leaf, side, set(kinds), to, list(takers)])
        if len(rows) > most:
            return None
        found = []
        for leaf, side, kinds, to, takers in rows:
            if not kinds:  # a count alone: "two unwanted prefixes"
                found.append((_junk_count_words(leaf[1], leaf[2]), to, takers))
                continue
            names = self._type_names(Side(side), kinds)
            if not names:
                return None
            junk = f"an unwanted {side} that is {_or_names(names)}"
            if leaf is None:
                found.append((junk, to, takers))
            elif leaf[0] == "count":
                found.append((_joined_said(_junk_count_words(leaf[1], leaf[2]), junk), to, takers))
            elif leaf[0] == "leaf":
                found.append((f"{self.leaf_text(leaf[1])} and {junk}", to, takers))
            else:  # two unwanted mods together: both named
                other = self._type_names(Side(leaf[1]), {leaf[2]})
                if not other:
                    return None
                if leaf[1] == side:  # two of one side: "... and another that is B", so that the two read as two mods
                    found.append((f"an unwanted {side} that is {_or_names(other)} and another that is {_or_names(names)}", to, takers))
                else:
                    found.append((f"an unwanted {leaf[1]} that is {_or_names(other)} and {junk}", to, takers))
        found.append(("", state_to[left[0]], left))
        return found

    def _junk_counts(self, state) -> dict[str, int]:
        """How many unwanted mods `state` holds on each side, counted as the step's list counts them (`_traits`: "two unwanted prefixes"):
        no crafted mod, no veiled mod, none that gives the goal anything."""
        found = {"prefix": 0, "suffix": 0}
        for slot in state.slots:
            if not slot.crafted and not self._veiled(slot.kind) and all(status is Status.ABSENT for status in slot.contribution):
                found[slot.side.value] += 1
        return found

    @staticmethod
    def _companion_holds(companion, state, held, wanted, counts=None) -> bool:
        """Whether `state` holds what a pick's companion names: nothing, a count of unwanted mods on a side, a wanted mod at the asked tier,
        or another unwanted mod."""
        if companion is None:
            return True
        if companion[0] == "count":
            return counts is not None and counts[state][companion[1]] == companion[2]
        if companion[0] == "leaf":
            return companion[1] in wanted[state]
        return (companion[1], companion[2]) in held[state]

    def _type_names(self, side: Side, kinds) -> list[str]:
        """The mods of the family types `kinds` on `side`, each by its short name ("Accuracy Rating"), as a player reads them on the item."""
        domain = self.data.base_items[self.ab.base_id].domain
        found: list[str] = []
        told = [kind for kind in kinds if kind.startswith("$")]  # mods the plan tells apart by themselves: named by their own texts
        if told:
            named = self._told_names(told)
            if not named:
                return []
            found.extend(named)
        for kind in sorted(kinds):
            if kind.startswith("$"):
                continue
            kinds_of = getattr(self.ab, "_kinds", None)  # a family type ("~n") by its families; a family the plan tells apart by name by its own
            if kind.startswith("~") and kinds_of is None:
                return []
            families = self._type_families(side, kind) if kind.startswith("~") else sorted(kind_families(kind))
            if not families:  # a type no pool of the plan holds: no name a player could check
                return []
            spawning = getattr(self.reader, "tiers", {})
            named = 0
            for family in families:
                members = [mod for mod in self.data.mods.values() if family in mod.families and mod.generation_type == side.value and mod.domain == domain]
                # a member this base can roll, as the item shows it (#2125: R11's helmet read "+# to Level of Socketed Trap Gems", which a
                # Lion Pelt cannot roll, and the Armour / Evasion / Life hybrid of another base, for the Evasion / Life one it holds)
                mod = next((mod for mod in members if mod.id in spawning), None)
                if mod is None:
                    continue  # no mod of the family spawns on this base: the item cannot hold one, so the list does not name it
                named += 1
                hashed = re.sub(r"\(-?[\d.]+--?[\d.]+\)|(?<![\w#])-?\d+(?:\.\d+)?(?![\w])", "#", mod_text(mod))  # the game's text, rolls as "#"
                # the rolls the base's members of that one text span, as the game shows a roll (#1531); "#" where they are no one ladder
                alike = [mod_text(other) for other in members if other.id in spawning and re.sub(r"\(-?[\d.]+--?[\d.]+\)|(?<![\w#])-?\d+(?:\.\d+)?(?![\w])", "#", mod_text(other)) == hashed]
                found.append((_spanned(alike) if len(alike) > 1 else alike[0]) or hashed)
            if not named:
                return []
        return list(dict.fromkeys(found))

    def _told_names(self, kinds: list[str]) -> list[str]:
        """The texts of the mods the kinds `kinds` ("$" + mod id: a mod the plan tells apart by itself, a Harvest swap's or a reroll's, or the
        first mod of a group of influence mods, `abstraction._kinds._influence_groups`, standing for every mod of the group) stand for, as the
        item shows them (#1768). The tiers of one ladder that lie next to each other are one line with their whole span ("+(6-17)% to Fire
        Resistance" for its first two tiers); tiers apart on the ladder stay apart, so no line spans a tier none of the kinds stands for."""
        groups = self.ab._kinds._influence_groups() if getattr(self.ab, "_kinds", None) is not None else {}
        held: list = []
        for kind in kinds:
            first = self.data.mods.get(kind[1:])
            if first is None:
                return []
            members = [self.data.mods[mod_id] for mod_id, head in groups.items() if head == first.id and mod_id in self.data.mods] or [first]
            held.extend(mod for mod in members if mod not in held)
        shape = lambda mod: re.sub(r"\(-?[\d.]+--?[\d.]+\)|(?<![\w#])-?\d+(?:\.\d+)?(?![\w])", "#", mod_text(mod))  # noqa: E731
        spawning = getattr(self.reader, "tiers", None)
        found: list[str] = []
        for hashed in dict.fromkeys(shape(mod) for mod in held):
            mine = [mod for mod in held if shape(mod) == hashed]
            families = set().union(*(set(mod.families) for mod in mine))
            # the ladder: every mod of the same text and family on that side, in the game's tier order (its required level)
            ladder = sorted(
                (
                    mod for mod in self.data.mods.values()
                    if mod.generation_type == mine[0].generation_type and families & set(mod.families) and shape(mod) == hashed
                    and (mod in mine or spawning is None or mod.id in spawning)  # a mod this base rolls, as the "~" names read it (#2125)
                ),
                key=lambda mod: (mod.required_level, mod.id),
            )
            at = sorted(ladder.index(mod) for mod in mine if mod in ladder)
            runs: list[list] = []
            for n in at:
                if runs and n == runs[-1][-1] + 1:
                    runs[-1].append(n)
                else:
                    runs.append([n])
            for run in runs:
                texts = [mod_text(ladder[n]) for n in run]
                found.append((_spanned(texts) if len(texts) > 1 else texts[0]) or hashed)
        return found

    def _type_families(self, side: Side, kind: str) -> list[str]:
        """The families of the family type `kind` ("~n"): in the pool of an item without influence, else in the pool of the influences an
        item of the plan holds. The numbers are one numbering over all influence sets (`TypeNumbers`), so "~n" is one type wherever met;
        a type only an influenced pool holds (R06's Hunter belt: Gain a Flask Charge when you deal a Critical Strike, ~17) came back
        nameless from the plain pool, and every row holding one stayed unparted (#1768)."""
        found = self.ab._kinds.families_of_type(side, kind)
        if found:
            return found
        for context in list(getattr(self.ab, "_contexts", {}).values()):
            found = context.kinds.families_of_type(side, kind)
            if found:
                return found
        return []

    def decision_stages(self, step: Step) -> tuple[list["Stage"], list[int | None]]:
        """The stages of `decisions(step)` (empty for a list of one stage) and, per row, its stage's index (None in a list of one stage)."""
        self.decisions(step)
        return self.__dict__.get("_decision_stages", {}).get(step.number, ([], []))

    def _staged_list(self, table: "_Table", flat: list, tests: np.ndarray, labels: np.ndarray, weight: np.ndarray, negative: np.ndarray, states: list):
        """A long list said group by group (#1664, `_route_decide.staged_list`): the items parted first by which of the wanted mods they hold
        at the asked tier (the stage of H63 and of the craft board), of the wanted mods the step's items differ in. Returns the rows, each
        with its stage's index, and the stages (`Stage`); None where the flat list is kept. `states` is one item state per column of
        `tests` (the columns of one view are of one stage: the stage is a fact a player sees)."""
        if len(flat) <= SHOWN_ROWS or not states:
            return None
        # a unit is a wanted mod asked alone (held or not) or a k-of-n group of the target (how many of it are held, up to k): which member
        # is held is no stage of its own (R06: one of Life / Armour / a resistance, any of them; the rows still part them where it matters)
        units: list[tuple] = []
        for i in range(len(self.plan.leaf_labels)):
            group = self.leaf_group(i)
            unit = ("leaf", i) if group is None else ("group", group)
            if unit not in units:
                units.append(unit)

        def value(state, unit) -> int:
            if unit[0] == "leaf":
                return int(state.status[unit[1]] is Status.PASSING)
            k, members = unit[1]
            return min(k, sum(state.status[i] is Status.PASSING for i in members))

        held = np.array([[value(state, unit) for unit in units] for state in states], dtype=np.int64).reshape(len(states), len(units))
        varying = [u for u in range(len(units)) if np.unique(held[:, u]).size > 1]
        if not varying:
            return None
        pairs = []  # a fact and its opposite ("with X" and "without X") a stage may be parted by again (#1664)
        for c, column in enumerate(table.columns):
            if column.key[:1] in (("fractured",), ("crafted",), ("imprint",), ("imprinted",), ("below",), ("blocks",)) and column.sign == "with":
                opposite = next((d for d, other in enumerate(table.columns) if other.key == column.key and other.sign == "without"), None)
                if opposite is not None and np.array_equal(tests[opposite], ~tests[c]):
                    pairs.append((c, opposite))
        staged = staged_list(flat, tests, labels, weight, held[:, varying], negative, pairs)
        if staged is None:
            return None
        rows, found = staged
        stages = []
        for key, share, rare, mask, split in found:
            words = self._stage_words([(units[u], v) for u, v in zip(varying, key)])
            said = _one_imprint([self._player_noun(table.columns[c], [states[i] for i in np.flatnonzero(mask)]) for c, _ in split])
            # a stage none of whose items holds X fractured, where other stages of the step part on it, says so: R04 step 4's Group F
            # read "with Projectiles Pierce ..." and sent the item to the Fracturing Orb, while Groups B and E parted on the Pierce
            # fractured, so a player holding a fractured Pierce read "go to step 3" and was refused (#1955)
            for c, opposite in pairs:
                if table.columns[c].key[0] != "fractured" or any(chosen in (c, opposite) for chosen, _ in split) or tests[c][mask].any() or not tests[c].any():
                    continue
                noun = self._player_noun(table.columns[opposite], [states[i] for i in np.flatnonzero(mask)])
                if noun.startswith("no "):  # the items lack it: the head says so already
                    continue
                leaf = self._fractured_leaf(table.columns[c].noun.removesuffix(" · fractured"))
                name = self._stage_name(leaf) if leaf is not None and noun.endswith(" (not fractured)") else ""
                has, sep, rest = words.partition(";")
                if name and has.startswith("with ") and name in has:  # the head names it already: marked there, never named twice (checker, #1758)
                    words = has.replace(name, f"{name} (not fractured)", 1) + sep + rest
                else:
                    said.append(noun)
            stages.append(Stage(words + ("; " + _and(said) if said else ""), share, rare, mask))
        return rows, stages

    def _stage_name(self, index: int) -> str:
        """A wanted mod as a group's words name it (rule H8): short, with its tier ("maximum Life T1", "crafted Elemental Damage with Attack
        Skills"); the rows below give the full text."""
        short = short_mod(self._leaf_mod_text(index))
        text = self.leaf_text(index)  # "<mod> · <note>": the note says a crafted mod, a tier or an essence (no clause of its own: `leaf_text` has it)
        tier = text.rpartition(" · ")[2] if " · " in text else ""
        if tier.startswith("crafted"):
            return f"crafted {short}"
        if self.short_words(index) is not None:  # "with Attributes" read as any roll beside "Attributes rolled 10 or 11" (a reader of R06)
            return f"{short} {tier}"
        return f"{short} {tier}" if re.fullmatch(r"T\d+(?: or better| or T\d+| to T\d+)?", tier) else short  # "T1 or T2": a hybrid's span (w0172)

    def _stage_words(self, said: list[tuple[tuple, int]]) -> str:
        """A stage in a player's words: per unit the step's items differ in (a wanted mod asked alone, or a k-of-n group of the target), what
        its items hold at the asked tier ("with maximum Life T1 and two of Fire Resistance / Cold Resistance / Lightning Resistance; without
        crafted Elemental Damage with Attack Skills")."""
        has, lacks = [], []
        for unit, value in said:
            if unit[0] == "leaf":
                (has if value else lacks).append(self._stage_name(unit[1]))
                continue
            k, members = unit[1]
            # the members named alike, with no tier (one member's "T1" beside another's essence note read as tiers apart: checker)
            names = " / ".join(dict.fromkeys(short_mod(self._leaf_mod_text(i)) for i in members))
            count = _NUMBER_WORDS.get(value, str(value))
            if value == 0:
                lacks.append(f"any of {names}")
            elif value < k:
                has.append(f"exactly {count} of {names} (not {_NUMBER_WORDS.get(k, str(k))})")
            else:  # the count is kept up to k: an item with more holds k all the same
                has.append(f"at least {count} of {names}" if k < len(members) else f"all of {names}")
        # "without" said of each: "no A, B or C" was read as "no A, but B or C" (the group words of #1664)
        return "; ".join(part for part in ("with " + _and(has) if has else "", ", ".join(f"without {name}" for name in lacks)) if part)

    def decision_said(self, step: Step) -> list[str]:
        """Per row of `decisions(step)`, its conditions in a player's words (`player_words`), in the list's order; "" for "anything else"."""
        self.decisions(step)
        return self.__dict__.get("_decision_said", {}).get(step.number, [])

    def player_words(self, table: "_Table", tests: np.ndarray, left: np.ndarray, taken: np.ndarray, conditions, states: list) -> str:
        """A row's conditions as a player checks them on the item in his hand (#1709 rule 6): the mods it has or lacks in item terms, a
        lower tier said as one ("a lower tier of maximum Life"), and a count of the mods the target does not ask said as the free slots it
        leaves where those take the same items among the rows left (`left`): "a free prefix", "all three suffixes full". A wanted mod the
        row's items all lack at every roll is said so ("no maximum Life mod of any roll"): the row's words then hold on all its items still
        (they are only stronger), so the row takes the same items. "" for the last row ("anything else")."""
        if conditions is None:
            return ""
        chosen = list(conditions)
        for at, c in enumerate(chosen):  # a count of other mods said as free slots, where that takes the same items
            column = table.columns[c]
            if column.key[:1] != ("junk",):
                continue
            for o, other in enumerate(table.columns):
                if other.key != ("open", column.key[1]) or not tests[o][taken].all():
                    continue
                trial = [*chosen[:at], o, *chosen[at + 1 :]]
                covered = left.copy()
                for t in trial:
                    covered &= tests[t]
                if np.array_equal(covered, taken):
                    chosen = trial
                    break
        parts: list[str] = []
        columns = sorted((table.columns[c] for c in chosen), key=lambda column: column.order)
        sides = {column.key[1] for column in columns if column.key[:1] in (("junk",), ("open",))}
        named = {column.key[1] for column in columns if column.key[:1] in (("leaf",), ("below",))}
        below = []  # a count of other mods on a side: the lower tiers of wanted mods there that every item holds one of, said
        for index in range(len(self.plan.leaf_labels)):  # (a lower tier is no "other" mod: readers on R08, R09 read the row as impossible)
            if index in named or not states or self.leaf_group(index) is not None or not any(state.status[index] is Status.BELOW for state in states):
                continue
            try:
                leaf_side = self.reader.leaf(index)[0]
            except ValueError:
                continue
            if leaf_side.value in sides:
                below.append(index)
        if below and all(any(state.status[i] is Status.BELOW for i in below) for state in states):
            # a leaf whose BELOW is its own tier rolled short is said so, never "a lower tier" (R06's (10-12)% Attributes rolled 10 or 11)
            names = list(dict.fromkeys(self.leaf_name(i) for i in below if self.short_words(i) is None))
            said = ["a lower tier of " + (names[0] if len(names) == 1 else f"{', '.join(names[:-1])} or {names[-1]}")] if names else []
            said += list(dict.fromkeys(short for i in below if (short := self.short_words(i)) is not None))
            parts.append(" or ".join(said))
        else:  # a count of unwanted mods on a side where other items of the step hold a lower tier there: the row says its items hold none
            others = self.__dict__.get("_words_step_states", ())  # (#1741: R08, R09 step 4 read a lower tier as "an unwanted prefix")
            for index in range(len(self.plan.leaf_labels)):
                if index in named or not states or self.leaf_group(index) is not None:
                    continue
                if any(state.status[index] is Status.BELOW for state in states) or not any(state.status[index] is Status.BELOW for state in others):
                    continue
                try:
                    leaf_side = self.reader.leaf(index)[0]
                except ValueError:
                    continue
                short = self.short_words(index)
                if short is None and self._lower_held(index, states):
                    continue  # the row's items may hold a lower tier the plan counts unwanted: "no lower tier of X" is untrue (#1805)
                if leaf_side.value in sides and not self._absent_said(index, states):
                    parts.append(f"no {short}" if short is not None else f"no lower tier of {self.leaf_name(index)}")
        for index in range(len(self.plan.leaf_labels)):  # a count of other mods on a side: a wanted mod of that side none of the items has, said
            if index in named or not states:
                continue
            absent = self._absent_said(index, states)
            if not absent and not self._lower_held(index, states):
                continue
            try:
                leaf_side, _, note = self.reader.leaf(index)
            except ValueError:
                continue
            if leaf_side.value in sides and not note.startswith("crafted"):  # a bench-made mod is never rolled there  # "two other prefixes" was read as "two prefixes but not Life T1" (readers on R05): no Life of any roll is said
                # an item of the row may hold a lower tier the plan counts unwanted: only the asked tier is said absent (#1805)
                parts.append(f"no {self.leaf_name(index)} mod of any roll" if absent else f"no {self.tier_named(index)}")
        for column in columns:
            text = self._player_noun(column, states)
            if text not in parts:
                parts.append(text)
        parts = _one_imprint(list(dict.fromkeys(parts)))  # a condition said once (#1747: "a lower tier of Armour" twice)
        parts = self._lower_in_row(parts, states)
        return has_then_lacks(parts)

    def _absent_said(self, index: int, states: list) -> bool:
        """Whether a row may say "no X mod of any roll" of leaf `index`: none of its items meets it at any roll, and the leaf is no member of a
        group and no mod an essence of the route forces (a forced mod at another tier than the leaf's stays on the card: readers on R11)."""
        if self.leaf_group(index) is not None:
            return False
        if set(self.ab.goal.leaves[index].mod_ids) & set(self.forced) or self._leaf_family_forced(index):
            return False
        if not all(state.status[index] is Status.ABSENT for state in states):
            return False
        # a mod of the leaf's family that gives it nothing (R24: a plain Movement Speed where the target asks the Onslaught hybrid) is a
        # "Movement Speed mod" all the same: the row cannot say there is none (readers of #1725, step 6 of R24)
        families = {family for mod_id in self.ab.goal.leaves[index].mod_ids if mod_id in self.data.mods for family in self.data.mods[mod_id].families}
        if any(families & self._slot_families(slot) for state in states for slot in state.slots if not slot.crafted):
            return False
        # a junk slot held by a family type ("~n") of the leaf's family is a mod of that family of some roll: a lower tier the plan counts
        # unwanted (R20's T2/T3 Mine Damage as "~24"), so "no Mine Damage mod of any roll" is untrue of such an item (#1805)
        return index not in self._row_lower(states)

    def _row_lower(self, states: list) -> set[int]:
        """`lower_as_junk(states)` for a row's items, kept for the row being said (each row's words ask it per leaf)."""
        memo = self.__dict__.get("_row_lower_memo")
        if memo is None or memo[0] is not states:
            memo = (states, set(self.lower_as_junk(states)))
            self.__dict__["_row_lower_memo"] = memo
        return memo[1]

    def _lower_held(self, index: int, states: list) -> bool:
        """Whether a row's items all lack leaf `index` at its asked tier, and some may hold a lower tier of it the plan counts unwanted
        (`lower_as_junk`): the row says "no X T1" of them (`tier_named`), never "no X mod of any roll" (#1805). Not for a group's member or a
        mod an essence of the route forces, which `_absent_said` leaves unsaid too."""
        if not states or self.leaf_group(index) is not None:
            return False
        if set(self.ab.goal.leaves[index].mod_ids) & set(self.forced) or self._leaf_family_forced(index):
            return False
        return all(state.status[index] is Status.ABSENT for state in states) and index in self._row_lower(states)

    def tier_named(self, index: int) -> str:
        """A wanted mod by its short name and its asked tier, "Mine Damage T1", where the leaf's note is a tier; else its whole text."""
        text = self.leaf_text(index)
        note = text.rsplit(" · ", 1)[1] if " · " in text else ""
        return f"{self.leaf_name(index)} {note}" if re.match(r"T\d", note) else text

    def _lower_in_row(self, parts: list[str], states: list) -> list[str]:
        """A row's parts with `LOWER_IN_ROW` after its count of unwanted mods of a side, where it says "no X T1" of a leaf of that side whose
        lower tier its items may hold (`_lower_held`): the count counts that lower tier (#1805)."""
        lowered: dict[str, list[str]] = {}
        for index in sorted(self._row_lower(states)) if states else ():
            if f"no {self.tier_named(index)}" not in parts or not self._lower_held(index, states):
                continue
            mod = next((self.data.mods[m] for m in self.ab.goal.leaves[index].mod_ids if m in self.data.mods), None)
            if mod is not None and mod.generation_type in ("prefix", "suffix"):
                lowered.setdefault(mod.generation_type, []).append(self.leaf_name(index))
        for side, names in lowered.items():
            at = next((i for i, part in enumerate(parts) if f"unwanted {side}" in part), None)
            if at is not None:
                parts = [*parts[:at], parts[at] + LOWER_IN_ROW.format(names=_and(list(dict.fromkeys(names)), "or"), side=side), *parts[at + 1 :]]
        return parts

    def _slot_families(self, slot) -> frozenset[str]:
        """The mod families a slot of a state holds, where its kind names them (none for a family type or a junk slot); kept per kind."""
        kind = slot.kind or ""
        cache = self.__dict__.setdefault("_kind_families", {})
        if kind not in cache:
            found: set[str] = set()
            if kind.startswith("$"):
                mod = self.data.mods.get(kind[1:])
                found = set(mod.families) if mod is not None else set()
            elif kind and not kind.startswith("~"):
                found = kind_families(kind)
            cache[kind] = frozenset(found)
        return cache[kind]

    def _leaf_family_forced(self, index: int) -> bool:
        families = {family for mod_id in self.ab.goal.leaves[index].mod_ids if mod_id in self.data.mods for family in self.data.mods[mod_id].families}
        return any(family in self.data.mods[mod_id].families for mod_id in self.forced if mod_id in self.data.mods for family in families)

    def _player_noun(self, column: "_Column", states: list) -> str:
        """One condition of a row in a player's words (`player_words`)."""
        kind = column.key[0] if column.key else ""
        if kind in ("leaf", "below"):
            index = column.key[1]
            short = self.leaf_name(index)
            if column.sign == "without" and states and self._absent_said(index, states):
                return f"no {short} mod of any roll"
            if kind == "leaf" and column.sign == "without" and self._lower_held(index, states):
                return f"no {self.tier_named(index)}"  # its items may hold a lower tier counted unwanted (#1805)
            if kind == "below":
                rolled_short = self.short_words(index)
                if rolled_short is not None:  # the asked tier rolled short, named as such: "Attributes under roll 12" fit any Attributes mod (R06)
                    return rolled_short if column.sign == "with" else f"no {rolled_short}"
                rolls = [roll for roll in (self.ab.goal.leaves[index].min_roll or ()) if roll is not None]
                if rolls:  # a leaf that asks a roll: below it is "under roll 12", not a lower tier (readers on R06)
                    return f"{short} under roll {rolls[0]}" if column.sign == "with" else f"no {short} under roll {rolls[0]}"
                return f"a lower tier of {short}" if column.sign == "with" else f"no lower tier of {short}"
            return self.leaf_text(index) if column.sign == "with" else f"no {self.leaf_text(index)}"
        if kind in ("junk", "open"):
            side = column.key[1]
            # "an unwanted suffix", not "another suffix": readers of #1725 counted the wanted Strength, a crafted lock and a veiled mod as "another"
            noun = column.noun.replace("open ", "free ")
            if kind == "open" and column.sign == "with" and noun.startswith("no free "):
                rarities = {state.flags.rarity for state in states}
                if len(rarities) != 1:  # a Magic and a Rare item hold another count of a side (checker): said without one
                    return f"no free {side}"
                full = _capacity(self.data, self.ab.base_id, Side(side), next(iter(rarities)))
                return f"all {_NUMBER_WORDS.get(full, str(full))} {side}es full" if full > 1 else f"the {side} full"
            veil = " (a veiled mod is not counted)" if kind == "junk" and self.plan_veils else ""  # #1737: readers counted the Veiled Prefix
            if column.sign == "without":
                return f"no {noun.removeprefix('an ').removeprefix('a ')}{veil}"
            if veil:
                return re.sub(r"\b([1-6]) ", lambda found: f"{_NUMBER_WORDS[int(found.group(1))]} ", noun) + veil
            if noun.startswith("1 free"):  # exactly one: "a free suffix" was read as "at least one" (readers on R14)
                return noun.replace("1 free", "exactly one free", 1)
            if kind == "junk" and noun.startswith("an unwanted "):  # exactly one too: read as "at least one", a later row looked unreachable (readers, #1768)
                return noun.replace("an unwanted ", "exactly one unwanted ", 1)
            return re.sub(r"\b([1-6]) ", lambda found: f"{_NUMBER_WORDS[int(found.group(1))]} ", noun)
        if kind == "crafted":
            text = column.noun.removesuffix(" · crafted")
            return f"the crafted {text}" if column.sign == "with" else f"no crafted {text}"
        if kind in ("implicit", "implicit-below") and column.sign == "without" and states:
            at, index = column.key[1], column.key[2]
            if all(state.implicits[at].contribution[index] is Status.ABSENT for state in states):  # another implicit, or none (#1056)
                return f"no {column.noun.partition(' · ')[0]} implicit of any grade or roll"  # the side named where both may hold it
        if kind == "fractured" and column.sign == "without":  # "no X · fractured" was read as "X gone" (readers on R04)
            text = column.noun.removesuffix(" · fractured")
            # "X not fractured (or not there)" was read as "has not X" (#1758, R13): said by what the row's items hold, when they agree
            leaf = self._fractured_leaf(text)
            if leaf is not None and states:
                held = {state.status[leaf] is Status.PASSING for state in states}
                if held == {True}:
                    return f"{text} (not fractured)"
                if held == {False}:
                    return f"no {text}"
            return f"{text} (if there, not fractured)"
        if column.sign == "without":
            if column.noun.startswith(("any of ", "any of: ")):
                return f"none of {column.noun.removeprefix('any of: ').removeprefix('any of ')}"
            return "no " + re.sub(r"^another ", "other ", column.noun.removeprefix("an ").removeprefix("a "))
        return column.noun

    def _fractured_leaf(self, text: str) -> int | None:
        """The wanted mod a fractured mod's words (`_fractured_text` without its mark) name, by the mod's text; None for no wanted mod."""
        mod = text.split(" · ")[0]
        return next((i for i in range(len(self.ab.goal.leaves)) if self.leaf_text(i).split(" · ")[0] == mod), None)

    def card(self, states: list) -> ItemCard:
        """The card of the item `states` stand for (`card_of_states`), with each k-of-n group of the target that every one of them meets and
        that no slot of the card names: under the card, as on the goal card (#1657; R06's finished belt read "any mod" where it holds one of
        Life, Armour or a resistance). A group whose members sit on one side is said in that side's slots instead, as the target card says it
        (`with_group_slots`, #1787); a group whose members sit on both sides has no slot of its own to say it in."""
        key = (tuple(states), self.reader._scope)  # one card of the same items in the same step for the page (#2328)
        cards = self.__dict__.setdefault("_cards", {})
        if key not in cards:
            cards[key] = self._card(states)
        return cards[key]

    def _card(self, states: list) -> ItemCard:
        """`card`, drawn."""
        card = card_of_states(self.ab, states, self.reader)
        groups = sorted(self._groups(), key=lambda group: group[1][0])  # in the target's order, as `card_of_target` lists them (checker)
        if not groups or not states:
            return card
        forced, either = self.reader.forced_here()  # the group's members as at the step the card is drawn in (#1778)
        targets = self.__dict__.setdefault("_target_cards", {})
        key = (tuple(sorted(forced)), either)
        if key not in targets:
            asked = getattr(self.plan, "asked_target", self.plan.target)
            targets[key] = card_of_target(self.data, asked, self.start_item, forced, either)
        target = targets[key]
        if len(target.groups) != len(groups):
            return card
        named = {slot.text for slot in (*card.prefixes, *card.suffixes) if slot.tone == "wanted"}
        shown = []
        for (k, members), group in zip(groups, target.groups):
            if not all(sum(state.status[i] is Status.PASSING for i in members) >= k for state in states):
                continue
            texts = {slot.text for slot in group.members}
            if group.slot is not None:  # a group of one side: said in that side's slots, as on the target card (#1657, #1787)
                said = with_group_slots(card, group, k)
                if said is not None:
                    card = said
                    continue
                group = replace(group, slot=None, side=None)  # no slots left to say it in: under the card, as before
            if named & texts or any(text.startswith(("one of ", "one of: ")) and set(one_of_members(text)) <= texts for text in named):
                continue
            shown.append(group)
        return replace(card, groups=tuple(shown)) if shown else card

    def decision_items(self, step: Step) -> list[list]:
        """Per row of `decisions(step)`, the item states the row takes (the items its words hold), in the list's order."""
        self.decisions(step)
        return self.__dict__.get("_decision_items", {}).get(step.number, [])

    def row_words(self, step: Step, words: str, went: list[tuple[Edge, float]], share: float) -> str:
        """A row of the list "Where the item goes" in words, with no "else": what its items hold, where they go and the share of uses."""
        lead = f"{words}: " if words else "any other item: "
        if len(went) == 1:
            return f"{lead}{self._place(step, went[0][0])} ({chance_text(share)})"
        parts = ", ".join(f"{self._place(step, edge)} on {chance_text(part)}" for edge, part in went)
        return f"{lead}{ALIKE_WORDS} ({chance_text(share)}): {parts}"

    def decision_field(self, step: Step) -> Field | None:
        """The rows of `decisions` as a field: at most `SHOWN_ROWS`, the rarer rest in a list below them; None without rows."""
        rows = self.decisions(step)
        if not rows:
            return None
        lines: list[Line] = []
        texts: list[str] = []
        for at, (words, went, _, share) in enumerate(rows):
            lead = ("else " if at else "") + (f"{words}: " if words else "any other item: " if at else "")
            if len(went) == 1:
                edge = went[0][0]
                place = self._place(step, edge)
                text = f"{lead}{place} ({chance_text(share)})"
                lines.append(self.link(text, edge.to + 1) if edge.to != step.number else Line(text))
            else:  # items a player sees alike that the plan sends on differently
                parts = ", ".join(f"{self._place(step, edge)} on {chance_text(share)}" for edge, share in went)
                lines.append(Line(f"{lead}{ALIKE_WORDS} ({chance_text(share)}): {parts}"))
            said = lines[-1]  # a folded row says its place once: "go to step 4", not "go to step 4 → step 4" (readers of unseen pages)
            texts.append(said.text + (f" {said.anchor}" if said.anchor and not re.search(rf"{re.escape(said.anchor.removeprefix('→ '))}(?!\d)", said.text) else ""))
        if len(lines) > SHOWN_ROWS:  # the first rows, the rarer middle folded, and the last row ("any other item", often the common case) shown
            rest = texts[SHOWN_ROWS - 2 : -1]
            fold = Line(f"else check the other {len(rest)} rows, in this order, before the last row", more=tuple(rest), more_title="show them", more_apart=True)
            lines = [*lines[: SHOWN_ROWS - 2], fold, lines[-1]]
        head = [Line("check the item from the top; the first row that holds says what is next:")]
        if any(edge.kind == "goal" for edge in step.edges):  # the target's items are told by its mods, before any row (checker: a row could hold on them)
            if self.finish_row is not None:  # the mods are made: the finish steps follow (#1234; crafter on R17: "it is done" read as the end)
                head.append(self.link(f"the item holds every mod the target asks: then {finish_title(self.finishing[0])}", self.finish_row))
            else:
                head.append(Line("the item holds every mod the target asks: it is done"))
            lines = [replace(line, text=line.text if line.text.startswith("else ") else f"else {line.text}") for line in lines]
        return Field(DECIDE, (*head, *lines))

    def _place(self, step: Step, edge: Edge) -> str:
        """Where a branch goes on to, as a row of `decision_field` says it: this step again, the item given up, or the next action."""
        if edge.to == step.number:
            return "this step again"
        if self.restarts(edge):
            return f"{self.lost_item()} for {self.cost_lines(self.flow.steps[edge.to - 1].action)[0]}"
        return f"then {self.next_title(edge)}"

    @staticmethod
    def draw_one_way(step: Step):
        """The one edge of the first draw's step when every item goes on to the same step whatever it came with, none lost: the step then
        has nothing to check (R20 step 2); None otherwise, and for any other step."""
        if step.action is None or step.action.label != DRAW_LABEL or not step.edges:
            return None
        if any(edge.kind in ("failure", "goal", "again") or edge.to is None for edge in step.edges) or len({edge.to for edge in step.edges}) != 1:
            return None
        return step.edges[0]

    @staticmethod
    def sure(action: Action) -> bool:
        """Whether one use of the action always gives the same item (a bench craft, Remove Crafted Mods): it never misses, and where its
        items go on to differs only by the item it was used on, not by chance (#984)."""
        return sum(1 for outcome in action.outcomes if outcome.weight > 0) <= 1

    def chance_lines(self, step: Step, action: Action, shown: list[Edge], below: int, sure: bool) -> list[Line]:
        """One line per place the outcomes that lose no wanted mod lead to, with the exact mixture of their chances.

        For a sure action (`sure`) the lines are the shares of its uses that go on to each step, by the item it was used on (`step_row`
        titles them so): a chance of a sure use would read as a miss (#984). A restart is never sure here: what it buys is a new random item."""
        if len(shown) == 1:
            edge = shown[0]
            onward = edge.kind not in ("goal", "again") and edge.to is not None and edge.to + 1 != below
            if self.sure(action):  # one place and one outcome: said only when that place is not the row below (a loop back, a jump)
                return [self.link(f"then {self.next_title(edge)}", edge.to + 1)] if onward else []
            if action.label == DRAW_LABEL and edge.kind not in ("goal", "again") and edge.to is not None and all(other is edge or other.kind != "failure" for other in step.edges):
                # every listing goes on the same way, whatever it came with (R20: the essence of the next step rerolls it, #1442)
                text = f"whatever mods it came with, go on with {self.next_title(edge)}"
                return [self.link(text, edge.to + 1)] if onward else [Line(text)]
            text = chance_text(edge.chance)
            if edge.kind == "goal" and self.finish_row is not None:  # the mods are made: the finish steps follow (#1234)
                return [self.link(f"{text}, then {finish_title(self.finishing[0])}", self.finish_row)]
            return [self.link(f"{text}, then {self.next_title(edge)}", edge.to + 1)] if onward else [Line(text)]
        lines = []
        for edge, (what, _) in zip(shown, self.phrases(step, shown)):
            text = f"{what}: {chance_text(edge.chance)}" + (" of uses" if sure else "")
            if edge.kind == "goal" and self.finish_row is not None:
                lines.append(self.link(text, self.finish_row))
            else:
                lines.append(Line(text) if edge.kind in ("goal", "again") else self.link(text, edge.to + 1))
        return lines

    def wiped(self) -> bool:
        """Whether the plan's restart wipes the same item (one Orb of Scouring, the restart of a given start: OR-42, #1691), not a new one."""
        found = self.__dict__.get("_wiped")
        if found is None:
            found = self.__dict__["_wiped"] = any(priced.label == RESTART and isinstance(priced.offer.action, WipeToStart) for priced in self.plan.offers)
        return found

    def lost_item(self) -> str:
        """What a use that sends the item to the restart does to it, in a player's words: the item is given up and a new one bought (#1602)."""
        if self.wiped():
            return f"the item is started over: {WIPE_WORDS}"
        again = "made at the vendor" if self.first is not None else "made" if self.plan.start_price.made is not None else "bought"
        return f"the item is given up: a new one is {again}"

    def restarts(self, edge: Edge) -> bool:
        """Whether the edge leads to the restart: the item it leaves is given up."""
        if edge.to is None:
            return False
        there = self.flow.steps[edge.to - 1].action
        return there is not None and there.label == RESTART

    def failure_lines(self, step: Step, failing: list[Edge]) -> list[Line]:
        """One line per place a use that loses a wanted mod, or restarts the item, leads to. A line to the restart says first the share of the
        uses that lose the item, then why: R13's Fracturing Orb, 44% of the plan's cost, loses the belt on about half of its uses (#1602)."""
        lines: list[Line] = []
        merged: dict[str, list[tuple[str, Edge]]] = {}  # one loss said once, with each place its items go on to (crafters on R06: four lines alike)
        rows = self.failure_rows(step, failing)  # per failing edge, the lines of the step's list that take its items, where they are tied (#1806)
        for edge, (what, _) in zip(failing, self.phrases(step, failing)):
            if self.restarts(edge):
                lines.append(self.link(f"{chance_text(edge.chance)} of uses: {what}", edge.to + 1))
                continue
            base = self.edge_phrase(step, edge)[0]
            if what.startswith(f"{base}, ") and edge.kind == "failure":
                if base not in merged:
                    lines.append(Line(base))  # its place, filled below
                merged.setdefault(base, []).append((what[len(base) + 2 :], edge))
            else:
                lines.append(self.link(f"{what} ({self.loss_share(step, edge)}){self.rows_said(step, edge, rows, failing)}", edge.to + 1))  # a share of the uses, as the list's (crafter on R06, #1696)
        for base, tails in merged.items():
            at = next(i for i, line in enumerate(lines) if line.text == base and line.href is None)
            taken = sorted({row for _, edge in tails for row in rows.get(id(edge), ())})
            if len(tails) == 1:
                tail, edge = tails[0]
                lines[at] = self.link(f"{base}, {tail} ({self.loss_share(step, edge)}){self.rows_said(step, edge, rows, failing)}", edge.to + 1)
            else:
                # each way on with its own list line, in its place: "lines 4, 5 and 6" after three ways read as pairing them in order (crafter on R04)
                text = f"{base}; the item then goes on: " + "; ".join(
                    f"{tail} ({self.loss_share(step, edge)}{self.rows_said(step, edge, rows, failing, tell=False)})" for tail, edge in tails
                )
                places = {edge.to for _, edge in tails}
                lines[at] = self.link(text, places.pop() + 1) if len(places) == 1 else Line(text)  # one place: its link, as a single tail has (checker)
        return lines

    def rows_said(self, step: Step, edge: Edge, rows: dict[int, tuple[int, ...]], failing: list[Edge], tell: bool = True) -> str:
        """The end of a failure line tied to the step's list (#1978): the list lines that take its items, each paired with the mod lost where
        the line loses one of several and its lines differ by which (R20 step 8: "where Area Damage T1 is the one lost, line 2 ...; where
        Burning Damage T1 is, line 5"); and a line's own words where another failure line loses the same mod and goes on by another list
        line (R20 step 8: Mine Damage lost goes by line 3 or line 4, told apart by what else the item holds)."""
        taken = rows.get(id(edge), ())
        if not taken:
            return ""
        paired = self._loss_pairs(step, edge, taken)
        if paired:
            return paired
        said = _rows_said(taken)
        if tell and len(taken) == 1 and self._loss_shared(edge, rows, failing):
            words = self.decision_said(step)[taken[0] - self._first_row(step)]  # the line as the list prints it (crafter on R20)
            if words:
                said += f" (its items: {words})"
        return said

    def _first_row(self, step: Step) -> int:
        """The number of the first decision row of the step's list: 2 where the target is its line 1."""
        return 2 if any(edge.kind == "goal" for edge in step.edges) else 1

    def _loss_pairs(self, step: Step, edge: Edge, taken: tuple[int, ...]) -> str:
        """`rows_said`'s pairs: where a loss of one of several mods lands on several list lines, each kind of item it leaves (by the lost
        mods it is left without) with the lines that take it: "; lines 2 and 5 of the list above take it: an item left without Area Damage
        T1, line 2; one left without Burning Damage T1 and Area Damage T1, lines 2 and 5". An item may lack a mod it never held (R20 step
        8: line 5's items lack both), so the words say what the item is left without, never which mod the use took. "" where the lost
        mods are fewer than two, the lines fewer than two, or every item is left without the same mods."""
        lost = sorted(edge.lost)
        if len(taken) < 2 or len(lost) < 2:
            return ""
        items = self.decision_items(step)
        first, landing = self._first_row(step), set(edge.states)
        kinds: dict[tuple[int, ...], set[int]] = {}
        for row in taken:
            for state in landing.intersection(items[row - first]):
                kinds.setdefault(tuple(i for i in lost if state.status[i] is not Status.PASSING), set()).add(row)
        kinds.pop((), None)
        if len(kinds) < 2:
            return ""
        order = sorted(kinds.items(), key=lambda pair: (min(pair[1]), len(pair[0]), pair[0]))
        parts = []
        for at, (without, rows) in enumerate(order):
            names = _and([self.tier_named(i) for i in without], "and")
            lines = sorted(rows)
            where = f"row {lines[0]}" if len(lines) == 1 else f"rows {_and([str(n) for n in lines], 'and')}"
            parts.append(f"{'an item' if at == 0 else 'one'} left without {names}, {where}")
        return _rows_said(taken) + ": " + "; ".join(parts)

    def _loss_shared(self, edge: Edge, rows: dict[int, tuple[int, ...]], failing: list[Edge]) -> bool:
        """Whether another failure line of the step loses a mod this edge loses and goes on by another list line (#1978 point 2)."""
        mine = set(rows.get(id(edge), ()))
        return any(
            other is not edge and set(other.lost) & set(edge.lost) and rows.get(id(other)) and not set(rows[id(other)]) <= mine
            for other in failing
            if not self.restarts(other)
        )

    def failure_rows(self, step: Step, failing: list[Edge]) -> dict[int, tuple[int, ...]]:
        """Per failing edge (by `id`), the numbers of the lines of the step's list ("After each use") that take the items it lands on, where
        the step's failure lines are tied to the list (`failure_tied`); empty otherwise. A line's number is its place in `outcomes`: the
        target first when the step can make it, then the rows of `decisions`."""
        rows = self.decisions(step)
        if not rows or not self.failure_tied(step, failing):
            return {}
        first = 2 if any(edge.kind == "goal" for edge in step.edges) else 1
        found = {}
        for edge in failing:
            if self.restarts(edge) or not edge.states:
                continue
            landing = set(edge.states)
            found[id(edge)] = tuple(first + r for r, items in enumerate(self.decision_items(step)) if landing.intersection(items))
        return found

    def failure_tied(self, step: Step, failing: list[Edge]) -> bool:
        """Whether a step's failure lines name the lines of its list that take their items (#1805): where a failure line's share, as the
        page prints it (its own, or the "another" and "in all" figures of `loss_share`), is the share of a line of the list that takes none of
        its items, the target's line 1 included (#2007). A player matches the two blocks by their shares
        (R20 step 8: "one of these lost ... (≈16%)" read as line 6, "no unwanted suffix and exactly one free suffix" (≈16%), the same item's
        other result; line 8, "anything else", takes it)."""
        rows = self.decisions(step)
        items = self.decision_items(step)
        if not rows or any(stage is not None for stage in self.decision_stages(step)[1]):
            return False  # a list said group by group: its items are matched by their group first, the lines are many (R04)
        goals = [edge for edge in step.edges if edge.kind == "goal"]
        # the list's lines with their shares as printed: the target first (line 1, its items never a failure line's), then the rows (#2007)
        lines = [(math.fsum(edge.chance for edge in goals), frozenset())] if goals else []
        lines += [(row[3], frozenset(taken)) for row, taken in zip(rows, items, strict=True)]
        for edge in failing:
            if self.restarts(edge) or not edge.states:
                continue
            shown = {chance_text(share).lstrip("≈") for share in loss_figures(step, edge)}  # "≈16%" and "16%" read alike
            if any(chance_text(share).lstrip("≈") in shown and not taken.intersection(edge.states) for share, taken in lines):
                return True
        return False

    def kept_words(self, step: Step, failing: list[Edge]) -> str:
        """The words that say what the list's last line ("anything else") takes, on a step whose failure lines are tied to its list
        (`failure_tied`), where the line takes no failure line's item and every item of it
        holds a wanted mod a failure line of the step speaks of losing (R20 step 4: the same use's other result, the mod kept; that its items come
        from the same use is not checked, only that the words hold on every one of them, checker); " (such an
        item holds Mine Damage T1 or Burning Damage T1)"; "" otherwise (#1806, part B of #1805)."""
        items = self.decision_items(step)
        said = self.decision_said(step)
        if not items or said[-1] or not items[-1] or not self.failure_tied(step, failing):
            return ""
        _, stage_of = self.decision_stages(step)
        if stage_of[-1] is not None:
            return ""
        last = items[-1]
        if any(set(last).intersection(edge.states) for edge in failing if not self.restarts(edge)):
            return ""  # the line takes a failure line's items: that line names it (`failure_rows`), and its items are no other result
        lost = sorted({i for edge in failing if not self.restarts(edge) for i in edge.lost})
        every = [i for i in lost if all(state.status[i] is Status.PASSING for state in last)]
        some = [i for i in lost if i not in every and any(state.status[i] is Status.PASSING for state in last)]
        if some:  # "or" with a mod every item holds would say nothing (R20 step 4's essence mod): the line is said by the mods some hold
            if not all(any(state.status[i] is Status.PASSING for i in some) for state in last):
                return ""
            return KEPT_IN_ROW.format(names=_and(list(dict.fromkeys(self.tier_named(i) for i in some)), "or"))
        return KEPT_IN_ROW.format(names=_and(list(dict.fromkeys(self.tier_named(i) for i in every)), "and")) if every else ""

    def loss_share(self, step: Step, edge: Edge) -> str:
        """The share of the uses a loss line says, "≈23% of uses", and, where uses that lose no wanted mod go to the same step too, those
        and the sum (#1840: R06's Annulment said "≈23% of uses" lose the Attributes mod or the essence's Strength, while its list sent ≈34% to
        step 2: the other ≈11% take off an Attributes mod under the asked roll, or the item held none, and lose no wanted mod). The list's
        rows count every use that goes there, so the two figures add up only when both are said."""
        figures = loss_figures(step, edge)
        said = f"{chance_text(figures[0])} of uses"
        if len(figures) == 1:
            return said
        _, other, whole = figures
        return (
            f"{said}; another {chance_text(other)} of uses go to step {edge.to + 1} losing no wanted mod at the tier or roll the target asks, "
            f"{chance_text(whole)} of uses to step {edge.to + 1} in all"
        )

    def restart_lines(self, step: Step, edges: list[Edge]) -> list[Line]:
        """Where a restart goes: the start item again, a line per step it leads to, with the chance only when there are several (#892)."""
        many = len(edges) > 1
        return [
            self.link(f"{what}{f' ({chance_text(edge.chance)})' if many else ''}", edge.to + 1)
            for edge, (what, _) in zip(edges, self.phrases(step, edges))
        ]

    def phrases(self, step: Step, edges: list[Edge]) -> list[tuple[str, bool]]:
        """`edge_phrase` of each edge, with the action each goes on with when it leads to another step: ", then Fracturing Orb" (#1442).

        A player who holds the item of a branch must be told what to do with it next, not only which row to read; a branch that leads back to
        the same step with a mod lost says so (", this step again"). A phrase that only names the row ("the item of step 4") becomes the action.
        """
        found = []
        for edge, (what, names_row) in zip(edges, (self.edge_phrase(step, edge) for edge in edges)):
            if edge.to is None or edge.kind in ("goal", "again") or (step.action is not None and step.action.label == RESTART):
                found.append((what, names_row))
            elif edge.to == step.number:
                found.append((f"{what}, this step again", names_row))
            elif names_row and what.startswith("the item of step"):
                found.append((f"then {self.next_title(edge)}", True))
            elif names_row:
                found.append((what, names_row))
            elif self.restarts(edge):  # the item is given up and bought again, said as on a use that sends it there directly (#1602)
                found.append((f"{what}, {self.lost_item()} for {self.cost_lines(self.flow.steps[edge.to - 1].action)[0]}", names_row))
            else:
                found.append((f"{what}, then {self.next_title(edge)}", names_row))
        return found

    def next_title(self, edge: Edge) -> str:
        """The action of the step an edge leads to, as its row is titled."""
        there = self.flow.steps[edge.to - 1]  # `edge.to` is a step number (from 1)
        return "no action" if there.action is None else self.title(there.action, there)

    def accepts(self, action: Action, forward: list[Edge], after: ItemCard) -> list[str]:
        """What a random craft accepts as a good result: how many mods the item may end up with, and that the rest is any.

        Only for a step with several outcomes; the count only when the abstraction tracks every mod.
        """
        if not forward or action.label == RESTART or sum(1 for outcome in action.outcomes if outcome.weight > 0) < 2:
            return []
        landing = list(dict.fromkeys(state for edge in forward for state in edge.states))
        lines = []
        if self.reader.tracked:
            mods = sorted({len(state.fractured) + len(state.slots) for state in landing})
            if len(mods) > 1:
                lines.append(f"after it the item holds {', '.join(map(str, mods[:-1]))} or {mods[-1]} mods")  # the result's, not the item it takes (#1597)
        if any(slot.tone == "any" for slot in (*after.prefixes, *after.suffixes)):
            lines.append("other mods: any")
        return lines

    def opening_lines(self, opening: Action, forward: list[Edge]) -> list[str]:
        """What the orbs that open a bought item take and give (#1540, Q11 of #1543): the item bought in step 1, and the item they make, with
        the mods it may come out with when the abstraction tracks every mod."""
        bought = scoured_from(opening)
        name = self.data.base_items[self.plan.target.base_id].name
        took = f"the Normal {name} bought in step 1" if bought is None else f"the {name} bought in step 1 ({bought})"
        landing = list(dict.fromkeys(state for edge in forward for state in edge.states))
        mods = sorted({len(state.fractured) + len(state.slots) for state in landing}) if self.reader.tracked else []
        held = "" if not mods else f" with {mods[0]} random mod{'s' if mods[0] != 1 else ''}" if len(mods) == 1 else f" with {', '.join(map(str, mods[:-1]))} or {mods[-1]} random mods"
        return [took, f"it comes out {paid_opening(opening).value.capitalize()}{held}, once: what it holds decides the next step"]

    def tier_field(self, step: Step, action: Action) -> Field | None:
        """OR-31: one line per wanted family the step can add, with the chance of each tier, mixed over the step's states."""
        if action.label == RESTART:
            return None
        lines = tier_lines(self.ab, self.plan.offer_of(action).offer.action, step.states, step.weights)
        return Field("Tier chances", tuple(Line(self.tier_text(line)) for line in lines)) if lines else None

    @staticmethod
    def tier_text(line: TierLine) -> str:
        """`+# to maximum Life: T1 1.4% (target) · T2 to T10 1.4% each · none 86%` (OR-31, format by the owner on #491).

        Runs of tiers with the same chance are joined ("T2 to T10 1.4% each", two tiers "T2 and T3 1.4% each"); a tier the target accepts is
        never joined with one it does not, and is marked "(target)"; when every tier is the target's, none is marked and the line ends with that.
        A mod of a base with no tiers (a base jewel) has no tier: `(5-7)% increased maximum Life: 3.3% · none 97%` (#963).
        """
        every = all(share.wanted and share.rolled is None for share in line.tiers)

        def percent(chance: float) -> str:
            return "0%" if chance == 0.0 else chance_text(chance)

        if not line.tiered:
            return f"{line.text}: {percent(math.fsum(share.chance for share in line.tiers))} · none {percent(line.none)}"

        runs: list[list] = []  # [first tier, last tier, chance, wanted, the chance at the roll asked]
        for share in line.tiers:
            last = runs[-1] if runs else None
            if last and last[1] + 1 == share.tier and last[3] == share.wanted and last[4] is None and share.rolled is None and math.isclose(last[2], share.chance, rel_tol=1e-9, abs_tol=1e-15):
                last[1] = share.tier
            else:
                runs.append([share.tier, share.tier, share.chance, share.wanted, share.rolled])
        parts = []
        for first, final, chance, wanted, rolled in runs:
            mark = " (target)" if wanted and not every else ""
            if rolled is not None:  # a tier the target takes only at a high enough roll (R06's Attributes T1, #1696): the use that also rolls it
                mark = f" (target only at the roll asked: {percent(rolled)} a use)"
            if final == first:
                parts.append(f"T{first} {percent(chance)}{mark}")
            else:
                joiner = "and" if final == first + 1 else "to"
                parts.append(f"T{first} {joiner} T{final} {percent(chance)} each{mark}")
        parts.append(f"none {percent(line.none)}")
        return f"{line.text}: {' · '.join(parts)}" + (" · every tier is the target" if every else "")

    def branches(self, step: Step, after: ItemCard) -> tuple[Branch, ...]:
        """The card of each branch, under its caption, in place of `after`; only a step with several branches draws them. A step with a list
        "Where the item goes" draws the target's branch and then a card to each row of the list (the items of that row only)."""
        edges = [edge for edge in step.edges if edge.kind != "again"]
        if not edges or step.action is None or step.action.label == RESTART:
            return ()
        if len(edges) == 1 and not any(edge.kind == "again" for edge in step.edges):
            return ()  # every item the step leaves goes on one way: the card after it is all of them, and needs no caption
        # one way on beside "this step again": the card is only the items that go on, so it is captioned as such (checker on #1683)
        rows = self.decisions(step)
        if rows:  # one card to a row of the list "Where the item goes", under its words: a card is the items of one row, never a blend (#1683, #1032)
            found = []
            for edge, (what, _) in zip(edges, self.phrases(step, edges)):
                if edge.kind == "goal":
                    found.append(Branch(f"{what} ({chance_text(edge.chance)})", self.card(list(edge.states)), not self.finishing))
            many = len(rows) > SHOWN_ROWS
            items = self.decision_items(step)
            places = [went[0][0].to if len(went) == 1 else None for _, went, _, _ in rows]
            said = self.decision_said(step)  # the rows in item terms, as the outcomes say them: the mods a row names (#1910)
            cards = self.named_cards([(self.card(states) if states else None, place, states, words) for place, states, words in zip(places, items, said)])
            for at, ((words, went, _, share), states, card) in enumerate(zip(rows, items, cards)):
                if states:  # the rows `decision_field` folds have their cards folded too
                    folded = many and SHOWN_ROWS - 2 <= at < len(rows) - 1
                    found.append(Branch(self.row_words(step, words, went, share), card, folded=folded))
            return tuple(found)
        found = []  # a card to each branch, each under its caption: an uncaptioned card above them was read as one of them (#1683)
        for edge, (what, _) in zip(edges, self.phrases(step, edges)):
            found.append(Branch(f"{what} ({chance_text(edge.chance)})", self.card(list(edge.states)), edge.kind == "goal" and not self.finishing))
        return tuple(found)

    def cost_lines(self, action: Action, uses: float | None = None) -> list[str]:
        if action.label == RESTART and self.wiped():  # the wipe's Orb of Scouring (#1691)
            return priced_lines(self.data, self.plan.offer_of(action), self.supply() if uses is not None else None, uses)
        if action.label == RESTART:
            mark = self.plan.start_price.mark
            return [money(self.plan.start_price.chaos), *([mark] if mark else [])]  # OR-8: a thin market's price carries its mark
        if action.label == DRAW_LABEL:  # the first draw of a bought item (ADR-0064): the listing's price was paid in row 1 and is paid again by every restart
            again = " and again by each restart" if any(step.action is not None and step.action.label == RESTART for step in self.flow.steps) else ""
            if self.plan.start_price.made is not None:  # the item was made in row 1, not bought (#1523)
                return [f"{FREE}: the item was paid in step 1{again}"]
            return [f"{FREE}: the listing's price is paid in step 1{again}"]
        return priced_lines(self.data, self.plan.offer_of(action), self.supply() if uses is not None else None, uses)

    def supply(self) -> dict[str, PriceUse]:
        """The plan's priced resources by name (`price_uses`, made once for the page): the steps say a part bought past its market (#1597).
        Each count is the one the shopping list reads (`_route_player.units_of`): the solved count, else the steps' own (#2004)."""
        found = self.__dict__.get("_supply")
        if found is None:
            from ._route_player import _counts, units_of  # the count a run buys, read as the shopping list reads it (#2004)

            counted = _counts(self)
            found = {use.name: replace(use, uses=units_of(use, counted)) for use in self.price_uses()}
            self._supply = found
        return found

    def price_uses(self) -> tuple[PriceUse, ...]:
        """Each price the policy buys with, its source, supply and marks (#616, OR-7, OR-23), solved once for the page."""
        found = self.__dict__.get("_price_uses")
        if found is None:
            # every good's count, not only those whose market depth could matter: the shopping list says how many of each a craft uses (#2004)
            found = price_uses(self.plan, self.inp.policy, self.inp.risk.mean.value, all_uses=True, chain=self.chain, exact_named=True)  # #2122
            self._price_uses = found
        return found

    def named_uses(self, uses: tuple[PriceUse, ...]) -> tuple[PriceUse, ...]:
        """`uses` with the start item named as every other line of the page names it (#1956): a start priced as a wider item is the item
        its search finds (`start_name`, #937), not the price key of the item the chances are of; the step that buys it says once what the
        wider item changes (`wider_changes`), so its price line says no "taken for a wider item" of its own."""
        key, name = self.plan.start_price.name, self.start_name()
        if not key or not name or name == self.plan_name(key):
            return uses
        return tuple(replace(use, name=name, wider=None) if use.name == key else use for use in uses)

    def plan_name(self, price_name: str | None) -> str | None:
        """A price name as the page shows it: the base by its game name, never its id (#553, #481); words tell it from a base of its name."""
        if price_name == RARE_BEAST:  # what a player holds or buys, not the planner's goods (#1655): any rare beast of his Menagerie
            return f"{RARE_BEAST} (any rare beast you hold in the Menagerie)"
        return None if price_name is None else plain_base_names(self.data, price_name)

    def start_over(self, step: Step) -> tuple[str, float] | None:
        """The title and the cost of a step that starts the item over on the same item (OR-42; the words of #1595, #1600), or None: its
        action wipes the item (it draws no mod and adds none: an Orb of Scouring), and every item it leaves is the start item again, either
        at once (a start whose rarity a wipe keeps: a Normal one, or one whose fractured mods it keeps), or a Normal item every one of
        which goes to one step that takes it back to the start's rarity (an Orb of Transmutation, an Orb of Alchemy): the start's own draw.
        The cost is that of the wipe and of the move. Read once a step."""
        cache = self.__dict__.setdefault("_start_overs", {})
        if step.number not in cache:
            cache[step.number] = self._start_over(step)
        return cache[step.number]

    def _start_over(self, step: Step) -> tuple[str, float] | None:
        action = step.action
        if action is None or action.label in (RESTART, DRAW_LABEL):
            return None
        start, offer = self.plan.target.start_item, self.plan.offer_of(action)
        try:
            adds = offer.offer.action.adds(self.data, start)
        except (NotApplicableError, OutOfScopeError, ValueError):
            return None
        if adds.named != frozenset() or adds.draws or adds.fractures or offer.offer.action.imprint_move() is not None:
            return None
        edges = [edge for edge in step.edges if edge.kind != "again"]
        if not edges or any(edge.to is None for edge in edges):
            return None
        if any(not entry.fractured for entry in start.mods):  # a wipe takes off the start's own mods: what it leaves is not the start again
            return None
        landing = [state for edge in edges for state in edge.states]
        kept = sorted(entry.mod_id for entry in start.mods if entry.fractured)
        if self.reader.tracked and all(
            state.flags.rarity is start.rarity and not state.slots and sorted(entry.mod_id for entry in state.fractured) == kept for state in landing
        ):  # fmt: skip
            return f"{START_OVER}: {offer.label}", offer.cost
        if start.rarity is Rarity.NORMAL or any(state.flags.rarity is not Rarity.NORMAL for state in landing) or len({edge.to for edge in edges}) != 1:
            return None
        there = self.flow.steps[edges[0].to - 1]
        if there.action is None or there.action.label in (RESTART, DRAW_LABEL):
            return None
        onward = [state for edge in there.edges if edge.kind != "again" for state in edge.states]
        if not onward or any(state.flags.rarity is not start.rarity for state in onward) or any(state.flags.rarity is not Rarity.NORMAL for state in there.states):
            return None
        self.__dict__.setdefault("_wipe_onward", {})[step.number] = there
        return f"{START_OVER}: {offer.label}, then {self.title(there.action)}", offer.cost + self.plan.offer_of(there.action).cost

    def wipe_onward(self, step: Step) -> Step | None:
        """The step whose orb is the second of a start over in two orbs (`start_over`: an Orb of Scouring, then the Orb of Transmutation
        of that step), or None: the start over is one orb, or none. The two orbs are one action of a player (#1885: R13's page read
        "Scouring, then Transmutation, then go to step 12 (Orb of Transmutation)" as two Transmutations)."""
        if self.start_over(step) is None:
            return None
        return self.__dict__.get("_wipe_onward", {}).get(step.number)

    def wipe_senders(self, step: Step) -> list[int]:
        """The rows of the starts over in two orbs whose second orb is `step`'s, when every step that sends an item to `step` is one of
        them (its items are all just scoured: its orb is used once, as the start over's second orb); else empty (#1885)."""
        senders = [other for other in self.flow.steps if other is not step and any(edge.to == step.number for edge in other.edges)]
        if not senders or any(self.wipe_onward(other) is not step for other in senders):
            return []
        return [other.number + 1 for other in senders]

    def title(self, action: Action, step: Step | None = None) -> str:
        over = self.start_over(step) if step is not None else None
        if over is not None:
            return over[0]
        if action.label == RESTART:
            if self.wiped():
                return f"{START_OVER}: {WIPE_WORDS}"
            if self.first is not None:
                return "Restart: make the start item at the vendor again"
            if self.plan.start_price.made is not None:
                return f"Restart: make the start item again with an {self.plan.start_price.made.orb}"
            name = self.start_name()
            said = f"Restart: buy {name} again" if name else "Restart: buy the start item again"
            return said + self.no_wipe_words()
        if action.label == DRAW_LABEL:  # the first draw of a bought item (ADR-0064): the player reads what the listing came with, he uses nothing
            made = self.plan.start_price.made is not None
            if step is not None and self.draw_one_way(step) is not None:
                return MADE_NO_CHECK_TITLE if made else NO_CHECK_TITLE
            return MADE_DRAW_TITLE if made else DRAW_TITLE
        offer = self.plan.offer_of(action).offer
        action = offer.action
        adds = action.adds(self.data, self.plan.target.start_item)
        if adds.crafted and adds.named and len(adds.named) == 1:  # a bench craft: named by the mod it adds
            return f"Benchcraft: {self._mod(next(iter(adds.named)))}"
        if action.reads(self.data).needs_crafted:  # Remove Crafted Mods
            return f"Benchcraft: {offer.label}"
        move = action.imprint_move()
        if move is not None:
            return self.imprint_title(offer.label, move)
        return fossil_name(offer.label)  # a fossil set by its fossils' game names (#1514)

    def no_wipe_words(self) -> str:
        """Why a restart buys the start item where a player would wipe it (OR-42, #1983): the run's methods leave out the Orb of Scouring,
        so the plan could not wipe; "" where the run could use it (the restart is then the cheaper of the two, as the planner chose)."""
        if self.inp.label != PLANNER_LABEL:
            return ""
        scouring = kind_title("scouring-orb")  # the kind of `actions.scour`
        left_out = any(limit.kind == KINDS_NOT_NAMED and scouring in limit.labels for limit in self.plan.limits)
        return " (this plan was made without the Orb of Scouring, which would wipe the item instead)" if left_out else ""

    def _one_imprint_held(self) -> bool:
        """Whether the plan's imprints hold one at most (a new imprint replaces the one held, ADR-0060)."""
        moves = [priced.offer.action.imprint_move() for priced in self.plan.offers]
        return {move.held for move in moves if move is not None and not move.restore} == {1}

    def imprint_title(self, label: str, move) -> str:
        """An imprint step in a player's words (#1655): where an item holds one imprint at most, no slot number ("replacing imprint 1",
        "Restore imprint 1" are the planner's index): the imprint is the one the item holds, said by the steps that make it."""
        moves = [priced.offer.action.imprint_move() for priced in self.plan.offers]
        if {move.held for move in moves if move is not None and not move.restore} != {1}:
            return label  # several imprints held: the number tells them apart (in the order the item keeps them)
        made = sorted({step.number + 1 for step in self.flow.steps if step.action is not None and step.action.label not in (RESTART, DRAW_LABEL)
                       and (other := self.plan.offer_of(step.action).offer.action.imprint_move()) is not None and not other.restore})  # fmt: skip
        # one imprint held: a later imprint replaces it, so a restore goes back to the one last made, at one of the steps that make one
        # (crafter on R17: "made at steps 4, 9 and 10" read as three imprints)
        where = (f"{IMPRINT_MADE}step {made[0]})" if len(made) == 1 else f"{IMPRINT_LAST}{', '.join(map(str, made[:-1]))} or {made[-1]})") if made else ""
        if move.restore:
            return f"Restore the item to its imprint{where}"
        return re.sub(r", replacing imprint \d+$", IMPRINT_REPLACING, label)

    def trade_field(self) -> Field | None:
        if self.buy is None or self.first is not None or self.plan.start_price.made is not None:  # the buy spec describes the bought start item, not a recipe-made one
            return None
        lines = [Line("Search on the trade site", self.buy.url)]
        lines += [Line(f"not in the link: {mod}") for mod in self.buy.unresolved]
        return Field("Trade", tuple(lines))

    # -- the rows ------------------------------------------------------------------------------------------------

    def start_accepts(self) -> list[str]:
        """What the buy takes: the buy spec's filter, else the start item as the target file gives it."""
        if self.buy is not None:
            return list(self.buy.accepts)
        card = card_of_item(self.data, self.plan.target.start_item)
        lines = list(card.properties)
        for slot in (*card.prefixes, *card.suffixes):
            if slot.tone in ("mod", "crafted", "wanted"):
                lines.append(f"fractured: {slot.text}" if "fractured" in slot.marks else slot.text)
        return lines

    def opening(self) -> Action | None:
        """The action (the offer's own, not the policy's) that opens the bought listing at the start, when the price is of an item the player
        makes the start's rarity himself: a Normal base and its orb (#1522), or an item of another rarity scoured first (#1537); else None."""
        found = self.__dict__.get("_opening", False)
        if found is False:
            at = next((step for step in self.flow.steps if self.plan.start in step.states), None) if self.plan.start.flags.unopened else None
            first = None if at is None else at.action
            priced = None if first is None else next((p for p in self.plan.offers if p.label == first.label), None)
            action = None if priced is None else priced.offer.action
            found = action if action is not None and paid_opening(action) is not None else None
            self._opening = found
        return found

    def start_card(self) -> ItemCard:
        """The bought start item: its known mods by tier, the rest of a rare unknown ("any mod or empty").

        When the price is of an item the next step's orbs make the start's rarity (`opening`), the card is that item as bought, never the
        item the orbs make (#1540): a Normal base with no mod, or an item of the rarity bought ("any rarity but unique") whose mods are any."""
        item = self.plan.target.start_item
        opening = self.opening()
        if opening is not None:
            bought = scoured_from(opening)
            if bought is None:  # a Normal base: no mod at all
                return card_of_item(self.data, replace(item, rarity=Rarity.NORMAL, mods=()), tiers=True, rolled=False, filler=EMPTY)
            held = Rarity.MAGIC if bought.lower() == "magic" else Rarity.RARE  # "any rarity" draws the slots of a rare, the most it may hold
            card = card_of_item(self.data, replace(item, rarity=held, mods=()), tiers=True, rolled=False, filler=ANY_OR_EMPTY)
            rarity = "Any rarity but unique" if bought == "any rarity" else bought.capitalize()
            return replace(card, properties=(rarity, *card.properties[1:]))
        filler = ANY_OR_EMPTY if item.rarity is Rarity.RARE or self.plan.start.flags.unopened else EMPTY  # a bought item holds mods the target does not name (OR-17, ADR-0064)
        return card_of_item(self.data, item, tiers=True, rolled=False, filler=filler)

    def essence_note(self, action: Action, step: Step) -> str | None:
        """For an essence of level 5 or more used on a rare: it reforges it, keeping a fractured mod only where the item holds one (R09, R20
        hold none: #1442, #1514)."""
        rare = [state for state in step.states if state.flags.rarity is Rarity.RARE]
        if not rare:
            return None
        label = self.plan.offer_of(action).label
        if not any(essence.name == label and essence.level >= 5 for essence in self.data.essences.values()):
            return None
        held = [bool(state.fractured) for state in rare]
        if all(held):
            said = "reforges a rare item and keeps only the fractured mod: no Scouring first, the item stays rare"
        elif any(held):
            said = "reforges a rare item and keeps only a fractured mod, where the item has one: no Scouring first, the item stays rare"
        else:
            said = "reforges a rare item with new mods, the essence's mod among them: no Scouring first, the item stays rare"
        if len(rare) < len(step.states):  # the step also takes the bought normal item (R04, R06): the essence makes it rare (crafter, #1442)
            said += "; on a normal item it makes it rare, with the essence's mod among its new mods"
        return said

    def craft_again_note(self, action: Action, step: Step) -> str | None:
        """For a bench craft an item comes to more than once in a run: it is paid again each time (R24's suffix lock of 2 Divine, ≈3.1
        times, #1442). A bench craft is refused on an item that already holds its mod, so an item that comes back has lost it."""
        offer = self.plan.offer_of(action).offer
        adds = offer.action.adds(self.data, self.plan.target.start_item)
        if not (adds.crafted and adds.named) or step.uses is None or not step.reached or not math.isfinite(step.uses):
            return None
        times = step.uses / step.reached
        if times < 1.05:
            return None
        said = (  # an item that comes here never held the craft or had it taken off: the crafter read "gone" of items that never held it (#1645)
            "the bench refuses an item that already holds this mod, so every item that comes here lacks it: one that never held it, or one "
            "a step took it off; the craft is paid each time it comes, and the step cost counts every one"
        )
        made = [line for kind in added_crafts(self, step, unasked=False) if (line := again(self, step, kind))]  # by the step that took it off (#1632)
        return said + (f"; {made[0]}" if made else "")

    REROLL_KINDS = frozenset({"chaos-orb", "veiled-chaos-orb", "eldritch-chaos-orb", "scouring-orb", *HARVEST_REFORGES})  # the rerolls a side lock is read under (#1743)
    REMOVE_KINDS = frozenset({"scouring-orb"})  # of those, the ones that remove the other side's mods and add none (#1949)

    def _kind(self, action: Action) -> str:
        """The catalog kind of a step's action ("chaos-orb", "bench-craft", "unveil"), "" where the plan offers none by its label."""
        try:
            return getattr(self.plan.offer_of(action).offer, "kind", "") or ""
        except StopIteration:
            return ""

    def _lock_texts(self, states) -> list[str]:
        """The side locks ("Suffixes Cannot Be Changed") the crafted slots of `states` hold, by their game text."""
        found = []
        for state in states:
            for slot in state.slots:
                mod = self.data.mods.get(slot.kind) if slot.crafted and slot.kind else None
                if mod is not None and "Cannot Be Changed" in (mod.text or ""):
                    found.append(mod_text(mod))
        return list(dict.fromkeys(found))

    def lock_reroll_note(self, action: Action, step: Step) -> str | None:
        """At a reroll used on items under a side lock (#1743, rule 1): the lock is a mod of the other side, so the reroll keeps the locked side
        and takes the lock off; the cards after the step draw it gone, and this says why (readers on R04, R24; the rule checked in #1724)."""
        if self._kind(action) not in self.REROLL_KINDS:
            return None
        locks = self._lock_texts(step.states)
        if not locks:
            return None
        if self._kind(action) in self.REMOVE_KINDS:  # a removal rerolls nothing and fills no slot: the note of a reroll misread it (#1949: R20's
            # Orb of Scouring carried the Harvest reforge's words, and "crafted again before the next use" where its next step is an Exalted Orb)
            return (
                f"{' and '.join(locks)} is itself a mod of the other side (Suffixes Cannot Be Changed is a prefix, Prefixes Cannot Be Changed a "
                "suffix): this orb keeps every mod of the locked side, crafted ones too, and removes every mod of the other side but a fractured "
                "one, the lock among them, so after it the lock is gone (the wiki's metamod table and Craft of Exile's emulator agree)"
            )
        return (
            f"{' and '.join(locks)} is itself a mod of the other side (Suffixes Cannot Be Changed is a prefix, Prefixes Cannot Be Changed a "
            "suffix): this reroll keeps every mod of the locked side, crafted ones too, may fill an open slot there, and rerolls the other "
            "side, the lock among them, so after each use the lock is gone and is crafted again before the next use (the wiki's metamod "
            "table and Craft of Exile's emulator agree)"
        )

    def lock_rule_steps(self) -> list[int]:
        """The rows whose reroll is used under a side lock (`lock_reroll_note`): the "Rules taken on trust" list names them (#1743)."""
        return [step.number + 1 for step in self.flow.steps if step.action is not None and self.lock_reroll_note(step.action, step)]

    def _unveiled_leaves(self) -> list[int]:
        return [
            i for i, leaf in enumerate(self.ab.goal.leaves)
            if leaf.mod_ids and all(mod_id in self.data.mods and self.data.mods[mod_id].domain == UNVEILED_DOMAIN for mod_id in leaf.mod_ids)
        ]  # fmt: skip

    def unveiled_note(self, action: Action, step: Step) -> str | None:
        """At a step whose results hold a wanted mod that exists only unveiled (#1743, rule 2; R24's Movement Speed / Onslaught): only the
        Unveil gives it; at another step the items that hold it already had it from the Unveil."""
        leaves = self._unveiled_leaves()
        if not leaves:
            return None
        landing = [state for edge in step.edges for state in edge.states]
        held = [i for i in leaves if any(state.status[i] is Status.PASSING for state in landing)]
        if not held:
            return None
        if self._kind(action) == "unveil":
            names = " and ".join(self.leaf_text(i) for i in held)
            return (
                f"{names} exists only as an unveiled mod: no orb, essence or beast adds it, only this Unveil does; the ordinary mod of the same "
                "family that an Exalted or a Veiled Chaos Orb rolls takes the same place and blocks it (the game data)"
            )
        # where the items that hold it got it, as the plan has it (#2210): from an Unveil step of the plan, from the item the route starts from,
        # or both; a plan with neither says nothing (R03's research plan read "from the Unveil" with no Unveil step: the item was given holding it)
        unveils = [other.number + 1 for other in self.flow.steps if other.action is not None and self._kind(other.action) == "unveil"]
        held = [i for i in held if unveils or self.plan.start.status[i] is Status.PASSING]
        if not held or all(state.status[i] is Status.PASSING for state in (*step.states, *landing) for i in held):
            return None  # every item comes here holding it and leaves holding it: on this plan the step neither adds nor removes it
        names = " and ".join(self.leaf_text(i) for i in held)
        started = all(self.plan.start.status[i] is Status.PASSING for i in held)  # the start item holds every one named (checker: not one of two)
        source = " or ".join(part for part in (f"the Unveil (step {unveils[0]})" if unveils else "", "the item the route starts from" if started else "") if part)
        if not unveils:
            return f"an item here that holds {names} already had it from {source}: no step of this plan adds it"
        return f"an item here that holds {names} already had it from {source}: this step never adds it, only the Unveil does"

    def bench_not_matron_note(self, action: Action, step: Step) -> str | None:
        """At a bench craft of a metamod the Wild Bristle Matron could add (#1743, rule 3): why the plan pays the bench here."""
        if self._kind(action) != "bench-craft":
            return None
        bench = self.plan.offer_of(action)
        adds = bench.offer.action.adds(self.data, self.plan.target.start_item)
        matron = next((offer for offer in self.plan.offers if getattr(offer.offer, "kind", "") == "wild-bristle-matron"), None)
        if matron is None:
            return None
        metamods = set(matron.offer.action.reads(self.data).families or ())  # the families the Matron adds from, by its own declaration
        named = [self.data.mods[mod_id] for mod_id in (adds.named or ()) if mod_id in self.data.mods]
        if not named or not all(set(mod.families) & metamods for mod in named):
            return None
        if matron.cost >= bench.cost:
            why = f"it costs more than this craft ({money(bench.cost)})"
        else:
            why = "on the items of this step it may add another metamod that has room"
        return (
            f"not the Wild Bristle Matron ({money(matron.cost)}): it adds one metamod at random among those the item has room for, each "
            f"equally often, and {why}; the plan pays the bench for the sure craft"
        )

    def sure_draw_note(self, action: Action, step: Step, goal: list[str] | tuple[str, ...] = ()) -> str | None:
        """For a craft that draws its result at random but is sure on every item of the step (the Wild Bristle Matron on a suffix-full item,
        whose one metamod with room is Suffixes Cannot Be Changed): the craft's rule of choice (`Action.sure_reason`), the one result, and the
        steps the item comes back from (#1518, crafter on R04, R14, R20, R24)."""
        if not self.sure(action):
            return None
        reason = self.plan.offer_of(action).offer.action.sure_reason(self.data)
        if reason is None:
            return None
        made = [line for line in goal if line.endswith("· crafted")]
        which = f" ({', '.join(made)})" if made else ""
        said = f"{reason}; on every item this step is used on only one has room{which}, so it cannot miss here"
        sources = sorted({other.number + 1 for other in self.flow.steps for edge in other.edges if edge.to == step.number and other.number != step.number})
        if step.uses is not None and step.reached and math.isfinite(step.uses) and step.uses / step.reached >= 1.05 and sources:
            names = ", ".join(f"step {row} ({self.title_of(row)})" for row in sources)
            said += f"; the item comes here again each time {names} sends it"
        return said

    def notes(self, action: Action, step: Step, restart: bool, goal: list[str] | tuple[str, ...] = ()) -> list[str]:
        """The Note lines of a row: the essence's, a random craft that is sure here, a bench craft's paid again on each return, and, when the
        visits could not be solved, that this row's chances are a plain mean."""
        found = []
        opening = None if restart else next((p.offer.action for p in self.plan.offers if p.label == action.label and p.offer.action.opens_listing), None)
        if opening is not None and (bought := scoured_from(opening)):  # the price buys an item of another rarity or of any: which orbs a player skips (#1537)
            orb = opening.label(self.data).split(" on the bought item (")[0].removeprefix("Orb of Scouring and ")
            rarity = self.plan.target.start_item.rarity.value.capitalize()
            found.append(
                f"the price is of {'an item of any rarity' if bought == 'any rarity' else f'a {bought} item'}: the Orb of Scouring and the {orb} are the most it takes; a Normal one needs only the {orb}"
                + (f", a {rarity} one neither" if bought == "any rarity" else "")
            )
        if not restart and (draw := self.sure_draw_note(action, step, goal)):
            found.append(draw)
        if not restart and (essence := self.essence_note(action, step)):
            found.append(essence)
        if not restart and (again := self.craft_again_note(action, step)):
            found.append(again)
        if not restart:  # the facts a reader doubts that the game rules settle (#1743, checked in #1724)
            found += [line for line in (self.lock_reroll_note(action, step), self.unveiled_note(action, step), self.bench_not_matron_note(action, step)) if line]
        if not restart and not self.finishing and step is self.last_goal_step() and (left := self.open_note()):
            found.append(left)
        if not self.flow.measured and len(step.states) > 1:
            found.append(
                f"the chances of this step are the plain mean of its {len(step.states):,} states: how often a run visits each could not be solved"
            )
        return found

    def last_goal_step(self) -> Step | None:
        """The last step of the route that can end in the target: the one row the open-slot note goes on."""
        return next((step for step in reversed(self.flow.steps) if any(edge.kind == "goal" for edge in step.edges)), None)

    def asks_craft(self) -> bool:
        """Whether the target asks a mod only a bench craft gives (then the plan pays a bench craft and the finished item's slots are its)."""
        target = getattr(self.plan, "asked_target", self.plan.target)

        def leaves(nodes):
            for node in nodes:
                yield from leaves(node.of) if isinstance(node, KOfN) else (node,)

        return any(self.data.mods[mod_id].domain == "crafted" for leaf in leaves(target.requirements) for mod_id in leaf.mod_ids if mod_id in self.data.mods)

    def open_note(self) -> str:
        """The note of the last step when the finished item may keep an open prefix or suffix: a bench craft may fill it, at the player's
        choice; the target asks none, so the plan neither pays for one nor needs it (a guide's "bench-craft an open modifier", R05 and R06:
        the target asks no craft until the owner names one, #1298 point 3). "" when every finished item has its sides full."""
        if "_open_note" not in self.__dict__ and self.asks_craft():  # a target that asks a bench craft: the plan pays for it (checker)
            self.__dict__["_open_note"] = ""
        if "_open_note" not in self.__dict__:
            card = self.card(self.goal_states())
            open_ = any(slot.text in (ANY_OR_EMPTY.text, EMPTY.text) for slot in (*card.prefixes, *card.suffixes))
            self.__dict__["_open_note"] = OPEN_NOTE if open_ else ""
        return self.__dict__["_open_note"]

    def vendor_row(self, step: FirstStep, final: bool) -> StepRow:
        """Row 1 of a plan that starts from a vendor recipe: what is handed over, the recipes, the price; the item card is what comes back."""
        hand = tuple(
            Line(f"{good.what if good.role == ROLE_GEMS else f'{good.count} × {good.what}'} {money(good.chaos)}") for good in step.hand
        )
        many = len(step.rounds) > 1
        recipes = tuple(
            Line(f"{f'{each.number}. ' if many else ''}{each.hand} → {each.gives} · T{each.tier}") for each in step.rounds
        )
        fields = _fields(
            Field("Hand the vendor", hand),
            Field("Recipes, each takes the item the one before made" if many else "Recipe", recipes),
            _plain("Cost per use", money(step.price)),
            _plain("Note", step.roll_note) if step.roll_note else None,
        )
        return replace(StepRow(1, step.title, fields, self.start_card(), self.anchor(1), final, step.price), caption="The item the vendor gives back", short=f"{step.title} ({money(step.price)}).")

    def made_row(self, final: bool) -> StepRow:
        """Row 1 of a plan whose start item has no market line and is made by its recipe (#1523): an Awakener's Orb on two single-influence
        Rare helmets holding an influenced mod, each good with its own price; the item card is the Rare the orb gives, whose mods the next row draws."""
        price = self.plan.start_price
        made = price.made
        assert made is not None
        buy = tuple(Line(f"{count} × {self.plan_name(name)} {money(chaos)}") for name, count, chaos, _ in made.goods)
        use = Line(
            f"{made.orb} on the first helmet with the second as the item it destroys: the first keeps its base and item level and becomes a Rare "
            "item with both influences; it keeps one influenced mod of each helmet (one at random where a helmet holds several) and every other "
            "mod is rolled anew"
        )
        note = _plain(
            "Note",
            "the plan reads the new item's mods as those of a bought Rare (an Orb of Alchemy's roll), without the two kept influenced mods",
        )
        fields = _fields(Field("Buy", buy), Field("Use", (use,)), _plain("Cost per use", money(price.chaos)), note)
        target = self.plan.target
        influences = "/".join(canonical_influences(each.value for each in target.influences))
        title = f"Make a {influences} {self.data.base_items[target.base_id].name}, item level {target.item_level}, with an {made.orb}"
        return replace(StepRow(1, title, fields, self.start_card(), self.anchor(1), final, price.chaos), caption="The item you start from", short=f"{title} ({money(price.chaos)}).")

    def buy_row(self, final: bool) -> StepRow:
        if self.first is not None:
            return self.vendor_row(self.first, final)
        if self.plan.start_price.made is not None:
            return self.made_row(final)
        price = self.plan.start_price
        if price.given:  # OR-6: the player already holds it; nothing is bought, so there is no trade field and no price
            fields = _fields(_plain("Start item", *self.start_accepts()), _plain("Cost per use", GIVEN_SOURCE))
            row = StepRow(1, "Start item (given)", fields, self.start_card(), self.anchor(1), final, price.chaos)
            return replace(row, player=fields, caption="The item you start from", short="Start from the item you hold (given, not bought).")
        cost = [money(price.chaos)]
        if price.mark:  # OR-8: a thin market's price never stands unmarked
            cost.append(price.mark)
        if price.taken_for:
            cost.append(price.taken_for)
            cost.append(self.wider_advice())
            if self.buy is not None and self.buy.spec is not None:  # one line: what the item the link finds changes against the plan's (#1956)
                # where the price is of the link's items, no "worked out on" line names the plan's item: this line does (#1956, crafter on R14)
                planned = None if "wider item" in price.taken_for else self.plan_name(price.name)
                cost.append(wider_changes(self.data, self.plan.target.start_item, self.buy.spec, planned, self.wanted_mod_ids()))
        accepts, name = self.start_accepts(), self.start_name()
        reforge = reforged_start(self.data, self.plan)
        if reforge is not None:  # the first step reforges a Rare one alike: buy either (#1673)
            accepts, name = either_rarity(accepts, name, reforge)
        fields = _fields(
            _plain("Accepts", *accepts),
            self.trade_field(),
            _plain("Cost per use", *cost),
        )
        title = f"Buy {name}" if price.name else "Start item"
        row = StepRow(1, title, fields, self.start_card(), self.anchor(1), final, price.chaos)
        return self.player_buy(row)

    def player_buy(self, row: StepRow) -> StepRow:
        """Row 1 as a player reads it (#1709): what to buy, the trade link with what it filters and what to check by eye, the price."""
        old = {field.label: field for field in row.fields}
        trade = old.get("Trade")
        if trade is not None:
            missing = [line.text.removeprefix("not in the link: ") for line in trade.lines if line.text.startswith("not in the link: ")]
            lines = [line for line in trade.lines if not line.text.startswith("not in the link: ")]
            if missing:
                lines.append(Line(f"The link does not filter {', '.join(missing)}: check it by eye on each listing."))
            else:
                lines.append(Line("The link asks for all of the above; buy the cheapest listing."))
            trade = replace(trade, lines=tuple(lines))
        cost = old.get("Cost per use")
        price = replace(cost, label="Price") if cost is not None else None
        taken = self.plan.start_price.taken_for or ""
        if price is not None and taken and "wider item" not in taken:  # the link is the search the price is of: no "other item" to buy (#1709 rule 12, #1616)
            price = replace(price, lines=tuple(line for line in price.lines if line.text != taken and not line.text.startswith("what to do: ")))
            price = replace(price, lines=(*price.lines, Line("the price is of the items this link finds")))
        if price is not None:  # where the start price comes from, by its own record, and its date (#891, #1046; 10 of 11 unseen pages had none)
            price = replace(price, lines=(*price.lines, Line(f"where this price comes from: {self.start_price_source()}")))
        player = _fields(replace(old["Accepts"], label="Buy") if "Accepts" in old else old.get("Start item"), trade, price)
        short = f"{row.title} ({money(row.cost)})." if row.cost else f"{row.title}."
        caption = "The item you buy" + (" (its other mods do not matter: the next step rerolls them)" if self._next_rerolls() else "")
        if self.plan.start_price.searched is not None and self.buy is not None and self.buy.spec is not None:
            # the card is the plan's item, the link finds a wider one: the card says so (#2102: R12's card read "item level 84" under a buy of 75 or more)
            caption = "The item the plan is worked out on (the link finds a wider one: what that changes is under Price)"
            if self._next_rerolls():
                caption += "; its other mods do not matter: the next step rerolls them"
        return replace(row, player=player, caption=caption, short=short, price=money(row.cost) if row.cost else "")

    def start_price_source(self) -> str:
        """Where the bought start item's price comes from, in a player's words, by the price's own record (#891, #1046): the row of the
        price file it was read from with its source and date, or the price given to the run by hand, which no listing backs. A record
        that names no date says so, so a player knows to check the trade site."""
        price = self.plan.start_price
        use = self.supply().get(price.name) if price.name else None
        if price.source == COMMAND_LINE_SOURCE:  # the run's own number, whatever row the price file holds (checker)
            words = "a price set by hand for this run, read from no trade listing (a stand-in)"
        elif use is not None:
            words = use.source
            reasons = [mark.reason for mark in use.marks if not mark.reason.startswith("where this price comes from")]  # said once (#891)
            if reasons:
                words += "; " + "; ".join(reasons)
        else:
            words = price.source
        words = plain_base_names(self.data, _player_source(words))  # a base by its game name, never its id (#553, #2260: R09's "[BootsAtlas1]")
        if not _DATE.search(words):
            words += "; no date recorded: check the trade site before you buy"
        return words

    def _next_rerolls(self) -> bool:
        return bool(self.flow.steps) and self.rerolls(self.flow.steps[0])

    def start_name(self) -> str | None:
        """The bought start item in words: its price name, or, when the price is of a wider item, that item as searched (#937)."""
        price = self.plan.start_price
        if price.searched is not None and self.buy is not None and self.buy.item:
            return self.buy.item
        return self.plan_name(price.name)

    def any_base(self) -> tuple[str, str] | None:
        """(the planned base's name, "any <kind> base") when the start price's search takes any base of the kind, else None (#937)."""
        if self.plan.start_price.searched is None or self.buy is None or self.first is not None:
            return None
        spec = self.buy_spec_words()
        return None if spec is None else (self.data.base_items[self.plan.target.base_id].name, spec)

    def buy_spec_words(self) -> str | None:
        """"Ring, any base" when the buy step's first line names no base type ("Rare, any ring base"), else None."""
        return any_base_words(self.buy)

    def wider_advice(self) -> str:
        """One line a player acts on when the start is priced as a wider item: what to buy, and what the exact item costs (#483, #937)."""
        entry = self.plan.prices.prices.get(self.plan.start_price.name or "")
        p = None if entry is None else entry.provenance
        if p is None or p.exact_listings is None:
            exact = "the exact item's own listings were not read"
        elif p.exact_listings == 0 or p.exact_price is None:
            exact = f"the exact item had {'no' if p.exact_listings == 0 else p.exact_listings} listing{'' if p.exact_listings == 1 else 's'} on {p.date}"
        else:
            listings = f"{p.exact_listings} listing{'' if p.exact_listings == 1 else 's'}"
            exact = f"the exact item had {listings} on {p.date}, at {money(p.exact_price)}{'' if p.exact_listings == 1 else ' on average'}"
        planned = self.plan_name(self.plan.start_price.name) or "the item of the target file"
        return f"what to do: buy the cheapest item the trade link shows; the plan is worked out on {planned}, and {exact}, so a player buys the wider item"

    def step_row(self, step: Step) -> StepRow:
        ask()  # the report's memory net (#1381)
        number = step.number + 1
        action = step.action
        if action is None:
            fields = _fields(_plain("Why", step.reason or "no action is available here"))
            return StepRow(number, "No action", fields, card_of_states(self.ab, step.states, self.reader), self.anchor(number))
        restart = action.label == RESTART
        sure = self.sure(action) and not restart
        removing = [edge for edge in step.edges if sure and self.removes(edge)]  # a sure use's removal is no failure: it is what it is used for
        moving = [edge for edge in step.edges if edge.kind in ("forward", "goal") or edge in removing]
        shown = [edge for edge in step.edges if edge.kind != "failure" or edge in removing]
        failing = [edge for edge in step.edges if edge.kind == "failure" and edge not in removing]
        goal = self.gains(step, moving)
        if not goal and any(edge.kind == "goal" for edge in moving):
            goal = ["the target"]
        one_way = action.label == DRAW_LABEL and len(shown) == 1 and not failing and shown[0].kind not in ("goal", "again")
        if one_way:
            goal = []  # a listing that goes on the same way whatever it came with aims at no mod: the Goal would read as what to look for (#1442)
        never = step.never_finishes
        step_cost = step.step_cost
        leave = math.fsum(edge.chance for edge in step.edges if edge.to != step.number)  # the chance a use takes the item out of the step
        uses = [NEVER_FINISHES] if never else [] if step.uses is None else [self.uses_text(step.uses, step.reached, sure or restart, leave)]
        if uses and not never and step.reached is not None and step.reached < REACHED_ALL and RUNS_COME not in uses[0]:
            uses[0] += f" (reached in {chance_text(step.reached)} of runs)"
        chances = [] if restart else self.chance_lines(step, action, shown, number + 1, sure)
        if restart:
            after = self.start_card()
        else:
            landing = [state for edge in (moving or step.edges) for state in edge.states]
            after = self.card(list(dict.fromkeys(landing)))
        opening = self.opening()
        opens = opening is not None and self.plan.start in step.states
        if opens:  # the orbs a player uses once on the item he bought: they make it the start's rarity, never a mod he rerolls toward (#1540)
            goal = [f"a {paid_opening(opening).value} item"]
            if any(edge.kind == "goal" for edge in step.edges):  # the one use may also land every wanted mod: the chance says how often (crafter on R08)
                goal.append("rarely the target at once: its chance is under Chance per use")
        fields = _fields(
            self.reached_from(number),
            _plain("Goal", *goal),
            None if restart else _plain("Why", *purpose_lines(self, step)),
            _plain("Used on", *self.opening_lines(opening, moving)) if opens else _plain("Accepts", *self.accepts(action, moving, after)),
            _plain("Pick from the offer", *self.pick_lines(step)),
            self.trade_field() if restart else None,
            Field((NEXT if len(chances) == 1 else SURE_NEXT) if sure else NEXT if one_way else "Chance per use", tuple(chances)) if chances else None,
            None if restart else self.decision_field(step),
            None if one_way else self.tier_field(step, action),  # a listing that goes on the same way: its odds change no choice (crafter, #1442)
            _plain("Cost per use", *self.cost_lines(action, step.uses)),
            _plain("Uses on average", *uses),
            _plain("Step cost", FREE if self.free(action) else money(step_cost)) if step_cost is not None else None,
            Field(NEXT, tuple(self.restart_lines(step, failing))) if failing and restart else None,
            Field("On failure", tuple(self.failure_lines(step, failing)), "warn") if failing and not restart else None,
            _plain("Note", *self.notes(action, step, restart, goal)),
        )
        final = any(edge.kind == "goal" for edge in step.edges) and not self.finishing  # with finish steps, the last of them makes the target
        if step.edges and all(edge.kind == "goal" for edge in step.edges) and not self.finishing:
            after = self.finished_or(after)  # the finished item drawn from the target where the joined card hides a wanted mod (rule H6)
        branches = self.branches(step, after)
        row = StepRow(number, self.title(action, step), fields, after, self.anchor(number), final, step_cost, branches, step.uses, not branches)
        outcomes = self.outcomes(step)
        player = self.player_fields(step, row, outcomes)
        price = "" if restart else self.price_word(action)
        row = replace(row, outcomes=outcomes, player=player, caption=self.after_caption(step, row), price=price)
        if not outcomes:
            row = replace(row, kinds=self.imprint_kinds(step, row.caption))
        row = replace(row, short=self.short_line(row, outcomes, price, sure))
        return self.wipe_words(step, row, price, sure)

    def wipe_words(self, step: Step, row: StepRow, price: str, sure: bool) -> StepRow:
        """A start over in two orbs said as one action (#1885): its row gives the price of both orbs and sends the player to the second
        orb's row to read what that orb made, never to use it again; that row says its orb is the start over's second, used there."""
        there = self.wipe_onward(step)
        if there is not None:
            over = self.start_over(step)
            both = f"{money(over[1])} for both"
            orb = self.title(there.action)
            pure = bool(self.wipe_senders(there))  # False: the second orb's row is also reached from elsewhere, and used there (checker)
            seconds = self._second_orbs(step, there, pure)
            second = self.does_lines(there)
            orb_cost = money(self.plan.offer_of(there.action).cost)
            # what the start over costs in a whole craft with its second orbs (#1912: the step cost is of its own orb; R13 read "≈ 387 c for
            # the step" and "0.357 c for both" with the ≈ 11.7 c of Transmutations under step 12 alone)
            whole = None if row.cost is None or seconds is None else f"; {money(row.cost + seconds)} for the step with both orbs"
            if pure:  # the second orb's row has no cost of its own (#1961): its orbs are in this step's one figure with both orbs
                counted = f"The {orb}, {orb_cost} a use, is in this step: both orbs {money(over[1])} a start over{whole or ''}"
                then = f"then the {orb}, once; what it made is read under step {there.number + 1}"
            else:  # the orb's row is a step of its own, reached from elsewhere too: the player goes there to use it once (#1912 point 3)
                counted = f"The {orb} of step {there.number + 1}, {orb_cost} a use, is counted under that step; both orbs {money(over[1])} a start over{whole or ''}"
                then = f"then go to step {there.number + 1} and use its {orb} once"
            fields = []
            for field in row.player or ():
                if field.label == THEN:
                    field = replace(field, lines=tuple(replace(line, text=then) for line in field.lines[:1]))
                elif field.label == DOES and second:
                    field = replace(field, lines=(*field.lines, Line(f"Then the {orb}: {second[0][0].lower()}{second[0][1:]}")))
                elif field.label == COST:
                    lines = field.lines
                    if pure and whole is not None and lines:  # one figure for the step, the one with both orbs (crafter on #1961)
                        lines = (replace(lines[0], text=lines[0].text.replace(f"; {money(row.cost)} for the step", "")), *lines[1:])
                    field = replace(field, lines=(*lines, Line(counted)))
                fields.append(field)
            player = tuple(fields)
            kind = None if seconds is None else (spend_kind(self.title(there.action, there)), seconds)
            if not pure:
                short = f"{row.title} ({both}): the {self.plan.offer_of(step.action).label} here, then go to step {there.number + 1} and use its {orb} once."
                return replace(row, player=player or row.player, price=both, short=short, second=kind)
            short = f"{row.title} ({both}): both orbs here, one of each. Then go to step {there.number + 1}, which says what to do with what the {orb} made."
            caption = f"After the {self.plan.offer_of(step.action).label}, before the {orb} → step {there.number + 1}"
            return replace(row, player=player or row.player, price=both, short=short, caption=caption, second=kind)
        senders = self.wipe_senders(step)
        if senders and step.action is not None:
            title = f"{row.title}{SECOND_ORB}{_steps_list(senders)}"
            said = f" ({price}{'' if sure else ' a use'})" if price else ""
            head = f"{row.title}{said}"
            rest = row.short[len(head):] if row.short.startswith(head) else f". {row.short}"
            # the row is no action of its own: the orb was used in the start over, so the row reads what it made, with no price and no
            # count of uses, which read as a step he performs (#1961: R13 read "do not use it again (≈ 0.0105 c a use)" and "you come to
            # this step ≈1,120 times, 1 use each time"); its cost is in the start over's figure for both orbs (OR-18, #1912)
            short = f"{title}: already used there; nothing is used here, read what it made" + rest.replace(". After each use, look at", ". Look at", 1)
            steps = f"step{'s' if len(senders) > 1 else ''} {_steps_list(senders)}"
            within = f"{FREE}: nothing is used here; the {row.title} was used in {steps}, and its cost is in the figure for both orbs there"
            fields = []
            for field in row.player or ():  # every field says what the orb of the start over did, never a use to make here (checker, #1961)
                if field.label == COST:
                    field = replace(field, lines=(Line(within),))
                elif field.label == DOES and field.lines:
                    did = field.lines[0].text
                    field = replace(field, lines=(replace(field.lines[0], text=f"The {row.title} of {steps} {did[:1].lower()}{did[1:]}"), *field.lines[1:]))
                elif field.label == AFTER_EACH_USE:  # the list of what the start over's orb made: read once, after it
                    lines = tuple(replace(line, text=line.text.replace("After each use look at", "Look at", 1)) for line in field.lines)
                    field = replace(field, label="After it", lines=lines)
                lines = tuple(replace(line, text=line.text.replace('under "After each use"', 'under "After it"')) for line in field.lines)
                fields.append(replace(field, lines=lines))
            player = tuple(fields)
            return replace(row, title=title, short=short, player=player or row.player, price="")
        return row

    def _second_orbs(self, step: Step, there: Step, pure: bool) -> float | None:
        """The Chaos of the second orbs (`there`'s) the start over of `step` uses in a whole craft: one a use of `step`. Where every item
        `there` takes comes from starts over (`pure`), its step cost, split between them by their uses, so the parts add up to it; None where
        a figure is missing."""
        cost = there.step_cost
        if step.uses is None or cost is None or not math.isfinite(step.uses) or not math.isfinite(cost):
            return None
        if pure:
            uses = [other.uses for other in self.flow.steps if self.wipe_onward(other) is there]
            if any(each is None or not math.isfinite(each) for each in uses) or not math.fsum(uses) > 0:
                return None
            return cost * step.uses / math.fsum(uses)
        return min(step.uses * self.plan.offer_of(there.action).cost, cost)

    def price_word(self, action: Action) -> str:
        """One use's price as the "In short" list says it: "3.22 c", "free"; "" when the step has none."""
        if action.label == DRAW_LABEL or self.free(action):
            return ""
        return money(self.plan.offer_of(action).cost)

    def after_caption(self, step: Step, row: StepRow) -> str:
        """The caption inside the card after a step that has no outcome list: where the item goes next."""
        onward = sorted({edge.to for edge in step.edges if edge.to is not None and edge.to != step.number})
        if len(onward) == 1:
            return f"After it → step {onward[0] + 1}"
        if step.edges and all(edge.kind == "goal" for edge in step.edges):
            return "Finished item" if self.finish_row is None else f"After it → step {self.finish_row}"
        return "After it"

    def imprint_kinds(self, step: Step, caption: str) -> tuple[Branch, ...]:
        """The kinds of item an imprint step (or a restore) takes, each with its card, where they hold different wanted mods (#2058): R17's
        step 8 took items with +1 Skill Gems alone and with +1 Skill Gems and +1 Lightning Gems, and its one card read "any mod or empty"
        in every other slot, "holds 1 to 5 mods": a player could not tell what he imprints, nor check "an imprint that holds ..." in the
        later lists against it. A kind is the wanted mods an item holds (of an imprint: the item's; of a restore: those of the imprint it
        goes back to), the one sign the later lists read; its share is of the step's uses, and it names the steps its items come from.
        Empty for any other step, and where every item it takes is one kind."""
        action = step.action
        move = None if action is None or action.label == RESTART else self.plan.offer_of(action).offer.action.imprint_move()
        if move is None:
            return ()

        def held(state) -> frozenset[int]:
            return frozenset(i for i, status in enumerate(state.status) if status is Status.PASSING)

        def taken(state) -> frozenset[int] | None:  # the kind of an item the step takes: what it holds after the step
            if not move.restore:
                return held(state)
            kept = getattr(state, "imprints", ())
            return held(kept[move.index]) if move.index < len(kept) else None

        landing = list(dict.fromkeys(state for edge in step.edges if edge.kind != "again" for state in edge.states))
        cards: dict[frozenset[int], list] = {}
        for state in landing:
            cards.setdefault(held(state), []).append(state)
        if len(cards) < 2:
            return ()
        weights = getattr(step, "weights", None) or (1.0,) * len(step.states)
        shares: dict = {}
        for state, weight in zip(step.states, weights):
            key = taken(state)
            shares[key] = shares.get(key, 0.0) + weight
        total = math.fsum(shares.values())
        sources: dict = {}  # the steps each kind comes from (the step itself, where it loops, is not named: its items are this step's own)
        for other in self.flow.steps:
            if other.number == step.number:
                continue
            for edge in other.edges:
                if edge.to == step.number:
                    for state in edge.states:
                        sources.setdefault(taken(state), set()).add(other.number + 1)
        found = []
        order = sorted(cards, key=lambda key: (-shares.get(key, 0.0), sorted(key)))
        for k, key in enumerate(order, 1):
            names = " and ".join(self.leaf_text(i) for i in sorted(key)) if key else ""
            if move.restore:
                said = f"back to an imprint that holds {names}" if names else "back to an imprint that holds no wanted mod"
            else:
                said = f"the item and its imprint hold {names}" if names else "the item and its imprint hold no wanted mod"
            rows = sorted(sources.get(key, ()))
            came = f", items from step{'s' if len(rows) > 1 else ''} {_steps_list(rows)}" if rows else ""
            # a kind's uses in an average craft (the step's own count split by kind; they add up to it), which a player budgets with: a share
            # of the step's uses read as odds per imprint (crafter on #2058's page, #2070); the share only where the flow counts no uses
            # every craft is counted, those that never take the kind as 0: the figure is no craft's own count (crafter on #2070's fix)
            if step.uses is not None and math.isfinite(step.uses) and shares.get(key):
                share = f" ({count(shares[key])} uses a craft on average, crafts that never take this kind counted as 0)"
            else:
                share = f" ({chance_text(shares[key] / total)} of uses)" if total > 0 and shares.get(key) else ""
            rare = total > 0 and shares.get(key, 0.0) < LOOK_SHOWN * total  # a rarer kind sits in a closed element, as a result's kinds do (R17: 16 kinds)
            found.append(Branch(f"{caption}, kind {k} of {len(order)}{share}{came}: {said}", self.card(cards[key]), folded=rare))
        return tuple(found)

    @staticmethod
    def short_line(row: StepRow, outcomes: tuple[Outcome, ...], price: str, sure: bool) -> str:
        """The step as one line of "In short" (#1709 rule 1): the action and its price, what to look at after a use, where each case goes."""
        head = row.title + (f" ({price}{'' if sure else ' a use'})" if price else "")
        if not outcomes:
            then = _field_of(row.player or (), THEN)
            line = then.lines[0] if then is not None and then.lines else None
            if line is None:
                return f"{head}."
            place = line.text.removeprefix("then ")
            if line.anchor:
                place = f"go to {line.anchor.removeprefix('→ ')} ({place})" if not place.startswith("go to") else place
            return f"{head}, then {place}."
        if any(outcome.stage is not None for outcome in outcomes):  # a row of a group holds only inside its group (#1664): no row alone here
            groups = len(dict.fromkeys(id(outcome.stage) for outcome in outcomes if outcome.stage is not None))
            return f"{head}. After each use, look at which wanted mods the item has and follow its group of the list under step {row.number} below ({groups} groups)."
        cases = [f"{outcome.words or 'anything else'}: {outcome.place}" for outcome in outcomes]
        if len(cases) > SHORT_CASES:
            cases = [*cases[: SHORT_CASES - 1], f"other cases: see the full list under step {row.number} below"]
        return f"{head}. After {'it' if sure else 'each use'}, look at the item: " + "; ".join(cases) + "."

    # -- the step as a player reads it (#1709) ------------------------------------------------------------------

    def place_words(self, step: Step, to: int | None) -> tuple[str, int | None]:
        """Where an item goes after a use, as the numbered list says it, and the row its link goes to: "use it again", "go to step 4"."""
        if to is None:
            return "done", None
        if to == step.number:
            return "use it again", None
        if self._restarts_to(to):
            if self.wiped():  # the restart wipes the same item (#1691)
                return f"start over on the same item: step {to + 1}", to + 1
            return f"give the item up and start again: step {to + 1}", to + 1
        return f"go to step {to + 1}", to + 1

    def _restarts_to(self, to: int) -> bool:
        there = self.flow.steps[to - 1].action
        return there is not None and there.label == RESTART

    def goal_words(self, step: Step, edges: list[Edge]) -> str:
        """The goal outcome in item terms: "it has +(100-114) to maximum Life · T1" (the wanted mods the use makes), else "it has every mod asked"."""
        landing = [state for edge in edges for state in edge.states]
        before = self._passing_in_all(step.states)
        every = self._passing_in_all([state for edge in step.edges for state in edge.states])  # what every use gives: nothing to look for
        made = [self.leaf_text(i) for i in sorted(self._passing_in_all(landing) - before - every)]
        for k, members in self._groups():  # a group of the target the use completes is said too (readers on R06: line 1 left it out)
            if not all(sum(state.status[i] is Status.PASSING for i in members) >= k for state in step.states):
                made.append(self._noun(("group", (k, members))))
        if not made:
            return "it has every mod the target asks"
        if len(made) == 2:
            return f"it has both {made[0]} and {made[1]}"
        return "it has " + (made[0] if len(made) == 1 else f"{', '.join(made[:-1])} and {made[-1]}")

    def outcomes(self, step: Step) -> tuple[Outcome, ...]:
        """What a player sees after a use and where it sends the item, numbered (#1709 rule 6): the target first (its mods named), then the
        rows of `decisions` in item terms (`decision_said`), each with its share of uses and its card. Empty for a step whose every item goes on
        one way (it says where in "Then")."""
        action = step.action
        if action is None or action.label == RESTART:
            return ()
        goals = [edge for edge in step.edges if edge.kind == "goal"]
        found: list[Outcome] = []
        if goals:
            chance = math.fsum(edge.chance for edge in goals)
            states = list(dict.fromkeys(state for edge in goals for state in edge.states))
            if self.finish_row is not None:
                place, to = f"go to step {self.finish_row}", self.finish_row
            else:
                place, to = "done", None
            card = self.card(states) if states else None
            found.append(Outcome(self.goal_words(step, goals), chance, place, to, self.finished_or(card) if not self.finishing else card, not self.finishing))
        rows = self.decisions(step)
        if rows:
            stages, stage_of = self.decision_stages(step)
            items = [[] for _ in found]
            sure = self.sure(action)
            kept = self.kept_words(step, [edge for edge in step.edges if edge.kind == "failure" and not (sure and self.removes(edge))])
            for row_at, ((words, went, _, share), said, states, at) in enumerate(zip(rows, self.decision_said(step), self.decision_items(step), stage_of, strict=True)):
                if kept and row_at == len(rows) - 1:
                    said = "anything else" + kept  # the list's last line says what its items hold, the same use's other result (#1806)
                if len(went) == 1:
                    place, to = self.place_words(step, went[0][0].to)
                else:  # items a player sees alike that the plan sends on differently: the plan's question, said as it is
                    place = f"{ALIKE_WORDS}: " + ", ".join(f"{self.place_words(step, edge.to)[0]} on {chance_text(part)}" for edge, part in went)
                    to = None
                stage = stages[at] if at is not None else None
                found.append(Outcome(said, share, place, to, self.card(states) if states else None, looks=self.looks(step, states), stage=stage))
                items.append(list(states))
            return self._named_twins(found, items)
        others: dict[int, list[Edge]] = {}
        for edge in step.edges:
            if edge.kind != "goal" and edge.to is not None and edge.states:
                others.setdefault(edge.to, []).append(edge)
        if not goals and len(others) <= 1 or goals and not others:
            return ()  # one way on: the step says it in "Then"
        for to, edges in others.items():
            place, link = self.place_words(step, to)
            states = list(dict.fromkeys(state for edge in edges for state in edge.states))
            found.append(Outcome(self._short_held(states), math.fsum(edge.chance for edge in edges), place, link, self.card(states) if states else None, looks=self.looks(step, states)))
        return tuple(found)

    def _named_twins(self, outcomes: list[Outcome], items: list[list]) -> tuple[Outcome, ...]:
        """`outcomes` with each card `named_cards` names a sign on; `items` are each outcome's items ([] for none)."""
        cards = self.named_cards([(None if outcome.looks else outcome.card, (outcome.to, outcome.place), states, outcome.words) for outcome, states in zip(outcomes, items)])
        return tuple(outcome if card is None or card == outcome.card else replace(outcome, card=card) for outcome, card in zip(outcomes, cards))

    def named_cards(self, entries: list[tuple]) -> list:
        """The cards of a step's results, each `(card, where it goes, its items, its row's words)` (a card of None is not drawn), with the
        card of a result that draws the same card as another result going another way naming, in one of its "any mod" slots, the unwanted
        mods of a side that each of its items holds one of and no item of the other holds, where its row names them: the sign the row tells
        it apart by (#1910: R06 step 2's results 3 and 4 drew one card, "use it again" and "go to step 3", told apart only by the named
        prefix in the row). A row that names no mod ("anything else") keeps its card."""
        found = [card for card, _, _, _ in entries]
        for at, (card, where, states, words) in enumerate(entries):
            if card is None or not states:
                continue
            twins = [theirs for other, (each, place, theirs, _) in enumerate(entries) if other != at and theirs and each == card and place != where]
            if not twins:
                continue
            # the list is read from the top: an item a row above took is no twin of this row's sign (#1768: an amulet with both Fire and
            # Cold Resistance goes by the Fire row, so the Cold row's card names Cold Resistance all the same)
            below = [theirs for other, (each, place, theirs, _) in enumerate(entries) if other > at and theirs and each == card and place != where]
            others = set().union(*(self._junk_types(state) for theirs in below for state in theirs))
            held = [self._junk_types(state) for state in states]
            for side, field in (("prefix", "prefixes"), ("suffix", "suffixes")):
                kinds = {kind for each in held for own, kind in each if own == side} - {kind for own, kind in others if own == side}
                # the sign is what the row names: a mod its items hold that the row does not name is no sign (#1768: with only the rows below
                # read, the last row's other unwanted mods are left too, and a card must not name them)
                kinds = {kind for kind in kinds if (single := self._type_names(Side(side), {kind})) and all(name in words for name in single)}
                if not kinds or not all(any((side, kind) in each for kind in kinds) for each in held):
                    continue
                names = self._type_names(Side(side), kinds)
                slots = list(getattr(card, field))
                free = next((n for n, slot in enumerate(slots) if slot.text == ANY_MOD.text), None)
                if not names or free is None or not all(name in words for name in names):
                    continue
                # one sign on the card (the owner's rule of 2026-12-02): the mod itself, or for more than two the row's list by reference,
                # never a slot of "A, B, ... or G" that reads as several mods (checker)
                said = _or_names(names) if len(names) <= NAMED_ON_CARD else f"one of the {len(names)} unwanted {side}es this result's row names"
                slots[free] = Slot(said, "any", (), f"the unwanted {side} this result turns on")
                card = replace(card, **{field: tuple(slots)})
            found[at] = card
        return found

    def lower_as_junk(self, states) -> list[int]:
        """The wanted leaves a junk slot of `states` may be a lower tier of: a slot the plan holds by a family type ("~n", no contribution to
        any leaf, not crafted, not veiled) on the side of the leaf's own mod, whose families (`_type_families`, the influenced pools too)
        include that mod's family, where the family has a tier the leaf does not take (`_lower_tiers`). The plan counts such a mod as one it
        does not need (R20, audit 102 trace)."""
        types = {(slot.side, slot.kind) for state in states for slot in state.slots
                 if slot.kind and not slot.crafted and not self._veiled(slot.kind)
                 and all(status is Status.ABSENT for status in slot.contribution)}  # fmt: skip
        # "~n": a family type; "$id": a mod told apart (R06's lower Hunter Attributes); else a family told apart by name (R24's Mana, lower_all.out)
        if not types:
            return []
        cache = self.__dict__.setdefault("_junk_type_families", {})  # not "_type_families": that is a method of this class (checker)
        found = []
        for i, leaf in enumerate(self.ab.goal.leaves):
            for mod_id in leaf.mod_ids:
                mod = self.data.mods.get(mod_id)
                if mod is None or mod.generation_type not in ("prefix", "suffix") or mod.domain == "crafted" or mod.is_essence_only:
                    continue  # a bench craft or an essence's own mod: the rolled mods of its family are no lower tier of it (R04's crafted resists)
                if not self._lower_tiers(i, mod):
                    continue
                for side, kind in types:
                    if side.value != mod.generation_type:  # a mod of the other side is another mod, not a lower tier (checker: R20's Socketed Gems)
                        continue
                    if (side, kind) not in cache:
                        held = self.data.mods.get(kind[1:]) if kind[0] == "$" else None
                        if held is not None:
                            cache[(side, kind)] = set(held.families)
                        elif kind[0] == "~":
                            cache[(side, kind)] = set(self._type_families(side, kind))
                        else:
                            cache[(side, kind)] = set(kind_families(kind))
                    if cache[(side, kind)] & set(mod.families):
                        found.append(i)
                        break
                if found and found[-1] == i:
                    break
        return found

    def short_words(self, index: int) -> str | None:
        """The words of leaf `index`'s BELOW where it is the asked tier rolled short (`_StateReader.short_roll`): "(10-12)% increased
        Attributes · T1, rolled 10 or 11"; None for any other leaf."""
        short = self.reader.short_roll(index)
        return None if short is None else f"{short[0]} · {short[1]}"

    def _short_held(self, states) -> str:
        """The words of a row that would be "anything else" when every one of its items holds one asked tier rolled short (R06 step 5: the
        Divine Orb's "anything else: use it again" read as "Divine any belt for ever"); "" otherwise. Said only where the list has no other
        row: a list's own catch-all stays "anything else", which its head names (readers of R06 step 6)."""
        if not states:
            return ""
        for i in range(len(self.ab.goal.leaves)):
            short = self.short_words(i)
            if short is not None and all(state.status[i] is Status.BELOW for state in states):
                return short
        return ""

    def _other_tiers(self, index: int) -> list[tuple[str, str]]:
        """The other tiers of leaf `index`'s ladder that roll on this base at its level and that the leaf does not take, as (mod id, "(6-9)%
        increased Attributes · T2"), when the leaf asks one mod; best tier first."""
        cache = self.__dict__.setdefault("_other_tier_cache", {})
        if index not in cache:
            leaf = self.ab.goal.leaves[index]
            found: list[tuple[str, str]] = []
            if len(leaf.mod_ids) == 1 and (mod := self.data.mods.get(next(iter(leaf.mod_ids)))) is not None:
                tiers, level, ladder = self.reader.tiers, self.ab.item_level, _below_text(mod_text(mod))
                others = [
                    other for other in self.data.mods.values()
                    if other.id not in leaf.mod_ids and other.id in tiers and mod.id in tiers and other.generation_type == mod.generation_type
                    and set(other.families) & set(mod.families) and (level is None or other.required_level <= level)
                    and _below_text(mod_text(other)) == ladder and other.domain == mod.domain
                ]  # fmt: skip
                found = [(other.id, f"{mod_text(other)} · T{tiers[other.id]}") for other in sorted(others, key=lambda other: (tiers[other.id], other.id))]
            cache[index] = found
        return cache[index]

    def _other_tier(self, index: int, kind: str) -> str | None:
        """The words of a slot held as a mod told apart (`$<id>`) that is another tier of leaf `index`'s ladder (`_other_tiers`): "(6-9)%
        increased Attributes · T2"; None for any other slot."""
        if not kind.startswith("$"):
            return None
        return next((words for mod_id, words in self._other_tiers(index) if mod_id == kind[1:]), None)

    def lower_named(self, index: int) -> str:
        """A leaf named where its lower tiers are counted unwanted: with them, when the leaf asks one mod and they are few ("Attributes
        ((6-9)% increased Attributes · T2)"), else by its short name."""
        tiers = self._other_tiers(index) if self.short_words(index) is not None else []
        if tiers and len(tiers) <= 2:  # only where the leaf's BELOW is a short roll: R20's long lower ladders stay its names (checker)
            return f"{self.leaf_name(index)} ({' or '.join(words for _, words in tiers)})"
        return self.leaf_name(index)

    def _lower_tiers(self, index: int, mod) -> bool:
        """Whether the family of `mod`, a mod of leaf `index`, has a mod on its side that rolls on this base and that the leaf does not take."""
        cache = self.__dict__.setdefault("_lower_tier_cache", {})
        if (index, mod.id) in cache:
            return cache[(index, mod.id)]
        leaf = self.ab.goal.leaves[index]
        tiers = self.reader.tiers
        level = self.ab.item_level
        ladder = _below_text(mod_text(mod))  # R06's Armour shares its family with Energy Shield, R20's Burning with Chill (lower_all.out)
        cache[(index, mod.id)] = found = any(  # a lower tier: one the item rolls at its level, below the leaf's mod (R06's Armour T1 needs level 86)
            other.id not in leaf.mod_ids and below_on_ladder(tiers, mod.id, other.id)
            and other.generation_type == mod.generation_type and set(other.families) & set(mod.families)
            and (level is None or other.required_level <= level)
            and _below_text(mod_text(other)) == ladder  # the same line with other figures: a tier of its ladder, not another mod of the family
            for other in self.data.mods.values()
        )  # fmt: skip
        return found

    def page_lower_junk(self) -> list[int]:
        """The leaves whose lower tiers some step of the page counts as unwanted (`lower_as_junk` over every step)."""
        if "_page_lower_junk" not in self.__dict__:
            self.__dict__["_page_lower_junk"] = sorted({i for step in self.flow.steps for i in self.lower_as_junk(step.states)})
        return self.__dict__["_page_lower_junk"]

    def lower_tier_lines(self) -> list[str]:
        """The legend's line where the plan counts a lower tier of a wanted mod as unwanted on some step (`lower_as_junk`), else none."""
        if "_lower_lines" not in self.__dict__:
            leaves = self.page_lower_junk()
            names = _and([self.lower_named(i) for i in leaves], "or") if leaves else ""
            lines = [LOWER_AS_UNWANTED_LEGEND.format(names=names)] if leaves else []
            shorts = [short for i in leaves if (short := self.short_words(i)) is not None]
            if lines and shorts:  # the asked tier rolled short is kept, not counted unwanted (R06: the Divine Orb raises its roll)
                lines[0] += " " + SHORT_NOT_UNWANTED.format(names=_and(shorts, "and"))
            self.__dict__["_lower_lines"] = lines
        return self.__dict__["_lower_lines"]

    def imprint_lines(self) -> list[str]:
        """The legend's line on the item's imprint where the plan's lists read it (`plan_imprints`) and the item keeps one imprint: what "an
        imprint saved" is, at which steps it is made, and what the restore does (#2073 point 3: R17's "an imprint of the item kept" stood on
        86 lines, defined nowhere). Empty otherwise."""
        if not self.plan_imprints:
            return []
        made, restore = [], []
        for step in self.flow.steps:
            if step.action is None or step.action.label in (RESTART, DRAW_LABEL):
                continue
            move = self.plan.offer_of(step.action).offer.action.imprint_move()
            if move is not None:
                (restore if move.restore else made).append(step.number + 1)
        steps = lambda numbers: f" (step {numbers[0]})" if len(numbers) == 1 else f" (one of steps {_and([str(n) for n in numbers], 'or')})" if numbers else ""  # noqa: E731
        line = IMPRINT_LEGEND.format(made=f"the imprint{steps(sorted(set(made)))}", restore=f"The restore{steps(sorted(set(restore)))}")
        if not self._one_imprint_held():  # several imprints held: the steps' titles number them, and a restore brings back the one it names
            line = line.replace("an imprint: a copy", "an imprint (or several, numbered by the steps that make them): a copy")
        return [line]

    def tagged_mods(self) -> list[str]:
        """Per tag the plan's lists and cards tell mods apart by ("an unwanted attack mod", "any attack mod"), the mods of that tag that roll
        on this base, by side (#1725: readers on R14 could not tell which of the bow's mods are attack mods; the game's tooltip shows no tag).
        Empty when no state holds a mod told apart by a tag."""
        if "_tagged_mods" in self.__dict__:
            return self.__dict__["_tagged_mods"]
        kinds = {slot.kind or "" for step in self.flow.steps for state in step.states for slot in state.slots}
        tags: set[str] = {tag for kind in kinds for tag in kind_tags(kind)}  # every step's: an attack mod in one and a caster mod in another (checker)
        # the legend's line on the item's imprint, said once on the page (#2073 point 3); the legend reads these lines (`_route_player.player_top`)
        lines = self.__dict__["_tagged_mods"] = self.imprint_lines()
        if not tags:
            return lines
        from crafting_system.actions import drawable_mod_ids

        try:
            pool = drawable_mod_ids(self.data, self.start_item)
        except (OutOfScopeError, ValueError, KeyError):
            return lines
        for tag in sorted(tags):
            sides: dict[str, dict[str, None]] = {}
            for mod_id in sorted(pool):
                mod = self.data.mods.get(mod_id)
                if mod is not None and tag in protected_tags(mod) and mod.generation_type in ("prefix", "suffix"):
                    name = re.sub(r"\s+", " ", re.sub(r"[+-]?\(?\d[\d.\-]*\)?", "#", mod_text(mod).split(" / ")[0])).strip()
                    sides.setdefault(mod.generation_type, {})[name] = None
            if sides:
                said = "; ".join(f"{side}es: {', '.join(sorted(names))}" for side, names in sorted(sides.items()))
                lines.append(f"{tag} mods on this base (the ones a 'Cannot roll {tag.title()} Modifiers' craft blocks): {said}")
        return lines

    # -- the kinds of item one result holds (#1725) ----------------------------------------------------------

    def _landing_shares(self, step: Step) -> dict:
        """Per item state a use of `step` lands in, its share of the step's uses, and where it goes on (the edge's place)."""
        cache = self.__dict__.setdefault("_landings", {})
        if step.number not in cache:
            found: dict = {}
            for edge in step.edges:
                if not edge.states:
                    continue
                shares = edge.shares or (edge.chance / len(edge.states),) * len(edge.states)
                for state, share in zip(edge.states, shares, strict=True):
                    found[state] = (found.get(state, (0.0, edge.to))[0] + share, edge.to)
            cache[step.number] = found
        return cache[step.number]

    def _result_of(self, step: Step) -> dict:
        """Per item state a use of `step` lands in, the result of the step's list it reads as (its row, else its place)."""
        cache = self.__dict__.setdefault("_results_of", {})
        if step.number not in cache:
            found: dict = {}
            for edge in step.edges:
                for state in edge.states:
                    found[state] = ("goal",) if edge.kind == "goal" else ("to", edge.to)
            if self.decisions(step):
                for at, states in enumerate(self.decision_items(step)):
                    for state in states:
                        found[state] = ("row", at)
            cache[step.number] = found
        return cache[step.number]

    def _next_shares(self, state) -> dict | None:
        """The shares of the results of the next use on `state` (its own step's list), None where the chain does not say it."""
        index = self.__dict__.get("_look_index")
        if index is None:
            index = self.__dict__["_look_index"] = {each: i for i, each in enumerate(self.chain.states)}
            self.__dict__["_look_step"] = {each: step for step in self.flow.steps for each in step.states}
        i = index.get(state)
        step = self.__dict__["_look_step"].get(state)
        if i is None or step is None or self.chain.kernel[i] < 0:
            return None
        kernel = int(self.chain.kernel[i])
        cache = self.__dict__.setdefault("_next_of_kernel", {})
        key = (step.number, kernel)
        if key not in cache:
            table = self.chain.kernels
            lo, hi = int(table.k_ptr[kernel]), int(table.k_ptr[kernel + 1])
            result, m, found = self._result_of(step), self.chain.m, {}
            for succ, chance in zip(table.k_succ[lo:hi].tolist(), table.k_prob[lo:hi].tolist()):
                where = ("goal",) if succ >= m else result.get(self.chain.states[succ], ("to", None))
                found[where] = found.get(where, 0.0) + chance
            cache[key] = found
        return cache[key]

    def _finish_value(self, state) -> float | None:
        try:
            return float(self.plan.value_of(state))
        except (AttributeError, KeyError, TypeError, IndexError):  # a stand-in plan of a test, or a state the solution does not hold
            return None

    def _read_below(self, step: Step) -> tuple[int, ...]:
        """The columns of `step`'s table a row of its list reads ("no lower tier of Life", "an unwanted suffix"): items that differ on one are
        two kinds even where the plan goes on with them alike, or their joined card draws an item the list sends to another row (the board's
        rule: a count merges only where nothing depends on it; readers of R09 step 3 and R04 step 4, #1725). Where every kind of a result goes
        one way and the plan goes on with them alike, the split it makes is undone (`looks`, #1910): the row already sends them all one way."""
        rows = self.decisions(step)
        if not rows:
            return ()
        return tuple(sorted({c for _, _, used, _ in rows for c in used}))

    def looks(self, step: Step, states: list) -> tuple[Look, ...]:
        """The kinds of item `states` (the items of one result of `step`) are, each with its card, by the craft board's merge rule (#1725,
        `.claude/scratch/craftboard/model/merge.py` variant a): two items are one kind when they go to the same place, their costs to finish
        agree within `LOOK_VALUE_TOL` and the shares of their next results within `LOOK_SHARE_TOL`; a kind's card is the join of its items.
        Empty when the items are one kind (the result's one card says them all)."""
        if len(states) < 2:
            return ()
        landing = self._landing_shares(step)
        read = self._read_below(step)
        table = self._table(step) if read else None
        kinds: list[list] = []  # [seed value, seed next shares, place, states, chance, the lower tiers the step's list reads]
        for state in sorted(states, key=lambda each: -landing.get(each, (0.0, None))[0]):
            chance, to = landing.get(state, (0.0, None))
            value, after = self._finish_value(state), self._next_shares(state)
            mark = tuple(bool(table.tests[c][table.index[state]]) for c in read) if read and state in table.index else ()
            for kind in kinds:
                if kind[2] == to and kind[5] == mark and _agree(kind[0], value, kind[1], after):
                    kind[3].append(state)
                    kind[4] += chance
                    break
            else:
                kinds.append([value, after, to, [state], chance, mark])
        if len({kind[2] for kind in kinds}) == 1 and all(_agree(kinds[0][0], kind[0], kinds[0][1], kind[1]) for kind in kinds[1:]):
            # kinds that go one way and that the plan goes on with alike, told apart only by the columns the step's list reads, are one: the
            # result's row already sends them all one way, and R06's essence drew 20 and 39 kinds of a plain "use it again" (#1910)
            kinds = [[kinds[0][0], kinds[0][1], kinds[0][2], [state for kind in kinds for state in kind[3]], math.fsum(kind[4] for kind in kinds), ()]]
        kinds = [split for kind in kinds for split in self._by_count(kind, landing)]
        if len(kinds) < 2:
            return ()
        joined: dict = {}  # kinds drawn alike that go the same way are one card: the player could not tell them apart
        for _, _, to, members, chance, _ in kinds:
            card = self.card(members)
            entry = joined.setdefault((card, to), [[], 0.0, 0])
            entry[0].extend(members)
            entry[1] += chance
            entry[2] += 1
        if len(joined) < 2:
            return ()
        total = math.fsum(entry[1] for entry in joined.values())
        places = {to for _, to in joined}
        found = []
        for (card, to), (members, chance, merged) in sorted(joined.items(), key=lambda entry: -entry[1][1]):
            place, link = self.place_words(step, to) if len(places) > 1 else ("", None)
            found.append(Look(chance, self.card(members) if merged > 1 else card, place, link, chance < LOOK_SHOWN * total))
        return tuple(found)

    def _by_count(self, kind: list, landing: dict) -> list[list]:
        """`kind` (an entry of `looks`), or its items split by how many mods each holds on each side, where every item holds the same count
        and its one card would blend it: a card whose free slots ("any mod or empty", "a lower tier of ... or empty") span more mods in all than any of its items holds
        (#1885: R13's belt after a Regal holds three mods, and its card read "any mod / any mod or empty" over "a resistance / a lower
        resistance or empty", two to four). Each part's card then holds its items' own count, the mods not named drawn as "any mod"."""
        members = kind[3]
        if len(members) < 2 or not self.reader.tracked:
            return [kind]
        counts = {}
        for state in members:
            rows = self.reader.read(state)
            counts[state] = tuple(len(rows.rows[side]) + rows.junk[side] for side in (Side.PREFIX, Side.SUFFIX))
        totals = {sum(count) for count in counts.values()}
        # only items that all hold one count are split: a reroll's items of four to six mods stay one card with its free slots (the parts
        # would be a card per spread of the sides, which no player reads); the card is drawn only for a kind that may split
        if len(totals) != 1 or len(set(counts.values())) < 2:
            return [kind]
        card = self.card(members)
        slots = [*card.prefixes, *card.suffixes]
        least = sum(1 for slot in slots if slot.text != EMPTY.text and not slot.text.endswith(" or empty"))
        most = least + sum(1 for slot in slots if slot.text.endswith(" or empty"))
        if (least, most) == (min(totals), max(totals)):
            return [kind]
        parts: dict = {}
        for state in members:
            parts.setdefault(counts[state], []).append(state)
        found = [[kind[0], kind[1], kind[2], part, math.fsum(landing.get(state, (0.0, None))[0] for state in part), kind[5]] for part in parts.values()]
        return sorted(found, key=lambda each: -each[4])

    def finished_start(self) -> Item:
        """The start item with the fractured mods every finished item holds and it does not: what the goal card ("What you are making") and the
        finished card draw the target on. `card_of_target` marks a wanted mod "fractured" where the item it is given holds it fractured (its
        fractured-start rule, #895); a mod the route fractures itself (R04's Pierce, by the Fracturing Orb) is held fractured by every finished
        item, and the goal card drew it plain (#1800, t1718's read of R04). A fractured mod only some finished items hold is no fact of the
        finished item and is not added; one the plan holds by a family type, not by its mod, has no text to add."""
        if "_finished_start" in self.__dict__:
            return self.__dict__["_finished_start"]
        finished = [state for step in self.flow.steps for edge in step.edges if edge.kind == "goal" for state in edge.states]
        start = self.start_item
        common = set.intersection(*(set(state.fractured) for state in finished)) if finished else set()
        held = {mod.mod_id for mod in start.fractured_mods}
        added = []
        leaves = self.ab.goal.leaves
        for entry in sorted(common, key=lambda entry: (entry.mod_id, entry.contribution)):
            mod = self.data.mods.get(entry.mod_id)
            met = [i for i, status in enumerate(entry.contribution) if status is Status.PASSING]
            # only a leaf that asks this one mod: a fractured mod of a family the plan holds by name keeps one id for the family (`_kinds`),
            # which is no tier a player holds (R12's fractured Lightning Resistance T7 read as T8 by its first id), so it is not drawn
            if mod is None or entry.mod_id in held or not met or any(leaves[i].mod_ids != frozenset({entry.mod_id}) for i in met):
                continue
            added.append(ExplicitMod(entry.mod_id, tuple(stat.max for stat in mod.stats), fractured=True))
            held.add(entry.mod_id)
        # an unopened listing holds no mod (#640): the card reads only the mods held fractured, never whether the item was opened
        found = replace(start, mods=(*start.mods, *added), unopened=False) if added else start
        self.__dict__["_finished_start"] = found
        return found

    def finished_card(self) -> ItemCard:
        """The finished item as the target card draws it (rule H6): a joined card of the last step drew wanted mods made earlier as "any mod"."""
        if "_finished_card" not in self.__dict__:
            asked = getattr(self.plan, "asked_target", self.plan.target)
            self.__dict__["_finished_card"] = with_shown(card_of_target(self.data, asked, self.finished_start(), self.forced, self.reader.finished_either()), self.data, asked)
        return self.__dict__["_finished_card"]

    def finished_or(self, card: ItemCard | None) -> ItemCard:
        """`card` of a finished item, or the target's card when `card` names fewer wanted mods than the target (rule H6: R13's last card drew
        its Life T1 as "any mod"); a card that names them all keeps its own marks (a crafted mod, a fractured one)."""
        target = self.finished_card()
        if card is None:
            return target
        def wanted(each: ItemCard) -> int:
            # a group said in its side's slots counts by those slots (#1787)
            return sum(slot.tone in ("wanted", "crafted") for slot in (*each.prefixes, *each.suffixes)) + sum(len(group.members) > 0 and group.slot is None for group in each.groups)
        return target if wanted(card) < wanted(target) else card

    def does_lines(self, step: Step) -> list[str]:
        """What one use does to the item, in a player's words (#1709 rule 5): by the kind of action, with the essence's own mod named (and
        said not needed where the target does not ask it), and, where every item here has its suffixes (prefixes) full and a prefix (suffix)
        free, which side an added mod takes (rule 20). Empty for an action the page has no words for."""
        action = step.action
        if action is None or action.label in (RESTART, DRAW_LABEL):
            return []
        if any(state in self.picks for state in step.states):  # an unveil joined with its pick (#1625): readers of R24 found no words for it
            return [UNVEIL_DOES]
        priced = self.plan.offer_of(action)
        label = priced.label
        lines: list[str] = []
        essence = next((essence for essence in self.data.essences.values() if essence.name == label), None)
        if essence is not None:
            mod_id = forced_mod_id(self.data, essence, self.ab.base_id)
            # the words follow the rarity of the items the step is used on (#1773, #1762 point 6): a normal item is made rare, a rare one
            # rerolled; a step used on both (R04 step 2: the bought Normal quiver, then the rare items it sends back) says both, in that order
            rare = [state for state in step.states if state.flags.rarity is Rarity.RARE] if essence.level >= 5 else []
            normal = any(state.flags.rarity is Rarity.NORMAL for state in step.states)
            # a fractured mod stays whether every item here holds one or only some do (an A/B reader of R13: step 5's "rerolls every mod" on
            # items step 9 fractured)
            kept = " except the fractured mod" if rare and all(state.fractured for state in rare) else " except a fractured mod (it stays)" if any(state.fractured for state in rare) else ""
            gives = ""
            if mod_id is not None and mod_id in self.data.mods:
                mod = self.data.mods[mod_id]
                asked = any(mod_id in leaf for leaf in self._leaf_mod_ids())
                side = mod.generation_type
                gives = f"{mod_text(mod)}" + ("" if asked else f" (the essence's own {side}; the target does not ask it, it only takes a {side})")
                level = self.ab.item_level
                if level is not None and mod.required_level > level:  # R04's readers: Strength of level 82 on an item level 81 quiver (claim essence.forced_mod_ignores_item_level)
                    if mod.is_essence_only:  # it never rolls at random: no level at which it would (checker)
                        gives += f" (only an essence gives this mod, at any item level: its level {mod.required_level} does not apply, and the item is {level})"
                    else:
                        gives += f" (an essence gives its mod at any item level: this one rolls only from item level {mod.required_level} otherwise, and the item is {level})"
            if rare and normal:
                lines.append(f"On a normal item it makes the item rare with new random mods; on a rare item it rerolls every mod{kept}." + (f" Either way it always gives {gives}." if gives else ""))
                lines.append("On a rare item no Scouring is needed; it stays rare.")
            elif rare:
                lines.append(f"Rerolls every mod{kept}" + (f" and always gives {gives}" if gives else "") + ".")
                lines.append("No Scouring needed; the item stays rare.")
            else:
                lines.append("Makes the item rare with new random mods" + (f" and always gives {gives}" if gives else "") + ".")
            if essence.is_corruption_only:  # readers took a corrupted essence for one that corrupts, or that a Normal item refuses (#1773)
                lines.append(  # claim essence.higher_levels_also_reforge_rares; the texts are the records' own (base_items.json, 3.29.3.3)
                    f"{essence.name} is a corrupted essence, but it does not corrupt the item: like a Deafening essence it takes a normal or a "
                    "rare item and leaves it rare (its game text: \"Upgrades a normal item to rare or reforges a rare item\"; a Vaal Orb's "
                    "reads \"Corrupts an item\")."
                )
        elif (tagged := re.fullmatch(r"Harvest Reforge (.+)", label)) and tagged.group(1).lower() in _TAGGED_REFORGES:  # one of the tags only, never a "Likely" one (checker)
            # claim harvest_reforge.rerolls_like_chaos_with_guaranteed_tag; R12's readers looked for a tag weight the craft has not (#1783 point 4)
            tag = tagged.group(1)
            lines.append(
                f"Rerolls every mod of a rare item as a Chaos Orb does (a fractured mod stays), and always gives one {tag} mod: which one is drawn "
                f"by weight among the {tag} mods the item can take."
            )
        elif label.split(" on the bought ")[0] in _DOES:
            lines.append(_DOES[label.split(" on the bought ")[0]])
        elif label.startswith("Bench craft ") or self.title(action, step).startswith("Benchcraft: "):
            adds = priced.offer.action.adds(self.data, self.plan.target.start_item)
            if adds.crafted and adds.named and len(adds.named) == 1:
                mod_id = next(iter(adds.named))
                side = self.data.mods[mod_id].generation_type if mod_id in self.data.mods else "slot"
                room = side in ("prefix", "suffix") and self._all_free(step, 0 if side == "prefix" else 1)
                lines.append(f"Crafts {self._mod(mod_id)} at the crafting bench, in a free {side}" + (BENCH_JOINED if room else "."))
        move = priced.offer.action.imprint_move() if priced.offer.action is not None else None
        if move is not None and self._one_imprint_held():  # one imprint held (#2119): the joined step and the restore say what the imprint is
            lines.append(IMPRINT_RESTORE_DOES if move.restore else IMPRINT_DOES)
        if label in _ADDS_ONE:
            free = [self._free_slots(state) for state in step.states]
            if free and all(slots is not None for slots in free):
                if all(slots[1] == 0 and slots[0] > 0 for slots in free):
                    lines.append("On every item that comes here the suffixes are full, so it adds a prefix.")
                elif all(slots[0] == 0 and slots[1] > 0 for slots in free):
                    lines.append("On every item that comes here the prefixes are full, so it adds a suffix.")
                elif label != "Regal Orb" and all(sum(slots) > 0 for slots in free):  # the orb's need, met on every item (#1718: readers doubted it was)
                    lines.append(ROOM_FOR_ONE)
        lines += self.guaranteed_lines(step, priced)
        return lines

    def guaranteed_lines(self, step: Step, priced) -> list[str]:
        """What the plan guarantees on every item that comes to `step`, where the step's action needs it and a player may doubt it: the mods a
        Fracturing Orb needs (at least 4, none fractured) by the count the items hold (#1718: readers called R13's and R04's Fracturing Orb
        steps illegal as written, though the plan only sends items that meet the rule; a bench craft's free slot is said on its own line,
        `BENCH_JOINED`, and an added mod's room by `ROOM_FOR_ONE`). Empty where the items are not known mod by mod or the rule does not hold
        on all of them."""
        states = list(step.states)
        if not states or not self.reader.tracked:
            return []
        if priced.label == FRACTURING_ORB:
            counts = [len(state.slots) + len(state.fractured) for state in states]
            if min(counts) >= FRACTURE_MIN_MODS and not any(state.fractured for state in states):
                low, high = min(counts), max(counts)
                held = f"{low}" if low == high else f"{low} to {high}"
                return [FRACTURE_MET.format(held=held, need=FRACTURE_MIN_MODS)]
            return []
        return []

    def _all_free(self, step: Step, at: int) -> bool:
        """Whether every item that comes to `step` has a free slot on side `at` (0 prefix, 1 suffix), known mod by mod (`_free_slots`)."""
        free = [self._free_slots(state) for state in step.states]
        return bool(free) and all(slots is not None and slots[at] > 0 for slots in free)

    def _leaf_mod_ids(self) -> list[frozenset[str]]:
        found = self.__dict__.get("_leaf_ids")
        if found is None:
            found = []

            def walk(nodes):
                for node in nodes:
                    if isinstance(node, KOfN):
                        walk(node.of)
                    else:
                        found.append(frozenset(node.mod_ids))

            walk(getattr(self.plan, "asked_target", self.plan.target).requirements)
            self.__dict__["_leaf_ids"] = found
        return found

    def use_on(self, step: Step) -> str:
        """The items a step is used on, by the steps they come from (#1709 rule 5): "the item from step 1, items from step 3 and from this step"."""
        number = step.number + 1
        into = self.__dict__.get("_into")
        if into is None:
            self.reached_from(number)
            into = self.__dict__.get("_into", {})
        rows = sorted(row for row in into.get(number, ()) if row != number)
        loops = any(edge.to == step.number for edge in step.edges)
        parts = []
        if 1 in rows or number == 2:
            parts.append("the item from step 1")
        others = [row for row in rows if row != 1]
        if others:
            parts.append(f"items from step{'s' if len(others) > 1 else ''} {_steps_list(others)}")
        if loops:
            parts.append("items from this step")
        return ", ".join(parts[:-1]) + (" and " if len(parts) > 1 else "") + parts[-1] if parts else ""

    def player_fields(self, step: Step, row: StepRow, outcomes: tuple[Outcome, ...]) -> tuple[Field, ...]:
        """The fields a player reads on a step (#1709): what it does, what it is used on, why (a bench craft that blocks), what to look at
        after each use (numbered, `outcomes`), the tier odds, one cost line, the notes. No planner field ("Goal", "Accepts")."""
        old = {field.label: field for field in row.fields}
        action = step.action
        restart = action is not None and action.label == RESTART
        sure = action is not None and self.sure(action) and not restart
        does = self.does_lines(step)
        after: Field | None = None
        if outcomes:
            staged = any(outcome.stage is not None for outcome in outcomes)
            head = STAGED_MATCH if staged else FIRST_MATCH if not sure else SURE_MATCH
            if not staged:
                below = sorted({i for edge in step.edges for state in edge.states for i, status in enumerate(state.status) if status is Status.BELOW})
                junk = set(self.page_lower_junk())  # a leaf the page says its lower tiers are unwanted of: its "below" is a roll only
                shorts = [short for i in below if (short := self.short_words(i)) is not None]
                rolls = [self.leaf_name(i) for i in below if i in junk and self.short_words(i) is None]
                said = below_words([self.leaf_name(i) for i in below if i not in junk and self.short_words(i) is None], rolls, shorts)
                head = lower_tier_head(head, [outcome.words for outcome in outcomes], said)
            junk_lower = self.lower_as_junk([state for edge in step.edges for state in edge.states])
            if junk_lower:  # the plan counts a lower tier of these as unwanted here (R20, audit 102)
                head += LOWER_AS_UNWANTED.format(names=_and([self.lower_named(i) for i in junk_lower], "or"))
            lines = [Line(head)]
            rare: list[str] = []  # the rare stages' lines, folded under one line at the end (#1664)
            rare_share, rare_count, stage = 0.0, 0, None
            for at, outcome in enumerate(outcomes, 1):
                words = outcome.words or ("anything else" if outcome.stage is None else "any item of this group" if _alone(outcomes, at - 1) else "anything else in this group")
                text = f"{ROW_MARK.format(at=at)} {words}: {outcome.place} ({chance_text(outcome.chance)}{(' of items' if sure else ' of uses') if at == 1 else ''})"
                line = Line(text, f"#{self.anchor(outcome.to)}", f"→ step {outcome.to}") if outcome.to is not None else Line(text)
                if outcome.stage is not stage and outcome.stage is not None:
                    stage = outcome.stage
                    letter = _group_letter(sum(1 for line in lines if line.text.startswith("Group ")) + len([t for t in rare if t.startswith("Group ")]))
                    head = f"Group {letter}: {stage.words} ({chance_text(stage.share)} of uses)"
                    if stage.rare:
                        rare.append(head)
                        rare_share += stage.share
                        rare_count += 1
                    else:
                        lines.append(Line(head))
                if stage is not None and stage.rare and outcome.stage is stage:
                    rare.append(text + (f" {line.anchor}" if line.anchor else ""))
                else:
                    lines.append(line)
            if rare:  # the rare stages are the last: a player whose item is none of the groups above opens them
                # said as a heading, not as a row: readers took "none of the groups above: ..." for a line of the list (#1664)
                first = next(text for text in rare if text.startswith("Group ")).split(":")[0].removeprefix("Group ")
                lines.append(Line(
                    f"Rarer groups, from group {first} on ({rare_count} groups, {chance_text(rare_share)} of uses together): if the item fits none of the groups above, its group is here",
                    more=tuple(rare), more_title=f"show the {rare_count} rarer groups", more_apart=True,
                ))
            # every row of a stage shown: a fold above the last row breaks a first-match reading (heavy page R13, rule H2)
            after = Field("After each use" if not sure else "After it", tuple(lines))
        elif NEXT in old or SURE_NEXT in old:
            after = replace(old.get(NEXT) or old[SURE_NEXT], label=THEN)
        else:
            onward = [edge for edge in step.edges if edge.to is not None and edge.to != step.number]
            if len(onward) == 1 or len({edge.to for edge in onward}) == 1 and onward:
                place, to = self.place_words(step, onward[0].to)
                after = Field(THEN, (Line(place, f"#{self.anchor(to)}", f"→ step {to}") if to is not None else Line(place),))
            elif step.edges and all(edge.kind == "goal" for edge in step.edges):
                after = _plain(THEN, f"go to step {self.finish_row}" if self.finish_row is not None else "done: the item is finished")
        cost = []
        if action is not None and action.label == DRAW_LABEL:  # nothing is used: no price a use and no uses to count (R20; #1961: R13's
            # draw read "free: the listing's price is paid in step 1 a use; 1 uses on average; free for the step"), only the items checked
            made = self.plan.start_price.made is not None
            old = {key: field for key, field in old.items() if key not in ("Cost per use", "Uses on average", "Step cost")}
            again = " (and again by each restart)" if any(other.action is not None and other.action.label == RESTART for other in self.flow.steps) else ""
            checked = ""
            if self.draw_one_way(step) is None and step.uses is not None and math.isfinite(step.uses) and step.uses >= 1.05:
                checked = f"; you check {count(step.uses).replace('≈ ', '≈')} items here in a whole craft on average"
            cost.append(f"{FREE}: nothing is used here; the item was {'made' if made else 'bought'} in step 1{again}{checked}")
        free_use = "Cost per use" in old and [line.text for line in old["Cost per use"].lines] == [FREE]
        if free_use:  # an unveil, a pick: nothing is used, so no price "a use", no count of uses, no "free for the step" (R24 step 9, the class of #1961)
            come = ""
            if step.uses is not None and math.isfinite(step.uses) and step.uses >= 1.05:
                come = f"; you come to this step {count(step.uses).replace('≈ ', '≈')} times in a whole craft on average"
            cost.append(f"{FREE}: nothing is used here{come}")
            old = {key: field for key, field in old.items() if key not in ("Cost per use", "Uses on average", "Step cost")}
        if "Cost per use" in old:
            per = [line.text for line in old["Cost per use"].lines]
            cost.append(f"{per[0]} a use" + (f"; {'; '.join(per[1:])}" if len(per) > 1 else ""))
        if "Uses on average" in old:
            cost.append(_uses_words(old["Uses on average"].lines[0].text))
        if "Step cost" in old:
            cost.append(f"{old['Step cost'].lines[0].text} for the step")
        notes = [line.text for line in old["Note"].lines] if "Note" in old else []
        essence = self.essence_note(action, step) if action is not None and not restart else None
        notes = [note for note in notes if note != essence]
        failure = old.get("On failure")
        if failure is not None and self.rerolls(step):  # a reforge: a wanted mod of an earlier try is expected to go (#1709 rule 8)
            lost = self.losing_share(step)  # every use that rerolls away a wanted mod the item held, its own last roll's too (#2104)
            notes.insert(0, self.reroll_note(step, lost))
            failure = None
        if failure is None and not restart and (kept := self.nothing_taken_note(step)):
            notes.insert(0, kept)
        notes.extend(self.thrown_lines(step))  # what a step the item is sent to rerolls or takes off of the wanted mods it holds (#1954)
        tiers = old.get("Tier chances")
        if tiers is not None:
            some = {i for state in step.states for i, status in enumerate(state.status) if status is Status.PASSING} - self._passing_in_all(step.states)
            label = "Tier odds"
            if some and not self.rerolls(step):  # a mean over items some of which hold the mod already (#1709 rule 22)
                label = "Tier odds (per use, averaged over every item that comes here, some of which already hold a wanted mod; the chance to finish is in the list above)"
            tiers = replace(tiers, label=label)
        return _resolve_names(_fields(
            old.get(REACHED_FROM) if not self.use_on(step) else None,
            _plain("What it does", *does) if does else None,
            _plain("Use on", self.use_on(step)) if self.use_on(step) and not restart and "Used on" not in old else None,
            old.get("Why"),
            old.get("Used on"),
            old.get("Pick from the offer"),
            old.get("Trade"),
            after,
            old.get(NEXT) if restart else None,
            tiers,
            _plain("Cost", "; ".join(cost)) if cost else None,
            failure,
            _plain("Note", *notes),
        ))

    def nothing_taken_note(self, step: Step) -> str | None:
        """For a step whose uses take a random mod off (`TAKES_OFF_KINDS`) and on which no use loses a wanted mod: why it has no "On
        failure" (#1562 point 3: R06 step 4's beast removes a random prefix, and its items hold no wanted prefix, which the page did not
        say). None for any other step."""
        if step.action is None or not step.states or self._kind(step.action) not in TAKES_OFF_KINDS or self.losing_share(step) != 0.0:
            return None
        return "No item that comes here holds a wanted mod this step can take off, so no use loses one."

    def reroll_note(self, step: Step, lost: float) -> str:
        """The note of a step whose every use rerolls the item: a wanted mod an earlier use gave is expected to go, with the share of this
        step's uses that lose one (`losing_share`). Under a side lock only the other side is rerolled, so only a wanted mod of that side can
        go (#2142: R20 step 11, Harvest Reforge Influence under Suffixes Cannot Be Changed, said "that mod usually goes" of any wanted mod),
        and the share names its count, as the sending step's note does (#2142, #2143)."""
        share = f"≈{chance_text(lost).lstrip('≈')} of this step's uses lose one"
        side = self._thrown_what(step, True)[1]
        if side:
            kept = "suffixes" if side == "prefixes" else "prefixes"
            head = f"Each use rerolls the {side} (the locked {kept} stay): on an item that already had a wanted {side.removesuffix('es')}"
        else:
            head = "Each use rerolls the mods: on an item that already had a wanted mod"
        return f"{head}, that mod usually goes ({share}). That is expected; the list above says where the item goes."

    def thrown(self, step: Step, edge: Edge) -> tuple[list[str], bool, list[tuple[float, frozenset[str]]] | None]:
        """The wanted mods the items of `edge` hold that the step it leads to throws away there, in words, whether that step rerolls (#1954),
        and, per landing state that holds one, its part of the step's uses (the edge's `shares`) with the named mods it holds (#2116: R20
        step 4 sent ≈45% of its uses to the essence and ≈2.5% held a named mod; the share sent on alone was read as the share that loses
        one); None when the flow gives no shares.

        A use's own loss is the edge's `lost`, said on its "On failure" line; this is what the next step does to what is left: a step that
        rerolls the item (`rerolls`: an essence, a Chaos Orb, a reforge) throws away a held wanted mod that one of its outcomes, from an item
        of the edge, lacks (one it always keeps, a fractured mod or the essence's own, stays); any other step one that every outcome lacks
        (an Orb of Scouring). Read from the plan's own outcomes of the next step's action on each item. A member of a k-of-n group is read by
        the count of members met, never by which: the abstraction holds a group's members alike, and a state may name another member for
        the same mod (R13: a Fire Resistance read as a Cold one after a Remove Crafted Mods); it is said as one of the group. ([], False) for
        a goal, a loop on the step itself, a restart (the item is given up, said as such) and a step with no action."""
        if edge.kind not in ("forward", "failure") or edge.to is None or edge.to == step.number or self.restarts(edge):
            return [], False, []
        there = self.flow.steps[edge.to - 1]
        if there.action is None:
            return [], False, []
        rerolls = self.rerolls(there)
        leaves: set[int] = set()
        groups: set[tuple[int, ...]] = set()
        index = self.__dict__.get("_state_index")
        if index is None:
            index = self.__dict__["_state_index"] = {state: i for i, state in enumerate(self.chain.states)}
        chain = self.chain
        met = _met(chain)  # rows: the chain's states, then its goals (`m + j`)
        kernels = chain.kernels
        seen: dict[tuple[int, bytes], frozenset[str]] = {}  # per kernel and leaves met: the named mods the next step throws away
        parts: list[tuple[float, frozenset[str]]] = []
        for at, state in enumerate(edge.states):
            row = index.get(state)
            if row is None or chain.kernel[row] < 0:
                continue
            k = int(chain.kernel[row])
            held = met[row]
            key = (k, held.tobytes())
            if key not in seen:  # what the next step throws away depends on the item only through its kernel and the leaves it meets
                named: set[str] = set()
                span = slice(kernels.k_ptr[k], kernels.k_ptr[k + 1])
                succ = kernels.k_succ[span][kernels.k_prob[span] > 0]
                after = succ[succ < chain.m]  # a goal keeps every wanted mod
                for i in np.flatnonzero(held) if len(after) else ():
                    i = int(i)
                    group = self.leaf_group(i)
                    members = [i] if group is None else list(group[1])
                    gone = int((met[after][:, members].sum(axis=1) < held[members].sum()).sum())
                    if gone and (rerolls or gone == len(succ)):
                        named.add(self.leaf_text(i) if group is None else self._group_text(tuple(members)))  # as the cards say it (OR-15)
                        (leaves.add(i) if group is None else groups.add(tuple(members)))
                seen[key] = frozenset(named)
            if seen[key] and at < len(edge.shares):
                parts.append((edge.shares[at], seen[key]))
        words = [self.leaf_text(i) for i in sorted(leaves)]
        words += [self._group_text(members) for members in sorted(groups)]
        return list(dict.fromkeys(words)), rerolls, (parts if len(edge.shares) == len(edge.states) else None)

    def _group_text(self, members: tuple[int, ...]) -> str:
        """A k-of-n group's members as one: "the target's Fire Resistance / Cold Resistance / Lightning Resistance mods · T1 or T2" (the item may hold one or several)."""
        notes = {self.leaf_text(i).rsplit(" · ", 1)[1] for i in members if " · " in self.leaf_text(i)}
        names = " / ".join(dict.fromkeys(self.leaf_name(i) for i in members))
        return f"the target's {names} mods" + (f" · {notes.pop()}" if len(notes) == 1 else "")  # one or several held: a reroll takes each

    def wanted_mod_ids(self) -> frozenset[str]:
        """The ids of the mods of every wanted leaf of the target, at any tier (`Wanted.mod_ids`): a tier gated by item level is one of them."""
        found: set[str] = set()
        for leaf in self.ab.goal.leaves:
            found.update(getattr(leaf, "mod_ids", None) or ())
        return frozenset(found)

    def _units(self, i: int) -> list[int]:
        """The leaves read together with leaf `i`: its k-of-n group's members (read by the count met, `thrown`), else `i` alone."""
        group = self.leaf_group(i)
        return [i] if group is None else list(group[1])

    def losing_share(self, step: Step) -> float:
        """The share of the step's uses, by the expected visits of its items, on which the item loses a wanted mod it held when the use was
        made: read from the chain's kernels, a k-of-n group by the count of its members met (#2104: R10's essence said "≈0.17% of uses lose
        one", the failure lines only, where its own "use it again" items with Life T1 lose it too, ≈0.9% in all)."""
        index = self.__dict__.get("_state_index")
        if index is None:
            index = self.__dict__["_state_index"] = {state: i for i, state in enumerate(self.chain.states)}
        chain, kernels, met = self.chain, self.chain.kernels, _met(self.chain)
        weights = step.weights or (1.0,) * len(step.states)
        total = lost = 0.0
        read: dict[tuple[int, bytes], float] = {}
        for state, weight in zip(step.states, weights):
            row = index.get(state)
            if row is None or chain.kernel[row] < 0:
                continue
            k, held = int(chain.kernel[row]), met[row]
            total += weight
            key = (k, held.tobytes())
            if key not in read:
                span = slice(kernels.k_ptr[k], kernels.k_ptr[k + 1])
                succ, prob = kernels.k_succ[span], kernels.k_prob[span]
                units = {tuple(self._units(int(i))) for i in np.flatnonzero(held)}
                drop = np.zeros(len(succ), dtype=bool)
                for members in units:
                    drop |= met[succ][:, list(members)].sum(axis=1) < held[list(members)].sum()
                read[key] = float(prob[drop].sum())
            lost += weight * read[key]
        return lost / total if total > 0 else 0.0

    def thrown_lines(self, step: Step) -> list[str]:
        """One note per step the uses of `step` send the item on to that throws away wanted mods it holds (`thrown`): R24 step 4's Exalted
        Orb sends ≈67% of uses back to step 2's essence, which rerolls the resistance the item held (#1954, #1942, #1800, #1798).

        Two figures, each of the step's list's own count (uses, or the items that come here at a sure craft or a start over's second orb):
        the share sent there, as the list's rows add it up, and the share sent there holding a named mod, the one that loses it (#2116: R20
        step 4 said ≈45% sent on, read as ≈45% losing the Mine Damage, where ≈0.6% held one); one figure when every item sent holds one."""
        places: dict[int, list] = {}
        if step.action is None or step.action.label == DRAW_LABEL or self.rerolls(step):
            return []  # a bought listing's mods are no progress (its caption says the next step rerolls them); a step that rerolls says so itself
        for edge in step.edges:
            lost, rerolls, parts = self.thrown(step, edge)
            if lost:
                place = places.setdefault(edge.to, [[], 0.0, rerolls, []])
                place[0].extend(word for word in lost if word not in place[0])
                place[3] = None if parts is None or place[3] is None else place[3] + parts
        for to, place in places.items():  # the share of every use that goes there, as the step's list counts it (crafter on R14 step 13)
            place[1] = math.fsum(edge.chance for edge in step.edges if edge.to == to)
        # a start over's second orb reads what the orb made, no use (#1961); a sure craft's list counts the items that come (crafter on R20 step 6)
        items = bool(self.wipe_senders(step)) or (self.sure(step.action) and step.action.label != RESTART)
        lines = []
        for to, (lost, share, rerolls, parts) in sorted(places.items()):
            holding = None
            if parts is not None:  # a mod held on a sliver of the items sent is no news (crafter on R14 step 12: Attack Speed on ≈0.0012%)
                said = {word: math.fsum(part for part, words in parts if word in words) for word in lost}
                lost = [word for word in lost if said[word] >= THROWN_NAMED_MIN]
                holding = math.fsum(part for part, words in parts if words & set(lost))
                if not lost:
                    continue
            there = self.flow.steps[to - 1]
            what, side = self._thrown_what(there, rerolls)
            mods = _and(lost, "or") + (f" among its {side}" if side else "")
            # several named, or a k-of-n group's members: the one or ones it holds (crafter on R14 step 9, checker on #2116)
            loses = "that mod" if len(lost) == 1 and not lost[0].startswith("the target's ") else "what it holds of them"
            # each share says the count it is taken on, all the items (or uses) of this step: R20 step 6's "≈0.62% of the items go there"
            # right after "≈21% of the items go on" was read as a share of the 21% (#2143)
            sent = f"{chance_text(share)} of the items that come to this step go on to" if items else f"{chance_text(share)} of this step's uses send the item to"
            if holding is None:
                held = f"an item sent there that holds {mods} loses {loses} there"
            elif holding >= share - THROWN_NAMED_MIN:  # every item sent holds one, but for a sliver too small to name (checkers on #2116)
                held = f"every item sent there holds {mods} and loses {loses} there"
            elif items:
                loses = loses.replace("what it holds", "what they hold")
                held = f"{chance_text(holding)} of the items that come to this step go there holding {mods}, and lose {loses} there"
            else:
                held = f"{chance_text(holding)} of this step's uses send it there holding {mods}, and it loses {loses} there"
            fractured = rerolls and any(getattr(state, "fractured", ()) for edge in step.edges if edge.to == to for state in edge.states)
            lines.append(
                f"{sent} step {to + 1} ({self.title(there.action, there)}), which {what}; {held}"
                + ("; a fractured mod stays" if fractured else "")  # said only where an item there holds one (crafter on R20)
            )
        return lines

    def _thrown_what(self, there: Step, rerolls: bool) -> tuple[str, str]:
        """What step `there` does to the item, in the game's terms, and the side its reroll throws away under a side lock ("" when none).

        Under a side lock the reroll keeps the locked side and rerolls the other, the lock among them: the lock is a mod of that side (the
        wiki's metamod table, `lock_reroll_note`). #2116: "rerolls the side its lock does not hold, the lock among them" named a lock the
        sending step does not show and read as a contradiction."""
        if not rerolls:
            return "takes mods off the item", ""
        locks = self._lock_texts(there.states) if there.action is not None and self.lock_reroll_note(there.action, there) else []
        kept = {"suffixes" if lock.startswith("Suffixes") else "prefixes" if lock.startswith("Prefixes") else "" for lock in locks}
        if len(kept) != 1 or "" in kept:
            return "rerolls the item", ""
        keep = kept.pop()
        other = "prefixes" if keep == "suffixes" else "suffixes"
        lock = locks[0]
        # the lock is itself one of the rerolled side's mods: it goes, and is crafted again (crafter on R20 step 6: "among them" read as kept;
        # #2143: "the craft holds them ... so the craft goes too" said neither plainly)
        return (
            f"keeps the {keep} (the item's {lock} craft locks them) and rerolls the {other}; that craft is itself one of the {other}, so the "
            f"reroll removes it and it is crafted again before the next such use"
        ), other

    def rerolls(self, step: Step) -> bool:
        """Whether a use rerolls every mod the item has (an essence on a rare, a Chaos Orb, a fossil set, a Harvest reforge, an Orb of
        Alteration): a wanted mod an earlier use gave is then expected to go, which is no failure of the plan (#1709 rule 8)."""
        action = step.action
        if action is None:
            return False
        priced = self.plan.offer_of(action)
        kind = getattr(priced.offer, "kind", "")
        if kind in REROLLING_KINDS:
            return True
        return priced.label in ("Chaos Orb", "Orb of Alteration") or any(essence.name == priced.label and essence.level >= 5 for essence in self.data.essences.values())

    def pick_lines(self, step: Step) -> list[str]:
        """For an unveil joined with its pick (`joined_picks`, #1625): which mod of the offer the plan takes, in the order a player checks
        the window (a mod taken whenever it is shown comes before the rest), each with how often it is the one taken, by the visits of the
        step's states. Empty for any other step."""
        if not any(state in self.picks for state in step.states):
            return []
        weights = step.weights or (1.0,) * len(step.states)
        where = {state: edge for edge in step.edges for state in edge.states}  # the branch each item the step leaves goes on by
        offers: list[tuple[float, tuple[str, ...], str]] = []  # (share of the step's unveils, the mods shown, the one taken)
        goes: dict[str, dict[str, float]] = {}  # each mod taken -> where the items it makes go on to, in words, with the share of its uses
        role: dict[str, tuple[str, str]] = {}  # each mod taken -> ("wanted" | "blocks" | "junk", the short name of the mod it blocks)
        ties: list[frozenset[str] | None] = []  # per offer, the mods whose picks cost the same to the end as the plan's (`_tie_group`)
        about: dict[str, tuple[str, str, tuple[str, ...]]] = {}  # each mod shown -> (its role, the wanted mod it blocks, the mods of its kind)
        opens: list[dict[str, int | None]] = []  # per offer, the open prefixes and suffixes of the item holding it
        for state, weight in zip(step.states, weights, strict=True):
            for made in self.picks.get(state, ()):
                shown = tuple(self._mod(entry.mod_id) for entry in made.offered.offer)
                taken = self._taken(made)
                offers.append((weight * made.chance, shown, taken))
                ties.append(self._tie_group(made, about))
                held = self._traits(made.offered)
                opens.append({side: held.get(("open", side)) for side in ("prefix", "suffix")})
                found = self._pick_role(made)
                if role.get(taken, ("junk", ""))[0] == "junk":  # a mod that blocks, or meets, a wanted mod on any offer is said so
                    role[taken] = found
                for landing, chance in made.pick.outcomes:
                    if chance > 0 and landing in where:
                        place = goes.setdefault(taken, {})
                        place[self._onward(where[landing])] = place.get(self._onward(where[landing]), 0.0) + weight * made.chance * float(chance)
        # where the items a pick makes go on to, when nearly all go to one place; else "several steps"
        mostly = {mod: (top if place[top] >= ONE_PLACE * math.fsum(place.values()) else "several steps") for mod, place in goes.items() for top in [max(place, key=place.__getitem__)]}
        whole = math.fsum(share for share, _, _ in offers)
        if not whole:
            return []
        if all(group is not None for group in ties):
            return [PICK_ORDER_HEAD, *self._tied_pick_lines(offers, ties, about, mostly, whole, opens)]  # type: ignore[arg-type]
        lines, left = [], list(offers)
        while left:  # a wanted mod taken whenever it is shown, the most taken first
            taken = {offer[2] for offer in left}
            always = [mod for mod in taken if role[mod][0] == "wanted" and all(offer[2] == mod for offer in left if mod in offer[1])]
            if not always:
                break
            mod = max(always, key=lambda name: math.fsum(offer[0] for offer in left if offer[2] == name))
            share = math.fsum(offer[0] for offer in left if offer[2] == mod)
            lines.append(f"{'else ' if lines else ''}{mod}, whenever it is shown: taken on {chance_text(share / whole)} of unveils; it goes on to {mostly.get(mod, 'another step')}")
            left = [offer for offer in left if offer[2] != mod]
        shares: dict[str, float] = {}
        for share, _, mod in left:
            shares[mod] = shares.get(mod, 0.0) + share
        free = [mod for mod in sorted(shares, key=lambda name: -shares[name]) if role[mod][0] == "junk"]
        for mod in sorted(shares, key=lambda name: -shares[name]):  # a wanted mod taken only on some offers, or one that blocks a wanted mod
            if mod in free:
                continue
            alone = all(not set(shown) & set(free) for _, shown, taken in left if taken == mod)  # taken only when none of the free ones is shown
            when = "only when the window shows none of the mods below" if alone or not free else "over the mods below on some offers"
            why = ";"  # no cause for where the item goes: a mod's blocking is no reason the plan's way is its way (R24 step 9)
            lines.append(f"{'else ' if lines else ''}{mod}: taken {when}, on {chance_text(shares[mod] / whole)} of unveils{why} it goes on to {mostly.get(mod, 'another step')}")
        if free:  # mods the target does not ask and that block none it asks (#1644)
            share = chance_text(math.fsum(shares[mod] for mod in free) / whole)
            if len(free) > 1:
                # a free choice only when the items they make go on alike: the same places, each within a point (checker: a junk suffix may
                # take the open suffix a later step needs)
                spread = [{place: value / math.fsum(goes[mod].values()) for place, value in goes.get(mod, {}).items()} for mod in free]
                alike = all(set(each) == set(spread[0]) and all(abs(each[p] - spread[0][p]) <= ALIKE_PICKS for p in each) for each in spread[1:])
                said = "so which is taken is a free choice" if alike else "and the item goes on by its other mods"
                lines.append(f"{'else ' if lines else ''}any of {'; '.join(free)}: none is a mod the target asks and none blocks one, {said}; taken on {share} of unveils; where the item goes then is under \"{DECIDE}\"")
            else:
                lines.append(f"{'else ' if lines else ''}{free[0]}: a mod the target does not ask; taken on {share} of unveils; it goes on to {mostly.get(free[0], 'another step')}")
        return [PICK_HEAD, *lines]

    def _tied_pick_lines(
        self,
        offers: list[tuple[float, tuple[str, ...], str]],
        ties: list[frozenset[str]],
        about: dict[str, tuple[str, str, tuple[str, ...]]],
        mostly: dict[str, str],
        whole: float,
        opens: list[dict[str, int | None]] | None = None,
    ) -> list[str]:
        """The pick lines of an unveil read off the plan's values (R24 step 9), in the order a player checks the window: each line a mod to
        take whenever it is shown (once the lines above it are passed), one that on every such offer is the plan's pick or costs the same as
        the plan's to within `PICK_TIE`. The mods the plan takes most come first. Each mod is said with every mod of its kind of the offer. A
        mod no such line can hold (the plan takes it on some offers, and on others one that costs less) gets a line with what tells them
        apart (the item's open slots), or `ALIKE_WORDS`. When every offer past the first line is a tie, a last line says that which of them is
        taken makes no difference to the cost: the order is the one the step's list is made for, not a rule of its own.

        No line gives a cause for where its item goes (R24: "it blocks the Movement Speed asked, so it goes on to step 6" was not why), and
        a pick the plan passes over is said only where the plan's values tie it, on an offer of a line above (R24's Movement Speed with Avoid
        being Chilled on the item with a free prefix would read "no Movement Speed mod" as false and go to the Orb of Annulment, where the plan
        locks it: checker of the R24 pick)."""
        lines: list[str] = []
        rooms = list(opens) if opens is not None else [{} for _ in offers]
        left = list(zip(offers, ties, rooms, strict=True))

        def said(mod: str) -> str:
            return " or ".join(_View._kind_names([mod], about))

        first = None
        while left:
            shown = {mod for offer, _, _ in left for mod in offer[1]}
            always = [mod for mod in shown if all(mod in group or offer[2] == mod for offer, group, _ in left if mod in offer[1])]
            if not always:
                break
            rank = {"wanted": 2, "junk": 1, "blocks": 0}  # among picks that cost the same, one that blocks a wanted mod last
            mod = max(always, key=lambda name: (
                rank.get(about.get(name, ("junk",))[0], 1),
                math.fsum(offer[0] for offer, _, _ in left if offer[2] == name),
                math.fsum(offer[0] for offer, _, _ in left if name in offer[1]),
                name,
            ))
            mine = [offer for offer, _, _ in left if mod in offer[1]]
            share = math.fsum(offer[0] for offer in mine)
            place = mostly.get(mod) if all(offer[2] == mod for offer in mine) else None
            onward = f"it goes on to {place}" if place and place != "several steps" else f'where the item goes then is under "{DECIDE}"'
            lines.append(f"{'else ' if lines else ''}{said(mod)}, whenever it is shown: taken on {chance_text(share / whole)} of unveils; {onward}")
            first = first or mod
            left = [entry for entry in left if mod not in entry[0][1]]
        taken: dict[str, float] = {}
        for offer, _, _ in left:
            taken[offer[2]] = taken.get(offer[2], 0.0) + offer[0]
        for mod in sorted(taken, key=lambda name: (-taken[name], name)):  # taken on some of the offers that show it: what tells them apart
            mine_rooms = [room for offer, _, room in left if offer[2] == mod]
            other = [room for offer, _, room in left if mod in offer[1] and offer[2] != mod]
            when = f"over the others on some offers ({ALIKE_WORDS})"
            for side in ("prefix", "suffix"):
                found = {room.get(side) for room in mine_rooms}
                if len(found) == 1 and None not in found and all(room.get(side) not in found for room in other):
                    (count_,) = found
                    plural = "" if count_ == 1 else "es"
                    when = f"on an item with no open {side} (the veiled mod is in the last one)" if count_ == 0 else f"on an item with {count_} open {side}{plural}"
                    break
            place = mostly.get(mod)
            onward = f"it goes on to {place}" if place and place != "several steps" else f'where the item goes then is under "{DECIDE}"'
            lines.append(f"{'else ' if lines else ''}{said(mod)}: taken {when}, on {chance_text(taken[mod] / whole)} of unveils; {onward}")
        rest = [group for offer, group in zip(offers, ties, strict=True) if first is None or first not in offer[1]]
        if first is not None and rest and all(len(group) > 1 for group in rest) and len(lines) > 1:
            lines.append(
                f"on an offer without {said(first)}, which of the mods is taken makes no difference to the cost (the plan's costs of the picks it weighed differ by less than"
                f' {PICK_TIE:.1%}): the order above is the one the list is made for, under "{DECIDE}"'
            )
        return lines

    def _picks_kept(self) -> list[Action]:
        """The plan's offers that take a mod of the unveil offer: they read the offer and draw nothing (the choice half of an unveil, ADR-0026)."""
        cache = self.__dict__.get("_kept_picks")
        if cache is None:
            cache = []
            for priced in getattr(self.plan, "offers", ()):
                action = priced.offer.action
                if action.reads(self.data).offer and not action.adds(self.data).draws:
                    cache.append(action)
            self.__dict__["_kept_picks"] = cache
        return cache

    def _pick_position(self, offered: CompressedState, outcomes) -> int | None:
        """Which mod of the offer (from 0) a pick takes, read off its outcomes: the one slot they add is of that mod's family."""
        landing = [state for state, weight in outcomes if weight > 0]
        if not landing or any(state.offer for state in landing):
            return None
        added = Counter(landing[0].slots) - Counter(offered.slots)
        families = {slot.kind.lstrip("^").split("@")[0] for slot in added}
        matched = [i for i, entry in enumerate(offered.offer) if entry.mod_id in self.data.mods and families & set(self.data.mods[entry.mod_id].families)]
        return matched[0] if len(matched) == 1 else None

    def _pick_values(self, made) -> tuple[dict[int, float], dict[int, list], int] | None:
        """The plan's cost to the end of each pick it keeps on an offer (the mod's position from 0 -> the mean of the outcomes' values, a goal
        0), by its own solution, and the position of the pick it takes. A pick the saved plan did not keep has no value. None when the plan
        keeps no values or the pick taken cannot be placed."""
        values = getattr(getattr(self.plan, "solution", None), "values", None)
        taken = self._pick_position(made.offered, made.pick.outcomes)
        if values is None or taken is None:
            return None
        found: dict[int, float] = {}
        landed: dict[int, list] = {}  # each kept pick -> the items it makes
        for action in self._picks_kept():
            try:
                outcomes = self.ab.kernel(made.offered, action)
            except (ValueError, NotApplicableError, OutOfScopeError):
                continue
            position = self._pick_position(made.offered, outcomes.items())
            if position is None or not all(self.ab.is_goal(state) or state in values for state in outcomes):
                continue
            value = math.fsum(float(p) * (0.0 if self.ab.is_goal(state) else values[state]) for state, p in outcomes.items())
            if value <= found.get(position, value):
                found[position], landed[position] = value, [state for state, p in outcomes.items() if p > 0]
        return (found, landed, taken) if taken in found else None

    @staticmethod
    def _kind_names(mods: list[str], about: dict[str, tuple[str, str, tuple[str, ...]]]) -> list[str]:
        """The mods a player may see for each of `mods`: every mod of its kind of the offer (`Abstraction.offered_kind_ids`)."""
        return list(dict.fromkeys(name for mod in mods for name in about.get(mod, ("", "", (mod,)))[2]))

    def _offer_role(self, offered: CompressedState, position: int) -> tuple[str, str]:
        """What the `position`-th mod (from 0) of an offer is to the target, read off what it gives the leaves: "wanted" when it meets one,
        "blocks" with the short name of the wanted mod of its family that the item lacks, else "junk" (as `_pick_role` reads a pick made)."""
        entry = offered.offer[position]
        if any(status is Status.PASSING for status in entry.contribution):
            return ("wanted", "")
        for i in self._blocked_leaves(entry.mod_id):
            if offered.status[i] is not Status.PASSING:
                return ("blocks", self.leaf_name(i))
        return ("junk", "")

    def _tie_group(self, made, about: dict[str, tuple[str, str, tuple[str, ...]]]) -> frozenset[str] | None:
        """The mods of an offer whose picks cost, by the plan's values, within `PICK_TIE` of the least, the plan's own pick among them; a pick
        the plan did not keep joins when its mod is of the side of one of them and is to the target what that one is (wanted, blocking or
        junk). Records in `about` what each mod shown is to the target, with the mods of its kind. None when the plan keeps no values or its
        pick is not among the least."""
        found = self._pick_values(made)
        if found is None:
            return None
        values, _landed, taken = found
        least = min(values.values())
        best = {i for i, value in values.items() if value <= least + PICK_TIE * abs(least) + 1e-9}
        if taken not in best:
            return None
        entries = made.offered.offer
        roles = {i: self._offer_role(made.offered, i) for i in range(len(entries))}
        names = {i: self._mod(entries[i].mod_id) for i in range(len(entries))}
        for i in roles:
            about.setdefault(names[i], (roles[i][0], roles[i][1], tuple(self._mod(mod_id) for mod_id in self.ab.offered_kind_ids(made.offered, i))))
        side = {self._side_of(entries[i].mod_id) for i in best}
        kept = {roles[i][0] for i in best}
        group = best | {i for i in roles if i not in values and roles[i][0] in kept and self._side_of(entries[i].mod_id) in side}
        if len(group) == 1:
            return frozenset({self._taken(made)})
        return frozenset(names[i] for i in group)

    def _side_of(self, mod_id: str) -> str:
        """A mod's side ("prefix", "suffix"), "" for a mod the data does not hold."""
        mod = self.data.mods.get(mod_id)
        return "" if mod is None else mod.generation_type

    def _onward(self, edge: Edge) -> str:
        """Where a branch of a step goes on to, in words: the target, this step again, or step N by its title."""
        if edge.kind == "goal" or edge.to is None:
            return "the target"
        return f"step {edge.to + 1} ({self.next_title(edge)})"

    def _pick_role(self, made) -> tuple[str, str]:
        """What a pick's mod is to the target, read off its outcome: "wanted" when it meets a leaf the offered item lacks, "blocks" with the
        short name of the wanted mod when it is of the family of one the item lacks (R24's Avoid being Chilled Movement Speed against the
        Onslaught one, #1644), else "junk"."""
        landing = [state for state, weight in made.pick.outcomes if weight > 0]
        if not landing:
            return ("junk", "")
        added = Counter(landing[0].slots) - Counter(made.offered.slots)
        for slot in added:
            if any(status is Status.PASSING for status in slot.contribution):
                return ("wanted", "")
        for slot in added:
            for i in self._blocked_leaves(slot.kind):
                if landing[0].status[i] is not Status.PASSING:
                    return ("blocks", self.leaf_name(i))
        return ("junk", "")

    def _taken(self, made) -> str:
        """The mod of the offer a pick takes, read off its outcome: the slot it adds is of the family of one mod of the offer (a mod unveiled
        from the pool is a slot of the kind `^<family>`, ADR-0026). The pick's own name when no single mod of the offer matches."""
        landing = [state for state, weight in made.pick.outcomes if weight > 0]
        if landing:
            added = Counter(landing[0].slots) - Counter(made.offered.slots)
            families = {slot.kind.lstrip("^").split("@")[0] for slot in added}
            matched = [entry for entry in made.offered.offer if entry.mod_id in self.data.mods and families & set(self.data.mods[entry.mod_id].families)]
            if len(matched) == 1:
                return self._mod(matched[0].mod_id)
        return "another mod of the offer"

    def goal_states(self) -> list[CompressedState]:
        """The item states the mods' steps end in, the target's mods made; the start's own when no step is needed."""
        found = [state for step in self.flow.steps for edge in step.edges if edge.kind == "goal" for state in edge.states]
        return list(dict.fromkeys(found)) or [self.plan.start]

    def finish_rows(self) -> list[StepRow]:
        """The finish steps as the last rows (#1234, OR-16): once the mods are made, the catalysts until the quality asked, then the Blessed
        Orbs until the implicit's roll; each with its cost per use, its mean uses, its cost, and the item it leaves (the quality, the roll)."""
        if not self.finishing:
            return []
        asked = self.plan.asked_target
        card = self.reader.at_step(0, self.card, self.goal_states())  # the finished item, as the target card says it (#1778)
        rows = []
        for at, step in enumerate(self.finishing):
            number = self.finish_row + at
            card = with_quality(card, asked.quality) if step.kind == QUALITY else with_implicits(card, self.data, asked.implicits)
            card = with_shown(card, self.data, asked)  # what the game shows of a roll asked, under the quality (crafter on R06: 35 shows 42)
            goal = step.goal
            if step.kind != QUALITY:
                seen = [f"{slot.text} · {slot.note}" for slot in card.implicits if "% quality" in slot.note]
                goal = f"{goal}: {seen[0]}" if len(seen) == 1 else goal
            chance = None if step.chance is None else Field("Chance per use", (Line(f"{step.goal}: {chance_text(float(step.chance))}"),))
            if step.kind == QUALITY and chance is None and (gain := catalyst_gain_words(self.ab.item_level, float(step.uses), asked.quality.min_percent)):
                chance = Field("Per use", (Line(gain),))  # how much one catalyst adds here, and so why the count (#1696 point 2)
            last = at + 1 == len(self.finishing)
            onward = None if last else Field(NEXT, (self.link(f"then {finish_title(self.finishing[at + 1])}", number + 1),))
            fields = _fields(
                _plain("Goal", goal),
                chance,
                onward,
                _plain("Cost per use", *priced_lines(self.data, step.priced, self.supply(), float(step.uses))),
                _plain("Uses on average", count(float(step.uses))),
                _plain("Step cost", money(step.value)),
                _plain("Note", FINISH_NOTE, step.approximate, *([self.open_note()] if last and self.open_note() else [])),
            )
            row = StepRow(number, finish_title(step), fields, card, self.anchor(number), last, step.value, (), float(step.uses))
            per = priced_lines(self.data, step.priced, self.supply(), float(step.uses))
            player = _fields(
                _plain("What it does", f"Use it until the item has {goal}."),
                chance,
                onward,
                _plain("Cost", f"{per[0]} a use; {count(float(step.uses))} on average; {money(step.value)} for the step"),
                _plain(
                    "Note",
                    "No step of the mods changes this, so it comes last.",
                    *(["The quality raises the values of the mods it boosts: the finished item shows them higher than their plain ranges (the card says what it shows)."]
                      if step.kind == QUALITY and any("% quality" in slot.note for slot in (*card.prefixes, *card.suffixes, *card.implicits)) else []),
                    step.approximate,
                    *([self.open_note()] if last and self.open_note() else []),
                ),
            )
            short = f"{finish_title(step)} (about {count(float(step.uses)).removeprefix('≈ ')}, {money(step.priced.cost)} each)."
            rows.append(replace(row, player=player, caption="Finished item" if last else f"After it → step {number + 1}", short=short, price=money(step.priced.cost)))
        return rows

    def removes(self, edge: Edge) -> bool:
        """Whether a failure edge is a use that took wanted mods off the item and goes on to a step that acts (not a restart, not a dead end)."""
        if edge.kind != "failure" or not edge.lost or edge.to is None:
            return False
        there = self.flow.steps[edge.to - 1].action
        return there is not None and there.label != RESTART

    def reached_from(self, number: int) -> Field | None:
        """The rows that lead to row `number`, when the row above it is not one of them: a row reached only from a loop or a jump is printed
        between the rows of the straight path, and a player reading down would take it next (R14: steps 11, 12, 13, #1442). Row 2 always
        follows the start of row 1."""
        into = self.__dict__.get("_into")
        if into is None:
            into = {}
            for step in self.flow.steps:
                for edge in step.edges:
                    if edge.to is not None and edge.to != step.number:
                        into.setdefault(edge.to + 1, set()).add(step.number + 1)
            self._into = into
        rows = sorted(into.get(number, ()))
        if number <= 2 or not rows or number - 1 in rows:
            return None
        return Field(REACHED_FROM, tuple(Line(f"step {row}: {self.title_of(row)}", f"#{self.anchor(row)}") for row in rows))

    def title_of(self, row: int) -> str:
        there = self.flow.steps[row - 2]
        return "no action" if there.action is None else self.title(there.action, there)

    def free(self, action: Action) -> bool:
        """Whether a use of the action consumes nothing a player pays for: the draw of a bought listing, an unveil, a pick (#1442)."""
        if action.label == RESTART:
            return False
        return action.label == DRAW_LABEL or not self.plan.offer_of(action).parts

    @staticmethod
    def uses_text(uses: float, reached: float | None, sure: bool, leave: float | None = None) -> str:
        """The expected uses of a step in a run. A sure action is used once each time the run reaches it, so it reads as one use, and as the
        times a run that reaches the step is there when that is more than once: never as a use that may miss (#984).

        Any other action, when an item comes to the step more than once in a run (a restart buys a new one, a later miss sends it back): the
        uses each time an item comes, the times, and the sum. `leave` is the chance one use takes the item out of the step, so an item that
        comes uses it `1 / leave` times and the step is come to `uses x leave` times in a run (#892: 107 Augmentations are one on each of 107
        helmets, never 107 on one). Without `leave` the sum alone."""
        if not sure:
            if not leave or not math.isfinite(uses):
                return count(uses)
            arrivals = uses * leave
            times = arrivals / reached if reached else arrivals
            each = count(1.0 / leave).replace("≈ ", "≈")
            per = f"{each} {'use' if each in ('1', '≈1') else 'uses'} each time"
            if times < 1.05:  # an item comes once: the uses are those on one item
                if not reached or reached >= REACHED_ALL:
                    return count(uses)
                # a step only some runs reach: the count of a run that comes, beside the mean over every run (#1840: R06's Divine Orb read
                # "≈2 uses (reached in ≈67% of runs)", where a player who comes needs about 3)
                once = count(uses / reached).replace("≈ ", "≈")
                once += " use" if once in ("1", "≈1") else " uses"
                if reached < FEW_RUNS:
                    return f"{chance_text(reached)} {RUNS_COME}, {once} each time; {count(uses).replace('≈ ', '≈')} in a run on average"
                return f"{count(uses)} uses in a whole craft on average: {once} each time you reach it"
            if reached and reached < FEW_RUNS:  # the share of runs first: a count of a run that comes here alone reads as the craft's (#1597)
                return _rare_uses(uses, reached, times, per)
            # a step only some runs reach: its times are those of a run that reaches it, said so beside the mean over every run (crafter on R06, #1840)
            run = "on average in a run that reaches it" if reached and reached < REACHED_ALL else "in a run that reaches it" if reached else "in a run"
            return f"{count(uses)} in all: an item comes to this step {count(times).replace('≈ ', '≈')} times {run}, {per}"
        if not reached:  # no reach solved: the times a run is at the step are not known, each of them is still one sure use
            return "1 each time"
        times = count(uses / reached)
        if times in ("1", "≈ 1"):
            return "1"
        if reached < FEW_RUNS:
            return _rare_uses(uses, reached, uses / reached, "1 use each time")
        return f"an item comes to this step {times.replace('≈ ', '≈')} times in a run that reaches it, 1 use each time"

    def start_field(self) -> Field | None:
        """When the start item is made at a vendor: the start options with their totals, so the choice can be read off the page."""
        if self.first is None or self.plan.starts is None:
            return None
        lines = []
        for row in self.plan.starts.considered:
            if row.total is None:
                continue
            head = "chosen" if row.outcome == "chosen" else "planned"
            candidate = row.candidate
            start = "given, not counted" if candidate.given else "no price" if candidate.price is None else money(candidate.price)
            proved = f"; {row.note}" if row.note else ""  # a plan the search did not prove the cheapest from this start (#826): what it proved
            lines.append(f"{head}: {candidate.label}: {money(row.total)} in all (start {start} + crafting {money(row.mean_remaining or 0.0)}{proved})")
        return _plain("Start", *lines)

    def unpriced_field(self) -> Field | None:
        """The goal card's "Start items with no price" field (#354): each start the planner could buy and has no price for, with the price under which
        it beats this plan (its break-even); None when there is none."""
        if self.plan.starts is None:
            return None
        rows = [row for row in self.plan.starts.considered if row.unpriced]
        return _plain(UNPRICED, *(f"{row.candidate.label}: {break_even_words(row)}" for row in rows), tone="warn")

    def proof_field(self) -> Field | None:
        """The goal card's "Proof" field: the planner's one proof sentence (`planner.proof_words`, OR-59), the same as the text report's and the
        JSON's; None for a given route."""
        if self.inp.label != PLANNER_LABEL:
            return None
        words = proof_words(self.plan, self.inp.guide, recorded=self.inp.guide_recorded, completed=self.inp.guide_completed)
        return _plain(PROOF, words.sentence, tone="" if words.case == PROOF_PROVED else "warn")

    @property
    def proof(self) -> Proof | None:
        """How far the planner proved its own plan (`_route_proof`, #1161); None for a given route, which says its own limits."""
        return proof_of(self.plan) if self.inp.label == PLANNER_LABEL else None

    def limit_line(self, limit) -> Line:
        """A limit of the goal card: the planner's in the page's words of its proof (`_route_proof`), a given route's as it is; either with the
        planner's own words said as a player reads them (`_limit_words`, #893, #1514)."""
        return said_line(limit, limit_line) if self.proof is None else planner_limit_line(self.plan, limit)

    def not_near_best(self) -> str:
        """The note of a walked plan (`walked`): `NOT_NEAR_BEST`, or `NOT_NEAR_BEST_UNDER_GUIDE` when the plan costs less than the guide's route
        the page compares it with (its cost as the proof sentence counts it: the start item and the mean, `proof_words`)."""
        guide, plan = self.inp.guide, self.plan
        cost = plan.start_price.chaos + (plan.risk.mean.value if plan.risk is not None else plan.craft_mean)
        if guide is not None and math.isfinite(guide) and math.isfinite(cost) and round(cost, 2) < round(guide, 2):  # as the proof sentence rounds (checker)
            return NOT_NEAR_BEST_UNDER_GUIDE
        return NOT_NEAR_BEST

    def walked(self) -> bool:
        """Whether the planner's own plan is one its search walked to and was stopped on (a `REACHED` limit, #1142); a given route never is."""
        return self.inp.label == PLANNER_LABEL and any(limit.kind == REACHED for limit in self.plan.limits)

    def implicit_lines(self) -> list[str]:
        """When the target asks no implicit of a base that has one (fixed, or a Talisman's random one): the plan keeps whatever implicit the
        item has (#1651: R17's guide spends steps 2 and 3 on the Talisman's implicit, and the page said nothing of it)."""
        asked = getattr(self.plan, "asked_target", self.plan.target)
        if asked.implicits:
            return []
        base = self.data.base_items[self.ab.base_id]
        if "talisman" in base.tags:
            return ["not asked: a Talisman's implicit is random, and the plan keeps whatever implicit the start Talisman has"]
        if base.implicits:
            return [f"not asked: the base's own implicit ({', '.join(self._implicit_text(mod_id) for mod_id in base.implicits)}) stays as it is"]
        return []

    def _implicit_text(self, mod_id: str) -> str:
        mod = self.data.mods.get(mod_id)
        return mod_text(mod) if mod is not None and mod.text else mod_id

    def divine_line(self, uses: tuple[PriceUse, ...]) -> list[str]:
        """The Divine Orb's rate the page's Divine figures are in (the Mean, 9 runs in 10), with its source, when no step buys one (then its
        line is already there): "(12 Divine)" was said with no rate on R17, R24 and R14 (#1651, #891)."""
        if any(use.name == DIVINE_ORB for use in uses):
            return []
        prices = self.plan.prices
        entry = prices.prices.get(DIVINE_ORB)
        provenance = None if entry is None else provenance_of(entry, prices)
        if provenance is None or provenance.depth is None:  # the file's rate, as `price_uses` lists a Divine Orb it holds no recorded row for
            use = PriceUse(DIVINE_ORB, prices.chaos_per_divine, f"{RATE_WORDS}, {prices.league}, {prices.fetched_at:%Y-%m-%d}", None, None, ())
        else:  # its row's source and depth; no step buys one, so no mark of a purchase applies (the rate only converts the page's figures)
            use = PriceUse(DIVINE_ORB, prices.chaos_per_divine, provenance.words, provenance.depth, None, (), None, supply_words(provenance))
        return [f"{use_line(use)}; the Divine figures of this page are at this rate"]

    def goal_card(self) -> GoalCard:
        plan, risk = self.plan, self.inp.risk
        shift, divine = plan.start_price.chaos, plan.prices.chaos_per_divine

        def total(value: float) -> str:
            return f"{money(value + shift)} ({_divine(value + shift, divine)})"

        mean = total(risk.mean.value) if math.isfinite(risk.mean.value) else (GAPS if self.inp.reasons else NEVER)
        said = not_shown(risk, risk.p90)  # the sentence of the text report, its own cause first (M7, #512)
        p90 = said if said is not None else f"{total(risk.p90.value)} or less" if math.isfinite(risk.p90.value) else "no finish in 9 runs of 10"
        success = risk.success_probability.value
        interval = self.inp.interval
        uses = self.named_uses(self.price_uses())  # each price the policy buys with, its source and marks (#616, OR-7, OR-23)
        if interval is None:  # the rules are said once, with the steps that read them ("Rules taken on trust", `trust_lines`): here the prices (#1952)
            inputs = approximate_inputs(plan, self.inp.policy, self.data, uses)
            approximate = approximate_page_lines(tuple(item for item in inputs if item.claim.startswith(PRICE_CLAIM)))
            if any(not item.claim.startswith(PRICE_CLAIM) for item in inputs):
                approximate.insert(0, RULES_ABOVE)
            rule = ()
        else:  # the claims of every route the interval shows, each with its spread; the plan and its interval come first
            approximate = approximate_page_lines((*interval.approximate_inputs, *price_inputs(uses)))
            rule = tuple(_plain(label, *lines) for label, lines in interval.facts(divine))
        approximate = [plain_base_names(self.data, line) for line in approximate]  # a start item priced under a key with a base id is said by its game name (#553)
        fields = _fields(
            _plain("Route", shown_label(self.inp.label)) if self.route_field else None,
            self.proof_field(),
            self.start_field(),
            _plain("Start item mods", *start_mod_notes(self.data, plan.target.start_item), tone="warn"),  # a start mod of one source only (#2256)
            self.unpriced_field(),
            _plain("Mean", mean),
            _plain("Not shown near the best", self.not_near_best(), tone="warn") if self.walked() else None,
            _plain("9 runs in 10", p90),
            _plain("Success chance", chance_text(success)) if success < 1 - 1e-9 else None,
            *rule,
            _plain("Implicit", *self.implicit_lines()),
            _plain("Approximate inputs", *approximate, tone="warn"),
            _plain("Prices", f"league {plan.prices.league}, fetched {plan.prices.fetched_at:%Y-%m-%d}", *(plain_base_names(self.data, use_line(use)) for use in uses), *self.divine_line(uses)),
        )
        # the plan's limits are said in the planner's section (they already hold what its own steps cannot show); a given route says its own
        limits = plan.limits if self.inp.label == PLANNER_LABEL else flow_limits(self.chain)
        limits = spent_kinds_named(limits, (use.name for use in uses))  # a kind named by a currency a step pays with is named by its use (#983)
        limits = page_limits(limits, plan.target)  # fossil sets by their game names; socket methods apart on a target with no sockets (#1514)
        leaves_out = tuple(
            Field(group_words(group_title(group[0].kind, title) if self.proof is not None else title), tuple(self.limit_line(limit) for limit in group))
            for title, group in grouped(limits)
        )
        asked = getattr(plan, "asked_target", plan.target)  # the target as asked, its quality and implicit wishes with it (#1234)
        return GoalCard(fields, with_shown(card_of_target(self.data, asked, self.finished_start(), self.forced, self.reader.finished_either()), self.data, asked), leaves_out)


def _leaf_count(node) -> int:
    """The leaves of a requirement of the goal: one for a leaf, those of its members for a group (`Goal.leaves` is depth-first)."""
    return 1 if isinstance(node, Wanted) else sum(_leaf_count(member) for member in node.members)


def priced_lines(data: GameData, priced, supply: Mapping[str, PriceUse] | None = None, uses: float | None = None) -> list[str]:
    """What one use of a priced offer costs, by its parts, with the marks of a thin market's price (OR-8).

    Goods paid as another resource at a fixed price (`Action.stand_ins`) are named as the goods, marked as a stand-in with no supply known
    (#1597). With `supply` (the plan's priced resources, `price_uses`) and `uses` (the step's mean uses in a run), a part the plan buys more of
    in a run than its reading saw on the market says so: what this step buys, what the plan buys in all, and what the market showed (#1597)."""
    if not priced.parts:  # an unveil, a pick: it consumes nothing (the planner's epsilon is for its solver, not a price, #1442)
        return [FREE]
    stand_ins = priced.offer.action.stand_ins(data)  # a resource paid in place of goods no price list holds says what it is (#1518)
    lines = []
    for name, count_, chaos, _ in priced.parts:
        stand_in = stand_ins.get(name)
        if stand_in is None:
            lines.append(f"{count_} × {name} {money(chaos)}")
            continue
        from ._route_player import player_text  # the planner's words of a stand-in, as the facts card says them (one wording)

        lines.append(f"{stand_in.count} × {stand_in.goods} {money(chaos)}: approximate, {player_text(stand_in.why)}, and no supply is known")
    if len(priced.parts) > 1:
        lines.append(f"total {money(priced.cost)}")
    lines.extend(f"{name}: {mark}" for name, mark in priced.marks)  # OR-8: a part priced from a thin market carries its mark
    for name, count_, _, _ in priced.parts:
        use = (supply or {}).get(name)
        if use is None or name in stand_ins or uses is None or use.uses is None or use.depth is None:
            continue
        market, against = use.market()  # a hand-set price's search: its listings found, not the cheapest it averaged (#2117)
        if not math.isfinite(use.uses) or use.uses <= market:  # a count that could not be computed says nothing of the market (#2004)
            continue
        here = count_words(uses * count_)
        if use.supply is not None and use.supply.startswith("at least "):  # a count at its cap: whether the market holds this many is not known (#930)
            lines.append(
                f"{name}: this step buys about {here} in a run, the plan about {count_words(use.uses)} in all, against {use.supply} in the "
                "market reading of its price: whether the market holds that many is not known; if it does not, you will pay more or wait for it to refill"
            )
            continue
        lines.append(
            f"{name}: this step buys about {here} in a run, the plan about {count_words(use.uses)} in all, against "
            f"{against} in the market reading of its price: more than the market showed on the day of the "
            "prices, so you will pay more or wait for it to refill"
        )
    return lines




# what an imprint and its restore do where the item keeps one imprint (#2119: the step of an imprint over one held is joined to the first, so its
# title no longer says that a new one replaces the old; crafter on R17's redrawn page: "nothing now says that a restore uses the imprint up")
IMPRINT_DOES = "Keeps a copy of the item as it is now (its imprint). The item keeps one imprint: a new one replaces the one it holds."
IMPRINT_RESTORE_DOES = "Brings the item back to its imprint, the copy made at the last imprint; the imprint is used up, so the item holds none after it."
IMPRINT_MADE = " (made at "  # what joins a restore to the steps that make its imprint (`_View.imprint_title`)
# an imprint made where the item already has one: the game makes a new imprint, the plan (one imprint held, ADR-0060) only ever restores the
# newest; never "replacing", which states the planner's cap as a game rule (#2003). The same purchase as the first (#1655 comment 1)
IMPRINT_REPLACING = " again (a new imprint; this route only ever restores the newest one)"
IMPRINT_LAST = " (the one you last made, at step "  # the same where several steps make the one imprint the item holds
FINISH_UNTIL = " until the "  # what joins a finish step's catalyst or orb to its goal in the row's title (`finish_title`)


def spend_kind(title: str) -> str:
    """The kind of step a row of `title` is in the block against the guide (`against_guide`): its title, without a finish step's goal and
    without the words that make an orb a start over's second (the orb's own kind, #1885)."""
    return title.split(FINISH_UNTIL)[0].split(SECOND_ORB)[0].split(IMPRINT_MADE)[0].split(IMPRINT_LAST)[0].split(IMPRINT_REPLACING)[0]  # a restore by its action, not by the steps of one route (R17)
OPEN_NOTE = (
    "the finished item may keep an open prefix or suffix: a further bench craft of the player's choice can fill it (guides often end so); "
    "the target asks for none, so the plan does not pay for one"
)
FINISH_NOTE = "once every mod is made: no step of the mods changes this, so it comes last and changes no step before it"


def catalyst_gain_words(item_level: int | None, uses: float, percent: int) -> str | None:
    """What one catalyst adds on this item and why the count is what it is (#1696 point 2: readers of R06 met "about 13.3" against the
    guide's 20). The gain law is the claim `catalyst.gain_formula_and_rounding` (`actions.catalyst.gain_law`); None without an item level."""
    if item_level is None:
        return None
    law = gain_law(item_level)
    mean = float(mean_gain(item_level))
    if len(law) == 1:
        points = law[0][0]
        gain = f"One catalyst adds {points} point{'s' if points != 1 else ''} of quality on an item of level {item_level}"
    else:
        (low, _), (high, chance) = law
        gain = (
            f"One catalyst adds {low} or {high} points of quality on an item of level {item_level} ({high} points on "
            f"{chance_text(float(chance)).lstrip('≈')} of uses, {mean:.2f} on average)"
        )
    if not math.isclose(float(expected_catalysts(item_level, percent)), uses, rel_tol=1e-9):
        return f"{gain}."  # the item starts with some quality: the count is from there, not from 0
    count_words = f"so {percent}% takes {count(uses).removeprefix('≈ ')} catalysts on average"
    if mean == 1.0:
        return f"{gain}, {count_words}."
    return (
        f"{gain}, {count_words}, not {percent}: a count of {percent} is one point a catalyst, the gain on an item of level 95 or more "
        "(the gain depends on the item level since patch 3.25)."
    )


def finish_title(step) -> str:
    """The title of a finish step's row: "Intrinsic Catalyst until the item has 20% Intrinsic quality" (#1234)."""
    goal = step.goal if step.kind == QUALITY else step.goal.removeprefix("the ")
    return f"{step.label} until the item has {goal}" if step.kind == QUALITY else f"{step.label} until the {goal}"


MAX_FOLDED = 200  # a limit names at most this many labels in its closed element; past it the page gives the count and the reason only (#1696)
BENCH_LABEL = "Bench craft "  # how an action label names a bench craft (`actions.bench`)


def limit_line(limit, why: str | None = None, guarantee: str | None = None) -> Line:
    """A limit as one line of the page: its first `SHOWN_LABELS` labels named, the rest in a closed "details" element (OR-13).

    A limit that leaves out more bench crafts than that is said as one short statement, `Not offered: 146 bench crafts, each because its mod
    counts toward no requirement, ...`, and every craft is in the closed element, by its mod (#991): the first three of 146 crafts tell a player nothing
    the count and the cause do not. `why` and `guarantee` replace the limit's cause and guarantee as the page says them (`_route_proof.page_words`).
    """
    labels = limit.labels
    reason = limit.reason() if why is None else why
    guarantee = limit.guarantee if guarantee is None else guarantee
    if len(labels) > SHOWN_LABELS and all(label.startswith(BENCH_LABEL) for label in labels):
        text = f"{limit.what}: {len(labels):,} bench crafts" + (f", each because {reason}" if reason else "") + f". {guarantee}"
        crafts = tuple(label.removeprefix(BENCH_LABEL) for label in labels)
        return Line(text, more=crafts if len(crafts) <= MAX_FOLDED else (), more_title="which crafts")
    # the planner's one sentence of a limit (`limit_text`), with the page's cause and guarantee: a stand-in guarantee is cut off and replaced
    text = limit_text(dataclasses.replace(limit, why=reason, names=(), guarantee=".", approximate=""), SHOWN_LABELS)
    more = more_labels(limit)
    if len(more) > MAX_FOLDED:  # a count and its reason say it: 1,793 fossil sets by name were most of R06's page (#1696 point 1)
        more = ()
    return Line(text[: -len(".")] + guarantee, more=more)


def planner_limit_line(plan: Plan, limit, proof: Proof | None = None) -> Line:
    """One of the planner's limits as its route's goal card says it (#1161): the rounds and the methods they did not finish in the page's own
    words, every other limit in the planner's sentence with its claim of cheapness said as the plan is proved (`_route_proof`)."""
    proof = proof_of(plan) if proof is None else proof
    own = page_line(limit, proof, plan)
    if own is not None:
        return own
    why, guarantee = page_words(limit, proof, plan)
    return said_line(limit, lambda limit: limit_line(limit, why, guarantee))


def _agree(value: float | None, other: float | None, shares: dict | None, others: dict | None) -> bool:
    """Whether two items are one kind (`_View.looks`): their costs to finish within `LOOK_VALUE_TOL` (relative) and the shares of their next
    results within `LOOK_SHARE_TOL` each; a figure the plan does not say on both sides agrees."""
    if value is not None and other is not None and not math.isclose(value, other, rel_tol=LOOK_VALUE_TOL):
        return False
    if shares is not None and others is not None:
        return all(abs(shares.get(key, 0.0) - others.get(key, 0.0)) <= LOOK_SHARE_TOL for key in shares.keys() | others.keys())
    return True


def said_line(limit, drawn) -> Line:
    """A limit's line (`drawn(limit)`) with the planner's own words said as a player reads them (`_limit_words`, #893, #1514): the two notes on
    what the route draws in the page's sentences, every other sentence and its labels with the planner's words replaced."""
    said = display_text(limit) or state_line_text(limit)
    if said is not None:
        return Line(said)
    line = drawn(limit)
    return dataclasses.replace(line, text=player_words(line.text), more=tuple(player_words(entry) for entry in line.more))


def build_section(
    inp: RouteInput,
    data: GameData,
    buy: BuyStep | None = None,
    *,
    prefix: str = "",
    anchor: str = "route",
    route_field: bool = True,
) -> RouteSection:
    """The goal card and the rows of one route; `prefix` goes before the row anchors (`s2` becomes `<prefix>s2`).

    The goal card names the route in a "Route" field unless `route_field` is False (the page has a heading with it).
    """
    _require_limits(inp.plan)
    view = _View(inp, data, buy, prefix, route_field)
    rows = [view.buy_row(final=not view.flow.steps and not view.finishing)]
    rows += [view.reader.at_step(step.number, view.step_row, step) for step in view.flow.steps]  # each row's lines as at its step (#1778)
    rows += view.finish_rows()
    goal = view.goal_card()
    base = view.any_base()
    if base is not None:  # the start is priced as any base of its kind: no card promises the planned base's name or implicit (#937)
        rows = [
            dataclasses.replace(
                row,
                after=_any_base(row.after, base),
                branches=tuple(dataclasses.replace(b, card=_any_base(b.card, base)) for b in row.branches),
                kinds=tuple(dataclasses.replace(k, card=_any_base(k.card, base)) for k in row.kinds),  # an imprint's kinds too (#2058)
                outcomes=tuple(
                    dataclasses.replace(
                        o,
                        card=None if o.card is None else _any_base(o.card, base),
                        looks=tuple(dataclasses.replace(look, card=_any_base(look.card, base)) for look in o.looks),  # each kind's card too (#1725)
                    )
                    for o in row.outcomes
                ),
            )
            for row in rows
        ]
        goal = dataclasses.replace(goal, target=_any_base(goal.target, base))
    return RouteSection(shown_label(inp.label), goal, tuple(rows), anchor, player_top(view, rows))


def _any_base(card: ItemCard, base: tuple[str, str]) -> ItemCard:
    """`card` with the planned base (`base[0]`) named as any base of its kind (`base[1]`) and no implicit: the bought base may be another."""
    if card.name != base[0]:
        return card
    return dataclasses.replace(card, name=base[1], implicits=())


# --- the page ------------------------------------------------------------------------------------------------


def _trade_stats(cache_dir: Path | None) -> TradeStats | None:
    """The trade site's stat list from the cache the prices code keeps, else (none there, or a damaged one) the list that ships with the
    package (#1716: a page built where no price was fetched still filters the start item's mods); None when neither can be read."""
    if cache_dir is not None:
        try:
            document = json.loads((cache_dir / "trade" / "stats.json").read_text(encoding="utf-8"))
            return parse_trade_stats(document.get("stats"))
        except (OSError, ValueError, AttributeError):
            pass  # no list in the cache, or a damaged one: the shipped list
    try:
        return recorded_trade_stats()
    except (OSError, ValueError, KeyError):
        return None


def _row_key(row: StepRow) -> tuple:
    """What a row says, without where it links: two rows with the same key can be the same step."""
    return (row.title, tuple((f.label, tuple(line.text for line in f.lines)) for f in row.fields), row.after, row.branches, row.kinds)


def _targets(row: StepRow, prefix: str) -> list[int | None]:
    """The row number each line of the row links to (None for a line with no link to a row of its section)."""
    found: list[int | None] = []
    for f in row.fields:
        for line in f.lines:
            local = line.href is not None and line.href.startswith(f"#{prefix}s")
            found.append(int(line.href[len(prefix) + 2 :]) if local else None)
    return found


def _same_steps(policy: RouteSection, given: RouteSection, prefix: str) -> dict[int, StepRow]:
    """Given row number -> the planner's row it repeats: same words and the same continuation.

    Two rows are the same step with the same continuation when they say the same and every link of the given row goes
    to a row that is itself the planner's row the planner's link goes to (found by dropping, until nothing changes, the
    pairs whose links part ways). `merge_sections` asks this to tell a route that is the planner's, one for one, and
    to pair a row with the planner's row that continues alike when several say the same words.
    """
    by_number = {row.number: row for row in policy.rows}
    candidates: dict[int, StepRow] = {}
    for row in given.rows:
        for other in policy.rows:
            if _row_key(row) == _row_key(other):
                candidates[row.number] = other
                break
    changed = True
    while changed:
        changed = False
        for number, other in list(candidates.items()):
            mine = _targets(next(r for r in given.rows if r.number == number), prefix)
            theirs = _targets(other, "")
            for here, there in zip(mine, theirs, strict=True):
                if here is None and there is None:
                    continue
                if here is None or there is None or candidates.get(here) is not by_number.get(there):
                    del candidates[number]
                    changed = True
                    break
    return candidates


def _same_words(policy: RouteSection, given: RouteSection, alike: dict[int, StepRow], prefix: str) -> dict[int, StepRow]:
    """Given row number -> the planner's row that says the same words, whatever follows it (OR-19: only the steps that differ).

    A row of `alike` (same continuation too) keeps its pair; any other given row is paired with the first planner's
    row of the same words. Where such a row goes on differently is said by `_parting`, not by drawing the row again.
    The pair must link from the same lines (`linked`): `_parting` says where a link of the given row lands, and has no
    words for a line that links in one row only.
    """

    def linked(row: StepRow, prefix: str) -> list[bool]:
        return [target is not None for target in _targets(row, prefix)]

    shared: dict[int, StepRow] = {}
    for row in given.rows:
        if row.number in alike:
            shared[row.number] = alike[row.number]
            continue
        for other in policy.rows:
            if _row_key(row) == _row_key(other) and linked(row, prefix) == linked(other, ""):
                shared[row.number] = other
                break
    return shared


def _parting(given: RouteSection, shared: dict[int, StepRow], prefix: str) -> dict[int, list[Line]]:
    """Given row number -> a line per place the shared row goes on to that the planner's row does not go on to.

    The planner's row is drawn with the planner's links. A link of the given row that lands elsewhere (on a row of the
    given route's own, or on another of the planner's rows) is kept here, so the follow-up that differs stays linked.
    """
    by_number = {row.number: row for row in given.rows}
    found: dict[int, list[Line]] = {}
    for number, there in shared.items():
        seen: set[str] = set()
        pairs = zip(_targets(by_number[number], prefix), _targets(there, ""), strict=True)
        for here, theirs in pairs:
            if here is None:
                continue
            landing = shared.get(here)
            if landing is not None and landing.number == theirs:
                continue
            if landing is None:
                line = Line(f"after step {number} this route goes on to its own", f"#{by_number[here].anchor}", f"step {here}")
            else:
                line = Line(f"after step {number} this route goes on to the planner's", f"#{landing.anchor}", f"step {landing.number}")
            if line.href not in seen:
                seen.add(line.href)
                found.setdefault(number, []).append(line)
    return found


AGAINST_GUIDE = "Against the guide's route"
START_SPEND = "the start item (step 1 and every restart)"  # "row" names a list row (#2205, crafter)
SHOWN_DIFFERENCES = 3  # the kinds of step named one by one; the rest is one line
SAME_COST = 0.01  # under this share of the guide's cost apart, the two routes cost the same and no step is named
# what was added to the guide's words to price them, said in the block (#1584 point 4; crafter on R04 and R17: no "route file", no "restart")
RESTART_READING = "its steps as written do not finish on this item: priced with a new item bought wherever its words stop"


@dataclass(frozen=True)
class GuideBeside:
    """The guide's route of a reference craft priced on the plan's model, for a page that draws no given route: the page says the plan's cost
    against it in one block near the top (#1584). `judged` is the plan the route was evaluated on (`judged_on`), `given` its evaluation, or
    None when only the route file's recorded figure is known; `reading` says what was added to the guide's words to price it ("" for none).
    `refused` says, in a player's words, why the guide's route could not be priced on the plan (#1699): the block then says that instead of a
    comparison, beside the figure the route file records when it records one (`figure`; `route` and `given` are then None)."""

    judged: Plan
    route: Route | None
    given: RouteResult | None
    reading: str = ""
    recorded: bool = False  # the guide's cost is the route file's recorded figure (its rules do not finish), `given` priced them with a restart
    refused: str = ""
    figure: float | None = None  # with `refused`: the figure the route file records, or None
    completed: bool = False  # `route` is the reference's completed route (the guide's steps with steps added where its words stop, `reading`
    # COMPLETED_READING): the proof sentence marks its cost so, as it marks a recorded figure (#1677)

    def cost(self) -> tuple[float | None, bool]:
        """The guide's cost with the start item and whether it is the route file's recorded figure (`guide_figure`): the proof sentence says
        a recorded figure as recorded, whatever priced the steps of the block."""
        if self.route is None:
            return self.figure, self.figure is not None
        if self.recorded:
            return self.route.recorded_cost, True
        return guide_figure(self.judged, self.given, self.route)


def judged_on(plan: Plan, labels: tuple[str, ...], data: GameData, target: Target, prices=None) -> Plan:
    """The plan a given route naming `labels` is evaluated on: `plan` itself when it offers every one and starts from the target's own item,
    else the guide's own plan of those actions (`guide_plan`), as the benchmark judges the guide of a site plan (#1442) and the page command
    draws it (#1305); `prices` are the plan's own unless given. Raises `PlanError` (`NotModelled`) when the route names an action the model
    does not hold.

    `target` is the target as its file states it, never `plan.target`: the plan's own target is the one it searched, with the catalyst quality
    and the base implicit it leaves to a finish after the mods taken out (`_plan.py`, `_quality_finish`, `_implicit_finish`), so on it the
    guide's own plan never offers the catalyst or the orb its route names for them, and the route was refused as naming an unknown action
    (R17's "Intrinsic Catalyst", #1596)."""
    plain = plan.starts is None or plan.starts.chosen.key == "plain"  # the guide starts from the target's own item, not a vendor recipe's
    # a label that names the catalyst or the orb of one of the plan's finishes is read as that finish on the plan itself (#1234, `finish_labels`)
    if plain and set(labels) <= {priced.label for priced in plan.offers} | finish_labels(plan):
        return plan
    return guide_plan(data, target, plan.prices if prices is None else prices, labels)


PRICES_FIELD = "Prices"  # the goal card's field of every price the page uses
AFTER_EACH_USE = "After each use"  # the label of a step's list of what to look at after a use
THROWN_NAMED_MIN = 1e-4  # a wanted mod held on fewer than one in 10,000 of the step's uses is not named in its thrown note (#2116: R14 step 12
# named Attack Speed T1 held on ≈0.0012% beside the gems on ≈2.7%, read as the start over costing the Attack Speed)
FREE_SPEND = 0.005  # Chaos: a spend gap under half a hundredth of a Chaos is the planner's epsilon cost of a free step, not money (#2088)


def against_guide(planned: tuple[StepRow, ...], given: tuple[StepRow, ...] | None, figures: tuple[float, float] | None = None, reading: str = "") -> Field | None:
    """The block near the top of the page that says how the plan stands against the guide's route and where the two part (#1584, OR-46,
    OR-59): the two costs and their ratio, then the kinds of step whose spend differs most, the largest first, each by its name, its Chaos and
    its uses on either side; no reason is given beyond those numbers and names.

    A kind of step is a row title; the start item's row 1 and every restart are one kind, the buys of the start item. Each route's spend on a
    kind is the sum of its rows' step costs, so a route's kinds add up to its cost with the start item (`StepRow.cost`). `figures` (the plan's
    cost, the guide's) stand in when the guide's rows have no cost to split (a gap, a row that never finishes, or no rows: only the figure its
    file records): the block then says the two costs only. `reading` is what was added to the guide's words to price it. None when neither
    the rows nor `figures` give the two costs. Within `SAME_COST` of each other the two cost the same and no step is named."""

    def spend(rows: tuple[StepRow, ...] | None) -> tuple[dict[str, float], dict[str, float]] | None:
        found: dict[str, float] = {}
        uses: dict[str, float] = {}
        for row in rows or ():
            if row.cost is None or not math.isfinite(row.cost):
                return None  # a gap ("No action") or a row that never finishes: the route has no cost to split
            # a finish step's row is the kind of its catalyst or orb, as a guide's own row of it is titled (#1234)
            kind = START_SPEND if row.number == 1 or row.title.startswith("Restart") else spend_kind(row.title)
            found[kind] = found.get(kind, 0.0) + row.cost
            if kind != START_SPEND and row.uses is not None and math.isfinite(row.uses):
                uses[kind] = uses.get(kind, 0.0) + row.uses
        for row in rows or ():  # a start over in two orbs counts its second orbs, taken from that orb's own kind (#1912)
            if row.second is None:
                continue
            orb, moved = row.second
            kind = spend_kind(row.title)
            if orb not in found or orb == kind:
                continue
            found[kind] += moved
            left = found[orb] - moved
            if left > 1e-9 * max(found[orb], 1.0):
                found[orb] = left
                if orb in uses and row.uses is not None and math.isfinite(row.uses):
                    uses[orb] = max(uses[orb] - row.uses, 0.0)  # one second orb a use of the start over
            else:  # every one of its orbs was a start over's
                del found[orb]
                uses.pop(orb, None)
        return (found, uses) if found else None

    mine_rows, theirs_rows = spend(planned), spend(given)
    split = mine_rows is not None and theirs_rows is not None
    if split:
        (ours, our_uses), (theirs, their_uses) = mine_rows, theirs_rows
        mine, guide = math.fsum(ours.values()), math.fsum(theirs.values())
    elif figures is not None and all(math.isfinite(value) for value in figures):
        mine, guide = figures
    else:
        return None
    same = abs(mine - guide) <= SAME_COST * guide
    ratio = "the same cost, to within 1%" if same else f"{mine / guide:,.2f} times its cost" if guide > 0 else "the guide's route is free"
    lines = [Line(f"this plan {money(mine)}, the guide's route {money(guide)}{f' ({reading})' if reading else ''}: {ratio}")]
    if not split or same:
        return Field(AGAINST_GUIDE, tuple(lines))
    gap = {kind: abs(ours.get(kind, 0.0) - theirs.get(kind, 0.0)) for kind in set(ours) | set(theirs)}
    # a step that costs a player nothing (a draw's check, an unveil: the planner's epsilon) is no difference of spend (#2088, R13 step 2)
    kinds = sorted((kind for kind in gap if gap[kind] >= FREE_SPEND), key=lambda kind: (-gap[kind], kind))
    named, rest = kinds[:SHOWN_DIFFERENCES], kinds[SHOWN_DIFFERENCES:]

    def spent(kind: str, cost: dict[str, float], used: dict[str, float]) -> str:
        times = used.get(kind)
        said = count(times) if times else ""
        return money(cost[kind]) + (f" ({said} use{'' if said in ('1', '≈ 1') else 's'})" if times else "")  # "≈ 1 use" (#2115)

    for kind in named:
        here, there = ours.get(kind, 0.0) > 0, theirs.get(kind, 0.0) > 0
        if here and there:
            lines.append(Line(f"{kind}: this plan {spent(kind, ours, our_uses)}, the guide's route {spent(kind, theirs, their_uses)}"))
        elif there:
            lines.append(Line(f"the guide's route spends {spent(kind, theirs, their_uses)} on {kind}; this plan does not use it"))
        else:
            lines.append(Line(f"this plan spends {spent(kind, ours, our_uses)} on {kind}; the guide's route does not use it"))
    here, there = math.fsum(ours.get(kind, 0.0) for kind in rest), math.fsum(theirs.get(kind, 0.0) for kind in rest)
    if rest and (here or there):
        others = "the other kind of step that differs" if len(rest) == 1 else f"the other {len(rest)} kinds of step that differ"
        others += f" ({'; '.join(rest)})"  # each named (OR-15; crafter on R13, #1885: "the other 11 kinds" named none)
        lines.append(Line(f"{others}: this plan {money(here) if here else 'nothing'}, the guide's route {money(there) if there else 'nothing'}"))
    return Field(AGAINST_GUIDE, tuple(lines))


def cost_rows(inp: RouteInput, data: GameData, buy: BuyStep | None = None) -> tuple[StepRow, ...]:
    """The rows of a route with only what the block against the guide reads (`against_guide`): the number, the title, the step cost and the
    uses; no field, no branch, and every row with the start's card. The guide's route of a page that draws no section of it needs no more,
    and its whole section took R20 a quarter of an hour (#1584)."""
    view = _View(inp, data, buy, "g-", False)
    first = view.buy_row(final=False)
    rows = [replace(first, fields=())]
    for step in view.flow.steps:
        number = step.number + 1
        if step.action is None:
            rows.append(StepRow(number, "No action", (), first.after, view.anchor(number)))
            continue
        rows.append(StepRow(number, view.title(step.action, step), (), first.after, view.anchor(number), False, step.step_cost, (), step.uses))
    for at, step in enumerate(view.finishing):
        rows.append(StepRow(view.finish_row + at, finish_title(step), (), first.after, view.anchor(view.finish_row + at), False, step.value, (), float(step.uses)))
    return tuple(rows)


def with_block(section: RouteSection, block: Field | None) -> RouteSection:
    """`section` with `block` in its goal card right after the proof sentence (the first field when there is none): near the top (#1584)."""
    if block is None:
        return section
    fields = list(section.goal.fields)
    at = next((i + 1 for i, field in enumerate(fields) if field.label == PROOF), 0)
    fields.insert(at, block)
    return replace(section, goal=replace(section.goal, fields=tuple(fields)))


GUIDE_ONLY_PRICE = "; used only by the guide's route, priced for the comparison with it"


def with_guide_prices(section: RouteSection, data: GameData, uses: tuple[PriceUse, ...]) -> RouteSection:
    """`section` with the prices of the guide's route that its own price list lacks, each with its source and date, at the end of its
    "Prices" (#1943, OR-7): the block against the guide states the guide's spend on a currency the plan does not use, and a player checks
    that figure by its price, as he checks every price the plan buys. A page that draws the guide's route has them in its own section."""
    fields = list(section.goal.fields)
    at = next((i for i, field in enumerate(fields) if field.label == PRICES_FIELD), None)
    if at is None or not uses:
        return section
    listed = {line.text.split(":", 1)[0] for line in fields[at].lines}
    more = []
    for use in uses:
        if use.source == UNIT_WORDS:  # the Chaos Orb, the unit every price is in: no market, nothing to check
            continue
        text = plain_base_names(data, use_line(use))
        name = text.split(":", 1)[0]
        if name not in listed:
            listed.add(name)
            more.append(Line(text + GUIDE_ONLY_PRICE))
    if not more:
        return section
    fields[at] = replace(fields[at], lines=(*fields[at].lines, *more))
    return replace(section, goal=replace(section.goal, fields=tuple(fields)))


def merge_sections(policy: RouteSection, given: RouteSection, name: str) -> tuple[RouteSection, ...]:
    """The planner's section and the given route's: one when they are the same, else the given route's differing steps.

    When every row of the given route is one of the planner's, one for one and with the same continuation
    (`_same_steps`), the planner's section says so in a line and the given route has no section. Otherwise a row that
    says the same words as a planner's row (`_same_words`) is drawn once, in the planner's section: the given route's
    section keeps its differing rows only, lists the steps it shares with the planner (as links, with the planner's
    number; under a shared step that goes on differently, where this route goes on: `_parting`) and sends the links
    that pointed at a shared row to the planner's row. What the answer leaves out is the plan's, said once in the
    planner's section; the given section holds only what its own steps cannot show (`flow_limits`).
    """
    prefix = given.rows[0].anchor.removesuffix("s1") if given.rows else ""
    alike = _same_steps(policy, given, prefix)
    if len(alike) == len(given.rows) == len(policy.rows) == len({row.number for row in alike.values()}):
        head = (Field("Route", (Line(policy.title),)), Field("Given route", (Line(f"Same as the guide's route ({guide_name(name)})"),)))
        goal = replace(policy.goal, fields=(*head, *policy.goal.fields))
        return (replace(policy, goal=goal),)
    shared = _same_words(policy, given, alike, prefix)
    parting = _parting(given, shared, prefix)

    def redirect(line: Line) -> Line:
        if line.href is None or not line.href.startswith(f"#{prefix}s"):
            return line
        number = int(line.href[len(prefix) + 2 :])
        if number not in shared:
            return line
        there = shared[number]
        arrow = f"→ step {there.number}" if line.anchor else ""
        return replace(line, href=f"#{there.anchor}", anchor=arrow)

    rows = tuple(
        replace(row, fields=tuple(replace(f, lines=tuple(redirect(line) for line in f.lines)) for f in row.fields))
        for row in given.rows
        if row.number not in shared
    )
    same = Field(
        "Same as the plan",  # no planner word on a player's page (crafter on R13, #1885)
        tuple(
            line
            for n, there in shared.items()
            for line in (Line(f"step {n}: the plan's step {there.number}", f"#{there.anchor}"), *parting.get(n, ()))
        ),
    )
    goal = replace(given.goal, fields=(*given.goal.fields, same)) if shared else given.goal
    return policy, replace(given, goal=goal, rows=rows)


def write_route_page(
    path: Path,
    report: Report,
    data: GameData,
    *,
    route: Route | None = None,
    given: RouteResult | None = None,
    buy_spec: BuySpec | None = None,
    cache_dir: Path | None = None,
    guide: float | None = None,
    given_on: Plan | None = None,
    guide_recorded: bool = False,
    beside: GuideBeside | None = None,
    recipe: RecipeView | None = None,
) -> Path:
    """Write the route view of `report`'s plan to `path` (and of the given route, stacked below) and return `path` (`route_page`)."""
    page = route_page(
        report, data, route=route, given=given, buy_spec=buy_spec, cache_dir=cache_dir, guide=guide, given_on=given_on, guide_recorded=guide_recorded, beside=beside,
        recipe=recipe,
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(page, encoding="utf-8", newline="\n")
    return path


def route_page(
    report: Report,
    data: GameData,
    *,
    route: Route | None = None,
    given: RouteResult | None = None,
    buy_spec: BuySpec | None = None,
    cache_dir: Path | None = None,
    guide: float | None = None,
    given_on: Plan | None = None,
    guide_recorded: bool = False,
    beside: GuideBeside | None = None,
    recipe: RecipeView | None = None,
) -> str:
    """The route view of `report`'s plan (and of the given route, stacked below) as one self-contained HTML page: the page
    `write_route_page` writes and the website serves (#961).

    The page makes no request: the trade link is built from `buy_spec` and the stat list in
    `<cache_dir>/trade/stats.json` when that exists, else the list that ships with the package (#1795). `guide` is the guide's route's cost with the start item when no given route is drawn (the
    benchmark's figure of it, or the figure a reference craft's route file records, `_reference_guide`): the proof sentence says the plan's cost
    against it, and `guide_recorded` says it is the recorded figure (#1596); a given route's own cost takes its place. `given_on` is the
    plan the given route was evaluated on when it is not `report.plan` (the guide's own plan of its actions, `guide_plan`, #1305). `beside`
    is the guide's route of a reference craft priced on the plan's model when no given route is drawn (`reference_beside`): its cost takes
    the place of `guide`. Either way the goal card says the plan's cost against the guide's and the steps where the two part, right under the
    proof sentence (`against_guide`, #1584); with no guide (a site user's own target) it says nothing of a guide. `recipe` is the short recipe
    the planner gave beside the plan (`_route_recipe.page_recipe`, #2094): the page opens with it and the full plan sits closed below it, or
    with the sentence that there is none above the open plan; None draws the page as before.
    """
    ask(fresh=True)  # the report's memory net, read at the page's start (#1381)
    plan = report.plan
    buy = None
    if buy_spec is not None:
        searchable = [mod for mod in data.mods.values() if mod.text]  # a mod with no text (a veiled one) cannot be searched by
        searched = plan.start_price.searched  # a start priced as a wider item: the step names and links what was priced (#937, OR-7)
        spec = buy_spec if searched is None else searched_spec(buy_spec, searched)
        if searched is None and reforged_start(data, plan) is not None:  # the link finds the Normal or Rare one the step says to buy (#1673)
            spec = link_spec(spec)
        buy = buy_step(spec, plan.prices.league, searchable, _trade_stats(cache_dir), searched)
    stacked = route is not None and given is not None  # then each section has a heading with its route's name
    judged = plan if given_on is None else given_on
    recorded = guide_recorded
    reading = ""
    completed = False
    if given is not None:
        guide, recorded = guide_figure(judged, given, route)
    elif beside is not None:
        guide, recorded = beside.cost()
        reading = beside.reading
        completed = beside.completed
    policy = build_section(route_input(plan, report.interval, guide, recorded, completed), data, buy, anchor="policy", route_field=not stacked)
    drawn = None
    if route is not None and given is not None:
        drawn = build_section(given_route_input(judged, route, given), data, buy, prefix="g-", anchor="given", route_field=False)
    guide_rows = None if drawn is None else drawn.rows
    guide_uses: tuple[PriceUse, ...] = ()
    if drawn is None and beside is not None and beside.given is not None:  # the guide's rows, for the block only: the page draws no section of them
        guide_rows = cost_rows(given_route_input(beside.judged, beside.route, beside.given), data, buy)
        guide_uses = price_uses(beside.judged, beside.given.policy, solve_uses=False, chain=beside.given.chain)
    if guide is not None:
        cost = plan.start_price.chaos + (plan.risk.mean.value if plan.risk is not None else plan.craft_mean)  # the plan's cost as the proof sentence says it (`proof_words`)
        policy = with_block(policy, against_guide(policy.rows, guide_rows, (cost, guide), reading))
        policy = with_guide_prices(policy, data, tuple(use for use in guide_uses if use.name != plan.start_price.name))  # the start is the plan's (#1956)
    elif beside is not None and beside.refused:  # the guide's route could not be priced and its file records no figure: the block says why (#1699)
        policy = with_block(policy, Field(AGAINST_GUIDE, (Line(f"not compared with the guide's route: {beside.refused}"),)))
    sections = (policy,)
    if route is not None and given is not None and drawn is not None:
        sections = merge_sections(policy, drawn, route.name or Path(route.source).name)
    wider = any_base_words(buy) if plan.start_price.searched is not None else None
    if recipe is not None and buy is not None:  # the recipe's buy line links the same trade search as the full plan's buy step
        recipe = replace(recipe, buy_url=buy.url)
    if recipe is not None:  # and names the item that search and its price are of, with the full plan's figures a player acts on (#2260)
        recipe = with_start_row(recipe, policy)
    return render_page(Page(page_title(data, plan.asked_target, wider), sections, recipe))


def given_cost(plan: Plan, given: RouteResult | None) -> float | None:
    """The given route's mean cost with the start item, as the proof sentence compares the plan's with it; None with no route or no finite cost."""
    if given is None or given.risk is None or not math.isfinite(given.risk.mean.value):
        return None  # a route with a gap never finishes: it has no cost to compare with
    return plan.start_price.chaos + given.risk.mean.value


def guide_figure(plan: Plan, given: RouteResult | None, route: Route | None) -> tuple[float | None, bool]:
    """The guide's cost the proof sentence compares the plan's with, and whether it is the route file's recorded figure: the given route's own
    cost when its rules finish (`given_cost`), else the figure its file records (`recorded_cost`, #1596), else none."""
    walked = given_cost(plan, given)
    if walked is not None or route is None or route.recorded_cost is None:
        return walked, False
    return route.recorded_cost, True


def any_base_words(buy: BuyStep | None) -> str | None:
    """"Ring, any base" when the buy step's first line names no base type ("Rare, any ring base"), else None."""
    first = buy.accepts[0] if buy is not None and buy.accepts else ""
    marker = ", any "
    if marker not in first or not first.endswith(" base"):
        return None
    kind = first.split(marker, 1)[1][: -len(" base")]
    return f"{kind[:1].upper()}{kind[1:]}, any base"


def page_title(data: GameData, target: Target, wider: str | None = None) -> str:
    """The page's title: the item the route makes, as a player names it ("Elder Shaper Eternal Burgonet, item level 86"), never the target's
    file name (#893, #1442), with its wanted mods in short (`wanted_words`). A start bought as any base of its kind is named as the cards
    name it ("Ring, any base", #937)."""
    influences = " ".join(influence.value.title() for influence in sorted(target.influences))
    base = wider or data.base_items[target.base_id].name
    wanted = wanted_words(data, target)
    quality = [p.replace(" or more", "") for p in card_of_target(data, target).properties if "quality" in p]
    wanted = ", ".join(part for part in (wanted, *quality) if part)
    # the item and its mods in a player's words, once (#1709 rule 23)
    level = "item level " + str(target.item_level)  # in the title, not a price key
    return f"{influences + ' ' if influences else ''}{base} ({level})" + (f": {wanted}" if wanted else "")


def _titled(slot, tier: bool = True) -> str:
    """A wanted slot in the title: its short name, its tier ("T1", "T2 or better") and whether it is fractured or crafted (crafter, #1442)."""
    crafted = "crafted" in slot.marks or slot.note.split(", ")[0] == "crafted"  # a target's leaf only a crafted mod meets says it in its note (#1614)
    crafted = crafted and "crafted" not in short_mod(slot.text).lower()  # "Can have up to 3 Crafted Modifiers" says it already (crafter on R13)
    marks = [mark for mark, held in (("fractured", "fractured" in slot.marks), ("crafted", crafted)) if held]
    tier = f" {slot.note}" if tier and re.match(r"^T\d", slot.note or "") else ""  # a group's member is named without its tier, as before
    text = slot.text
    # a hybrid mod is named by each of its lines, as the game names it (#1625: R24's unveiled Movement Speed and Onslaught read "Movement Speed")
    name = " / ".join(short_mod(part) for part in text.split(" / ")) if " / " in text and not text.startswith("one of") and " or " not in text else short_mod(text)
    return f"{' '.join(marks) + ' ' if marks else ''}{name}{tier}"


def wanted_words(data: GameData, target: Target) -> str:
    """The target's wanted mods in short, in the order of its card: each wanted slot, then each group as "1 of A / B / C" (#893)."""
    card = card_of_target(data, target)
    names = [_titled(slot) for slot in (*card.implicits, *card.prefixes, *card.suffixes) if slot.tone == "wanted" and not slot.stands_for]
    for group in card.groups:
        need = re.match(r"at least (\d+) of", group.heading)
        names.append(f"{need.group(1) if need else 'some'} of {' / '.join(dict.fromkeys(_titled(member, tier=False) for member in group.members))}")
    return ", ".join(dict.fromkeys(names))
