"""The buy step of the route view: what the buy accepts and a link to the search on the official trade site.

The link is built from the buy spec with the query code of `prices` (`build_query`, `resolve_buy_mod`) and the
trade site's stat list; this module sends nothing. The owner opens the link in a browser: the page itself makes
no request (it has no script and no external file). A mod the stat list cannot resolve (no list at hand, or the
text is not on it) is left out of the query and named in `BuyStep.unresolved`, so the page says so.

The link finds the item the plan starts from and nothing it cannot start from (#1716, #1749, `link_query`): the plan's base (and its
own implicit where bases share the name), the item level floor, the influences it has and none it lacks, its fractured mod with that
mod's stat and no fractured mod where it has none. A start priced from a wider search (#937, OR-7) keeps that search as a second link,
the listings the price was read from (`BuyStep.priced_url`).
"""

import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from typing import Any
from urllib.parse import quote

from crafting_system.data import Mod
from crafting_system.prices import BuyMod, BuySpec, TradeSpecError
from crafting_system.prices.query_compare import category_words, searched_spec
from crafting_system.prices.trade_query import INFLUENCE_STAT_IDS, StatFilter, TradeQuery, build_query
from crafting_system.prices.trade_stats import TradeStats, named_mods, resolve_buy_mod

TRADE_SEARCH = "https://www.pathofexile.com/trade/search"
RANGE = re.compile(r"\(-?\d+(?:\.\d+)?--?\d+(?:\.\d+)?\)")
MARKUP_LABEL = re.compile(r"\[[^\]|]*\|([^\]]*)\]")
MARKUP = re.compile(r"\[([^\]|]*)\]")


@dataclass(frozen=True)
class BuyStep:
    """A buy spec as the page shows it: the filter in words, the search link and the mods the link cannot filter on."""

    name: str
    url: str
    accepts: tuple[str, ...]
    unresolved: tuple[str, ...]
    item: str = ""  # the item searched for in a player's words, for a step's title ("any ring, item level 75 or more, fractured ...")
    notes: tuple[str, ...] = ()  # what the player should know of the link beyond its filters (the item level the chances are for)
    priced_url: str = ""  # the stored search the start price was read with, when it is wider than the item (#937, OR-7); "" when none
    priced_item: str = ""  # that search's item in a player's words


def link_query(spec: BuySpec, filters: list[StatFilter]) -> TradeQuery:
    """The search of the route page's link: `build_query` of the spec, with what tells the plan's start item from the items it cannot
    start from (#1716): the item level floor only (a higher level opens more tiers, said in words, `level_note`), no fractured item where
    the spec has no fractured mod, and a NOT group of every influence the spec does not name (the pseudo stats the influence filter uses)."""
    query = build_query(replace(spec, item_level_max=None), filters)
    fractured = any(mod.fractured for mod in spec.mods)
    excluded = tuple(stat for name, stat in INFLUENCE_STAT_IDS.items() if name not in spec.influences)
    return replace(query, fractured=fractured, excluded=excluded)


def level_note(spec: BuySpec) -> str | None:
    """The words the link's item level floor needs when the plan's chances hold for a window of levels only; None when they hold up to the top."""
    if spec.item_level_min is None or spec.item_level_max is None:
        return None
    levels = str(spec.item_level_min) if spec.item_level_min == spec.item_level_max else f"{spec.item_level_min} to {spec.item_level_max}"
    return (
        f"the plan's chances are worked out for item level {levels}; an item of a higher level serves too, but it can roll higher tiers,"
        " so its chances differ from the plan's"
    )


def _url(league: str, body: Mapping[str, Any]) -> str:
    return f"{TRADE_SEARCH}/{quote(league, safe='')}?q={quote(json.dumps(body, separators=(',', ':')), safe='')}"


