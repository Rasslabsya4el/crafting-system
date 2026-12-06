"""The item cards of the route view (ticket #78): a concrete item, the target, and the state after a step.

An `ItemCard` holds only what the page draws: the base name, the properties the item has, its implicits,
its enchantments, and one `Slot` per line for the full capacity of each side. Nothing is shown as absent
(no influence or corrupted line on a plain item), nothing twice, and a mod's text is the game's own text
(`Mod.text`, roll ranges as `(51-58)`, the repoe markup `[Resistances|Lightning Resistance]` read as
`Lightning Resistance`, a hybrid's line break as ` / `).

* `mod_text(mod, values)`: the text of a mod; with the rolled `values` of an item, the ranges that roll
  are filled in (a stat the text shows scaled, `(0.2-0.4)%` for 20 to 40, is scaled back).
* `card_of_item(data, item)`: a concrete item, the start item. With `tiers` its mods carry their tier, with
  `rolled=False` they show the range of the tier, not the roll, and `filler` draws the slots it has no mod for.
* `card_of_target(data, target, start, forced)`: the goal. Each requirement leaf is a "wanted" slot on its mod's side,
  the rest `any mod or empty`; a k-of-n group is one heading `at least k of n of these:` with its members under it, each in the one mod
  format with its own tier and no note of the group (`ItemCard.groups`, OR-15). A group whose members are all on one side fills `at_least`
  slots of that side, each `one of A / B / C` (`Slot.stands_for` "group"), so the side draws as many lines as the item holds (#1533); the
  multimod is a slot of its own when the target asks more crafted mods than the item holds without it (`stands_for` "needed", #1614). Each implicit
  requirement is a wanted implicit (note `grade 3 or better, roll 30 or more`), the catalyst quality a
  property (`Prismatic catalyst quality 12% or more`).
* `card_of_states(abstraction, states)`: the item after a step, the join of the compressed states the
  step leads to. What a state keeps decides what it can say (see below).
* `tracks_junk(abstraction)`: whether the abstraction keeps the mods that are not fractured.

One format for every mod line: the game's text with its ranges, then the tier as the note, `+(100-114) to
maximum Life · T1`. The tier is the mod's place among the mods that can spawn on the base with the item's
influences (`page_tiers`, 1 is the best: a Hunter bow's Chaos Damage over Time is tier 1 of its own ladder, #980); a base with no tiers
(a base jewel) writes none (#963); a crafted mod has none and says `crafted` when a leaf can only be met by it. A mod that comes from an essence says the
essence's tier, `Shrieking essence`, `Deafening essence` (OR-47, #895), because the essence's level, not a tier of the ladder, is what the player
chooses. Where a mod comes from is a fact of the route, not of the target file: the caller passes `forced`, the mods the essences of the
route force on this item with the note of each (`essence_notes`), and a leaf that one mod meets says that note when the mod is among
them. A mod an essence forces that also spawns with no essence (the Shrieking Essence of Spite forces on boots the mod that is also tier 2
of Intelligence; the Deafening Essence of Hatred forces on a belt the tier 1 Cold Resistance) looks the same either way on the item, so
a step's lines say where it can come from at that step (#1778, OR-47: "the same mod rolled with no essence keeps its tier number"): its
tier, `T1`, where no essence step that forces it can come before (the bought item's check, a step after a restart), as with another route
or no route; `from the Deafening essence` where every way to the step passes such an essence step; its tier, `T1`, where the step is reached
both ways (#2106). Which it is is read from the route's steps (`essence_scopes`), and a step's lines are drawn within
it (`_StateReader.within`); the target card and the finished item say it as the steps that finish the item have it (`card_of_target`'s
`either`), and a card drawn with no route's steps says the essence. An essence-only mod needs no route to say it: only an essence gives it, so it says the essence of the base's class that
does (`essence_tier`), and `essence only` when none does. A leaf that several mods can
meet (the candidates are those that spawn on the base at the item level and that the leaf's tier judgement accepts, `tier_ok`) writes the texts
of all of them with `#` for the ranges, joined by ` or `, and the note `T2 or better` (`min_tier`) or
`any tier`, or the tiers the candidates have (`T1 to T3`) when the leaf asked a tier it did not write.

Fractured mods (OR-47, #895). A fracture is a fact of the start item, not a word of the target file (a requirement cannot say it), and it
never leaves the item. So a leaf of the target card that a fractured mod of the start item meets is drawn as that mod, with its tier
and the mark `fractured`, and so is that mod on every card after a step. A state stores a fractured mod by a canonical id that
stands for every tier of the same contribution: the start item's own mod of that class is the one drawn; a mod fractured on the way
(no start item mod of its class) is drawn as the tiers it stands for, the way a leaf of several mods is.

Implicits (ADR-0027) are slots of the tone `implicit` in the same format. The implicits the base has and the
item does not store are drawn as their ranges; a stored one always carries its rolled values (the implicit is
item state, not a tier of a bought mod). An Eldritch implicit has the note `grade 3 (Grand)` and the mark of its side (`searing
exarch`, `eater of worlds`); a stored base implicit has neither. The catalyst quality is a property pill, a
veiled placeholder reads `veiled prefix` or `veiled suffix` (its data has no text), and the offer of its
unveiling is one slot per offered mod, with the tier it has on the base.

The slots of a state. Fractured mods and crafted slots are shown as they are. A goal leaf that a state
meets (PASSING) is a wanted slot on the leaf's side; one that it only half meets (BELOW) is the same
text with the note `tier too low`. The other slots depend on what the abstraction keeps. With junk
tracked (`tracks_junk`), a slot of no kind that gives no leaf is junk: counted per side, `any mod` for
the smallest count over the states, `any mod or empty` for the spread, `empty` for the rest of the
capacity; a slot of a family told apart is a mod of that family. Without it (rerolls only: the junk is
erased by every action), everything besides the fractured, crafted and wanted slots is `any mod or
empty`, and `empty` on a normal item. With several states, a row every state has is plain; a row only some have is no line of
the item (a card is an item a player can hold, never a blend of outcomes: six prefixes on a Rare, #889), its slot is `any mod` or `any mod
or empty`, and nothing else is said of it on the card: a card joins only states the plan treats alike, so what tells them apart does not
matter there, and where it does the step's "Where the item goes" list names it (#1675: a group "only on some of these items" under the
card read as a blend of several items); a property that differs reads `Magic or Rare` or `(some)`.

Reaches into the abstraction beyond its public names, because it exposes no public way to ask: the
`tracked` flag of `abstraction._kinds` (in `tracks_junk`) and `abstraction._drawn_contribution(mod)` (what
a mod gives each leaf, to count the tiers a canonical fractured mod stands for).
"""

import re
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from functools import reduce
from operator import and_
from typing import Literal

from crafting_system.abstraction import CompressedState, Status, Wanted, status_of
from crafting_system.abstraction import Slot as StateSlot
from crafting_system.abstraction._kinds import kind_tags
from crafting_system.actions import OutOfScopeError, crafted_limit_of, forced_mod_id, tiers_of
from crafting_system.data import GameData, Mod
from crafting_system.items import (
    accepted_by_tier,
    EldritchSide,
    ExplicitMod,
    ImplicitMod,
    Influence,
    Item,
    Metamod,
    Rarity,
    Side,
    capacity,
    eldritch_side,
    memory_strands_line,
    natural_tiers,
    tier_table,
)
from crafting_system.items.model import EXPLICIT_EXTRA_DOMAINS, MAX_ITEM_LEVEL, UNVEILED_DOMAIN
from crafting_system.items.words import mod_text as mod_text_of
from crafting_system.targets import ImplicitRequirement, KOfN, Target

Tone = Literal["wanted", "mod", "crafted", "any", "empty", "implicit"]

SIDES = (Side.PREFIX, Side.SUFFIX)
FAMILY_TYPE_TEXT = "an unwanted mod"  # a player's words (#1442; the page says "unwanted" of every mod the target does not need); a fractured mod the state holds as its family type ("~n"), not as a mod (ticket #70)
CRAFTED_DOMAIN = "crafted"
VEILED_DOMAIN = "veiled"
GRADE_NAMES = {1: "Lesser", 2: "Greater", 3: "Grand", 4: "Exceptional", 5: "Exquisite", 6: "Perfect"}
SIDE_NAMES = {EldritchSide.EXARCH: "searing exarch", EldritchSide.EATER: "eater of worlds"}
_NUMBER = r"\d+(?:\.\d+)?"
_RANGE = re.compile(rf"\(\s*(-?{_NUMBER})\s*-\s*(-?{_NUMBER})\s*\)")
_RARITY_ORDER = (Rarity.NORMAL, Rarity.MAGIC, Rarity.RARE)


@dataclass(frozen=True)
class Slot:
    """One line of a side: the text, how it is drawn (`tone`), its marks and a note."""

    text: str  # exact mod text, or "any mod", "any mod or empty", "empty", "any mod with tag X"
    tone: Tone
    marks: tuple[str, ...] = ()  # "fractured", "crafted", "veiled", "influence", "essence only", "searing exarch", "eater of worlds", and for a member of a group "prefix" or "suffix"
    note: str = ""  # "any of 10 tiers", "tier too low", "at least 1 of 2", "in some"; "" otherwise
    stands_for: str = ""  # on a target card, a slot that is no mod the target names by itself: "group" (a slot of a k-of-n group, #1533), "needed" (the multimod two crafted mods need, #1614)


NESTED_GROUP = (
    "a k-of-n group inside another k-of-n group is not drawn on the target card yet: the card says each group once under its own heading, "
    "and two nested headings could not be told apart from a group said twice (OR-15)"
)


@dataclass(frozen=True)
class Group:
    """A k-of-n group of the target, said once: the `heading` ("at least 1 of 4 of these:") and its members, each a line in the one mod format
    with its own tier and no note of the group (OR-15). The members are not slots of a side: each says its side in words (the mark `prefix` or
    `suffix`), so the card still shows which open slot a member would take. A group holds leaves only (`NESTED_GROUP`)."""

    heading: str
    members: tuple[Slot, ...]
    slot: Slot | None = None  # a group whose members are all on one side: the slot that says it there, `at_least` times; it is drawn there only (#1787)
    side: Side | None = None  # that side


def group_slot(members: Sequence[Slot]) -> Slot:
    """The slot of a group whose members are all on one side (#1787, #1657): "one of" the members in the one mod format, each with its figures,
    and the note the members share, or each note with the members it is true of ("Fire Resistance: T1; Cold Resistance, Lightning
    Resistance: from the Deafening essence"). Its slots say the whole group, so
    the card draws no heading and no member lines beside them: R13's finished belt read as five or six suffix lines on a belt of three
    suffixes, the two slots "one of Fire / Cold / Lightning Resistance" and again the three resistances under "at least 2 of 3 of these"."""
    texts = list(dict.fromkeys(slot.text for slot in members))
    notes = list(dict.fromkeys(slot.note for slot in members))
    if len(notes) == 1:
        note = notes[0]
    else:  # each way said of the members it is true of (an A/B reader of R13: "T1 or from the Deafening essence" said of a Fire Resistance no
        # essence of the route gives): "Fire Resistance: T1; Cold Resistance, Lightning Resistance: from the Deafening essence"
        names = [short_mod(slot.text) for slot in members]
        if len(set(names)) != len(names):  # two tiers of one mod: by the figures that tell them apart, "(7-8)%" and "(9-10)%" (an A/B reader of R11);
            # only the names said twice, so another mod of the group keeps its name (checker)
            twice = {name for name in names if names.count(name) > 1}
            names = [(found.group(0) if (found := _FIGURE_LEAD.match(slot.text)) else slot.text) if name in twice else name for slot, name in zip(members, names)]
        by_note: dict[str, list[str]] = {}
        for name, slot in zip(names, members):
            by_note.setdefault(slot.note, []).append(name)
        note = "; ".join(f"{', '.join(dict.fromkeys(held))}: {each}" for each, held in by_note.items() if each)
    text = one_of(texts) if len(texts) > 1 else texts[0]
    marks = tuple(mark for mark in members[0].marks if mark not in ("prefix", "suffix") and all(mark in slot.marks for slot in members))
    return Slot(text, "wanted", marks, note, stands_for="group")


