"""Raw repoe-fork PoE2 JSON (already parsed) into the typed model, with strict validation.

Copied from PoE1's `crafting_system.data.normalize` and reworked (ADR-0066). The functions take parsed JSON and touch no file or
network, so tests feed them excerpts. A missing key, a value of the wrong type (a `bool` is not an int) or a record that is not
an object raises `RawFormatError` naming the record and the field. Extra raw keys are ignored: repoe-fork adds some now and then.

What is kept, and what is dropped and why:

- `mods.json`: only mods of the domains `item`, `misc`, `crafted` and `desecrated` whose generation type is `prefix` or
  `suffix` (`KEPT_DOMAINS`, `KEPT_GENERATION_TYPES`): the affixes crafting adds and removes. `misc` is the domain of the jewels:
  in 0.5.5.10 every base of domain `misc` is of class Jewel, and every `misc` prefix and suffix that can roll rolls on a jewel
  only (377 kept, 320 of them roll on a released jewel base; #1858). Dropped: every other domain (monster, area, map, heist,
  sanctum, tablet, flask, ...: not on an item crafting acts on), and the generation types `unique` (the fixed mods of unique
  items, unique jewels included, and Craft-bench leftovers of the `crafted` domain), `corrupted` (Vaal implicit outcomes: a later
  Vaal ticket widens `KEPT_GENERATION_TYPES`) and the rest. Of a kept mod, dropped fields: `generation_weights` (empty on every kept mod),
  `grants_effects` (empty on every kept mod) and `gold_value` (null on every kept mod). A spawn weight other than 0 or 1 is
  refused: the export would then carry real weights, and the model must change, not silently read a number as "can roll".
- `base_items.json`: every base. Dropped fields: `properties` (armour, damage, stack sizes, texts), `visual_identity`,
  `inherits_from`, `grants_buff`, `skills_granted`: none decides a craft.
- `item_classes.json`: id, name, category id. Dropped: `category` (the markup form of the category id) and `influence_tags`
  (null for every PoE2 class: PoE2 has no influences).
- `tags.json`: the list, as is.
- `mods_by_base.json`: per item class and tag set, the bases and the mod ids per generation type, in file order. Dropped: the
  per-mod level (the mod's `required_level`, equal in every entry of 0.5.5.10) and the key the mods are grouped by (a group or a
  type, both on the mod itself).
- `augments.json`: per augment, its type, required level, limit and per-category effects. Nothing dropped but markup-free names
  (the export has none; the name is the base item's).
- `stat_translations/stat_descriptions.json`: per entry, the stat ids, the English lines (string, format, conditions, index
  handlers) and the trade stat ids. Dropped: the nine other languages, `reminder_text`, `is_markup` and `hidden` (null on every
  entry of 0.5.5.10), and the trade stats' texts and types (the id names the stat on the trade site).
"""

from collections.abc import Mapping
from types import MappingProxyType
from typing import Any

from .errors import RawFormatError
from .model import (
    Augment,
    AugmentEffect,
    AugmentStat,
    BaseItem,
    ItemClass,
    Mod,
    ModPool,
    SpawnTag,
    StatRange,
    StatTranslation,
    TranslationCondition,
    TranslationLine,
)

MODS_FILE = "mods.json"
MODS_BY_BASE_FILE = "mods_by_base.json"
BASE_ITEMS_FILE = "base_items.json"
TAGS_FILE = "tags.json"
ITEM_CLASSES_FILE = "item_classes.json"
AUGMENTS_FILE = "augments.json"
STAT_TRANSLATIONS_FILE = "stat_translations/stat_descriptions.json"
REPOE_FILES = (MODS_FILE, MODS_BY_BASE_FILE, BASE_ITEMS_FILE, TAGS_FILE, ITEM_CLASSES_FILE, AUGMENTS_FILE, STAT_TRANSLATIONS_FILE)

KEPT_DOMAINS = frozenset({"item", "misc", "crafted", "desecrated"})
KEPT_GENERATION_TYPES = frozenset({"prefix", "suffix"})


def describe(value: Any) -> str:
    text = repr(value)
    if len(text) > 60:
        text = text[:57] + "..."
    return f"{type(value).__name__} {text}"


def bad(where: str, field: str, expected: str, value: Any) -> RawFormatError:
    return RawFormatError(f"{where}: field {field!r} must be {expected}, got {describe(value)}")


def is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def raw(record: Mapping, key: str, where: str, path: str = "") -> Any:
    if key not in record:
        raise RawFormatError(f"{where}: missing field {path + key!r}")
    return record[key]


