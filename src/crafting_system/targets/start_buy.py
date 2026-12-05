"""The bought start item, described once: the buy spec, the trade query and the price key are computed from the target (#474, OR-3).

A target that buys its start item (`start: bought`) is the only description of it. `buy_spec_of(data, target)` turns the target's base,
item level, influences, start rarity and start mods into a `BuySpec`; `start_price_key(data, target)` is that spec's name, the key the
price is stored under; the trade query is `build_query` of the spec. Nothing is typed twice, so the three cannot disagree.

* **The base.** The trade `type` is the base's English name. The trade site's item list has one entry per name, and its `disc` field only
  tells legacy uniques apart (checked on 2026-11-06 against `GET /api/trade/data/items`), so `type` cannot tell bases of one name apart.
  Where the bases of a name have implicits that read differently (the three Two-Toned Boots: Cold and Lightning, Fire and Cold, Fire and
  Lightning Resistances), the query also asks for the target's base's own implicit, an `own` implicit buy mod: the base's implicit is part
  of the base, not a bought mod. Where they read alike (the two Penetrating Arrow Quivers share an implicit and a mod pool) nothing can tell
  them apart. Either way the price key says which base is meant (`Two-Toned Boots [BootsAtlas1]`), so the key is the target's base and
  never a neighbour's.
* **The category** is `trade_category`: `TRADE_CATEGORY` of the base's item class (a cluster jewel's is its domain's).
* **The item level window** runs from the target's level up to the highest level whose mod pool is the same (`floor.level_groups`): any mod
  gained anywhere in the pool changes the odds of the craft, so the whole-pool window is the exact one. A window that runs to the highest
  item level has no maximum in the query. A catalyst quality the target asks for does not narrow it (#1301): the bought base holds none of
  it, the catalysts are the plan's own last step (`planner._quality_finish`), counted there at the dearest level of this window, so any base
  the search finds is the plan. (`floor.level_groups` makes every level its own group for such a target: that is the plans of the levels,
  not the base a search buys.)
* **The rarity** is the start item's, as the target states it. (R08 and R09 start rare with no mods; their committed prices are of a Normal
  base alone, which the keys and the tests mark as a price for another item, #494 point 2; the plan casts and pays the Alchemy, #1522, #1535.)
* **The key** is the one place a price name of a start item is made (#471). It carries what tells two start items apart for buying: the base
  (the base id too, where the name is shared), the rarity, the item level window, the influences and the corruption, then the start mods.
  Two targets that differ in any of these read two price entries. `base_line_name` is the other name made here: the poe.ninja-style line
  of a Normal base (`Lion Pelt (ilvl 84)`) that a vendor recipe buys, with the base id in it where the name is shared.
* **A poe.ninja price for a shared name is refused when the bases differ** (`shared_name_refusal`): its line has a name, a level and a variant,
  no base id, so for a name whose bases differ in item class, implicit mods or mod tags it is the price of none of them. Bases that agree in
  all three are one item to a crafter and the line prices any of them (R04's two Penetrating Arrow Quivers). The trade site has no discriminator either (checked on
  2026-11-07 against `GET /api/trade/data/items`: one plain entry per base name, and `disc` only on legacy uniques), so the own implicit above is
  all the query can use.
* **The start mods** are searched by their stat text, with the lowest roll of the mod's own stat range as the minimum (OR-3: the tier the
  price is taken for is the mod the target names; its window starts there), and `fractured` as the target says. A mod of two stats is
  searched too (#2228, `mod_buy_lines`): an added-damage line ("Adds # to # ...") is one trade stat whose minimum is the average of its two
  lowest rolls, and each line of a hybrid mod is a filter of its own. Its key writes the lines with " / " between them.
"""

import re
from collections.abc import Iterable
from dataclasses import replace

