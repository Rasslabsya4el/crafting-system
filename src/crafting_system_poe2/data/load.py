"""Load the pinned PoE2 data from the cache, offline, into `GameData` (copied from PoE1's `data/load.py`, reworked)."""

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from .errors import MissingDataError, RawFormatError
from .essences import normalize_essences
from .fetch import read_verified_files
from .model import GameData, WeightProvenance
from .normalize import (
    AUGMENTS_FILE,
    BASE_ITEMS_FILE,
    ITEM_CLASSES_FILE,
    MODS_BY_BASE_FILE,
    MODS_FILE,
    REPOE_FILES,
    STAT_TRANSLATIONS_FILE,
    TAGS_FILE,
    normalize_augments,
    normalize_base_items,
    normalize_item_classes,
    normalize_mod_pools,
    normalize_mods,
    normalize_stat_translations,
    normalize_tags,
)
from .pin import PIN, Pin, WeightsPin
from .weights import COE_FILE, WEIGHT_KIND, normalize_weights, parse_coe


def load_game_data(pin: Pin = PIN, cache_dir: Path | None = None) -> GameData:
    """Verify the cached files of both sources against the pin, parse them and normalize them.

    Never opens a network connection: a missing file raises `MissingDataError` (run the fetch command), a changed one
    `HashMismatchError`, a file that is not the expected shape `RawFormatError`.
    """
    contents = read_verified_files(pin.repoe, cache_dir)
    unlisted = [name for name in REPOE_FILES if name not in contents]
    if unlisted:
        raise MissingDataError(f"the repoe pin for {pin.repoe.version} does not list {', '.join(unlisted)}")
    weights = read_verified_files(pin.weights, cache_dir)
    if COE_FILE not in weights:
        raise MissingDataError(f"the weights pin for {pin.weights.data_patch} does not list {COE_FILE}")
    return normalize_game_data(
        {name: _parse(name, contents[name]) for name in REPOE_FILES},
        parse_coe(weights[COE_FILE]),
        version=pin.repoe.version,
        weights_pin=pin.weights,
    )


def provenance_of(weights_pin: WeightsPin) -> WeightProvenance:
    return WeightProvenance(WEIGHT_KIND, weights_pin.source, weights_pin.data_patch, weights_pin.date)


def normalize_game_data(raw: Mapping[str, Any], raw_coe: Any, *, version: str, weights_pin: WeightsPin) -> GameData:
    """The parsed repoe-fork files (by pinned name) and Craft of Exile's parsed object into one `GameData`."""
    mods = normalize_mods(raw[MODS_FILE])
    base_items = normalize_base_items(raw[BASE_ITEMS_FILE], raw[MODS_FILE])
    known_mod_ids = frozenset(raw[MODS_FILE])
    essences, alloys = normalize_essences(raw_coe, mods, base_items, known_mod_ids=known_mod_ids)
    return GameData(
        version=version,
        mods=mods,
        base_items=base_items,
        item_classes=normalize_item_classes(raw[ITEM_CLASSES_FILE]),
        tags=normalize_tags(raw[TAGS_FILE]),
        mod_pools=normalize_mod_pools(raw[MODS_BY_BASE_FILE]),
        augments=normalize_augments(raw[AUGMENTS_FILE]),
        stat_translations=normalize_stat_translations(raw[STAT_TRANSLATIONS_FILE]),
        weights=normalize_weights(
            raw_coe, mods, base_items, provenance_of(weights_pin), known_mod_ids=known_mod_ids
        ),
        essences=essences,
        alloys=alloys,
    )


def _parse(name: str, data: bytes) -> Any:
    try:
        return json.loads(data)
    except (json.JSONDecodeError, UnicodeDecodeError) as error:
        raise RawFormatError(f"{name}: not valid JSON: {error}") from error