def text(record: Mapping, key: str, where: str, path: str = "") -> str:
    value = raw(record, key, where, path)
    if not isinstance(value, str):
        raise bad(where, path + key, "a string", value)
    return value


def opt_text(record: Mapping, key: str, where: str, path: str = "") -> str | None:
    value = raw(record, key, where, path)
    if value is not None and not isinstance(value, str):
        raise bad(where, path + key, "a string or null", value)
    return value


def integer(record: Mapping, key: str, where: str, path: str = "") -> int:
    value = raw(record, key, where, path)
    if not is_int(value):
        raise bad(where, path + key, "an integer", value)
    return value


def opt_integer(record: Mapping, key: str, where: str, path: str = "") -> int | None:
    value = raw(record, key, where, path)
    if value is not None and not is_int(value):
        raise bad(where, path + key, "an integer or null", value)
    return value


def boolean(record: Mapping, key: str, where: str, path: str = "") -> bool:
    value = raw(record, key, where, path)
    if not isinstance(value, bool):
        raise bad(where, path + key, "true or false", value)
    return value


def obj(record: Mapping, key: str, where: str, path: str = "") -> Mapping:
    value = raw(record, key, where, path)
    if not isinstance(value, dict):
        raise bad(where, path + key, "an object", value)
    return value


def items_of(record: Mapping, key: str, where: str, path: str = "") -> list:
    value = raw(record, key, where, path)
    if not isinstance(value, list):
        raise bad(where, path + key, "a list", value)
    return value


def str_tuple(record: Mapping, key: str, where: str, path: str = "") -> tuple[str, ...]:
    values = items_of(record, key, where, path)
    for index, value in enumerate(values):
        if not isinstance(value, str):
            raise bad(where, f"{path}{key}[{index}]", "a string", value)
    return tuple(values)


def opt_str_tuple(record: Mapping, key: str, where: str, path: str = "") -> tuple[str, ...]:
    """A list of strings, where null (and a missing key) mean none."""
    if record.get(key) is None:
        return ()
    return str_tuple(record, key, where, path)


def objects(record: Mapping, key: str, where: str, expected: str, path: str = "") -> list[tuple[str, Mapping]]:
    """The elements of a list field, each checked to be an object, with the path used in messages."""
    values = items_of(record, key, where, path)
    for index, value in enumerate(values):
        if not isinstance(value, dict):
            raise bad(where, f"{path}{key}[{index}]", expected, value)
    return [(f"{path}{key}[{index}].", value) for index, value in enumerate(values)]


def records(raw_file: Any, file: str, kind: str) -> list[tuple[str, str, Mapping]]:
    """(id, `where` text for messages, record) of every record of a file that is an object keyed by id."""
    if not isinstance(raw_file, dict):
        raise RawFormatError(f"{file}: must be an object of {kind} records keyed by id, got {describe(raw_file)}")
    found = []
    for record_id, record in raw_file.items():
        where = f"{file} {kind} {record_id!r}"
        if not isinstance(record, dict):
            raise RawFormatError(f"{where}: the record must be an object, got {describe(record)}")
        found.append((record_id, where, record))
    return found


def is_kept_mod(record: Mapping, where: str) -> bool:
    """Whether a raw mod is one the model keeps (its domain and generation type are checked to be strings first)."""
    return text(record, "domain", where) in KEPT_DOMAINS and text(record, "generation_type", where) in KEPT_GENERATION_TYPES


def _spawn_tags(record: Mapping, where: str) -> tuple[SpawnTag, ...]:
    found = []
    for path, item in objects(record, "spawn_weights", where, "an object with tag and weight"):
        weight = integer(item, "weight", where, path)
        if weight not in (0, 1):
            raise RawFormatError(
                f"{where}: field {path + 'weight'!r} is {weight}, but a PoE2 spawn weight is 0 or 1 (can roll or not); "
                "an export with real weights needs a change of the model, not a silent read"
            )
        found.append(SpawnTag(text(item, "tag", where, path), weight == 1))
    return tuple(found)


def normalize_mods(raw_mods: Any) -> Mapping[str, Mod]:
    mods = {}
    for mod_id, where, record in records(raw_mods, MODS_FILE, "mod"):
        if not is_kept_mod(record, where):
            continue
        mods[mod_id] = Mod(
            id=mod_id,
            name=text(record, "name", where),
            text=opt_text(record, "text", where),
            type=text(record, "type", where),
            groups=str_tuple(record, "groups", where),
            domain=record["domain"],
            generation_type=record["generation_type"],
            required_level=integer(record, "required_level", where),
            stats=tuple(
                StatRange(text(stat, "id", where, path), integer(stat, "min", where, path), integer(stat, "max", where, path))
                for path, stat in objects(record, "stats", where, "an object with id, min and max")
            ),
            is_essence_only=boolean(record, "is_essence_only", where),
            spawn_tags=_spawn_tags(record, where),
            adds_tags=str_tuple(record, "adds_tags", where),
            implicit_tags=str_tuple(record, "implicit_tags", where),
            grants_skill_gems=opt_str_tuple(record, "grants_skill_gems", where),
        )
    return MappingProxyType(mods)


