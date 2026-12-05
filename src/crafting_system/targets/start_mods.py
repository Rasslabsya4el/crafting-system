"""Where each explicit mod of a start item can come from, and the start items that cannot exist (#2256, OR-13).

A target describes the item the player holds or buys, and the game data says where each mod can be on an item. The spawn weights of a
mod are the game's own list of the items it rolls on: a draw (a Chaos Orb, an Exalted Orb, an essence's other mods, a harvest reforge)
gives the mod only to an item whose tags, its base's and one per influence (`actions.item_tags`), meet a positive weight first. Other
mods reach an item by a source of their own, which the data names:

* the domain of the mod: `crafted` (the bench), `veiled` and `unveiled` (Betrayal's veiled mods and their unveiling), `delve` (a
  fossil);
* an essence that forces the mod on the item class (`actions.forced_mod_id`), the essence-only mods first among them;
* the Orb of Dominance, whose Elevated mods (`data.elevated.is_elevated`) roll on no item;
* a Harvest swap, which turns a mod into the other mod of its row of the game's Mod Equivalencies table (`GameData.mod_equivalences`).

So a start mod is sorted into one of three:

* **it rolls there**: a positive weight on the item's tags, at or under its item level. Nothing is said.
* **it cannot be there**: the mod has a positive weight on some tags but none on the item's (an earlier weight of 0 on a tag of the item
  decides first, as `spawn_weight` reads them), none of the sources above gives it to the item's class, and none of its tags is one a
  league's own craft puts on an item like this one (a tag no base carries that ends in a tag of the item: `necropolis_boots` on boots). The game data then names every item the mod can be on, and this one is not among them: the target is refused,
  naming the mod and the tags it rolls on (an influence the item lacks is named as such) (`parse_target`).
* **it comes from one source only**: anything else (a mod of an essence or of Elevated or bench origin, a mod over the item level, a
  mod of a league's own craft such as the Necropolis altar's on armour, a mod with no positive weight anywhere and none of the sources above, such as an Incursion or warband mod whose source the data does
  not hold). The item can exist; the note names the source, or says that the data holds none (`start_mod_notes`, on the route page).

The check reads the start item only: the planner's own actions are checked by their own rules (`Item.validate` reads any item).
"""

from collections.abc import Iterable
from dataclasses import dataclass

from crafting_system.actions import OutOfScopeError, forced_mod_id, item_tags
from crafting_system.data import GameData, Mod
from crafting_system.data.elevated import is_elevated
from crafting_system.items import Item, spawn_weight
from crafting_system.rules import get_rule

INFLUENCE_TAGS = get_rule("affix_pool.influence_tags")
# a domain that is a source of its own (the bench, a Betrayal veiled mod and its unveiling, a fossil): its mods are left alone
OWN_SOURCE_DOMAINS = frozenset({"crafted", "veiled", "unveiled", "delve"})


@dataclass(frozen=True, slots=True)
class StartModWord:
    """What is said about one start mod: `refusal` when the item cannot hold it, else `note` when it comes from one source only."""

    mod_id: str
    refusal: str | None = None
    note: str | None = None


def start_mod_words(data: GameData, item: Item) -> tuple[StartModWord, ...]:
    """The refusals and notes of the explicit mods of `item`, in its order; a mod that rolls on it gets none.

    An influenced item of a class the model gives no influence tags to is not checked (its pool is out of scope, `actions.item_tags`).
    """
    try:
        tags = frozenset(item_tags(data, item))
    except OutOfScopeError:
        return ()
    base = data.base_items[item.base_id]
    words = []
    for entry in item.mods:
        mod = data.mods[entry.mod_id]
        refusal, note = _judge(data, mod, tags, base.item_class, item)
        if refusal or note:
            words.append(StartModWord(mod.id, refusal, note))
    return tuple(words)


def start_mod_notes(data: GameData, item: Item) -> tuple[str, ...]:
    """The notes of the start mods of `item` that come from one source only, in its order: what the plan says of its start item."""
    return tuple(word.note for word in start_mod_words(data, item) if word.note is not None)


