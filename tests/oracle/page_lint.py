"""The page lint: an independent judge of "does this route page keep the owner's page rules" (ticket #543, rebuild step 2d).

Why it exists. A page can break the owner's page rules and pass every test: R14's page had 87,272 steps and V01's 11 rows for 3
actions (audit #396, TESTS-20), because every test of the page compared the builder with itself. This module has no part of the
builder in it: it reads the rendered `.html` file with the standard library (`html.parser`), takes the text and the structure the
reader sees, and judges them against `docs/owner-rules.md`, group "The answer and the page" (OR-13 to OR-23 and OR-31). It imports
the standard library only, nothing from `crafting_system` (a test scans this file for that, as for the goal oracle).

What it reads on a page (the markup of the route page, learned from the page and not from its builder)
  * a `<section>` is one route; `div.rw` is a row; the first row is the goal card (`h3` "Route goal", the fields, and the part
    "What this answer leaves out") beside the target item card;
  * a later row is a step card (`div.cd#sN`, `h3` "N. Title", a grid `div.f` of `div.k` label and `div.v` / `div.vl` value, each
    value a list of `div` lines) beside the item card after the step (`div.nm` name, `span.pl` properties, `div.sd` caption
    "Prefixes" / "Suffixes", `div.s` slot whose class says the tone: `w` wanted, `m` a mod, `c` crafted, `a` "any mod or empty",
    `e` empty, `i` implicit; `span.n` its note, `span.b` its marks); a step with branches puts further item cards under captions.

The checks, one per rule that can be seen on a page. A check takes a `Page` and returns the list of faults it finds, each a
`Fault` that names the rule (`or_id`), the check and the place. `lint(page)` runs every check of `CHECKS`.

  OR-7   a price names its source and its marks  `check_price_source_shown`
  OR-13  a cut says what it still guarantees      `check_cut_guarantee`
  OR-14  a repeated card is a branch not cut      `check_no_repeated_card` (and `check_one_step_per_action`; the number and the size are #476's)
  OR-15  every mod line is in one format          `check_mod_format`, `check_bench_line_is_its_craft`, `check_group_printed_once`
  OR-16  every in-game step is shown              `check_no_hidden_step`
  OR-17  the bought item's other mods             `check_bought_item_not_empty`
  OR-18  one page step is one player step         `check_one_step_per_action`, `check_card_is_one_item` (a card is one item)
  OR-19  the same route is never shown twice      `check_route_not_twice`
  OR-20  a known mechanic is never a range        `check_no_range`
  OR-23  an unknown is marked approximate         `check_approximate_marked`, `check_no_dropped_for_price`
  OR-31  a step shows the chance of each tier     `check_tier_lines`, `check_tier_step_has_tier_line`

No page check for the rest of the group, and why: OR-21 (build on today's snapshot) and OR-22 (a rule names its source) are about
the registry of mechanics, which a page does not print; OR-26 (a defect is traced to its root) and OR-29 (open points become
issues) are about how a change is made. This lint is the "independent check" OR-26 asks for, and a test holds OR-29 (every known
fault of a page is an issue named in a strict `xfail`).

One check keeps a decision of the main chat and not a rule of the file: `check_no_internal_names` (#481 plain words, decided in #553):
no internal id on a page (a dotted claim id, a snake_case token, a `Metadata/` path, a ticket number, a base id in brackets). No rule of
`docs/owner-rules.md` says it, so the file is not touched; its faults carry `#481 and #553` where the others carry an `OR-n`.

The percentages a page prints are rounded (two significant digits, "≈0.93%"); a sum of them is judged within the rounding.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path

# --- the page as a tree --------------------------------------------------------------------------------------

_VOID = {"meta", "link", "br", "hr", "img", "input"}


@dataclass
class Node:
    tag: str
    attrs: dict[str, str]
    children: list[Node | str] = field(default_factory=list)

    @property
    def classes(self) -> set[str]:
        return set(self.attrs.get("class", "").split())

    def elements(self) -> Iterator[Node]:
        return (child for child in self.children if isinstance(child, Node))

    def walk(self) -> Iterator[Node]:
        yield self
        for child in self.elements():
            yield from child.walk()

    def text(self, skip: tuple[str, ...] = ()) -> str:
        """All the text under the node, a tag in `skip` left out."""
        parts = []
        for child in self.children:
            if isinstance(child, str):
                parts.append(child)
            elif child.tag not in skip:
                parts.append(child.text(skip))
        return "".join(parts)


class _Builder(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = Node("root", {})
        self.stack = [self.root]
        self.hidden = 0  # inside <style> or <script>: not page text

    def handle_starttag(self, tag, attrs):
        node = Node(tag, {key: value or "" for key, value in attrs})
        self.stack[-1].children.append(node)
        if tag in ("style", "script"):
            self.hidden += 1
        if tag not in _VOID:
            self.stack.append(node)

    def handle_endtag(self, tag):
        if tag in ("style", "script"):
            self.hidden -= 1
        for depth in range(len(self.stack) - 1, 0, -1):  # close the nearest open element of that name
            if self.stack[depth].tag == tag:
                del self.stack[depth:]
                return

    def handle_data(self, data):
        if not self.hidden:
            self.stack[-1].children.append(data)


def parse_tree(html: str) -> Node:
    builder = _Builder()
    builder.feed(html)
    builder.close()
    return builder.root


# --- the page as the reader sees it --------------------------------------------------------------------------


@dataclass(frozen=True)
class Line:
    text: str  # the text of the line, a closed "details" list not in it
    more: str = ""  # the text of its "details" (the entries a line does not name)
    href: str = ""  # the first link in the line


@dataclass(frozen=True)
class Slot:
    tone: str  # wanted, mod, crafted, any, empty, implicit
    text: str  # the mod text
    note: str  # the note after it (" · T2"), stripped of the dot
    marks: tuple[str, ...]


@dataclass(frozen=True)
class Item:
    name: str
    properties: tuple[str, ...]
    sides: tuple[tuple[str, tuple[Slot, ...]], ...]  # (caption, slots): "Implicit", "Prefixes", "Suffixes", ...
    caption: str = ""  # the caption above it when it is a branch

    @property
    def slots(self) -> list[Slot]:
        return [slot for _, slots in self.sides for slot in slots]

    @property
    def rarity(self) -> str:
        return next((p for p in self.properties if p in ("Normal", "Magic", "Rare", "Unique")), "")


@dataclass(frozen=True)
class Step:
    number: int
    title: str
    anchor: str
    fields: tuple[tuple[str, tuple[Line, ...]], ...]
    after: Item | None
    branches: tuple[Item, ...] = ()

    def lines(self, label: str) -> list[Line]:
        if label == "Note":  # a player's step says what an action does in "What it does" (#1709 rule 5): read with its notes
            return self._named(lambda name: name in ("What it does", "Note"))
        if label in _PLAYER_FIELDS and not any(name == label for name, _ in self.fields):  # the player's page (#1709): the same facts, other labels
            return _PLAYER_FIELDS[label](self)
        return [line for name, lines in self.fields if name == label for line in lines]

    def has(self, label: str) -> bool:
        return any(name == label for name, _ in self.fields) or bool(label in _PLAYER_FIELDS and _PLAYER_FIELDS[label](self))

    def _named(self, test) -> list[Line]:
        return [line for name, lines in self.fields if test(name) for line in lines]


def _cost_of_player(step: "Step") -> list[Line]:
    """A player's step says its cost in one line ("1 × Exalted Orb 1.36 c a use; ≈ 21.3 uses ..."): its price part."""
    return [Line(line.text.split(" a use", 1)[0], line.more, line.href) for line in step._named(lambda name: name == "Cost") if " a use" in line.text]


_PLAYER_FIELDS = {  # the old field of a step and how a player's page says the same (#1709 rules 5 and 6)
    "Chance per use": lambda step: step._named(lambda name: name == "After each use"),
    "Tier chances": lambda step: step._named(lambda name: name.startswith("Tier odds")),
    "Cost per use": _cost_of_player,
}


@dataclass(frozen=True)
class Route:
    anchor: str
    title: str
    goal: tuple[tuple[str, tuple[Line, ...]], ...]
    leaves_out: tuple[tuple[str, tuple[Line, ...]], ...]
    has_leaves_out_heading: bool
    target: Item | None
    steps: tuple[Step, ...]
    top: str = ""  # the text of the player's opening card ("In short", the usual path), when the page has one (#1709)

    def goal_lines(self, label: str) -> list[Line]:
        return [line for name, lines in self.goal if name == label for line in lines]


