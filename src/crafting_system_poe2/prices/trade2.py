"""The PoE2 trade site's API (`pathofexile.com/api/trade2`): transport, rate limits, request budget and stop rules (#1892).

Copied in idea from PoE1's `crafting_system.prices.trade_http`, never imported (ADR-0066). The API is undocumented; it is read
without a login (no cookie is sent or kept), as the site's own search page reads it. The manners kept toward the site:

- the limits are read from the `X-Rate-Limit-*` headers of every answer, never hard-coded. On 2026-12-03 the site answered
  `trade-search-request-limit` with `Ip` windows `5:10:60,15:60:300,30:300:1800,600:21600:3600` (hits : seconds : seconds
  restricted when broken) and `trade-fetch-request-limit` with `12:4:10,16:12:300,50:300:300,1000:21600:1800`. The `RateLimiter`
  keeps one hit below every window (`margin`) and waits before a request that would use it; only the first request of a policy,
  which teaches it the limits, cannot be regulated. State is kept per policy name (`X-Rate-Limit-Policy`);
- a 429 is not retried: `TradeRateLimited` stops the run, and the limiter makes any next request wait the `Retry-After` time;
- a 401 or 403, a Cloudflare challenge or an HTML page instead of JSON stops the run (`TradeBlocked`): no retry, no bypass;
- a wait longer than `max_wait` stops the run before anything is sent (`TradeWaitTooLong`);
- a hard `RequestBudget` bounds the requests of one run;
- the User-Agent is a generic client name (`USER_AGENT`): nothing about the owner or the project goes out;
- redirects are not followed.

The transport, the clock and the sleep are arguments; `urllib_transport` is the real transport, so tests read recorded answers.
One limiter serves one sequential caller. Its state outlives the process (#1899): given a `state_file`, the limiter reads at start
the latest windows of each policy with the time of their answer, the time a 429 blocks until, and which policy each kind of
request falls under, and writes them again after every answer (and every request lost), so a rerun right after a 429 or a
restriction waits it out, or stops before sending when the wait is over `max_wait`. Times in that file are the clock's, so a
limiter with a `state_file` is given the wall clock (`time.time`), never a per-process one. `run_lock` keeps two runs from
overlapping: a second run that finds the lock held stops (`TradeBusy`) before sending anything; the operating system frees the
lock when its holder ends, however it ends.
"""

import http.client
import json
import logging
import math
import os
import re
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any

_log = logging.getLogger(__name__)

TRADE2_URL = "https://www.pathofexile.com/api/trade2"
REALM = "poe2"
USER_AGENT = "price-fetcher/1.0"  # a generic client name: nothing about the owner or the project goes out
TIMEOUT_SECONDS = 30
MAX_FETCH_IDS = 10  # the site's limit for one fetch call
MIN_BACKOFF = 1.0


class TradeError(Exception):
    """A trade request failed: network, an HTTP error, an unusable answer or a malformed header."""


class TradeBlocked(TradeError):
    """The site refused (401, 403, 429, a Cloudflare challenge, HTML instead of JSON) or asked for too long a wait: the run stops."""


