"""Write the quality and rolled-values fixture (#1861): an excerpt of the pinned PoE2 data (repoe-fork 0.5.5.10, Craft of Exile
0.5.5.5), unchanged records.

Run once from the repo root with the shared cache filled (`CRAFTING_CACHE_DIR`): `uv run --no-sync python
tests_poe2/fixtures/quality/make_excerpt.py`. It keeps the bases and mods named below, every Craft of Exile class of those bases
with its weights of the kept mods, and leaves `mods_by_base`, the augments and the stat translations empty. The tests read the
written files only; this script is how they were made. A fixture of its own, as adding these bases to `fixtures/items/` would
change that fixture's hand counts.
"""

import json
import os
from pathlib import Path

HERE = Path(__file__).parent
CACHE = Path(os.environ["CRAFTING_CACHE_DIR"])
REPOE = CACHE / "repoe-fork-poe2" / "0.5.5.10"
COE = CACHE / "craftofexile-poe2" / "0.5.5.5" / "data.json"

BASES = (
    "Metadata/Items/Armours/Boots/FourBootsDex1",  # Rawhide Boots: plain quality
    "Metadata/Items/Rings/FourRing1",  # Iron Ring: catalyst quality, maximum 20
    "Metadata/Items/Rings/FourRingBreach",  # Breach Ring: maximum 40
    "Metadata/Items/Belts/FourBelt1",  # Rawhide Belt: no quality
    "Metadata/Items/Quivers/FourQuiver1",  # Broadhead Quiver: no quality
    "Metadata/Items/Jewels/JewelDex",  # Emerald: Refined catalyst quality
)
MODS = (
    "IncreasedLife3",  # one stat
    "EssenceBreach",  # Essence of the Breach: local_maximum_quality_+ 20
    "AddedPhysicalDamage4",  # two stats: added physical damage 4..6 to 8..11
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
    bases = {key: base_items[key] for key in BASES}
    write(HERE / "repoe" / "base_items.json", bases)
    implicits = {key: raw_mods[key] for record in bases.values() for key in record["implicits"]}  # their adds_tags (#1846)
    write(HERE / "repoe" / "mods.json", {**{key: raw_mods[key] for key in MODS}, **implicits})
    classes = load("item_classes.json")
    write(HERE / "repoe" / "item_classes.json", {bases[key]["item_class"]: classes[bases[key]["item_class"]] for key in BASES})
    write(HERE / "repoe" / "tags.json", sorted({tag for record in bases.values() for tag in record["tags"]}))
    write(HERE / "repoe" / "augments.json", {})
    write(HERE / "repoe" / "mods_by_base.json", {})
    write(HERE / "repoe" / "stat_translations" / "stat_descriptions.json", [])

    items = [entry for entry in coe["items"]["entries"] if entry["key"] in BASES]
    class_ids = sorted({entry["class"] for entry in items})
    coe_mods = [entry for entry in coe["mods"]["entries"] if entry["key"] in MODS]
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
