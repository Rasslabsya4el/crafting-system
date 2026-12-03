"""The errors of the PoE2 item model: each names why an item is refused (copied from PoE1's `items/errors.py`, reworked)."""


class ItemError(ValueError):
    """An item breaks a rule of the item model; the message says which and why."""


class UnknownBaseError(ItemError):
    """The base is not in the game data."""


class UnknownModError(ItemError):
    """A mod is not in the game data."""


class ModSlotError(ItemError):
    """A mod cannot take an explicit slot of this item: not a prefix or suffix, of a domain the base does not take, a
    desecrated mod without its mark, or a bench craft (domain crafted)."""


class RarityError(ItemError):
    """The item's class cannot be of this rarity (a flask, charm or relic is never rare)."""


class ItemLevelError(ItemError):
    """The item level is outside the model's range."""


class CapacityError(ItemError):
    """More prefixes or more suffixes than the item's rarity, class and limit raises allow."""


class GroupConflictError(ItemError):
    """Two mods of one mod group (they exclude each other)."""


class CraftedLimitError(ItemError):
    """More crafted mods than the item may hold."""


class DesecratedLimitError(ItemError):
    """More desecrated mods, revealed or not, than the item may hold."""


class StateError(ItemError):
    """A combination of marks the game does not make: a fractured desecrated mod, two fractured mods, a sanctified item that is not
    rare, an implicit the base does not have, a negative quality, a rarity that is not one."""


class TierError(ItemError):
    """A mod has no tier on a base: it cannot roll there."""


class ValueRangeError(ItemError):
    """A mod's rolled values do not fit its stats: another count, or a value outside a stat's range."""
