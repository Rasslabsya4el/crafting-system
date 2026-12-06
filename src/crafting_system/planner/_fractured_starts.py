"""The start bought already holding one of the wanted mods, fractured (ticket #354, #359; OR-7, OR-8, OR-44, OR-55).

A player who wants boots with Life and tier-1 Movement Speed may buy boots whose Movement Speed is already fractured and craft only the Life.
`fractured_mod_starts` offers that item as a start option, one per wanted mod: for each requirement the target's start item does not meet
yet, the item is the start item plus the mod the requirement takes, fractured. Nothing here plans: the choice is `_starts.plan_with_starts`.

* **Which mod.** Of the mods the requirement accepts (its tier window, `Requirement.tier_ok`, else its mods), those that can spawn on the base
  at its item level (`tier_table`, the required level) as a prefix or a suffix, not essence-only: the one of the lowest tier (the cheapest to
  buy) whose lowest roll meets the requirement, made at that roll; and where the requirement limits a roll that a lower tier's range reaches
  above its lowest roll, that tier too, made at the lowest roll that meets it (#2059 point 2, OR-3, OR-4; its key ends with the roll). A
  k-of-n member counts like a requirement; one mod at one roll is offered once.
* **Which item can hold it fractured.** The listing is a Rare (OR-43: a bought fractured item is a Rare with other mods; the plan opens it
  with a draw of those, `actions.listing.unopened_listing`, #656, as for R10's start). No option where the start item is given (OR-6), influenced, corrupted, or already holds a
  fractured mod (a Fracturing Orb refuses all of these, and the market has no such item), nor for a mod no Rare of the base can roll (a bench
  or essence-only mod), nor for one the trade site cannot be searched for: each is a refusal with its reason (`CANNOT_BE_FRACTURED`).
* **The buy spec and the price.** The option's target is the target with this start item, so its buy spec is `targets.buy_spec_of`'s: the
  base by its implicit where several bases share the name (#1749) and the fractured stat filter (#1716); its key is the price name. A mod
  made above its tier's lowest roll asks that roll: the fractured stat filter's minimum is it, and the key says it after the mod
  (`... fractured +(25-39) to maximum Life (rolled 30 or more)`), so the price is never the price of a lower-rolled listing. The price
  is `prices.planned_price` of that key under the run's price source: a row of the price file, or the trade path's stored reading. A row that
  someone stated (hand-set or a hand override, OR-44) is marked as stated on the option; a trade price keeps its OR-8 mark.
* **No price.** The option is still listed, with `price` None: the choice plans it only to say its break-even (`_starts`), never chooses it.
"""

import dataclasses

from crafting_system.data import GameData
from crafting_system.items import ExplicitMod, Item, ItemError, Rarity, tier_table
from crafting_system.items.words import mod_words_of
from crafting_system.prices import BuySpec, planned_price, price_marks
from crafting_system.prices.price_marks import provenance_of
from crafting_system.prices.provenance import HAND_SET, OVERRIDE
from crafting_system.targets import Requirement, StartBuyError, StartKind, Target, buy_spec_of, mod_buy_lines, plain_base_names

from ._start_options import StartContext, StartList, leaf_requirements
from ._start_types import CANNOT_BE_FRACTURED, SOURCE_FRACTURED_MOD, RefusedStart, StartCandidate

SIDES = ("prefix", "suffix")
OTHER_MODS_CLAIM = "fracturing_orb.bought_fractured_item_is_a_rare_with_other_mods"  # OR-43: the listing's other mods are drawn by an estimated law, marked approximate
STATED = "stated price"  # the head of the mark of a price someone set by hand (OR-44): never shown as a market's price


def _why_not_fractured(target: Target) -> str | None:
    """Why no item of this start can be bought with one more mod fractured, or None when it can."""
    item = target.start_item
    if target.start is not StartKind.BOUGHT:
        return "the start item is given, so nothing is bought"
    if item.influences:
        return "the start item is influenced, and no influenced item holds a fractured mod (a Fracturing Orb refuses one)"
    if item.corrupted:
        return "the start item is corrupted"
    if item.fractured_mods:
        return "the start item already holds a fractured mod, and an item holds one"
    return None


