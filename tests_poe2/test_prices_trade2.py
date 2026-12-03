"""The PoE2 trade client (#1892): the search of a start base on recorded answers, the rate limits, the stop rules, the cache, and
`python -m crafting_system_poe2.prices fetch` filling `bases` with no hand step. Nothing here reaches the network.

Recorded answers: `fixtures/prices/trade2-2026-12-03/answers.json`, pathofexile.com/api/trade2 at 2026-12-03 14:15:59 UTC (Runes of
Aldur, normal Tasalian Greaves of item level 82, status `securable`, sorted by price): 186 listings; the fetch of the ten cheapest
reads 3, 7, 8, 9, 10, 10, 10, 10, 10, 10 Exalted Orbs (four "Exceptional"), so the price is (3 + 7 + 8 + 9 + 10) / 5 = 7.4 Exalted
Orbs. The search answer's rate headers: `5:10:60,15:60:300,30:300:1800,600:21600:3600`, state `1:10:0,...`.
"""

import json
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from crafting_system_poe2.prices import __main__ as cli
from crafting_system_poe2.prices import trade_bases
from crafting_system_poe2.prices.poe_ninja import OVERVIEW_TYPES
from crafting_system_poe2.prices.price_file import BasePrice, PriceFile, load_price_file
from crafting_system_poe2.prices.trade2 import (
    USER_AGENT,
    BudgetExceeded,
    HttpResponse,
    RateLimiter,
    RequestBudget,
    Trade2Client,
    TradeBlocked,
    TradeBusy,
    TradeError,
    TradeRateLimited,
    TradeWaitTooLong,
    parse_rate_limits,
    run_lock,
)
from crafting_system_poe2.prices.trade_bases import (
    START_BASES,
    TRADE_SOURCE,
    base_price_of,
    base_query,
    search_bases,
    trade_searches_from_document,
)
from crafting_system_poe2.targets.reference import REFERENCE_TARGETS

FIXTURES = Path(__file__).parent / "fixtures"
ANSWERS = json.loads((FIXTURES / "prices" / "trade2-2026-12-03" / "answers.json").read_text(encoding="utf-8"))
NINJA = FIXTURES / "prices" / "ninja-2026-12-03"
LEAGUE = "Runes of Aldur"
SEARCHED_AT = datetime(2026, 12, 3, 14, 15, 59, tzinfo=UTC)
RATES = PriceFile(LEAGUE, SEARCHED_AT, 500.0, 50.0)


@pytest.fixture(autouse=True)
def _state_in_tmp(tmp_path, monkeypatch):
    """The fetch command's default state folder is the cache directory's: in these tests, a temporary one."""
    monkeypatch.setenv("CRAFTING_CACHE_DIR", str(tmp_path / "cache-dir"))


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0
        self.slept: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds


def recorded(answers=None):
    """A transport that answers a search and a fetch from the recordings (or from `answers`, in order), keeping each request."""
    sent = []
    queue = list(answers) if answers is not None else None

    def send(request):
        sent.append(request)
        if queue is not None:
            return queue.pop(0)
        kind = "search" if request.method == "POST" else "fetch"
        recording = ANSWERS[kind]
        return HttpResponse(recording["status"], recording["headers"], json.dumps(recording["body"]).encode("utf-8"))

    return send, sent


def client(transport, clock=None, budget=10, max_wait=120.0):
    clock = clock or Clock()
    return Trade2Client(transport, RateLimiter(clock, clock.sleep, max_wait=max_wait), RequestBudget(budget))


# --- one search on recorded answers ------------------------------------------------------------


