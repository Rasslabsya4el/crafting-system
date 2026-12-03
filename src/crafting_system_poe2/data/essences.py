"""The essence table of Craft of Exile's pinned PoE2 data file: every essence and alloy, its tier, and per item class the
repoe-fork id of the mod it gives (#1855).

The repoe-fork PoE2 export has no essence file; Craft of Exile's file (pinned and fetched by #1836) has one, the `essences`
object. Of it this module reads:

- `types`: the tiers by index (`Lesser`, `Normal`, `Greater`, `Perfect`, `Corrupted`, `Alloy`). Craft of Exile files the
  Essences of the Abyss and of the Breach under `Corrupted`, beside Hysteria, Delirium, Horror and Insanity; the tier is kept as
  the source states it. `Alloy` (the 13 Verisium alloys, a league craft of 0.5) marks an alloy: it is loaded apart, in
  `GameData.alloys`, never among the essences.
- `entries`: each essence's item (Craft of Exile's item id, whose `key` in `items` is the repoe-fork base id) and type.
- `byessences`: per essence, per item-class code (the `class` field of Craft of Exile's classes, one code per item class: 24
  body armours, 22 gloves, 4 amulets, ...), the Craft of Exile mod ids it gives there.

A code is matched to the repoe-fork item class of its bases (through `classes` and `items`), and a mod id to the repoe-fork mod
id (`mods.key`), so no text is matched. An entry can list several mods for one item class: Essence of the Abyss (its prefix and
its suffix form), Essence of the Infinite (strength, dexterity or intelligence), Essence of Enhancement (the six defence types).
They are kept as listed, in file order; which one the game gives on a given base is a rule for the item model, not data.

Refused, by name: an essence whose item is not a repoe-fork base, a mod id the repoe-fork export does not have, a mod it has but
the model does not keep, an unknown tier, and an item-class code whose bases span several item classes. Dropped (the same
table in other forms, or empty): `classmods` (per item-class code, mod id to essence id: a partial index of `byessences`; its
766 pairs in 0.5.5.5 agree with it, and it lacks 402), `basemods` (per class of bases, mod id to essence id for the multi-mod
essences; in 0.5.5.5 each essence's mods there equal its `byessences` list for that item class, 351 of 351), `bymodgroups`, the
entries' `level` and `restriction` (null on every essence of 0.5.5.5) and the label numbers.
"""

from collections.abc import Mapping
from types import MappingProxyType
from typing import Any

from .errors import RawFormatError
from .model import BaseItem, Essence, Mod
from .normalize import integer, is_int, obj, objects, text
from .weights import COE_FILE

ALLOY_TIER = "Alloy"
TIERS = ("Lesser", "Normal", "Greater", "Perfect", "Corrupted", ALLOY_TIER)


def _class_codes(raw: Mapping, base_items: Mapping[str, BaseItem]) -> dict[int, str]:
    """Craft of Exile's item-class code to the repoe-fork item class of its bases; a code with no known base is left out."""
    code_of_class = {}
    for path, entry in objects(obj(raw, "classes", COE_FILE), "entries", f"{COE_FILE} classes", "an object"):
        where = f"{COE_FILE} classes {path[:-1]}"
        code_of_class[integer(entry, "id", where)] = integer(entry, "class", where)
    item_classes: dict[int, set[str]] = {}
    for path, entry in objects(obj(raw, "items", COE_FILE), "entries", f"{COE_FILE} items", "an object"):
        class_id = entry.get("class")
        key = text(entry, "key", f"{COE_FILE} items {path[:-1]}")
        if is_int(class_id) and class_id in code_of_class and key in base_items:
            item_classes.setdefault(code_of_class[class_id], set()).add(base_items[key].item_class)
    codes = {}
    for code, found in item_classes.items():
        if len(found) != 1:
            raise RawFormatError(f"{COE_FILE} item-class code {code}: its bases are of several item classes {sorted(found)}")
        codes[code] = found.pop()
    return codes


