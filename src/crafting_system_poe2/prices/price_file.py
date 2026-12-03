"""The PoE2 price file: one dated snapshot of a league's prices, in Exalted Orbs (ADR-0007, copied from PoE1's, not imported).

PoE2's market counts in Exalted and Divine Orbs, so every price here is in Exalted Orbs and the Exalted Orb is 1; the snapshot's
Divine and Chaos rates (Exalted Orbs per Divine Orb and per Chaos Orb) are recorded beside the prices. A file in another unit is
refused. A good the source gave no price for is never priced at zero: it stands in `absent` with the reason. A price is kept
with the source's latest-day volume, the trades it counts (`counted`) and whether that is a market (`thin`, judged by the rule of
`poe_ninja.py`, #1842); a thin line's price stands in as the last market price of the league, marked `old` with the date it was
read (`observed_at`), or as itself, marked thin (OR-8, as for bases). Nothing here reads the clock.

Normal bases (#1876) stand apart, in `bases`, by name and item level (a base of another item level rolls from another pool), each
with its own source and the time it was read: they come from the trade site, not from poe.ninja (`trade_bases.py`), and are read
by `base_price`. A base not there has no price; the planner never counts it at 0.
"""

import json
import math
import os
import tempfile
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .price_names import EXALTED_ORB

UNIT = "exalted"
_TIMESTAMP_FORMAT = "%Y-%m-%dT%H:%M:%SZ"
_KEYS = ("unit", "league", "fetched_at", "exalted_per_divine", "exalted_per_chaos", "prices")


@dataclass(frozen=True)
class PriceEntry:
    """A good's price. `thin` is None when the line was not judged (a file written before #1842): such a price is never taken as
    the market price an old price stands for."""

    exalted: float
    source: str  # "poe.ninja"
    overview: str | None = None  # the poe.ninja overview type the price came from ("Currency", "Ritual", ...)
    volume: float | None = None  # the source's traded volume on the latest day, in Divine Orbs; None when it gave none
    counted: int | None = None  # the trades the source counted on that day (`poe_ninja.trades_counted`); None when not known
    thin: bool | None = None  # too few trades to call a market (`poe_ninja.MARKET_TRADES`); None: not judged
    old: bool = False  # the line is thin now, and this is the league's last market price, read at `observed_at` (OR-8)
    observed_at: datetime | None = None  # when the price was read, when not the file's own time (an old or a kept price)

    def words(self, price_file: "PriceFile") -> str:
        """Where the price comes from, in words, for a plan; `price_file` is the file it stands in."""
        read = (self.observed_at or price_file.fetched_at).strftime("%Y-%m-%d")
        where = f"{self.source}{f' {self.overview}' if self.overview else ''}, {price_file.league}, read {read}"
        trades = f"{self.counted} trade{'s' if self.counted != 1 else ''} counted that day" if self.counted is not None else ""
        if self.old:
            return f"an old price, the market now too thin: the last market price ({trades}; {where})"
        if self.thin:
            return f"a thin market, not a market price: {trades or 'no traded volume given'} ({where})"
        return f"a market price ({trades}; {where})" if trades else f"a price not judged as a market ({where})"


@dataclass(frozen=True)
class AbsentGood:
    reason: str  # why the good has no price: "not listed by poe.ninja ...", "drop-disabled since 0.3.0"
    kind: str | None = None  # the craft-good kind, when it is one


@dataclass(frozen=True)
class BasePrice:
    """A normal base of one item level, bought on the trade site: its price, where and when it was read, and how many listings
    the price is the mean of (`counted`) out of how many the search found (`listed`); `thin` when the market had too few; `old`
    when the latest search had too few and this is the price last read while the market had enough (OR-8), dated by its read."""

    name: str
    item_level: int
    exalted: float
    source: str  # "pathofexile.com/trade2"
    observed_at: datetime  # timezone-aware, whole seconds
    counted: int
    listed: int
    thin: bool = False
    old: bool = False

    def words(self, league: str) -> str:
        """Where the price comes from, in words, for a plan."""
        market = "a thin market, " if self.thin else "an old price, the market now too thin, " if self.old else ""
        return (
            f"the mean of the cheapest {self.counted} of {self.listed} instant-buyout listings of a normal {self.name} of item "
            f"level {self.item_level} ({market}{self.source}, {league}, read {self.observed_at.strftime(_TIMESTAMP_FORMAT)})"
        )