def test_a_start_base_is_searched_and_its_cheapest_listings_read_in_the_recorded_form():
    transport, sent = recorded()
    found = trade_bases.search_base(client(transport), LEAGUE, "Tasalian Greaves", 82)
    assert [(r.method, r.url.split("?")[0]) for r in sent] == [
        ("POST", "https://www.pathofexile.com/api/trade2/search/poe2/Runes%20of%20Aldur"),
        ("GET", "https://www.pathofexile.com/api/trade2/fetch/" + ",".join(ANSWERS["search"]["body"]["result"][:10])),
    ]
    assert json.loads(sent[0].body) == base_query("Tasalian Greaves", 82)
    assert f"query={ANSWERS['search']['body']['id']}" in sent[1].url
    assert (found["searched_at"], found["total"], len(found["listings"])) == ("2026-12-03T14:15:59Z", 186, 10)
    assert [listing["amount"] for listing in found["listings"]] == [3, 7, 8, 9, 10, 10, 10, 10, 10, 10]
    assert found["listings"][0] == {
        "amount": 3, "currency": "exalted", "type": "~b/o", "item_level": 82, "rarity": "normal",
        "type_line": "Exceptional Tasalian Greaves", "indexed": "2026-11-24T21:45:10Z",
    }  # fmt: skip
    _, (search,) = trade_searches_from_document({"source": TRADE_SOURCE, "league": LEAGUE, "searches": [found]}, LEAGUE, "test")
    price = base_price_of(search, RATES)
    assert price == BasePrice("Tasalian Greaves", 82, 7.4, TRADE_SOURCE, SEARCHED_AT, counted=5, listed=186)


def test_the_query_asks_instant_buyout_a_normal_item_and_the_exact_item_level_cheapest_first():
    query = base_query("Tasalian Greaves", 82)
    assert query["query"]["status"] == {"option": "securable"}  # OR-7: instant buyout, never "and in person"
    assert query["query"]["filters"]["type_filters"]["filters"]["rarity"] == {"option": "normal"}
    assert query["query"]["filters"]["misc_filters"]["filters"]["ilvl"] == {"min": 82, "max": 82}
    assert query["sort"] == {"price": "asc"}


def test_requests_carry_the_generic_client_name_and_no_cookie():
    transport, sent = recorded()
    trade_bases.search_base(client(transport), LEAGUE, "Tasalian Greaves", 82)
    for request in sent:
        assert request.headers["User-Agent"] == USER_AGENT
        assert "Cookie" not in request.headers
    assert not any(word in USER_AGENT.lower() for word in ("crafting", "github", "@", "rasslab"))


def test_the_recorded_listings_name_no_seller():
    text = json.dumps(ANSWERS)
    assert "account" not in text.replace("no seller, account or stash", "") and "stash" not in text.replace("account or stash", "")


# --- rate limits and stop rules ---------------------------------------------------------------


def _headers(state, limits="5:10:60,15:60:300", policy="trade-search-request-limit"):
    return {"x-rate-limit-policy": policy, "x-rate-limit-rules": "Ip", "x-rate-limit-ip": limits, "x-rate-limit-ip-state": state,
            "date": "Thu, 03 Dec 2026 14:15:59 GMT"}  # fmt: skip


def _ok(state, body=None):
    return HttpResponse(200, _headers(state), json.dumps(body or {"id": "q", "total": 0, "result": []}).encode())


def test_the_limits_are_read_from_the_headers():
    policy, windows = parse_rate_limits(ANSWERS["search"]["headers"])
    assert policy == "trade-search-request-limit"
    assert [(w.hits, w.period, w.restricted, w.used) for w in windows] == [
        (5, 10, 60, 1), (15, 60, 300, 1), (30, 300, 1800, 1), (600, 21600, 3600, 4)
    ]  # fmt: skip


def test_the_limiter_waits_a_window_out_one_hit_before_its_limit():
    clock = Clock()
    transport, sent = recorded([_ok("3:10:0,3:60:0"), _ok("4:10:0,4:60:0"), _ok("1:10:0,5:60:0")])
    trade = client(transport, clock)
    trade.search(LEAGUE, {})
    trade.search(LEAGUE, {})  # 3 of 5 used: one more is allowed with no wait
    assert clock.slept == []
    trade.search(LEAGUE, {})  # 4 of 5 used: the margin keeps the last hit, so the 10 s window is waited out
    assert clock.slept == [10.0] and len(sent) == 3


