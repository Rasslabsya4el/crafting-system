"""Price a buy spec from the trade site's listings and store it beside the poe.ninja prices (#39).

The flow of `assess_buy_spec`: the stats list (cached for a week) maps the spec's mods to stat ids, the
query goes to the site (the answer is cached for a day by the hash of league and body), ten listings
are fetched, and each is turned into Chaos with the rates of the price file. A listing that cannot be
turned into Chaos or does not match the spec is dropped and counted, never guessed. The price is the
mean of the `k` cheapest of what is left (#133: the query asks for instant-buyout listings of any age,
so the cheapest listings are real prices).

The market rule (#355, `trade_market.py`): the answer is a price only when the site has at least
`min_listings` listings (default 10) and enough of the fetched ones can be priced; otherwise it is
`thin`, and a search with no listing is `none`. `price_buy_spec` is the same flow that raises
`NotEnoughListings` for those two states; the error carries the `TradeMarket` to record. A `thin` market
carries the mean of the cheapest `k` listings that could be priced (`thin_chaos`), which the price file keeps
beside the last deep reading of the name (OR-8, #718): a quoted market replaces that reading, a thin one never does.

Nothing here reads a clock: the caller passes `now`. The client's request budget is the only limit on
requests; a cache hit costs none.
"""

import json
import os
import statistics
import tempfile
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from ..data import Mod
from .day_scale import on_file_scale
from .price_file import (
    MAX_AGE_DAYS,
    DeepReading,
    MarketRecord,
    PriceEntry,
    PriceFile,
    load_price_file,
    write_price_file,
)
from .provenance import EXACT, TRADE, WIDER, Provenance
from .trade_http import MAX_FETCH_IDS, TradeClient, TradeError
from .trade_market import (
    DEFAULT_MIN_LISTINGS,
    MIN_USABLE,
    NONE,
    QUOTED,
    THIN,
    TRADE_SOURCE,
    age_in_days,
    classify,
)
from .trade_query import DEFAULT_INDEXED, BuySpec, build_query, query_hash
from .trade_stats import TradeStats, parse_trade_stats, resolve_buy_mod

DEFAULT_K = 5
MIN_LISTINGS = MIN_USABLE  # kept under its old name
FETCH_COUNT = MAX_FETCH_IDS  # the site's maximum for one fetch call
QUERY_TTL = timedelta(hours=24)
STATS_TTL = timedelta(days=7)
DEFAULT_MAX_REQUESTS = 8  # the stats list, the exact search and its fetch, and up to three wider searches when the exact item has no market (#1808)

# Trade currency id -> the name the price file uses. A plain table: a currency not listed here is
# dropped as "unknown currency".
CURRENCY_NAMES: Mapping[str, str] = {
    "chaos": "Chaos Orb",
    "divine": "Divine Orb",
    "exalted": "Exalted Orb",
    "mirror": "Mirror of Kalandra",
    "annul": "Orb of Annulment",
    "alch": "Orb of Alchemy",
    "vaal": "Vaal Orb",
    "regal": "Regal Orb",
    "chance": "Orb of Chance",
    "fusing": "Orb of Fusing",
    "jewellers": "Jeweller's Orb",
    "chrome": "Chromatic Orb",
    "scour": "Orb of Scouring",
    "alt": "Orb of Alteration",
    "aug": "Orb of Augmentation",
    "transmute": "Orb of Transmutation",
    "blessed": "Blessed Orb",
    "regret": "Orb of Regret",
    "gcp": "Gemcutter's Prism",
    "wisdom": "Scroll of Wisdom",
    "fracturing-orb": "Fracturing Orb",
}

NO_PRICE = "no price"
UNKNOWN_CURRENCY = "unknown currency"
NOT_IN_PRICE_FILE = "currency not in the price file"
WRONG_INFLUENCE = "wrong influence"
NOT_FRACTURED = "not fractured"


class NotEnoughListings(TradeError):
    """The search found no market (`thin` or `none`); no price is made.

    `market` is the state to record (`store_market`) when the caller wants it kept.
    """

    def __init__(self, message: str, market: "TradeMarket | None" = None) -> None:
        super().__init__(message)
        self.market = market


