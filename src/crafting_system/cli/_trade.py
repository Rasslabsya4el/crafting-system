"""`python -m crafting_system.cli trade TARGET.yaml`: price the bought start item of a target on the trade site, by hand only (#39, #474).

The buy spec, the query and the name the price is stored under are computed from the target (`targets.start_buy`), so the target is the
only description of the item. A few anonymous requests through the trade limiter of `prices.trade_http` (no login, no session unless the
caller sets `POESESSID` himself), one write at the very end. The command sits in `cli` and not in `prices` because it reads a target, and
`prices` may not import `targets` (ADR-0018). `fetch` never calls it.
"""

import argparse
import os
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path

from crafting_system.config import Config, load_config
from crafting_system.data import DataError, GameData, load_game_data
from crafting_system.prices import TradeError
from crafting_system.prices.price_file import (
    OVERRIDE_SOURCE,
    PriceFile,
    PriceFileNotFound,
    default_overrides_path,
    default_price_file_path,
    load_overrides,
    load_price_file,
    load_prices,
    to_divine,
)
from crafting_system.prices.price_names import canonical_price_name
from crafting_system.prices.query_compare import other_item, wider_words
from crafting_system.prices.trade_http import (
    RateLimiter,
    RequestBudget,
    TradeClient,
    Transport,
    package_version,
    urllib_transport,
    user_agent,
)
from crafting_system.prices.trade_market import DEFAULT_MIN_LISTINGS, planned_price
from crafting_system.prices.trade_pricing import (
    DEFAULT_K,
    DEFAULT_MAX_REQUESTS,
    ExactListings,
    NotEnoughListings,
    TradeMarket,
    assess_wider,
    entry_for,
    price_buy_spec,
    refuse_name_collision,
    store_market,
    store_trade_price,
)
from crafting_system.prices.trade_query import DEFAULT_INDEXED, INDEXED_OPTIONS, BuySpec
from crafting_system.targets import StartKind, TargetError, buy_spec_of, load_target

COMMAND = "python -m crafting_system.cli trade"


def _priced_as(price_path: Path, name: str) -> str:
    """What the planner now reads for `name` from the file just written (OR-8), in words: the price with its mark, or that there is none."""
    planned = planned_price(load_price_file(price_path), name)
    if planned is None:
        return "the plan has no trade price for it"
    note = f"; {planned.mark}" if planned.mark else ""
    return f"the plan prices it {planned.chaos:g} Chaos [{planned.source}{note}]"


