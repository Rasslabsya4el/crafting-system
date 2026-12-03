"""The last good base prices kept per league between refreshes (#1898): OR-8's old price with no hand step.

Recorded answers: `fixtures/prices/trade2-2026-12-03/answers.json` (Runes of Aldur, normal Tasalian Greaves of item level 82, read
2026-12-03 14:15:59 UTC): 186 listings, the cheapest five 3, 7, 8, 9, 10 Exalted Orbs, so 7.4 Exalted Orbs from a market. The thin
search of the next day is made by hand from them: 2 listings found, at 30 and 40 Exalted Orbs (fewer than 10: OR-8's thin market).
"""

import copy
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from crafting_system_poe2.prices import __main__ as cli
from crafting_system_poe2.prices.kept_prices import KEPT_FILE, keep_good_bases, kept_path, load_kept, update_kept
from crafting_system_poe2.prices.poe_ninja import OVERVIEW_TYPES
from crafting_system_poe2.prices.price_file import BasePrice, PriceFile, load_price_file
from crafting_system_poe2.prices.trade2 import HttpResponse, RateLimiter, RequestBudget, Trade2Client
from crafting_system_poe2.prices.trade_bases import TRADE_SOURCE

FIXTURES = Path(__file__).parent / "fixtures" / "prices"
ANSWERS = json.loads((FIXTURES / "trade2-2026-12-03" / "answers.json").read_text(encoding="utf-8"))
NINJA = FIXTURES / "ninja-2026-12-03"
LEAGUE = "Runes of Aldur"
GREAVES = ("Tasalian Greaves", 82)
READ = datetime(2026, 12, 3, 14, 15, 59, tzinfo=UTC)
LATER = datetime(2026, 12, 4, 10, 0, 0, tzinfo=UTC)


def base(exalted, observed_at, *, thin=False, old=False, name="Tasalian Greaves"):
    listed = 3 if thin else 40
    return BasePrice(name, 82, exalted, TRADE_SOURCE, observed_at, counted=3 if thin else 5, listed=listed, thin=thin, old=old)


def prices(*bases, at=READ, league=LEAGUE):
    return PriceFile(league, at, 500.0, 50.0, bases={(b.name, b.item_level): b for b in bases})


# --- the rule of keeping -----------------------------------------------------------------------


def test_a_market_price_is_kept_and_a_thin_one_never_enters():
    assert keep_good_bases(None, prices(base(9.0, READ, thin=True))) is None
    kept = keep_good_bases(None, prices(base(7.4, READ)))
    assert kept.bases == {GREAVES: base(7.4, READ)} and (kept.prices, kept.absent) == ({}, {})
    assert keep_good_bases(kept, prices(base(30.0, LATER, thin=True), at=LATER)).bases == {GREAVES: base(7.4, READ)}


def test_a_later_market_price_replaces_the_kept_one_and_an_earlier_one_does_not():
    kept = prices(base(7.4, READ))
    assert keep_good_bases(kept, prices(base(6.0, LATER), at=LATER)).bases[GREAVES] == base(6.0, LATER)
    assert keep_good_bases(prices(base(6.0, LATER), at=LATER), kept).bases[GREAVES] == base(6.0, LATER)


def test_an_old_price_carried_over_changes_nothing_and_an_unsearched_base_stays():
    kept = prices(base(7.4, READ), base(2.0, READ, name="Other Boots"))
    folded = keep_good_bases(kept, prices(base(7.4, READ, old=True), at=LATER))
    assert folded.bases == kept.bases and folded.fetched_at == LATER


def test_kept_prices_are_one_leagues(tmp_path):
    with pytest.raises(ValueError, match="one league's prices only"):
        keep_good_bases(prices(base(7.4, READ)), prices(base(7.4, READ), league="Forbidden Rites"))
    update_kept(tmp_path, prices(base(7.4, READ)))
    assert kept_path(tmp_path, LEAGUE) == tmp_path / "Runes%20of%20Aldur" / KEPT_FILE
    assert load_kept(tmp_path, LEAGUE).bases == {GREAVES: base(7.4, READ)}
    assert load_kept(tmp_path, "Forbidden Rites") is None
    for league in ("", ".", ".."):
        with pytest.raises(ValueError, match="not a league name"):
            kept_path(tmp_path, league)


# --- the fetch command, unattended, on recorded answers ------------------------------------------