@dataclass(frozen=True)
class PriceFile:
    league: str
    fetched_at: datetime  # timezone-aware, whole seconds
    exalted_per_divine: float
    exalted_per_chaos: float
    prices: dict[str, PriceEntry] = field(default_factory=dict)
    absent: dict[str, AbsentGood] = field(default_factory=dict)
    bases: dict[tuple[str, int], BasePrice] = field(default_factory=dict)  # by (name, item level)

    def to_divine(self, exalted: float) -> float:
        """An Exalted amount as Divine Orbs, for reports."""
        return exalted / self.exalted_per_divine


def is_price(value: object) -> bool:
    """A real number above zero that is not infinite (a bool is not a number here)."""
    return isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value) and value > 0


def base_price(price_file: PriceFile, name: str, item_level: int) -> BasePrice | None:
    """The price of a normal `name` of exactly `item_level`, or None when the file has none."""
    return price_file.bases.get((name, item_level))


def missing_prices(wanted_names: Iterable[str], price_file: PriceFile) -> list[str]:
    """The wanted names that have no price, sorted and listed once."""
    return sorted({name for name in wanted_names if name not in price_file.prices})


# --- the file on disk -------------------------------------------------------------------------


def price_file_to_json(price_file: PriceFile) -> str:
    """The file's text: sorted, indented JSON with a final newline."""
    document: dict[str, Any] = {
        "unit": UNIT,
        "league": price_file.league,
        "fetched_at": price_file.fetched_at.astimezone(UTC).strftime(_TIMESTAMP_FORMAT),
        "exalted_per_divine": price_file.exalted_per_divine,
        "exalted_per_chaos": price_file.exalted_per_chaos,
        "prices": {name: _entry_to_json(entry) for name, entry in price_file.prices.items()},
        "absent": {name: _absent_to_json(good) for name, good in price_file.absent.items()},
    }
    if price_file.bases:
        document["bases"] = [_base_to_json(price_file.bases[key]) for key in sorted(price_file.bases)]
    return json.dumps(document, sort_keys=True, indent=2, ensure_ascii=False) + "\n"


def write_price_file(path: Path, price_file: PriceFile) -> None:
    """Write the file; the old one is replaced in one step."""
    text = price_file_to_json(price_file)
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temp_name = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(text)
        os.replace(temp_name, path)
    except BaseException:
        Path(temp_name).unlink(missing_ok=True)
        raise


def _entry_to_json(entry: PriceEntry) -> dict[str, Any]:
    return {
        "exalted": entry.exalted,
        "source": entry.source,
        **({"overview": entry.overview} if entry.overview is not None else {}),
        **({"volume": entry.volume} if entry.volume is not None else {}),
        **({"counted": entry.counted} if entry.counted is not None else {}),
        **({"thin": entry.thin} if entry.thin is not None else {}),
        **({"old": True} if entry.old else {}),
        **({"observed_at": entry.observed_at.astimezone(UTC).strftime(_TIMESTAMP_FORMAT)} if entry.observed_at is not None else {}),
    }


def _base_to_json(base: BasePrice) -> dict[str, Any]:
    return {
        "name": base.name,
        "item_level": base.item_level,
        "exalted": base.exalted,
        "source": base.source,
        "observed_at": base.observed_at.astimezone(UTC).strftime(_TIMESTAMP_FORMAT),
        "counted": base.counted,
        "listed": base.listed,
        "thin": base.thin,
        **({"old": True} if base.old else {}),  # written only when set, so a file with no old price reads as before
    }


def _absent_to_json(good: AbsentGood) -> dict[str, Any]:
    return {"reason": good.reason, **({"kind": good.kind} if good.kind is not None else {})}