@dataclass(frozen=True)
class ItemCard:
    """An item as the page draws it. Each side has one slot per line, up to the capacity of a rare."""

    name: str
    properties: tuple[str, ...]  # rarity first, then "item level N", influences, quality, "corrupted": only what is there
    implicits: tuple[Slot, ...]
    enchantments: tuple[str, ...]
    prefixes: tuple[Slot, ...]
    suffixes: tuple[Slot, ...]
    offer: tuple[Slot, ...] = ()  # what a veiled placeholder offers when unveiled; drawn only when there is some
    groups: tuple[Group, ...] = ()  # the k-of-n groups of a target card, each once with its members under it (OR-15); empty on every other card


ANY_MOD = Slot("any mod", "any")
ANY_OR_EMPTY = Slot("any mod or empty", "any")
EMPTY = Slot("empty", "empty")


# --- the text of a mod ----------------------------------------------------------------------------------


def _hashes(text: str) -> str:
    return _RANGE.sub("#", text)


def _below_text(text: str) -> str:
    """A wanted mod's text as its lower tiers read: every figure a `#`, a fixed one too ("35% increased Movement Speed" is
    "#% increased Movement Speed": a lower tier of it is never 35%, #1725)."""
    return re.sub(rf"(?<![\w#]){_NUMBER}(?![\w])", "#", _hashes(text))


_LEAD = re.compile(r"^\+?(?:#|\([\d.]+-[\d.]+\)|[\d.]+)%?\s+(?:(?:to|increased|chance to)\s+)?")  # "reduced" and a minus sign stay: they turn the mod


_FIGURE_LEAD = re.compile(r"^\+?(?:#|\([\d.]+-[\d.]+\)|[\d.]+)%?")  # the figure a mod's text opens with, "(7-8)%", "+(46-48)%"


def short_mod(text: str) -> str:
    """A wanted mod as a title names it: its first line without the figures in front ("+(13-14)% chance to Suppress Spell Damage" is
    "Suppress Spell Damage", "+# to maximum Life" is "maximum Life"); a text with no figure in front stays as it is."""
    first = text.split(" / ")[0]
    return _LEAD.sub("", first, count=1) or first


_FIGURE = re.compile(rf"(?<![\w.]){_NUMBER}(?![\w.])")


def _tiers_joined(texts: Iterable[str], every: bool = False) -> str:
    """The texts of the tiers of one line (ranges already `#`) joined by ` or `, a fixed tier beside the ranged ones of its text said once (#1442).

    The lowest tier of a ladder often rolls no range ("Adds 1 to 2 Physical Damage to Attacks" beside "Adds # to # Physical Damage to
    Attacks"): to a player that is one mod, so a group of texts that are the same with every figure as `#`, one of them written with `#`
    already, is written that way. Tiers that are all fixed values keep them ("35% increased Speed or 30% increased Speed"): there the
    figures are what tells the tiers apart, unless the line stands for `every` tier ("any tier"), where no figure tells anything the line
    asks ("#% increased Movement Speed · any tier", R24).

    A line of mods of two or more stat lines each (a hybrid, its lines joined by " / ") would read as one list of " / " and " or " (OR-15,
    R24's "+# to maximum Energy Shield / +# to maximum Life or +# to maximum Energy Shield / +# to maximum Mana"): it is written
    "one of: A / B; C / D", each mod whole between the semicolons."""
    groups: dict[str, list[str]] = {}
    for text in dict.fromkeys(texts):
        groups.setdefault(_FIGURE.sub("#", text), []).append(text)
    parts: list[str] = []
    for key, members in groups.items():
        if len(members) > 1 and (every or any("#" in member for member in members)):
            parts.append(key)
        else:
            parts.extend(members)
    if len(parts) > 1 and any(" / " in part for part in parts):
        return "one of: " + "; ".join(parts)
    return " or ".join(parts)


def _factor(text_low: float, text_high: float, stat_low: int, stat_high: int) -> float | None:
    """The k with text = k * stat at both ends of the range (k may be negative), or None."""
    for first, second in ((stat_low, stat_high), (stat_high, stat_low)):
        k = (text_high - text_low) / (second - first)
        if abs(k * first - text_low) <= 1e-9 * max(1.0, abs(text_low)):
            return k
    return None


def _shown(number: float) -> str:
    rounded = round(number, 2)
    return str(int(rounded)) if rounded == int(rounded) else str(rounded)


def mod_text(mod: Mod, values: Sequence[int] | None = None) -> str:
    """The text of `mod` as the game data has it, markup stripped, a hybrid's lines joined with ` / `.

    With `values` (one rolled integer per stat, as on an `ExplicitMod`), every range of the text that a
    stat rolls is replaced by the rolled value, scaled the way the text shows it. A range that cannot be
    matched to a stat stays as it is. Raises `ValueError` when `values` does not have one entry per stat.
    """
    text = mod_text_of(mod)
    if values is None:
        return text
    if len(values) != len(mod.stats):
        raise ValueError(f"the mod {mod.id} has {len(mod.stats)} stat(s) but {len(values)} values were given")
    rolling = [(stat, value) for stat, value in zip(mod.stats, values, strict=True) if stat.min != stat.max]
    ranges = list(_RANGE.finditer(text))
    if len(ranges) != len(rolling):
        return text
    pieces, end = [], 0
    for found, (stat, value) in zip(ranges, rolling, strict=True):
        low, high = sorted((float(found.group(1)), float(found.group(2))))
        k = _factor(low, high, min(stat.min, stat.max), max(stat.min, stat.max))
        pieces.append(text[end : found.start()])
        pieces.append(found.group(0) if k is None else _shown(k * value))
        end = found.end()
    pieces.append(text[end:])
    return "".join(pieces)


def _marks(mod: Mod) -> tuple[str, ...]:
    """The marks a mod carries by itself: veiled, influence (an influence tag in its spawn weights), essence only."""
    marks = []
    if mod.domain == "veiled":
        marks.append("veiled")
    influences = {influence.value for influence in Influence}
    if any(weight.weight > 0 and weight.tag.rsplit("_", 1)[-1] in influences for weight in mod.spawn_weights):
        marks.append("influence")
    if mod.is_essence_only:
        marks.append("essence only")
    return tuple(marks)


# --- properties and capacity ----------------------------------------------------------------------------


def _title(rarity: Rarity) -> str:
    return rarity.value.title()


def _properties(
    rarity: str, item_level: int, influences: Sequence[str], corrupted: str, quality: str = "", strands: str = ""
) -> tuple[str, ...]:
    """Rarity, item level, influences, quality, Memory Strands, corrupted; `quality`, `strands` and `corrupted` are "" for none."""
    shown = [*([quality] if quality else []), *([strands] if strands else []), *([corrupted] if corrupted else [])]
    return (rarity, f"item level {item_level}", *influences, *shown)


def _quality(kind: str | None, percent: int, suffix: str = "") -> str:
    if kind is None:  # the plain quality of a weapon or armour (ADR-0049)
        return f"Quality {percent}%{suffix}"
    game = _QUALITY_WORDS.get(kind.lower())
    if game is not None:  # the game's own words for a catalyst's quality (#1709 rule 19): "Quality (Attribute Modifiers) 20%"
        return f"Quality ({game}) {percent}%{suffix} ({kind.title()} Catalyst)"
    return f"{kind.title()} catalyst quality {percent}%{suffix}"


_QUALITY_WORDS = {  # a catalyst's quality as the game names it on the item
    "intrinsic": "Attribute Modifiers",
    "prismatic": "Resistance Modifiers",
    "fertile": "Life and Mana Modifiers",
    "imbued": "Caster Modifiers",
    "abrasive": "Attack Modifiers",
    "tempering": "Defence Modifiers",
    "turbulent": "Elemental Damage Modifiers",
    "noxious": "Physical and Chaos Damage Modifiers",
    "accelerating": "Speed Modifiers",
    "unstable": "Critical Modifiers",
}


def _kind(quality) -> str | None:  # noqa: ANN001
    """The catalyst type name of a quality or of a quality requirement, or None for the plain quality of a weapon or armour."""
    return None if quality.type is None else quality.type.value


def _capacity(data: GameData, base_id: str, side: Side, rarity: Rarity = Rarity.RARE) -> int:
    """The slots a card draws on `side`: those of a Magic item for a Magic one (one prefix, one suffix, #962), else those of a rare.

    A Normal item holds no mod, and its card draws the slots of a rare as `empty` (what crafting can fill), never a Magic item's.
    """
    return capacity(data, base_id, Rarity.MAGIC if rarity is Rarity.MAGIC else Rarity.RARE).of(side)


def _implicits(data: GameData, base_id: str) -> tuple[Slot, ...]:
    """The implicits the base has, as ranges."""
    return tuple(Slot(mod_text(data.mods[mod_id]), "implicit") for mod_id in data.base_items[base_id].implicits)


def _stored_implicit(data: GameData, entry: ImplicitMod) -> Slot:
    """A stored implicit: its rolled values, also on a card that is not `rolled`; an Eldritch one has its grade and side."""
    mod = data.mods[entry.mod_id]
    side = eldritch_side(mod)
    note = f"grade {entry.grade} ({GRADE_NAMES[entry.grade]})" if side is not None else ""
    marks = (SIDE_NAMES[side],) if side is not None else ()
    return Slot(mod_text(mod, entry.values), "implicit", marks, note)


def _note(*parts: str) -> str:
    return ", ".join(part for part in parts if part)


def essence_note(name: str) -> str:
    """The note of a mod an essence gives, from the essence's name: its tier, the first word ("Shrieking Essence of Spite" is `Shrieking essence`);
    an essence with no such word (the corruption-only ones, "Essence of Horror") is said by its name."""
    word, sep, _ = name.partition(" Essence of ")
    return f"from the {word} essence" if sep else f"from the {name}"


def either_note(tier: str, essence: str) -> str:
    """The note of a mod an essence of the route forces that the item may also hold with no essence (#1778): its tier alone, `T1`, as the
    same mod rolled with no essence is said (OR-47). #2106: "T1 or from the Deafening essence" read as two different mods, and "T1, which
    the Deafening essence also makes" (its first fix) named no one essence where the route uses two (crafter on R13: Hatred and Wrath).
    `essence` is kept for the callers' one signature."""
    return tier


def essence_tier(data: GameData, base_id: str, mod_id: str) -> str:
    """The note of the essence that forces `mod_id` on the base's item class: `Shrieking essence`; "" when no essence does.

    Essences of different tiers that force one mod are joined by " or ", the lowest first.
    """
    found = sorted((essence.level, essence_note(essence.name)) for essence in data.essences.values() if forced_mod_id(data, essence, base_id) == mod_id)
    return " or ".join(dict.fromkeys(name for _, name in found))


def essence_notes(data: GameData, base_id: str, names: Iterable[str]) -> dict[str, str]:
    """The mods the essences `names` (as the game data names them) force on the base, each with the note of its essence.

    These are the essences a route uses: a mod line of that route's page that stands for one of these mods says where it comes from
    (`_leaf_slot`). The mod is the one the action itself forces (`crafting_system.actions.forced_mod_id`). An essence that forces nothing on
    the base, and a name that is no essence, give nothing.
    """
    by_name = {essence.name: essence for essence in data.essences.values()}
    found: dict[str, str] = {}
    for name in dict.fromkeys(names):
        essence = by_name.get(name)
        mod_id = None if essence is None else forced_mod_id(data, essence, base_id)
        if mod_id is not None:
            found[mod_id] = essence_note(name) if mod_id not in found else f"{found[mod_id]} or {essence_note(name)}"
    return found