from crafting_system.data import BaseItem, GameData, Mod
from crafting_system.items import Influence, Rarity
from crafting_system.items.model import MAX_ITEM_LEVEL
from crafting_system.prices.poe_ninja import SOURCE as NINJA_SOURCE
from crafting_system.prices.poe_watch import SOURCE as WATCH_SOURCE
from crafting_system.prices.price_names import base_price_name, canonical_influences
from crafting_system.prices.trade_query import BuyMod, BuySpec
from crafting_system.prices.trade_stats import normalize_text, recorded_trade_stats

from .floor import level_groups
from .model import StartKind, Target

__all__ = [
    "NO_TRADE_CATEGORY",
    "TRADE_CATEGORY",
    "TRADE_CATEGORY_OF_DOMAIN",
    "StartBuyError",
    "base_in_words",
    "base_line_name",
    "buy_spec_of",
    "ninja_line_name",
    "page_buy_spec",
    "is_name_only_source",
    "plain_base_names",
    "item_level_window",
    "mod_buy_lines",
    "same_name_bases",
    "shared_name_refusal",
    "start_price_key",
    "trade_category",
]

# raw item class -> the trade site's `category` option: a fact about the trade site. It holds every item class of the bases a player crafts on
# (`prices.spends.EQUIPMENT_DOMAINS`, gear, jewels and flasks, the `HiddenItem` class left out) whose bases can take an explicit mod, save the one
# class in `NO_TRADE_CATEGORY` (#1491; `tests/test_item_class_tables.py` walks the game data). The options are Craft of Exile's own trade link
# (its emulator maps each of its bases to the trade site's category; the copy read is `.claude/scratch/coe/site/packages/package.js`, 2026-11-18):
# a Thrusting One Hand Sword is searched as a one-handed melee weapon there, as here, and the base's name in the query picks the base.
TRADE_CATEGORY = {
    "Amulet": "accessory.amulet",
    "Ring": "accessory.ring",
    "Belt": "accessory.belt",
    "Boots": "armour.boots",
    "Gloves": "armour.gloves",
    "Helmet": "armour.helmet",
    "Body Armour": "armour.chest",
    "Shield": "armour.shield",
    "Quiver": "armour.quiver",
    "Bow": "weapon.bow",
    "Wand": "weapon.wand",  # R07 (ticket #146)
    "Claw": "weapon.claw",
    "Dagger": "weapon.basedagger",
    "Rune Dagger": "weapon.runedagger",
    "One Hand Axe": "weapon.oneaxe",
    "One Hand Mace": "weapon.basemace",
    "Sceptre": "weapon.sceptre",
    "One Hand Sword": "weapon.onesword",
    "Thrusting One Hand Sword": "weapon.onemelee",
    "Staff": "weapon.basestaff",
    "Warstaff": "weapon.warstaff",
    "Two Hand Axe": "weapon.twoaxe",
    "Two Hand Mace": "weapon.twomace",
    "Two Hand Sword": "weapon.twosword",
    "Jewel": "jewel.base",
    "AbyssJewel": "jewel.abyss",
    "LifeFlask": "flask",
    "ManaFlask": "flask",
    "HybridFlask": "flask",
    "UtilityFlask": "flask",
}

# The bases of a domain whose trade category is not their class's: a cluster jewel is of the class Jewel and is searched as a cluster jewel.
TRADE_CATEGORY_OF_DOMAIN = {"affliction_jewel": "jewel.cluster"}

# A crafted-on class with no trade category, and why: nothing the repo holds names the trade site's option for it (#1492 is to record the site's list).
NO_TRADE_CATEGORY = {
    "FishingRod": "Craft of Exile has no trade link for it and the repo holds no record of the trade site's option for a fishing rod",
}


def trade_category(base: BaseItem) -> str | None:
    """The trade site's `category` option of a base: its domain's where `TRADE_CATEGORY_OF_DOMAIN` has one, else its class's; None where none is known."""
    return TRADE_CATEGORY_OF_DOMAIN.get(base.domain) or TRADE_CATEGORY.get(base.item_class)


