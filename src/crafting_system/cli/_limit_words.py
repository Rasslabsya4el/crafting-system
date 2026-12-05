"""The planner's limits in a player's words on the route page (#893, #1442, #1508, #1514; OR-13, OR-15).

The planner writes its limits once for every surface (the text report, the JSON, the page) and in its own terms: "the model has no rule",
"kinds the run's methods setting names", "states", "rounds", a fossil set named "Fossils Glyphic Fossil". The saved plans hold those
sentences as they were written, so the page says them in a player's words when it draws them, and changes nothing a limit claims:

* `page_limits` before the limits are grouped: a fossil set is named as the game names its fossils ("Glyphic Fossil + Frigid Fossil"),
  and on a target that asks for no sockets the socket methods the planner cannot use yet are said apart, as methods that could not help
  this target (#1514: "Jeweller's Orb, Orb of Fusing, Chromatic Orb ..." among the methods that leave the plan unproved);
* `group_words` the title of a group of limits;
* `display_text` and `state_line_text` the two notes on what the route draws, which speak of states, a tree and the model;
* `player_words` every other sentence: the model is the planner, a kind is a method, a state is an item along the route.

Only the page's words change: the text report and the JSON keep the planner's sentences.
"""

from __future__ import annotations

import dataclasses
import re

from crafting_system.planner import KINDS_NOT_BUILT as NOT_BUILT
from crafting_system.planner import LIMIT_DISPLAY as DISPLAY
from crafting_system.planner import FIRST_STAGE, SECOND_STAGE, STATE_LINE, Limit, kind_title

FOSSIL_SET = "Fossils "  # `actions.fossil.ApplyFossils.label`: the planner's name of a fossil set, before the fossils' game names
SOCKET_KINDS = ("jewellers-orb", "orb-of-fusing", "chromatic-orb", "bench-socket-count", "bench-socket-links", "bench-socket-colours")

GROUP_TITLES = {  # the planner's group title -> the page's
    "Methods offered only when the run's setting names them": "Methods this run was not set to use",
    "Methods this run's setting leaves out": "Methods this run was set not to use",
    "Methods this run's setting names only some actions of": "Methods this run was set to use only in part",
    "Methods the model cannot list for this item": "Methods the planner cannot work out on this item",
    "Actions the model has no rule for in some states": "Actions the planner cannot work out on some items of the route",
    "Methods searched in rounds": "How the methods were searched",
    "What a state line shows": "What an item card shows",
    "What is shown": "Items drawn together",
    "The first and the second time limit": "How long it searched",
}

_PHRASES = (  # (planner's words, page's words), in this order: the longer phrases before the words they hold
    ("kinds that are offered only when the run's methods setting names them", "left out of a run unless it is set to use them"),
    ("kinds the run's methods setting names single actions of: only the actions it names are offered", "this run was set to use only some actions of them: those its settings name"),
    ("kinds the run's methods setting does not name", "this run was set not to use them"),
    ("the run's methods setting", "the run's settings"),
    ("Among the kinds offered", "Among the methods offered"),
    ("among the kinds offered", "among the methods offered"),
    ("A kind left out could be cheaper.", "A method left out could be cheaper."),
    ("the model has no rule for them on this item", "the planner cannot yet work out what they do on this item"),
    ("the actions the model can list for this item", "the actions the planner can work out on this item"),
    ("the actions the model can apply in each state", "the actions the planner can work out on each item along the route"),
    ("An action the model has no rule for could make it cheaper.", "An action the planner cannot work out could make it cheaper."),
    ("Left out where the model has no rule", "Left out where the planner has no rule"),
    ("the model has no rule", "the planner has no rule"),
    ("The model has no rule", "The planner has no rule"),
)
_MODEL = re.compile(r"\b(T|t)he model\b")
_STATES = re.compile(r"\b(in|at) ([\d,]+) states?\b")  # a model gap's label "Chaos Orb in 1,280 states" (`_limits._states`)
_LOOKED = re.compile(r"it looked at the actions of ([\d,]+) of the ([\d,]+) states it found and built ([\d,]+) of the ([\d,]+) actions offered at them")
_ROUNDS_LOOKED = re.compile(r", after [\d,]+ rounds? and ([\d,]+) states looked at")  # the SOLVE limit (`_envelope_plan.envelope_limits`)
_CALCULATION = re.compile(r"stopped [\d,]+ steps of the calculation past it")  # `risk._regen.figures_words`: a count of the planner's own (#1528)
_REACH = re.compile(r"the plan has ([\d,]+) states that can be left and come back to, and the calculation takes at most ([\d,]+)")  # `_reach.reach_limit`
_GROUPS = re.compile(r"passes through ([\d,]+) states and the tree shows ([\d,]+) groups")
# the note of a plan the search walked to (`_envelope_plan.reached_limits`): its counts and a stage's share of the time are the search's own,
# not the run's (#1953: "(1 steps built this way)", "for 6 rounds", "the time limit of 23.4776 seconds was reached" beside the run's 10 minutes;
# #2069: "the count of the best possible cost", "anywhere near the best possible cost", "the methods this search held")
_REACHED = (
    (re.compile(r" \([\d,]+ steps? built this way\)"), ""),
    (re.compile(r"the search then looked for cheaper steps for [\d,]+ rounds? until it was stopped \([^()]*\)"), "the search then looked for cheaper steps until its time ran out"),
    (re.compile(r"the search was stopped before it looked for cheaper steps \([^()]*\)"), "its time ran out before it looked for cheaper steps"),
    (re.compile(r"the count of the best possible cost was stopped before it could order the steps"), "its time ran out before it could weigh the steps by their cost"),
    (re.compile(r"Not proved: that it is anywhere near the best possible cost\."), "Not proved: that it is near the cheapest plan."),
    (re.compile(r"no plan made of the methods this search held \(when the methods were searched in rounds, those of this plan's round\)"), "no plan made of the methods it searched with"),
)


