"""poe.ninja's PoE2 exchange overviews, read into a PoE2 price file (copied from PoE1's `poe_ninja.py`, not imported).

One overview per type (`OVERVIEW_TYPES`): `https://poe.ninja/poe2/api/economy/exchange/current/overview?league=<name>&type=<type>`.
Each answers `core` (the primary currency, Divine Orb, and `rates`: Exalted and Chaos Orbs per Divine Orb), `items` (id, name)
and `lines` (id, `primaryValue` in Divine Orbs, `volumePrimaryValue`). poe.ninja has no documented API and no SLA, so the shape is
checked line by line: a malformed line refuses the overview with its type and id named, a line without a price makes its good
absent with a reason, never a price of zero. The transport is an argument (`Opener`), so tests read recorded answers; the real one
is `HttpOpener`. The pause between two requests is an argument too; nothing here reads the clock.

Thin lines (#1842). poe.ninja prices every line it lists, also a line almost nobody trades: on 2026-12-03 Essence of Grounding
stood at 1.00015 Exalted Orbs on a volume of 0.00067 Divine Orbs, a price no market made. Each line is judged by the trades it
rests on, as OR-8 judges a trade search by its listings: a line's volume divided by its price, both in Divine Orbs, is the number
of items traded on the latest day as poe.ninja measures it, and on 305 of the 350 priced lines of 2026-12-03 that number is a whole
number of sixths to within 0.05 (67 lines at exactly one sixth, the least a traded line shows). So one sixth of a price is one counted trade,
`trades_counted` = volume / price x `VOLUME_STEPS`, rounded (why poe.ninja counts in sixths is not documented; the reading is ours).
A line with fewer than `MARKET_TRADES` counted trades, ten as OR-8's ten listings that make a market, or with no volume, is thin
(`PriceEntry.thin`); its price is kept, marked thin, and `kept_prices.with_old_prices` puts the league's last market price in its
place, marked old with its date, when one was read. The Exalted Orb (the unit) and the Divine Orb (the rate) are never thin. The
floor is the rule's, not fitted to a craft: on 2026-12-03 it marks thin 24 of the 32 priced essences, 5 omens, 5 catalysts, 1
bone and 1 currency (Hinekora's Lock), and no orb a plan uses.
"""

import email.utils
import http.client
import json
import math
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from .price_file import AbsentGood, PriceEntry, PriceFile, is_price
from .price_names import CRAFT_GOODS, DIVINE_ORB, EXALTED_ORB, CraftGoods

BASE_URL = "https://poe.ninja/poe2/api"
OVERVIEW_TYPES = (
    "Currency", "Fragments", "Essences", "Runes", "SoulCores", "Idols", "Ritual", "Expedition", "Abyss", "Delirium",
    "UncutGems", "Breach", "Verisium",
)  # fmt: skip
SOURCE = "poe.ninja"
PRIMARY = "divine"
USER_AGENT = "price-fetcher/1.0"  # a generic client name: nothing about the owner or the project goes out (#1838)
TIMEOUT_SECONDS = 30
PAUSE_SECONDS = 1.0  # between two requests, to go easy on the site
SIGNIFICANT_DIGITS = 6
VOLUME_STEPS = 6  # one counted trade is a sixth of the price in the volume (module docstring)
MARKET_TRADES = 10  # fewer counted trades on the latest day: a thin line, not a market price (OR-8's ten listings)

Opener = Callable[[str], Any]  # url -> parsed JSON


class SourceError(Exception):
    """The source failed or answered something this module does not read: HTTP or network error, bad JSON, a changed shape."""


class HttpOpener:
    """The real opener: one GET per call, decoded as JSON; every failure is a `SourceError`.

    It keeps the HTTP `Date` of the last answer (`last_date`), so a fetch is stamped with the server's time and nothing here reads
    the local clock.
    """

    def __init__(self, timeout: float = TIMEOUT_SECONDS) -> None:
        self.timeout = timeout
        self.last_date: datetime | None = None

    def __call__(self, url: str) -> Any:
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                body = response.read()
                stamp = response.headers.get("Date")
        except urllib.error.HTTPError as error:
            raise SourceError(f"HTTP {error.code} from {url}") from error
        except (OSError, http.client.HTTPException) as error:
            raise SourceError(f"cannot reach {url}: {error}") from error
        try:
            parsed = email.utils.parsedate_to_datetime(stamp) if stamp else None
            if parsed is not None and parsed.tzinfo is None:  # "-0000" means UTC with no zone given (RFC 5322)
                parsed = parsed.replace(tzinfo=UTC)
            self.last_date = parsed.astimezone(UTC) if parsed is not None else None
        except (TypeError, ValueError):
            self.last_date = None
        try:
            return json.loads(body.decode("utf-8"))
        except ValueError as error:
            raise SourceError(f"invalid JSON from {url}: {error}") from error


