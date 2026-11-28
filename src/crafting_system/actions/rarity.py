"""The one refusal of an action that would make an item a rarity its class cannot hold (#1728): a flask or a tincture is never rare.

`refuse_rarity` is called where an action gives the item its new rarity (`outcomes.retained_item`, the reroll every Chaos-like action
starts from; `add.add_one_mod`, a Regal Orb; the Veiled Chaos Orb's and the Awakener's Orb's own rare item). The rule reads the base's
item class in the game data (`items.holds_rarity`, `affix_count.classes_never_rare`). The actions that need a rare item need no check of
their own: no action makes a rare item of such a class, and a target cannot start from one (`targets.parse`).
"""

from crafting_system.data import GameData
from crafting_system.items import Item, Rarity, holds_rarity
from crafting_system.items.words import base_words

from .errors import NotApplicableError

__all__ = ["refuse_rarity"]



def refuse_rarity(data: GameData, item: Item, rarity: Rarity) -> None:
    """Raise `NotApplicableError` when an item of `item`'s base cannot be of `rarity` (a game refusal: nothing is used)."""
    if not holds_rarity(data, item.base_id, rarity):
        item_class = data.base_items[item.base_id].item_class
        raise NotApplicableError(f"the item is a {base_words(data, item.base_id)}, and an item of its class ({item_class}) is never {rarity.value}")
