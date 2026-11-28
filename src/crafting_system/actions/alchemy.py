"""The Orb of Alchemy: a normal item becomes rare with 4, 5 or 6 mods (8:3:1)."""

from collections.abc import Mapping
from dataclasses import dataclass

from crafting_system.data import GameData
from crafting_system.items import Item, Rarity, holds_rarity
from crafting_system.rules import get_rule

from .catalog import kind
from .contract import Action, Adds, Previewable, Reads
from .draw import refuse_unmodelled
from .errors import NotApplicableError
from .outcomes import Outcomes
from .strand_use import SPEND_CHAOS_FAMILY, SpendLaw, StrandUse

__all__ = [
    "AlchemyOrb",
]

ACCEPTS_NORMAL_ONLY = get_rule("alchemy.accepts_normal_only")
COUNT_LIKE_CHAOS = get_rule("alchemy.count_like_chaos")
REFUSED_ON_CORRUPTED = get_rule("magic_orbs.refused_on_corrupted")
COST = get_rule("alchemy.cost")
JEWELS_TAKE_THE_ORBS = get_rule("jewel.ordinary_orbs_work_on_jewels")
JEWEL_REROLL_COUNT = get_rule("jewel.reroll_mod_count")


@dataclass(frozen=True)
class AlchemyOrb(Action):
    """One Orb of Alchemy."""

    def label(self, data: GameData | None = None) -> str:
        return "Orb of Alchemy"

    def previewable(self, data: GameData | None = None) -> Previewable:
        return Previewable.BY_ITEM_TEXT  # ADR-0055: only the Lock's item text covers it; the claim is approximate

    def currency_item(self, data: GameData | None = None) -> str:
        return "Orb of Alchemy"

    def preview_claims(self, data: GameData | None = None) -> frozenset[str]:
        return frozenset({"hinekora_lock.alchemy_orb_previewed"})

    def strand_use(self, data: GameData | None = None) -> StrandUse:
        return StrandUse.cutting(SpendLaw.uniform(SPEND_CHAOS_FAMILY.value["alchemy"]), SPEND_CHAOS_FAMILY)  # ADR-0041: cuts, spends 0 to 50

    def resources(self, data: GameData | None = None) -> Mapping[str, int]:
        return dict(COST.value)

    def reads(self, data: GameData) -> Reads:
        return Reads.nothing()

    def adds(self, data: GameData | None = None, item: Item | None = None) -> Adds:
        return Adds.erasing(named=frozenset())

    def outcomes(self, data: GameData, item: Item) -> Outcomes:
        """The outcomes of using the orb on `item`.

        Raises `NotApplicableError` for an item that is not normal or is corrupted, and `OutOfScopeError` for a cluster jewel or an influenced item of a class with no influence class key (a normal item holds no metamod). The draw is the one of a Chaos
        Orb on a rare item with no mod.
        """
        if item.rarity is not Rarity.NORMAL:
            raise NotApplicableError(f"an Orb of Alchemy works on a normal item only, and this item is {item.rarity}")
        if item.corrupted:
            raise NotApplicableError("the item is corrupted, and a corrupted item takes no Orb of Alchemy")
        refuse_unmodelled(data, item, jewels=True)
        return Outcomes.reroll(data, item, tag=None, cut=self.cut_of(data, item))


@kind("alchemy-orb", order=70)  # a planner kind since #973, with the Orb of Scouring that leaves a Normal item
def _alchemy_orb(data: GameData, item: Item):
    if item.rarity is Rarity.NORMAL and holds_rarity(data, item.base_id, Rarity.RARE):  # a flask is never rare (#1728)
        yield AlchemyOrb()