class TradeRateLimited(TradeBlocked):
    """HTTP 429; `retry_after` is the site's `Retry-After` in seconds, or None."""

    def __init__(self, message: str, retry_after: float | None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class TradeWaitTooLong(TradeBlocked):
    """The limiter would wait `wait` seconds, more than its `max_wait`; nothing was sent."""

    def __init__(self, wait: float, max_wait: float) -> None:
        super().__init__(f"the trade site's limits ask for {wait:.0f} s of waiting, more than the {max_wait:.0f} s allowed; stopping")
        self.wait = wait


class TradeBusy(TradeBlocked):
    """Another run holds the lock of the trade client's state (`run_lock`); nothing was sent."""


class BudgetExceeded(TradeError):
    """The run's request budget is used up; the refused request was not sent."""


# --- transport -------------------------------------------------------------------------------


@dataclass(frozen=True)
class HttpRequest:
    method: str
    url: str
    headers: Mapping[str, str] = field(repr=False)
    body: bytes | None = field(default=None, repr=False)


@dataclass(frozen=True)
class HttpResponse:
    """One answer, whatever its status; header names lower-cased by whoever builds it."""

    status: int
    headers: Mapping[str, str]
    body: bytes


Transport = Callable[[HttpRequest], HttpResponse]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


def urllib_transport(timeout: float = TIMEOUT_SECONDS) -> Transport:
    """The real transport: an HTTP error status comes back as an answer; a network failure is a `TradeError` naming the URL.

    No cookie jar: the session cookie the site sets is never sent back."""
    opener = urllib.request.build_opener(_NoRedirect)

    def send(request: HttpRequest) -> HttpResponse:
        wire = urllib.request.Request(request.url, data=request.body, headers=dict(request.headers), method=request.method)
        try:
            try:
                response = opener.open(wire, timeout=timeout)
            except urllib.error.HTTPError as error:
                response = error
            with response:
                headers = {name.lower(): value for name, value in response.headers.items()}
                return HttpResponse(response.status, headers, response.read())
        except (OSError, http.client.HTTPException) as error:
            raise TradeError(f"cannot reach {request.url}: {error}") from error

    return send


# --- budget and rate limits ------------------------------------------------------------------


class RequestBudget:
    """At most `max_requests` requests per run; `spend` is called before each one is sent."""

    def __init__(self, max_requests: int) -> None:
        if max_requests < 1:
            raise ValueError("max_requests must be at least 1")
        self.max_requests = max_requests
        self.used = 0

    def spend(self, what: str) -> None:
        if self.used >= self.max_requests:
            raise BudgetExceeded(f"request budget used up: refused {what!r} after {self.used} requests")
        self.used += 1


@dataclass(frozen=True)
class Window:
    """One window of a rule: the limit (`hits` per `period` s, `restricted` s when broken) and its use in the latest answer."""

    hits: int
    period: int
    restricted: int
    used: int
    restricted_left: int


_TRIPLE = re.compile(r"(\d+):(\d+):(\d+)", re.ASCII)


def _triples(headers: Mapping[str, str], name: str) -> list[tuple[int, int, int]]:
    value = headers.get(name)
    if value is None:
        raise TradeError(f"rate-limit header {name} is missing")
    triples = []
    for part in value.split(","):
        match = _TRIPLE.fullmatch(part.strip())
        if match is None:
            raise TradeError(f"rate-limit header {name} is malformed: {value!r}")
        triples.append((int(match[1]), int(match[2]), int(match[3])))
    return triples


def parse_rate_limits(headers: Mapping[str, str]) -> tuple[str, tuple[Window, ...]] | None:
    """The policy and every window of its rules from `x-rate-limit-*` (lower-cased names), or None with no policy header."""
    policy = headers.get("x-rate-limit-policy")
    if policy is None:
        return None
    rules = headers.get("x-rate-limit-rules")
    if rules is None:
        raise TradeError("rate-limit header x-rate-limit-rules is missing")
    windows: list[Window] = []
    for rule in (part.strip().lower() for part in rules.split(",") if part.strip()):
        limits = _triples(headers, f"x-rate-limit-{rule}")
        states = _triples(headers, f"x-rate-limit-{rule}-state")
        if len(limits) != len(states):
            raise TradeError(f"rate-limit header x-rate-limit-{rule}-state does not match x-rate-limit-{rule}")
        windows += [Window(h, p, r, used, left) for (h, p, r), (used, _, left) in zip(limits, states)]
    return policy, tuple(windows)


def parse_retry_after(headers: Mapping[str, str]) -> float | None:
    """`retry-after` in seconds (a number, or an HTTP date taken against the answer's `date`), or None."""
    value = headers.get("retry-after")
    if value is None:
        return None
    value = value.strip()
    if re.fullmatch(r"\d+(?:\.\d+)?", value, re.ASCII):
        return float(value)
    try:
        when, sent = parsedate_to_datetime(value), parsedate_to_datetime(headers.get("date", ""))
    except (TypeError, ValueError, IndexError, OverflowError):
        return None
    if when.tzinfo is None or sent.tzinfo is None:
        return None
    return max(0.0, (when - sent).total_seconds())


class RateLimiter:
    """Waits so that no window of a policy is used beyond its limit minus `margin`, nor while it is restricted.

    `after(kind, headers, status)` keeps the windows of the answer's policy with the clock time of the answer; `before(kind)` waits
    until every window of the kind's policy allows one more hit: a window whose use reached `hits - margin` (at least 1 allowed)
    is waited out for its whole `period` from that answer, a restricted one for its `restricted_left`, a 429 for its
    `Retry-After` (or `backoff` without it). Simple and on the safe side: the answer arrives after the server counted the request.
    A request sent with no answer (`lost`) counts one more hit in every window. `observed` keeps each policy's limits as first
    seen, and a change is logged. With a `state_file` (module docstring) the state is read at start and written after each change.
    """

    def __init__(self, clock: Callable[[], float], sleep: Callable[[float], None], *, max_wait: float = 120.0,
                 margin: int = 1, backoff: float = 60.0, state_file: Path | None = None) -> None:  # fmt: skip
        self._clock, self._sleep = clock, sleep
        self.max_wait, self.margin, self.backoff = max_wait, margin, backoff
        self.observed: dict[str, tuple[tuple[int, int, int], ...]] = {}
        self._policy_of: dict[str, str] = {}
        self._last: dict[str, tuple[tuple[Window, ...], float]] = {}
        self._blocked_until: dict[str, float] = {}
        self.state_file = state_file
        if state_file is not None:
            self._restore(state_file)

    def allowed(self, window: Window) -> int:
        return max(1, window.hits - self.margin)

    def _key(self, kind: str) -> str:
        return self._policy_of.get(kind, kind)

    def after(self, kind: str, headers: Mapping[str, str], status: int) -> None:
        policy = headers.get("x-rate-limit-policy")
        if policy is not None:
            self._policy_of[kind] = policy
        key = self._key(kind)
        if status == 429:
            retry_after = parse_retry_after(headers)
            wait = max(retry_after if retry_after is not None else self.backoff, MIN_BACKOFF)
            self._blocked_until[key] = self._clock() + wait
            _log.warning("trade2 answered 429 (kind %s, policy %s): the next request waits %.0f s", kind, key, wait)
        try:
            self._keep_windows(headers)
        finally:
            self._save()

    def _keep_windows(self, headers: Mapping[str, str]) -> None:
        parsed = parse_rate_limits(headers)
        if parsed is None:
            return
        policy, windows = parsed
        self._last[policy] = (windows, self._clock())
        limits = tuple((w.hits, w.period, w.restricted) for w in windows)
        if self.observed.get(policy) != limits:
            text = ",".join(f"{h}:{p}:{r}" for h, p, r in limits)
            (_log.info if policy not in self.observed else _log.warning)("trade2 limits of %s: %s", policy, text)
            self.observed[policy] = limits

    def lost(self, kind: str) -> None:
        """A request was sent and no answer came: the site may have counted it, so every window counts one more hit."""
        key = self._key(kind)
        if key in self._last:
            windows, _ = self._last[key]
            self._last[key] = (tuple(Window(w.hits, w.period, w.restricted, w.used + 1, w.restricted_left) for w in windows),
                               self._clock())  # fmt: skip
            self._save()

    def wait_for(self, kind: str) -> float:
        """The seconds to wait before the next request of `kind`; 0 when it may go now."""
        key, now = self._key(kind), self._clock()
        due = 0.0
        if key in self._last:
            windows, at = self._last[key]
            for window in windows:
                if window.restricted_left > 0:
                    due = max(due, at + window.restricted_left)
                elif window.used >= self.allowed(window):
                    due = max(due, at + window.period)
        due = max(due, self._blocked_until.get(key, 0.0))
        return max(0.0, due - now)

    def before(self, kind: str) -> None:
        wait = self.wait_for(kind)
        if wait > self.max_wait:
            raise TradeWaitTooLong(wait, self.max_wait)
        if wait > 0:
            self._sleep(wait)

    # --- the state between runs (#1899) ---

    def state_document(self) -> dict[str, Any]:
        """The state as written to the `state_file`: per policy its latest windows and their time, the 429 blocks, the kinds."""
        return {
            "version": _STATE_VERSION,
            "kinds": dict(sorted(self._policy_of.items())),
            "windows": {
                key: {"at": at, "windows": [[w.hits, w.period, w.restricted, w.used, w.restricted_left] for w in windows]}
                for key, (windows, at) in sorted(self._last.items())
            },
            "blocked_until": dict(sorted(self._blocked_until.items())),
        }

    def _save(self) -> None:
        if self.state_file is None:
            return
        text = json.dumps(self.state_document(), indent=2) + "\n"
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        handle, temp_name = tempfile.mkstemp(dir=self.state_file.parent, prefix=self.state_file.name + ".", suffix=".tmp")
        try:
            with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as stream:
                stream.write(text)
            os.replace(temp_name, self.state_file)
        except BaseException:
            Path(temp_name).unlink(missing_ok=True)
            raise

    def _restore(self, path: Path) -> None:
        """Read the state a run before left; a missing file is no state, an unreadable one is logged and read as no state (the
        first answer teaches the limits again, and a 429 still stops the run)."""
        try:
            text = path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return
        except OSError as error:
            _log.warning("trade2 limiter state %s cannot be read (%s): starting with none", path, error)
            return
        try:
            kinds, last, blocked = _state_from_document(json.loads(text))
        except (ValueError, TypeError) as error:
            _log.warning("trade2 limiter state %s is malformed (%s): starting with none", path, error)
            return
        self._policy_of, self._last, self._blocked_until = kinds, last, blocked


_STATE_VERSION = 1


def _state_from_document(
    document: object,
) -> tuple[dict[str, str], dict[str, tuple[tuple[Window, ...], float]], dict[str, float]]:
    if not isinstance(document, dict) or document.get("version") != _STATE_VERSION:
        raise ValueError(f"not a state of version {_STATE_VERSION}")
    kinds, raw_windows, raw_blocked = document.get("kinds"), document.get("windows"), document.get("blocked_until")
    if not isinstance(kinds, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in kinds.items()):
        raise ValueError("kinds must map a kind to a policy")
    if not isinstance(raw_windows, dict) or not isinstance(raw_blocked, dict):
        raise ValueError("windows and blocked_until must be objects")
    last: dict[str, tuple[tuple[Window, ...], float]] = {}
    for key, entry in raw_windows.items():
        if not isinstance(entry, dict) or not _is_time(entry.get("at")) or not isinstance(entry.get("windows"), list):
            raise ValueError(f"policy {key!r}: at must be a time and windows a list")
        windows = []
        for row in entry["windows"]:
            if not isinstance(row, list) or len(row) != 5 or not all(_is_count(n) for n in row):
                raise ValueError(f"policy {key!r}: a window must be five whole numbers")
            windows.append(Window(*row))
        last[key] = (tuple(windows), float(entry["at"]))
    blocked = {}
    for key, until in raw_blocked.items():
        if not _is_time(until):
            raise ValueError(f"blocked_until of {key!r} must be a time")
        blocked[key] = float(until)
    return dict(kinds), last, blocked


def _is_time(value: object) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value)