def essence_scopes(data: GameData, base_id: str, steps: Sequence, is_restart: Callable[[object], bool]) -> dict[int, dict[str, bool]]:
    """Per step of a route (`Step.number`), the mods an essence step of the route can have forced on the items the step makes (the items its
    lines and cards speak of, #1778), each with whether such an item can also have come there with no essence step forcing that mod; under
    0, the same of the finished item (the steps whose edge reaches the goal).

    A way to a step runs along the route's edges from the first step (the bought item), step after step; a restart starts again from a new
    item, so no way runs through it. The step's own action counts: an essence step's items hold the mod it forces. The steps are
    `_route_flow.Step`s: `number`, `action` (its `label` names the essence, as `essence_notes` reads it) and `edges` (`to`, a step number or
    None for the goal). An edge joins steps, not item states, so a step reached one way by some items and the other way by others is both.
    """
    numbers = [step.number for step in steps]
    own = {step.number: frozenset(essence_notes(data, base_id, [step.action.label])) if step.action is not None else frozenset() for step in steps}
    mods = frozenset().union(*own.values())
    first = numbers[0] if numbers else None
    into = {number: [] for number in numbers}  # the steps an edge leads from into each step, a restart left out
    for step in steps:
        if step.action is not None and not is_restart(step.action):
            for edge in step.edges:
                if edge.to in into:
                    into[edge.to].append(step.number)
    scopes: dict[int, dict[str, bool]] = {number: {} for number in (0, *numbers)}
    finishing = [step.number for step in steps if step.action is not None and any(edge.to is None for edge in step.edges)]
    for mod in mods:
        forces = {number: mod in own[number] for number in numbers}
        came = {number: False for number in numbers}  # an item reaches the step having had an essence that forces `mod`
        free = {number: number == first for number in numbers}  # an item reaches the step without one
        changed = True
        while changed:  # to a fixed point; each pass only turns values on
            changed = False
            for number in numbers:
                was = (came[number], free[number])
                came[number] = came[number] or any(came[at] or forces[at] for at in into[number])
                free[number] = free[number] or any(free[at] and not forces[at] for at in into[number])
                changed = changed or (came[number], free[number]) != was
        for number in numbers:
            if forces[number] or came[number]:
                scopes[number][mod] = free[number] and not forces[number]
        if any(forces[number] or came[number] for number in finishing):
            scopes[0][mod] = any(free[number] and not forces[number] for number in finishing)
    return scopes


def fractured_meeting(leaf, held: Sequence[ExplicitMod]) -> ExplicitMod | None:
    """The fractured mod among `held` (the start item's) that meets the requirement leaf, by the one judgement (`status_of`); None when none does."""
    for entry in held:
        if status_of(leaf, entry.mod_id, entry.values, entry.crafted) is Status.PASSING:
            return entry
    return None


class TierTable(dict):
    """The tier of every mod that can spawn on an item of one base, level and set of influences, by mod id (1 is the best), as the page reads it.

    `tierless` says the base has no tiers at all: every mod it can roll by nature is alone on its ladder (a base jewel, "(5-7)% increased
    maximum Life"), so the page writes no tier for any of its mods and no tier ladder (#963). A base with ladders keeps `T1` on a mod that
    is alone on its own (`+1 to Level of Socketed Gems · T1`, and its tier chance `T1 ≈0.85% · none ≈99%`), as the game's advanced
    description does: the mod line and the tier line of one mod say the same tier (OR-15, OR-31).
    """

    def __init__(self, table: Mapping[str, int] = (), tierless: bool = False) -> None:
        super().__init__(table)
        self.tierless = tierless


_PAGE_TIERS: dict[tuple[int, str, frozenset[Influence]], tuple[GameData, TierTable]] = {}
_PAGE_TIERS_LIMIT = 32


def page_tiers(data: GameData, base_id: str, influences: Iterable[Influence] = ()) -> TierTable:
    """The tiers of the mods that can spawn on the base with `influences`, as the planner judges a target's tier (#980).

    An influence adds its own mods and their ladders (the Hunter's "(90-94)% increased Chaos Damage over Time" is tier 1 of four on a Hunter
    bow): the table is `actions.tiers_of` of a rare of the base with those influences, the one `targets` reads a target's tiers from, and
    `items.tier_table` with no influence. Cached per game data, base and influences.
    """
    held = frozenset(influences)
    key = (id(data), base_id, held)
    hit = _PAGE_TIERS.get(key)
    if hit is not None and hit[0] is data:
        return hit[1]
    table: Mapping[str, int] = tier_table(data, base_id)
    if held:
        probe = Item.build(data, base_id=base_id, item_level=MAX_ITEM_LEVEL, rarity=Rarity.RARE, influences=held)
        try:
            table = tiers_of(data, probe)
        except OutOfScopeError:  # an item class with no influence pool: its tiers are the base's (as `targets` reads them)
            pass
    natural = natural_tiers(data, base_id, table)
    found = TierTable(table, tierless=bool(natural) and max(natural.values()) == 1)
    if key not in _PAGE_TIERS and len(_PAGE_TIERS) >= _PAGE_TIERS_LIMIT:
        del _PAGE_TIERS[next(iter(_PAGE_TIERS))]
    _PAGE_TIERS[key] = (data, found)
    return found


def _tier_note(tiers, mod_ids, min_tier: int | None = None, asked: bool = False) -> str:
    """The tier note of a line that stands for `mod_ids`: `T2`, `T2 or better`, `any tier`; "" for a mod with no tier.

    A mod of a base with no tiers (`TierTable.tierless`, a base jewel) has no tier either (#963). `asked` says the leaf's tier limit
    (`tier_ok`) left a spawning mod out without a written `min_tier` (OR-1, the top tier): the note then names the tiers its candidates have,
    `T1 to T3`. A leaf that leaves none out (`min_tier: any`, or no tier asked) is `any tier`.
    """
    ids = list(mod_ids)
    if getattr(tiers, "tierless", False) or not ids:
        return ""
    if len(ids) == 1:
        return f"T{tiers[ids[0]]}" if ids[0] in tiers else ""
    if min_tier is not None:
        return f"T{min_tier} or better"
    found = sorted({tiers[mod_id] for mod_id in ids if mod_id in tiers})
    if asked and found:
        return f"T{found[0]}" if len(found) == 1 else f"T{found[0]} to T{found[-1]}"
    return "any tier"


# --- a wanted mod drawn at random -----------------------------------------------------------------------


def _leaf_slot(
    data: GameData,
    base_id: str,
    tiers,
    mod_ids,
    min_tier: int | None,
    item_level: int | None = None,
    tier_ok: frozenset[str] | None = None,
    forced: Mapping[str, str] | None = None,
    either: frozenset[str] = frozenset(),
) -> tuple[Side, str, str]:
    """The side, the text and the tier note of a requirement leaf (see the module docstring).

    `forced` are the mods the route's essences force on this item, each with its essence's note (`essence_notes`); None for no route.
    `either` are the ones among them the item may hold with no essence too, where the line is drawn (`essence_scopes`): it names both.
    """
    base_domain = data.base_items[base_id].domain
    sides = {side.value for side in SIDES}
    spawning = sorted(
        (
            mod_id
            for mod_id in mod_ids
            if mod_id in tiers and data.mods[mod_id].generation_type in sides and data.mods[mod_id].domain == base_domain
        ),
        key=lambda mod_id: (tiers[mod_id], mod_id),
    )
    candidates = [mod_id for mod_id in spawning if tier_ok is None or mod_id in tier_ok]  # the leaf's own tier judgement (#457)
    at_level = [mod_id for mod_id in candidates if item_level is None or data.mods[mod_id].required_level <= item_level]
    candidates = at_level or candidates
    if not candidates:
        known = [mod_id for mod_id in mod_ids if mod_id in data.mods and data.mods[mod_id].generation_type in sides]
        if not known:
            raise ValueError(f"no mod of the requirement {sorted(mod_ids)[:3]} is a prefix or a suffix")
        # the mods the leaf's tier judgement accepts first: a leaf is never drawn as another mod of its family (OR-15, #980)
        known.sort(key=lambda mod_id: (tier_ok is not None and mod_id not in tier_ok, data.mods[mod_id].domain not in {base_domain, CRAFTED_DOMAIN}, mod_id))
        mod = data.mods[known[0]]
        if mod.domain == CRAFTED_DOMAIN:
            note = "crafted"
        elif mod.is_essence_only:
            note = essence_tier(data, base_id, mod.id) or "essence only"
        else:
            note = _tier_note(tiers, [known[0]])
        return Side(mod.generation_type), mod_text_of(mod), note
    side = Side(data.mods[candidates[0]].generation_type)
    if len(candidates) == 1:
        tier, essence = _tier_note(tiers, candidates), (forced or {}).get(candidates[0])
        # a mod that also spawns with no essence and may have come either way here: the player sees the same mod, the line says both (#1778)
        both = essence and tier and candidates[0] in either
        return side, mod_text_of(data.mods[candidates[0]]), either_note(tier, essence) if both else essence or tier
    limited = tier_ok is not None and any(mod_id not in tier_ok for mod_id in spawning)  # the leaf's tier limit left some spawning mod out
    if getattr(tiers, "tierless", False):  # no tiers: each mod with its ranges (#963)
        return side, " or ".join(dict.fromkeys(mod_text_of(data.mods[mod_id]) for mod_id in candidates)), _tier_note(tiers, candidates, min_tier, limited)
    note = _tier_note(tiers, candidates, min_tier, limited)
    spanned = _spanned([mod_text_of(data.mods[mod_id]) for mod_id in candidates])
    if spanned is not None and note != "any tier":  # one ladder: its ranges joined and its tiers named (#1709 rule 9, #917)
        found = sorted({tiers[mod_id] for mod_id in candidates if mod_id in tiers})
        consecutive = bool(found) and found[-1] - found[0] + 1 == len(found)  # a span over a tier not accepted would overstate it (checker)
        if consecutive and len(found) == len(candidates) and (min_tier is None or found[-1] == min_tier):  # the page's tiers are the leaf's
            return side, spanned, _tier_list(found)
    # the figures of the tiers the note accepts, not "#" (#1531: R11's "#% increased Evasion Rating · T3 or better", where the player looks
    # for the rolls); only the accepted tiers are spanned, and only a ladder with no gap (a gap would span a tier not accepted)
    taken_ids = candidates if min_tier is None or tier_ok is not None else accepted_by_tier(data, base_id, item_level or MAX_ITEM_LEVEL, frozenset(candidates), min_tier, tiers)
    accepted = [mod_id for mod_id in candidates if mod_id in tiers and mod_id in taken_ids]  # the tier rule is the one in `items.tiers`
    taken = sorted({tiers[mod_id] for mod_id in accepted})
    if note != "any tier" and taken and taken[-1] - taken[0] + 1 == len(taken):
        texts = list(dict.fromkeys(mod_text_of(data.mods[mod_id]) for mod_id in accepted))
        rolled = texts[0] if len(texts) == 1 else _spanned(texts)
        if rolled is not None:
            return side, rolled, note
    return side, _tiers_joined((_hashes(mod_text_of(data.mods[mod_id])) for mod_id in candidates), every=note == "any tier"), note


def one_of(texts) -> str:
    """"one of A / B" for mods of one line each; "one of: A; B" when one is a hybrid, whose own lines are joined by " / " (a card read
    "one of (33-42)% increased Armour / (14-17)% increased Stun and Block Recovery / (80-100)% increased Armour" as three mods)."""
    texts = list(texts)
    return f"one of: {'; '.join(texts)}" if any(" / " in text for text in texts) else f"one of {' / '.join(texts)}"


def one_of_noted(texts, note: str) -> tuple[str, str]:
    """`one_of(texts)` and the slot's note: a "one of: A; B" line (a hybrid among them) carries the note on each member, "one of: A · T1;
    B · T1", since one note after the last member read as that member's alone (crafter on R20 step 8, #2112: "...Burning Damage; ... Mine
    Damage · T1", the Burning line without its tier); a "one of A / B" line keeps the one note after it."""
    texts = list(texts)
    if note and any(" / " in text for text in texts):
        return one_of(f"{text} · {note}" for text in texts), ""
    return one_of(texts), note