NOT_FOR_SALE_TAG = "not_for_sale"
ROYALE_MARKER = "Royale"
_MARKUP_LABEL = re.compile(r"\[[^\]|]*\|([^\]]*)\]")
_MARKUP = re.compile(r"\[([^\]|]*)\]")


class StartBuyError(ValueError):
    """The start item of a target cannot be turned into a buy spec; the message says why."""


def same_name_bases(data: GameData, base_id: str) -> tuple[str, ...]:
    """The ids of every base a player can hold under this base's English name, sorted, itself included.

    Released bases only, Battle Royale copies never; where a name is shared and some of its bases are on sale, the ones tagged
    `not_for_sale` are dropped (the second Leather Belt is `BeltRoyale1`); where all are tagged so, all stay.
    """
    name = data.base_items[base_id].name
    found = [
        base for base in data.base_items.values() if base.name == name and base.release_state == "released" and ROYALE_MARKER not in base.id
    ]
    on_sale = [base for base in found if NOT_FOR_SALE_TAG not in base.tags]
    ids = sorted(base.id for base in on_sale or found)
    return tuple(ids) if base_id in ids else tuple(sorted({*ids, base_id}))


_ROLL = re.compile(r"\(-?\d+(?:\.\d+)?--?\d+(?:\.\d+)?\)")  # a rolled range of a mod text, "(31-35)"

def item_level_window(data: GameData, target: Target) -> tuple[int, int]:
    """(the target's item level, the highest item level whose mod pool is the same): the levels one bought base can have.

    The target's catalyst quality is left out (#1301): it is the plan's own work after the purchase, never a property of the base bought.
    """
    group = level_groups(data, replace(target, quality=None), target.item_level)[0]
    return group.lowest, group.highest


def _plain(text: str) -> str:
    return " ".join(_MARKUP.sub(r"\1", _MARKUP_LABEL.sub(r"\1", text)).split())


def _one_stat(mod: Mod) -> bool:
    return len(mod.stats) == 1 and mod.text is not None and "\n" not in mod.text


_LINE_ROLL = re.compile(r"\((-?\d+(?:\.\d+)?)-(-?\d+(?:\.\d+)?)\)")  # one rolled range of a line, its two ends as the text shows them
_FIXED = re.compile(r"\d+(?:\.\d+)?")  # a fixed number of a line that shows no range


def _line_stats(mod: Mod) -> list[list[int]]:
    """For each line of the mod's text, the indexes of the stats its rolled ranges show, in the line's order.

    A range is the stat whose two ends it shows (the text writes "reduced" and "-" outside the numbers, so the ends are compared without sign);
    the ranges no stat shows so (a text that scales its stat: "Regenerate (5-7) Mana per second" for 300 to 420 a minute) take the rolled stats
    left, in order. A text whose ranges and rolled stats do not pair so is refused. A line with no range shows the fixed stats its numbers equal
    ("Adds 1 to 2 Physical Damage to Attacks", a tier whose two stats do not roll), so its minimum is that tier's too.
    """
    if mod.text is None:
        raise StartBuyError(f"the start mod {mod.id} has no text to search the trade site by")
    lines = [_LINE_ROLL.findall(_plain(line)) for line in mod.text.split("\n")]
    taken: set[int] = set()
    found: list[list[int | None]] = []
    for ranges in lines:
        row: list[int | None] = []
        for low, high in ranges:
            shown = {abs(float(low)), abs(float(high))}
            index = next((i for i, stat in enumerate(mod.stats) if i not in taken and {abs(stat.min), abs(stat.max)} == shown), None)
            if index is not None:
                taken.add(index)
            row.append(index)
        found.append(row)
    for line, row in zip(mod.text.split("\n"), found, strict=True):  # a line of fixed numbers, "Adds 1 to 2 Physical Damage": its fixed stats
        if not row:
            for number in _FIXED.findall(_plain(line)):
                index = next((i for i, stat in enumerate(mod.stats) if i not in taken and stat.min == stat.max != 0 and abs(stat.min) == abs(float(number))), None)
                if index is not None:
                    taken.add(index)
                    row.append(index)
    left =[i for i, stat in enumerate(mod.stats) if i not in taken and stat.min != stat.max]
    if sum(row.count(None) for row in found) != len(left):
        raise StartBuyError(f"the start mod {mod.id}: the rolled numbers of its text ({mod.text!r}) do not pair with its stats, so no minimum can be written")
    rest = iter(left)
    return [[next(rest) if index is None else index for index in row] for row in found]


