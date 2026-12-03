"""Normal base prices from recorded trade-site searches (#1876): the listings of one search become one `BasePrice`.

A PoE2 plan starts from a bought normal base and buys a new one on every retry, so the base must be priced. Its one source is the
trade site (`pathofexile.com/trade2`): poe.ninja's PoE2 overviews list no bases and poe2scout lists currency and uniques only
(checked 2026-12-03). This package has no trade client yet (#1892): a search is recorded (by hand, or later by that client) in the
form read here, and `python -m crafting_system_poe2.prices build ... --trade-bases FILE` puts its prices in the price file.

The recorded form, one file per league:

    {"source": "pathofexile.com/trade2", "league": "<league>",
     "searches": [{"name": "<base name>", "item_level": 82, "searched_at": "<ISO time with zone>", "query": {...},
                   "total": <listings the search found>,
                   "listings": [{"amount": 3, "currency": "exalted", "item_level": 82, "rarity": "normal", ...}, ...]}]}

`listings` are the cheapest the search returned, in its order (sorted by price), with no seller named. The query asks for instant
buyout (status `securable`, OR-7), a normal item, and the item level exactly the plan's (a base of another item level rolls from
another pool).

The rule (PoE1's OR-8, kept for PoE2): while the search found at least `MARKET_LISTINGS` listings and at least `MARKET_USABLE` of
those read are usable, the price is the mean of the cheapest `CHEAPEST` usable ones; with fewer it is the mean of the usable ones
there are, marked thin. OR-8's "last price read while the market had enough" needs a history of reads, which nothing keeps yet
(#1892). A listing is usable when it is a normal item of the searched item level, priced in Exalted, Divine or Chaos Orbs, which the
price file's rates turn into Exalted Orbs. An "Exceptional" listing (type line "Exceptional Tasalian Greaves") is the same base
type, found by the same search on `type`, with more quality or sockets than a dropped one; it holds the same mods and is a base a
player buys as readily, so it counts. A search with no usable listing gives no price: the base stays unpriced and the planner
refuses or takes a stated price, never 0.
"""

import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .price_file import BasePrice, PriceFile, is_price

TRADE_SOURCE = "pathofexile.com/trade2"
CHEAPEST = 5
MARKET_LISTINGS = 10
MARKET_USABLE = 3
_KNOWN_CURRENCIES = ("exalted", "divine", "chaos")


@dataclass(frozen=True)
class TradeSearch:
    """One recorded search for a normal base of one item level."""

    name: str
    item_level: int
    searched_at: datetime
    total: int  # listings the search found
    listings: tuple[Mapping[str, Any], ...]  # the cheapest it returned, in its order


def base_price_of(search: TradeSearch, rates: PriceFile, source: str = TRADE_SOURCE) -> BasePrice | None:
    """The price of the search's base by the rule of the module docstring, or None when no listing is usable."""
    usable = sorted(
        exalted for listing in search.listings if (exalted := _usable(listing, search, rates)) is not None
    )
    if not usable:
        return None
    market = search.total >= MARKET_LISTINGS and len(usable) >= MARKET_USABLE
    counted = usable[:CHEAPEST] if market else usable
    return BasePrice(
        name=search.name,
        item_level=search.item_level,
        exalted=round(sum(counted) / len(counted), 6),
        source=source,
        observed_at=search.searched_at,
        counted=len(counted),
        listed=search.total,
        thin=not market,
    )


def _usable(listing: Mapping[str, Any], search: TradeSearch, rates: PriceFile) -> float | None:
    if listing.get("rarity") != "normal" or listing.get("item_level") != search.item_level:
        return None
    amount, currency = listing.get("amount"), listing.get("currency")
    if not is_price(amount) or currency not in _KNOWN_CURRENCIES:
        return None
    per = {"exalted": 1.0, "divine": rates.exalted_per_divine, "chaos": rates.exalted_per_chaos}[currency]
    exalted = float(amount) * per
    return exalted if is_price(exalted) else None  # an amount too large to count is not a price