def one_of_members(text: str) -> list[str]:
    """The members of a line `one_of` wrote (of a "one of: " line, without the note each member carries, `one_of_noted`)."""
    if text.startswith("one of: "):
        return [member.split(" · ")[0] for member in text.removeprefix("one of: ").split("; ")]
    return text.removeprefix("one of ").split(" / ")


def _tier_list(tiers: list[int]) -> str:
    """"T1", "T1 or T2", "T1 to T3" (consecutive), else "T1, T3 or T4"."""
    if len(tiers) == 1:
        return f"T{tiers[0]}"
    if len(tiers) == 2:
        return f"T{tiers[0]} or T{tiers[1]}"
    if tiers[-1] - tiers[0] + 1 == len(tiers):
        return f"T{tiers[0]} to T{tiers[-1]}"
    return ", ".join(f"T{tier}" for tier in tiers[:-1]) + f" or T{tiers[-1]}"


_SPAN_FIGURE = re.compile(rf"\(\s*(-?{_NUMBER})\s*-\s*(-?{_NUMBER})\s*\)|(?<![\w.])(-?{_NUMBER})(?![\w.])")


def _spanned(texts: list[str]) -> str | None:
    """The texts of the tiers of one ladder as one line with each figure's whole span: "+(100-114) to maximum Life" and "+(115-129) to
    maximum Life" are "+(100-129) to maximum Life", "30% increased Movement Speed" and "35% ..." are "(30-35)% ...". None when the texts are
    not one ladder (another wording, another count of figures). A hybrid's tiers span each of its figures alike ("(27-42)% increased Armour /
    (12-15)% increased Stun and Block Recovery"): a line of "#" is no line a player can match to his item (#917, readers of unseen pages)."""
    if len(texts) < 2:
        return None
    shapes = {_SPAN_FIGURE.sub("#", text) for text in texts}
    if len(shapes) != 1:
        return None
    spans: list[list[float]] = []
    for text in texts:
        figures = []
        for found in _SPAN_FIGURE.finditer(text):
            low, high, alone = found.groups()
            figures.append((float(low), float(high)) if alone is None else (float(alone), float(alone)))
        if spans and len(figures) != len(spans):
            return None
        if not spans:
            spans = [[low, high] for low, high in figures]
        else:
            for span, (low, high) in zip(spans, figures, strict=True):
                span[0], span[1] = min(span[0], low, high), max(span[1], low, high)
    shape = next(iter(shapes))
    pieces = shape.split("#")
    if len(pieces) - 1 != len(spans):  # a "#" the text held already: not a figure to span
        return None
    out = pieces[0]
    for (low, high), piece in zip(spans, pieces[1:], strict=True):
        out += (_shown(low) if low == high else f"({_shown(low)}-{_shown(high)})") + piece
    return out


# --- the card of a concrete item ------------------------------------------------------------------------


def _fill(rows: list[Slot], limit: int, filler: Slot = EMPTY) -> tuple[Slot, ...]:
    return (*rows, *(filler,) * max(0, limit - len(rows)))


def card_of_item(
    data: GameData, item: Item, *, tiers: bool = False, rolled: bool = True, filler: Slot = EMPTY
) -> ItemCard:
    """The card of a concrete item: its mods with their rolled values, the empty slots of a rare's capacity.

    Within a side the fractured mods come first, then the other mods, then the crafted ones. A Magic item shows
    one prefix and one suffix slot (#962), a normal or rare one the capacity of a rare, the slots it cannot fill as `filler`. With `tiers` a mod carries
    its tier as the note; with `rolled` False it shows the range of its tier, not the roll.
    """
    table = page_tiers(data, item.base_id, item.influences) if tiers else TierTable()
    base_implicits = data.base_items[item.base_id].implicits
    shown_implicits = tuple(  # the base's implicit first, then the Eldritch ones by grade
        # an item carries every implicit of its base (#484), at a roll the state does not hold: without `rolled` the base's own shows its range
        Slot(mod_text(data.mods[entry.mod_id]), "implicit")
        if not rolled and entry.mod_id in base_implicits
        else _stored_implicit(data, entry)
        for entry in sorted(item.implicits, key=lambda entry: (entry.grade, entry.mod_id))
    )
    offer = tuple(
        Slot(mod_text(mod), "mod", _marks(mod), _tier_note(table, [mod.id]))
        for mod in (data.mods[mod_id] for mod_id in item.veil_offer)
    )
    sides: dict[Side, tuple[Slot, ...]] = {}
    for side in SIDES:
        entries = sorted(
            item.mods_on(data, side), key=lambda entry: (not entry.fractured, entry.crafted, entry.mod_id)
        )
        rows = []
        for entry in entries:
            mod = data.mods[entry.mod_id]
            marks = (*(("fractured",) * entry.fractured), *(("crafted",) * entry.crafted), *_marks(mod))
            tone: Tone = "crafted" if entry.crafted else "mod"
            rows.append(Slot(mod_text(mod, entry.values if rolled else None), tone, marks, _tier_note(table, [mod.id])))
        sides[side] = _fill(rows, _capacity(data, item.base_id, side, item.rarity), filler)
    influences = tuple(influence.value.title() for influence in sorted(item.influences))
    quality = _quality(_kind(item.quality), item.quality.percent) if item.quality is not None else ""
    properties = _properties(
        _title(item.rarity), item.item_level, influences, "corrupted" if item.corrupted else "", quality,
        memory_strands_line(item.memory_strands) or "",
    )  # fmt: skip
    return ItemCard(
        data.base_items[item.base_id].name,
        properties,
        shown_implicits,
        (),
        sides[Side.PREFIX],
        sides[Side.SUFFIX],
        offer,
    )


# --- the card of the target -----------------------------------------------------------------------------


def card_of_target(
    data: GameData, target: Target, start: Item | None = None, forced: Mapping[str, str] | None = None, either: Iterable[str] = ()
) -> ItemCard:
    """The goal as an item: a wanted slot per requirement leaf on its mod's side, the rest `any mod or empty`.

    A leaf drawn from several mods says `any of N tiers` and writes its ranges as `#`. A k-of-n group is
    said once, in `groups`: its heading and its members, which are not slots of a side (OR-15). An implicit
    requirement is a wanted implicit, the quality requirement a property pill. A leaf that a fractured mod of
    `start` meets (the item the route starts from; the target's own start item when None) is that mod with its
    tier, marked `fractured`: the finished item holds it, since a fracture never leaves the item (#895). `forced`
    are the mods the route's essences force (`essence_notes`): a leaf one of them meets says the essence's tier; `either` are the ones the
    finished item may hold with no essence too (`essence_scopes`, its entry 0): such a leaf says its tier, `T1` (#2106).
    """
    either = frozenset(either)
    begin = target.start_item if start is None else start
    tiers = page_tiers(data, target.base_id, target.influences | begin.influences)
    wanted: dict[Side, list[Slot]] = {side: [] for side in SIDES}
    groups: list[Group] = []
    held = begin.fractured_mods

    def leaf(node, member: bool = False) -> tuple[Side, Slot]:
        """The slot of a leaf; a `member` of a group says its side in words (which of the open slots it would take)."""
        entry = fractured_meeting(node, held)
        if entry is not None:
            mod = data.mods[entry.mod_id]
            side, text, marks = Side(mod.generation_type), mod_text_of(mod), ("fractured",)
            tier_note = _tier_note(tiers, [mod.id]) or essence_tier(data, target.base_id, mod.id)  # an essence-only mod has no tier of the ladder
        else:
            side, text, tier_note = _leaf_slot(data, target.base_id, tiers, node.mod_ids, node.min_tier, target.item_level, node.tier_ok, forced, either)
            marks = ()
        tier_note = _note(tier_note, roll_note(node.min_roll))
        return side, Slot(text, "wanted", (*((side.value,) if member else ()), *marks), tier_note)

    reserved: list[tuple[Side, int, Slot]] = []  # the slots a group fills on its one side (#1533)

    def add(nodes) -> None:
        for node in nodes:
            if isinstance(node, KOfN):
                if any(isinstance(member, KOfN) for member in node.of):
                    raise ValueError(NESTED_GROUP)
                drawn = [leaf(member, member=True) for member in node.of]
                members = tuple(slot for _, slot in drawn)
                heading = f"at least {node.at_least} of {len(node.of)} of these:"
                sides = {side for side, _ in drawn}
                if len(sides) == 1:  # every member on one side: the group fills `at_least` of its slots, each one of the members (#1533), said there only (#1787)
                    side = sides.pop()
                    # a member the start item holds fractured is a slot of its own, as a leaf it meets is, with its mark (checker of read13):
                    # the item holds it for good, and the group's slots say the members it may still take
                    held_here = [(member, slot) for member, (_, slot) in zip(node.of, drawn) if "fractured" in slot.marks]
                    for member, _ in held_here:
                        wanted[side].append(leaf(member)[1])
                    rest = tuple(slot for slot in members if "fractured" not in slot.marks)
                    need = node.at_least - len(held_here)
                    if need <= 0 or not rest:  # the fractured members fill the group: its slots are theirs
                        groups.append(Group(heading, members, wanted[side][-1], side))
                    else:
                        slot = group_slot(rest)
                        groups.append(Group(heading, members, slot, side))
                        reserved.append((side, need, slot))
                else:
                    groups.append(Group(heading, members))
                continue
            side, slot = leaf(node)
            wanted[side].append(slot)

    add(target.requirements)
    needed = _needed_multimod(data, target, begin)
    if needed is not None and len(wanted[needed[0]]) < _capacity(data, target.base_id, needed[0]):  # never a line past the side's slots (#1533)
        wanted[needed[0]].append(needed[1])
    for side, count_, slot in reserved:  # after the mods named alone: a group's slot is any of its members, the slots left over are open
        room = _capacity(data, target.base_id, side) - len(wanted[side])
        if room < count_:  # the side has no room for the whole group: it is said under the card only, as a group of both sides is (checker)
            groups = [Group(group.heading, group.members) if group.slot is slot else group for group in groups]
            continue
        wanted[side] += [slot] * count_
    influences = tuple(influence.value.title() for influence in sorted(target.influences))
    need = target.quality
    quality = _quality(_kind(need), need.min_percent, " or more") if need is not None else ""
    properties = _properties(_title(Rarity.RARE), target.item_level, influences, "", quality)
    prefixes, suffixes = (
        _fill(wanted[side], _capacity(data, target.base_id, side), ANY_OR_EMPTY) for side in SIDES
    )
    # a wished implicit is drawn once, with the roll asked, in the place of the base's range of it (#1234, crafter on R06)
    wished = {_hashes(mod_text_of(data.mods[mod_id])) for wish in target.implicits for mod_id in wish.mod_ids}
    held = tuple(slot for slot in _implicits(data, target.base_id) if _hashes(slot.text) not in wished)
    implicits = (*held, *(_wanted_implicit(data, wish) for wish in target.implicits))
    return ItemCard(data.base_items[target.base_id].name, properties, implicits, (), prefixes, suffixes, groups=tuple(groups))


def _needed_multimod(data: GameData, target: Target, start: Item) -> tuple[Side, Slot] | None:
    """The multimod ("Can have up to 3 Crafted Modifiers") as a slot of the target card when the target asks more crafted mods than the item
    holds without it (one, two with the enchantment of the extra crafted slot), and does not ask the multimod itself: the finished item
    cannot be without it, so its slot is never "any mod or empty" (#1614, R14's +2 Support Gems and Chaos Damage over Time Multiplier).
    A leaf counts when a crafted mod alone meets it; a k-of-n group by the members it must take among those (its `at_least` past the others).
    None otherwise."""
    multimods = [mod for mod in data.mods.values() if mod.domain == CRAFTED_DOMAIN and Metamod.MULTIPLE_CRAFTED_MODS.value in mod.families]
    if not multimods:
        return None
    ids = {mod.id for mod in multimods}

    def only_crafted(node) -> bool:
        known = [mod_id for mod_id in node.mod_ids if mod_id in data.mods]
        return bool(known) and all(data.mods[mod_id].domain == CRAFTED_DOMAIN for mod_id in known)

    crafted = 0
    for node in target.requirements:
        members = node.of if isinstance(node, KOfN) else (node,)
        if any(not isinstance(member, KOfN) and member.mod_ids & ids for member in members):
            return None  # the target asks the multimod: its own line draws it
        if isinstance(node, KOfN):
            others = sum(1 for member in node.of if isinstance(member, KOfN) or not only_crafted(member))
            crafted += max(0, node.at_least - others)
        elif only_crafted(node):
            crafted += 1
    if crafted <= crafted_limit_of(data, multimod=False, enchantment=start.enchantment):
        return None
    mod = min(multimods, key=lambda mod: mod.id)
    return Side(mod.generation_type), Slot(mod_text_of(mod), "wanted", (), "crafted, to hold the other crafted mods", stands_for="needed")


