"""PoE2 abstraction: the state of the search, an item as the target and the actions see it (ADR-0009, reworked for PoE2).

`state_of(item, data, marks)` is the `State` of a concrete item: its rarity, its PoE2 marks, and each explicit mod as a `Slot` (its
side, its mod groups, its crafted, fractured and desecrated marks, and the requirements it meets, which the caller gives as `marks`).
Two items of one search with the same state are told apart by no action of #1863 and by no goal check, so the search keeps one of
them. See `state.py` for why that is exact and what it assumes. A search keys by `Keying(data, start, meets, actions)`, which on a
rare item drops what none of its offered actions reads (`keying.py`, #1896).

Copied in idea from PoE1's `crafting_system.abstraction`, never imported (ADR-0066). May import only: data, rules, items, actions.
"""

from .keying import POOL_ONLY_ON_A_RARE, READS_CRAFTED_AND_ITS_GROUPS, Keying, reads_only_the_pool_on_a_rare
from .state import Junk, Slot, State, state_of

__all__ = [
    "POOL_ONLY_ON_A_RARE",
    "READS_CRAFTED_AND_ITS_GROUPS",
    "Junk", "Keying", "Slot", "State", "reads_only_the_pool_on_a_rare",
    "state_of",
]
