"""`python -m crafting_system_poe2.prices`: fetch a dated PoE2 snapshot from poe.ninja, or build a price file from saved answers.

    fetch --out prices.json [--raw-dir DIR] [--league NAME]
        Without --league, the league is the one poe.ninja indexes (its index-state). Each raw answer is saved in DIR as <type>.json.
    build RAW_DIR --league NAME --fetched-at 2026-12-03T09:36:30Z --out prices.json [--trade-bases FILE]
        The same price file from answers saved earlier (every <type>.json of OVERVIEW_TYPES in RAW_DIR).

Both take --trade-bases FILE: recorded trade-site searches for normal bases (`trade_bases.py`; the league must be the file's), whose
prices go into the file's `bases`. Nothing fetches bases yet (#1892).

Both print the priced goods per kind and the craft goods with no price.
"""

import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from .poe_ninja import (
    INDEX_STATE_URL,
    OVERVIEW_TYPES,
    SourceError,
    build_price_file,
    fetch_overviews,
    HttpOpener,
    indexed_league,
)
from .price_file import PriceFile, counts_by_kind, write_price_file
from .price_names import CRAFT_GOODS, KINDS
from .trade_bases import load_trade_searches, unpriced_searches, with_trade_bases


def summary(price_file: PriceFile) -> str:
    """The priced goods per kind, then each craft good with no price and its reason."""
    counts = counts_by_kind(price_file, CRAFT_GOODS.kind_of)
    lines = [f"{price_file.league}, {price_file.fetched_at.isoformat()}: {len(price_file.prices)} priced goods"]
    lines += [f"  {kind}: {counts.get(kind, 0)} of {len(CRAFT_GOODS.by_kind[kind])}" for kind in KINDS]
    lines += [f"  {kind}: {count}" for kind, count in sorted(counts.items()) if kind not in KINDS]
    missing = sorted((good.kind or "", name, good.reason) for name, good in price_file.absent.items() if good.kind)
    lines.append(f"craft goods with no price: {len(missing)}")
    lines += [f"  {kind}: {name} ({reason})" for kind, name, reason in missing]
    lines.append(f"unobtainable, never priced: {sum(name in price_file.absent for name in CRAFT_GOODS.unobtainable)}")
    lines.append(f"normal bases: {len(price_file.bases)}")
    lines += [f"  {base.name}, item level {base.item_level}: {base.exalted:.6g} exalted" for base in price_file.bases.values()]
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
    build = commands.add_parser("build", help="build the price file from answers saved by an earlier fetch")
    build.add_argument("raw_dir", type=Path)
    build.add_argument("--league", required=True)
    build.add_argument("--fetched-at", required=True)
    build.add_argument("--out", type=Path, required=True)
    build.add_argument("--trade-bases", type=Path)
    args = parser.parse_args(argv)

    try:
        if args.command == "fetch":
            opener = HttpOpener()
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
        dropped: list[str] = []
        if args.trade_bases is not None:
            source, searches = load_trade_searches(args.trade_bases, price_file.league)
            dropped = unpriced_searches(price_file, source, searches)
            price_file = with_trade_bases(price_file, source, searches)
    except (SourceError, OSError, ValueError) as error:  # a source failure, a missing or unreadable saved answer, bad JSON
        print(f"error: {error}", file=sys.stderr)
        return 1
    write_price_file(args.out, price_file)
    print(summary(price_file))
    for line in dropped:
        print(f"  base not priced: {line}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