def _requirements(record: Mapping, where: str) -> tuple[int, int, int, int]:
    """Level, strength, dexterity and intelligence a base asks for; null `requirements` asks for none."""
    found = raw(record, "requirements", where)
    if found is None:
        return (0, 0, 0, 0)
    if not isinstance(found, dict):
        raise bad(where, "requirements", "an object or null", found)
    values = tuple(opt_integer(found, key, where, "requirements.") or 0 for key in ("level", "strength", "dexterity", "intelligence"))
    return values  # type: ignore[return-value]


def normalize_base_items(raw_bases: Any, raw_mods: Any = None) -> Mapping[str, BaseItem]:
    """The bases; with `raw_mods` (the whole mods file, kept or not), each base's `implicit_tags` from its implicit mods' `adds_tags`.
    An implicit that is not in `raw_mods` is refused: the tags it may add decide which mods can roll on the base."""
    bases = {}
    for base_id, where, record in records(raw_bases, BASE_ITEMS_FILE, "base item"):
        implicits = str_tuple(record, "implicits", where)
        bases[base_id] = BaseItem(
            id=base_id,
            name=text(record, "name", where),
            item_class=text(record, "item_class", where),
            domain=text(record, "domain", where),
            drop_level=integer(record, "drop_level", where),
            tags=str_tuple(record, "tags", where),
            implicits=implicits,
            release_state=text(record, "release_state", where),
            requirements=_requirements(record, where),
            inventory_size=(integer(record, "inventory_width", where), integer(record, "inventory_height", where)),
            implicit_tags=() if raw_mods is None else _implicit_tags(raw_mods, implicits, where),
        )
    return MappingProxyType(bases)


def _implicit_tags(raw_mods: Any, implicits: tuple[str, ...], where: str) -> tuple[str, ...]:
    if not isinstance(raw_mods, dict):
        raise RawFormatError(f"{MODS_FILE}: must be an object of mod id to mod, got {describe(raw_mods)}")
    found: dict[str, None] = {}
    for mod_id in implicits:
        record = raw_mods.get(mod_id)
        if not isinstance(record, dict):
            raise RawFormatError(f"{where}: implicit {mod_id!r} is not a mod of {MODS_FILE}")
        found.update(dict.fromkeys(str_tuple(record, "adds_tags", f"{MODS_FILE} mod {mod_id!r}")))
    return tuple(found)


def normalize_item_classes(raw_classes: Any) -> Mapping[str, ItemClass]:
    classes = {}
    for class_id, where, record in records(raw_classes, ITEM_CLASSES_FILE, "item class"):
        classes[class_id] = ItemClass(class_id, text(record, "name", where), opt_text(record, "category_id", where))
    return MappingProxyType(classes)


def normalize_tags(raw_tags: Any) -> tuple[str, ...]:
    if not isinstance(raw_tags, list) or not all(isinstance(tag, str) for tag in raw_tags):
        raise RawFormatError(f"{TAGS_FILE}: must be a list of tag names, got {describe(raw_tags)}")
    return tuple(raw_tags)


def normalize_mod_pools(raw_pools: Any) -> tuple[ModPool, ...]:
    if not isinstance(raw_pools, dict):
        raise RawFormatError(f"{MODS_BY_BASE_FILE}: must be an object keyed by item class name, got {describe(raw_pools)}")
    pools = []
    for class_name, by_tags in raw_pools.items():
        if not isinstance(by_tags, dict):
            raise RawFormatError(f"{MODS_BY_BASE_FILE} item class {class_name!r}: must be an object keyed by tag set, got {describe(by_tags)}")
        for tag_key, record in by_tags.items():
            where = f"{MODS_BY_BASE_FILE} {class_name!r} tag set {tag_key!r}"
            if not isinstance(record, dict):
                raise RawFormatError(f"{where}: the record must be an object, got {describe(record)}")
            sides = {}
            for side, groups in obj(record, "mods", where).items():
                if not isinstance(groups, dict):
                    raise bad(where, f"mods.{side}", "an object of groups", groups)
                ids = []
                for group, levels in groups.items():
                    if not isinstance(levels, dict) or not all(isinstance(m, str) and is_int(v) for m, v in levels.items()):
                        raise bad(where, f"mods.{side}.{group}", "an object of mod id to level", levels)
                    ids.extend(levels)
                sides[side] = tuple(ids)
            pools.append(
                ModPool(
                    item_class_name=class_name,
                    tags=tuple(tag_key.split(",")) if tag_key else (),
                    bases=str_tuple(record, "bases", where),
                    mods=MappingProxyType(sides),
                    conditional_mods=opt_str_tuple(record, "conditional_mods", where),
                )
            )
    return tuple(pools)


