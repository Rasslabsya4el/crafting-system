"""Normal base prices from the trade site (#1876, #1892): one search per base, its cheapest listings turned into one `BasePrice`.

A PoE2 plan starts from a bought normal base and buys a new one on every retry, so the base must be priced. Its one source is the
trade site (`pathofexile.com/trade2`): poe.ninja's PoE2 overviews list no bases and poe2scout lists currency and uniques only
(checked 2026-12-03). `search_bases` sends the searches through `trade2.Trade2Client` (#1892) for the bases plans start from
(`START_BASES`, the data file `start_bases.json`: each reference target's base and item level, pinned by a test) and returns
them in the recorded form below; `python -m crafting_system_poe2.prices fetch` does this with no hand step, and `build ...
--trade-bases FILE` reads a file of that form saved earlier.

The recorded form, one file per league:

    {"source": "pathofexile.com/trade2", "league": "<league>",
     "searches": [{"name": "<base name>", "item_level": 82, "searched_at": "<ISO time with zone>", "query": {...},
                   "total": <listings the search found>,
                   "listings": [{"amount": 3, "currency": "exalted", "item_level": 82, "rarity": "normal", ...}, ...]}]}

`listings` are the cheapest the search returned, in its order (sorted by price), with no seller named. The query (`base_query`)
asks for instant buyout (status `securable`, OR-7), a normal item, and the item level exactly the plan's (a base of another item
level rolls from another pool), sorted by price. `searched_at` is the trade site's own time (the HTTP `Date` of the search's
answer): nothing here reads the local clock. A recorded search no older than `max_age` with the same query is reused instead of
sent again (the cache: `fetch --trade-cache FILE`).

The rule (PoE1's OR-8, kept for PoE2): while the search found at least `MARKET_LISTINGS` listings and at least `MARKET_USABLE` of
those read are usable, the price is the mean of the cheapest `CHEAPEST` usable ones. With fewer, it is the price last read while
the market had enough, in this league, when an earlier price file (`fetch|build --previous FILE`) holds one: kept with its own
date and marked old (also when none of the listings read is usable: they are still fewer than enough); else the mean of the
usable ones there are, marked thin. A listing is usable when it is a normal item of the searched item level, priced in Exalted,
Divine or Chaos Orbs, which the price file's rates turn into Exalted Orbs. A search that found no listing at all, or found some
with none usable and no earlier price, gives no price (OR-8: no listing falls to OR-7, and bases have no poe.ninja line): the base
stays unpriced and the planner refuses or takes a stated price, never 0. The earlier prices are kept per league between runs
(`kept_prices.py`, #1898), and `fetch` reads them with no hand step.

An "Exceptional" listing (type line "Exceptional Tasalian Greaves", #1895) counts as the base. The claim and its source: poe2db,
"Exceptional Item" (https://poe2db.tw/Exceptional_Item, read 2026-12-03): "Exceptional Items have Quality over maximum or an
additional Augment Socket", and "High Tier Rare Items found have a chance to instead drop as an Exceptional Normal Item"; the trade
site's own answer gives such an item the `baseType` "Tasalian Greaves", the same base type as a plain one. A mod's pool and tiers
are drawn from the base type's tags and the item level (`items.pool`), and neither quality nor a socket is one of them, so an
Exceptional base rolls the same mods as the plain base, with a better socket or quality on top: a player buys it as readily, at
no loss. Neither source states the mod pool in words, so the claim stands as `assumed` on the in-game list #1848. On the search of
2026-12-03 (`tests_poe2/fixtures/prices/trade-bases-2026-12-03.json`) four of the ten cheapest are Exceptional, the cheapest
(3 ex) among them: with them the price is 7.4 ex, without them it would be 8.8 ex.
"""

import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from .price_file import BasePrice, PriceFile, is_price
from .trade2 import MAX_FETCH_IDS, Trade2Client, TradeError

