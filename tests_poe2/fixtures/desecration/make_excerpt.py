"""Write the desecration fixture: an excerpt of the pinned PoE2 data (repoe-fork 0.5.5.10, Craft of Exile 0.5.5.5), unchanged records.

Run once from the repo root with the shared cache filled (`CRAFTING_CACHE_DIR`): `uv run --no-sync python
tests_poe2/fixtures/desecration/make_excerpt.py`. It keeps two bases, Rawhide Boots (armour: no exclusive desecrated prefixes,
`desecration.no_exclusive_prefixes`) and Iron Ring (jewellery: exclusive desecrated prefixes and suffixes) with the ring's implicit,
the ordinary mods named below, every mod of the desecrated domain Craft of Exile weighs on either base's classes, and the two marks
of the Abyssal Lord (Essence of the Abyss). Every Craft of Exile class of the two item classes is kept with its weights of the kept
mods; no essence, augment or stat translation (`test_actions_desecration.py` reads none). The tests read the written files only;
this script is how they were made.

The ordinary mods are few on purpose, so the tests' distributions are counted by hand: on the boots three prefix ladders
(MovementVelocity, IncreasedLife, LocalIncreasedEvasionRating) and four suffix ladders (ChaosResist, ItemFoundRarityIncrease,
Dexterity, FireResist); on the ring two prefix ladders (IncreasedLife, IncreasedMana) and three suffix ladders (AllAttributes,
whose best tier is below 40, ChaosResist, Strength).
"""

import json
import os
from pathlib import Path

HERE = Path(__file__).parent
CACHE = Path(os.environ["CRAFTING_CACHE_DIR"])
REPOE = CACHE / "repoe-fork-poe2" / "0.5.5.10"
COE = CACHE / "craftofexile-poe2" / "0.5.5.5" / "data.json"

BOOTS = "Metadata/Items/Armours/Boots/FourBootsDex1"  # Rawhide Boots
RING = "Metadata/Items/Rings/FourRing1"  # Iron Ring
BASES = (BOOTS, RING)
LADDERS = (  # every mod of the item domain named `<ladder><number>` is kept; the pool decides which roll on which base
    "MovementVelocity",
    "IncreasedLife",
    "LocalIncreasedEvasionRating",
    "IncreasedMana",
    "ChaosResist",
    "ItemFoundRarityIncrease",
    "Dexterity",
    "FireResist",
    "AllAttributes",
    "Strength",
)
MARKS = ("EssenceAbyssPrefix", "EssenceAbyssSuffix")


def load(name: str):
    return json.loads((REPOE / name).read_text(encoding="utf-8"))


def write(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


def main() -> None:
    base_items = load("base_items.json")
    raw_mods = load("mods.json")
    coe = json.loads(COE.read_text(encoding="utf-8").strip().removeprefix("coedata=").rstrip(";"))
    bases = {key: base_items[key] for key in BASES}
    implicits = {mod_id for record in bases.values() for mod_id in record["implicits"]}

    items = [entry for entry in coe["items"]["entries"] if entry["key"] in BASES]
    class_codes = {c["id"]: c["class"] for c in coe["classes"]["entries"]}
    codes = {class_codes[entry["class"]] for entry in items}
    class_entries = [entry for entry in coe["classes"]["entries"] if entry["class"] in codes]
    class_ids = sorted(entry["id"] for entry in class_entries)
    coe_ids = {entry["key"]: str(entry["id"]) for entry in coe["mods"]["entries"]}
    weighed = {mod for class_id in class_ids for mod, weight in coe["classmods"].get(str(class_id), {}).items() if weight}
    desecrated = sorted(
        key for key, record in raw_mods.items() if record["domain"] == "desecrated" and coe_ids.get(key) in weighed
    )
    ordinary = sorted(
        key
        for key, record in raw_mods.items()
        if record["domain"] == "item" and any(key.startswith(ladder) and key[len(ladder):].isdigit() for ladder in LADDERS)
    )
    mods = (*ordinary, *MARKS, *desecrated, *sorted(implicits))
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
        "items": {"entries": items},
        "mods": {"entries": coe_mods},
        "classmods": {
            str(class_id): {mod: weight for mod, weight in coe["classmods"][str(class_id)].items() if mod in kept}
            for class_id in class_ids
            if str(class_id) in coe["classmods"]
        },
        "essences": {"types": coe["essences"]["types"], "entries": [], "byessences": {}},
    }
    (HERE / "coe").mkdir(exist_ok=True)
    (HERE / "coe" / "data.json").write_text("coedata=" + json.dumps(excerpt, indent=1) + ";\n", encoding="utf-8")


if __name__ == "__main__":
    main()