def with_quality(card: ItemCard, need) -> ItemCard:
    """`card` once a finish step gave it the quality `need` asks (#1234): the quality's pill beside the rarity and item level, as a target's."""
    shown = _quality(_kind(need), need.min_percent, " or more")
    properties = [entry for entry in card.properties if "quality" not in entry.lower()]
    at = next((index for index, entry in enumerate(properties) if entry in ("corrupted",) or entry.startswith("Memory Strands")), len(properties))
    return replace(card, properties=(*properties[:at], shown, *properties[at:]))


def with_implicits(card: ItemCard, data: GameData, wishes: Iterable[ImplicitRequirement]) -> ItemCard:
    """`card` once a finish step rolled its implicit as `wishes` ask (#1234): each wished implicit's line with the roll asked, in the place
    of the implicit's range."""
    wishes = tuple(wishes)
    texts = {_hashes(mod_text_of(data.mods[mod_id])) for wish in wishes for mod_id in wish.mod_ids}
    kept = tuple(slot for slot in card.implicits if _hashes(slot.text) not in texts)
    return replace(card, implicits=(*kept, *(_wanted_implicit(data, wish) for wish in wishes)))


def roll_note(min_roll) -> str:
    """The rolls a requirement asks of its mod, one per limited stat ("roll 12 or more"); "" for none. An explicit mod says it on the target
    card and wherever a line names it, as an implicit does: the plan re-rolls until it is reached (#1433, R06's Attributes at 12)."""
    rolls = [str(roll) for roll in min_roll or () if roll is not None]
    if not rolls:
        return ""
    return f"roll {rolls[0]} or more" if len(rolls) == 1 else f"rolls {' and '.join(rolls)} or more"


LOWER_TIER = "a lower tier than asked"  # the note of a wanted family's mod below the tier the target asks (#1709 rule 9; was "tier too low")


def below_note(asks_tier: bool, min_roll) -> str:
    """Why a mod of a wanted family does not meet its leaf: its tier, or its roll under the one asked ("below roll 12"); `asks_tier` when
    the leaf judges a tier too."""
    rolls = [roll for roll in min_roll or () if roll is not None]
    if not rolls:
        return LOWER_TIER
    below = "below roll " + " / ".join(map(str, rolls))
    return below if not asks_tier else f"{LOWER_TIER} or {below}"


def _top_roll_text(data: GameData, wish: ImplicitRequirement) -> str | None:
    """The game's text of an implicit whose every asked roll is the top of its stat's range ("+35 to Strength" for "+(25-35) to Strength"
    asked at 35): one value only can meet it, so the card says that value as the game prints it, not a range and a roll note. None otherwise."""
    if len(wish.mod_ids) != 1 or not wish.min_roll or any(roll is None for roll in wish.min_roll):
        return None
    mod = data.mods[next(iter(wish.mod_ids))]
    if len(wish.min_roll) != len(mod.stats):
        return None
    values = []
    for stat, roll in zip(mod.stats, wish.min_roll, strict=True):
        top = max(stat.min, stat.max)
        if roll != top:
            return None
        values.append(top)
    text = mod_text(mod, values)
    return None if _RANGE.search(text) else text  # a range the stats could not fill: the range and its roll note say it (checker)


def _wanted_implicit(data: GameData, wish: ImplicitRequirement) -> Slot:
    """An implicit requirement: the texts of its mods with `#` for the ranges, then the grade and rolls asked for."""
    grade = f"grade {wish.min_grade} or better" if wish.min_grade is not None else ""
    top = _top_roll_text(data, wish)
    if top is not None:  # the roll asked is the top of the range: the game's own text of that roll, "+35 to Strength" (#1696 point 5)
        return Slot(top, "wanted", (), grade)
    texts = dict.fromkeys(_hashes(mod_text_of(data.mods[mod_id])) for mod_id in sorted(wish.mod_ids))
    rolls = [f"roll {roll} or more" for roll in wish.min_roll or () if roll is not None]
    return Slot(" or ".join(texts), "wanted", (), _note(grade, *rolls))


# --- the card of the state after a step -----------------------------------------------------------------


def tracks_junk(abstraction) -> bool:
    """Whether the abstraction keeps the mods that are not fractured (an enabled action reads them).

    The abstraction has no public flag for it; this reads `abstraction._kinds.tracked`.
    """
    return abstraction._kinds.tracked


@dataclass
class _Rows:
    """What one state says about each side: the rows it names, and the junk it counts (tracked only)."""

    rows: dict[Side, list[Slot]]
    junk: dict[Side, int]


