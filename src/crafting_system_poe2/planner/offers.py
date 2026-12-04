"""The actions a PoE2 plan may use on a target's base, each with its price from the price file, and the start's price.

Offered: the Orb of Transmutation and the Orb of Augmentation in their three tiers (#1863), the Regal, Exalted and Chaos Orbs in
their three tiers, the Orb of Alchemy and the Orb of Annulment (#1891), the Fracturing Orb (#2034, one offer at its price, only
when the caller asks, `fracturing`: offered, it grows the search 4 to 6 times on the reference boots with no change of plan, and
reference craft 1 then stops at its time net, #2042), and every essence of the data that names a mod on the base's
item class (`GameData.essence_mods`), a Lesser, normal or Greater one as `ApplyEssence`, a Perfect or Corrupted one as
`ReplaceWithEssence` (#1920), the latter only when the caller asks (`replacing_essences`): offered, they keep the crafted mark in
the rare key and grow the search 3 to 4 times on the reference boots (#1936), so they are off by default until that is settled. An
essence that names no mod on the class can act on no item of the base and is not listed. With a Perfect or Corrupted essence come
its two uses with a Crystallisation omen (`ReplaceWithEssence.omen`, #1934), offered when the essence is and both the essence and
the omen are priced, at the sum of the two prices (the omen is used up with the essence); an omen with no price stands once in
`unpriced`, and, not asked, once in `not_offered`. The side omens of the rare orbs (#2015, `actions/rare.py`): each Exalted Orb
with the Sinistral, Dextral and Greater Exaltation omens and with Greater and one side omen together (`omen.related_ones_stack`),
each Chaos Orb with the Sinistral and Dextral Erasure omens, the Orb of Annulment with the Sinistral and Dextral Annulment omens, each
offered when the orb and every omen it names are priced, at the sum of the prices (an omen is used up by the orb,
`omen.consumed_by_next_match`), with the words of each price that is not a market price; they follow the other offers. An omen with
no price stands once in `unpriced` and no offer names it. Desecration (#2025, `actions/desecration.py`), after those: each bone of
the base's kind (Gnawed, Preserved, Ancient) alone and with Omen of Sinistral or Dextral Necromancy, at the sum of the prices; when
one is offered, the reveal at the Well of Souls (free, `desecration.reveal_costs_nothing`, given `choice.FREE_SHARE` of the
cheapest offer, as the solver needs a cost above zero), the reveal with Omen of Abyssal Echoes at the omen's price, and the Orb of
Annulment with Omen of Light at the sum of the two; a bone or omen with no price stands once in `unpriced`. Desecration is offered
by default (#2047): it grows the search 5 to 7 times on the excerpt's boots, which the price bound of the entry (`bound.py`) takes
back (speed_82 with it: 14,127 states, 13 s, against 59,076 and 531 s without the bound); a caller that turns it off
(`desecration=False`) finds each of its priced offers in `not_asked`, and its goods with no price are not listed. An action is priced by
its name in the price file (`Transmutation(OrbTier.PERFECT).name` is "Perfect Orb of Transmutation", an essence by its English
name); one with no price there is not offered and stands in `unpriced` with the price file's reason, never at zero (ADR-0007).
A price that is not a market price is offered at its figure and marked (OR-8, #1947): a thin line (`PriceEntry.thin`, fewer trades
than a market), an old one (`PriceEntry.old`, the league's last market price), or one never judged (a file written before #1842)
carries `PriceEntry.words` in `Offer.marked` (in `Unpriced.marked` for a priced good offered only when asked), and the plan's line
that names it says it.

The start is a bought normal base, and every retry buys a new one at that price (`start_price`, the one place that says where it
comes from): the price file's normal base of the target's item level, read on the trade site (`PriceFile.bases`, #1876; `python -m
crafting_system_poe2.prices fetch` reads the start bases and each `--base NAME@ILVL`, #1892), with its source and date; else a line of
the price file by the base's English name; else a price the caller states (`StatedPrice`, a figure and its source); else the plan is
refused (`NoStartPrice`). A base is never counted at 0 (dispatcher's audit 124 on #1874: a free base makes a plan of many retries look
cheap) and no price is invented here.
"""