DEFENCE_WORDS = {  # a base's armour tag as a player names its defences: what tells bases of one name apart in words (R09, #1749)
    "str_armour": "Armour",
    "dex_armour": "Evasion",
    "int_armour": "Energy Shield",
    "str_dex_armour": "Armour and Evasion",
    "str_int_armour": "Armour and Energy Shield",
    "dex_int_armour": "Evasion and Energy Shield",
}


def defence_words(tags: Iterable[str]) -> str:
    """The defences of a base in a player's words ("Evasion and Energy Shield") from its tags; "" when it has no armour tag."""
    return next((DEFENCE_WORDS[tag] for tag in tags if tag in DEFENCE_WORDS), "")


def buy_step(
    spec: BuySpec,
    league: str,
    game_mods: Iterable[Mod],
    stats: TradeStats | None,
    searched: Mapping[str, Any] | None = None,
    defence: str = "",
) -> BuyStep:
    """The buy step for `spec`, the plan's start item: `stats` is the trade site's stat list, None when it is not at hand.

    `searched` is the stored search a start price was taken with when it is not the item `spec` names (a wider item, #937, OR-7): the
    link still finds `spec`'s item, at the stored search's rarity (the plan pays the Alchemy of a Normal base bought so, #1522), and the
    stored search is the second link, the listings the price came from, with that search in words (`prices.query_compare.searched_spec`).
    `defence` is the base's defences in words, said beside the base where bases of one name differ (R09's three Two-Toned Boots, #1749).
    """
    mods = tuple(game_mods)
    wider = searched_spec(spec, searched) if searched is not None else None
    if wider is not None:
        spec = replace(spec, rarity=wider.rarity)
    filters: list[StatFilter] = []
    unresolved: list[str] = []
    for mod in spec.mods:
        text = buy_mod_text(mod, mods)
        try:
            if stats is None:
                raise TradeSpecError("no stat list")
            found = resolve_buy_mod(mod, mods, stats)
            shown = shown_minimum(mod, mods)  # the trade site filters by the number the item shows, not the stat's (#1747: 260 for 2.6%)
            filters.append(replace(found, min=shown) if shown is not None and found.min is not None else found)
        except TradeSpecError:
            unresolved.append(text)
    floor = replace(spec, item_level_max=None)  # the link asks the floor (#1716); `level_note` says what a higher level changes
    if defence and floor.base_type:  # the words only: the trade site's `type` stays the base's name
        floor = replace(floor, base_type=f"{floor.base_type} ({defence})")
    note = level_note(spec)
    return BuyStep(
        spec.name,
        _url(league, link_query(spec, filters).body()),
        _accepts(floor, mods),
        tuple(unresolved),
        _item_words(floor, mods),
        notes=(note,) if note else (),
        priced_url=_url(league, dict(searched)) if searched is not None else "",
        priced_item=_item_words(wider, mods) if wider is not None else "",
    )


def _item_words(spec: BuySpec, mods: tuple[Mod, ...]) -> str:
    """The searched item as a step names it: its base (or "any <kind>"), rarity when not rare, item levels, influences and mods."""
    parts = [spec.base_type or (f"any {category_words(spec.category)}" if spec.category else "any item")]
    if spec.rarity == "nonunique":
        parts.append("any rarity but unique")
    elif spec.rarity != "rare":
        parts.append(spec.rarity)
    parts.extend(line for line in _accepts(spec, mods)[1:] if line.startswith("item level"))
    parts.extend(f"{name.capitalize()} influence" for name in spec.influences)
    if spec.corrupted:
        parts.append("corrupted")
    parts.extend(f"{'fractured ' if mod.fractured else 'implicit ' if mod.implicit else ''}{buy_mod_text(mod, mods)}" for mod in spec.mods)
    return ", ".join(parts)