def mod_buy_lines(mod: Mod, roll: tuple[int, ...] | None = None, *, fractured: bool = False) -> tuple[tuple[str, float | None], ...]:
    """Each line of a start mod as the trade site searches it: the line's text and its filter's minimum, in the stat's units (#2228).

    `roll` is the mod's value per stat (None: the lowest roll of each, the tier the price is taken for starts there, OR-3).

    * A one-line, one-stat mod is one filter whose minimum is its stat's roll, as before.
    * A line that shows one rolled number is one filter on that number (one line of a hybrid: "+(70-79) to maximum Life").
    * A line that shows two ("Adds (1-3) to (33-34) Lightning Damage to Attacks") is one trade stat, "Adds # to # ...", and its minimum is the
      AVERAGE of the two numbers. The trade site is taken to compare such a stat's min with the mean of its two rolls; the repo holds no
      search of such a stat with a minimum that shows it (no saved trade answer filters one), so this is an open point (#2255): were the site
      to compare the first number, the filter would ask too much and find nothing, never a cheaper item of a lower tier.
    * A line of fixed numbers is read the same way at those numbers ("Adds 1 to 2 ...": 1.5); a line that shows no stat's number has no
      minimum (the mod's other line names the tier: "Regenerate 0.4% of Energy Shield per second" beside "+(44-47) to maximum Energy Shield").
    * A line of a hybrid is one filter each, so the search asks every line of the mod.

    Every line must be a stat of the trade site's list (`prices.trade_stats.recorded_trade_stats`, the site's own list, recorded), in its
    `explicit` or `fractured` group: a line that is not on it is refused, since a search without it would find items without the mod.
    """
    if mod.text is None:
        raise StartBuyError(f"the start mod {mod.id} has no text to search the trade site by")
    values = roll if roll is not None else tuple(min(stat.min, stat.max) for stat in mod.stats)
    if len(values) != len(mod.stats):
        raise StartBuyError(f"the start mod {mod.id} has {len(mod.stats)} stat(s), the roll gives {len(values)}")
    if _one_stat(mod):
        return ((_plain(mod.text), values[0]),)
    stats = recorded_trade_stats()
    group = "fractured" if fractured else "explicit"
    found: list[tuple[str, float | None]] = []
    for line, indexes in zip(mod.text.split("\n"), _line_stats(mod), strict=True):
        text = _plain(line)
        if not stats.ids_for(group, text):
            raise StartBuyError(
                f"the start mod {mod.id}: its line {text!r} is not a stat of the trade site's list ({group}), so the trade site cannot search the mod"
            )
        if len(indexes) > 2:
            raise StartBuyError(f"the start mod {mod.id}: its line {text!r} shows {len(indexes)} rolled numbers; the trade site reads one or two")
        rolled = [values[index] for index in indexes]
        if len(rolled) == 2:
            mean = sum(rolled) / 2
            found.append((text, int(mean) if mean.is_integer() else mean))
        else:
            found.append((text, rolled[0] if rolled else None))
    return tuple(found)


def _mod_words(mod: Mod) -> str:
    """The mod's text in a price key: its lines in one line, " / " between them."""
    return " / ".join(_plain(line) for line in (mod.text or "").split("\n"))