def _augment_stats(record: Mapping, key: str, where: str, path: str) -> tuple[AugmentStat, ...]:
    if key not in record:
        return ()
    return tuple(
        AugmentStat(text(stat, "id", where, p), boolean(stat, "local", where, p))
        for p, stat in objects(record, key, where, "an object with id and local", path)
    )


def _targets(effect: Mapping, where: str, path: str) -> tuple[str, ...]:
    """The item kinds an augment effect applies to: a list, or (on a few idols) one string naming them."""
    if isinstance(raw(effect, "target", where, path), str):
        return (effect["target"],)
    return str_tuple(effect, "target", where, path)


def normalize_augments(raw_augments: Any) -> Mapping[str, Augment]:
    augments = {}
    for augment_id, where, record in records(raw_augments, AUGMENTS_FILE, "augment"):
        effects = []
        for category, effect in obj(record, "categories", where).items():
            path = f"categories.{category}."
            if not isinstance(effect, dict):
                raise bad(where, path[:-1], "an object", effect)
            effects.append(
                AugmentEffect(
                    category=category,
                    targets=_targets(effect, where, path),
                    stats=_augment_stats(effect, "stats", where, path),
                    stat_text=opt_str_tuple(effect, "stat_text", where, path),
                    bonded_stats=_augment_stats(effect, "bonded_stats", where, path),
                    bonded_stat_text=opt_str_tuple(effect, "bonded_stat_text", where, path),
                )
            )
        level = record.get("required_level")
        if level is not None and not is_int(level):
            raise bad(where, "required_level", "an integer or null", level)
        limit = record.get("limit")
        if limit is not None and not isinstance(limit, str):
            raise bad(where, "limit", "a string or null", limit)
        augments[augment_id] = Augment(
            id=augment_id,
            type_id=text(record, "type_id", where),
            type_name=text(record, "type_name", where),
            required_level=level,
            limit=limit,
            effects=tuple(effects),
        )
    return MappingProxyType(augments)


def _condition(record: Mapping, where: str, path: str) -> TranslationCondition:
    negated = raw(record, "negated", where, path)
    if negated is not None and not isinstance(negated, bool):
        raise bad(where, path + "negated", "true, false or null", negated)
    return TranslationCondition(opt_integer(record, "min", where, path), opt_integer(record, "max", where, path), negated)


def normalize_stat_translations(raw_translations: Any) -> tuple[StatTranslation, ...]:
    if not isinstance(raw_translations, list):
        raise RawFormatError(f"{STAT_TRANSLATIONS_FILE}: must be a list of translations, got {describe(raw_translations)}")
    found = []
    for index, record in enumerate(raw_translations):
        where = f"{STAT_TRANSLATIONS_FILE} entry #{index}"
        if not isinstance(record, dict):
            raise RawFormatError(f"{where}: the record must be an object, got {describe(record)}")
        lines = []
        for path, line in objects(record, "English", where, "an object with string, format, condition and index_handlers"):
            handlers = items_of(line, "index_handlers", where, path)
            for h_index, handler in enumerate(handlers):
                if not isinstance(handler, list) or not all(isinstance(name, str) for name in handler):
                    raise bad(where, f"{path}index_handlers[{h_index}]", "a list of handler names", handler)
            lines.append(
                TranslationLine(
                    string=text(line, "string", where, path),
                    format=str_tuple(line, "format", where, path),
                    conditions=tuple(_condition(c, where, p) for p, c in objects(line, "condition", where, "an object", path)),
                    index_handlers=tuple(tuple(handler) for handler in handlers),
                )
            )
        trade = record.get("trade_stats") or []
        if not isinstance(trade, list) or not all(isinstance(t, dict) and isinstance(t.get("id"), str) for t in trade):
            raise bad(where, "trade_stats", "a list of objects with an id, or null", trade)
        found.append(StatTranslation(str_tuple(record, "ids", where), tuple(lines), tuple(t["id"] for t in trade)))
    return tuple(found)
