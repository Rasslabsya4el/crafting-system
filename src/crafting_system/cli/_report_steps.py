"""The steps of the text report: the blocks of its tree are the steps of the route page (ticket #488, OR-18, OR-20).

A block is one player action: the item states on which the policy takes the same action, with the exact mixture of their chances and the
branches grouped by the step they lead to. They are made by the page's own code (`_route_view._View`, which reads `_route_flow`), never by a
second pass over the policy, so the report and the page cannot disagree: same steps, same numbers (a step is numbered as the page's row, whose
row 1 is the start item), same titles, same words for what a branch does to the item.

This module is the only reader of `_route_view` that `_report` needs. `_route_view` imports `_report`, so `_report.build_report` imports this
module when it is called and not at the top.
"""

import re

from crafting_system.abstraction import CompressedState
from crafting_system.data import GameData
from crafting_system.planner import Plan

from ._report import ReportStep, StepOutcome, state_parts
from ._report_net import ask
from ._route_player import _names
from ._route_view import RESTART, _View, finish_title, route_input

NO_ACTION = "no action"
ROWS_NAMED = 4  # an outcome names at most this many lines of its step's list; past it, how many (R17's step 7 has hundreds)
_ANCHOR = re.compile(r" → step \d+$")  # the page's link after a folded line; the line says its step already


def report_steps(plan: Plan, data: GameData) -> tuple[tuple[ReportStep, ...], dict[CompressedState, int]]:
    """One `ReportStep` for each step of the plan's policy, in the page's order (none when the start item already meets the target), and the
    page's row of every item state the policy reaches."""
    view = _View(route_input(plan), data, None, "", False)
    view.lists_branches = False  # the text report has no "Where the item goes" list: each outcome keeps its own words (#1526)
    steps = (*(_step(view, step) for step in view.flow.steps), *_finish_steps(view))
    return steps, {state: number + 1 for state, number in view.flow.step_of.items()}


def _finish_steps(view: _View) -> tuple[ReportStep, ...]:
    """The finish steps as the last blocks, numbered and titled as the page's last rows (#1234): the item every mod asked is on, what one use
    costs, the mean uses and their cost, and for a Blessed Orb the chance one use meets the roll."""
    found = []
    for at, step in enumerate(view.finishing):
        number = view.finish_row + at
        after = "" if at + 1 == len(view.finishing) else f"; next step {number + 1}: {finish_title(view.finishing[at + 1])}"
        outcomes = () if step.chance is None else (
            StepOutcome(float(step.chance), f"{step.goal}{after}"),
            *((StepOutcome(1 - float(step.chance), "not yet, this step again"),) if step.chance < 1 else ()),
        )  # fmt: skip
        found.append(
            ReportStep(
                number, _ascii(finish_title(step)), 1, "every mod asked is made", cost_parts=step.priced.parts, cost_marks=step.priced.marks,
                cost=step.priced.cost, uses=float(step.uses), step_cost=step.value, outcomes=outcomes,
            )  # fmt: skip
        )
    return tuple(found)


def _title(view: _View, number: int) -> str:
    """The title of the step with the flow number `number` (from 1), as the page's row is titled."""
    step = view.flow.steps[number - 1]
    return NO_ACTION if step.action is None else view.title(step.action, step)


def _step(view: _View, step) -> ReportStep:
    ask()  # the report's memory net (#1381)
    plan, data = view.plan, view.data
    number = step.number + 1
    items = len(step.states)
    item = _shared_parts(plan, data, step.states)
    if step.action is None:
        return ReportStep(number, "No action", items, item, reason=step.reason or "", acts=False, reached=step.reached)
    places, rows = _places(view, step)
    return ReportStep(
        number, _ascii(view.title(step.action, step)), items, item,
        cost_parts=plan.offer_of(step.action).parts, cost_marks=plan.offer_of(step.action).marks, cost=step.cost,
        stand_ins=tuple((name, held.goods, held.count) for name, held in plan.offer_of(step.action).offer.action.stand_ins(data).items()),
        uses=step.uses, step_cost=step.step_cost, never=step.never_finishes, reached=step.reached,
        outcomes=tuple(StepOutcome(edge.chance, _outcome(view, step, edge) + _rows_words(rows.get(id(edge), ()))) for edge in step.edges),
        places=places, tiers=_tiers(view, step),
    )  # fmt: skip