from dataclasses import dataclass

from crafting_system_poe2.actions import (
    Action,
    Alchemy,
    AnnulDesecrated,
    Annulment,
    ApplyEssence,
    Augmentation,
    Chaos,
    Desecrate,
    Exalted,
    Fracture,
    OrbTier,
    Regal,
    ReplaceWithEssence,
    Reveal,
    Transmutation,
)
from crafting_system_poe2.actions.desecration import ECHOES_OMEN, LIGHT, OMEN_SIDES, bones_for
from crafting_system_poe2.actions.essence import CRYSTALLISATION, REPLACING
from crafting_system_poe2.actions.rare import ANNULMENT_OMENS, ERASURE, EXALTATION, GREATER_EXALTATION
from crafting_system_poe2.items import Side
from crafting_system_poe2.data import GameData
from crafting_system_poe2.prices.price_file import PriceEntry, PriceFile, base_price, is_price

from .choice import FREE_SHARE

NO_BASE_PRICE_ISSUE = "#1876"
NOT_BY_DEFAULT_ISSUE = "#1936"
DESECRATION_ISSUE = "#2047"
# The reveal's price words, as a player reads them (OR-8: a figure that is no market price is said; #2067). The reveal costs nothing
# (`desecration.reveal_costs_nothing`), but the solver needs a cost above zero: the offer's figure is a token, `choice.FREE_SHARE` of
# the cheapest offer, and the plan's mean carries it. That is the code's note, not the player's: he pays nothing at the Well of Souls.
FREE_WORDS = "free at the Well of Souls"
FRACTURING_ISSUE = "#2042"


@dataclass(frozen=True, slots=True)
class Offer:
    """An action the plan may use and its price in Exalted Orbs; `marked`, the price's words when it is not a market price."""

    action: Action
    price: float
    marked: str | None = None  # `price_words`: a thin, an old or an unjudged price in words (OR-8); None for a market price


@dataclass(frozen=True, slots=True)
class Unpriced:
    """An action left out: because the price file has no price for it (`Offers.unpriced`), or, priced, because it is offered only
    when asked (`Offers.not_offered`); `marked`, then, its price's words when it is not a market price (`price_words`)."""

    name: str
    reason: str
    marked: str | None = None
    issue: str | None = None  # in `Offers.not_offered`: the issue that says why it is offered only when asked


@dataclass(frozen=True, slots=True)
class Offers:
    offered: tuple[Offer, ...]
    unpriced: tuple[Unpriced, ...]
    not_offered: tuple[Unpriced, ...] = ()  # priced, but left out unless the caller asks (the Perfect and Corrupted essences, #1936)
    not_asked: tuple[Unpriced, ...] = ()  # desecration's priced offers when the caller turned it off (#2047)


def offers_for(
    data: GameData,
    base_id: str,
    prices: PriceFile,
    *,
    replacing_essences: bool = False,
    fracturing: bool = False,
    desecration: bool = True,
) -> Offers:
    """The actions a plan on `base_id` may use at `prices`, in a fixed order: orbs by tier, then essences by name. A Perfect or
    Corrupted essence only with `replacing_essences`, the Fracturing Orb only with `fracturing`, desecration unless `desecration` is False
    (see the module docstring)."""
    orbs: list[Action] = [orb(tier) for orb in (Transmutation, Augmentation, Regal, Exalted, Chaos) for tier in OrbTier]
    orbs += [Alchemy(), Annulment(), Fracture()]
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
            why = f"{name} replaces a mod on a rare and is offered only when asked ({NOT_BY_DEFAULT_ISSUE})"
            not_offered.append(Unpriced(name, why, price_words(entry, prices), NOT_BY_DEFAULT_ISSUE))
        elif isinstance(action, Fracture) and not fracturing:
            why = f"{name} grows the search 4 to 6 times and is offered only when asked ({FRACTURING_ISSUE})"
            not_offered.append(Unpriced(name, why, price_words(entry, prices), FRACTURING_ISSUE))
        else:
            offered.append(Offer(action, entry.exalted, price_words(entry, prices)))
            if isinstance(action, ReplaceWithEssence):
                offered += _with_omens(action, name, entry, prices)
    if any(isinstance(action, ReplaceWithEssence) for action, _ in actions):
        for rule in CRYSTALLISATION.values():
            omen = rule.value["item"]
            entry = prices.prices.get(omen)
            if entry is None:
                unpriced.append(Unpriced(omen, _why_unpriced(prices, omen)))
            elif not replacing_essences:
                why = f"{omen} acts with a Perfect or Corrupted essence ({rule.id}) and is offered only with one ({NOT_BY_DEFAULT_ISSUE})"
                not_offered.append(Unpriced(omen, why, price_words(entry, prices), NOT_BY_DEFAULT_ISSUE))
    side_offers, side_unpriced = _orb_omens(prices)
    bone_offers, bone_unpriced = _desecration(data, base_id, prices, offered + side_offers)
    not_asked = []
    if not desecration:
        why = f"desecration was turned off by the caller (`desecration=False`, {DESECRATION_ISSUE})"
        not_asked = [Unpriced(action_name(data, offer.action), why, offer.marked, DESECRATION_ISSUE) for offer in bone_offers]
        bone_offers, bone_unpriced = [], []
    return Offers(
        tuple(offered + side_offers + bone_offers), tuple(unpriced + side_unpriced + bone_unpriced), tuple(not_offered), tuple(not_asked)
    )