@dataclass(frozen=True)
class TradePrice:
    name: str
    chaos: float
    league: str
    date: date  # UTC date of the run
    listings: int  # the search `total`: how many listings the site has
    used: int  # listings in the mean, at most `k`
    usable: int  # fetched listings that could be priced (the market rule's count)
    k: int
    fetched: int  # rows fetched
    dropped: Mapping[str, int]  # reason -> count
    query_hash: str
    query: Mapping[str, Any]  # the search body

    @property
    def indexed(self) -> str | None:
        """The listing-age window the query was sent with (None = any time)."""
        window = self.query["query"].get("filters", {}).get("trade_filters", {}).get("filters", {})
        return window.get("indexed", {}).get("option")


@dataclass(frozen=True)
class TradeMarket:
    """The outcome of one trade search under the market rule: `quoted` (with a price), `thin` or `none`."""

    name: str
    state: str
    league: str
    date: date  # UTC date of the run
    listings: int  # the search `total`
    usable: int  # fetched listings that could be priced
    fetched: int
    dropped: Mapping[str, int]
    query_hash: str
    query: Mapping[str, Any]
    price: TradePrice | None  # set only when quoted
    reason: str | None  # why it is not quoted
    thin_chaos: float | None = None  # thin only: the mean of the cheapest `thin_used` priced listings there were
    thin_used: int = 0

    def record(self) -> MarketRecord:
        """The `thin` / `none` state as the price file keeps it."""
        if self.state == QUOTED:
            raise ValueError(f"{self.name!r} is quoted; store its price, not a market record")
        return MarketRecord(
            self.state, self.league, self.date, self.listings, self.usable, self.query_hash, self.query,
            self.thin_chaos, self.thin_used if self.thin_chaos is not None else 0,
        )  # fmt: skip


# --- cache files ---------------------------------------------------------------------------------


