"""Write the planner fixture: an excerpt of the pinned PoE2 data (repoe-fork 0.5.5.10, Craft of Exile 0.5.5.5), unchanged records.

Run once from the repo root with the shared cache filled (`CRAFTING_CACHE_DIR`): `uv run --no-sync python
tests_poe2/fixtures/planner/make_excerpt.py`. It keeps Tasalian Greaves (the boots of reference craft 1), every prefix and suffix of
domain `item` the boots' tags let roll (at any level, so the item level gate is the planner's, not the excerpt's), every essence of
the data with its boots list only (Craft of Exile's item-class code of the boots) and the mods those lists name, every Craft of Exile
class of the boots with its weights of the kept mods, and leaves `mods_by_base`, the augments and the stat translations empty (the
planner reads none of them). So the pool of the boots here is the pool of the full data: the plan's odds are the real ones. The tests
read the written files only; this script is how they were made.
"""

import json
import os
from pathlib import Path

HERE = Path(__file__).parent
CACHE = Path(os.environ["CRAFTING_CACHE_DIR"])
REPOE = CACHE / "repoe-fork-poe2" / "0.5.5.10"
COE = CACHE / "craftofexile-poe2" / "0.5.5.5" / "data.json"

BOOTS = "Metadata/Items/Armours/Boots/FourBootsStr6Endgame"  # Tasalian Greaves


def load(name: str):
    return json.loads((REPOE / name).read_text(encoding="utf-8"))


def write(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


def rolls_on(record, tags) -> bool:
    """The first spawn weight whose tag the base has decides, as `Mod.can_roll_on` reads it."""
    for spawn in record["spawn_weights"]:
        if spawn["tag"] in tags:
            return spawn["weight"] > 0
    return False


def main() -> None:
    base_items = load("base_items.json")
    raw_mods = load("mods.json")
    coe = json.loads(COE.read_text(encoding="utf-8").strip().removeprefix("coedata=").rstrip(";"))
    tags = set(base_items[BOOTS]["tags"])

    items = coe["items"]["entries"]
    boots_entry = next(entry for entry in items if entry["key"] == BOOTS)
    boots_code = next(c["class"] for c in coe["classes"]["entries"] if c["id"] == boots_entry["class"])
    class_entries = [entry for entry in coe["classes"]["entries"] if entry["class"] == boots_code]
    class_ids = sorted(entry["id"] for entry in class_entries)

    item_key = {entry["id"]: entry["key"] for entry in items}
    essence_entries = [entry for entry in coe["essences"]["entries"] if item_key.get(entry["item"]) in base_items]
    by_essence = {
        str(entry["id"]): {
            code: mods for code, mods in coe["essences"]["byessences"].get(str(entry["id"]), {}).items() if code == str(boots_code)
        }
        for entry in essence_entries
    }
    coe_key = {str(entry["id"]): entry["key"] for entry in coe["mods"]["entries"]}
    essence_mods = {coe_key[str(mod)] for lists in by_essence.values() for mods in lists.values() for mod in mods if str(mod) in coe_key}

    mods = sorted(
        {
            key
            for key, record in raw_mods.items()
            if record["domain"] == "item" and record["generation_type"] in ("prefix", "suffix") and rolls_on(record, tags)
        }
        | essence_mods
    )
    essence_items = {item_key[entry["item"]] for entry in essence_entries}
    bases = {key: base_items[key] for key in (BOOTS, *sorted(essence_items))}
    write(HERE / "repoe" / "base_items.json", bases)
    write(HERE / "repoe" / "mods.json", {key: raw_mods[key] for key in mods})
    classes = load("item_classes.json")
    write(HERE / "repoe" / "item_classes.json", {record["item_class"]: classes[record["item_class"]] for record in bases.values()})
    write(HERE / "repoe" / "tags.json", sorted({tag for record in bases.values() for tag in record["tags"]}))
    write(HERE / "repoe" / "augments.json", {})
    write(HERE / "repoe" / "mods_by_base.json", {})
    write(HERE / "repoe" / "stat_translations" / "stat_descriptions.json", [])

    coe_mods = [entry for entry in coe["mods"]["entries"] if entry["key"] in mods]
    kept = {str(entry["id"]) for entry in coe_mods}
    excerpt = {
        "classes": {"entries": class_entries},
        "items": {"entries": [entry for entry in items if entry["key"] in bases]},
        "mods": {"entries": coe_mods},
        "classmods": {
            str(class_id): {mod: weight for mod, weight in coe["classmods"][str(class_id)].items() if mod in kept}
            for class_id in class_ids
            if str(class_id) in coe["classmods"]
        },
        "essences": {"types": coe["essences"]["types"], "entries": essence_entries, "byessences": by_essence},
    }
    (HERE / "coe").mkdir(exist_ok=True)
    (HERE / "coe" / "data.json").write_text("coedata=" + json.dumps(excerpt, indent=1) + ";\n", encoding="utf-8")


if __name__ == "__main__":
    main()