class _StateReader:
    """Reads compressed states of one abstraction into rows; keeps what it looked up."""

    def __init__(
        self, abstraction, start: Item | None = None, forced: Mapping[str, str] | None = None, influences: Iterable[Influence] = ()
    ) -> None:
        """`start` is the item the route starts from: its fractured mods are the ones a state's fractured entries of their class are (#895).
        `forced` are the mods the route's essences force, each with its essence's note (`essence_notes`): a leaf line says it. The tiers
        are those of the item with `influences` and the start item's (`page_tiers`): the target's, so a leaf reads as on the target card."""
        self.ab = abstraction
        self.data: GameData = abstraction.data
        self.tiers = page_tiers(self.data, abstraction.base_id, {*influences, *(start.influences if start is not None else ())})
        self.tracked = tracks_junk(abstraction)
        self._held = tuple(self.data.mods[entry.mod_id] for entry in start.fractured_mods) if start is not None else ()
        self._forced = dict(forced or {})
        self._scope: tuple[tuple[str, bool], ...] | None = None  # where the lines are drawn (`within`); None: outside a step
        self.scopes: Mapping[int, Mapping[str, bool]] = {}  # per step number, its `essence_scopes` (the route's view sets them; none: no step's)
        self._leaves: dict[tuple[int, tuple[tuple[str, bool], ...] | None], tuple[Side, str, str]] = {}
        self._below: dict[int, str] = {}
        self._fractured: dict[tuple[str, tuple[Status, ...], tuple[tuple[str, bool], ...] | None], tuple[Side, Slot]] = {}
        self._families: dict[tuple[Side, str], Slot] = {}
        # the cards drawn, by their items and where the lines are drawn (`within`): a page asks the card of the same items in the same step
        # many times (a step's result, the next step's row, a look-alike row), and each was drawn anew (#2328: 18 cards of 962,201 items
        # read on a plan of 183,499 states, 11 distinct). A card is frozen, so the one drawn is the one given again.
        self.cards: dict[tuple[tuple[CompressedState, ...], tuple[tuple[str, bool], ...] | None], ItemCard] = {}

    def within[T](self, scope: Mapping[str, bool], draw: Callable[..., T], *args) -> T:
        """`draw(*args)` with the leaf lines drawn as at one step of the route (#1778): `scope` is that step's of `essence_scopes`, the forced
        mods an essence step can have given its items, each with whether they may hold it with no essence too. A forced mod not in it says
        its tier. Outside `within`, a forced mod says its essence."""
        before, self._scope = self._scope, tuple(sorted(scope.items()))
        try:
            return draw(*args)
        finally:
            self._scope = before

    def finished_either(self) -> frozenset[str]:
        """The forced mods the finished item may hold with no essence too (`essence_scopes`, entry 0): `card_of_target`'s `either`."""
        return frozenset(mod for mod, also in self.scopes.get(0, {}).items() if also)

    def forced_here(self) -> tuple[dict[str, str], frozenset[str]]:
        """The forced mods a leaf line says an essence of, and those it says both of, where the lines are drawn (`within`): what
        `card_of_target` takes to draw the target's groups under a step's card as that step has them. Outside a step, the finished item's."""
        if self._scope is None:
            return dict(self._forced), self.finished_either()
        scope = dict(self._scope)
        return {mod: note for mod, note in self._forced.items() if mod in scope}, frozenset(mod for mod, also in scope.items() if also)

    def at_step[T](self, number: int, draw: Callable[..., T], *args) -> T:
        """`draw(*args)` within the scope of step `number` of `scopes` (`within`); as it is when the reader has no scope for that step. A step's
        row draws the lists of the steps its items go to, so each such list is drawn within its own step, not the row's (#1778)."""
        scope = self.scopes.get(number)
        return draw(*args) if scope is None else self.within(scope, draw, *args)

    def leaf(self, index: int) -> tuple[Side, str, str]:
        """The side, text and tier note of the goal leaf number `index`, where the lines are drawn (`within`)."""
        key = (index, self._scope)
        if key not in self._leaves:
            if self._scope is None:
                forced, either = self._forced, frozenset()
            else:
                scope = dict(self._scope)
                forced = {mod: note for mod, note in self._forced.items() if mod in scope}
                either = frozenset(mod for mod, also in scope.items() if also)
            leaf: Wanted = self.ab.goal.leaves[index]
            side, text, note = _leaf_slot(
                self.data, self.ab.base_id, self.tiers, leaf.mod_ids, leaf.min_tier, self.ab.item_level, leaf.tier_ok, forced, either
            )
            self._leaves[key] = (side, text, _note(note, roll_note(leaf.min_roll)))
        return self._leaves[key]

    def below(self, index: int) -> str:
        """The text of the lower tiers of leaf `index`, the mods of its family that spawn on the base at the item level and that its tier
        judgement leaves out, spanned as one line ("(25-79)% increased Armour"); its text with every figure a `#` where they are no one ladder."""
        if index not in self._below:
            leaf: Wanted = self.ab.goal.leaves[index]
            sides = {side.value for side in SIDES}
            domain = self.data.base_items[self.ab.base_id].domain
            lower = sorted(
                (
                    mod_id
                    for mod_id in leaf.mod_ids
                    if mod_id in self.tiers and mod_id in self.data.mods and (leaf.tier_ok is not None and mod_id not in leaf.tier_ok)
                    and self.data.mods[mod_id].generation_type in sides and self.data.mods[mod_id].domain == domain
                    and (self.ab.item_level is None or self.data.mods[mod_id].required_level <= self.ab.item_level)
                ),
                key=lambda mod_id: (self.tiers[mod_id], mod_id),
            )
            texts = [mod_text_of(self.data.mods[mod_id]) for mod_id in lower]
            spanned = _spanned(texts) if len(texts) > 1 else (texts[0] if texts else None)
            self._below[index] = spanned if spanned is not None and leaf.min_roll is None else _below_text(self.leaf(index)[1])
        return self._below[index]

    def short_roll(self, index: int) -> tuple[str, str] | None:
        """For a leaf that asks one mod at a roll floor and judges no tier (R06's (10-12)% increased Attributes at roll 12), what its BELOW
        is: that very tier rolled under the floor, as its text and the note "T1, rolled 10 or 11" (one value "rolled 11", more "rolled 6 to
        8"). None for any other leaf: there a BELOW may be a lower tier (`below_note`). The other tiers of the ladder are no BELOW of such a
        leaf: the plan holds them as unwanted mods (handoff-r06-divine.md)."""
        leaf: Wanted = self.ab.goal.leaves[index]
        if leaf.tier_ok is not None or not leaf.min_roll or len(leaf.mod_ids) != 1 or getattr(leaf, "not_crafted", False):
            return None
        mod = self.data.mods.get(next(iter(leaf.mod_ids)))
        if mod is None or len(mod.stats) != len(leaf.min_roll):
            return None
        parts = []
        for stat, roll in zip(mod.stats, leaf.min_roll, strict=True):
            if roll is None:
                continue
            low, high = int(min(stat.min, stat.max)), int(roll) - 1
            if high < low:
                return None
            parts.append(str(low) if low == high else f"{low} or {high}" if high == low + 1 else f"{low} to {high}")
        if not parts:
            return None
        _, text, note = self.leaf(index)
        tier = note.split(", roll")[0] if note and not note.startswith("roll") else ""
        rolled = "rolled " + " or ".join(parts)  # BELOW: any one asked stat short (checker)
        return text, f"{tier}, {rolled}" if tier else rolled

    def wanted(self, indexes: Sequence[int], status: Status) -> Slot:
        """The row of a mod that gives the leaves `indexes` this `status` (PASSING or BELOW)."""
        texts, notes = [], []
        for index in indexes:
            _, text, tier_note = self.leaf(index)
            short = self.short_roll(index) if status is not Status.PASSING else None
            if short is not None:  # the asked tier rolled short, by its own text: "below roll 12" was read as any Attributes mod (R06)
                texts.append(short[0])
                notes.append(short[1])
                continue
            texts.append(text if status is Status.PASSING else self.below(index))
            leaf = self.ab.goal.leaves[index]
            notes.append(tier_note if status is Status.PASSING else below_note(leaf.tier_ok is not None, leaf.min_roll))
        return Slot(" / ".join(dict.fromkeys(texts)), "wanted", (), _note(*dict.fromkeys(notes)))

    def fractured(self, mod_id: str, contribution: tuple[Status, ...]) -> tuple[Side, Slot]:
        """A fractured mod stands for every tier of its families, side and domain that gives the same contribution."""
        key = (mod_id, contribution, self._scope)  # a fractured wanted mod is drawn as its leaf, whose note follows the scope (`within`)
        if key not in self._fractured:
            self._fractured[key] = self._fractured_row(mod_id, contribution)
        return self._fractured[key]

    def _fractured_row(self, mod_id: str, contribution: tuple[Status, ...]) -> tuple[Side, Slot]:
        if mod_id not in self.data.mods:  # held as its family type: the state knows its side and what it gives the goal, not which mod it is
            side = self.ab._kinds.side_of(mod_id)
            best = max(contribution, default=Status.ABSENT)
            if best is Status.ABSENT:
                return side, Slot(FAMILY_TYPE_TEXT, "mod", ("fractured",))
            wanted = self.wanted([i for i, status in enumerate(contribution) if status is best], best)  # a wanted mod fractured: named (#1442)
            return side, replace(wanted, tone="wanted" if best is Status.PASSING else "mod", marks=("fractured", *wanted.marks))
        mod = self.data.mods[mod_id]
        kind = (mod.families, mod.generation_type, mod.domain)
        own = [held for held in self._held if (held.families, held.generation_type, held.domain) == kind and self.ab._drawn_contribution(held) == contribution]
        stands_for = [
            other.id
            for other in self.data.mods.values()
            if (other.families, other.generation_type, other.domain) == kind
            and other.id in self.tiers
            and self.ab._drawn_contribution(other) == contribution
        ]
        if own:  # the start item's own fractured mod: the item holds exactly this one (a fracture never leaves it)
            mod = own[0]
            text = mod_text(mod)
            note = _tier_note(self.tiers, [mod.id])
        elif len(stands_for) < 2:
            if stands_for and mod_id not in stands_for:  # the state names another mod of the class (an essence-only one, say)
                mod = self.data.mods[stands_for[0]]
            text = mod_text(mod)
            note = _tier_note(self.tiers, [mod.id])
        else:  # the texts of the tiers, as the target card writes a leaf drawn from several mods
            stands_for.sort(key=lambda other: (self.tiers[other], other))
            mod = self.data.mods[stands_for[0]]
            note = _tier_note(self.tiers, stands_for)
            text = _tiers_joined((_hashes(mod_text_of(self.data.mods[other])) for other in stands_for), every=note == "any tier")
        tone: Tone = "wanted" if Status.PASSING in contribution else "mod"
        return Side(mod.generation_type), Slot(text, tone, ("fractured", *_marks(mod)), note)

    def crafted(self, slot: StateSlot) -> Slot:
        mod = self.data.mods[slot.kind]
        return Slot(mod_text(mod), "crafted", ("crafted", *_marks(mod)))

    def family(self, slot: StateSlot) -> Slot:
        """A slot of a family told apart: a mod of that family on its side, with the tiers it can have. A veiled mod is drawn as the game
        names it, "Veiled Prefix" or "Veiled Suffix": the Unveil turns it into a pick from its offer, and a card that drew it as "any mod"
        hid what the Veiled Chaos Orb made (#1644)."""
        key = (slot.side, slot.kind)
        mod = self.data.mods.get(slot.kind)
        if mod is not None and mod.domain == VEILED_DOMAIN:
            return Slot(f"Veiled {slot.side.value.title()}", "mod", ("veiled",))
        if key not in self._families:
            row = self._family_row(slot)
            tags = kind_tags(slot.kind)
            if row == ANY_MOD and tags:  # a mod the plan tells apart by its tag only: the card says the tag, as the step's list reads it (#1725, R14)
                row = Slot(f"any {' and '.join(sorted(tags))} mod", "any")
            self._families[key] = row
        return self._families[key]

    def _family_row(self, slot: StateSlot) -> Slot:
        """The mods of the slot's family a slot of that kind can hold, as the abstraction finds them (`_kinds._find_mod`): the base's domain and the
        extra explicit ones, never a crafted mod nor a mod unveiled from the pool, which has a kind of its own (#1442: a Jun mod read as a ring's
        Mana prefix). The mods that spawn on the base come first; a family none of whose mods does is one only an essence gives (Avoid being
        Frozen on boots), said by the mods an essence forces on this base, each with its essence; none forced here leaves "any mod"."""
        domains = ({self.data.base_items[self.ab.base_id].domain} | EXPLICIT_EXTRA_DOMAINS) - {CRAFTED_DOMAIN, UNVEILED_DOMAIN}
        held = [
            mod
            for mod_id, mod in self.data.mods.items()
            if mod.generation_type == slot.side.value and mod.domain in domains and ("|".join(mod.families) or f"#{mod_id}") == slot.kind
        ]
        family = [mod for mod in held if mod.id in self.tiers]
        if not family:  # a family only an essence gives on this base: its mods, each with the essence that forces it, as a leaf line says it
            own = [(mod, self._forced[mod.id]) for mod in held if mod.id in self._forced]  # the route's own essence gives it (#1709 rule 9)
            forced = own or [(mod, essence_tier(self.data, self.ab.base_id, mod.id)) for mod in held if mod.is_essence_only]
            forced = [(mod, note) for mod, note in forced if note]
            if not forced:
                return ANY_MOD
            if len(forced) == 1:
                mod, note = forced[0]
                return Slot(mod_text(mod), "mod", tuple(mark for mark in _marks(mod) if mark != "essence only"), note)
            text = _tiers_joined(_hashes(mod_text_of(mod)) for mod, _ in forced)
            return Slot(text, "mod", tuple(mark for mark in _marks(forced[0][0]) if mark != "essence only"), " or ".join(dict.fromkeys(note for _, note in forced)))
        ordered = sorted(family, key=lambda mod: (self.tiers.get(mod.id, 0), mod.id))
        if len(ordered) == 1:
            return Slot(mod_text(ordered[0]), "mod", _marks(ordered[0]), _tier_note(self.tiers, [ordered[0].id]))
        note = _tier_note(self.tiers, [mod.id for mod in ordered])
        # the family's figures from its lowest tier to its highest, as the game shows a roll (#1531: R13's "no #% increased Elemental Damage
        # with Attack Skills", where a player looks for "(5-10)%"); "#" only where the tiers are no one ladder
        text = _spanned([mod_text_of(mod) for mod in ordered]) or _tiers_joined((_hashes(mod_text_of(mod)) for mod in ordered), every=note == "any tier")
        return Slot(text, "mod", _marks(ordered[0]), note)

    def read(self, state: CompressedState) -> _Rows:
        if len(state.status) != len(self.ab.goal.leaves):
            raise ValueError("the state comes from another abstraction: its goal has other leaves")
        fractured: dict[Side, list[Slot]] = {side: [] for side in SIDES}
        wanted: dict[Side, list[Slot]] = {side: [] for side in SIDES}
        others: dict[Side, list[Slot]] = {side: [] for side in SIDES}
        crafted: dict[Side, list[Slot]] = {side: [] for side in SIDES}
        junk = {side: 0 for side in SIDES}
        for entry in state.fractured:
            side, row = self.fractured(entry.mod_id, entry.contribution)
            fractured[side].append(row)
        for slot in state.slots:
            if slot.crafted:
                crafted[slot.side].append(self.crafted(slot))
                continue
            passing = [index for index, status in enumerate(slot.contribution) if status is Status.PASSING]
            below = [index for index, status in enumerate(slot.contribution) if status is Status.BELOW]
            if passing:
                wanted[slot.side].append(self.wanted(passing, Status.PASSING))
            elif below:
                wanted[slot.side].append(self.wanted(below, Status.BELOW))
            elif slot.kind:
                others[slot.side].append(self.family(slot))
            else:
                junk[slot.side] += 1
        if not self.tracked:
            for index, status in enumerate(state.status):
                explained = any(entry.contribution[index] is status for entry in state.fractured) or any(
                    slot.crafted and slot.contribution[index] is status for slot in state.slots
                )
                if status is not Status.ABSENT and not explained:
                    wanted[self.leaf(index)[0]].append(self.wanted([index], status))
        rows = {side: [*fractured[side], *wanted[side], *others[side], *crafted[side]] for side in SIDES}
        return _Rows(rows, junk)


def _rank(row: Slot) -> int:
    """Fractured rows first, then wanted, other mods, crafted ones."""
    if "fractured" in row.marks:
        return 0
    return {"wanted": 1, "crafted": 3}.get(row.tone, 2)




BELOW_NOTES = (LOWER_TIER, "below roll")  # the note of a wanted family's row below what the target asks: on a joined card, one of the "any mod" slots


def _is_lower(row: Slot) -> bool:
    """A row the plan's next decision may read that a joined card draws as a mod of a count (#1725): a wanted family's mod below what the
    target asks, not fractured, or a mod told apart by its tag only ("any attack mod")."""
    if row.tone == "any":
        return row.text.startswith("any ") and row.text.endswith(" mod") and row != ANY_MOD
    return row.tone == "wanted" and "fractured" not in row.marks and row.note.startswith(BELOW_NOTES)


def _lower_slots(lower: list[list[Slot]], counts: list[int], room: int) -> list[Slot]:
    """The slots of the mods the states of a joined card hold beside its shared rows, one position at a time: per state its lower tiers of
    wanted families first (`lower`), then its other mods, `counts[i]` in all. A position where every state holds a lower tier names it (one
    of the families when they differ) with its note, "#% increased Energy Shield · a lower tier than asked"; where each state holds a lower tier
    or nothing, "a lower tier of #% increased Energy Shield or empty"; else `any mod` where every state holds a mod there and `any mod or
    empty` where some do not. The count of `any mod` and `any mod or empty` slots is the one of the states' counts, as before (#1725: R08's
    "no other prefix" row drew its lower tier of Energy Shield as "any mod", and readers read it as another mod)."""
    found: list[Slot] = []
    for at in range(min(max(counts, default=0), room)):
        here = [each[at] if at < len(each) else None for each in lower]
        filled = [at < count for count in counts]
        if all(here) and all(row.tone == "any" for row in here):  # a tag every state's mod there has: said when it is one tag
            found.append(here[0] if len({row.text for row in here}) == 1 else ANY_MOD)
        elif all(here) and all(row.tone == "wanted" for row in here):
            texts = sorted(dict.fromkeys(row.text for row in here))
            note = _note(*dict.fromkeys(row.note for row in here))
            text, note = (texts[0], note) if len(texts) == 1 else one_of_noted(texts, note)  # a hybrid's "one of:" notes each member (#2112)
            found.append(Slot(text, "wanted", (), note))
        elif all(here):
            found.append(ANY_MOD)
        elif all(row is not None and row.tone == "wanted" or not full for row, full in zip(here, filled)) and any(here):
            texts = sorted(dict.fromkeys(row.text for row in here if row is not None))
            found.append(Slot(f"a lower tier of {' or '.join(texts)} or empty", "any"))
        elif all(row is not None and row.tone == "any" or not full for row, full in zip(here, filled)) and len({row.text for row in here if row is not None}) == 1:
            found.append(Slot(f"{next(row.text for row in here if row is not None)} or empty", "any"))
        else:
            found.append(ANY_MOD if all(filled) else ANY_OR_EMPTY)
    return found