def player_words(text: str) -> str:
    """A sentence of a limit with the planner's words said as a player reads them."""
    for planner, page in _PHRASES:
        text = text.replace(planner, page)
    text = _MODEL.sub(lambda match: f"{match.group(1)}he planner", text)
    text = _LOOKED.sub(lambda m: f"it weighed the actions on {m.group(1)} of the {m.group(2)} items it met along the way and built {m.group(3)} of the {m.group(4)} actions offered there", text)
    for pattern, said in _REACHED:
        text = pattern.sub(said, text)
    text = _ROUNDS_LOOKED.sub("", text)  # a count of the search's own items tells a player nothing (crafter on #2014's page, #2053)
    text = _CALCULATION.sub("stopped soon after", text)
    text = _REACH.sub("the route comes back to its steps too many ways for that chance to be worked out", text)
    text = _STATES.sub(lambda match: f"{match.group(1)} {match.group(2)} item{'' if match.group(2) == '1' else 's'} along the route", text)
    return fossil_name(text) if text.startswith(FOSSIL_SET) else text.replace(f" {FOSSIL_SET}", " ")


def fossil_name(label: str) -> str:
    """A fossil set by its fossils' game names: "Fossils Glyphic Fossil" is "Glyphic Fossil" (#1514)."""
    return label.removeprefix(FOSSIL_SET)


def group_words(title: str) -> str:
    """The page's title of a group of the planner's limits."""
    return GROUP_TITLES.get(title, player_words(title))


def display_text(limit: Limit) -> str | None:
    """The note on the groups the route draws (`_plan.lumped_limit`) with no state or tree; None for another limit."""
    if limit.kind != DISPLAY or not _GROUPS.search(limit.why):
        return None
    return (  # no count of the planner's items or groups: a player has no use for it (crafters on R06, R04, R08: planner words, #1528)
        "Items that cost the same to finish and go on the same way with the same chances are drawn as one card, shown by one of them. "
        "The odds and every cost figure are exact for them."
    )


def state_line_text(limit: Limit) -> str | None:
    """The note on what an item card names (`_plan.states_limit`), with no state or model; None for another limit."""
    if limit.kind != STATE_LINE:
        return None
    if limit.what.startswith("A state lists the other mods only as a count per side"):
        return (
            "An item card names the mods the target asks for; every other mod shows only as \"any mod\" or \"an unwanted mod\" on its side "
            "(\"any attack mod\" where the plan tells it apart by its tag), not by name. The odds and costs count every one of them. A card that "
            "stands for several items names a wanted mod, or a lower tier of one, only where every one of them holds it (\"one of A / B\" where "
            "each holds one of the two; \"a lower tier of A or empty\" where each holds it or nothing there), and a group of the target (\"at "
            "least 1 of\") under its sides where every one of them holds that many. Under a step whose list says where each item goes, the "
            "cards are the items of one row of the list, under that row's words: one card, or one per kind of item where the plan goes on "
            "with its items differently."
        )
    if limit.what.startswith("A state does not list the other mods"):
        return "An item card names only the mods the target asks for. The odds and costs do not depend on the others: no method of the route reads them."
    return None