def normalize_essences(
    raw: Any,
    mods: Mapping[str, Mod],
    base_items: Mapping[str, BaseItem],
    *,
    known_mod_ids: frozenset[str],
) -> tuple[Mapping[str, Essence], Mapping[str, Essence]]:
    """(essences, alloys) from Craft of Exile's parsed data, keyed by the repoe-fork base id of the essence item.

    `known_mod_ids` are all mod ids of the repoe-fork export (kept or not), to tell a mod it lacks from one the model drops.
    """
    if not isinstance(raw, dict):
        raise RawFormatError(f"{COE_FILE}: must be an object, got {type(raw).__name__}")
    table = obj(raw, "essences", COE_FILE)
    where_types = f"{COE_FILE} essences.types"
    tiers = [text(entry, "id", where_types, path) for path, entry in objects(table, "types", where_types, "an object")]
    unknown_tiers = [tier for tier in tiers if tier not in TIERS]
    if unknown_tiers:
        raise RawFormatError(f"{where_types}: unknown tiers {unknown_tiers}; known are {list(TIERS)}")
    item_key = {}
    for path, entry in objects(obj(raw, "items", COE_FILE), "entries", f"{COE_FILE} items", "an object"):
        where = f"{COE_FILE} items {path[:-1]}"
        item_key[integer(entry, "id", where)] = text(entry, "key", where)
    mod_key = {}
    for path, entry in objects(obj(raw, "mods", COE_FILE), "entries", f"{COE_FILE} mods", "an object"):
        where = f"{COE_FILE} mods {path[:-1]}"
        mod_key[integer(entry, "id", where)] = text(entry, "key", where)
    codes = _class_codes(raw, base_items)
    by_essence = obj(table, "byessences", f"{COE_FILE} essences")

    essences: dict[str, Essence] = {}
    alloys: dict[str, Essence] = {}
    for path, entry in objects(table, "entries", f"{COE_FILE} essences", "an object"):
        where = f"{COE_FILE} essences.{path[:-1]}"
        essence_id, item, type_index = integer(entry, "id", where), integer(entry, "item", where), integer(entry, "type", where)
        if not 0 <= type_index < len(tiers):
            raise RawFormatError(f"{where}: type {type_index} is not one of the {len(tiers)} tiers")
        base_id = item_key.get(item)
        if base_id is None or base_id not in base_items:
            raise RawFormatError(f"{where}: its item {item} ({base_id!r}) is not a repoe-fork base")
        if base_id in essences or base_id in alloys:
            raise RawFormatError(f"{where}: its item {base_id!r} is already another essence entry")
        name = base_items[base_id].name
        per_code = by_essence.get(str(essence_id), {})
        if not isinstance(per_code, dict):
            raise RawFormatError(f"{COE_FILE} essences.byessences {essence_id} ({name}): must be an object of code to mod ids")
        per_class: dict[str, tuple[str, ...]] = {}
        for code, mod_ids in per_code.items():
            here = f"{COE_FILE} essences.byessences {essence_id} ({name}) code {code}"
            if not isinstance(mod_ids, list) or not all(is_int(m) for m in mod_ids):
                raise RawFormatError(f"{here}: must be a list of mod ids")
            if not code.isdigit() or int(code) not in codes:
                raise RawFormatError(f"{here}: the code names no item class of a repoe-fork base")
            resolved = []
            for mod_id in mod_ids:
                key = mod_key.get(mod_id)
                if key is None or key not in known_mod_ids:
                    raise RawFormatError(f"{here}: mod {mod_id} ({key!r}) is unknown to the repoe-fork export")
                if key not in mods:
                    raise RawFormatError(f"{here}: mod {key!r} is in the repoe-fork export but not kept by the model")
                resolved.append(key)
            item_class = codes[int(code)]
            if per_class.get(item_class, tuple(resolved)) != tuple(resolved):
                raise RawFormatError(f"{here}: item class {item_class!r} gets two different lists from two codes")
            per_class[item_class] = tuple(resolved)
        tier = tiers[type_index]
        record = Essence(base_id, name, tier, tier == ALLOY_TIER, MappingProxyType(per_class))
        (alloys if record.is_alloy else essences)[base_id] = record
    return MappingProxyType(essences), MappingProxyType(alloys)