TRADE_SOURCE = "pathofexile.com/trade2"
CHEAPEST = 5
MARKET_LISTINGS = 10
MARKET_USABLE = 3
_KNOWN_CURRENCIES = ("exalted", "divine", "chaos")
READ = 10  # listings read per search: one fetch call, twice CHEAPEST
MAX_AGE = timedelta(hours=1)  # a recorded search younger than this is reused instead of sent again
_START_BASES_FILE = Path(__file__).with_name("start_bases.json")


def _start_bases() -> tuple[tuple[str, int], ...]:
    document = json.loads(_START_BASES_FILE.read_text(encoding="utf-8"))
    return tuple((entry["name"], entry["item_level"]) for entry in document["bases"])


START_BASES = _start_bases()  # (name, item level) of every base a plan starts from


@dataclass(frozen=True)
class TradeSearch:
    """One recorded search for a normal base of one item level."""

    name: str
    item_level: int
    searched_at: datetime
    total: int  # listings the search found
    listings: tuple[Mapping[str, Any], ...]  # the cheapest it returned, in its order
    query: Mapping[str, Any] | None = None  # the query sent, when recorded


def base_price_of(
    search: TradeSearch, rates: PriceFile, source: str = TRADE_SOURCE, previous: BasePrice | None = None
) -> BasePrice | None:
    """The price of the search's base by the rule of the module docstring, or None when no listing is usable. `previous` is the
    same base's price in an earlier price file of the league (the caller checks the league)."""
    usable = sorted(
        exalted for listing in search.listings if (exalted := _usable(listing, search, rates)) is not None
    )
    market = search.total >= MARKET_LISTINGS and len(usable) >= MARKET_USABLE
    if not market and search.total > 0 and previous is not None and not previous.thin:
        return replace(previous, old=True)  # OR-8: the price last read while the market had enough, with its own date
    if not usable:
        return None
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
    query = raw.get("query")
    if query is not None and not isinstance(query, dict):
        raise ValueError(f"{where} ({name}): query must be an object")
    return TradeSearch(name, item_level, stamp.astimezone(UTC).replace(microsecond=0), total, tuple(listings), query)