def _places(view: _View, step) -> tuple[tuple[str, ...], dict[int, tuple[int, ...]]]:
    """The route page's list of the step, "After each use", as lines of text (none where the items a use leaves go on to fewer than two
    steps besides the target: then each outcome's words tell them apart), and per edge (by `id`) the numbers of the list's lines that take
    its items (#1984). The outcome lines say what a use did to the item, as before (#1526); where one result a player sees goes on to
    several steps (R17's step 7: one loss sent to a restart, an Exalted Orb or a restore, told apart only by the imprint the item holds),
    the list says by what sign: the same rule as the page's, never a second one."""
    if step.action is None or not view.decisions(step):
        return (), {}
    restart = step.action.label == RESTART
    outcomes = view.outcomes(step, drawn=False)
    if not outcomes:
        return (), {}
    lines = view.after_lines(step, outcomes, view.sure(step.action) and not restart)
    texts = [_ascii(_ANCHOR.sub("", text)) for line in lines for text in (line.text, *line.more)]
    first = 2 if any(edge.kind == "goal" for edge in step.edges) else 1  # the target is the list's line 1 where a use can make it
    taken = [set(items) for items in view.decision_items(step)]
    rows = {}
    for edge in step.edges:
        if edge.kind != "goal" and edge.states:
            rows[id(edge)] = tuple(first + at for at, items in enumerate(taken) if not items.isdisjoint(edge.states))
    return tuple(texts), rows


def _tiers(view: _View, step) -> tuple[str, ...]:
    """OR-31: per wanted family the step can add, the chance of each tier, as the page's "Tier chances" says it (crafter on R17's step 11:
    the text never named the tier an Exalted Orb added)."""
    tiers = view.tier_field(step, step.action)
    return () if tiers is None else tuple(_ascii(line.text) for line in tiers.lines)


def _rows_words(rows: tuple[int, ...]) -> str:
    """Where the step's list says which items an outcome holds: its lines, or how many when they are many."""
    if not rows:
        return ""
    if len(rows) > ROWS_NAMED:
        return f" (which items: {len(rows)} lines of the list below)"
    return f" (which items: line{'s' if len(rows) > 1 else ''} {_names(map(str, rows))} of the list below)"


def _shared_parts(plan: Plan, data: GameData, states) -> str:
    """The parts of the line on an item that all of `states` have, in the order of the first (the whole line for one state)."""
    common = state_parts(plan, data, states[0])
    for state in states[1:]:
        if not common:
            break
        parts = set(state_parts(plan, data, state))
        common = [part for part in common if part in parts]
    return "; ".join(common)


def _ascii(text: str) -> str:
    """The page's words in the report's ASCII: the dot between a mod and its tier ("... Life · T1") is a comma."""
    return text.replace(" · ", ", ").replace("≈", "about ")


def _outcome(view: _View, step, edge) -> str:
    """What one branch of the step does, in the page's words, and the step it leads on to."""
    what, names_row = view.edge_phrase(step, edge)
    if edge.kind == "goal" and view.finish_row is not None:  # the mods are made: the finish steps follow (#1234)
        return _ascii(f"every mod asked; next step {view.finish_row}: {finish_title(view.finishing[0])}")
    if edge.to is None or edge.kind == "again":
        return _ascii(what)
    there = f"step {edge.to + 1}: {_title(view, edge.to)}"
    return _ascii(there if names_row else f"{what}; next {there}")  # a phrase that only names the step ("the item of step 4", "the item is given up: a new one is bought") is the step