def overview_url(league: str, overview_type: str) -> str:
    query = urllib.parse.urlencode({"league": league, "type": overview_type}, quote_via=urllib.parse.quote)
    return f"{BASE_URL}/economy/exchange/current/overview?{query}"


INDEX_STATE_URL = f"{BASE_URL}/data/index-state"


def indexed_league(index_state: Any) -> str:
    """The one softcore economy league poe.ninja indexes, from its `index-state` answer."""
    leagues = index_state.get("economyLeagues") if isinstance(index_state, dict) else None
    if not isinstance(leagues, list):
        raise SourceError("index-state: no 'economyLeagues' list")
    indexed = [
        league["name"]
        for league in leagues
        if isinstance(league, dict) and league.get("indexed") is True and league.get("hardcore") is False
        and _is_text(league.get("name"))
    ]  # fmt: skip
    if len(indexed) != 1:
        raise SourceError(f"index-state: expected one indexed softcore league, found {indexed!r}")
    return indexed[0]


# --- one overview -------------------------------------------------------------------------------


@dataclass(frozen=True)
class NinjaLine:
    name: str
    divine: float | None  # None: listed with no price
    volume: float | None  # Divine Orbs traded on the latest day; None when the line gives none


@dataclass(frozen=True)
class Overview:
    overview_type: str
    lines: tuple[NinjaLine, ...]
    exalted_per_divine: float
    chaos_per_divine: float


def parse_overview(data: Any, overview_type: str) -> Overview:
    """One overview answer; a changed shape, a wrong unit or a malformed line is a `SourceError` naming the type and the line."""
    where = f"poe.ninja {overview_type}"
    if not isinstance(data, dict):
        raise SourceError(f"{where}: the answer is not an object")
    core, items, lines = data.get("core"), data.get("items"), data.get("lines")
    if not isinstance(core, dict) or not isinstance(items, list) or not isinstance(lines, list):
        raise SourceError(f"{where}: the answer needs a 'core' object and 'items' and 'lines' lists")
    if core.get("primary") != PRIMARY:
        raise SourceError(f"{where}: prices must be in {PRIMARY} (core.primary), not {core.get('primary')!r}")
    rates = core.get("rates")
    if not isinstance(rates, dict) or not is_price(rates.get("exalted")) or not is_price(rates.get("chaos")):
        raise SourceError(f"{where}: core.rates must give exalted and chaos per {PRIMARY} above zero, got {rates!r}")

    names: dict[str, str] = {}
    for position, item in enumerate(items):
        if not isinstance(item, dict) or not _is_text(item.get("id")) or not _is_text(item.get("name")):
            raise SourceError(f"{where}: item {position} must have a text id and name, got {item!r}")
        if item["id"] in names:
            raise SourceError(f"{where}: item id {item['id']!r} is listed twice")
        names[item["id"]] = item["name"]

    parsed = []
    seen = set()
    for position, line in enumerate(lines):
        if not isinstance(line, dict) or not _is_text(line.get("id")):
            raise SourceError(f"{where}: line {position} must be an object with a text id, got {line!r}")
        line_id = line["id"]
        row = f"{where}: line {line_id!r}"
        if line_id not in names:
            raise SourceError(f"{row} has no item")
        if line_id in seen:
            raise SourceError(f"{row} is listed twice")
        seen.add(line_id)
        value = line.get("primaryValue")
        if value is not None and not (_is_number(value) and value >= 0):
            raise SourceError(f"{row}: primaryValue must be a number, zero or more, got {value!r}")
        volume = line.get("volumePrimaryValue")
        if volume is not None and not (_is_number(volume) and volume >= 0):
            raise SourceError(f"{row}: volumePrimaryValue must be a number, zero or more, got {volume!r}")
        divine = float(value) if value else None  # 0 or missing: listed with no price
        parsed.append(NinjaLine(names[line_id], divine, None if volume is None else float(volume)))
    return Overview(overview_type, tuple(parsed), float(rates["exalted"]), float(rates["chaos"]))


