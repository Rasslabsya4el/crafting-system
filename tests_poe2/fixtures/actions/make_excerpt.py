"""Write the actions fixture: an excerpt of the pinned PoE2 data (repoe-fork 0.5.5.10, Craft of Exile 0.5.5.5), unchanged records.

Run once from the repo root with the shared cache filled (`CRAFTING_CACHE_DIR`): `uv run --no-sync python
tests_poe2/fixtures/actions/make_excerpt.py`. It keeps Rawhide Boots, the mods named below, the essences named below with their
boots list only (Craft of Exile's item-class code of the boots), every Craft of Exile class of the boots with its weights of the kept
mods, and leaves `mods_by_base`, the augments and the stat translations empty (the actions read none of them). The tests read the
written files only; this script is how they were made.

The mods are few on purpose, so the tests' distributions are counted by hand: two prefix ladders (MovementVelocity, IncreasedLife),
two suffix ladders (ChaosResist at weight 250, ItemFoundRarityIncrease whose best tier is below every floor), and the mods the kept
essences give on boots (Dexterity6 rolls on dex boots too; Strength6 and Intelligence6 do not).
"""

import json
import os
from pathlib import Path

HERE = Path(__file__).parent
CACHE = Path(os.environ["CRAFTING_CACHE_DIR"])
REPOE = CACHE / "repoe-fork-poe2" / "0.5.5.10"
COE = CACHE / "craftofexile-poe2" / "0.5.5.5" / "data.json"

BOOTS = "Metadata/Items/Armours/Boots/FourBootsDex1"  # Rawhide Boots
CURRENCY = "Metadata/Items/Currency/"
ESSENCES = (
    CURRENCY + "CurrencyGreaterEssenceChaos",  # Greater Essence of Ruin: ChaosResist4 on boots
    CURRENCY + "CurrencyLesserEssenceLife",  # Lesser Essence of the Body: IncreasedLife3 on boots
    CURRENCY + "CurrencyGreaterEssenceAttribute",  # Greater Essence of the Infinite: three mods on boots (#1859)
    CURRENCY + "CurrencyGreaterEssenceFire",  # Greater Essence of Flames: no mod on boots
    CURRENCY + "CurrencyCorruptedEssenceHysteria",  # Essence of Hysteria: tier Corrupted, MovementVelocity5 on boots
    CURRENCY + "CurrencyPerfectEssenceChaos",  # Perfect Essence of Ruin: tier Perfect
)
MODS = (
    *(f"MovementVelocity{n}" for n in range(1, 7)),
    *(f"IncreasedLife{n}" for n in range(1, 10)),
    *(f"ChaosResist{n}" for n in range(1, 7)),
    *(f"ItemFoundRarityIncrease{n}" for n in range(1, 4)),
    "Strength6",
    "Dexterity6",
    "Intelligence6",
)


def load(name: str):
    return json.loads((REPOE / name).read_text(encoding="utf-8"))


def write(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


def main() -> None:
    base_items = load("base_items.json")
    raw_mods = load("mods.json")
    coe = json.loads(COE.read_text(encoding="utf-8").strip().removeprefix("coedata=").rstrip(";"))
    keys = (BOOTS, *ESSENCES)
    bases = {key: base_items[key] for key in keys}
    write(HERE / "repoe" / "base_items.json", bases)
    write(HERE / "repoe" / "mods.json", {key: raw_mods[key] for key in MODS})
    classes = load("item_classes.json")
    write(HERE / "repoe" / "item_classes.json", {record["item_class"]: classes[record["item_class"]] for record in bases.values()})
    write(HERE / "repoe" / "tags.json", sorted({tag for record in bases.values() for tag in record["tags"]}))
    write(HERE / "repoe" / "augments.json", {})
    write(HERE / "repoe" / "mods_by_base.json", {})
    write(HERE / "repoe" / "stat_translations" / "stat_descriptions.json", [])

    items = [entry for entry in coe["items"]["entries"] if entry["key"] in keys]
    boots_class = next(entry["class"] for entry in items if entry["key"] == BOOTS)
    class_entries = [entry for entry in coe["classes"]["entries"] if entry["class"] == next(
        c["class"] for c in coe["classes"]["entries"] if c["id"] == boots_class
    )]
    class_ids = sorted(entry["id"] for entry in class_entries)
    boots_code = str(class_entries[0]["class"])
    coe_mods = [entry for entry in coe["mods"]["entries"] if entry["key"] in MODS]
    kept = {str(entry["id"]) for entry in coe_mods}
    item_ids = {entry["id"]: entry["key"] for entry in items}
    essence_entries = [entry for entry in coe["essences"]["entries"] if item_ids.get(entry["item"]) in ESSENCES]
    by_essence = {
        str(entry["id"]): {
            code: mods for code, mods in coe["essences"]["byessences"].get(str(entry["id"]), {}).items() if code == boots_code
        }
        for entry in essence_entries
    }
    excerpt = {
        "classes": {"entries": class_entries},
        "items": {"entries": [entry for entry in items if entry["key"] == BOOTS or entry["id"] in {e["item"] for e in essence_entries}]},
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