def test_a_restricted_window_is_waited_out_and_a_long_wait_stops_before_sending():
    clock = Clock()
    transport, sent = recorded([_ok("1:10:30,1:60:0"), _ok("1:10:0,1:60:0")])
    trade = client(transport, clock)
    trade.search(LEAGUE, {})
    trade.search(LEAGUE, {})
    assert clock.slept == [30.0]
    transport, sent = recorded([_ok("1:10:600,1:60:0")])
    trade = client(transport, Clock())
    trade.search(LEAGUE, {})
    with pytest.raises(TradeWaitTooLong):
        trade.search(LEAGUE, {})
    assert len(sent) == 1


def test_a_429_stops_the_run_and_the_next_request_waits_the_retry_after():
    clock = Clock()
    refused = HttpResponse(429, {**_headers("6:10:60,1:60:0"), "retry-after": "60"}, b"{}")
    transport, sent = recorded([refused, _ok("1:10:0,1:60:0")])
    trade = client(transport, clock)
    with pytest.raises(TradeRateLimited) as error:
        trade.search(LEAGUE, {})
    assert error.value.retry_after == 60
    trade.search(LEAGUE, {})
    assert clock.slept == [60.0] and len(sent) == 2


@pytest.mark.parametrize(
    "answer",
    [
        HttpResponse(403, {}, b'{"error": {"message": "Forbidden"}}'),
        HttpResponse(401, {}, b"{}"),
        HttpResponse(200, {"cf-mitigated": "challenge"}, b"<html>Just a moment</html>"),
        HttpResponse(503, {}, b"<html><body>Cloudflare</body></html>"),
    ],
)
def test_a_refusal_or_a_challenge_stops_the_run(answer):
    transport, _ = recorded([answer])
    with pytest.raises(TradeBlocked):
        client(transport).search(LEAGUE, {})


def test_a_request_with_no_answer_counts_as_a_hit():
    clock = Clock()
    answers = [_ok("3:10:0,3:60:0")]

    def send(request):
        if not answers:
            raise TradeError("cut off")
        return answers.pop(0)

    trade = client(send, clock)
    trade.search(LEAGUE, {})
    with pytest.raises(TradeError):
        trade.search(LEAGUE, {})  # 3 of 5 used: sent with no wait, no answer, so 4 are counted
    answers.append(_ok("1:10:0,1:60:0"))
    trade.search(LEAGUE, {})
    assert clock.slept == [10.0]


def test_search_and_fetch_keep_the_windows_of_their_own_policies():
    clock = Clock()
    full_search = _ok("4:10:0,4:60:0", {"id": "q", "total": 1, "result": ["a"]})
    fetch = HttpResponse(200, _headers("1:4:0", "12:4:10", "trade-fetch-request-limit"), b'{"result": []}')
    transport, sent = recorded([full_search, fetch, fetch])
    trade = client(transport, clock)
    trade.search(LEAGUE, {})
    trade.fetch(["a"], "q")
    trade.fetch(["a"], "q")  # the search policy is at its margin; the fetch policy is not
    assert clock.slept == [] and len(sent) == 3
    assert trade.limiter.wait_for("search") == 10.0


def test_the_request_budget_refuses_before_sending():
    transport, sent = recorded([_ok("1:10:0,1:60:0")])
    trade = client(transport, budget=1)
    trade.search(LEAGUE, {})
    with pytest.raises(BudgetExceeded):
        trade.search(LEAGUE, {})
    assert len(sent) == 1


# --- the cache and the start bases -------------------------------------------------------------