def load_trade_searches(path: Path, league: str) -> tuple[str, tuple[TradeSearch, ...]]:
    """The source and searches of a recorded file; a bad file, or one of another league than `league`, is a `ValueError`."""
    try:
        document = json.loads(path.read_text(encoding="utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError(f"{path}: not a JSON text file: {error}") from error
    return trade_searches_from_document(document, league, str(path))


def trade_searches_from_document(document: object, league: str, where: str) -> tuple[str, tuple[TradeSearch, ...]]:
    if not isinstance(document, dict):
        raise ValueError(f"{where}: must be a JSON object")
    source = document.get("source")
    if not isinstance(source, str) or not source.strip():
        raise ValueError(f"{where}: source must be a non-empty string")
    if document.get("league") != league:
        raise ValueError(f"{where}: league {document.get('league')!r} is not the price file's {league!r}: one file, one league")
    raw_searches = document.get("searches")
    if not isinstance(raw_searches, list):
        raise ValueError(f"{where}: searches must be a list")
    searches = tuple(_search(raw, f"{where}: search {index}") for index, raw in enumerate(raw_searches))
    keys = [(search.name, search.item_level) for search in searches]
    twice = sorted({key for key in keys if keys.count(key) > 1})
    if twice:
        raise ValueError(f"{where}: {twice[0][0]} of item level {twice[0][1]} is searched twice")
    return source, searches


def _search(raw: object, where: str) -> TradeSearch:
    if not isinstance(raw, dict):
        raise ValueError(f"{where} must be an object")
    name, item_level, total, listings = raw.get("name"), raw.get("item_level"), raw.get("total"), raw.get("listings")
    if not isinstance(name, str) or not name.strip():
        raise ValueError(f"{where}: name must be a non-empty string")
    if not _is_count(item_level) or item_level < 1:
        raise ValueError(f"{where} ({name}): item_level must be a whole number from 1")
    if not _is_count(total):
        raise ValueError(f"{where} ({name}): total must be a whole number, zero or more")
    if not isinstance(listings, list) or not all(isinstance(listing, dict) for listing in listings):
        raise ValueError(f"{where} ({name}): listings must be a list of objects")
    if len(listings) > total:
        raise ValueError(f"{where} ({name}): {len(listings)} listings read but the search found {total}")
    searched_at = raw.get("searched_at")
    try:
        if not isinstance(searched_at, str):
            raise ValueError
        stamp = datetime.fromisoformat(searched_at)
        if stamp.tzinfo is None:
            raise ValueError
    except ValueError:
        raise ValueError(f"{where} ({name}): searched_at must be an ISO timestamp with a time zone") from None
    return TradeSearch(name, item_level, stamp.astimezone(UTC).replace(microsecond=0), total, tuple(listings))


def _is_count(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def unpriced_searches(price_file: PriceFile, source: str, searches: tuple[TradeSearch, ...]) -> list[str]:
    """The searches with no usable listing, in words, for the command line to name."""
    return [
        f"{search.name}, item level {search.item_level}: no usable listing of {search.total} found"
        for search in searches
        if base_price_of(search, price_file, source) is None
    ]


def with_trade_bases(price_file: PriceFile, source: str, searches: tuple[TradeSearch, ...]) -> PriceFile:
    """The price file with the bases the searches price; a search with no usable listing adds nothing (`unpriced_searches`)."""
    bases = dict(price_file.bases)
    for search in searches:
        price = base_price_of(search, price_file, source)
        if price is not None:
            bases[(price.name, price.item_level)] = price
    return PriceFile(
        price_file.league, price_file.fetched_at, price_file.exalted_per_divine, price_file.exalted_per_chaos,
        dict(price_file.prices), dict(price_file.absent), bases,
    )  # fmt: skip