def _shared_rows(per_state: list[list[Slot]]) -> tuple[list[Slot], list[list[Slot]]]:
    """The rows every state has (as many times as each has it at least), and per state the rows it has beside them."""
    counts = [Counter(rows) for rows in per_state]
    shared = reduce(and_, counts)
    rest = [list((count - shared).elements()) for count in counts]
    return sorted(shared.elements(), key=_rank), rest


SOME_FRACTURED = "fractured on some of these items"


def _shared_whatever_marks(rows: list[Slot], rest: list[list[Slot]], some_note: bool = True) -> tuple[list[Slot], list[list[Slot]]]:
    """`rows` and, per state, the `rest` it holds beside them, with a wanted mod every state holds, some fractured and some not, moved to
    `rows`: named with the marks all of them have and the note that some hold it fractured (#1955: R13 step 10's Result 1 drew the Life T1
    every item there holds as "any mod", six holding it plain and three fractured, and a player may annul it as junk). With `some_note`
    False the note is left off: the card says which mods are fractured in one line of its own (`fractured_line`, #2149)."""
    def key(row: Slot) -> tuple:
        return (row.text, row.tone, row.note, tuple(mark for mark in row.marks if mark != "fractured"))

    if not rest or any(not each for each in rest):
        return rows, rest
    counts = [Counter(key(row) for row in each if row.tone == "wanted") for each in rest]
    common = reduce(and_, counts)
    if not common:
        return rows, rest
    rest = [list(each) for each in rest]
    for (text, tone, note, marks), times in sorted(common.items()):
        for _ in range(times):
            fractured = 0
            for each in rest:
                row = next(row for row in each if key(row) == (text, tone, note, marks))
                fractured += "fractured" in row.marks
                each.remove(row)
            some = 0 < fractured < len(rest)
            rows.append(Slot(text, tone, ((*marks, "fractured") if fractured == len(rest) else marks), _note(note, SOME_FRACTURED) if some and some_note else note))
    return sorted(rows, key=_rank), rest


def _join_properties(states: Sequence[CompressedState], item_level: int) -> tuple[str, ...]:
    rarities = [rarity for rarity in _RARITY_ORDER if any(state.flags.rarity is rarity for state in states)]
    rarity = " or ".join(_title(entry) for entry in rarities)
    influences = []
    for influence in sorted(Influence):
        holding = sum(influence in state.flags.influences for state in states)
        if holding:
            influences.append(influence.value.title() + ("" if holding == len(states) else " (some)"))
    corrupted = sum(state.flags.corrupted for state in states)
    shown = "" if not corrupted else "corrupted" if corrupted == len(states) else "corrupted (some)"
    return _properties(rarity, item_level, influences, shown)


def card_of_states(abstraction, states: Sequence[CompressedState], reader: _StateReader | None = None) -> ItemCard:
    """The item after a step: the join of the compressed `states` it can be in (see the module docstring).

    `reader` is the `_StateReader` of `abstraction` when the caller draws many cards (it keeps what it looked up).
    A compressed state holds no implicits, quality or offer yet (ticket #69), so the card shows the base's
    implicits as ranges, no quality and no offer. Raises `ValueError` for no state, and for a state that belongs to another goal.
    """
    if not states:
        raise ValueError("a card needs at least one state")
    reader = reader or _StateReader(abstraction)
    key = (tuple(states), reader._scope)  # what the card reads: its items, in order, and the step its lines are drawn in (#2328)
    card = reader.cards.get(key)
    if card is None:
        card = reader.cards[key] = _card_of_states(abstraction, key[0], reader)
    return card


def _card_of_states(abstraction, states: Sequence[CompressedState], reader: _StateReader) -> ItemCard:
    """`card_of_states`, drawn: the reader keeps it."""
    data, base_id = reader.data, abstraction.base_id
    read = [reader.read(state) for state in states]
    # each item's fractured rows, one entry per fractured mod (two "an unwanted mod" are two): the Fracturing Orb leaves one, the model allows more
    fractured = [tuple(sorted(row.text for side in SIDES for row in entry.rows[side] if "fractured" in row.marks)) for entry in read]
    differ = len(set(fractured) - {()}) > 1  # the items' fractured mods are not one mod: said once by the card (#2149)
    only_normal = all(state.flags.rarity is Rarity.NORMAL for state in states)
    only_magic = all(state.flags.rarity is Rarity.MAGIC for state in states)  # a Magic item draws its own one prefix and one suffix (#962)
    sides: dict[Side, tuple[Slot, ...]] = {}
    slotted: set[Side] = set()  # the sides whose items' differing fractured mods one "one of ... fractured" slot says (#2149)
    for side in SIDES:
        rows, rest = _shared_rows([entry.rows[side] for entry in read])
        rows, rest = _shared_whatever_marks(rows, rest, some_note=not differ)
        limit = _capacity(data, base_id, side, Rarity.MAGIC if only_magic else Rarity.RARE)
        if differ:
            rows, rest, said = _fractured_one_of(rows, rest)
            if said:
                slotted.add(side)
        # a row only some states hold, wanted, crafted, fractured or not, is one of the "any mod" slots: the stage board's rule, a card is one
        # item and a player reads the mods that do not decide its way as a count; the Where field names the one that decides (#1675). Where
        # every state holds at least one of the wanted rows only some hold (with one tier note), that many slots read "one of A / B" with the
        # note: the item holds one of them (crafters on R04, R08, R09: "any mod" hid that the item before the Exalted Orb holds one wanted mod)
        # the same of the crafted rows: "one of A / B · crafted" where every item holds one of the crafted mods only some hold (crafters on R04, R11)
        for tone in ("wanted", "crafted"):
            wanted = [[row for row in each if row.tone == tone and "fractured" not in row.marks and not row.note.startswith(BELOW_NOTES)] for each in rest]
            held = min(len(each) for each in wanted)
            named = list(dict.fromkeys(row for each in wanted for row in each))
            if not held or len({(row.note, row.marks) for row in named}) != 1 or len(named) < 2:
                continue
            text, note = one_of_noted(sorted(dict.fromkeys(row.text for row in named)), named[0].note)  # one order whatever the states' order
            rows += [Slot(text, tone, named[0].marks, note)] * min(held, max(0, limit - len(rows)))
            rest = [list(each) for each in rest]
            for each, own in zip(rest, wanted):
                for row in own[:held]:
                    each.remove(row)
        # the lower tiers of wanted families, then the mods told apart by a tag, that only some states hold (#1725)
        lower = [sorted((row for row in each if _is_lower(row)), key=lambda row: (row.tone != "wanted", row.text)) for each in rest]
        if reader.tracked:
            counts = [entry.junk[side] + len(each) for entry, each in zip(read, rest)]  # what a state holds beside the shared rows
            rows += _lower_slots(lower, counts, max(0, limit - len(rows)))
            sides[side] = _fill(rows, limit)
        else:  # the rest of the slots is not known: a lower tier is named only where every state holds one there
            held = min(len(each) for each in lower)
            rows += _lower_slots([each[:held] for each in lower], [held] * len(lower), max(0, limit - len(rows)))
            sides[side] = _fill(rows, limit, EMPTY if only_normal else ANY_OR_EMPTY)
    # the card's line where its slots do not say the fractured mods: they lie on both sides, or some items hold none (#2149)
    said_by_slots = bool(slotted) and all(len(kind) == 1 for kind in fractured) and {
        side for entry in read for side in SIDES if any("fractured" in row.marks for row in entry.rows[side])} <= slotted
    properties = _join_properties(states, abstraction.item_level) + (() if said_by_slots else fractured_line(fractured))
    if reader.tracked:
        properties += _count_property([sum(len(entry.rows[side]) + entry.junk[side] for side in SIDES) for entry in read], sides)
    return ItemCard(data.base_items[base_id].name, properties, _state_implicits(data, abstraction, states), (), sides[Side.PREFIX], sides[Side.SUFFIX])


_ELDRITCH_ORDER = (EldritchSide.EXARCH, EldritchSide.EATER)  # the order of the Eldritch pair in `CompressedState.implicits`
LOWER_GRADE_OR_ROLL = "a lower grade or roll than asked"
SIDE_WORDS = {EldritchSide.EXARCH: "a Searing Exarch", EldritchSide.EATER: "an Eater of Worlds"}


def _state_implicits(data: GameData, abstraction, states: Sequence[CompressedState]) -> tuple[Slot, ...]:
    """The implicits of the items a card stands for (#1056): the base's own as ranges, then, where the states keep the Eldritch pair (an
    action reads it, or the target asks one), each side's implicit as the items hold it. A side every item holds a wanted implicit on is
    that implicit, with the grade and roll asked; a side every item holds it on below what is asked says so; any other implicit there is
    "a <side> implicit" with its grade (or "or none" where some items hold none). An Eldritch implicit takes the place of the base's: those
    show only where no item holds one, and with the note "unless an Eldritch implicit takes its place" where some do. Before, every card
    but the target's drew the base's implicit alone, and a player could not see the implicit an Ember step plays for (R03's 40% Avoid
    being Shocked)."""
    base = _implicits(data, abstraction.base_id)
    if not states or any(len(state.implicits) < 2 for state in states):
        return base
    asked = eldritch_wishes(data, abstraction)
    held = [any(state.implicits[at].grade > 0 for at in range(2)) for state in states]
    if not any(held):
        return base
    shown: list[Slot] = [] if all(held) else [replace(slot, note=_note(slot.note, "unless an Eldritch implicit takes its place")) for slot in base]
    for at, side in enumerate(_ELDRITCH_ORDER):
        grades = sorted({state.implicits[at].grade for state in states})
        if grades == [0]:
            continue
        mark = (SIDE_NAMES[side],)
        slot = None
        for index, wish in (each[1:] for each in asked if each[0] == at):
            statuses = {state.implicits[at].contribution[index] for state in states}
            if statuses == {Status.PASSING}:  # the grade the items hold, then the roll asked (OR-31: which grade an Ember gave)
                wanted = _wanted_implicit(data, wish)
                asked = ", ".join(part for part in wanted.note.split(", ") if not part.startswith("grade "))
                slot = Slot(wanted.text, "wanted", mark, _note(_grades(grades), asked))
            elif statuses == {Status.BELOW}:
                slot = Slot(_wanted_implicit(data, wish).text, "wanted", mark, _note(_grades(grades), LOWER_GRADE_OR_ROLL))
            if slot is not None:
                break
        if slot is None:
            text, note = _side_implicit(at, grades)
            slot = Slot(text, "any", mark, note)
        shown.append(slot)
    return tuple(shown)


def eldritch_wishes(data: GameData, abstraction) -> tuple[tuple[int, int, ImplicitRequirement], ...]:
    """The implicits the target asks of an Eldritch side, as (the side's place in `CompressedState.implicits`, the wish's index in
    `Goal.implicits`, the wish): the card's and the rows' one reading of which side a wish is on (#1056)."""
    return tuple(
        (at, index, wish)
        for index, wish in enumerate(abstraction.goal.implicits)
        for at, side in enumerate(_ELDRITCH_ORDER)
        if any(mod_id in data.mods and eldritch_side(data.mods[mod_id]) is side for mod_id in wish.mod_ids)
    )