def _is_count(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def unpriced_searches(
    price_file: PriceFile, source: str, searches: tuple[TradeSearch, ...], previous: PriceFile | None = None
) -> list[str]:
    """The searches that price nothing (with `previous`'s prices as in `with_trade_bases`), in words, for the command line."""
    earlier = previous.bases if previous is not None else {}
    return [
        f"{search.name}, item level {search.item_level}: no usable listing of {search.total} found"
        for search in searches
        if base_price_of(search, price_file, source, earlier.get((search.name, search.item_level))) is None
    ]


def with_trade_bases(
    price_file: PriceFile, source: str, searches: tuple[TradeSearch, ...], previous: PriceFile | None = None
) -> PriceFile:
    """The price file with the bases the searches price; a search with no usable listing adds nothing (`unpriced_searches`).
    `previous` is an earlier price file of the same league, whose prices read while the market had enough stand in for a thin
    search (OR-8); one of another league is a `ValueError`."""
    if previous is not None and previous.league != price_file.league:
        raise ValueError(f"the previous price file is of {previous.league!r}, not {price_file.league!r}: one league's prices only")
    bases = dict(price_file.bases)
    for search in searches:
        earlier = previous.bases.get((search.name, search.item_level)) if previous is not None else None
        price = base_price_of(search, price_file, source, earlier)
        if price is not None:
            bases[(price.name, price.item_level)] = price
    return PriceFile(
        price_file.league, price_file.fetched_at, price_file.exalted_per_divine, price_file.exalted_per_chaos,
        dict(price_file.prices), dict(price_file.absent), bases,
    )  # fmt: skip


# --- the searches on the trade site (#1892) -----------------------------------------------------


def base_query(name: str, item_level: int) -> dict[str, Any]:
    """The trade query for a normal `name` of exactly `item_level`, instant buyout only (OR-7), cheapest first."""
    return {
        "query": {
            "status": {"option": "securable"},
            "type": name,
            "filters": {
                "type_filters": {"filters": {"rarity": {"option": "normal"}}},
                "misc_filters": {"filters": {"ilvl": {"min": item_level, "max": item_level}}},
            },
        },
        "sort": {"price": "asc"},
    }


def listing_of(result: object) -> dict[str, Any]:
    """One fetched result in the recorded form: its price, item level, rarity, type line and listing time; no seller, no stash.

    A field the answer lacks is left out (or None), so the listing is simply not usable; the shape of the answer is not trusted."""
    listing = result.get("listing") if isinstance(result, dict) else None
    item = result.get("item") if isinstance(result, dict) else None
    price = listing.get("price") if isinstance(listing, dict) else None
    price = price if isinstance(price, dict) else {}
    item = item if isinstance(item, dict) else {}
    rarity = item.get("rarity")
    return {
        "amount": price.get("amount"),
        "currency": price.get("currency"),
        "type": price.get("type"),
        "item_level": item.get("ilvl"),
        "rarity": rarity.lower() if isinstance(rarity, str) else None,
        "type_line": item.get("typeLine"),
        "indexed": listing.get("indexed") if isinstance(listing, dict) else None,
    }


def search_base(client: Trade2Client, league: str, name: str, item_level: int, read: int = READ) -> dict[str, Any]:
    """One search on the trade site and a fetch of its cheapest `read` listings, in the recorded form."""
    if not 1 <= read <= 2 * MAX_FETCH_IDS:
        raise ValueError(f"read takes 1 to {2 * MAX_FETCH_IDS} listings, got {read}")
    query = base_query(name, item_level)
    answer = client.search(league, query)
    searched_at = client.last_date
    search_id, total, ids = answer.get("id"), answer.get("total"), answer.get("result")
    if not isinstance(search_id, str) or not _is_count(total) or not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
        raise TradeError(f"search of {name}, item level {item_level}: the answer has no id, total and result list")
    if searched_at is None:
        raise TradeError(f"search of {name}, item level {item_level}: the answer carried no Date header to stamp it with")
    listings: list[dict[str, Any]] = []
    wanted = ids[: min(read, total)]
    for start in range(0, len(wanted), MAX_FETCH_IDS):
        fetched = client.fetch(wanted[start : start + MAX_FETCH_IDS], search_id).get("result")
        if not isinstance(fetched, list):
            raise TradeError(f"fetch of {name}, item level {item_level}: the answer has no result list")
        listings += [listing_of(result) for result in fetched if result is not None]  # a sold item comes back as null
    return {
        "name": name,
        "item_level": item_level,
        "searched_at": searched_at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "query": query,
        "total": max(total, len(listings)),
        "listings": listings,
    }


def search_bases(
    client: Trade2Client, league: str, bases: Iterable[tuple[str, int]], *, cached: tuple[TradeSearch, ...] = (),
    now: datetime | None = None, max_age: timedelta = MAX_AGE, read: int = READ,
) -> dict[str, Any]:  # fmt: skip
    """The recorded document of one search per base (each once, in order). A `cached` search of the same base and query, read no
    longer than `max_age` before `now` (the caller's time from the server, e.g. poe.ninja's answer), is reused, not sent."""
    searches: list[dict[str, Any]] = []
    seen: set[tuple[str, int]] = set()
    for name, item_level in bases:
        if (name, item_level) in seen:
            continue
        seen.add((name, item_level))
        hit = next(
            (s for s in cached if (s.name, s.item_level) == (name, item_level) and s.query == base_query(name, item_level)
             and now is not None and timedelta(0) <= now - s.searched_at <= max_age),
            None,
        )  # fmt: skip
        searches.append(search_to_json(hit) if hit is not None else search_base(client, league, name, item_level, read))
    return {"source": TRADE_SOURCE, "league": league, "searches": searches}


def search_to_json(search: TradeSearch) -> dict[str, Any]:
    """A search back in the recorded form."""
    return {
        "name": search.name,
        "item_level": search.item_level,
        "searched_at": search.searched_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "query": dict(search.query) if search.query is not None else None,
        "total": search.total,
        "listings": [dict(listing) for listing in search.listings],
    }