def _judge(data: GameData, mod: Mod, tags: frozenset[str], item_class: str, item: Item) -> tuple[str | None, str | None]:
    if mod.domain in OWN_SOURCE_DOMAINS:
        return None, None
    rolls = spawn_weight(mod, tags) > 0
    if rolls and mod.required_level <= item.item_level:
        return None, None
    sources = list(_named_sources(data, mod, item_class, item))
    if rolls:
        source = " or ".join(sources) if sources else "a mod carried over from an item of a higher level (an Awakener's Orb, a recombinator)"
        return None, (
            f"{mod.id} rolls on this base from item level {mod.required_level}, above the start item's {item.item_level}:"
            f" it comes only from {source}"
        )
    homes = sorted({weight.tag for weight in mod.spawn_weights if weight.weight > 0})
    mechanic = [tag for tag in homes if _mechanic_tag_here(data, tag, tags)]
    if homes and not sources and not mechanic:
        return _cannot_be_there(mod, homes, tags, item_class, item), None
    if sources:
        return None, f"{mod.id} rolls on no item like the start item; it comes only from {' or '.join(sources)}"
    if mechanic:
        return None, (
            f"{mod.id} rolls only on items tagged {', '.join(mechanic)}, a tag no base carries: a league's own craft gives it to an"
            " item like this one, and the game data does not hold that craft; it is taken as the item holds it"
        )
    return None, (
        f"{mod.id} rolls on no item at all (every spawn weight is 0) and the game data names no source of it here (an essence,"
        " the Orb of Dominance, a Harvest swap): it is taken as the item holds it"
    )


def _mechanic_tag_here(data: GameData, tag: str, tags: frozenset[str]) -> bool:
    """Whether `tag` is a tag a league's own craft puts on an item like this one: no base and no influence carries it, and it ends in
    `_<tag>` for a tag of the item (`necropolis_boots` on boots); `deepwater_sword` is not one for a Sceptre, which has no `sword` tag."""
    if tag in _carried_tags(data):
        return False
    return any(tag.endswith(f"_{own}") for own in tags if own != "default")


_CARRIED: dict[int, tuple[GameData, frozenset[str]]] = {}


def _carried_tags(data: GameData) -> frozenset[str]:
    """Every tag a base of `data` carries, and every influence tag: the tags of an item the game data itself can make."""
    hit = _CARRIED.get(id(data))
    if hit is not None and hit[0] is data:
        return hit[1]
    keys = INFLUENCE_TAGS.value
    carried = {tag for base in data.base_items.values() for tag in base.tags}
    carried |= {f"{key}_{influence}" for key in keys["classes"].values() for influence in keys["influences"].values()}
    _CARRIED[id(data)] = (data, frozenset(carried))
    return _CARRIED[id(data)][1]


def _named_sources(data: GameData, mod: Mod, item_class: str, item: Item) -> Iterable[str]:
    """The sources the data names that give `mod` to an item of `item_class`, in words."""
    for essence in sorted(data.essences.values(), key=lambda record: record.name):
        if forced_mod_id(data, essence, item.base_id) == mod.id:
            yield essence.name
    if is_elevated(mod):
        yield "an Orb of Dominance (an Elevated mod)"
    for row in data.mod_equivalences:
        if mod.id in row and any(other not in (None, mod.id) and other in data.mods for other in row):
            yield "a Harvest swap of its row of the Mod Equivalencies table"
            break


def _cannot_be_there(mod: Mod, homes: list[str], tags: frozenset[str], item_class: str, item: Item) -> str:
    elsewhere = [tag for tag in homes if tag not in tags]
    if not elsewhere:  # a tag of the item has a positive weight, but an earlier weight of 0 on another of its tags decides first
        barred = next(weight.tag for weight in mod.spawn_weights if weight.tag in tags)
        return (
            f"{mod.id} cannot be on this item: its spawn weights bar it here, the first of them this item matches being `{barred}`"
            f" with weight 0, and no essence, Orb of Dominance or Harvest swap gives it to a {item_class}"
        )
    keys = INFLUENCE_TAGS.value
    class_key = keys["classes"].get(item_class)
    by_tag = {f"{class_key}_{tag}": name for name, tag in keys["influences"].items()} if class_key else {}
    lacking = sorted({by_tag[tag] for tag in elsewhere if tag in by_tag})
    if lacking:
        held = ", ".join(sorted(influence.value for influence in item.influences)) or "none"
        return (
            f"{mod.id} rolls on this base only with the {' or '.join(lacking)} influence, and the target's `influence:` has"
            f" {held}: no item like this one can hold it (add the influence if the item has it)"
        )
    return (
        f"{mod.id} cannot be on this item: the game data rolls it only on items tagged {', '.join(elsewhere)}, which this base"
        f" ({item.base_id}) is not, and no essence, Orb of Dominance or Harvest swap gives it to a {item_class}"
    )
