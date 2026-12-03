"""Write the targets fixture: an excerpt of the pinned PoE2 data (repoe-fork 0.5.5.10, Craft of Exile 0.5.5.5), unchanged records.

Run once from the repo root with the shared cache filled (`CRAFTING_CACHE_DIR`): `uv run --no-sync python
tests_poe2/fixtures/targets/make_excerpt.py`. It keeps the bases named below and every mod of domain `item` or `desecrated`,
prefix or suffix, of the groups named below (rollable on the kept bases or not, so a group's mods the base's tags refuse are in it
too), every Craft of
Exile class of those bases with its weights of the kept mods, and leaves `mods_by_base`, the augments and the stat translations empty
(targets read none of them). The tests read the written files only; this script is how they were made. A fixture of its own, so the
item model's excerpt (`fixtures/items/`) is not edited.
"""

import json
import os
from pathlib import Path

HERE = Path(__file__).parent
CACHE = Path(os.environ["CRAFTING_CACHE_DIR"])
REPOE = CACHE / "repoe-fork-poe2" / "0.5.5.10"
COE = CACHE / "craftofexile-poe2" / "0.5.5.5" / "data.json"

BASES = (
    "Metadata/Items/Armours/Boots/FourBootsStr6Endgame",  # Tasalian Greaves: the boots of reference craft 1 (Maxroll's example)
    "Metadata/Items/Amulets/FourAmulet4",  # Jade Amulet
    "Metadata/Items/Flasks/FourFlaskLife1",  # a flask: never rare
)
GROUPS = (
    "MovementVelocity",  # boots prefix; also the chronomancy hybrid, refused by the boots' tags
    "IncreasedLife",
    "IncreasedMana",
    "DefencesPercent",
    "FireResistance",
    "ColdResistance",
    "LightningResistance",
    "ChaosResistance",  # also the hand wraps' mods (no spawn tag) and a soul mod
    "ReducedAilmentDuration",  # one group, three ladders on boots (freeze, chill, shock)
    "SpellDamage",
    "Strength",  # boots: one ladder of the base's domain and two desecrated ones (Strength and Dexterity, and Intelligence)
    "LightningAndChaosDamageResistance",  # desecrated only on boots
)


def load(name: str):
    return json.loads((REPOE / name).read_text(encoding="utf-8"))


def write(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


def main() -> None:
    base_items = load("base_items.json")
    coe = json.loads(COE.read_text(encoding="utf-8").strip().removeprefix("coedata=").rstrip(";"))
    raw_mods = load("mods.json")
    items = [entry for entry in coe["items"]["entries"] if entry["key"] in BASES]
    class_ids = sorted({entry["class"] for entry in items})
    mods = sorted(
        key
        for key, record in raw_mods.items()
        if record["domain"] in ("item", "desecrated")
        and record["generation_type"] in ("prefix", "suffix")
        and not set(record["groups"]).isdisjoint(GROUPS)
    )

    bases = {key: base_items[key] for key in BASES}
    write(HERE / "repoe" / "base_items.json", bases)
    implicits = {key: raw_mods[key] for record in bases.values() for key in record["implicits"]}  # their adds_tags (#1846)
    write(HERE / "repoe" / "mods.json", {**{key: raw_mods[key] for key in mods}, **implicits})
    classes = load("item_classes.json")
    write(HERE / "repoe" / "item_classes.json", {bases[key]["item_class"]: classes[bases[key]["item_class"]] for key in BASES})
    write(HERE / "repoe" / "tags.json", sorted({tag for record in bases.values() for tag in record["tags"]}))
    write(HERE / "repoe" / "augments.json", {})
    write(HERE / "repoe" / "mods_by_base.json", {})
    write(HERE / "repoe" / "stat_translations" / "stat_descriptions.json", [])

    coe_id = {entry["key"]: entry["id"] for entry in coe["mods"]["entries"]}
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