def _own_implicits(data: GameData, base: BaseItem) -> list[BuyMod]:
    """The base's own implicits as buy mods when its name is shared by bases whose implicits read differently, else none.

    The trade site cannot tell bases of one name apart by `type`; an implicit it can filter on does (the three Two-Toned Boots).
    """
    others = [data.base_items[other] for other in same_name_bases(data, base.id) if other != base.id]
    if not others:
        return []

    def reads(item: BaseItem) -> frozenset[str]:
        return frozenset(normalize_text(data.mods[mod_id].text or "") for mod_id in item.implicits)

    if all(reads(other) == reads(base) for other in others):
        return []
    return [BuyMod(_plain(data.mods[mod_id].text or ""), implicit=True, own=True) for mod_id in base.implicits if data.mods[mod_id].text]


def _base_label(data: GameData, base: BaseItem) -> str:
    if len(same_name_bases(data, base.id)) == 1:
        return base.name
    return f"{base.name} [{base.id.rsplit('/', 1)[-1]}]"


def buy_spec_of(data: GameData, target: Target, *, strands: int = 0) -> BuySpec:
    """The buy spec of the target's start item: what to search the trade site for, named by its price key.

    `strands` above 0 makes it a stranded purchase (ADR-0043, ticket #278): the same item with at least that many Memory Strands, searched
    with the `memory_level` minimum and named by the plain key followed by ", `strands` or more Memory Strands".

    Raises `StartBuyError` when a part of the item cannot be searched: an item class with no trade category, a crafted start mod, a mod
    with a line the trade site has no stat for (`mod_buy_lines`).
    """
    item = target.start_item
    base = data.base_items[target.base_id]
    category = trade_category(base)
    if category is None:
        why = NO_TRADE_CATEGORY.get(base.item_class, "add it to TRADE_CATEGORY")
        raise StartBuyError(f"no trade category is known for the item class {base.item_class!r} (base {base.name}): {why}")
    low, high = item_level_window(data, target)
    rarity = item.rarity
    influences = canonical_influences(influence.value for influence in item.influences)
    mods = []
    for entry in item.mods:
        if entry.crafted:
            raise StartBuyError(f"the start mod {entry.mod_id} is crafted: a crafted mod is not bought on the trade site")
        mod = data.mods[entry.mod_id]
        lines = mod_buy_lines(mod, fractured=entry.fractured)  # one filter per line of the mod, each with its minimum (#2228)
        if entry.mod_id in target.start_any_tier:  # bought at any tier of its family (#522): no minimum, and the key says so
            buys = tuple(BuyMod(text, None, entry.fractured) for text, _ in lines)
            mods.append((buys, f"{_ROLL.sub('#', _mod_words(mod))} (any tier)"))
            continue
        mods.append((tuple(BuyMod(text, minimum, entry.fractured) for text, minimum in lines), _mod_words(mod)))
    name = _key(_base_label(data, base), rarity, low, high, influences, item.corrupted, [(buys[0].fractured, shown) for buys, shown in mods])
    return BuySpec(
        name=f"{name}, {strands} or more Memory Strands" if strands else name,
        base_type=base.name,
        category=category,
        rarity=rarity.value,
        item_level_min=low,
        item_level_max=None if high >= MAX_ITEM_LEVEL else high,
        influences=tuple(name.lower() for name in influences),
        corrupted=item.corrupted,
        mods=(*(buy for buys, _ in mods for buy in buys), *_own_implicits(data, base)),
        memory_strands_min=strands or None,
    )


UNSEARCHED = "the start item's listing cannot be written as a trade search"  # the words a buy step with no trade link says (#2221)