class _NinjaOpener:
    last_date = datetime(2026, 12, 3, 14, 20, 0, tzinfo=UTC)

    def __call__(self, url):
        kind = next(t for t in OVERVIEW_TYPES if url.endswith(f"type={t}"))
        return json.loads((NINJA / f"{kind}.json").read_text(encoding="utf-8"))


def _answer(recording, body, date):
    return HttpResponse(recording["status"], {**recording["headers"], "date": date}, json.dumps(body).encode("utf-8"))


def _good_answers():
    return [_answer(ANSWERS[kind], ANSWERS[kind]["body"], ANSWERS[kind]["headers"]["date"]) for kind in ("search", "fetch")]


def _thin_answers():
    """The next day's search: 2 listings found, at 30 and 40 Exalted Orbs."""
    found = copy.deepcopy(ANSWERS["fetch"]["body"]["result"][:2])
    for result, amount in zip(found, (30, 40)):
        result["listing"]["price"]["amount"] = amount
    search = {**ANSWERS["search"]["body"], "total": 2, "result": [r["id"] for r in found]}
    date = "Fri, 04 Dec 2026 10:00:00 GMT"
    return [_answer(ANSWERS["search"], search, date), _answer(ANSWERS["fetch"], {"result": found}, date)]


@pytest.fixture
def run(tmp_path, monkeypatch):
    """The fetch command as an unattended refresh runs it: no --previous, no --state-dir, the cache directory configured."""
    monkeypatch.setenv("CRAFTING_CACHE_DIR", str(tmp_path / "cache-dir"))
    monkeypatch.setattr(cli, "_ninja_opener", _NinjaOpener)
    monkeypatch.setattr(cli.time, "sleep", lambda seconds: None)
    out = tmp_path / "prices.json"

    def fetch(answers):
        queue = list(answers)
        clock = iter(range(10_000, 20_000, 100))
        trade = Trade2Client(lambda request: queue.pop(0), RateLimiter(lambda: float(next(clock)), lambda s: None), RequestBudget(10))
        monkeypatch.setattr(cli, "_trade_client", lambda state_dir: trade)
        assert cli.main(["fetch", "--out", str(out), "--league", LEAGUE]) == 0
        assert queue == []
        return load_price_file(out).bases[GREAVES]

    return fetch


def test_a_thin_search_after_a_good_one_gives_the_old_price_with_its_date_with_no_hand_step(run, tmp_path, capsys):
    good = run(_good_answers())
    assert (good.exalted, good.observed_at, good.thin, good.old) == (7.4, READ, False, False)
    kept = tmp_path / "cache-dir" / "poe2-prices" / "Runes%20of%20Aldur" / KEPT_FILE
    assert f"kept in {kept}" in capsys.readouterr().out
    thin = run(_thin_answers())
    assert (thin.exalted, thin.observed_at, thin.counted, thin.listed, thin.old, thin.thin) == (7.4, READ, 5, 186, True, False)
    assert "7.4 exalted, mean of 5 of 186 listings, old price read 2026-12-03" in capsys.readouterr().out
    again = run(_thin_answers())  # thin twice: the kept price is still the one read from a market
    assert (again.exalted, again.observed_at, again.old) == (7.4, READ, True)
    assert load_price_file(kept).bases[GREAVES].old is False


def test_with_nothing_kept_a_thin_search_is_the_thin_mean_and_is_not_kept(run, tmp_path):
    thin = run(_thin_answers())
    assert (thin.exalted, thin.thin, thin.old) == (35.0, True, False)
    assert not (tmp_path / "cache-dir" / "poe2-prices" / "Runes%20of%20Aldur" / KEPT_FILE).exists()


def test_build_keeps_nothing_without_a_state_dir_and_reads_one_given(tmp_path):
    recorded = FIXTURES / "ninja-2026-12-03"
    out, state = tmp_path / "prices.json", tmp_path / "state"
    args = ["build", str(recorded), "--league", LEAGUE, "--fetched-at", "2026-12-03T09:36:30Z", "--out", str(out)]
    assert cli.main([*args, "--trade-bases", str(FIXTURES / "trade-bases-2026-12-03.json")]) == 0
    assert not state.exists()
    assert cli.main([*args, "--trade-bases", str(FIXTURES / "trade-bases-2026-12-03.json"), "--state-dir", str(state)]) == 0
    assert load_kept(state, LEAGUE).bases[GREAVES].exalted == 7.4