def _read_cache(path: Path, now: datetime, ttl: timedelta) -> dict | None:
    """The cached JSON object when it is younger than `ttl`; a missing, broken or stale file is a miss."""
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
        fetched_at = datetime.fromisoformat(document["fetched_at"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if not isinstance(document, dict) or fetched_at.tzinfo is None or now - fetched_at >= ttl:
        return None
    return document


def _write_cache(path: Path, document: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temp_name = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as stream:
            json.dump(document, stream, sort_keys=True)
        os.replace(temp_name, path)
    except BaseException:
        Path(temp_name).unlink(missing_ok=True)
        raise


def _stamp(now: datetime) -> str:
    return now.astimezone(UTC).isoformat()


def _stats(client: TradeClient, cache_dir: Path, now: datetime, refresh: bool) -> TradeStats:
    path = cache_dir / "trade" / "stats.json"
    cached = None if refresh else _read_cache(path, now, STATS_TTL)
    if cached is not None:
        try:
            return parse_trade_stats(cached.get("stats"))
        except ValueError:
            pass  # a damaged cache is asked for again
    raw = client.data_stats()
    stats = parse_trade_stats(raw)
    _write_cache(path, {"fetched_at": _stamp(now), "stats": raw})
    return stats


def _row(item: Mapping[str, Any]) -> dict[str, Any]:
    listing = item.get("listing") if isinstance(item.get("listing"), dict) else {}
    found = item.get("item") if isinstance(item.get("item"), dict) else {}
    return {
        "price": listing.get("price"),
        "indexed": listing.get("indexed"),
        "fractured": found.get("fractured"),
        "influences": found.get("influences"),
    }


def _listings(
    client: TradeClient, league: str, body: dict, path: Path, now: datetime
) -> tuple[int, list[dict[str, Any]]]:
    """(total, rows) of the query, from the cache or the site (one search, one fetch; (0, []) for total 0)."""
    cached = _read_cache(path, now, QUERY_TTL)
    if cached is not None and isinstance(cached.get("rows"), list) and isinstance(cached.get("total"), int):
        return cached["total"], cached["rows"]
    answer = client.search(league, body)
    total, ids, search_id = answer.get("total"), answer.get("result"), answer.get("id")
    if isinstance(total, int) and not isinstance(total, bool) and total == 0:
        return 0, []  # the site said so: no listing (not cached, nothing to fetch)
    if not isinstance(total, int) or isinstance(total, bool) or total < 0 or not isinstance(search_id, str):
        raise TradeError("the search answer has no usable 'total' or 'id'")
    if not isinstance(ids, list) or not ids:
        raise TradeError(f"the search answer says {total} listings but gives no 'result' ids")
    fetched = client.fetch(ids[:FETCH_COUNT], search_id).get("result")
    if not isinstance(fetched, list):
        raise TradeError("the fetch answer has no 'result' list")
    rows = [_row(item) for item in fetched if isinstance(item, dict)]
    _write_cache(path, {"fetched_at": _stamp(now), "total": total, "rows": rows})
    return total, rows


# --- pricing -------------------------------------------------------------------------------------


def _influences(row: Mapping[str, Any]) -> frozenset[str]:
    found = row.get("influences")
    if not isinstance(found, dict):
        return frozenset()
    return frozenset(name for name, present in found.items() if present)


def _chaos_of(row: Mapping[str, Any], spec: BuySpec, price_file: PriceFile) -> float | str:
    """The listing's price in Chaos, or the reason it is dropped."""
    price = row.get("price")
    amount = price.get("amount") if isinstance(price, dict) else None
    if isinstance(amount, bool) or not isinstance(amount, int | float) or amount <= 0:
        return NO_PRICE
    name = CURRENCY_NAMES.get(price.get("currency"))
    if name is None:
        return UNKNOWN_CURRENCY
    rate = price_file.prices.get(name)
    if rate is None:
        return NOT_IN_PRICE_FILE
    if _influences(row) != frozenset(spec.influences):
        return WRONG_INFLUENCE
    if any(mod.fractured for mod in spec.mods) and row.get("fractured") is not True:
        return NOT_FRACTURED
    return amount * rate.chaos


def market_of_listings(
    spec: BuySpec,
    price_file: PriceFile,
    total: int,
    rows: Iterable[Mapping[str, Any]],
    now: datetime,
    digest: str,
    body: Mapping[str, Any],
    k: int = DEFAULT_K,
    min_listings: int = DEFAULT_MIN_LISTINGS,
    hint: str = "",
) -> TradeMarket:
    """The market rule applied to one search answer: `total` listings on the site, `rows` fetched.

    Pure: no request, no clock. `total` 0 is `none`; fewer than `min_listings` on the site, or fewer than
    `MIN_USABLE` rows that can be priced, is `thin`; otherwise `quoted` with the mean of the `k` cheapest.
    """
    rows = list(rows)
    usable: list[float] = []
    dropped: dict[str, int] = {}
    for row in rows:
        result = _chaos_of(row, spec, price_file)
        if isinstance(result, str):
            dropped[result] = dropped.get(result, 0) + 1
        else:
            usable.append(result)
    state = classify(total, len(usable), min_listings)
    stamp = now.astimezone(UTC).date()
    price = None
    reason = None
    if state == QUOTED:
        cheapest = sorted(usable)[:k]
        price = TradePrice(
            name=spec.name,
            chaos=float(statistics.fmean(cheapest)),
            league=price_file.league,
            date=stamp,
            listings=total,
            used=len(cheapest),
            usable=len(usable),
            k=k,
            fetched=len(rows),
            dropped=dropped,
            query_hash=digest,
            query=body,
        )
    elif state == NONE:
        reason = f"the trade site has no listings for this query (total 0){hint}"
    elif total < min_listings:
        reason = (
            f"the trade site has only {total} listings for this query; "
            f"a market needs at least {min_listings}{hint}"
        )
    else:
        why = "; ".join(f"{count} {cause}" for cause, count in sorted(dropped.items())) or "none dropped"
        reason = (
            f"only {len(usable)} of {len(rows)} fetched listings ({total} on the site) can be priced; "
            f"at least {MIN_USABLE} are needed. Dropped: {why}{hint}"
        )
    thin = state == THIN and bool(usable)
    cheapest_there = sorted(usable)[:k] if thin else []
    return TradeMarket(
        spec.name, state, price_file.league, stamp, total, len(usable), len(rows), dropped, digest, body, price, reason,
        float(statistics.fmean(cheapest_there)) if thin else None, len(cheapest_there),
    )  # fmt: skip


def assess_buy_spec(
    spec: BuySpec,
    game_mods: Iterable[Mod],
    price_file: PriceFile,
    client: TradeClient,
    cache_dir: Path,
    now: datetime,
    k: int = DEFAULT_K,
    refresh_stats: bool = False,
    indexed: str | None = DEFAULT_INDEXED,
    min_listings: int = DEFAULT_MIN_LISTINGS,
) -> TradeMarket:
    """Search the trade site for `spec` and apply the market rule; see `market_of_listings`.

    `price_file` should already carry the overrides (`load_prices`). Raises the `TradeError`s of the client
    (a search that finds nothing is a `none` market, not an error). `indexed` is the listing-age window of
    the query (None = any time); it is part of the body, so of the cache key.
    """
    if k < 1:
        raise ValueError(f"k must be at least 1, got {k}")
    mods = tuple(game_mods)
    stats = _stats(client, cache_dir, now, refresh_stats)
    filters = [resolve_buy_mod(mod, mods, stats) for mod in spec.mods]
    body = build_query(spec, filters, indexed).body()
    digest = query_hash(price_file.league, body)
    total, rows = _listings(client, price_file.league, body, cache_dir / "trade" / f"{digest}.json", now)
    return market_of_listings(
        spec, price_file, total, rows, now, digest, body, k, min_listings, _window_hint(indexed)
    )


def price_buy_spec(
    spec: BuySpec,
    game_mods: Iterable[Mod],
    price_file: PriceFile,
    client: TradeClient,
    cache_dir: Path,
    now: datetime,
    k: int = DEFAULT_K,
    refresh_stats: bool = False,
    indexed: str | None = DEFAULT_INDEXED,
    min_listings: int = DEFAULT_MIN_LISTINGS,
) -> TradePrice:
    """Mean Chaos price of the `k` cheapest usable listings of `spec`; see the module text.

    Raises `NotEnoughListings` (carrying the `thin` or `none` market) when there is no market, and the
    `TradeError`s of the client.
    """
    market = assess_buy_spec(
        spec, game_mods, price_file, client, cache_dir, now, k, refresh_stats, indexed, min_listings
    )
    if market.price is None:
        raise NotEnoughListings(market.reason or "no market", market)
    return market.price


# --- a wider item, when the exact one has no market (#1808) ---------------------------------------

ANY_RARITY = "nonunique"  # the trade site's word for an item of any rarity but unique


def wider_specs(spec: BuySpec) -> tuple[BuySpec, ...]:
    """The items a search widens to, in order, when the exact item of `spec` has no market (#1808, OR-44's option (b), OR-7).

    Each step keeps the ones before it and the name of `spec`, so its price is stored under the exact item's key, marked as a wider
    item's (`entry_for` with `query_compare.other_item`'s words and the exact item's own listings):

    1. any rarity but unique, for a Normal or Magic item that is not corrupted: a player scours it to the start's rarity, and the plan
       pays those orbs (`planner._plan.opening_orbs`, OR-43, #1537);
    2. the item level from its lower end upwards, for an item bought at a fixed level or a closed window;
    3. any base of the item's category, for an item whose base gives none of the bought mods.

    The rarity, the influences, the corruption and every mod and its minimum stay: a lower tier or another influence is another item,
    never a wider one.
    """
    steps: list[BuySpec] = []
    current = spec
    if spec.rarity in ("normal", "magic") and not spec.corrupted and not any(mod.fractured for mod in spec.mods):
        current = replace(current, rarity=ANY_RARITY)
        steps.append(current)
    if spec.item_level_min is not None and spec.item_level_max is not None:
        current = replace(current, item_level_max=None)
        steps.append(current)
    if spec.base_type is not None and spec.category is not None and not any(mod.own for mod in spec.mods):
        current = replace(current, base_type=None)
        steps.append(current)
    return tuple(steps)


@dataclass(frozen=True)
class WiderMarket:
    """What `assess_wider` found: every wider search it made, in order (`tried`); the last is the first quoted one, if any (`price`)."""

    tried: tuple[TradeMarket, ...]

    @property
    def price(self) -> TradePrice | None:
        return self.tried[-1].price if self.tried else None


def assess_wider(
    spec: BuySpec,
    game_mods: Iterable[Mod],
    price_file: PriceFile,
    client: TradeClient,
    cache_dir: Path,
    now: datetime,
    k: int = DEFAULT_K,
    indexed: str | None = DEFAULT_INDEXED,
    min_listings: int = DEFAULT_MIN_LISTINGS,
    told: Callable[[TradeMarket], None] | None = None,
) -> WiderMarket:
    """Search the wider items of `spec` (`wider_specs`) in order and stop at the first that has a market under the same rule.

    A thin or empty wider search goes on to the next step; none of them is recorded (the price file keeps the exact item's record).
    `told` hears each search as it ends, so a caller can say what was searched even when a later one fails. Raises the client's
    `TradeError`s, such as the request budget running out.
    """
    mods = tuple(game_mods)
    tried: list[TradeMarket] = []
    for wider in wider_specs(spec):
        market = assess_buy_spec(wider, mods, price_file, client, cache_dir, now, k, False, indexed, min_listings)
        tried.append(market)
        if told is not None:
            told(market)
        if market.price is not None:
            break
    return WiderMarket(tuple(tried))


# --- the price file ------------------------------------------------------------------------------


def _window_hint(indexed: str | None) -> str:
    if indexed is None:
        return ""
    return f". Only listings listed {within(indexed)} count; a wider window (--indexed) may find more"


def within(indexed: str | None) -> str:
    return "any time" if indexed is None else f"within {indexed}"


@dataclass(frozen=True)
class ExactListings:
    """What the exact item has on the site, read beside a price taken for a wider item: its listings and what its cheapest few ask (Chaos)."""

    total: int
    price: float | None  # the mean of the cheapest few (OR-8); None when none could be priced


def trade_provenance(
    price: TradePrice, taken_for: str | None = None, exact: ExactListings | None = None, stand_in: str | None = None
) -> Provenance:
    """Where a trade price came from, as data (#616): the site, the league and day, the depth, and the item it was taken for.

    The depth is the listings the mean is made of (a unit each). `taken_for` says in words what a search wider than the item asked for
    (`query_compare.wider_words`), `stand_in` what a price that is not a search of the item stands in for (a normal base the plan makes
    rare); either makes the price a stand-in, and `exact` is the exact item's own listings if they were read. Every writer of a trade
    price entry calls this one function (`entry_for`; `.github/scripts/price_snapshot.py`).
    """
    wider = taken_for or stand_in
    listed = exact if wider and exact is not None else None
    return Provenance(
        TRADE, price.league, price.date.isoformat(), float(price.used), "units", price.used, WIDER if wider else EXACT, wider,
        None if listed is None else listed.total, None if listed is None else listed.price,
    )  # fmt: skip


def entry_for(price: TradePrice, taken_for: str | None = None, exact: ExactListings | None = None, stand_in: str | None = None) -> PriceEntry:
    """The price-file entry of a trade price, with its provenance (`trade_provenance`); `cli trade` and the snapshot script both write it."""
    note = (
        f"mean of the {price.used} cheapest instant-buyout listings of {price.fetched} fetched, "
        f"{price.listings} on the site, listed {within(price.indexed)}"
    )
    detail = {
        "league": price.league,
        "date": price.date.isoformat(),
        "listings": price.listings,
        "used": price.used,
        "usable": price.usable,
        "k": price.k,
        "query_hash": price.query_hash,
        "query": price.query,
    }
    return PriceEntry(price.chaos, TRADE_SOURCE, note, detail, trade_provenance(price, taken_for, exact, stand_in))


def refuse_name_collision(name: str, existing: PriceEntry | None) -> None:
    """`ValueError` when `existing` (the entry already under `name`) is another source's price."""
    if existing is not None and existing.source != TRADE_SOURCE:
        raise ValueError(f"name {name!r} collides with a {existing.source} price; rename the buy spec")


def deep_reading_of(price: TradePrice) -> DeepReading:
    """The deep reading a quoted `price` is: what the price file remembers of the name until the next deep one."""
    return DeepReading(price.chaos, price.league, price.date, price.listings, price.usable)


def is_deep(listings: int, usable: int) -> bool:
    """Whether a reading is deep: it meets the default market rule (`DEFAULT_MIN_LISTINGS`, `MIN_USABLE`) whatever rail the run used."""
    return classify(listings, usable) == QUOTED


def _remembered(current: PriceFile, name: str) -> dict[str, DeepReading]:
    """The deep readings of `current` as a thin or empty reading leaves them: kept, and the file's own quote joined in.

    A file written before the memory existed holds its last deep reading only as the trade price in `prices`; that
    price is about to leave `prices`, so it moves here. A quote of another league is not a reading of this one.
    """
    deep = dict(current.deep)
    entry = current.prices.get(name)
    detail = entry.detail if entry is not None and entry.source == TRADE_SOURCE and entry.detail else None
    if detail is None or name in deep or detail.get("league") not in (None, current.league):
        return deep
    read_on = _day(detail.get("date"))
    listings, usable = detail.get("listings"), detail.get("usable")  # an entry without a usable count cannot show the default rail: not promoted
    if read_on is not None and isinstance(listings, int) and isinstance(usable, int) and is_deep(listings, usable):
        deep[name] = DeepReading(entry.chaos, current.league, read_on, listings, usable)
    return deep


def _day(stamp: object) -> date | None:
    try:
        return date.fromisoformat(stamp) if isinstance(stamp, str) else None
    except ValueError:
        return None


def store_trade_price(path: Path, price: TradePrice, entry: PriceEntry, *, of_the_item: bool = True) -> None:
    """Add `entry` under the price's name to the price file at `path`, as the name's last deep reading too; nothing else changes.

    A price of a wider item (`of_the_item` False, #1808) is never the name's deep reading: OR-8's old price is the exact item's own.
    A name that is already another source's price is refused (`ValueError`) and the file is untouched.
    """
    current = load_price_file(path)
    refuse_name_collision(price.name, current.prices.get(price.name))
    markets = {name: record for name, record in current.markets.items() if name != price.name}
    deep = dict(current.deep)
    if of_the_item and is_deep(price.listings, price.usable):  # a quote made under a lowered rail is a price, not a deep reading
        deep[price.name] = deep_reading_of(price)
    write_price_file(path, replace(current, prices={**current.prices, price.name: entry}, markets=markets, deep=deep))


def store_market(path: Path, market: TradeMarket) -> None:
    """Keep the outcome of a search in the price file at `path`: a quote as a price, `thin` / `none` as a record.

    A quote that meets the default rail replaces the name's last deep reading (a quote made under a lowered rail does not). A `thin` or `none` outcome replaces an older trade price of the
    same name (the site no longer shows a market, so the old quote is not a quoted price) and an older record, and
    leaves the last deep reading as it is: that reading is what a thin market is priced with (OR-8). A name that is
    another source's price is refused (`ValueError`) and the file is untouched. Nothing else changes.
    """
    if market.price is not None:
        store_trade_price(path, market.price, entry_for(market.price))
        return
    current = load_price_file(path)
    refuse_name_collision(market.name, current.prices.get(market.name))
    prices = {name: entry for name, entry in current.prices.items() if name != market.name}
    markets = {**current.markets, market.name: market.record()}
    write_price_file(path, replace(current, prices=prices, markets=markets, deep=_remembered(current, market.name)))


def trade_price_age_days(entry: PriceEntry, today: date) -> int | None:
    """Whole days from the run that made a trade-api `entry` to `today`; None when it carries no usable date."""
    return age_in_days(entry.detail.get("date") if entry.detail else None, today)


def _aged(entry: PriceEntry, today: date, max_age_days: int) -> int | None:
    """The age in days of a trade-api `entry` older than `max_age_days`, else None."""
    if entry.source != TRADE_SOURCE:
        return None
    age = trade_price_age_days(entry, today)
    return age if age is not None and age > max_age_days else None


def _stale_line(name: str, age: int) -> str:
    return (
        f"trade-api price {name!r} is {age} days old (limit {MAX_AGE_DAYS}); "
        f"run `trade` for it again to refresh it"
    )


def stale_trade_warnings(price_file: PriceFile, today: date, max_age_days: int = MAX_AGE_DAYS) -> list[str]:
    """One warning line per trade-api price older than `max_age_days`, sorted by name.

    The age counts from the UTC date of the run that made the price (`detail["date"]`); a trade price
    without a usable date has no age and gets no warning.
    """
    ages = {name: _aged(entry, today, max_age_days) for name, entry in price_file.prices.items()}
    return [_stale_line(name, age) for name, age in sorted(ages.items()) if age is not None]


def current_trade_prices(old: PriceFile | None, league: str, today: date | None = None) -> dict[str, PriceEntry]:
    """The trade-api prices of `old` that are prices of `league`: the ones a fetch of `league` keeps.

    With `today`, a price older than the stale limit is left out: it no longer covers its name, so a
    fetch treats the name like any other wanted name (the aged price itself is kept and flagged).
    """
    if old is None or old.league != league:
        return {}
    return {
        name: entry
        for name, entry in old.prices.items()
        if entry.source == TRADE_SOURCE
        and (entry.detail is None or entry.detail.get("league") in (None, league))
        and (today is None or _aged(entry, today, MAX_AGE_DAYS) is None)
    }


def merge_trade_prices(new: PriceFile, old: PriceFile | None) -> tuple[PriceFile, list[str]]:
    """`new` plus the trade prices and market records of `old`, so a re-fetch of poe.ninja does not lose them.

    A trade price is a price of one league: a different league drops them, with a warning line naming
    them. So is a trade price whose own `detail["league"]` names another league than the new file's.
    A name the new file already has stays as the new file has it. A kept price older than the stale limit
    (counted to the new file's date) is flagged in the warnings, like a stale price file. The `thin` and
    `none` records and the last deep readings follow the same league and name rules (a record keeps its own
    age; it is not warned about). Returns (file, warnings).
    """
    if old is None:
        return new, []
    trade = {name: entry for name, entry in old.prices.items() if entry.source == TRADE_SOURCE}
    if not trade and not old.markets and not old.deep:
        return new, []
    if old.league != new.league:
        warnings = []
        if trade:
            names = ", ".join(sorted(trade))
            warnings.append(
                f"dropped {len(trade)} trade-api price(s) of league {old.league} "
                f"(the new price file is for {new.league}): {names}"
            )
        if old.markets:
            warnings.append(
                f"dropped {len(old.markets)} trade market record(s) of league {old.league} "
                f"(the new price file is for {new.league}): {', '.join(sorted(old.markets))}"
            )
        if old.deep:
            warnings.append(
                f"dropped {len(old.deep)} last deep trade reading(s) of league {old.league} "
                f"(the new price file is for {new.league}): {', '.join(sorted(old.deep))}"
            )
        return new, warnings
    warnings = []
    kept = {}
    for name, entry in trade.items():
        entry_league = entry.detail.get("league") if entry.detail else None
        if entry_league is not None and entry_league != new.league:
            warnings.append(
                f"trade-api price {name!r} dropped: it is a price of league {entry_league}, "
                f"the new price file is for {new.league}"
            )
        elif name in new.prices:
            warnings.append(f"trade-api price {name!r} dropped: the fetch has a {new.prices[name].source} price of that name")
        else:
            kept[name] = entry
    markets = {
        name: record
        for name, record in old.markets.items()
        if record.league == new.league and name not in new.prices and name not in kept
    }
    deep = {
        name: reading
        for name, reading in old.deep.items()
        if reading.league == new.league  # the memory of a league survives a refresh, even where the new file prices the name
    }
    aged = stale_trade_warnings(replace(new, prices=kept), new.fetched_at.astimezone(UTC).date())
    merged = replace(new, prices={**new.prices, **kept}, markets={**new.markets, **markets}, deep={**deep, **new.deep})
    readings = {(each.league, each.date): each for each in (*old.divine_readings, *new.divine_readings)}  # the measure of a kept price of another day (#2262)
    return on_file_scale(replace(merged, divine_readings=tuple(readings.values()))), [*warnings, *aged]
