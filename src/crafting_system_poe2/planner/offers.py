"""The actions a PoE2 plan may use on a target's base, each with its price from the price file, and the start's price.

Offered: the Orb of Transmutation and the Orb of Augmentation in their three tiers (#1863), the Regal, Exalted and Chaos Orbs in
their three tiers, the Orb of Alchemy and the Orb of Annulment (#1891), and every essence of the data that names a mod on the base's
item class (`GameData.essence_mods`), a Lesser, normal or Greater one as `ApplyEssence`, a Perfect or Corrupted one as
`ReplaceWithEssence` (#1920), the latter only when the caller asks (`replacing_essences`): offered, they keep the crafted mark in
the rare key and grow the search 3 to 4 times on the reference boots (#1936), so they are off by default until that is settled. An
essence that names no mod on the class can act on no item of the base and is not listed. An action is priced by
its name in the price file (`Transmutation(OrbTier.PERFECT).name` is "Perfect Orb of Transmutation", an essence by its English
name); one with no price there is not offered and stands in `unpriced` with the price file's reason, never at zero (ADR-0007).

The start is a bought normal base, priced by the base's English name, and every retry buys a new one at that price. The PoE2 price
file has no base prices yet (#1876): then the caller states the price (`StatedPrice`, a figure and its source) or the plan is
refused. A base is never counted at 0 (dispatcher's audit 124 on #1874: a free base makes a plan of many retries look cheap) and no
price is invented here.
"""

from dataclasses import dataclass

from crafting_system_poe2.actions import (
    Action,
    Alchemy,
    Annulment,
    ApplyEssence,
    Augmentation,
    Chaos,
    Exalted,
    OrbTier,
    Regal,
    ReplaceWithEssence,
    Transmutation,
)
from crafting_system_poe2.actions.essence import REPLACING
from crafting_system_poe2.data import GameData
from crafting_system_poe2.prices.price_file import PriceFile, is_price

NO_BASE_PRICE_ISSUE = "#1876"
NOT_BY_DEFAULT_ISSUE = "#1936"


@dataclass(frozen=True, slots=True)
class Offer:
    """An action the plan may use and its price in Exalted Orbs."""

    action: Action
    price: float


@dataclass(frozen=True, slots=True)
class Unpriced:
    """An action left out because the price file has no price for it."""

    name: str
    reason: str


@dataclass(frozen=True, slots=True)
class Offers:
    offered: tuple[Offer, ...]
    unpriced: tuple[Unpriced, ...]
    not_offered: tuple[Unpriced, ...] = ()  # priced, but left out unless the caller asks (the Perfect and Corrupted essences, #1936)


def offers_for(data: GameData, base_id: str, prices: PriceFile, *, replacing_essences: bool = False) -> Offers:
    """The actions a plan on `base_id` may use at `prices`, in a fixed order: orbs by tier, then essences by name. A Perfect or
    Corrupted essence only with `replacing_essences` (see the module docstring)."""
    orbs: list[Action] = [orb(tier) for orb in (Transmutation, Augmentation, Regal, Exalted, Chaos) for tier in OrbTier]
    orbs += [Alchemy(), Annulment()]
    actions: list[tuple[Action, str]] = [(orb, orb.name) for orb in orbs]
    essences = sorted(
        (essence.name, essence_id) for essence_id, essence in data.essences.items() if data.essence_mods(essence_id, base_id)
    )
    actions += [(_essence_action(data, essence_id), name) for name, essence_id in essences]
    offered, unpriced, not_offered = [], [], []
    for action, name in actions:
        entry = prices.prices.get(name)
        if entry is None:
            unpriced.append(Unpriced(name, _why_unpriced(prices, name)))
        elif isinstance(action, ReplaceWithEssence) and not replacing_essences:
            not_offered.append(Unpriced(name, f"{name} replaces a mod on a rare and is offered only when asked ({NOT_BY_DEFAULT_ISSUE})"))
        else:
            offered.append(Offer(action, entry.exalted))
    return Offers(tuple(offered), tuple(unpriced), tuple(not_offered))


def _essence_action(data: GameData, essence_id: str) -> Action:
    """A Perfect or Corrupted essence replaces a mod on a rare (`ReplaceWithEssence`, #1920), a lower one makes a magic item rare."""
    return ReplaceWithEssence(essence_id) if data.essences[essence_id].tier.lower() in REPLACING else ApplyEssence(essence_id)


def action_name(data: GameData, action: Action) -> str:
    """What a plan calls an action: an essence by its English name, an orb by its own name."""
    if isinstance(action, ApplyEssence | ReplaceWithEssence):
        return data.essences[action.essence_id].name
    return action.name


@dataclass(frozen=True, slots=True)
class StatedPrice:
    """A price the caller states for the start base when the price file has none: Exalted Orbs and where the figure comes from."""

    exalted: float
    source: str

    def __post_init__(self) -> None:
        if not is_price(self.exalted):
            raise ValueError(f"a stated base price must be a number above zero, not {self.exalted!r}")
        if not self.source.strip():
            raise ValueError("a stated base price names its source")


class NoStartPrice(ValueError):
    """The price file has no price for the start base and the caller stated none; the message says so."""


def start_price(data: GameData, base_id: str, prices: PriceFile, stated: StatedPrice | None = None) -> tuple[float, str | None]:
    """The price of a normal `base_id`, and the words of its source when the caller stated it. The price file's price wins; without
    one, the stated price; without both, `NoStartPrice`."""
    name = data.base_items[base_id].name
    entry = prices.prices.get(name)
    if entry is not None:
        return entry.exalted, None
    if stated is not None:
        return stated.exalted, f"{_why_unpriced(prices, name)}; stated by the caller: {stated.source} ({NO_BASE_PRICE_ISSUE})"
    raise NoStartPrice(
        f"{_why_unpriced(prices, name)}, and no price was stated for it (`base_price`); a plan never counts the base at 0, since "
        f"every retry buys a new one ({NO_BASE_PRICE_ISSUE})"
    )


def _why_unpriced(prices: PriceFile, name: str) -> str:
    absent = prices.absent.get(name)
    if absent is not None:
        return f"{name} has no price in the price file ({absent.reason})"
    return f"{name} is not in the price file of {prices.league}, {prices.fetched_at:%Y-%m-%d}"