def _desecration(data: GameData, base_id: str, prices: PriceFile, paid: list[Offer]) -> tuple[list[Offer], list[Unpriced]]:
    """Desecration's offers (#2025, see the module docstring), after the others, and each of its goods with no price, once."""
    bones = bones_for(data, base_id)
    omens = tuple(OMEN_SIDES)
    actions: list[tuple[Action, tuple[str, ...]]] = [(Desecrate(bone), (bone,)) for bone in bones]
    actions += [(Desecrate(bone, omen), (bone, omen)) for bone in bones for omen in omens]
    offered = _priced(actions, prices)
    if offered:
        cheapest = min(offer.price for offer in paid + offered)
        offered.append(Offer(Reveal(), FREE_SHARE * cheapest, FREE_WORDS))
        offered += _priced([(Reveal(True), (ECHOES_OMEN.value["item"],)), (AnnulDesecrated(), (Annulment().name, LIGHT.value["item"]))], prices)
    names = [*bones, *omens, ECHOES_OMEN.value["item"], LIGHT.value["item"]]
    return offered, [Unpriced(name, _why_unpriced(prices, name)) for name in names if name not in prices.prices]


def _priced(actions: list[tuple[Action, tuple[str, ...]]], prices: PriceFile) -> list[Offer]:
    """Each action whose goods are all priced, at the sum of their prices, with the words of each price that is not a market price."""
    offered = []
    for action, goods in actions:
        entries = [(good, prices.prices.get(good)) for good in goods]
        if any(entry is None for _, entry in entries):
            continue
        marked = "; ".join(f"{good}: {said}" for good, said in ((good, price_words(entry, prices)) for good, entry in entries) if said)
        offered.append(Offer(action, sum(entry.exalted for _, entry in entries), marked or None))
    return offered


def _orb_omens(prices: PriceFile) -> tuple[list[Offer], list[Unpriced]]:
    """The rare orbs with their side omens (see the module docstring): the offers, and each omen with no price, once."""
    greater = GREATER_EXALTATION.value["item"]
    actions: list[tuple[Action, str, tuple[str, ...]]] = []
    for tier in OrbTier:
        orb = Exalted(tier).name
        actions += [(Exalted(tier, side), orb, (EXALTATION[side].value["item"],)) for side in Side]
        actions.append((Exalted(tier, None, True), orb, (greater,)))
        actions += [(Exalted(tier, side, True), orb, (greater, EXALTATION[side].value["item"])) for side in Side]
    actions += [(Chaos(tier, side), Chaos(tier).name, (ERASURE[side].value["item"],)) for tier in OrbTier for side in Side]
    actions += [(Annulment(side), Annulment().name, (ANNULMENT_OMENS[side].value["item"],)) for side in Side]
    offered = []
    for action, orb, omens in actions:
        entries = [(good, prices.prices.get(good)) for good in (orb, *omens)]
        if any(entry is None for _, entry in entries):
            continue
        words = [(good, price_words(entry, prices)) for good, entry in entries]
        marked = "; ".join(f"{good}: {said}" for good, said in words if said) or None
        offered.append(Offer(action, sum(entry.exalted for _, entry in entries), marked))
    omen_names = [greater] + [rule.value["item"] for rules in (EXALTATION, ERASURE, ANNULMENT_OMENS) for rule in rules.values()]
    unpriced = [Unpriced(omen, _why_unpriced(prices, omen)) for omen in omen_names if omen not in prices.prices]
    return offered, unpriced


