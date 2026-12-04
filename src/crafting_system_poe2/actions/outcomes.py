"""What every PoE2 action gives: an exact outcome distribution over items, or a refusal with its reason.

An action is a frozen value (`Transmutation(OrbTier.PERFECT)`, `ApplyEssence(<essence id>)`) with:

- `name`: what a plan prints for it;
- `refusal(data, item)`: None when the action is legal on `item`, else the reason in words, naming the rule it rests on;
- `outcomes(data, item, lump=None)`: the items it can make, each with its exact probability (a `Fraction` of the pool weights),
  the probabilities summing to 1; `ActionRefused` (with the same reason) when the action is not legal there. `lump` lets a caller
  that tells mods apart only by side, groups and a key of its own get one outcome per such class of drawn mods (`draw.py`).

An item that is not valid on the data (`Item.validate` fails) is the caller's bug, not a refusal: both calls raise its `ItemError`.
A refusal is about a valid item the action cannot be used on.

Probabilities are exact fractions, not floats: the weights are Craft of Exile's integers, taken as exact (owner, 2026-12-03,
`mod_weight.craft_of_exile_absolute`), so a distribution is checked to sum to exactly 1.
"""

import math
from collections.abc import Iterable
from dataclasses import dataclass
from fractions import Fraction
from typing import TYPE_CHECKING, Protocol

from crafting_system_poe2.data import GameData
from crafting_system_poe2.items import Item

if TYPE_CHECKING:
    from .draw import Lump


class ActionRefused(ValueError):
    """The action is not legal on the item; the message is the reason."""


@dataclass(frozen=True, slots=True)
class Outcome:
    """One item an action can make and its exact probability."""

    item: Item
    probability: Fraction


class Action(Protocol):
    """The shape every PoE2 action has; see the module docstring."""

    @property
    def name(self) -> str: ...

    def refusal(self, data: GameData, item: Item) -> str | None: ...

    def outcomes(self, data: GameData, item: Item, lump: "Lump | None" = None) -> tuple[Outcome, ...]: ...


def distribution(weighted: list[tuple[Item, int]]) -> tuple[Outcome, ...]:
    """Outcomes from (item, weight) pairs, each item's probability its weight over the total; items are distinct by construction."""
    total = sum(weight for _, weight in weighted)
    return tuple(Outcome(item, Fraction(weight, total)) for item, weight in weighted)


def merged(parts: dict[Item, Fraction]) -> tuple[Outcome, ...]:
    """Outcomes from item -> probability, the probabilities summing to 1 (several ways to one item already added up)."""
    if not sums_to_one(parts.values()):
        raise AssertionError(f"probabilities sum to {sum(parts.values())}, not 1")
    return tuple(Outcome(item, probability) for item, probability in parts.items())


def counted(parts: dict[Item, int], denominator: int) -> tuple[Outcome, ...]:
    """Outcomes from item -> integer weight over `denominator`, the weights summing to it (each probability weight / denominator)."""
    if sum(parts.values()) != denominator:
        raise AssertionError(f"weights sum to {sum(parts.values())}, not {denominator}")
    return tuple(Outcome(item, Fraction(weight, denominator)) for item, weight in parts.items())


def sums_to_one(probabilities: Iterable[Fraction]) -> bool:
    """Whether exact fractions sum to exactly 1, in integers over their least common denominator (#2080: no Fraction a term)."""
    probabilities = tuple(probabilities)
    denominator = math.lcm(*(probability.denominator for probability in probabilities))
    return sum(probability.numerator * (denominator // probability.denominator) for probability in probabilities) == denominator