def _recorded_search(searched_at):
    transport, _ = recorded()
    found = trade_bases.search_base(client(transport), LEAGUE, "Tasalian Greaves", 82)
    found["searched_at"] = searched_at.strftime("%Y-%m-%dT%H:%M:%SZ")
    return trade_searches_from_document({"source": TRADE_SOURCE, "league": LEAGUE, "searches": [found]}, LEAGUE, "t")[1]


def test_a_fresh_cached_search_is_reused_and_a_stale_one_sent_again():
    cached = _recorded_search(SEARCHED_AT)
    transport, sent = recorded()
    document = search_bases(client(transport), LEAGUE, [("Tasalian Greaves", 82)], cached=cached, now=SEARCHED_AT + timedelta(minutes=59))
    assert sent == [] and document["searches"][0]["searched_at"] == "2026-12-03T14:15:59Z"
    search_bases(client(transport), LEAGUE, [("Tasalian Greaves", 82)], cached=cached, now=SEARCHED_AT + timedelta(minutes=61))
    assert len(sent) == 2  # a search and a fetch


def test_every_reference_target_base_is_a_start_base():
    names = json.loads((FIXTURES / "planner" / "repoe" / "base_items.json").read_text(encoding="utf-8"))
    for target in REFERENCE_TARGETS.values():
        assert (names[target.base]["name"], target.item_level) in START_BASES


# --- the fetch command, end to end on recorded answers -----------------------------------------


class _NinjaOpener:
    last_date = datetime(2026, 12, 3, 14, 20, 0, tzinfo=UTC)

    def __call__(self, url):
        kind = next(t for t in OVERVIEW_TYPES if url.endswith(f"type={t}"))
        return json.loads((NINJA / f"{kind}.json").read_text(encoding="utf-8"))


def test_the_fetch_command_fills_bases_from_the_trade_site_with_no_hand_step(tmp_path, monkeypatch, capsys):
    transport, sent = recorded()
    monkeypatch.setattr(cli, "_ninja_opener", _NinjaOpener)
    monkeypatch.setattr(cli, "_trade_client", lambda state_dir: client(transport))
    monkeypatch.setattr(cli.time, "sleep", lambda seconds: None)
    out, raw, cache = tmp_path / "prices.json", tmp_path / "raw", tmp_path / "cache.json"
    assert cli.main(["fetch", "--out", str(out), "--league", LEAGUE, "--raw-dir", str(raw), "--trade-cache", str(cache)]) == 0
    base = load_price_file(out).bases[("Tasalian Greaves", 82)]
    assert (base.exalted, base.source, base.observed_at, base.counted, base.listed) == (7.4, TRADE_SOURCE, SEARCHED_AT, 5, 186)
    assert "Tasalian Greaves, item level 82: 7.4 exalted, mean of 5 of 186 listings" in capsys.readouterr().out
    assert json.loads((raw / "trade-bases.json").read_text(encoding="utf-8")) == json.loads(cache.read_text(encoding="utf-8"))
    assert len(sent) == 2
    # a second run within the hour reads the cache and sends nothing
    assert cli.main(["fetch", "--out", str(out), "--league", LEAGUE, "--trade-cache", str(cache)]) == 0
    assert len(sent) == 2


def test_the_fetch_command_stops_on_a_refusal_with_nothing_written(tmp_path, monkeypatch, capsys):
    transport, _ = recorded([HttpResponse(403, {}, b"{}")])
    monkeypatch.setattr(cli, "_ninja_opener", _NinjaOpener)
    monkeypatch.setattr(cli, "_trade_client", lambda state_dir: client(transport))
    monkeypatch.setattr(cli.time, "sleep", lambda seconds: None)
    out = tmp_path / "prices.json"
    assert cli.main(["fetch", "--out", str(out), "--league", LEAGUE]) == 1
    assert not out.exists() and "refused with HTTP 403" in capsys.readouterr().err


