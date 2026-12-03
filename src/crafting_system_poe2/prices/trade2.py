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
One limiter serves one sequential caller, and its state lives in the process only: a rerun right after a 429 or a restriction is
not held back by it (#1899).
"""

import http.client
import json
import logging
import re
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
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
    seen, and a change is logged.
    """

    def __init__(self, clock: Callable[[], float], sleep: Callable[[float], None], *, max_wait: float = 120.0,
                 margin: int = 1, backoff: float = 60.0) -> None:  # fmt: skip
        self._clock, self._sleep = clock, sleep
        self.max_wait, self.margin, self.backoff = max_wait, margin, backoff
        self.observed: dict[str, tuple[tuple[int, int, int], ...]] = {}
        self._policy_of: dict[str, str] = {}
        self._last: dict[str, tuple[tuple[Window, ...], float]] = {}
        self._blocked_until: dict[str, float] = {}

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
        parsed = parse_rate_limits(headers)
        if parsed is None:
            return
        policy, windows = parsed
        self._last[key] = (windows, self._clock())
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