STAGE_OPENINGS = ("It searched for ", "It found this plan in its first ")  # the openings of the run's time note (`stage_words`)
_STAGE_LIMITS = re.compile(r"first time limit of (?P<first>[\d,]+ (?:minutes|seconds))\b.*?second limit of (?P<second>[\d,]+ (?:minutes|seconds))")
_STAGE_COSTS = re.compile(r"(?P<after>[\d,]+\.\d+) Chaos, (?:against|no less than the) (?P<before>[\d,]+\.\d+) Chaos")
_STAGE_TOOK = re.compile(r"(?P<took>[\d,]+ (?:minutes|seconds)) in all$")


def stage_words(limit: Limit) -> Limit:
    """The record of the run's two time limits (#1712) as a player reads it (#1787: "the plan of the second time limit ... first time limit
    of 10 minutes ... 240 minutes" were planner's words to both readers of R13, and to readers of R04, R05, R06, R08, R09, R11, R13, R14,
    R17 on one code, `read13/tally.md`): how long the planner searched, the plan it held at its first limit and what came of searching on.
    The claim is the record's own: which plan is shown and the two costs. A record of another shape is kept as written."""
    if limit.what not in (FIRST_STAGE, SECOND_STAGE):
        return limit
    limits, took = _STAGE_LIMITS.search(limit.why), _STAGE_TOOK.search(limit.why)
    if limits is None:
        return limit
    first = limits["first"]
    costs = _STAGE_COSTS.search(limit.why)
    if took is None:  # the second search ended with no plan it could answer with, and its time is not recorded (`_entry.plan_target`)
        if limit.what != FIRST_STAGE:
            return limit
        what, why = f"It found this plan in its first {first}", "it searched on after them, and that search gave no plan, so this one is kept"
    else:
        what = f"It searched for {took['took']} in all"  # the group's title says what it is about: the line opens on the figure (checker)
        if limit.what == SECOND_STAGE and costs is not None:
            why = f"after its first {first} it held a plan of {costs['before']} Chaos, searched on, and found this one at {costs['after']} Chaos"
        elif limit.what == SECOND_STAGE:
            why = f"it had no plan after its first {first}, and found this one after"
        elif costs is not None:
            why = f"it found this plan in its first {first}, and searching on found none cheaper ({costs['after']} Chaos at best)"
        else:
            why = f"it found this plan in its first {first}, and searching on gave no plan"
    return dataclasses.replace(limit, what=what, why=why, guarantee="The plan shown is the least costly one it found.")


def page_limits(limits: tuple[Limit, ...], target) -> tuple[Limit, ...]:
    """The limits as the page groups them: fossil sets by their game names, the run's two time limits in a player's words (`stage_words`),
    and on a target that asks for no sockets the socket methods the planner cannot use yet said apart, as methods that could not help it
    (#1514)."""
    socket_titles = {kind_title(name) for name in SOCKET_KINDS}
    found: list[Limit] = []
    for limit in limits:
        limit = stage_words(limit)
        labels = tuple(fossil_name(label) for label in limit.labels)
        if labels != limit.labels:
            limit = dataclasses.replace(limit, labels=labels)
        if limit.kind == NOT_BUILT and getattr(target, "sockets", None) is None and any(label in socket_titles for label in limit.labels):
            kept = tuple(label for label in limit.labels if label not in socket_titles)
            sockets = tuple(label for label in limit.labels if label in socket_titles)
            if kept:
                found.append(dataclasses.replace(limit, labels=kept))
            found.append(
                Limit(
                    limit.kind,
                    "Not offered",
                    "methods the planner cannot use yet; each changes only the sockets, and the target asks for none",
                    "The plan is unaffected: none of them could help this target.",
                    labels=sockets,
                )
            )
            continue
        found.append(limit)
    return tuple(found)


__all__ = ["STAGE_OPENINGS", "display_text", "fossil_name", "group_words", "page_limits", "player_words", "state_line_text"]