def test_a_previous_file_of_another_league_is_refused_before_any_trade_search(tmp_path, monkeypatch, capsys):
    transport, sent = recorded()
    monkeypatch.setattr(cli, "_ninja_opener", _NinjaOpener)
    monkeypatch.setattr(cli, "_trade_client", lambda state_dir: client(transport))
    monkeypatch.setattr(cli.time, "sleep", lambda seconds: None)
    previous = FIXTURES / "prices" / "prices-2026-12-03.json"
    out = tmp_path / "prices.json"
    assert cli.main(["fetch", "--out", str(out), "--league", "Forbidden Rites", "--previous", str(previous)]) == 1
    assert sent == [] and "one league's prices only" in capsys.readouterr().err


def test_a_base_argument_must_name_an_item_level(capsys):
    with pytest.raises(SystemExit):
        cli.main(["fetch", "--out", "x.json", "--base", "Tasalian Greaves"])
    assert "NAME@ITEM_LEVEL" in capsys.readouterr().err


# --- the limiter's state between runs and the lock (#1899) ---------------------------------------


def stateful(transport, clock, state_file, max_wait=120.0):
    """A client whose limiter keeps its state in `state_file`, as one run of the fetch command builds it."""
    return Trade2Client(transport, RateLimiter(clock, clock.sleep, max_wait=max_wait, state_file=state_file), RequestBudget(10))


def test_a_429_is_remembered_by_the_next_run_which_stops_before_sending(tmp_path):
    clock, state = Clock(), tmp_path / "limits.json"
    refused = HttpResponse(429, {**_headers("6:10:60,1:60:0"), "retry-after": "600"}, b"{}")
    transport, sent = recorded([refused])
    with pytest.raises(TradeRateLimited):
        stateful(transport, clock, state).search(LEAGUE, {})
    clock.now += 5  # a rerun five seconds later, in a new process: a new limiter that reads the file
    transport, sent = recorded([_ok("1:10:0,1:60:0")])
    with pytest.raises(TradeWaitTooLong) as error:
        stateful(transport, clock, state).search(LEAGUE, {})
    assert sent == [] and error.value.wait == 595.0
    clock.now += 535  # 60 s left of the 429's wait: the rerun waits them out, then sends
    stateful(transport, clock, state).search(LEAGUE, {})
    assert clock.slept == [60.0] and len(sent) == 1


def test_a_restriction_and_a_full_window_are_remembered_by_the_next_run(tmp_path):
    clock, state = Clock(), tmp_path / "limits.json"
    transport, _ = recorded([_ok("1:10:0,1:60:1800")])  # the 60 s window restricted for 1800 s
    stateful(transport, clock, state).search(LEAGUE, {})
    clock.now += 100
    assert RateLimiter(clock, clock.sleep, state_file=state).wait_for("search") == 1700.0
    transport, sent = recorded([_ok("1:10:0,1:60:1800")])
    with pytest.raises(TradeWaitTooLong):
        stateful(transport, clock, state).search(LEAGUE, {})
    assert sent == []
    clock, state = Clock(), tmp_path / "full.json"
    transport, _ = recorded([_ok("4:10:0,4:60:0")])  # 4 of 5 used: the margin keeps the last hit
    stateful(transport, clock, state).search(LEAGUE, {})
    clock.now += 3
    transport, sent = recorded([_ok("1:10:0,1:60:0")])
    stateful(transport, clock, state).search(LEAGUE, {})
    assert clock.slept == [7.0] and len(sent) == 1


def test_a_request_with_no_answer_is_remembered_and_the_file_holds_the_windows_with_their_time(tmp_path):
    clock, state = Clock(), tmp_path / "limits.json"
    answers = [_ok("3:10:0,3:60:0")]

    def send(request):
        if not answers:
            raise TradeError("cut off")
        return answers.pop(0)

    trade = stateful(send, clock, state)
    trade.search(LEAGUE, {})
    with pytest.raises(TradeError):
        trade.search(LEAGUE, {})
    document = json.loads(state.read_text(encoding="utf-8"))
    assert document["kinds"] == {"search": "trade-search-request-limit"}
    assert document["windows"]["trade-search-request-limit"] == {"at": 1000.0, "windows": [[5, 10, 60, 4, 0], [15, 60, 300, 4, 0]]}
    assert RateLimiter(clock, clock.sleep, state_file=state).wait_for("search") == 10.0


