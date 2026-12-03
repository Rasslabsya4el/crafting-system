"""`python -m crafting_system_poe2.prices`: fetch a dated PoE2 snapshot from poe.ninja, or build a price file from saved answers.

    fetch --out prices.json [--raw-dir DIR] [--league NAME] [--base "NAME@ITEM_LEVEL" ...] [--trade-cache FILE]
        Without --league, the league is the one poe.ninja indexes (its index-state). Each raw answer is saved in DIR as <type>.json.
        Then the normal bases plans start from (`trade_bases.START_BASES`, plus each --base) are searched on the trade site
        (`trade2.py`, #1892), within its rate limits; the searches are saved in DIR as trade-bases.json, and in --trade-cache
        FILE, whose searches younger than an hour (by poe.ninja's time) are reused instead of sent again.
    build RAW_DIR --league NAME --fetched-at 2026-12-03T09:36:30Z --out prices.json [--trade-bases FILE]
        The same price file from answers saved earlier (every <type>.json of OVERVIEW_TYPES in RAW_DIR).

--trade-bases FILE (both): recorded trade-site searches for normal bases (`trade_bases.py`; the league must be the file's), whose
prices go into the file's `bases`; with it, fetch sends no trade search. --previous FILE (both): an earlier price file of the
league, whose base prices read while the market had enough stand in for a thin search, and whose market prices of goods stand
in for a thin poe.ninja line (#1842), marked old (OR-8).

--state-dir DIR (both): the folder of what is kept between runs, outside the repository; fetch uses `<cache dir>/poe2-prices`
(`CRAFTING_CACHE_DIR`) without it, build keeps nothing without it. There, per league, the last base prices read while the market
had enough (`kept_prices.py`, #1898): read as --previous when none is given, and updated from the price file written, so an
unattended refresh gives a thin search OR-8's old price with no hand step; a kept file that cannot be read is set aside with a
warning and the run goes on with no earlier price (#1917). There too, the trade client's rate-limit state and its
lock (`trade2.py`, #1899): a fetch started inside a 429's wait or a restriction waits it out or stops before sending, and a fetch
started while another runs stops before sending. A trade-site refusal (a login asked, a 429, a wait over two minutes, another
run) stops the command with nothing written. The lock is the state folder's and is held for the whole run, so runs given different
--state-dir folders are not kept apart.

Both print the priced goods per kind and the craft goods with no price.
"""

import argparse
import json
import sys
import time
from contextlib import nullcontext
from datetime import datetime
from pathlib import Path
from typing import Any

from .poe_ninja import (
    INDEX_STATE_URL,
    MARKET_TRADES,
    OVERVIEW_TYPES,
    SourceError,
    build_price_file,
    fetch_overviews,
    HttpOpener,
    indexed_league,
)
from crafting_system.config import load_config

from .kept_prices import STATE_FOLDER, load_kept, update_kept, with_old_prices
from .price_file import PriceFile, counts_by_kind, load_price_file, write_price_file
from .price_names import CRAFT_GOODS, KINDS
from .trade2 import RateLimiter, RequestBudget, Trade2Client, TradeError, TradeWaitTooLong, run_lock, urllib_transport
from .trade_bases import (
    START_BASES,
    TradeSearch,
    load_trade_searches,
    search_bases,
    trade_searches_from_document,
    unpriced_searches,
    with_trade_bases,
)

MAX_TRADE_REQUESTS = 60  # one run's budget: two requests per base
TRADE_STATE_FILE = "trade2-limits.json"  # in the state folder: the rate limiter's state between runs (#1899)
TRADE_LOCK_FILE = "trade2.lock"  # in the state folder: one run of the trade client at a time


def _ninja_opener() -> HttpOpener:
    return HttpOpener()


def _default_state_dir() -> Path:
    return load_config().cache_dir / STATE_FOLDER


def _trade_client(state_dir: Path) -> Trade2Client:
    # the wall clock: the limiter's state file holds times another run reads
    limiter = RateLimiter(time.time, time.sleep, state_file=state_dir / TRADE_STATE_FILE)
    return Trade2Client(urllib_transport(), limiter, RequestBudget(MAX_TRADE_REQUESTS))


