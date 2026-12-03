"""Write the essences fixture (#1859): an excerpt of the pinned PoE2 data (repoe-fork 0.5.5.10, Craft of Exile 0.5.5.5), records
unchanged, for the essences whose table lists several mods on one item class.

Run once from the repo root with the shared cache filled (`CRAFTING_CACHE_DIR`): `uv run --no-sync python
tests_poe2/fixtures/essences/make_excerpt.py`. It keeps three bases of two item classes (Rawhide Boots, dex; Rough Greaves, str;
Iron Ring), the essences named below with their lists on boots and rings only, every mod those lists name, a few filler mods,
every Craft of Exile class of those item classes with its weights of the kept mods, and leaves `mods_by_base`, the augments and the
stat translations empty. The tests read the written files only; this script is how they were made.

Apart from `fixtures/actions/` (one base, hand-counted pools), so its pool totals stay as they are.
"""

import json
import os
from pathlib import Path

HERE = Path(__file__).parent
CACHE = Path(os.environ["CRAFTING_CACHE_DIR"])
REPOE = CACHE / "repoe-fork-poe2" / "0.5.5.10"
COE = CACHE / "craftofexile-poe2" / "0.5.5.5" / "data.json"

BASES = (
    "Metadata/Items/Armours/Boots/FourBootsDex1",  # Rawhide Boots: dex_armour
    "Metadata/Items/Armours/Boots/FourBootsStr1",  # Rough Greaves: str_armour
    "Metadata/Items/Rings/FourRing1",  # Iron Ring: rolls all three attributes
)
CURRENCY = "Metadata/Items/Currency/"
ESSENCES = (
    CURRENCY + "CurrencyGreaterEssenceDefences",  # Greater Essence of Enhancement: six defence mods on boots
    CURRENCY + "CurrencyGreaterEssenceAttribute",  # Greater Essence of the Infinite: Strength6, Dexterity6, Intelligence6
    CURRENCY + "CurrencyCorruptedEssenceAbyss",  # Essence of the Abyss: EssenceAbyssPrefix, EssenceAbyssSuffix
    CURRENCY + "CurrencyCorruptedEssenceBreach",  # Essence of the Breach: EssenceBreach on rings
    CURRENCY + "CurrencyCorruptedEssenceHysteria",  # Essence of Hysteria: one mod per class
)
FILLERS = (
    "MovementVelocity5",
    "IncreasedLife3",
    "IncreasedLife4",
    "ChaosResist4",
    "ItemFoundRarityIncrease2",
    "RingImplicitPhysicalDamage1",
    "AbyssModArmourJewelleryUlamanSuffixLightningChaosResistance",  # a desecrated suffix that rolls on boots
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
    keys = (*BASES, *ESSENCES)
    bases = {key: base_items[key] for key in keys}

    items = [entry for entry in coe["items"]["entries"] if entry["key"] in keys]
    class_of_id = {entry["id"]: entry["class"] for entry in coe["classes"]["entries"]}
    codes = {class_of_id[entry["class"]] for entry in items if entry["key"] in BASES}
    class_entries = [entry for entry in coe["classes"]["entries"] if entry["class"] in codes]
    class_ids = sorted(entry["id"] for entry in class_entries)
    item_ids = {entry["id"]: entry["key"] for entry in items}
    essence_entries = [entry for entry in coe["essences"]["entries"] if item_ids.get(entry["item"]) in ESSENCES]
    by_essence = {
        str(entry["id"]): {
            code: mods for code, mods in coe["essences"]["byessences"].get(str(entry["id"]), {}).items() if int(code) in codes
        }
        for entry in essence_entries
    }
    coe_key = {entry["id"]: entry["key"] for entry in coe["mods"]["entries"]}
    listed = {coe_key[mod] for lists in by_essence.values() for mods in lists.values() for mod in mods}
    mod_keys = sorted(listed | set(FILLERS))
    coe_mods = [entry for entry in coe["mods"]["entries"] if entry["key"] in mod_keys]
    kept = {str(entry["id"]) for entry in coe_mods}

    write(HERE / "repoe" / "base_items.json", bases)
    write(HERE / "repoe" / "mods.json", {key: raw_mods[key] for key in mod_keys})
    classes = load("item_classes.json")
    write(HERE / "repoe" / "item_classes.json", {record["item_class"]: classes[record["item_class"]] for record in bases.values()})
    write(HERE / "repoe" / "tags.json", sorted({tag for record in bases.values() for tag in record["tags"]}))
    write(HERE / "repoe" / "augments.json", {})
    write(HERE / "repoe" / "mods_by_base.json", {})
    write(HERE / "repoe" / "stat_translations" / "stat_descriptions.json", [])
    excerpt = {
        "classes": {"entries": class_entries},
        "items": {"entries": items},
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
