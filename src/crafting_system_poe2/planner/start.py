"""A bought start (#2016): the plan begins at an item the player buys with mods on it (a magic base with top movement speed, a rare
with two wanted mods: `.claude/scratch/poe2/systems.md` section 6, crafts 2 and 4), not at a normal base.

`BoughtStart` is that item as the caller read it on a trade listing: its base (id or English name), item level, rarity (normal, magic
or rare), explicit mods (by id, or as `ExplicitMod` with their fractured, crafted or desecrated marks), unrevealed desecrated slots,
quality and limit raises, and its price as a `StatedPrice` (Exalted Orbs and the listing it was read from). The planner never prices
a bought item itself: a trade search for items with mods is its own ticket (`prices/`).

`start_item(data, target, start)` builds the `Item` (`Item.build`: the base's implicits, then `Item.validate`) and refuses it with
`StartRefused`, its reason in words: a base, an item level or a limit raise other than the target's (the search holds them
constant: no action changes them), a corrupted, mirrored or sanctified item (no action of the planner takes one), or an item the
item model refuses (`Item.validate`'s reason, e.g. two mods of one group).

The planner's entry (`plan_target(..., start=...)`) begins the search at that item, and every "start again" buys another such item
at the stated price (`search.Search`'s restart leads to the start it is given and costs the price it is given).
"""

from dataclasses import dataclass, field

from crafting_system_poe2.data import GameData
from crafting_system_poe2.items import ExplicitMod, Item, ItemError, LimitRaise, Quality, Rarity, Side
from crafting_system_poe2.targets import Target, TargetError, find_base

from .offers import StatedPrice


class StartRefused(ValueError):
    """A bought start the planner cannot begin at; the message says why."""


@dataclass(frozen=True, slots=True)
class BoughtStart:
    """An item the player buys with mods on it and its stated price; see the module docstring. `mods` take ids or `ExplicitMod`s."""

    base: str
    item_level: int
    rarity: Rarity
    mods: tuple[ExplicitMod, ...]
    price: StatedPrice
    unrevealed: tuple[Side, ...] = ()
    quality: Quality = field(default_factory=Quality)
    raised: LimitRaise = field(default_factory=LimitRaise)
    corrupted: bool = False
    mirrored: bool = False
    sanctified: bool = False

    def __post_init__(self) -> None:
        mods = (self.mods,) if isinstance(self.mods, (str, ExplicitMod)) else tuple(self.mods)
        object.__setattr__(self, "mods", tuple(mod if isinstance(mod, ExplicitMod) else ExplicitMod(mod) for mod in mods))
        object.__setattr__(self, "rarity", Rarity(self.rarity))
        object.__setattr__(self, "unrevealed", tuple(Side(side) for side in self.unrevealed))
        if not isinstance(self.price, StatedPrice):
            raise TypeError(f"a bought start's price is a StatedPrice (Exalted Orbs and its source), not {self.price!r}")

    def words(self, base_name: str) -> str:
        """The item in words: rarity, base, item level and its mods with their marks."""
        marks = ("fractured", "crafted", "desecrated")
        mods = [
            mod.mod_id + "".join(f" ({mark})" for mark in marks if getattr(mod, mark)) for mod in self.mods
        ] + [f"an unrevealed desecrated {side.value}" for side in self.unrevealed]
        held = f" with {', '.join(mods)}" if mods else " with no mod"
        return f"a {self.rarity} {base_name} of item level {self.item_level}{held}"


def start_item(data: GameData, target: Target, start: BoughtStart) -> Item:
    """The item of `start`, built and validated, or `StartRefused` with the reason (see the module docstring)."""
    try:
        base_id = find_base(data, start.base)
        wanted = find_base(data, target.base)
    except TargetError as error:
        raise StartRefused(f"the bought start's base: {error}") from error
    differences = []
    if base_id != wanted:
        differences.append(f"its base is {data.base_items[base_id].name} ({base_id}), the target's is {data.base_items[wanted].name} ({wanted})")
    if start.item_level != target.item_level:
        differences.append(f"its item level is {start.item_level}, the target's is {target.item_level}")
    if start.raised != target.raised:
        differences.append(f"its limit raise is {start.raised}, the target's is {target.raised}")
    for state in ("corrupted", "mirrored", "sanctified"):
        if getattr(start, state):
            differences.append(f"it is {state}, and no action of the planner takes a {state} item")
    if differences:
        raise StartRefused(f"the bought start differs from the target: {'; '.join(differences)}")
    try:
        return Item.build(
            data, base_id, start.item_level, start.rarity, start.mods,
            unrevealed=start.unrevealed, quality=start.quality, raised=start.raised,
        )  # fmt: skip
    except ItemError as error:
        raise StartRefused(f"the bought start is not an item the game holds: {error}") from error