def buy_mod_text(mod: BuyMod, game_mods: Iterable[Mod]) -> str:
    """The mod a buy spec asks for as the game words it, with `#` for the roll; a minimum is appended."""
    text = _named_text(mod.stat, named_mods(mod, game_mods)) or mod.stat
    text = RANGE.sub("#", MARKUP.sub(r"\1", MARKUP_LABEL.sub(r"\1", text))).replace("\n", " / ")
    if mod.minimum is not None:
        shown = shown_minimum(mod, game_mods)
        text += f" (at least {(shown if shown is not None else mod.minimum):g})"
    return text


def _plain_text(text: str) -> str:
    return RANGE.sub("#", MARKUP.sub(r"\1", MARKUP_LABEL.sub(r"\1", text))).replace("\n", " / ")


_ONE_RANGE = re.compile(r"\((-?\d+(?:\.\d+)?)-(-?\d+(?:\.\d+)?)\)")


def shown_minimum(mod: BuyMod, game_mods: Iterable[Mod]) -> float | None:
    """A buy mod's minimum as the item shows it: the stat's number scaled the way the mod's text scales it ("(2.6-3.2)%" for a stat of 260
    to 320 is 1/100); None when there is no minimum or no one-stat mod of the spec tells the scale."""
    if mod.minimum is None:
        return None
    said = _plain_text(mod.stat)
    for each in named_mods(mod, tuple(game_mods)):
        if len(each.stats) != 1 or not each.text:
            continue
        if mod.stat not in each.families and mod.stat != each.id and _plain_text(each.text) != said:  # only the mods the spec names
            continue
        ranges = _ONE_RANGE.findall(MARKUP.sub(r"\1", MARKUP_LABEL.sub(r"\1", each.text)))
        stat = each.stats[0]
        if not min(stat.min, stat.max) <= mod.minimum <= max(stat.min, stat.max):  # the tier the minimum is the roll of
            continue
        if len(ranges) != 1 or stat.min == stat.max:
            continue
        low, high = sorted(float(x) for x in ranges[0])
        k = (high - low) / (max(stat.min, stat.max) - min(stat.min, stat.max))
        if abs(k * min(stat.min, stat.max) - low) > 1e-9 * max(1.0, abs(low)) or k == 1:
            return None if k != 1 else mod.minimum
        return round(mod.minimum * k, 6)
    return None


def _named_text(name: str, mods: tuple[Mod, ...]) -> str | None:
    """The text of the family `name`, else of the mod id `name`; None when it is neither (an English stat text)."""
    for mod in mods:
        if name in mod.families and mod.text:
            return mod.text
    for mod in mods:
        if mod.id == name and mod.text:
            return mod.text
    return None


def _accepts(spec: BuySpec, mods: tuple[Mod, ...]) -> tuple[str, ...]:
    rarity = "Any rarity but unique" if spec.rarity == "nonunique" else spec.rarity.capitalize()
    if spec.base_type:
        lines = [f"{rarity} {spec.base_type}"]
    elif spec.category:
        lines = [f"{rarity}, any {category_words(spec.category)} base"]
    else:
        lines = [rarity]
    if spec.item_level_min is not None and spec.item_level_max is not None:
        lines.append(
            f"item level {spec.item_level_min}"
            if spec.item_level_min == spec.item_level_max
            else f"item level {spec.item_level_min} to {spec.item_level_max}"
        )
    elif spec.item_level_min is not None:
        lines.append(f"item level {spec.item_level_min} or more")
    elif spec.item_level_max is not None:
        lines.append(f"item level {spec.item_level_max} or less")
    if spec.influences:
        lines.extend(f"{name.capitalize()} influence" for name in spec.influences)
        lines.append("no other influence")
    else:
        lines.append("no influence")
    lines.append("corrupted" if spec.corrupted else "not corrupted")
    if spec.rarity != "normal" and not any(mod.fractured for mod in spec.mods):  # the link leaves fractured items out (`link_query`)
        lines.append("not fractured")
    for mod in spec.mods:
        text = buy_mod_text(mod, mods)
        lines.append(f"fractured: {text}" if mod.fractured else f"implicit: {text}" if mod.implicit else text)
    return tuple(lines)