def page_buy_spec(data: GameData, target: Target) -> tuple[BuySpec | None, str | None]:
    """The buy spec of a route page's buy step, and the words why it has none: `(spec, None)` for a bought start the trade site can search,
    `(None, words)` for one it cannot (`buy_spec_of` refuses it: a mod of several stats, a crafted mod, a class with no trade category), and
    `(None, None)` for a start that is not bought.

    The planner takes the same refusal where the run gives the start's price (`--start-price`), so a plan is made; its page then shows the
    buy step with no trade link, and the command says why (#2221, OR-13), where a refusal here failed the whole command after the plan.
    """
    if target.start is not StartKind.BOUGHT:
        return None, None
    try:
        return buy_spec_of(data, target), None
    except StartBuyError as error:
        return None, f"{UNSEARCHED}: {error}"


def _key(
    base: str, rarity: Rarity, low: int, high: int, influences: tuple[str, ...], corrupted: bool, mods: list[tuple[bool, str]]
) -> str:
    """The price key, readable as the item: `Amethyst Ring, item level 75-83, corrupted, fractured +(13-15) to all Attributes`."""
    parts = [base]
    if rarity is not Rarity.RARE:
        parts.append(rarity.value)
    parts.append(f"item level {low}" if low == high else f"item level {low}-{high}")
    if influences:
        parts.append("/".join(influences) + " influence")
    if corrupted:
        parts.append("corrupted")
    parts.extend(f"{'fractured ' if fractured else ''}{shown}" for fractured, shown in mods)
    return ", ".join(parts)


def start_price_key(data: GameData, target: Target) -> str:
    """The name the target's start item has in the price file: the name of its buy spec."""
    return buy_spec_of(data, target).name


def base_line_name(data: GameData, target: Target) -> str:
    """The price name of the target's Normal base at its item level and influences: `Lion Pelt (ilvl 84)`.

    A vendor recipe buys this base and makes the start item from it (`planner/_start_options.py`). The base is named like the start item's base
    in its key: where the name is shared, the base id is in it (`Two-Toned Boots [BootsAtlas1] (ilvl 86)`), so a price of this name is the price of
    this base.
    """
    return base_item_line_name(data, target.base_id, target.item_level, target.influences)


def base_item_line_name(data: GameData, base_id: str, item_level: int, influences: Iterable[Influence]) -> str:
    """`base_line_name` of a Normal base given by its id, item level and influences, with no target: the base an Awakener's Orb's second
    item starts from (#1002)."""
    return base_price_name(_base_label(data, data.base_items[base_id]), item_level, [each.value for each in influences])


def ninja_line_name(data: GameData, target: Target) -> str:
    """The name a poe.ninja stash line of the target's Normal base has (`Two-Toned Boots (ilvl 86)`): the base's name, level and variant, no base id.

    It is the same as `base_line_name` where the name is not shared. Where it is, a price of this name is refused (`shared_name_refusal`).
    """
    return base_price_name(data.base_items[target.base_id].name, target.item_level, [each.value for each in target.influences])


def is_name_only_source(source: str) -> bool:
    """True for a price source whose line has a name, a level and a variant and no base id (poe.ninja, poe.watch)."""
    return source.startswith((NINJA_SOURCE, WATCH_SOURCE))


def _pool_tags(data: GameData) -> frozenset[str]:
    """Every tag some mod's spawn or generation weights read: the tags of a base that can change its mod pool."""
    return frozenset(weight.tag for mod in data.mods.values() for weight in (*mod.spawn_weights, *mod.generation_weights))