def load_price_file(path: Path) -> PriceFile:
    """Read and check a price file; a bad file is a `ValueError` naming the file and, for a bad row, the row."""
    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as error:
        raise ValueError(f"{path}: not a UTF-8 text file: {error}") from error
    try:
        document = json.loads(text)
    except json.JSONDecodeError as error:
        raise ValueError(f"{path}: not valid JSON: {error}") from error
    return price_file_from_document(document, str(path))


def price_file_from_document(document: object, where: str) -> PriceFile:
    """The price file of a parsed document; `where` names it in errors."""
    if not isinstance(document, dict):
        raise ValueError(f"{where}: the price file must be a JSON object")
    for key in _KEYS:
        if key not in document:
            raise ValueError(f"{where}: missing key {key!r}")
    if document["unit"] != UNIT:
        raise ValueError(f"{where}: unit must be {UNIT!r} (Exalted Orbs), not {document['unit']!r}")
    league = document["league"]
    if not isinstance(league, str) or not league.strip():
        raise ValueError(f"{where}: league must be a non-empty string")
    fetched_at = _parse_timestamp(document["fetched_at"], where)
    for key in ("exalted_per_divine", "exalted_per_chaos"):
        if not is_price(document[key]):
            raise ValueError(f"{where}: {key} must be a number above zero")
    raw_prices = document["prices"]
    if not isinstance(raw_prices, dict):
        raise ValueError(f"{where}: prices must be an object of name -> price entry")
    prices = {name: _entry_from_json(raw, f"{where}: price {name!r}") for name, raw in raw_prices.items()}
    if EXALTED_ORB in prices and prices[EXALTED_ORB].exalted != 1:
        raise ValueError(f"{where}: price {EXALTED_ORB!r}: the unit is always 1, not {prices[EXALTED_ORB].exalted!r}")
    raw_absent = document.get("absent", {})
    if not isinstance(raw_absent, dict):
        raise ValueError(f"{where}: absent must be an object of name -> reason")
    absent = {name: _absent_from_json(raw, f"{where}: absent {name!r}") for name, raw in raw_absent.items()}
    both = sorted(set(prices) & set(absent))
    if both:
        raise ValueError(f"{where}: price {both[0]!r} is also listed as absent")
    raw_bases = document.get("bases", [])
    if not isinstance(raw_bases, list):
        raise ValueError(f"{where}: bases must be a list of base prices")
    bases: dict[tuple[str, int], BasePrice] = {}
    for index, raw in enumerate(raw_bases):
        base = _base_from_json(raw, f"{where}: base {index}")
        if (base.name, base.item_level) in bases:
            raise ValueError(f"{where}: base {base.name!r} of item level {base.item_level} is listed twice")
        bases[(base.name, base.item_level)] = base
    return PriceFile(
        league, fetched_at, float(document["exalted_per_divine"]), float(document["exalted_per_chaos"]), prices, absent, bases
    )


def _entry_from_json(raw: object, where: str) -> PriceEntry:
    if not isinstance(raw, dict):
        raise ValueError(f"{where} must be an object")
    unknown = sorted(set(raw) - {"exalted", "source", "overview", "volume", "counted", "thin", "old", "observed_at"})
    if unknown:
        raise ValueError(f"{where}: unknown key {unknown[0]!r}")
    if not is_price(raw.get("exalted")):
        raise ValueError(f"{where}: exalted must be a number above zero, not {raw.get('exalted')!r}")
    source = raw.get("source")
    if not isinstance(source, str) or not source.strip():
        raise ValueError(f"{where}: source must be a non-empty string")
    overview = raw.get("overview")
    if overview is not None and (not isinstance(overview, str) or not overview.strip()):
        raise ValueError(f"{where}: overview must be a non-empty string")
    volume = raw.get("volume")
    if volume is not None and not (_is_number(volume) and volume >= 0):
        raise ValueError(f"{where}: volume must be a number, zero or more")
    counted = raw.get("counted")
    if counted is not None and (not isinstance(counted, int) or isinstance(counted, bool) or counted < 0):
        raise ValueError(f"{where}: counted must be a whole number, zero or more")
    thin, old = raw.get("thin"), raw.get("old", False)
    if thin is not None and not isinstance(thin, bool):
        raise ValueError(f"{where}: thin must be true or false")
    if not isinstance(old, bool) or (old and thin is not False):
        raise ValueError(f"{where}: old must be true or false, and an old price is a market price (thin false)")
    observed_at = None if raw.get("observed_at") is None else _parse_timestamp(raw["observed_at"], where, "observed_at")
    if old and observed_at is None:
        raise ValueError(f"{where}: an old price needs the time it was read (observed_at)")
    return PriceEntry(
        float(raw["exalted"]), source, overview, None if volume is None else float(volume), counted, thin, old, observed_at
    )