def _side_implicit(at: int, grades: Sequence[int]) -> tuple[str, str]:
    """Any implicit of an Eldritch side at the grades its items hold, as a card says it: "a Searing Exarch implicit or none", "grade 2 or 3"."""
    text = f"{SIDE_WORDS[_ELDRITCH_ORDER[at]]} implicit" + (" or none" if 0 in grades else "")
    return text, _grades([grade for grade in grades if grade])


def implicit_side_name(at: int) -> str:
    """The side of the Eldritch pair at place `at`, as the card's mark names it: "searing exarch", "eater of worlds"."""
    return SIDE_NAMES[_ELDRITCH_ORDER[at]]


def implicit_row_words(data: GameData, wish: ImplicitRequirement | None, at: int, held: str, grades: Sequence[int] = ()) -> str:
    """An Eldritch implicit as a row of a step's list says it, in the card's words (#1056): `held` "met", the wish with what it asks as the
    target's card says it ("#% chance to Avoid being Shocked · roll 40 or more"); "below", the wish with "a lower grade or roll than asked";
    "side", any implicit of side `at` at `grades` ("an Eater of Worlds implicit · grade 4 to 6 (Exceptional to Perfect)", "... or none")."""
    if held == "side":
        text, note = _side_implicit(at, grades)
    else:
        wanted = _wanted_implicit(data, wish)
        text, note = wanted.text, wanted.note if held == "met" else LOWER_GRADE_OR_ROLL
    return f"{text} · {note}" if note else text


def _grades(grades: Sequence[int]) -> str:
    """The grades an Eldritch side holds, in words, each with the name the item's text shows: "grade 3 (Grand)", "grade 2 or 3 (Greater or
    Grand)", "grade 4 to 6 (Exceptional to Perfect)" (crafter on #1056: "grade 4, 5 or 6" left the player to map numbers to names). No
    comma: a card's note parts are parted by commas."""
    grades = sorted(set(grades))
    if not grades:
        return ""
    if len(grades) == 1:
        return f"grade {grades[0]} ({GRADE_NAMES[grades[0]]})"
    if len(grades) > 2 and grades[-1] - grades[0] == len(grades) - 1:  # a run of grades
        return f"grade {grades[0]} to {grades[-1]} ({GRADE_NAMES[grades[0]]} to {GRADE_NAMES[grades[-1]]})"
    return f"grade {' or '.join(map(str, grades))} ({' or '.join(GRADE_NAMES[grade] for grade in grades)})"


def _fractured_one_of(rows: list[Slot], rest: list[list[Slot]]) -> tuple[list[Slot], list[list[Slot]], bool]:
    """One side of a card whose items hold differing fractured mods (#2149): where every item holds exactly one fractured mod on this side,
    each a wanted mod of one tier note, those rows leave the items' own rows for one slot "one of A / B" marked fractured (crafter on R13:
    a line naming Cold or Fire as fractured over a side of three "any mod" slots hid which slot it is). Else unchanged, and False."""
    own = [[row for row in each if "fractured" in row.marks] for each in rest]
    if not rest or any(len(each) != 1 for each in own):
        return rows, rest, False
    named = [each[0] for each in own]
    if len({row.text for row in named}) < 2 or any(row.tone != "wanted" for row in named) or len({row.note for row in named}) != 1:
        return rows, rest, False
    text, note = one_of_noted(sorted(dict.fromkeys(row.text for row in named)), named[0].note)
    rest = [list(each) for each in rest]
    for each, mine in zip(rest, named):
        each.remove(mine)
    return sorted([*rows, Slot(text, "wanted", ("fractured",), note)], key=_rank), rest, True


def fractured_line(fractured: Sequence[tuple[str, ...]]) -> tuple[str, ...]:
    """The line of a joined card whose items hold fractured mods that are not one mod (#2149), from each item's fractured mods (one entry per
    mod): which mods those are, and that what an item holds fractured stays. A row of such a card is never marked "fractured on some of these
    items": on R13's finished card the Life row read so while the fractured mod of other items was a resistance, and no single item looked
    like the card. Empty where every item that holds a fractured mod holds the same ones (its row says it). An item fractured by a
    Fracturing Orb holds one; the model allows more (ADR-0030's two fractures), said as "fractured mods"."""
    kinds = set(fractured) - {()}
    if len(kinds) < 2:
        return ()
    names = list(dict.fromkeys(text for kind in sorted(kinds) for text in kind))
    said = names[0] if len(names) == 1 else f"{', '.join(names[:-1])} or {names[-1]}"
    if all(len(kind) == 1 for kind in fractured):
        head = f"one fractured mod on each item, which one differs: {said}"
    elif all(len(kind) <= 1 for kind in fractured):
        head = f"one fractured mod on some items, none on the others: {said}"
    else:
        head = f"fractured mods on the items, which differ: {said}"
    return (f"{head}; a fractured mod stays on the item",)


def _count_property(totals: Sequence[int], sides: dict) -> tuple[str, ...]:
    """The line of a card that says how many mods its items hold, where its slots alone would say a wider count (#1912): the free slots of
    each side ("any mod or empty", "a lower tier of ... or empty") are each side's own spread, and their sum can span more than the items
    hold in all (items of four to six mods drawn as two to five). Empty where the slots span the items' own count."""
    slots = [slot for side in SIDES for slot in sides[side]]
    least = sum(1 for slot in slots if slot.text != EMPTY.text and not slot.text.endswith(" or empty"))
    most = least + sum(1 for slot in slots if slot.text.endswith(" or empty"))
    low, high = min(totals), max(totals)
    if (least, most) == (low, high):
        return ()
    return (f"holds {low} mod{'' if low == 1 else 's'}" if low == high else f"holds {low} to {high} mods",)


def with_group_slots(card: ItemCard, group: Group, held: int) -> ItemCard | None:
    """`card` of items that each hold at least `held` members of `group`, a group said in the slots of its one side (`Group.slot`), with that
    side saying them as the target card does (#1657: R24's finished boots read "any mod" in the slot where they hold one of the three
    resistances, and the group again under the card). The members a slot of the side names already (by its text, or in a "one of" line of
    members only) count; the slots of the rest are the side's `any mod` slots, then its `any mod or empty` ones: the items hold those
    members there, among what the card counts as mods it does not name. None when the side has fewer such slots than members to say."""
    if group.slot is None or group.side is None:
        return None
    texts = {slot.text for slot in group.members}
    rows = list(card.prefixes if group.side is Side.PREFIX else card.suffixes)

    def names(slot: Slot) -> bool:
        if slot.tone not in ("wanted", "crafted"):  # a group of bench crafts is named by the crafted mod the item holds (R11's Strength)
            return False
        if slot.text in texts or slot.text == group.slot.text:
            return True
        return slot.text.startswith(("one of ", "one of: ")) and set(one_of_members(slot.text)) <= texts

    need = held - sum(names(slot) for slot in rows)
    if need <= 0:
        return card
    open_ = [at for filler in (ANY_MOD, ANY_OR_EMPTY) for at, slot in enumerate(rows) if slot == filler]
    if len(open_) < need:
        return None
    for at in sorted(open_[:need]):
        rows[at] = group.slot
    rows.sort(key=lambda slot: {"any": 1, "empty": 2}.get(slot.tone, 0))  # the named slots first, then the mods it does not name, then empty ones
    return replace(card, **{"prefixes" if group.side is Side.PREFIX else "suffixes": tuple(rows)})


def leaf_sides(data: GameData, target: Target) -> list[Side]:
    """The side of each requirement leaf of `target`, in the order of `Goal.leaves` (the text report says it of a group's members, as the card does)."""
    tiers = page_tiers(data, target.base_id, target.influences | target.start_item.influences)
    found: list[Side] = []

    def walk(node) -> None:
        if isinstance(node, KOfN):
            for member in node.of:
                walk(member)
        else:
            found.append(_leaf_slot(data, target.base_id, tiers, node.mod_ids, node.min_tier, target.item_level, node.tier_ok)[0])

    for requirement in target.requirements:
        walk(requirement)
    return found


def with_shown(card: ItemCard, data: GameData, target: Target) -> ItemCard:
    """`card` with what the game shows of each roll the target asks once the item has the quality it asks, where the catalyst scales the
    mod: R06's implicit "+35 to Strength" reads "shows +42 to Strength at 20% quality", its "(10-12)% increased Attributes" asked at 12
    "shows 14% increased Attributes or more at 20% quality" (a crafter could not match the guide's 42 and 14% to the page). A roll is kept as
    stored (ADR-0027); the note only says what the player sees. The card unchanged when the target asks no catalyst quality."""
    from crafting_system.actions import boosts, scale_value

    need = target.quality
    if need is None or getattr(need, "type", None) is None or not any("quality" in entry.lower() for entry in card.properties):
        return card
    asked: dict[str, tuple[Mod, tuple[int, ...]]] = {}
    for wish in target.implicits:
        if len(wish.mod_ids) == 1 and wish.min_roll and all(roll is not None for roll in wish.min_roll):
            asked[_wanted_implicit(data, wish).text] = (data.mods[next(iter(wish.mod_ids))], tuple(wish.min_roll))

    def walk(nodes) -> None:
        for node in nodes:
            if isinstance(node, KOfN):
                walk(node.of)
            elif len(node.mod_ids) == 1 and node.min_roll and all(roll is not None for roll in node.min_roll):
                mod = data.mods[next(iter(node.mod_ids))]
                asked[mod_text_of(mod)] = (mod, tuple(node.min_roll))
            elif len(node.mod_ids) == 1 and not node.min_roll and next(iter(node.mod_ids)) in data.mods:
                mod = data.mods[next(iter(node.mod_ids))]
                ranged[mod_text_of(mod)] = mod
            elif not node.min_roll:  # a leaf of several tiers: a line that names one of them, the start item's fractured mod say (R05's
                # fractured "+(13-16) to all Attributes" beside "+(51-58) to Strength", which said its 20% quality: both readers, read13)
                for mod_id in sorted(node.mod_ids):
                    if mod_id in data.mods:
                        ranged.setdefault(mod_text_of(data.mods[mod_id]), data.mods[mod_id])

    ranged: dict[str, Mod] = {}  # a mod asked at any roll: its range as the item shows it ("+(51-58) to Strength" shows "+(61-69)", crafters on R06)
    walk(target.requirements)

    def scaled_range(slot: Slot) -> Slot:
        mod = ranged.get(slot.text)
        if mod is None or slot.tone != "wanted" or "% quality" in slot.note or not boosts(mod, need.type) or len(mod.stats) != 1:
            return slot
        stat = mod.stats[0]
        low, high = sorted((stat.min, stat.max))
        found = list(_RANGE.finditer(slot.text))
        if len(found) != 1 or (float(found[0].group(1)), float(found[0].group(2))) != (low, high):
            return slot
        shown = f"{slot.text[: found[0].start()]}({scale_value(low, need.min_percent)}-{scale_value(high, need.min_percent)}){slot.text[found[0].end() :]}"
        return replace(slot, note=_note(slot.note, f"shows {shown} at {need.min_percent}% quality"))

    def noted(slot: Slot) -> Slot:
        found = asked.get(slot.text)
        if found is None:
            return scaled_range(slot)
        if slot.tone != "wanted" or "% quality" in slot.note:
            return slot
        mod, rolls = found
        if not boosts(mod, need.type) or len(rolls) != len(mod.stats):
            return slot
        shown = mod_text(mod, [scale_value(roll, need.min_percent) for roll in rolls])
        if _RANGE.search(shown):
            return slot
        top = all(roll == max(stat.min, stat.max) for roll, stat in zip(rolls, mod.stats, strict=True))
        return replace(slot, note=_note(slot.note, f"shows {shown}{'' if top else ' or more'} at {need.min_percent}% quality"))

    return replace(
        card,
        implicits=tuple(noted(slot) for slot in card.implicits),
        prefixes=tuple(noted(slot) for slot in card.prefixes),
        suffixes=tuple(noted(slot) for slot in card.suffixes),
    )