def differences_between_same_name_bases(data: GameData, base_id: str) -> tuple[str, ...]:
    """In what the bases that share this base's name differ for a crafter: any of "item class", "implicit mods", "mod tags".

    Read from the export, the same data the planner reads. The implicit mods are compared by what they read and roll (their text and the
    range of each stat), not by id: a base re-released under a new id keeps its implicit. The mod tags are the base's tags that some mod's
    weights read (`_pool_tags`): a tag no mod reads, like `trade_market_legacy_item`, changes no mod pool. Empty when they all agree.
    """
    bases = [data.base_items[each] for each in same_name_bases(data, base_id)]
    pool_tags = _pool_tags(data)

    def implicits(item: BaseItem) -> frozenset[tuple[str, tuple[tuple[str, int, int], ...]]]:
        mods = [data.mods[mod_id] for mod_id in item.implicits]
        return frozenset((normalize_text(mod.text or ""), tuple((stat.id, stat.min, stat.max) for stat in mod.stats)) for mod in mods)

    differing = []
    if len({each.item_class for each in bases}) > 1:
        differing.append("item class")
    if len({implicits(each) for each in bases}) > 1:
        differing.append("implicit mods")
    if len({frozenset(each.tags) & pool_tags for each in bases}) > 1:
        differing.append("mod tags")
    return tuple(differing)


def base_in_words(data: GameData, base_id: str) -> str:
    """What tells this base from the other bases that share its name, in words (#553, #481); empty where the name is not shared.

    The item class where it differs, then the implicit it holds, then a different pool of mods; where the bases agree in all three they
    are one item to a crafter (`shared_name_refusal`) and the words say that. Never the base id: that is for the price key and the JSON.
    """
    ids = same_name_bases(data, base_id)
    if len(ids) < 2:
        return ""
    base = data.base_items[base_id]
    differing = differences_between_same_name_bases(data, base_id)
    parts = []
    if "item class" in differing:
        parts.append(f"item class {base.item_class}")  # no article: a/an by the sound of "One Hand Sword" or "Amulet" is a guess
    if "implicit mods" in differing:
        texts = [_plain(data.mods[mod_id].text or "") for mod_id in base.implicits if data.mods[mod_id].text]
        parts.append(f"the implicit {' and '.join(texts)}" if texts else "no implicit")
    if "mod tags" in differing:
        parts.append("a different pool of mods")
    return ", ".join(parts) if parts else f"one of {len(ids)} bases of this name that play alike"


_BASE_ID_IN_BRACKETS = re.compile(r" \[([A-Za-z][A-Za-z0-9_]*)\]")


def plain_base_names(data: GameData, text: str) -> str:
    """`text` with each base id in brackets (the form of a price key, `Two-Toned Boots [BootsAtlas1] (ilvl 86)`) said in words.

    The page names a base by its game name; where two bases share the name the words of `base_in_words` follow it in parentheses. A
    bracket that is not the tail of a shared base's id is left as it is.
    """

    def said(found: re.Match[str]) -> str:
        ids = [each for each in data.base_items if each.rsplit("/", 1)[-1] == found.group(1)]
        words = base_in_words(data, ids[0]) if len(ids) == 1 else ""
        return f" ({words})" if words else found.group(0)  # a bracket that is no shared base stays as it is

    return _BASE_ID_IN_BRACKETS.sub(said, text)


def shared_name_refusal(data: GameData, base_id: str, source: str, what: str) -> str | None:
    """The words that refuse a price, or None when the price may be used.

    A poe.ninja line has a name, a level and a variant, no base id (poe.watch's base lines are matched by name and level the same way). Where
    the name belongs to several bases that agree in item class, implicit mods and mod tags, they are one item to a crafter and the line
    prices any of them. Where they differ in one of these the line is the price of none of them, and `what` (the start item or the base
    line the price is for) is not priced by it. Prices from every other source are kept.
    """
    if not is_name_only_source(source):
        return None
    ids = same_name_bases(data, base_id)
    if len(ids) < 2:
        return None
    differing = differences_between_same_name_bases(data, base_id)
    if not differing:
        return None
    return (
        f"the price of {what} is refused: it comes from {source}, whose line has a name and no base id, and the name "
        f"'{data.base_items[base_id].name}' belongs to {len(ids)} bases that differ in {' and '.join(differing)}, "
        "so the line is the price of none of them. Price this base on the trade site, or write its price by hand"
    )