def _roll_for(data: GameData, mod_id: str, leaf: Requirement) -> tuple[int, ...] | None:
    """The lowest roll of `mod_id` that meets the leaf's roll limit, stat by stat; None when its range does not reach the limit."""
    stats = data.mods[mod_id].stats
    wanted = leaf.min_roll if leaf.min_roll is not None and len(leaf.min_roll) == len(stats) else (None,) * len(stats)
    roll = []
    for stat, limit in zip(stats, wanted):
        low, high = min(stat.min, stat.max), max(stat.min, stat.max)
        if limit is not None and limit > high:
            return None
        roll.append(low if limit is None else max(low, limit))
    return tuple(roll)


def _lowest_roll(data: GameData, mod_id: str) -> tuple[int, ...]:
    return tuple(min(stat.min, stat.max) for stat in data.mods[mod_id].stats)


def _with_fractured(data: GameData, target: Target, mod_id: str, roll: tuple[int, ...]) -> Item:
    item = target.start_item
    mods = (*item.mods, ExplicitMod(mod_id, roll, fractured=True))
    return item.changed(data, rarity=Rarity.RARE, mods=mods)


def _asking_roll(data: GameData, spec: BuySpec, mod_id: str, roll: tuple[int, ...]) -> BuySpec:
    """The buy spec asking the fractured mod at `roll` where that is above its tier's lowest roll: the stat filter's minimum is the roll and the
    key says it, so a listing rolled lower is neither found nor priced as this one. Unchanged at the lowest roll."""
    if roll == _lowest_roll(data, mod_id):
        return spec
    lines = mod_buy_lines(data.mods[mod_id], roll, fractured=True)  # one filter per line of the mod, each at the roll (#2228)
    mods = list(spec.mods)
    indexes = [at for at, each in enumerate(mods) if each.fractured]  # the item holds one fractured mod: these are its lines
    for index, (_, minimum) in zip(indexes, lines, strict=True):
        mods[index] = dataclasses.replace(mods[index], minimum=minimum)
    asked = ", ".join(map(str, roll))
    return dataclasses.replace(spec, name=f"{spec.name} (rolled {asked} or more)", mods=tuple(mods))


def _mods_for(data: GameData, target: Target, leaf: Requirement) -> tuple[list[tuple[str, tuple[int, ...]]], str]:
    """The mods a bought item holds fractured for `leaf`, each with its roll, the cheapest first, or none and why there is none.

    The first tier (lowest first) whose lowest roll meets the leaf, made at that roll; before it, where a lower tier's range reaches the leaf's
    roll limit above its lowest roll, that tier made at the lowest roll that meets it (#2059 point 2). Both are offered: the rolled one asks a
    roll the trade site filters on, which a price file may not hold, and the plain one keeps the key every price reading writes.
    """
    table = tier_table(data, target.base_id)
    accepted = leaf.tier_ok if leaf.tier_ok is not None else leaf.mod_ids
    rolled = [
        mod_id
        for mod_id in accepted
        if mod_id in table
        and data.mods[mod_id].generation_type in SIDES
        and not data.mods[mod_id].is_essence_only
        and data.mods[mod_id].required_level <= target.item_level
    ]
    if not rolled:
        return [], "no mod it accepts rolls on this base at this item level (a bench or essence mod is never bought fractured)"
    found: list[tuple[str, tuple[int, ...]]] = []
    for mod_id in sorted(rolled, key=lambda each: (-table[each], each)):  # the lowest tier first: the cheapest item to buy
        roll = _roll_for(data, mod_id, leaf)
        if roll is None:
            continue
        try:
            if not leaf.is_met_by(_with_fractured(data, target, mod_id, roll)):
                continue
        except ItemError:
            continue
        if roll == _lowest_roll(data, mod_id):
            found.append((mod_id, roll))
            break
        if not found:  # the cheapest rolled one only
            found.append((mod_id, roll))
    if found:
        return found, ""
    if leaf.min_roll is not None and any(limit is not None for limit in leaf.min_roll):
        return [], "no mod it accepts reaches its roll limit on this base at this item level"
    return [], "no mod it accepts meets it on a bought item"