def _base_argument(text: str) -> tuple[str, int]:
    name, at, level = text.rpartition("@")
    if not at or not name.strip() or not level.isdigit() or not 1 <= int(level) <= 100:
        raise argparse.ArgumentTypeError(f"{text!r}: write a base as NAME@ITEM_LEVEL, e.g. 'Tasalian Greaves@82'")
    return name.strip(), int(level)


def summary(price_file: PriceFile) -> str:
    """The priced goods per kind, then each craft good with no price and its reason."""
    counts = counts_by_kind(price_file, CRAFT_GOODS.kind_of)
    lines = [f"{price_file.league}, {price_file.fetched_at.isoformat()}: {len(price_file.prices)} priced goods"]
    lines += [f"  {kind}: {counts.get(kind, 0)} of {len(CRAFT_GOODS.by_kind[kind])}" for kind in KINDS]
    lines += [f"  {kind}: {count}" for kind, count in sorted(counts.items()) if kind not in KINDS]
    missing = sorted((good.kind or "", name, good.reason) for name, good in price_file.absent.items() if good.kind)
    thin = sorted(name for name, entry in price_file.prices.items() if entry.thin and CRAFT_GOODS.kind_of(name))
    old = sorted(name for name, entry in price_file.prices.items() if entry.old and CRAFT_GOODS.kind_of(name))
    lines.append(f"craft goods at a thin price (fewer than {MARKET_TRADES} trades counted): {len(thin)}")
    lines += [f"  {name}: {price_file.prices[name].exalted:.6g} exalted, {price_file.prices[name].counted} trades" for name in thin]
    lines.append(f"craft goods at an old price, the market now too thin: {len(old)}")
    lines += [f"  {name}: {price_file.prices[name].words(price_file)}" for name in old]
    lines.append(f"craft goods with no price: {len(missing)}")
    lines += [f"  {kind}: {name} ({reason})" for kind, name, reason in missing]
    lines.append(f"unobtainable, never priced: {sum(name in price_file.absent for name in CRAFT_GOODS.unobtainable)}")
    lines.append(f"normal bases: {len(price_file.bases)}")
    lines += [
        f"  {base.name}, item level {base.item_level}: {base.exalted:.6g} exalted, mean of {base.counted} of {base.listed} listings"
        + (", thin market" if base.thin else f", old price read {base.observed_at:%Y-%m-%d}" if base.old else "")
        for base in price_file.bases.values()
    ]
    return "\n".join(lines)


def _read_answers(raw_dir: Path) -> dict[str, Any]:
    return {t: json.loads((raw_dir / f"{t}.json").read_text(encoding="utf-8")) for t in OVERVIEW_TYPES}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m crafting_system_poe2.prices")
    commands = parser.add_subparsers(dest="command", required=True)
    fetch = commands.add_parser("fetch", help="fetch every overview type from poe.ninja and write the price file")
    fetch.add_argument("--out", type=Path, required=True)
    fetch.add_argument("--raw-dir", type=Path)
    fetch.add_argument("--league")
    fetch.add_argument("--trade-bases", type=Path)
    fetch.add_argument("--base", type=_base_argument, action="append", default=[])
    fetch.add_argument("--trade-cache", type=Path)
    fetch.add_argument("--previous", type=Path)
    fetch.add_argument("--state-dir", type=Path)
    build = commands.add_parser("build", help="build the price file from answers saved by an earlier fetch")
    build.add_argument("raw_dir", type=Path)
    build.add_argument("--league", required=True)
    build.add_argument("--fetched-at", required=True)
    build.add_argument("--out", type=Path, required=True)
    build.add_argument("--trade-bases", type=Path)
    build.add_argument("--previous", type=Path)
    build.add_argument("--state-dir", type=Path)
    args = parser.parse_args(argv)
    try:
        state_dir: Path | None = args.state_dir
        if state_dir is None and args.command == "fetch":
            state_dir = _default_state_dir()
        # one run at a time over the state folder: the trade client's limits and the kept prices are read and written under it
        with run_lock(state_dir / TRADE_LOCK_FILE) if state_dir is not None else nullcontext():
            return _run(args, parser, state_dir)
    except (TradeError, OSError, ValueError) as error:  # another run holds the lock, a bad configuration
        print(f"error: {error}", file=sys.stderr)
        return 1