def _base_from_json(raw: object, where: str) -> BasePrice:
    if not isinstance(raw, dict):
        raise ValueError(f"{where} must be an object")
    keys = {"name", "item_level", "exalted", "source", "observed_at", "counted", "listed", "thin"}
    unknown, missing = sorted(set(raw) - keys - {"old"}), sorted(keys - set(raw))
    if unknown or missing:
        raise ValueError(f"{where}: {'unknown' if unknown else 'missing'} key {(unknown or missing)[0]!r}")
    name = raw["name"]
    if not isinstance(name, str) or not name.strip():
        raise ValueError(f"{where}: name must be a non-empty string")
    if not is_price(raw["exalted"]):
        raise ValueError(f"{where} ({name}): exalted must be a number above zero, not {raw['exalted']!r}")
    if not isinstance(raw["source"], str) or not raw["source"].strip():
        raise ValueError(f"{where} ({name}): source must be a non-empty string")
    for key in ("item_level", "counted", "listed"):
        if not isinstance(raw[key], int) or isinstance(raw[key], bool) or raw[key] < 1:
            raise ValueError(f"{where} ({name}): {key} must be a whole number from 1")
    if raw["counted"] > raw["listed"]:
        raise ValueError(f"{where} ({name}): counted {raw['counted']} listings of {raw['listed']} found")
    if not isinstance(raw["thin"], bool):
        raise ValueError(f"{where} ({name}): thin must be true or false")
    old = raw.get("old", False)
    if not isinstance(old, bool) or (old and raw["thin"]):
        raise ValueError(f"{where} ({name}): old must be true or false, and an old price is not thin")
    observed_at = _parse_timestamp(raw["observed_at"], f"{where} ({name})", "observed_at")
    return BasePrice(
        name, raw["item_level"], float(raw["exalted"]), raw["source"], observed_at, raw["counted"], raw["listed"], raw["thin"], old
    )


def _absent_from_json(raw: object, where: str) -> AbsentGood:
    if not isinstance(raw, dict):
        raise ValueError(f"{where} must be an object")
    reason, kind = raw.get("reason"), raw.get("kind")
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError(f"{where}: reason must be a non-empty string")
    if kind is not None and (not isinstance(kind, str) or not kind.strip()):
        raise ValueError(f"{where}: kind must be a non-empty string")
    return AbsentGood(reason, kind)


def _is_number(value: object) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value)


def _parse_timestamp(value: object, where: str, key: str = "fetched_at") -> datetime:
    try:
        if not isinstance(value, str):
            raise ValueError
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is None:
            raise ValueError
    except ValueError:
        raise ValueError(f"{where}: {key} must be an ISO timestamp with a time zone, got {value!r}") from None
    return parsed.astimezone(UTC)


def counts_by_kind(price_file: PriceFile, kind_of: Callable[[str], str | None]) -> dict[str, int]:
    """Priced goods per kind: `kind_of` gives a name's craft-good kind, or None; such a name counts under its overview type."""
    counts: dict[str, int] = {}
    for name, entry in price_file.prices.items():
        kind = kind_of(name) or f"other ({entry.overview or entry.source})"
        counts[kind] = counts.get(kind, 0) + 1
    return counts