@pytest.mark.parametrize("text", ["not json", '{"version": 1, "kinds": {}, "windows": {"p": {"at": "x"}}, "blocked_until": {}}'])
def test_a_malformed_state_file_is_read_as_no_state(tmp_path, caplog, text):
    state = tmp_path / "limits.json"
    state.write_text(text, encoding="utf-8")
    clock = Clock()
    assert RateLimiter(clock, clock.sleep, state_file=state).wait_for("search") == 0.0
    assert "malformed" in caplog.text


def test_two_runs_never_overlap(tmp_path):
    lock = tmp_path / "state" / "trade2.lock"
    with run_lock(lock):
        with pytest.raises(TradeBusy), run_lock(lock):
            pass
        held = subprocess.run(
            [sys.executable, "-c", "import sys; from pathlib import Path\n"
             "from crafting_system_poe2.prices.trade2 import TradeBusy, run_lock\n"
             "try:\n    run_lock(Path(sys.argv[1])).__enter__()\nexcept TradeBusy:\n    sys.exit(3)\n", str(lock)],
            check=False,
        )  # fmt: skip
        assert held.returncode == 3  # another process is refused too
    with run_lock(lock):  # freed when the run ends
        pass


def test_a_fetch_started_while_another_runs_stops_with_nothing_sent_or_written(tmp_path, monkeypatch, capsys):
    transport, sent = recorded()
    monkeypatch.setattr(cli, "_ninja_opener", _NinjaOpener)
    monkeypatch.setattr(cli, "_trade_client", lambda state_dir: client(transport))
    monkeypatch.setattr(cli.time, "sleep", lambda seconds: None)
    state, out = tmp_path / "state", tmp_path / "prices.json"
    with run_lock(state / cli.TRADE_LOCK_FILE):
        assert cli.main(["fetch", "--out", str(out), "--league", LEAGUE, "--state-dir", str(state)]) == 1
    assert sent == [] and not out.exists() and "another price fetch holds" in capsys.readouterr().err


def test_a_fetch_rerun_right_after_a_429_sends_nothing(tmp_path, monkeypatch, capsys):
    """The command's own client (the wall clock, the state file in the default state folder), on a fake clock and transport."""
    clock = Clock()
    refused = HttpResponse(429, {**ANSWERS["search"]["headers"], "retry-after": "1800"}, b"{}")
    transport, sent = recorded([refused])
    monkeypatch.setattr(cli, "_ninja_opener", _NinjaOpener)
    monkeypatch.setattr(cli, "urllib_transport", lambda: transport)
    monkeypatch.setattr(cli.time, "time", clock)
    monkeypatch.setattr(cli.time, "sleep", clock.sleep)
    out = tmp_path / "prices.json"
    assert cli.main(["fetch", "--out", str(out), "--league", LEAGUE]) == 1
    assert "HTTP 429" in capsys.readouterr().err and len(sent) == 1
    assert (tmp_path / "cache-dir" / "poe2-prices" / cli.TRADE_STATE_FILE).is_file()
    refused_at = clock.now
    clock.now += 60
    monkeypatch.setattr(cli, "_ninja_opener", lambda: pytest.fail("poe.ninja asked while the trade site still restricts"))
    assert cli.main(["fetch", "--out", str(out), "--league", LEAGUE]) == 1
    left = refused_at + 1800 - clock.now
    assert f"{left:.0f} s of waiting, more than the 120 s allowed" in capsys.readouterr().err
    assert len(sent) == 1 and not out.exists()
