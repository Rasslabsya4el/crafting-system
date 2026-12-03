"""Write the fixture of #1846 and #1847: an excerpt of the pinned PoE2 data (repoe-fork 0.5.5.10, Craft of Exile 0.5.5.5) holding one
hand-worked pair of each kind where the two sources disagree on whether a mod can roll, or where Craft of Exile has no row.

Run once from the repo root with the shared cache filled (`CRAFTING_CACHE_DIR`): `uv run --no-sync python
tests_poe2/fixtures/weights_pairs/make_excerpt.py`. Records are copied unchanged; the bases' implicit mods come along (their
`adds_tags`), `mods_by_base` and the stat translations are left empty. The tests read the written files only.
"""

import json
import os
from pathlib import Path

HERE = Path(__file__).parent
CACHE = Path(os.environ["CRAFTING_CACHE_DIR"])
REPOE = CACHE / "repoe-fork-poe2" / "0.5.5.10"
COE = CACHE / "craftofexile-poe2" / "0.5.5.5" / "data.json"

BASES = (
    "Metadata/Items/Armours/Boots/FourBootsDex1",  # Rawhide Boots: a chronomancy mod needs Uhtred's Sidereus
    "Metadata/Items/Armours/BodyArmours/FourBodyStrDexInt3",  # Grasping Mail: its implicit adds ring and genesis_tree tags
    "Metadata/Items/Amulets/FourAmulet4",  # Jade Amulet: genesis_tree and Shaper mods no tag admits; desecrated weights
    "Metadata/Items/Weapons/TwoHandWeapons/Traps/FourTrap1",  # Clay Trap: no class in Craft of Exile (#1847)
)  # and the first [DNT] base and the first HiddenItem base of the item domain (`placeholders`): not counted (#1847)
MODS = (
    "TimeInfluenceMovementSpeed1",  # spawn tag chronomancy (Uhtred's Sidereus)
    "MovementVelocity1",  # rolls on boots by their own tags
    "AllAttributes1",  # spawn tags amulet, ring: Grasping Mail by its implicit's ring tag
    "SpellDamageRing1",  # genesis_tree_caster: weighted on amulets, refused there
    "ChaosNonAilmentDamageOverTimeMultiplierUber1",  # amulet_elder: weighted on amulets, no tag of the export admits it
    "AbyssModArmourJewelleryUlamanSuffixLightningChaosResistance",  # desecrated, Craft of Exile weight 1
    "GenesisTreeAmuletAnaemiaOnHit",  # desecrated Genesis Tree mod, Craft of Exile weight 1000, spawn tag breach_desecration
    "TrapDamageOnWeapon1",  # trap mod: no weight on any base
    "FireDamagePrefixOnWeapon1",  # rolls on traps and wands; weighted on wands, not on traps (no class)
)  # and one genesis_tree mod Craft of Exile weighs on Grasping Mail, and one mod each placeholder's tags admit (`main`)
AUGMENTS = ("Metadata/Items/SoulCores/RuneWarpingTimeInfluence", "Metadata/Items/SoulCores/RuneWarpingAdditionalSuffix")


def load(name: str):
    return json.loads((REPOE / name).read_text(encoding="utf-8"))


def write(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


def rolls_by_tags(record, tags) -> bool:
    """Whether `tags` let the mod roll: the first spawn tag in them decides (`Mod.can_roll_on`)."""
    for spawn in record["spawn_weights"]:
        if spawn["tag"] in tags:
            return bool(spawn["weight"])
    return False


def drawn(record) -> bool:
    return record["domain"] == "item" and record["generation_type"] in ("prefix", "suffix")


def main() -> None:
    base_items = load("base_items.json")
    coe = json.loads(COE.read_text(encoding="utf-8").strip().removeprefix("coedata=").rstrip(";"))
    raw_mods = load("mods.json")
    placeholders = (
        next(key for key, record in base_items.items() if record["name"].startswith("[DNT]") and record["domain"] == "item"),
        next(key for key, record in base_items.items() if record["item_class"] == "HiddenItem" and record["domain"] == "item"),
    )
    keys = (*BASES, *placeholders)
    coe_id = {entry["key"]: entry["id"] for entry in coe["mods"]["entries"]}
    mail = base_items[BASES[1]]
    mail_class = next(entry["class"] for entry in coe["items"]["entries"] if entry["key"] == BASES[1])
    genesis = next(
        key
        for key, record in raw_mods.items()
        if drawn(record)
        and key in coe_id
        and str(coe_id[key]) in coe["classmods"][str(mail_class)]
        and any(spawn["tag"] == "genesis_tree_minion" and spawn["weight"] for spawn in record["spawn_weights"])
        and not rolls_by_tags(record, mail["tags"])
    )
    admitted = tuple(
        next(key for key, record in raw_mods.items() if drawn(record) and rolls_by_tags(record, base_items[base]["tags"]))
        for base in placeholders
    )
    mods = tuple(dict.fromkeys((*MODS, genesis, *admitted)))
    bases = {key: base_items[key] for key in keys}
    write(HERE / "repoe" / "base_items.json", bases)
    implicits = {key: raw_mods[key] for record in bases.values() for key in record["implicits"]}
    write(HERE / "repoe" / "mods.json", {**{key: raw_mods[key] for key in mods}, **implicits})
    classes = load("item_classes.json")
    write(HERE / "repoe" / "item_classes.json", {record["item_class"]: classes[record["item_class"]] for record in bases.values()})
    write(HERE / "repoe" / "tags.json", sorted({tag for record in bases.values() for tag in record["tags"]}))
    augments = load("augments.json")
    write(HERE / "repoe" / "augments.json", {key: augments[key] for key in AUGMENTS})
    write(HERE / "repoe" / "mods_by_base.json", {})
    write(HERE / "repoe" / "stat_translations" / "stat_descriptions.json", [])

    items = [entry for entry in coe["items"]["entries"] if entry["key"] in keys]
    class_ids = sorted({entry["class"] for entry in items})
    coe_mods = [entry for entry in coe["mods"]["entries"] if entry["key"] in mods]
    kept = {str(entry["id"]) for entry in coe_mods}
    excerpt = {
        "classes": {"entries": [entry for entry in coe["classes"]["entries"] if entry["id"] in class_ids]},
        "items": {"entries": items},
        "mods": {"entries": coe_mods},
        "classmods": {
            str(class_id): {mod: weight for mod, weight in coe["classmods"][str(class_id)].items() if mod in kept}
            for class_id in class_ids
            if str(class_id) in coe["classmods"]
        },
        "essences": {"types": [], "entries": [], "byessences": {}},  # the loader reads the essence table; none kept here
    }
    (HERE / "coe").mkdir(exist_ok=True)
    (HERE / "coe" / "data.json").write_text("coedata=" + json.dumps(excerpt, indent=1) + ";\n", encoding="utf-8")


if __name__ == "__main__":
    main()