def trade_main(
    argv: Sequence[str],
    *,
    env: Mapping[str, str] | None = None,
    data: GameData | None = None,
    now: datetime | None = None,
    transport: Transport | None = None,
    sleep: Callable[[float], None] | None = None,
    monotonic: Callable[[], float] | None = None,
) -> int:
    """Run `trade` and return the exit code; `env`, `data`, `now`, `transport`, `sleep` and `monotonic` are for tests."""
    parser = argparse.ArgumentParser(
        prog=COMMAND, description="Price the bought start item of a target from the trade site (by hand only; a few requests)."
    )
    parser.add_argument("target", help="the target YAML file whose start item is priced (it must say start: bought)")
    parser.add_argument("--k", type=int, default=DEFAULT_K, help="price as the mean of the k cheapest listings")
    parser.add_argument(
        "--min-listings",
        type=int,
        default=DEFAULT_MIN_LISTINGS,
        help="a market needs at least this many listings on the site (the listing-count rail)",
    )
    parser.add_argument("--max-requests", type=int, default=DEFAULT_MAX_REQUESTS, help="most requests this run may send")
    parser.add_argument(
        "--indexed",
        choices=[*INDEXED_OPTIONS, "any"],
        default=DEFAULT_INDEXED,
        help=(
            "keep only listings made within this window (default: listings of any age, since an "
            "instant-buyout price stands however old the listing is); 'any' keeps all"
        ),
    )
    parser.add_argument("--refresh-stats", action="store_true", help="download the stat list again")
    args = parser.parse_args(list(argv))
    try:
        config = load_config(env)
        indexed = None if args.indexed == "any" else args.indexed
        return _trade(
            args.target, args.k, args.min_listings, args.max_requests, indexed, args.refresh_stats,
            config, env, data, now, transport, sleep, monotonic,
        )  # fmt: skip
    except (TradeError, TargetError, DataError, PriceFileNotFound, ValueError, OSError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1


def _trade(
    target_file: str,
    k: int,
    min_listings: int,
    max_requests: int,
    indexed: str | None,
    refresh_stats: bool,
    config: Config,
    env: Mapping[str, str] | None,
    data: GameData | None,
    now: datetime | None,
    transport: Transport | None,
    sleep: Callable[[float], None] | None,
    monotonic: Callable[[], float] | None,
) -> int:
    """One target, a few requests, one write at the very end. Errors propagate to `trade_main`."""
    price_path = default_price_file_path(config)
    overrides_path = default_overrides_path(config)
    price_file = load_prices(price_path, overrides_path)  # a missing file says to run `fetch` first
    try:
        game = data if data is not None else load_game_data(cache_dir=config.cache_dir)
    except DataError as error:
        raise DataError(f"{error}; fetch the game data first, then run this again") from error
    target = load_target(Path(target_file), game)
    if target.start is not StartKind.BOUGHT:
        raise ValueError(f"{target_file}: the target says `start: given`, so its start item has no price to fetch")
    spec = buy_spec_of(game, target)
    if canonical_price_name(spec.name) in load_overrides(overrides_path):
        print(f"{spec.name}: a hand override wins, so no request was made and the price file is unchanged")
        return 0
    existing = price_file.prices.get(spec.name)
    if existing is not None and existing.source != OVERRIDE_SOURCE:
        refuse_name_collision(spec.name, existing)  # before any request is spent

    cookie = (env if env is not None else os.environ).get("POESESSID") or None
    budget = RequestBudget(max_requests)
    client = TradeClient(
        transport if transport is not None else urllib_transport(),
        user_agent(package_version()),
        RateLimiter(
            monotonic if monotonic is not None else time.monotonic,
            sleep if sleep is not None else time.sleep,
        ),
        budget,
        cookie,
    )
    instant = now if now is not None else datetime.now(UTC)
    try:
        price = price_buy_spec(
            spec,
            list(game.mods.values()),
            price_file,
            client,
            config.cache_dir,
            instant,
            k,
            refresh_stats,
            indexed,
            min_listings,
        )
    except NotEnoughListings as error:
        if error.market is None:
            raise
        exact = error.market  # thin or none: kept as a state; the last deep reading of the name stays in the file
        store_market(price_path, exact)
        print(f"{spec.name}: no market ({exact.state}); recorded as {exact.state}; {_priced_as(price_path, spec.name)}")
        if planned_price(load_price_file(price_path), spec.name) is not None:  # OR-8 prices a thin market from what it has
            raise
        _price_wider(spec, exact, error, price_path, price_file, game, client, config, instant, k, indexed, min_listings)
        print(f"{budget.used} requests used")
        return 0
    # the search above is built from the spec, so the price is of the exact item; the same comparison the plan makes says so (a stand-in is never passed off as the item)
    store_trade_price(price_path, price, entry_for(price, wider_words(other_item(spec, price.query))))
    print(
        f"{price.name}: {price.chaos:g} Chaos ({to_divine(price.chaos, price_file):.4g} Divine), "
        f"mean of the {price.used} cheapest instant-buyout listings ({price.fetched} fetched, "
        f"{price.listings} on the site), league {price.league}"
    )
    print(f"  listings from {'any time' if price.indexed is None else 'the last ' + price.indexed}")
    for reason, count in sorted(price.dropped.items()):
        print(f"  dropped {count} {reason}")
    print(f"{budget.used} requests used")
    return 0


def _price_wider(
    spec: BuySpec,
    exact: TradeMarket,
    error: NotEnoughListings,
    price_path: Path,
    price_file: PriceFile,
    game: GameData,
    client: TradeClient,
    config: Config,
    instant: datetime,
    k: int,
    indexed: str | None,
    min_listings: int,
) -> None:
    """The exact item has no market the plan can price: search the wider items in order (`assess_wider`, #1808) and store the first one's
    price under the exact item's key, marked as a wider item's with the exact item's own listings; with none, raise `error` with what was tried."""
    def told(market: TradeMarket) -> None:
        words = wider_words(other_item(spec, market.query)) or "the same item"
        said = f"{market.listings} listings" if market.price is None else f"a market, {market.price.listings} listings"
        print(f"  wider search ({words}): {said}")

    try:
        found = assess_wider(spec, list(game.mods.values()), price_file, client, config.cache_dir, instant, k, indexed, min_listings, told)
    except TradeError as stopped:
        raise TradeError(
            f"{stopped}. The exact item has {exact.listings} listings, and the search of the wider items stopped before it found a market "
            "(the lines above say how far it went); run `trade` again with a larger --max-requests, or give the price with --start-price"
        ) from stopped
    price = found.price
    if price is None:
        tried = "; ".join(wider_words(other_item(spec, market.query)) or "the same item" for market in found.tried)
        raise NotEnoughListings(
            f"{error}. No wider item has a market either ({tried or 'no wider search fits this item'}). Give the price you would pay for "
            "such an item with --start-price when you plan, or write it as a hand price in your price overrides",
            exact,
        )
    taken_for = wider_words(other_item(spec, price.query))
    store_trade_price(price_path, price, entry_for(price, taken_for, ExactListings(exact.listings, exact.thin_chaos)), of_the_item=False)
    print(
        f"{spec.name}: {price.chaos:g} Chaos, the price of a wider item ({taken_for}): the mean of the {price.used} cheapest instant-buyout "
        f"listings ({price.listings} on the site), league {price.league}; the exact item has {exact.listings} listings. The plan marks "
        "the price as a wider item's"
    )
