"""The price names of the goods a PoE2 craft uses, by kind, read from `craft_goods.json`.

A price name is the item's in-game name, as poe.ninja and the trade site write it ("Greater Exalted Orb", "Omen of Light"). The
list is data: a new patch (1.0) edits `craft_goods.json`, not this module. `UNOBTAINABLE` holds the craft goods that no longer
drop; they are never priced and stand in the price file's `absent` block with their reason.
"""

import json
from collections.abc import Mapping
from dataclasses import dataclass
from importlib import resources

CRAFT_GOODS_FILE = "craft_goods.json"
KINDS = ("currency", "essence", "omen", "bone", "catalyst")  # the order reports list them in

EXALTED_ORB = "Exalted Orb"
DIVINE_ORB = "Divine Orb"
CHAOS_ORB = "Chaos Orb"
FRACTURING_ORB = "Fracturing Orb"


@dataclass(frozen=True)
class CraftGoods:
    patch: str
    by_kind: Mapping[str, tuple[str, ...]]  # kind -> names, in KINDS order
    unobtainable: Mapping[str, str]  # name -> why it is never priced

    def kind_of(self, name: str) -> str | None:
        """The kind of a craft good, or None for a good no craft uses."""
        return next((kind for kind, names in self.by_kind.items() if name in names), None)

    def names(self) -> tuple[str, ...]:
        """Every obtainable craft good, kind by kind."""
        return tuple(name for names in self.by_kind.values() for name in names)


def parse_craft_goods(document: object, where: str = CRAFT_GOODS_FILE) -> CraftGoods:
    """The craft goods of a parsed `craft_goods.json`; a bad shape, an unknown kind or a name listed twice is a `ValueError`."""
    if not isinstance(document, dict):
        raise ValueError(f"{where}: must be a JSON object")
    patch, kinds, unobtainable = document.get("patch"), document.get("kinds"), document.get("unobtainable", {})
    if not isinstance(patch, str) or not patch.strip():
        raise ValueError(f"{where}: patch must be a non-empty string")
    if not isinstance(kinds, dict) or set(kinds) != set(KINDS):
        raise ValueError(f"{where}: kinds must name exactly {', '.join(KINDS)}")
    seen: dict[str, str] = {}
    by_kind = {}
    for kind in KINDS:
        names = kinds[kind]
        if not isinstance(names, list) or not names or not all(isinstance(n, str) and n.strip() for n in names):
            raise ValueError(f"{where}: kind {kind!r} must be a non-empty list of names")
        for name in names:
            if name in seen:
                raise ValueError(f"{where}: {name!r} is listed under {seen[name]!r} and {kind!r}")
            seen[name] = kind
        by_kind[kind] = tuple(names)
    if not isinstance(unobtainable, dict) or not all(isinstance(r, str) and r.strip() for r in unobtainable.values()):
        raise ValueError(f"{where}: unobtainable must be an object of name -> reason")
    for name in unobtainable:
        if name in seen:
            raise ValueError(f"{where}: {name!r} is both obtainable ({seen[name]!r}) and unobtainable")
    if EXALTED_ORB not in by_kind["currency"]:
        raise ValueError(f"{where}: the unit, {EXALTED_ORB}, must be a currency craft good")
    return CraftGoods(patch, by_kind, dict(unobtainable))


def load_craft_goods() -> CraftGoods:
    """The craft goods shipped with the package."""
    text = resources.files(__package__).joinpath(CRAFT_GOODS_FILE).read_text(encoding="utf-8")
    return parse_craft_goods(json.loads(text))


CRAFT_GOODS = load_craft_goods()