def trades_counted(divine: float, volume: float | None) -> int | None:
    """The trades poe.ninja counted on the latest day for a line at `divine` with `volume` (module docstring); None with no volume."""
    if volume is None:
        return None
    steps = volume / divine * VOLUME_STEPS
    if not math.isfinite(steps):  # a finite volume on a tiny price can still overflow: no source counts that many trades
        raise SourceError(f"a volume of {volume!r} Divine Orbs on a price of {divine!r} is not a count of trades")
    return round(steps)


def is_thin(counted: int | None) -> bool:
    """A line with fewer than `MARKET_TRADES` counted trades, or with no volume, is not a market price."""
    return counted is None or counted < MARKET_TRADES


# --- the fetch ----------------------------------------------------------------------------------


def fetch_overviews(
    league: str,
    opener: Opener,
    sleep: Callable[[float], None],
    types: Iterable[str] = OVERVIEW_TYPES,
    pause: float = PAUSE_SECONDS,
) -> dict[str, Any]:
    """The raw answer of each overview type, fetched one after another with `pause` seconds between two."""
    answers: dict[str, Any] = {}
    for position, overview_type in enumerate(types):
        if position:
            sleep(pause)
        answers[overview_type] = opener(overview_url(league, overview_type))
    return answers


def build_price_file(
    answers: Mapping[str, Any], league: str, fetched_at: datetime, goods: CraftGoods = CRAFT_GOODS
) -> PriceFile:
    """The price file of a set of raw overview answers (type -> answer).

    Prices are poe.ninja's Divine values times the snapshot's Exalted-per-Divine rate, kept to `SIGNIFICANT_DIGITS`; the Exalted
    Orb is 1. The rates are the Currency overview's (the first answer's when there is none). A name in two overviews is a
    `SourceError` (deliberate: two prices of one name cannot both be right), and so is a set with no price for the Exalted Orb or
    the Divine Orb (an empty answer, or a league with no market). Every craft good without a price, and every listed line without
    one, is in `absent` with its reason.
    """
    if not answers:
        raise SourceError("no overview answer to build a price file from")
    overviews = [parse_overview(data, overview_type) for overview_type, data in answers.items()]
    rated = next((o for o in overviews if o.overview_type == "Currency"), overviews[0])
    exalted_per_divine = rated.exalted_per_divine
    exalted_per_chaos = _significant(rated.exalted_per_divine / rated.chaos_per_divine)
    day = fetched_at.astimezone(UTC).date().isoformat()

    prices: dict[str, PriceEntry] = {}
    absent: dict[str, AbsentGood] = {}
    where_listed: dict[str, str] = {}
    for overview in overviews:
        for line in overview.lines:
            if line.name in where_listed:
                raise SourceError(f"{line.name!r} is listed in both {where_listed[line.name]} and {overview.overview_type}")
            where_listed[line.name] = overview.overview_type
            if line.divine is None:
                reason = f"listed by {SOURCE} ({overview.overview_type}, {league}, {day}) with no price"
                absent[line.name] = AbsentGood(reason, goods.kind_of(line.name))
                continue
            exalted = 1.0 if line.name == EXALTED_ORB else _significant(line.divine * exalted_per_divine)
            counted = trades_counted(line.divine, line.volume)
            thin = is_thin(counted) and line.name not in (EXALTED_ORB, DIVINE_ORB)  # the unit and the rate are never thin
            prices[line.name] = PriceEntry(exalted, SOURCE, overview.overview_type, line.volume, counted, thin)
    for name in goods.names():
        if name not in where_listed:
            reason = f"not listed by {SOURCE} ({league}, {day})"
            absent[name] = AbsentGood(reason, goods.kind_of(name))
    for name, reason in goods.unobtainable.items():
        if name not in prices:
            absent[name] = AbsentGood(reason)
    unpriced_units = [name for name in (EXALTED_ORB, DIVINE_ORB) if name not in prices]
    if unpriced_units:
        raise SourceError(f"no price for {' or '.join(unpriced_units)} in {league!r}: an empty or wrong-league answer")
    return PriceFile(
        league, fetched_at.astimezone(UTC).replace(microsecond=0), exalted_per_divine, exalted_per_chaos, prices, absent
    )


def _significant(value: float) -> float:
    return float(f"{value:.{SIGNIFICANT_DIGITS}g}")


def _is_number(value: object) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value)


def _is_text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())
