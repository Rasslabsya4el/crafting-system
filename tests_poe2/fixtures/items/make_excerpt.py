"""Write the item-model fixture: an excerpt of the pinned PoE2 data (repoe-fork 0.5.5.10, Craft of Exile 0.5.5.5), unchanged records.

Run once from the repo root with the shared cache filled (`CRAFTING_CACHE_DIR`): `uv run --no-sync python
tests_poe2/fixtures/items/make_excerpt.py`. It keeps the bases, mods and augments named below, every Craft of Exile class of
those bases with its weights of the kept mods, and leaves `mods_by_base` and the stat translations empty (the item model
reads neither). The tests read the written files only; this script is how they were made.
"""

import json
import os
from pathlib import Path

HERE = Path(__file__).parent
CACHE = Path(os.environ["CRAFTING_CACHE_DIR"])
REPOE = CACHE / "repoe-fork-poe2" / "0.5.5.10"
COE = CACHE / "craftofexile-poe2" / "0.5.5.5" / "data.json"

BASES = (
    "Metadata/Items/Armours/Boots/FourBootsDex1",  # Rawhide Boots
    "Metadata/Items/Amulets/FourAmulet4",  # Jade Amulet
    "Metadata/Items/Jewels/JewelDex",  # Emerald
    "Metadata/Items/Flasks/FourFlaskLife1",  # a flask: never rare
)
MODS = (
    *(f"IncreasedLife{n}" for n in range(1, 14)),
    *(f"MovementVelocity{n}" for n in range(1, 7)),
    "IncreasedMana1",
    "IncreasedMana2",
    "IncreasedMana3",
    "SpellDamage1",
    *(f"FireResist{n}" for n in range(1, 9)),
    *(f"Dexterity{n}" for n in range(1, 9)),
    "Strength1",
    "Strength2",
    "ChaosResist1",
    "ChaosResist2",
    "CriticalStrikeChance1",
    "TimeInfluenceMovementSpeed1",  # chronomancy: weighted on boots by Craft of Exile, refused by the boots' tags (#1846)
    "AbyssModArmourJewelleryUlamanSuffixLightningChaosResistance",  # desecrated
    "StrIntMasterItemGenerationCanHaveMultipleCraftedMods",  # domain crafted: a PoE1 bench leftover the model refuses
    "JewelAttackDamage",
    "JewelElementalDamage",
    "JewelEvasion",
    "JewelAttackSpeed",
    "JewelMovementSpeed",
    "JewelAttackCriticalChance",
)
GENESIS_AMULET_MODS = 1  # how many genesis_tree mods weighted on the amulet to keep (refused by its tags, #1846)
AUGMENTS = ("Metadata/Items/SoulCores/RuneWarpingAdditionalSuffix", "Metadata/Items/SoulCores/RuneWarpingAdditionalCraftedMod")


def load(name: str):
    return json.loads((REPOE / name).read_text(encoding="utf-8"))


def write(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


def rolls_by_tags(record, tags) -> bool:
    """Whether the base's tags let the mod roll: the first spawn tag the base has decides (`Mod.can_roll_on`)."""
    for spawn in record["spawn_weights"]:
        if spawn["tag"] in tags:
            return bool(spawn["weight"])
    return False


def main() -> None:
    base_items = load("base_items.json")
    coe =json.loads(COE.read_text(encoding="utf-8").strip().removeprefix("coedata=").rstrip(";"))
    raw_mods = load("mods.json")
    coe_id = {entry["key"]: entry["id"] for entry in coe["mods"]["entries"]}
    items = [entry for entry in coe["items"]["entries"] if entry["key"] in BASES]
    class_ids = sorted({entry["class"] for entry in items})
    amulet_class = next(entry["class"] for entry in items if entry["key"] == BASES[1])
    genesis = [
        key
        for key, record in raw_mods.items()
        if key in coe_id
        and str(coe_id[key]) in coe["classmods"][str(amulet_class)]
        and record["domain"] == "item"
        and any(spawn["tag"] == "genesis_tree_caster" and spawn["weight"] for spawn in record["spawn_weights"])
        and not rolls_by_tags(record, base_items[BASES[1]]["tags"])
    ][:GENESIS_AMULET_MODS]
    mods = (*MODS, *genesis)

    bases = {key: base_items[key] for key in BASES}
    write(HERE / "repoe" / "base_items.json", bases)
    implicits = {key: raw_mods[key] for record in bases.values() for key in record["implicits"]}  # their adds_tags (#1846)
    write(HERE / "repoe" / "mods.json", {**{key: raw_mods[key] for key in mods}, **implicits})
    classes = load("item_classes.json")
    write(HERE / "repoe" / "item_classes.json", {bases[key]["item_class"]: classes[bases[key]["item_class"]] for key in BASES})
    write(HERE / "repoe" / "tags.json", sorted({tag for record in bases.values() for tag in record["tags"]}))
    augments = load("augments.json")
    write(HERE / "repoe" / "augments.json", {key: augments[key] for key in AUGMENTS})
    write(HERE / "repoe" / "mods_by_base.json", {})
    write(HERE / "repoe" / "stat_translations" / "stat_descriptions.json", [])

    kept = {str(coe_id[key]) for key in mods if key in coe_id}
    excerpt = {
        "classes": {"entries": [entry for entry in coe["classes"]["entries"] if entry["id"] in class_ids]},
        "items": {"entries": items},
        "mods": {"entries": [entry for entry in coe["mods"]["entries"] if entry["key"] in mods]},
        "classmods": {
            str(class_id): {mod: weight for mod, weight in coe["classmods"][str(class_id)].items() if mod in kept}
            for class_id in class_ids
        },
        "essences": {"types": [], "entries": [], "byessences": {}},  # the loader reads the essence table (#1855); none kept here
    }
    (HERE / "coe").mkdir(exist_ok=True)
    (HERE / "coe" / "data.json").write_text("coedata=" + json.dumps(excerpt, indent=1) + ";\n", encoding="utf-8")


if __name__ == "__main__":
    main()