def _stated_mark(context: StartContext, name: str) -> tuple[float | None, str | None, str]:
    """The price of `name` under the run's price source, its mark, and where it came from; (None, None, "") when it has none."""
    planned = planned_price(context.prices, name, context.price_source)
    if planned is None:
        return None, None, ""
    entry = planned.entry
    provenance = provenance_of(entry, context.prices)
    reasons = [mark.reason for mark in price_marks(entry, context.prices, 1.0)]
    if provenance is not None and provenance.kind in (HAND_SET, OVERRIDE):
        mark = "; ".join([f"{STATED} ({entry.source})", *reasons])  # OR-44: a stated number is said to be one
    else:
        mark = "; ".join([*([planned.mark] if planned.mark else []), *reasons]) or None
    return planned.chaos, mark, entry.source


def _label(data: GameData, key: str, tier: int) -> str:
    """The option as a player buys it: its price key with the base said in words (its implicit where bases share the name, #1749), the
    fractured mod's tier, and that the listing is a Rare with other mods (OR-43; the crafter on #354)."""
    return f"{plain_base_names(data, key)} (a Rare, its fractured mod tier {tier}, with other random mods; approximate: the plan counts the fractured mod alone)"  # words kept until V01's golden is re-recorded (#656 data PR); the plan draws them now


def fractured_mod_starts(context: StartContext) -> StartList:
    """The start options bought with one wanted mod fractured, one per requirement the start does not meet yet, priced or not, and the refusals."""
    data, target = context.data, context.target
    if target.start is not StartKind.BOUGHT:
        return StartList()
    if _why_not_fractured(target) is not None:  # the rules rule out the item itself: nothing to offer, and nothing a player would ask about
        return StartList()
    candidates: list[StartCandidate] = []
    refused: list[RefusedStart] = []
    seen: set[tuple[str, tuple[int, ...]]] = set()
    base_name = data.base_items[target.base_id].name
    for leaf in leaf_requirements(target):
        if leaf.is_met_by(target.start_item):
            continue
        choices, why = _mods_for(data, target, leaf)
        if not choices:
            shown = mod_words_of(data, min(leaf.tier_ok or leaf.mod_ids))
            refused.append(RefusedStart(f"fractured:{leaf.family or leaf.stat}", f"{base_name} bought with {shown} fractured", CANNOT_BE_FRACTURED, why))
            continue
        for mod_id, roll in choices:
            if (mod_id, roll) in seen:
                continue
            seen.add((mod_id, roll))
            key = f"fractured:{mod_id}" if roll == _lowest_roll(data, mod_id) else f"fractured:{mod_id}:{','.join(map(str, roll))}"
            item = _with_fractured(data, target, mod_id, roll)
            moved = dataclasses.replace(target, start_item=item)
            try:
                spec = _asking_roll(data, buy_spec_of(data, moved), mod_id, roll)
            except StartBuyError as error:
                words = f"{base_name} bought with {mod_words_of(data, mod_id)} fractured"
                refused.append(RefusedStart(key, words, CANNOT_BE_FRACTURED, str(error)))
                continue
            label = _label(data, spec.name, tier_table(data, target.base_id)[mod_id])
            chaos, mark, source = _stated_mark(context, spec.name)
            candidates.append(
                StartCandidate(
                    key=key, source=SOURCE_FRACTURED_MOD, label=label, item=item, price=chaos, price_name=spec.name,
                    price_source=source or "no price", price_mark=mark, claims=(OTHER_MODS_CLAIM,),
                )  # fmt: skip
            )
    return StartList(tuple(candidates), tuple(refused))
