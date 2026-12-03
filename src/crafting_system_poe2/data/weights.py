"""Craft of Exile's PoE2 data file into `ModWeights`, matched to the repoe-fork mod and base ids.

The file is JavaScript, `coedata={...};`, around one JSON object. Of it this module reads four tables:

- `classes.entries`: Craft of Exile's classes of bases (`id`). A class is finer than an item class: the body armours are seven
  classes by attribute (str, dex, int, str/dex, ...), the wands six by their implicit skill. Weights can differ between the
  classes of one item class (in 0.5.5.5, 264 pairs of mod and item class do), so weights are kept per class, never merged.
- `items.entries`: bases, each with its repoe-fork base id (`key`) and its class (`class`). A class's item class is the one
  item class of its bases in the repoe-fork data; a class whose bases span two item classes is refused.
- `mods.entries`: mods, each with its repoe-fork mod id (`key`) and Craft of Exile's numeric id (`id`).
- `classmods`: per class id, per mod id, the weight.

The match is by those keys: Craft of Exile names every mod and base by the repoe-fork id, so no text is matched. Kept: the weight
of every mod the model keeps (`GameData.mods`) on every class that has at least one base the repoe-fork data knows. Counted and
dropped (`ModWeights.dropped`): weights of mods the model does not keep (other domains, unique or corrupted generation types),
weights of mods unknown to the repoe-fork data, bases unknown to it, and classes with no known base (strongbox, map device
"classes" of Craft of Exile's own). Everything else in the file (labels, essences, socketables, emotions, methods) is dropped:
the owner took the weights alone as the truth (2026-12-03); the rest is for later tickets to read from the same pinned file.
"""

import json
from collections.abc import Mapping
from types import MappingProxyType
from typing import Any

from .errors import RawFormatError
from .model import BaseItem, Mod, ModWeights, WeightClass, WeightProvenance
from .normalize import bad, describe, integer, is_int, obj, objects, text

COE_FILE = "data.json"
COE_PREFIX = "coedata="
WEIGHT_KIND = "absolute"  # Craft of Exile's figures are taken as the weights (mod_weight.craft_of_exile_absolute), not as estimates


def parse_coe(data: bytes) -> Any:
    """The JSON object inside Craft of Exile's `coedata=...;` file."""
    try:
        body = data.decode("utf-8")
    except UnicodeDecodeError as error:
        raise RawFormatError(f"{COE_FILE}: not UTF-8: {error}") from error
    body = body.lstrip("﻿").strip()
    if not body.startswith(COE_PREFIX):
        raise RawFormatError(f"{COE_FILE}: must start with {COE_PREFIX!r}, got {body[:20]!r}")
    body = body[len(COE_PREFIX) :].rstrip(";").rstrip()
    try:
        return json.loads(body)
    except (json.JSONDecodeError, RecursionError) as error:
        raise RawFormatError(f"{COE_FILE}: the object after {COE_PREFIX!r} is not valid JSON: {error}") from error


def _entries(raw: Mapping, table: str) -> list[tuple[str, Mapping]]:
    where = f"{COE_FILE} table {table!r}"
    return [(f"{where} {path[:-1]}", entry) for path, entry in objects(obj(raw, table, COE_FILE), "entries", where, "an object")]


def normalize_weights(
    raw: Any,
    mods: Mapping[str, Mod],
    base_items: Mapping[str, BaseItem],
    provenance: WeightProvenance,
    *,
    known_mod_ids: frozenset[str] | None = None,
) -> ModWeights:
    """Craft of Exile's parsed data into `ModWeights` for the kept `mods` and the repoe-fork `base_items`.

    `known_mod_ids` are all mod ids of the repoe-fork export (kept or not), to tell a mod the model drops from one the export
    does not have; None counts every mod that is not kept as dropped by the model.
    """
    if not isinstance(raw, dict):
        raise RawFormatError(f"{COE_FILE}: must be an object, got {describe(raw)}")
    dropped = {"weights of mods not kept": 0, "weights of mods unknown to repoe": 0, "bases unknown to repoe": 0, "classes with no known base": 0}

    class_ids = []
    for where, entry in _entries(raw, "classes"):
        class_id = integer(entry, "id", where)
        if class_id in class_ids:
            raise RawFormatError(f"{where}: class id {class_id} is listed twice")
        class_ids.append(class_id)
    seen_bases: set[str] = set()
    bases_of: dict[int, list[str]] = {class_id: [] for class_id in class_ids}
    for where, entry in _entries(raw, "items"):
        key, class_id = text(entry, "key", where), entry.get("class")
        if not is_int(class_id) or class_id not in bases_of:
            continue  # an item outside every class: currency, gems, fragments
        if key not in base_items:
            dropped["bases unknown to repoe"] += 1
            continue
        if key in seen_bases:
            raise RawFormatError(f"{where}: base {key!r} is in two classes; a base must be in one")
        seen_bases.add(key)
        bases_of[class_id].append(key)

    mod_key = {}
    for where, entry in _entries(raw, "mods"):
        mod_key[integer(entry, "id", where)] = text(entry, "key", where)

    class_mods = obj(raw, "classmods", COE_FILE)
    classes = {}
    class_of_base = {}
    for class_id in class_ids:
        bases = tuple(bases_of[class_id])
        if not bases:
            dropped["classes with no known base"] += 1
            continue
        item_classes = sorted({base_items[base].item_class for base in bases})
        if len(item_classes) != 1:
            raise RawFormatError(f"{COE_FILE} class {class_id}: its bases are of several item classes {item_classes}")
        table = class_mods.get(str(class_id), {})
        where = f"{COE_FILE} classmods {class_id}"
        if not isinstance(table, dict):
            raise RawFormatError(f"{where}: must be an object of mod id to weight, got {describe(table)}")
        weights = {}
        for raw_mod_id, weight in table.items():
            if not is_int(weight) or weight < 0:
                raise bad(where, raw_mod_id, "a weight, a whole number 0 or more", weight)
            try:
                repoe_id = mod_key[int(raw_mod_id)]
            except (ValueError, KeyError):
                raise RawFormatError(f"{where}: mod id {raw_mod_id!r} is not in the mods table") from None
            if repoe_id in mods:
                weights[repoe_id] = weight
            elif known_mod_ids is not None and repoe_id not in known_mod_ids:
                dropped["weights of mods unknown to repoe"] += 1
            else:
                dropped["weights of mods not kept"] += 1
        classes[class_id] = WeightClass(class_id, item_classes[0], bases, MappingProxyType(weights))
        for base in bases:
            class_of_base[base] = class_id
    return ModWeights(provenance, MappingProxyType(classes), MappingProxyType(class_of_base), MappingProxyType(dropped))