def _run(args: argparse.Namespace, parser: argparse.ArgumentParser, state_dir: Path | None) -> int:
    try:
        trade: Trade2Client | None = None
        if args.command == "fetch" and args.trade_bases is None:
            assert state_dir is not None  # fetch always has one
            trade = _trade_client(state_dir)
            wait = trade.limiter.wait_for("search")  # a run inside a 429's wait or a restriction stops before anything is fetched
            if wait > trade.limiter.max_wait:
                raise TradeWaitTooLong(wait, trade.limiter.max_wait)
        if args.command == "fetch":
            opener = _ninja_opener()
            league = args.league or indexed_league(opener(INDEX_STATE_URL))
            answers = fetch_overviews(league, opener, time.sleep)
            fetched_at = opener.last_date  # the server's time of the last answer: nothing here reads the local clock
            if fetched_at is None:
                raise SourceError("the last answer carried no HTTP Date header to stamp the snapshot with")
            if args.raw_dir is not None:
                args.raw_dir.mkdir(parents=True, exist_ok=True)
                for overview_type, answer in answers.items():
                    (args.raw_dir / f"{overview_type}.json").write_text(json.dumps(answer), encoding="utf-8")
        else:
            league = args.league
            try:
                fetched_at = datetime.fromisoformat(args.fetched_at)
            except ValueError:
                fetched_at = None
            if fetched_at is None or fetched_at.tzinfo is None:
                parser.error("--fetched-at must be an ISO timestamp with a time zone, e.g. 2026-12-03T09:36:30Z")
            answers = _read_answers(args.raw_dir)
        price_file = build_price_file(answers, league, fetched_at)
        if args.previous is not None:
            previous = load_price_file(args.previous)
        else:  # the last good base prices kept by the runs before (#1898)
            previous = load_kept(state_dir, price_file.league, price_file.fetched_at) if state_dir is not None else None
        if previous is not None and previous.league != price_file.league:  # refused before any trade search is sent
            raise ValueError(f"--previous is a price file of {previous.league!r}, not {price_file.league!r}: one league's prices only")
        searches: tuple[TradeSearch, ...] = ()
        source = ""
        if args.trade_bases is not None:
            source, searches = load_trade_searches(args.trade_bases, price_file.league)
        elif trade is not None:
            cached: tuple[TradeSearch, ...] = ()
            if args.trade_cache is not None and args.trade_cache.exists():
                cache = json.loads(args.trade_cache.read_text(encoding="utf-8"))
                if isinstance(cache, dict) and cache.get("league") == price_file.league:  # a cache of another league is simply not used
                    cached = load_trade_searches(args.trade_cache, price_file.league)[1]
            document = search_bases(trade, price_file.league, (*START_BASES, *args.base), cached=cached, now=fetched_at)
            source, searches = trade_searches_from_document(document, price_file.league, "the trade site's answers")
            text = json.dumps(document, indent=2, ensure_ascii=False) + "\n"
            for keep in (args.trade_cache, args.raw_dir / "trade-bases.json" if args.raw_dir is not None else None):
                if keep is not None:
                    keep.parent.mkdir(parents=True, exist_ok=True)
                    keep.write_text(text, encoding="utf-8")
        dropped = unpriced_searches(price_file, source, searches, previous)
        price_file = with_old_prices(with_trade_bases(price_file, source, searches, previous), previous)
    except (SourceError, TradeError, OSError, ValueError) as error:  # a source failure, a missing or unreadable saved answer, bad JSON
        print(f"error: {error}", file=sys.stderr)
        return 1
    write_price_file(args.out, price_file)
    print(summary(price_file))
    for line in dropped:
        print(f"  base not priced: {line}")
    if state_dir is not None:
        try:
            kept = update_kept(state_dir, price_file)
        except (OSError, ValueError) as error:
            print(f"error: the price file is written, but its base prices could not be kept: {error}", file=sys.stderr)
            return 1
        if kept is not None:
            print(f"last good prices of {price_file.league} kept in {kept}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