def _is_count(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


@contextmanager
def run_lock(path: Path) -> Iterator[None]:
    """Hold the lock file `path` for the block: one run of the trade client at a time. A lock held by another run is `TradeBusy`
    at once, with nothing sent; the lock is the operating system's, so it is freed when its holder ends, however it ends."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a+b") as handle:
        if not _try_lock(handle):
            raise TradeBusy(f"another price fetch holds {path}: two runs of the trade client never overlap; stopping")
        try:
            yield
        finally:
            _unlock(handle)


if sys.platform == "win32":  # pragma: no cover - Windows
    import msvcrt

    def _try_lock(handle: Any) -> bool:
        handle.seek(0)
        try:
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            return False
        return True

    def _unlock(handle: Any) -> None:
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)

else:
    import fcntl

    def _try_lock(handle: Any) -> bool:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return False
        return True

    def _unlock(handle: Any) -> None:
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


# --- the client ------------------------------------------------------------------------------


def _json_object(body: bytes) -> dict | None:
    try:
        parsed = json.loads(body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None
    return parsed if isinstance(parsed, dict) else None


@dataclass
class Trade2Client:
    """A search and a fetch on the PoE2 trade API. Each call spends from the budget, lets the limiter wait, sends, feeds the
    limiter the answer (an error answer too), then applies the stop rules of the module docstring. `last_date` is the HTTP
    `Date` of the latest answer, the site's time, so a search is stamped without reading the local clock."""

    transport: Transport
    limiter: RateLimiter
    budget: RequestBudget
    last_date: datetime | None = None

    def search(self, league: str, body: Mapping[str, Any]) -> dict:
        """POST a query to the league: the answer holds the search `id`, `total` and up to 100 result ids, cheapest first."""
        url = f"{TRADE2_URL}/search/{REALM}/{urllib.parse.quote(league, safe='')}"
        return self._call("search", f"search {league}", "POST", url, json.dumps(body).encode("utf-8"))

    def fetch(self, ids: Sequence[str], search_id: str) -> dict:
        """GET up to 10 listings of a search by their ids."""
        if not 1 <= len(ids) <= MAX_FETCH_IDS:
            raise ValueError(f"fetch takes 1 to {MAX_FETCH_IDS} ids, got {len(ids)}")
        joined = ",".join(urllib.parse.quote(item, safe="") for item in ids)
        url = f"{TRADE2_URL}/fetch/{joined}?query={urllib.parse.quote(search_id, safe='')}&realm={REALM}"
        return self._call("fetch", f"fetch {len(ids)} listings", "GET", url)

    def _call(self, kind: str, what: str, method: str, url: str, body: bytes | None = None) -> dict:
        headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
        if body is not None:
            headers["Content-Type"] = "application/json"
        self.budget.spend(what)
        self.limiter.before(kind)
        try:
            response = self.transport(HttpRequest(method, url, headers, body))
        except TradeError:
            self.limiter.lost(kind)
            raise
        self.limiter.after(kind, response.headers, response.status)
        self.last_date = _http_date(response.headers.get("date"))
        return _classify(response, what)


def _http_date(value: str | None) -> datetime | None:
    try:
        moment = parsedate_to_datetime(value) if value else None
    except (TypeError, ValueError, IndexError, OverflowError):
        return None
    if moment is None:
        return None
    return moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment.astimezone(UTC)


def _classify(response: HttpResponse, what: str) -> dict:
    status = response.status
    if status in (401, 403):
        raise TradeBlocked(f"{what}: refused with HTTP {status} (a login or a Cloudflare check is asked); stopping")
    if status == 429:
        retry_after = parse_retry_after(response.headers)
        asked = f", the site asks to wait {retry_after:.0f} s" if retry_after is not None else ""
        raise TradeRateLimited(f"{what}: HTTP 429, too many requests{asked}; stopping", retry_after)
    parsed = _json_object(response.body)
    if "cf-mitigated" in response.headers or (parsed is None and b"<html" in response.body[:2048].lower()):
        raise TradeBlocked(f"{what}: the site answered with a Cloudflare challenge or an HTML page (HTTP {status}); stopping")
    if 200 <= status < 300:
        if parsed is None:
            raise TradeError(f"{what}: HTTP {status} but the answer is not a JSON object")
        return parsed
    error = parsed.get("error") if parsed else None
    message = error.get("message") if isinstance(error, dict) else None
    return_text = f": {message}" if isinstance(message, str) and message.strip() else ""
    raise TradeError(f"{what}: HTTP {status}{return_text}")