@dataclass(frozen=True)
class Page:
    title: str
    routes: tuple[Route, ...]
    text: str  # every text of the body, for the checks that read the page as a whole


LEAVES_OUT = "What this answer leaves out"
NOT_COVERED = "What this plan does not cover"  # its heading on the player's page (#1709)
_TONES = {"w": "wanted", "m": "mod", "c": "crafted", "a": "any", "e": "empty", "i": "implicit"}


def _line(node: Node) -> Line:
    href = next((el.attrs.get("href", "") for el in node.walk() if el.tag == "a"), "")
    more = " ".join(el.text().strip() for el in node.walk() if el.tag == "details")
    return Line(_squash(node.text(skip=("details",))), _squash(more), href)


def _squash(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _fields(grid: Node) -> tuple[tuple[str, tuple[Line, ...]], ...]:
    """The label and the lines of each pair `div.k`, `div.v` / `div.vl` of a grid."""
    found: list[tuple[str, tuple[Line, ...]]] = []
    label = None
    for child in grid.elements():
        if "k" in child.classes:
            label = _squash(child.text())
        elif ("v" in child.classes or "vl" in child.classes) and label is not None:
            found.append((label, tuple(_line(div) for div in child.elements() if div.tag == "div")))
            label = None
    return tuple(found)


def _slot(node: Node) -> Slot:
    tone = next((_TONES[c] for c in node.classes if c in _TONES), "")
    notes = [el for el in node.elements() if el.tag == "span" and "n" in el.classes]
    marks = tuple(_squash(el.text()) for el in node.elements() if el.tag == "span" and "b" in el.classes)
    text = _squash(node.text(skip=("span",)))
    note = _squash(" ".join(el.text() for el in notes)).strip(" ·").strip()
    return Slot(tone, text, note, marks)


def _item(card: Node, caption: str = "") -> Item:
    name, props = "", []
    sides: list[tuple[str, list[Slot]]] = []
    for child in card.elements():
        if "cap" in child.classes:  # the caption inside a result card (#1709 rule 7)
            caption = _squash(child.text())
        elif "nm" in child.classes:
            name = _squash(child.text())
        elif "pr" in child.classes:
            props = [_squash(el.text()) for el in child.elements() if el.tag == "span"]
        elif "sd" in child.classes or "gh" in child.classes:  # a side's caption, or the heading of a group (its own style)
            sides.append((_squash(child.text()), []))
        elif "s" in child.classes and sides:
            sides[-1][1].append(_slot(child))
    return Item(name, tuple(props), tuple((cap, tuple(slots)) for cap, slots in sides), caption)


def _is_item_card(node: Node) -> bool:
    return node.tag == "div" and "cd" in node.classes and any("nm" in el.classes for el in node.elements())


def _items_of(side: Node) -> tuple[Item | None, tuple[Item, ...]]:
    """The item card after a step, and the branch cards under it (a wrapper `div` holds them with captions)."""
    if _is_item_card(side):
        return _item(side), ()
    cards: list[Item] = []
    caption = ""
    for child in side.elements():
        if "sd" in child.classes and not _is_item_card(child):
            caption = _squash(child.text())
        elif _is_item_card(child):
            cards.append(_item(child, caption))
            caption = ""
    return (cards[0] if cards else None), tuple(cards[1:])


def _route(section: Node) -> Route:
    heading = next((_squash(el.text()) for el in section.elements() if el.tag == "h2" and _squash(el.text()) != NOT_COVERED), "")
    goal: tuple = ()
    leaves: tuple = ()
    leaves_heading = False
    target = None
    steps: list[Step] = []
    top = ""
    for row in (el for el in section.elements() if "rw" in el.classes):
        cards = list(row.elements())
        if not cards:
            continue
        head = next((el for el in cards[0].elements() if el.tag == "h3"), None)
        title = _squash(head.text()) if head is not None else ""
        if "go" in cards[0].classes:  # the player's page (#1709): "In short" and the finished item
            target = _items_of(cards[1])[0] if len(cards) > 1 else None
            top = _squash(cards[0].text())
            continue
        if head is None and "cd" in cards[0].classes:  # its facts card: every grid in it, the closed one of the price sources too
            goal = tuple(field for grid in cards[0].walk() if "f" in grid.classes for field in _fields(grid))
            continue
        if title == "Route goal":
            grid = next((el for el in cards[0].elements() if "f" in el.classes), None)
            goal = _fields(grid) if grid is not None else ()
            for extra in cards[0].elements():
                if extra.tag == "div" and any(_squash(el.text()) == LEAVES_OUT for el in extra.elements() if "sd" in el.classes):
                    leaves_heading = True
                    leaves = _fields(extra)
            target = _items_of(cards[1])[0] if len(cards) > 1 else None
            continue
        match = re.match(r"(\d+)\.\s*(.*)", title)
        if not match:
            continue
        grid = next((el for el in cards[0].elements() if "f" in el.classes), None)
        after, branches = _items_of(cards[1]) if len(cards) > 1 else (None, ())
        fields = _fields(grid) if grid is not None else ()
        for label in ("Goal", "Accepts"):  # a player's page keeps the planner's record of a step in attributes of its card (#1709 rule 5)
            said = cards[0].attrs.get(f"data-{label.lower()}")
            if said is not None:
                fields = (*fields, (label, tuple(Line(_squash(text)) for text in said.split("\n") if text.strip())))
        steps.append(Step(int(match.group(1)), match.group(2), cards[0].attrs.get("id", ""), fields, after, branches))
    covered = next((el for el in section.elements() if "nc" in el.classes), None)
    if covered is not None:  # "What this plan does not cover" (#1709 rule 4): one list, each line with what the answer still guarantees
        leaves_heading = True
        leaves = ((NOT_COVERED, tuple(_line(div) for div in covered.elements() if div.tag == "div")),)
    return Route(section.attrs.get("id", ""), heading, goal, leaves, leaves_heading, target, tuple(steps), top)


RECIPE_SECTION = "recipe"


def read_page(html: str) -> Page:
    """The page a reader sees, from the text of a rendered `.html` file.

    A page the lint cannot read (no route section, or no step in any of them: an empty file, a markup the lint does not know) raises
    `PageUnreadable`. A lint that read nothing would find no fault, and every check would pass on it."""
    root = parse_tree(html)
    title = next((_squash(el.text()) for el in root.walk() if el.tag == "title"), "")
    body = next((el for el in root.walk() if el.tag == "body"), root)
    # the short recipe's block above the full plan (`<section id="recipe">`, #2094, #2196) is the recipe command's text, not a route of the
    # plan: its steps are judged by the recipe's own tests (`tests/test_page_recipe_2094.py`), the route sections here
    routes = tuple(_route(section) for section in root.walk() if section.tag == "section" and section.attrs.get("id") != RECIPE_SECTION)
    if not any(route.steps for route in routes):
        raise PageUnreadable(f"the lint read {len(routes)} route(s) and no step from a page of {len(html)} characters")
    return Page(title, routes, _squash(body.text()))


class PageUnreadable(ValueError):
    """The page has no route with a step, so the lint cannot judge it."""


def read_page_file(path: Path) -> Page:
    return read_page(Path(path).read_text(encoding="utf-8"))


# --- the faults ----------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Fault:
    or_id: str  # the rule: "OR-18"
    check: str  # the check that found it
    where: str  # the place on the page: "step 3", "goal card"
    what: str  # what is wrong, in a line

    def __str__(self) -> str:
        return f"{self.or_id} {self.check} at {self.where}: {self.what}"


def _fault(or_id: str, check: Callable, where: str, what: str) -> Fault:
    return Fault(or_id, check.__name__, where, what)


# --- percentages ---------------------------------------------------------------------------------------------

_PERCENT = re.compile(r"(?P<approx>≈\s*)?(?P<sign>[<>]\s*)?(?P<num>\d[\d,]*(?:\.\d+)?)\s*%")


def percent_value(text: str) -> tuple[float, float] | None:
    """(value, half a unit of its last printed digit) of the first percentage in `text`, in percent; None when there is none."""
    match = _PERCENT.search(text)
    if not match:
        return None
    number = match.group("num").replace(",", "")
    decimals = len(number.split(".")[1]) if "." in number else 0
    value = float(number)
    slack = 0.5 * 10 ** (-decimals)
    if match.group("sign"):
        slack = max(slack, 0.1)  # "> 99.9%", "< 0.001%": a bound, not a value
    return value, slack


# --- OR-13: a cut says what it still guarantees --------------------------------------------------------------

_FIRST_SENTENCE = re.compile(r"^.*?[.)](?=\s+[A-Z]|$)")
GUARANTEE = re.compile(r"\b(the plan|the answer|the odds|the mean)\b", re.I)


def check_cut_guarantee(page: Page) -> list[Fault]:
    """OR-13: every line of the part "What this answer leaves out" says, after what is left out, what the answer still guarantees
    ("The plan is the cheapest among the kinds offered."), and a plan whose route or proof claims the cheapest has that part (R13's
    and R14's pages said "Cheapest policy of the planner" and named no kind left out; the claim is the "Proof" field's since #1161)."""
    faults = []
    for route in page.routes:
        route_says = [line.text for line in (*route.goal_lines("Route"), *route.goal_lines("Proof"))]
        if any("cheapest" in text.lower() for text in route_says) and not route.leaves_out and not route.has_leaves_out_heading:
            faults.append(_fault("OR-13", check_cut_guarantee, "goal card", f'"{route_says[0]}" with no part "{LEAVES_OUT}"'))
        for label, lines in route.leaves_out:
            for line in lines:
                rest = _FIRST_SENTENCE.sub("", line.text, count=1)
                if not GUARANTEE.search(rest):
                    faults.append(_fault("OR-13", check_cut_guarantee, f'"{LEAVES_OUT}", {label}', f"says what is left out and not what the answer still guarantees: {line.text[:100]}"))
    return faults


# --- OR-15: one format for a mod line ------------------------------------------------------------------------

_TIER_NOTE = re.compile(r"T\d+")
# The one shape of a note after a mod line: what the mod is (a tier, the tiers a line of several mods accepts: "T2 or better",
# "T1 to T3", "any tier"; crafted; the tier of the essence that forces it, "Shrieking essence", or the name of an essence with no
# tier word, "Essence of Horror" (OR-47, #895: an essence's mod is said by the essence, not by a tier of the ladder); essence only; a grade
# of an implicit; "a lower tier than asked" for the target), then how the target holds it ("at least 1 of 4", "in some" of the states the card shows).
_ESSENCE_TIERS = "Whispering|Muttering|Weeping|Wailing|Screaming|Shrieking|Deafening"  # the game's seven essence tiers, lowest first
_ESSENCE_NOTE = rf"(?:from the )?(?:(?:{_ESSENCE_TIERS}) essence|Essence of [A-Z][a-z]+)"  # "from the Shrieking essence" (#1709 rule 9)
_ESSENCE_SAID = re.compile(rf"^{_ESSENCE_NOTE}(?: or {_ESSENCE_NOTE})*$")
_NOTE_OK = re.compile(
    rf"^(?:T\d+ or better|T\d+ to T\d+|(?:T\d+, )*T\d+ or T\d+|T\d+|crafted|{_ESSENCE_NOTE}(?: or {_ESSENCE_NOTE})*|essence only|any tier|grade \d[^,]*|a lower tier than asked)?"
    r"(?:(?:^|, )(?:roll \d+ or more|a lower grade or roll than asked|unless an Eldritch implicit takes its place))*"  # an implicit's roll asked, how the items hold it (#1056)
    r"(?:,? ?(?:at least \d+ of \d+|in some))?"
    r"(?:,? ?shows [^,]+ at \d+% quality)?$"  # what the game shows of the mod under the catalyst quality the target asks (#1696)
)
_BAD_INSIDE_TEXT = re.compile(r"(^|[\s(])T\d+\b|\bTier \d+\b|\[[A-Za-z]+\d*\]")


def _mod_slots(page: Page) -> Iterator[tuple[Route, str, Slot]]:
    for route in page.routes:
        cards = ([("target card", route.target)] if route.target else []) + [
            (f"step {step.number} ({step.title})", card) for step in route.steps for card in ([step.after] if step.after else []) + list(step.branches)
        ]
        for where, card in cards:
            for slot in card.slots:
                if slot.tone in ("wanted", "mod", "crafted", "implicit"):
                    yield route, where, slot


def check_mod_format(page: Page) -> list[Fault]:
    """OR-15: every mod line is `<mod text>` and, after a dot, one note (`T2`, `crafted`, ...); the tier is never inside the text,
    a mod text never carries a tier, a mark or an id of its own."""
    faults = []
    for route, where, slot in _mod_slots(page):
        if not slot.text:
            faults.append(_fault("OR-15", check_mod_format, where, "a mod line with no text"))
        elif _BAD_INSIDE_TEXT.search(slot.text):
            faults.append(_fault("OR-15", check_mod_format, where, f"the note is inside the mod text, not after it: {slot.text!r}"))
        if not _NOTE_OK.match(slot.note):
            faults.append(_fault("OR-15", check_mod_format, where, f"a note that is not a tier (`T<n>`, `T<n> or better`, `T<a> to T<b>`), `crafted`, an essence's tier or `a lower tier than asked`: {slot.note!r} on {slot.text!r}"))
        if (slot.tone == "crafted" or slot.note.startswith("crafted")) and _TIER_NOTE.search(slot.note):
            faults.append(_fault("OR-15", check_mod_format, where, f"a bench-crafted mod with a spawn tier: {slot.text!r} {slot.note}"))
    return faults


_BENCH = re.compile(r"^Bench ?craft:\s*(.+)$", re.I)
_NOT_A_MOD = {"remove crafted mods"}  # a bench option that takes the crafted mods off and adds none


def check_bench_line_is_its_craft(page: Page) -> list[Fault]:
    """OR-15: a mod never shows a different mod's text. After a step "Benchcraft: <text>" the crafted line of the item card says
    exactly `<text>` (R05 drew a bench step with the Life craft's id and another mod's range)."""
    faults = []
    for route in page.routes:
        for step in route.steps:
            match = _BENCH.match(step.title)
            if not match or step.after is None or match.group(1).strip().lower() in _NOT_A_MOD:
                continue
            crafted = [slot.text for slot in step.after.slots if slot.tone == "crafted"]
            if match.group(1).strip() not in crafted:
                faults.append(_fault("OR-15", check_bench_line_is_its_craft, f"step {step.number} ({step.title})", f"the crafted line is {crafted}, the craft is {match.group(1)!r}"))
    return faults


_GROUP = re.compile(r"\bat least (\d+) of (\d+)\b", re.I)


def check_group_printed_once(page: Page) -> list[Fault]:
    """OR-15: a group "at least k of n" is printed once on a card, as one heading line with its members under it. The same
    "at least k of n" on several lines of one card, or in the note of a member line, is the group flattened into its members, each
    with a note (R05: "at least 1 of 4" on four lines)."""
    faults = []
    for route in page.routes:
        cards = ([("target card", route.target)] if route.target else []) + [(f"step {s.number} ({s.title})", s.after) for s in route.steps if s.after]
        for where, card in cards:
            groups: dict[tuple[str, str], int] = {}
            for caption, slots in card.sides:  # the heading of a group is the caption of the lines under it
                for match in _GROUP.finditer(caption):
                    groups[match.groups()] = groups.get(match.groups(), 0) + 1
                for slot in slots:
                    for match in _GROUP.finditer(f"{slot.text} {slot.note}"):
                        groups[match.groups()] = groups.get(match.groups(), 0) + 1
            for (k, n), lines in groups.items():
                if lines > 1:
                    faults.append(_fault("OR-15", check_group_printed_once, where, f"'at least {k} of {n}' is printed on {lines} lines, not once"))
                if int(k) > int(n) or int(n) < 2:
                    faults.append(_fault("OR-15", check_group_printed_once, where, f"'at least {k} of {n}' is not a group"))
    return faults


# --- OR-16: every in-game step is shown ----------------------------------------------------------------------

# What the game needs of the item an action is used on (a fact of the game, and the one reason a card above can show that a step is
# missing). Only the actions that the game refuses on a Normal or a Magic item are listed.
_RARE_ONLY = re.compile(r"^(Chaos Orb|Exalted Orb|Veiled Chaos Orb|Veiled Exalted Orb|Eldritch (Chaos|Exalted)|Fossil|Harvest reforge|Orb of Fracturing|Fracturing Orb)", re.I)
_MAKES_RARE = re.compile(r"(Alchemy|Essence|Buy|recipe|Restart|Recombinator)", re.I)


def check_no_hidden_step(page: Page) -> list[Fault]:
    """OR-16: a step the player does in the game is on the page. The item before a step is the item after each step that links to it
    (a page is a graph: a restart goes back to step 2, a branch to a later row); a step with no link to it follows the row above.
    A page hides a step when (a) an action the game allows on a Rare item only follows Normal or Magic cards, (b) a Normal card is a
    Rare one after a step that does not make an item rare (R08 and R09: the Alchemy between the bought boots and the fossil is on no
    page), or (c) an essence is used on Rare cards and no note says that it reforges the rare with no Scouring Orb. Each is judged
    when every card the step can follow says so."""
    faults = []
    for route in page.routes:
        links: dict[str, list[Step]] = {}
        for step in route.steps:
            for _, lines in step.fields:
                for line in lines:
                    if line.href.startswith("#") and step not in links.setdefault(line.href[1:], []):
                        links[line.href[1:]].append(step)
        for index, step in enumerate(route.steps):
            where = f"step {step.number} ({step.title})"
            before = [source.after for source in links.get(step.anchor, []) if source is not step and source.after is not None]
            if not before and index > 0 and route.steps[index - 1].after is not None:
                before = [route.steps[index - 1].after]
            rarities = {card.rarity for card in before}
            if before and rarities <= {"Normal", "Magic"} and _RARE_ONLY.match(step.title):
                faults.append(_fault("OR-16", check_no_hidden_step, where, f"{step.title!r} needs a Rare item and the card above is {sorted(rarities)}: a step is missing between"))
            if before and rarities == {"Normal"} and step.after is not None and step.after.rarity == "Rare" and not _MAKES_RARE.search(step.title):
                faults.append(_fault("OR-16", check_no_hidden_step, where, f"a Normal item becomes Rare by {step.title!r}: the step that makes it rare is missing"))
            if re.search(r"Essence", step.title) and before and rarities == {"Rare"}:
                note = " ".join(line.text.lower() for line in step.lines("Note"))
                if "scouring" not in note and "reforge" not in note:
                    faults.append(_fault("OR-16", check_no_hidden_step, where, "an essence on a rare item with no note that it reforges the rare with no Scouring Orb"))
    return faults


# --- OR-17: the bought item's other mods ---------------------------------------------------------------------


_GETS_THE_START_ITEM = re.compile(r"^(?:Buy|Restart)\b|\b(?:buy|buys|bought)\b", re.I)  # "Buy X", "Restart: buy X again", "Restart: the start item again"
_MADE_AT_THE_VENDOR = re.compile(r"\bvendor\b|^Vendor recipe", re.I)


def _gets_the_start_item(step: Step) -> bool:
    """The step buys the start item or goes back to it: by its title, or by its text (a trade search is a purchase)."""
    return bool(_GETS_THE_START_ITEM.search(step.title)) or step.has("Trade")


def _made_at_the_vendor(step: Step) -> bool:
    """A vendor recipe makes the item, it does not buy it: every mod of the made item is known, so an empty slot of it is empty."""
    return bool(_MADE_AT_THE_VENDOR.search(step.title)) or step.has("Recipe") or step.has("Hand the vendor")


def check_bought_item_not_empty(page: Page) -> list[Fault]:
    """OR-17: the item after a step that buys the start item is never drawn empty: a slot that is not the wanted mod reads "any mod or
    empty", not "empty" (the R10 page the owner rejected drew the bought boots empty). A step buys the start item when its title says
    "Buy ...", or "Restart ..." (R14's "Restart: buy Thicket Bow, ... again"; a restart of R10, R11 or R12 buys the Rare item with its
    fractured mod again, and an empty restart card is the same fault as an empty first card), or when it has a trade search. A bought
    Normal base has no mods, so it is empty and nothing is hidden (R04 buys one). A bought Magic or Rare item (R14 since #607 buys a
    Magic bow) has mods nobody knows, so none of its slots reads "empty". A restart buys the same item as the first purchase of the
    route, so it shows as many mod slots as that card: a restart card with fewer slots hides the empty ones. An item a vendor recipe
    makes (V01) is not bought: its mods are all known."""
    faults = []
    for route in page.routes:
        first_count = None
        for step in route.steps:
            if not _gets_the_start_item(step) or _made_at_the_vendor(step) or step.after is None or step.after.rarity == "Normal":
                continue
            where = f"step {step.number} ({step.title})"
            empties = [slot for slot in step.after.slots if slot.tone == "empty"]
            if empties:
                faults.append(_fault("OR-17", check_bought_item_not_empty, where, f"the bought item is drawn with {len(empties)} empty slot(s)"))
            count = sum(len(slots) for caption, slots in step.after.sides if caption in ("Prefixes", "Suffixes"))  # the item's own lines, not the list of what some items hold (#889)
            if first_count is None:
                first_count = (count, step.number)
            elif count < first_count[0]:
                faults.append(_fault("OR-17", check_bought_item_not_empty, where, f"the bought item is drawn with {count} mod slot(s) where step {first_count[1]} draws {first_count[0]}"))
    return faults


# --- OR-18: one page step is one player step -----------------------------------------------------------------


def check_one_step_per_action(page: Page) -> list[Fault]:
    """OR-18: no two steps of a route share the action, the goal and the accepts. States that take the same action are one step;
    what splits them (a chance, a detail the search does not track) is no reason for a second step (V01: 11 rows for 3 actions)."""
    faults = []
    for route in page.routes:
        seen: dict[tuple, Step] = {}
        for step in route.steps:
            key = (step.title, tuple(line.text for line in step.lines("Goal")), tuple(line.text for line in step.lines("Accepts")))
            if key in seen:
                faults.append(_fault("OR-18", check_one_step_per_action, f"step {step.number} ({step.title})", f"same action, goal and accepts as step {seen[key].number}"))
            else:
                seen[key] = step
    return faults


# --- OR-14: a branch that repeats another is cut -------------------------------------------------------------


def check_no_repeated_card(page: Page) -> list[Fault]:
    """OR-14: no two steps of a route are the same action ending on the same card, whatever their chances, goal or accepts say (R14's
    page had 87,272 steps, 65,433 of them the same Restart card). OR-14's other words, the number and the size of the steps, cannot be
    a rule of the lint: any number a lint set would be a cut-off (OR-12), and a page's numbers are measurements (R14: 14,742 steps on
    `main` after #70, 12 since #466). They are held by the measured bound of `test_the_page_stays_under_the_size_set_from_the_measurement`
    (#476). What a page can show of the pruning is that its steps are distinct: a state that only differs by a detail the search does not
    track, or by its chance, is the same step (OR-18), so it is never a second card of the same action. `check_one_step_per_action`
    asks it of the action, the goal and the accepts; this asks it of the action and the card it ends on. What counts as a repeat: the
    same title, the same card after the step and the same branch cards under it (`step.branches`, the cards for outcomes whose items
    differ from the main one). The branches are in the key because they are part of what the step shows of its result: two steps that
    land on different items are not two copies of one result, and calling them a repeat would be a guess about the search. A step split
    only by its goal or accepts is caught by `check_one_step_per_action`.
    """
    faults = []
    for route in page.routes:
        seen: dict[tuple, Step] = {}
        for step in route.steps:
            if step.after is None:
                continue
            key = (step.title, step.after, step.branches)
            if key in seen:
                faults.append(_fault("OR-14", check_no_repeated_card, f"step {step.number} ({step.title})", f"the same action ending on the same card as step {seen[key].number}"))
            else:
                seen[key] = step
    return faults


_BLEND = re.compile(r"\bonly on some of these items\b", re.I)


def check_card_is_one_item(page: Page) -> list[Fault]:
    """OR-18: an item card is one item a player can hold. A card that joins several items lists what only some of them hold as its
    "any mod" slots, never as a group under it ("only on some of these items, each in a slot marked any": R20 printed it 29 times, the
    crafter read the cards as blends of several items, #1675). What decides where an item goes is the step's own list, not the card."""
    faults = []
    for route in page.routes:
        cards = [(f"step {step.number} ({step.title})", card) for step in route.steps for card in ([step.after] if step.after else []) + list(step.branches)]
        for where, card in cards:
            for caption, slots in card.sides:
                if _BLEND.search(caption) or any(_BLEND.search(f"{slot.text} {slot.note}") for slot in slots):
                    faults.append(_fault("OR-18", check_card_is_one_item, where, "the card lists rows 'only on some of these items': a blend of several items"))
                    break
    return faults


# --- OR-19: the same route is never shown twice --------------------------------------------------------------


def _signature(step: Step) -> tuple:
    return (step.title, tuple(line.text for line in step.lines("Goal")), tuple(line.text for line in step.lines("Accepts")), tuple(line.text for line in step.lines("Chance per use")))


def check_route_not_twice(page: Page) -> list[Fault]:
    """OR-19: the guide's route is on the page once when it equals the plan's ("Same as the given route", one section) and only by
    the steps that differ otherwise. So no step of a later section is a step of the first (same action, goal, accepts and chance),
    and a page that says "Same as the given route" has one section."""
    faults = []
    said_same = any(("same as the given route" in line.text.lower() or "same as the guide's route" in line.text.lower()) for route in page.routes for line in route.goal_lines("Given route"))
    if said_same and len(page.routes) > 1:
        faults.append(_fault("OR-19", check_route_not_twice, "page", f"the page says the given route is the same and draws {len(page.routes)} sections"))
    if page.routes:
        first = {_signature(step) for step in page.routes[0].steps}
        for route in page.routes[1:]:
            twice = [step.number for step in route.steps if _signature(step) in first]
            if twice:
                faults.append(_fault("OR-19", check_route_not_twice, f"section {route.anchor}", f"steps {twice} are steps of the first section, drawn again"))
    return faults


# --- OR-20: a fully known mechanic is not a range ------------------------------------------------------------

_RANGE = re.compile(r"(?:between\s+)?≈?\s*\d[\d.,]*\s*%\s*(?:to|and|–|—|-)\s*≈?\s*\d[\d.,]*\s*%", re.I)


def check_no_range(page: Page) -> list[Fault]:
    """OR-20: a chance on the page is one number. Where nothing of the case is approximate (no "Approximate inputs" in the goal
    card) a chance line is never "x% to y%", "between x% and y%" or "x%-y%": the states that take the same action are one step
    with the mixture of their chances (V01 drew eight Regal rows between 0.88% and 0.95%)."""
    faults = []
    for route in page.routes:
        if route.goal_lines("Approximate inputs"):
            continue  # a case with an approximate input may print what it does not know
        for step in route.steps:
            for label in ("Chance per use", "On failure", "Accepts", "Goal"):
                for line in step.lines(label):
                    if _RANGE.search(line.text):
                        faults.append(_fault("OR-20", check_no_range, f"step {step.number} ({step.title})", f"{label}: a range, not a chance: {line.text[:100]}"))
    return faults


# --- OR-23: an unknown is estimated and marked approximate ---------------------------------------------------

_UNMARKED = re.compile(r"\b(APPROXIMATE|UNVERIFIED)\b")


def check_approximate_marked(page: Page) -> list[Fault]:
    """OR-23: what the planner estimates is listed in the goal card as "Approximate inputs", each line saying what is approximate and
    where the claim comes from ("statement Source: source."; a line may end with its "Spread: ..."); a claim that says APPROXIMATE or
    UNVERIFIED in its own words is not left in a step's text or on an item card (15 claims said so with no flag)."""
    faults = []
    for route in page.routes:
        for line in route.goal_lines("Approximate inputs"):
            if line.text.startswith(RULES_ABOVE):  # the rules are listed once, with their steps, under "Rules taken on trust" (#1952)
                continue
            statement, found, rest = line.text.partition(" Source: ")
            source = rest.partition(" Spread: ")[0].rstrip(".")
            if len(statement.split()) < 4:
                faults.append(_fault("OR-23", check_approximate_marked, "goal card", f"an approximate input that does not say what is approximate: {line.text[:100]}"))
            elif not found or len(source.split()) < 2:
                faults.append(_fault("OR-23", check_approximate_marked, "goal card", f"an approximate input that does not name its source: {line.text[:100]}"))
        for step in route.steps:
            for label, lines in step.fields:
                for line in lines:
                    found = _UNMARKED.search(line.text)
                    if found:
                        faults.append(_fault("OR-23", check_approximate_marked, f"step {step.number} ({step.title})", f"{label}: {found.group(0)} in the text of a step, not in the approximate inputs"))
    return faults


RULES_ABOVE = "The rules the plan takes on trust are under"  # the goal card's pointer to the facts card's list (`_route_view.RULES_ABOVE`)
_SOURCES = ("poe.ninja exchange", "poe.ninja daily rows", "poe.ninja stash overview", "poe.ninja, previous league", "poe.ninja, Standard", "poe.watch", "trade site, instant buyout", "hand price", "default price", "vendor upgrade recipe", "the unit every price is in", "the price file's Divine rate", "set by hand from trade listings", "a fixed price the planner sets")  # the unit and the rate: the Chaos Orb and a Divine Orb with no row of its own (#983); "vendor upgrade recipe": a lower essence tier priced as a third of the tier above (#885); always marked approximate; "set by hand from trade listings": the tests' price file sets the number by hand (#483)
_COST_LINE = re.compile(r"^\d+ × (?P<name>.+?) (?:≈ )?[\d.,]+ c(?:\s|$)")
_PLAIN_CURRENCY = ("Chaos Orb", "Divine Orb")
_MARKET_SOURCES = tuple(source for source in _SOURCES if source not in ("hand price", "set by hand from trade listings", "default price", "vendor upgrade recipe", "the unit every price is in", "the price file's Divine rate", "a fixed price the planner sets"))  # a price of these rests on trades or listings: a plain fact shows how many


_SUPPLY = r"(?:units behind it|listings seen that day|units listed|units traded that day)"  # the supply a reading saw, by what it counts (#1597)
_BEHIND = re.compile(r"(?P<depth>[\d,]+(?:\.\d+)?) " + _SUPPLY + r", the plan buys about (?P<uses>[\d,]+(?:\.\d+)?)")
_PRICE_INPUT = re.compile(r"^The price of (?P<name>.+?) is [\d.,]+ Chaos, an approximate input")


def check_price_source_shown(page: Page) -> list[Fault]:
    """OR-7: the goal card's "Prices" names where each price came from, and no price stands unmarked when it is not a plain fact (#616, #598).
    Every line after the league line says its source (the exchange, the trade site's instant buyout, a hand price, a previous league ...); a
    price of an earlier league or Standard, a price taken for a wider item, a price that shows no depth (its provenance is not recorded), and a price on fewer units than the plan buys ("N units behind it,
    the plan buys about M", N below M; the depth is said as the units behind it, the listings seen that day, the units listed or traded that day, #1597) say "approximate:" and have their line in "Approximate inputs" ("The price of X is ..."); a line in
    "Approximate inputs" about a price has its line in "Prices"; and every resource of a step's "Cost per use" has a line (R04's page printed
    "league Allflame, fetched 2026-10-31" and nothing else, #598)."""
    faults = []

    def fault(where: str, what: str) -> None:
        faults.append(_fault("OR-7", check_price_source_shown, where, what))

    for route in page.routes:
        priced = route.goal_lines("Prices")[1:]
        inputs = {found.group("name") for line in route.goal_lines("Approximate inputs") if (found := _PRICE_INPUT.match(line.text))}
        marked = set()
        for line in priced:
            name = line.text.partition(": ")[0]
            text = line.text
            if not any(source in text for source in _SOURCES):
                fault("goal card, Prices", f"a price that does not name its source: {text[:100]}")
            if "approximate:" in text:
                marked.add(name)
            else:
                if "previous league" in text or "Standard" in text:
                    fault("goal card, Prices", f"a price of an earlier league that is not marked approximate: {text[:100]}")
                if "taken for a wider item" in text:
                    fault("goal card, Prices", f"a price taken for a wider item that is not marked approximate: {text[:100]}")
                if any(source in text for source in _MARKET_SOURCES) and not re.search(_SUPPLY, text):
                    fault("goal card, Prices", f"a market price that shows no depth and is not marked approximate (its provenance is not recorded): {text[:100]}")
                behind = _BEHIND.search(text)
                if behind and float(behind.group("depth").replace(",", "")) < float(behind.group("uses").replace(",", "")):
                    fault("goal card, Prices", f"a price on fewer units than the plan buys that is not marked approximate: {text[:100]}")
        for name in sorted(marked - inputs):
            fault("goal card, Approximate inputs", f"{name} is marked approximate in Prices and is not among the approximate inputs")
        for name in sorted(inputs - {line.text.partition(": ")[0] for line in priced}):
            fault("goal card, Prices", f"{name} is an approximate input and has no line in Prices")
        named = {line.text.partition(": ")[0] for line in priced}
        for step in route.steps:
            for line in step.lines("Cost per use"):
                found = _COST_LINE.match(line.text)
                if found and found.group("name") not in _PLAIN_CURRENCY and found.group("name") not in named:
                    fault(f"step {step.number} ({step.title})", f"{found.group('name')} is bought here and the goal card's Prices says nothing of its source")
    return faults


_NO_PRICE = re.compile(r"\(no price for ([^)]*)\)", re.I)


def check_no_dropped_for_price(page: Page) -> list[Fault]:
    """OR-23: an action with an unpriced resource is estimated, not dropped: the part "What this answer leaves out" has no
    "(no price for X)" line (audit PLANNING-4)."""
    faults = []
    for route in page.routes:
        for label, lines in route.leaves_out:
            for line in lines:
                for found in _NO_PRICE.finditer(line.text):
                    faults.append(_fault("OR-23", check_no_dropped_for_price, f'"{LEAVES_OUT}", {label}', f"an action is dropped for want of a price for {found.group(1)}"))
    return faults


# --- OR-31: a step that can add a wanted mod shows the chance of each tier -----------------------------------

_TIER_PART = re.compile(r"^T(?P<a>\d+)(?:\s+(?P<join>and|to)\s+T(?P<b>\d+))?\s+(?P<chance>[<>≈\s\d.,]*%)(?P<each>\s+each)?(?P<mark>\s+\(target\))?$")
_TIERLESS_PART = re.compile(r"^[<>≈\s\d.,]*%$")  # the chance of a mod of a base with no tiers (a base jewel, #963): no tier, it is the target


def parse_tier_line(text: str) -> tuple[str, list[dict], dict | None, bool] | None:
    """`family: T1 ≈0.93% (target) · T2 to T10 ≈0.93% each · none ≈91%` -> (family, parts, none, every); None when it is not one.

    Each part is {"first", "last", "chance" (value, slack), "each", "target"}; none is {"chance"}; every says "every tier is the target".
    A line of a base with no tiers, `(5-7)% increased maximum Life: ≈3.3% · none ≈97%` (#963), has one part of tier 0, the target."""
    if ":" not in text:
        return None
    family, rest = text.split(":", 1)
    pieces = [piece.strip() for piece in rest.split("·")]
    every = False
    parts: list[dict] = []
    none = None
    for piece in pieces:
        if piece == "every tier is the target":
            every = True
        elif piece.startswith("none"):
            value = percent_value(piece)
            if value is None:
                return None
            none = {"chance": value}
        elif _TIERLESS_PART.match(piece):
            value = percent_value(piece)
            if value is None or parts or "#" in family:  # alone, and the mod with its ranges (the one mod format)
                return None
            parts.append({"first": 0, "last": 0, "join": None, "chance": value, "each": False, "target": True})
        else:
            match = _TIER_PART.match(piece)
            value = percent_value(piece)
            if not match or value is None or any(part["first"] == 0 for part in parts):
                return None
            parts.append({"first": int(match["a"]), "last": int(match["b"] or match["a"]), "join": match["join"], "chance": value, "each": bool(match["each"]), "target": bool(match["mark"])})
    return family.strip(), parts, none, every


# The tier a mod line asks of a mod, and the family it stands for. A mod line reads `+(130-144) to maximum Life · T1` on a goal line and
# a target card, `+# to maximum Life` in a tier line: the same family once the ranges are `#`.
_RANGE_IN_TEXT = re.compile(r"\(\d+(?:\.\d+)?-\d+(?:\.\d+)?\)")
_ASKED_TIER = re.compile(r"^(?:T(?P<better>\d+) or better|T(?P<lo>\d+) to T(?P<hi>\d+)|(?P<list>(?:T\d+, )*T\d+ or T\d+)|T(?P<one>\d+)|(?P<any>any tier))\b")
_NO_BOUND = 10**6


def family_key(text: str) -> str:
    """The family of a mod line or of a tier line's name: its text before any note, the ranges as `#`."""
    return _squash(_RANGE_IN_TEXT.sub("#", text.split(" · ")[0]))


def asked_tiers(note: str) -> tuple[int, int] | None:
    """The tiers a note asks, as (best, worst) tier numbers: `T2` (2, 2), `T2 or better` (1, 2), `T1 to T3` (1, 3), `any tier` (1, no bound);
    None for a note that asks no tier (`crafted`, `Shrieking essence`, `essence only`, `fractured`, none) or one the lint does not read (`a lower tier than asked, in some`: issue #667)."""
    found = _ASKED_TIER.match(note.strip())
    if not found:
        return None
    if found["any"]:
        return 1, _NO_BOUND
    if found["better"]:
        return 1, int(found["better"])
    if found["lo"]:
        return int(found["lo"]), int(found["hi"])
    if found["list"]:  # "T1 or T2", "T1, T3 or T4" (#1709 rule 9): the best and the worst named
        tiers = [int(t) for t in re.findall(r"\d+", found["list"])]
        return min(tiers), max(tiers)
    return int(found["one"]), int(found["one"])


def _goal_family(text: str) -> tuple[str, tuple[int, int]] | None:
    """The family and the tiers a `Goal` line or a goal card line asks; None when it is not a tiered mod (a crafted mod, an essence-only one)."""
    if " · " not in text:
        return None
    asked = asked_tiers(text.split(" · ", 1)[1])
    return None if asked is None else (family_key(text), asked)


def _target_families(route: Route) -> dict[str, tuple[int, int]] | None:
    """The tiered mods the target wants, from the target item card on the goal row (the one place the page lists them): family -> tiers.

    None when the card has a group ("at least 1 of 4"): one line stands for several families and the lint cannot take it apart
    (so the family check is off for that route: issue #667)."""
    if route.target is None:
        return None
    found: dict[str, tuple[int, int]] = {}
    for slot in route.target.slots:
        if slot.tone != "wanted":
            continue
        if "at least" in slot.note:
            return None
        asked = asked_tiers(slot.note)
        if asked is not None:
            key = family_key(slot.text)
            best, worst = found.get(key, asked)
            found[key] = (min(best, asked[0]), max(worst, asked[1]))
    return found


def _target_family_names(route: Route) -> set[str] | None:
    """The mods of the target that a draw can give, as family keys: the wanted lines of the target card whose note asks a tier or says an
    essence's tier; None when the card has a group, as `_target_families`. A line said by its essence is a family the target wants
    although it asks no tier number: a step of the route that draws that family by chance (not the essence that forces it) may show its
    tier line (#895). A crafted line is no such family: the bench adds it, no draw does."""
    if route.target is None:
        return None
    names: set[str] = set()
    for slot in route.target.slots:
        if slot.tone != "wanted":
            continue
        if "at least" in slot.note:
            return None
        if asked_tiers(slot.note) is not None or _ESSENCE_SAID.match(slot.note) or not slot.note:  # no note: a mod of a base with no tiers (#963)
            names.add(family_key(slot.text))
    return names


def _tierless_names(route: Route) -> set[str]:
    """The mods of the target card that carry no tier at all (a base jewel's, #963): the wanted lines with no note."""
    if route.target is None:
        return set()
    return {family_key(slot.text) for slot in route.target.slots if slot.tone == "wanted" and not slot.note}


def check_tier_lines(page: Page) -> list[Fault]:
    """OR-31: each line of "Tier chances" lists the tiers of one family in order and with no gap, joins runs of equal chances
    ("T2 to T10 1.4% each") and never a target tier with one that is not, marks the target tier "(target)" (or says "every tier is the
    target"), ends with "none", and its chances sum to 1 within the rounding of the page. Two more, from the rule's words "a family the
    target wants" and "with the target's tier marked": the family of a line is one the target wants (the target card of the goal row lists
    them; a card with a group, "at least 1 of 4", is not taken apart), and the tiers marked "(target)" are exactly the shown tiers the
    tier of the step's "Goal" line for that family asks (the target card's tier when the step has no Goal line for it): a line that marks
    T3 while the Goal says T1 is a fault."""
    faults = []
    for route in page.routes:
        wanted = _target_family_names(route)
        bare = _tierless_names(route)
        for step in route.steps:
            for line in step.lines("Tier chances"):
                where = f"step {step.number} ({step.title})"
                parsed = parse_tier_line(line.text)
                if parsed is None:
                    faults.append(_fault("OR-31", check_tier_lines, where, f"a tier line the reader cannot take apart: {line.text[:120]}"))
                    continue
                family, parts, none, every = parsed
                if none is None:
                    faults.append(_fault("OR-31", check_tier_lines, where, f"{family}: no 'none' chance"))
                    continue
                if not parts:
                    faults.append(_fault("OR-31", check_tier_lines, where, f"{family}: no tier"))
                    continue
                if parts[0]["first"] == 0 and family_key(family) not in bare:
                    faults.append(_fault("OR-31", check_tier_lines, where, f"{family}: a line with no tier for a mod the target card gives a tier"))
                expected = parts[0]["first"]
                total, slack = none["chance"]
                for part in parts:
                    if part["first"] != expected:
                        faults.append(_fault("OR-31", check_tier_lines, where, f"{family}: tiers are not in order and without a gap (T{part['first']} where T{expected} should be)"))
                    expected = part["last"] + 1
                    count = part["last"] - part["first"] + 1
                    if part["join"] and count > 1 and not part["each"]:
                        faults.append(_fault("OR-31", check_tier_lines, where, f"{family}: a run of tiers whose chance is not 'each'"))
                    if part["join"] == "and" and count != 2 or part["join"] == "to" and count < 3:
                        faults.append(_fault("OR-31", check_tier_lines, where, f"{family}: 'and' joins two tiers and 'to' three or more"))
                    value, slop = part["chance"]
                    total += value * count
                    slack += slop * count
                if not any(part["target"] for part in parts) and not every:
                    faults.append(_fault("OR-31", check_tier_lines, where, f"{family}: the target's tier is not marked"))
                if every and any(part["target"] for part in parts):
                    faults.append(_fault("OR-31", check_tier_lines, where, f"{family}: 'every tier is the target' and a tier marked too"))
                for left, right in zip(parts, parts[1:]):
                    if left["target"] == right["target"] and left["chance"] == right["chance"]:
                        faults.append(_fault("OR-31", check_tier_lines, where, f"{family}: T{left['last']} and T{right['first']} have one chance and are not joined"))
                if abs(total - 100.0) > slack + 1e-6:
                    faults.append(_fault("OR-31", check_tier_lines, where, f"{family}: the chances sum to {total:.2f}%, not 100%"))
                key = family_key(family)
                if wanted is not None and key not in wanted:
                    faults.append(_fault("OR-31", check_tier_lines, where, f"{family}: a family the target does not want (the target card lists {sorted(wanted)})"))
                asked = _tier_asked_at(route, step, key)
                if asked is not None:
                    shown = {tier for part in parts for tier in range(part["first"], part["last"] + 1)}
                    marked = shown if every else {tier for part in parts if part["target"] for tier in range(part["first"], part["last"] + 1)}
                    right = {tier for tier in shown if asked[0] <= tier <= asked[1]}
                    if marked != right:
                        faults.append(_fault("OR-31", check_tier_lines, where, f"{family}: marked as the target {_tiers_text(marked)} where the Goal asks {_tiers_text(right) or 'a tier the line does not show'}"))
    return faults


def _tiers_text(tiers: set[int]) -> str:
    return ", ".join(f"T{tier}" for tier in sorted(tiers)) or "no tier"


def _tier_asked_at(route: Route, step: Step, key: str) -> tuple[int, int] | None:
    """The tiers the target asks of a family at a step: the step's "Goal" line for it, else the target card's line for it; None when neither does."""
    asked = [found[1] for line in step.lines("Goal") if (found := _goal_family(line.text)) is not None and found[0] == key]
    if asked:
        return min(best for best, _ in asked), max(worst for _, worst in asked)
    wanted = _target_families(route)
    return None if wanted is None else wanted.get(key)


_ADDS_NO_TIERED_MOD = re.compile(r"^(Orb of Annulment|Annulment Orb|Orb of Fracturing|Fracturing Orb|Orb of Scouring|Scouring Orb|Bench ?craft|Restart|Remove)", re.I)


def check_tier_step_has_tier_line(page: Page) -> list[Fault]:
    """OR-31: a step that names a goal mod and draws it by chance (a "Chance per use") shows "Tier chances", not only whether the
    requirement is met (R04's check of the published odds gave two numbers), and shows a tier line for each family it can add: a step
    whose "Goal" names two tiered families (R05's essence: Life and three resistances) prints a line for each, and one line for one of
    them is a fault. The families a step can add are the tiered mods of its "Goal" lines (a tier or "any tier" in the note; a crafted
    mod or an essence-only one has no tier to show). The rule is about a step that can add a mod of a wanted family, so an action that
    adds no mod to spawn by tier (an Annulment, a Fracturing Orb, a Scouring Orb, a bench craft, a restart) is not asked for one."""
    faults = []
    for route in page.routes:
        for step in route.steps:
            if _ADDS_NO_TIERED_MOD.match(step.title) or not step.has("Chance per use"):
                continue
            wants = {found[0]: line.text for line in step.lines("Goal") if (found := _goal_family(line.text)) is not None}
            if not wants:
                continue
            where = f"step {step.number} ({step.title})"
            if not step.has("Tier chances"):
                faults.append(_fault("OR-31", check_tier_step_has_tier_line, where, "the step can add a wanted mod and shows no 'Tier chances'"))
                continue
            shown = {family_key(parsed[0]) for line in step.lines("Tier chances") if (parsed := parse_tier_line(line.text)) is not None}
            for key, text in wants.items():
                if key not in shown:
                    faults.append(_fault("OR-31", check_tier_step_has_tier_line, where, f"the step can add {text!r} and prints no tier line for that family"))
    return faults


# --- the decision of #553, not a rule of the file ------------------------------------------------------------

RULE_NO_INTERNAL_NAMES = "#481 and #553"

_FILE_TYPES = "js|py|yaml|yml|json|md|txt|html|toml|csv|cfg"
_SITES = "com|net|org|io|gg|ninja|watch"  # `poe.ninja`, `pathofexile.com`: a source a person may read, not an id

_ID_SHAPE = re.compile(r"(?<![A-Za-z0-9_])(?:[A-Z][a-z]+){2,}\d+(?![A-Za-z0-9])")  # the fallback when the data is absent: two or more capitalised words, then digits, no space
_TOKEN = re.compile(r"(?<![A-Za-z0-9_])[A-Za-z][A-Za-z0-9_]*")
_REPO = Path(__file__).resolve().parents[2]
_GAME_IDS: list[frozenset[str]] = []  # the set, read once


def game_ids() -> frozenset[str]:
    """The mod ids and the base ids (the last part of the path) of the pinned game data that hold a digit; empty when the data is not on this machine.

    Read with `json` only, from `CRAFTING_CACHE_DIR` (else `local/cache`) `/repoe-fork/<pinned version>/`, the version being the one `PIN.json` names. An id with
    no digit is a word or a name a person may read, so it is not asked for: the ids of the data all end in a tier or carry one (`Strength1`).
    """
    if _GAME_IDS:
        return _GAME_IDS[0]
    _GAME_IDS.append(_read_game_ids())
    return _GAME_IDS[0]


def _read_game_ids() -> frozenset[str]:
    try:
        version = json.loads(next((_REPO / "src").glob("*/data/PIN.json")).read_text(encoding="utf-8"))["version"]
        folder = Path(os.environ.get("CRAFTING_CACHE_DIR") or _REPO / "local" / "cache") / "repoe-fork" / version
        mods = json.loads((folder / "mods.json").read_text(encoding="utf-8"))
        bases = json.loads((folder / "base_items.json").read_text(encoding="utf-8"))
    except (OSError, ValueError, KeyError, StopIteration):
        return frozenset()
    ids = {*mods, *(key.rsplit("/", 1)[-1] for key in bases)}
    return frozenset(each for each in ids if any(char.isdigit() for char in each))


class _GameIds:
    """The pattern of "a game mod id": a token that is an id of the pinned data, else (no data) the shape of one (`_ID_SHAPE`)."""

    def finditer(self, text: str) -> Iterator[re.Match[str]]:
        ids = game_ids()
        if not ids:
            return _ID_SHAPE.finditer(text)
        return (found for found in _TOKEN.finditer(text) if found.group(0) in ids)

    def sub(self, replacement: str, text: str) -> str:
        pieces, end = [], 0
        for found in self.finditer(text):
            pieces += [text[end : found.start()], replacement]
            end = found.end()
        return "".join(pieces) + text[end:]


_INTERNAL = [  # in this order: a dotted id is taken out of the text before its snake_case part is looked for
    ("a dotted claim id", re.compile(r"\b[a-z]+(?:_[a-z0-9]+)*\.[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b")),
    ("a file name", re.compile(rf"\b[\w-]+\.(?:{_FILE_TYPES})\b")),
    ("a dotted claim id", re.compile(rf"\b[a-z]{{3,}}\.(?!(?:{_SITES})\b)[a-z]{{3,}}\b")),  # `conflict.odds`: no underscore in it
    ("a Metadata/ path", re.compile(r"\bMetadata/\S*")),
    ("a ticket number", re.compile(r"(?<![\w&])#\d{2,}\b")),
    ("an issue or ticket number", re.compile(r"\b(?:issue|ticket|PR|pull request)s?\s+#?\d+\b", re.I)),
    ("an ADR number", re.compile(r"\bADR-?\d+\b")),
    ("a workflow word", re.compile(r"\b(?:grill(?:\s+[A-Z]\d+)?|main chat|open points?|in-game list|GPT researcher|research note)\b", re.I)),
    ("a base id in brackets", re.compile(r"\[(?=[A-Za-z0-9_]*[0-9A-Z])[A-Za-z][A-Za-z0-9_]*\]")),
    ("a game mod id", _GameIds()),  # `IncreasedLifeEssence6`, `Strength1`, `IncreasedLifeEssence1_`: an id of the pinned data (#557); the page says a mod by its text
    ("a snake_case token", re.compile(r"\b[a-z]+(?:_[a-z0-9]+)+\b")),  # one underscore is enough: `elemental_cap` is an id (#618)
]


def internal_names_in(text: str) -> list[tuple[str, str]]:
    """(kind, text) of each internal name in `text`: what `check_no_internal_names` finds, for a test of the claims' own words."""
    found = []
    for name, pattern in _INTERNAL:
        found += [(name, match.group(0)) for match in pattern.finditer(text)]
        text = pattern.sub(" ", text)
    return found


def check_no_internal_names(page: Page) -> list[Fault]:
    """#481 and #553: no internal id or workflow word on the page (a dotted claim id, a snake_case token, a `Metadata/` path, a file name,
    a ticket, issue or ADR number, a word such as "grill" or "main chat", a base id in brackets). The owner reads the page and is not a
    developer: a base is named by its game name, a claim by its plain statement and its source; the id may stay in the JSON answer, which
    is for tools. A decision of the main chat under #481, not a rule of the file."""
    faults = []
    for route in page.routes:
        for where, text in _all_texts(route):
            for name, found in internal_names_in(text):
                faults.append(Fault(RULE_NO_INTERNAL_NAMES, "check_no_internal_names", where, f"{name}: {found}"))
    return faults


def _all_texts(route: Route) -> Iterator[tuple[str, str]]:
    for label, lines in (*route.goal, *route.leaves_out):
        for line in lines:
            yield f"goal card, {label}", line.text + " " + line.more
    for step in route.steps:
        yield f"step {step.number}", step.title
        for label, lines in step.fields:
            for line in lines:
                yield f"step {step.number}, {label}", line.text + " " + line.more
        for card in ([step.after] if step.after else []) + list(step.branches):
            yield f"step {step.number}, item card", " ".join([card.name, *card.properties] + [f"{s.text} {s.note}" for s in card.slots])


_NAMED_FIELD = re.compile(r'under "([^"]+)"')  # a line that sends the reader to a field of its step by the field's label
_USUAL_PATH = re.compile(r"Usual path: steps (.+?)\. \(The arrows")
_ARROW = re.compile(r"→ step (\d+)$")


def _ways_on(route: Route, step: Step) -> set[int]:
    """The steps a step's card shows the item going on to: the links of its fields, the "→ step N" of the captions of its result cards."""
    by_anchor = {f"#{other.anchor}": other.number for other in route.steps if other.anchor}
    found = {by_anchor[line.href] for _, lines in step.fields for line in lines if line.href in by_anchor}
    for card in ([step.after] if step.after else []) + list(step.branches):
        arrow = _ARROW.search(card.caption)
        if arrow:
            found.add(int(arrow.group(1)))
    return found


def check_in_page_references(page: Page) -> list[Fault]:
    """#1753: every reference to another part of the page resolves against the page as rendered. A field a step's line names
    (`under "X"`) is a field of that step; each arrow of the usual path follows a way on that the step's card shows (a link of a field,
    or the "→ step N" of a result card's caption), "back to N" included, and "done" follows a step whose card says so. Readers of R24
    stopped at a heading the step did not hold, and readers of R20 at "steps 2 → back to 2" (step 2's way on was step 3). A decision of
    the main chat under #1753, not a rule of the file."""
    faults = []
    for route in page.routes:
        by_number = {step.number: step for step in route.steps}
        for step in route.steps:
            labels = {label for label, _ in step.fields}
            for label, lines in step.fields:
                for line in lines:
                    for named in _NAMED_FIELD.finditer(f"{line.text} {line.more}"):
                        if named.group(1) not in labels:
                            faults.append(_fault("#1753", check_in_page_references, f"step {step.number}, {label}", f'names the field "{named.group(1)}", which the step does not show'))
        found = _USUAL_PATH.search(route.top)
        if found is None:
            continue
        here = None
        for part in found.group(1).split(" → "):
            to = re.fullmatch(r"(?:back to )?(\d+)(?: again and again)?", part)
            if part == "done":
                said = here is not None and any(re.search(r": done\b", line.text) for _, lines in here.fields for line in lines)
                if not said and not (here is not None and here.after is not None and here.after.caption == "Finished item"):
                    faults.append(_fault("#1753", check_in_page_references, "usual path", f"done after step {here.number if here else '?'}, whose card says no such end"))
                break
            if to is None or int(to.group(1)) not in by_number:
                faults.append(_fault("#1753", check_in_page_references, "usual path", f"{part!r} is no step of the page"))
                break
            number = int(to.group(1))
            if here is not None and number not in _ways_on(route, here):
                faults.append(_fault("#1753", check_in_page_references, "usual path", f"step {here.number} → {number}: step {here.number} shows no way on to step {number}"))
            if part.startswith("back to"):
                break
            here = by_number[number]
    return faults


# --- the lint ------------------------------------------------------------------------------------------------

CHECKS: tuple[Callable[[Page], list[Fault]], ...] = (
    check_price_source_shown,
    check_cut_guarantee,
    check_mod_format,
    check_bench_line_is_its_craft,
    check_group_printed_once,
    check_no_hidden_step,
    check_bought_item_not_empty,
    check_one_step_per_action,
    check_no_repeated_card,
    check_card_is_one_item,
    check_route_not_twice,
    check_no_range,
    check_approximate_marked,
    check_no_dropped_for_price,
    check_tier_lines,
    check_tier_step_has_tier_line,
    check_no_internal_names,
    check_in_page_references,
)


def or_of(check: Callable[[Page], list[Fault]]) -> str:
    """The rule a check keeps: the `OR-n` its docstring opens with (or the issues `#481 and #553` of the one decision that is no rule)."""
    match = re.match(r"\s*(OR-\d+|#\d+ and #\d+|#\d+)", check.__doc__ or "")
    if not match:
        raise ValueError(f"{check.__name__} cites no rule")
    return match.group(1)


def lint(page: Page, checks: tuple[Callable[[Page], list[Fault]], ...] = CHECKS) -> list[Fault]:
    return [fault for check in checks for fault in check(page)]


def lint_file(path: Path) -> list[Fault]:
    return lint(read_page_file(path))
