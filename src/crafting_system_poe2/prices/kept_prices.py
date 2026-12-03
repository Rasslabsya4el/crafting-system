"""The last good base prices of a league, kept between price refreshes (#1898), so OR-8's old price needs no hand step.

OR-8: when a base search finds fewer listings than enough, the price is the one last read in this league while the market had
enough, marked old with its date. `trade_bases.base_price_of` takes that price from an earlier price file (`previous`); this
module keeps that file. Per league there is one file, `<state folder>/<league, URL-quoted>/last-good-bases.json`, in the price
file's own form (`price_file.py`) with only `bases`: per base and item level, the latest price read while the market had enough.
`keep_good_bases` folds a new price file into it: a base the new file prices from a market (not thin) replaces the kept one
unless the kept one was read later; a thin price never enters; an old price is the kept one carried over, so it changes nothing;
a base the new file does not price stays as kept. So a search that came back thin, or found nothing, or was not sent in one run
never loses the price read before it. The state folder is outside the repository: by default `<cache dir>/poe2-prices`
(`CRAFTING_CACHE_DIR`, ADR-0014), shared with the trade client's state (`trade2.RateLimiter`, #1899).

`python -m crafting_system_poe2.prices fetch` reads the league's file as its `--previous` when none is given, and folds its own
price file into it after writing it; `build` does the same only when given `--state-dir`.

A kept file that cannot be read as the league's price file (bad JSON, a broken row, another league's prices) never stops a refresh
(#1917): it is set aside, renamed `last-good-bases.json.bad-<time>` with the time of the run that found it (the server's time of
its snapshot; nothing here reads the clock), with a warning, and the run goes on with no earlier price, so a thin search is the
thin mean (OR-8) and the market prices of this run start a new kept file. The file set aside stays for a person to read.
"""

import logging
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote

from .price_file import PriceFile, load_price_file, write_price_file

STATE_FOLDER = "poe2-prices"  # under the cache directory
KEPT_FILE = "last-good-bases.json"
SET_ASIDE_SUFFIX = ".bad-"  # a kept file that could not be read: `last-good-bases.json.bad-20261203T142000Z`

_log = logging.getLogger(__name__)


def kept_path(state_dir: Path, league: str) -> Path:
    """The league's file of last good base prices in `state_dir` (one folder per league, its name URL-quoted)."""
    if league.strip(" .") == "":  # "", "." or "..": not a folder of its own
        raise ValueError(f"{league!r} is not a league name")
    return state_dir / quote(league, safe="") / KEPT_FILE


def load_kept(state_dir: Path, league: str, found_at: datetime) -> PriceFile | None:
    """The league's last good base prices, or None when none were kept yet or the kept file was bad: a file that is not the
    league's price file is set aside (renamed with `found_at`, the time of the run) with a warning (module docstring)."""
    path = kept_path(state_dir, league)
    if not path.exists():
        return None
    try:
        if not path.is_file():
            raise ValueError(f"{path}: not a file")
        kept = load_price_file(path)
        if kept.league != league:
            raise ValueError(f"{path}: a file of {kept.league!r} kept as {league!r}'s")
    except (ValueError, RecursionError, OverflowError) as error:  # the last two: a hostile file (deep nesting, a huge number)
        try:
            aside = set_aside(path, found_at).name
        except OSError as rename_error:  # a locked or read-only file: this run still goes on, and its write replaces the file
            aside = f"nothing (it could not be renamed: {rename_error})"
        _log.warning("kept base prices %s cannot be read (%s): set aside as %s; this run has no earlier base price", path, error, aside)
        return None
    return kept


def set_aside(path: Path, found_at: datetime) -> Path:
    """Rename a bad kept file to `<name>.bad-<found_at, UTC>` (`-2`, `-3`, ... after it when that name is taken); the new path."""
    stamp = found_at.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")
    aside = path.with_name(f"{path.name}{SET_ASIDE_SUFFIX}{stamp}")
    number = 1
    while aside.exists():
        number += 1
        aside = path.with_name(f"{path.name}{SET_ASIDE_SUFFIX}{stamp}-{number}")
    path.rename(aside)
    return aside


def keep_good_bases(kept: PriceFile | None, price_file: PriceFile) -> PriceFile | None:
    """The kept file with the new file's market prices folded in (module docstring), or None when no base was ever read from a
    market. `kept` must be of the same league (a `ValueError` otherwise)."""
    if kept is not None and kept.league != price_file.league:
        raise ValueError(f"kept prices of {kept.league!r} are not {price_file.league!r}'s: one league's prices only")
    bases = dict(kept.bases) if kept is not None else {}
    for key, base in price_file.bases.items():
        if base.thin:
            continue
        held = bases.get(key)
        if held is None or base.observed_at >= held.observed_at:
            bases[key] = replace(base, old=False)  # kept as read: `base_price_of` marks it old when it stands in
    if not bases:
        return None
    fetched_at = max(price_file.fetched_at, kept.fetched_at) if kept is not None else price_file.fetched_at
    return PriceFile(price_file.league, fetched_at, price_file.exalted_per_divine, price_file.exalted_per_chaos, bases=bases)


def update_kept(state_dir: Path, price_file: PriceFile) -> Path | None:
    """Fold `price_file` into its league's kept file and write it (in one step); the path written, or None when nothing to keep."""
    folded = keep_good_bases(load_kept(state_dir, price_file.league, price_file.fetched_at), price_file)
    if folded is None:
        return None
    path = kept_path(state_dir, price_file.league)
    write_price_file(path, folded)
    return path