def _with_omens(action: ReplaceWithEssence, name: str, entry: PriceEntry, prices: PriceFile) -> list[Offer]:
    """The essence of `action` with each priced Crystallisation omen (#1934), at the sum of the two prices, with the words of
    each price that is not a market price."""
    found = []
    for side, rule in CRYSTALLISATION.items():
        omen = prices.prices.get(rule.value["item"])
        if omen is None:
            continue
        words = [(name, price_words(entry, prices)), (rule.value["item"], price_words(omen, prices))]
        marked = "; ".join(f"{good}: {said}" for good, said in words if said) or None
        found.append(Offer(ReplaceWithEssence(action.essence_id, side), entry.exalted + omen.exalted, marked))
    return found


def _essence_action(data: GameData, essence_id: str) -> Action:
    """A Perfect or Corrupted essence replaces a mod on a rare (`ReplaceWithEssence`, #1920), a lower one makes a magic item rare."""
    return ReplaceWithEssence(essence_id) if data.essences[essence_id].tier.lower() in REPLACING else ApplyEssence(essence_id)


def price_words(entry: PriceEntry, prices: PriceFile) -> str | None:
    """`entry.words` when the price is not a market price (thin, old, or not judged: `thin` None), else None (OR-8, #1947)."""
    if entry.old or entry.thin is not False:
        return entry.words(prices)
    return None


def action_name(data: GameData, action: Action) -> str:
    """What a plan calls an action: an essence by its English name, an orb by its own name."""
    if isinstance(action, ReplaceWithEssence) and action.omen is not None:
        return f"{data.essences[action.essence_id].name} with {action.omen_name}"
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


def start_price(
    data: GameData, base_id: str, prices: PriceFile, stated: StatedPrice | None, item_level: int
) -> tuple[float, str | None]:
    """The price of a normal `base_id` of `item_level` in Exalted Orbs, and the words of where it comes from (for a line of the
    price file by name, `price_words`: None for a market price). In order: the price file's base of that item level
    (`price_file.base_price`, its `BasePrice.words`), the price file's line by the base's name, the stated price;
    without any, `NoStartPrice`, which says how a base is priced."""
    name = data.base_items[base_id].name
    bought = base_price(prices, name, item_level)
    if bought is not None:
        return bought.exalted, bought.words(prices.league)
    entry = prices.prices.get(name)
    if entry is not None:
        return entry.exalted, price_words(entry, prices)
    if stated is not None:
        return stated.exalted, f"{_why_unpriced(prices, name)}; stated by the caller: {stated.source} ({NO_BASE_PRICE_ISSUE})"
    raise NoStartPrice(
        f"{_why_unpriced(prices, name)}, and no price was stated for it (`base_price`); a plan never counts the base at 0, since "
        f"every retry buys a new one ({NO_BASE_PRICE_ISSUE}). A normal base of item level {item_level} is priced only from the trade "
        f"site: `python -m crafting_system_poe2.prices fetch --out FILE --base \"{name}@{item_level}\"` reads it into the price file (every fetch "
        f"reads the start bases, `trade_bases.START_BASES`), and `python -m crafting_system_poe2.prices build ... --trade-bases FILE` "
        f"records a search saved earlier (#1892)"
    )


def _why_unpriced(prices: PriceFile, name: str) -> str:
    absent = prices.absent.get(name)
    if absent is not None:
        return f"{name} has no price in the price file ({absent.reason})"
    return f"{name} is not in the price file of {prices.league}, {prices.fetched_at:%Y-%m-%d}"
