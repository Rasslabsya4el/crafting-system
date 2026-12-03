"""poe.ninja's PoE2 overviews into a price file (#1838): the recorded snapshot of 2026-12-03, the fetch with a fake opener, refusals."""

import copy
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from crafting_system_poe2.prices.poe_ninja import (
    INDEX_STATE_URL,
    OVERVIEW_TYPES,
    USER_AGENT,
    SourceError,
    build_price_file,
    fetch_overviews,
    indexed_league,
    overview_url,
    parse_overview,
)
from crafting_system_poe2.prices.price_file import price_file_to_json
from crafting_system_poe2.prices.price_names import CRAFT_GOODS
from crafting_system_poe2.prices.trade_bases import load_trade_searches, with_trade_bases

FIXTURES = Path(__file__).parent / "fixtures" / "prices"
RECORDED = FIXTURES / "ninja-2026-12-03"  # the 13 answers of 2026-12-03, trimmed to the fields read (no images, no sparklines)
TRADE_BASES = FIXTURES / "trade-bases-2026-12-03.json"  # the trade-site search for the base of reference craft 1 (#1876)
SNAPSHOT = FIXTURES / "prices-2026-12-03.json"
LEAGUE = "Runes of Aldur"
FETCHED_AT = datetime(2026, 12, 3, 9, 36, 30, tzinfo=UTC)


def recorded() -> dict[str, object]:
    return {t: json.loads((RECORDED / f"{t}.json").read_text(encoding="utf-8")) for t in OVERVIEW_TYPES}


def tiny(lines: list[dict], items: list[dict] | None = None, primary: str = "divine") -> dict:
    """A hand-made overview answer: rates 500 exalted and 10 chaos per divine."""
    items = items if items is not None else [{"id": line["id"], "name": line["id"].title()} for line in lines]
    return {"core": {"primary": primary, "rates": {"exalted": 500, "chaos": 10}}, "items": items, "lines": lines}


def units(*lines: dict, items: tuple[dict, ...] = ()) -> dict:
    """A Currency answer with the Exalted and Divine Orbs priced, plus `lines` and their `items`."""
    unit_lines = [{"id": "exalted", "primaryValue": 0.002}, {"id": "divine", "primaryValue": 1}]
    unit_items = [{"id": "exalted", "name": "Exalted Orb"}, {"id": "divine", "name": "Divine Orb"}]
    return tiny(unit_lines + list(lines), unit_items + list(items))


# --- the recorded snapshot --------------------------------------------------------------------


def test_recorded_answers_build_the_committed_snapshot_byte_for_byte():
    built = with_trade_bases(build_price_file(recorded(), LEAGUE, FETCHED_AT), *load_trade_searches(TRADE_BASES, LEAGUE))
    assert price_file_to_json(built) == SNAPSHOT.read_text(encoding="utf-8")


def test_recorded_currency_answer_parses_with_its_rates():
    overview = parse_overview(recorded()["Currency"], "Currency")
    assert (overview.exalted_per_divine, overview.chaos_per_divine) == (496.6, 7.5)
    by_name = {line.name: line for line in overview.lines}
    assert by_name["Divine Orb"].divine == 1
    assert by_name["Exalted Orb"].divine == pytest.approx(0.002014)


def test_a_price_is_the_divine_value_times_the_rate_and_the_exalted_orb_is_one():
    built = build_price_file({"Currency": tiny([
        {"id": "exalted", "primaryValue": 0.002014, "volumePrimaryValue": 3},
        {"id": "divine", "primaryValue": 1},
        {"id": "regal", "primaryValue": 0.1},
    ], [{"id": "exalted", "name": "Exalted Orb"}, {"id": "divine", "name": "Divine Orb"},
        {"id": "regal", "name": "Regal Orb"}])}, LEAGUE, FETCHED_AT)  # fmt: skip
    assert built.prices["Exalted Orb"].exalted == 1
    assert built.prices["Exalted Orb"].volume == 3
    assert built.prices["Regal Orb"].exalted == 50
    assert built.prices["Regal Orb"].volume is None
    assert (built.exalted_per_divine, built.exalted_per_chaos) == (500, 50)


# --- goods with no price ------------------------------------------------------------------------


@pytest.mark.parametrize("value", [None, 0])
def test_a_line_with_no_price_makes_the_good_absent_never_zero(value):
    line = {"id": "x"} if value is None else {"id": "x", "primaryValue": value}
    answers = {"Currency": units(), "Essences": tiny([line], [{"id": "x", "name": "Essence of Ruin"}])}
    built = build_price_file(answers, LEAGUE, FETCHED_AT)
    assert "Essence of Ruin" not in built.prices
    assert built.absent["Essence of Ruin"].kind == "essence"
    assert "with no price" in built.absent["Essence of Ruin"].reason


def test_every_craft_good_not_listed_is_absent_with_its_kind_and_reason():
    built = build_price_file({"Currency": units()}, LEAGUE, FETCHED_AT)
    assert set(built.prices) == {"Exalted Orb", "Divine Orb"}
    for name in CRAFT_GOODS.names():
        if name not in built.prices:
            assert built.absent[name].kind == CRAFT_GOODS.kind_of(name)
            assert built.absent[name].reason == "not listed by poe.ninja (Runes of Aldur, 2026-12-03)"
    for name, reason in CRAFT_GOODS.unobtainable.items():
        assert built.absent[name].reason == reason


# --- refusals of an answer ----------------------------------------------------------------------


def test_an_answer_in_another_unit_is_refused():
    with pytest.raises(SourceError, match=r"poe.ninja Currency: prices must be in divine.*'chaos'"):
        parse_overview(tiny([{"id": "a", "primaryValue": 1}], primary="chaos"), "Currency")


@pytest.mark.parametrize(
    ("line", "message"),
    [
        ({"id": "omen-of-light", "primaryValue": "12"}, r"line 'omen-of-light': primaryValue must be a number.*'12'"),
        ({"id": "omen-of-light", "primaryValue": -1}, r"line 'omen-of-light': primaryValue must be a number.*-1"),
        ({"id": "omen-of-light", "primaryValue": 1, "volumePrimaryValue": "x"}, r"line 'omen-of-light': volumePrimaryValue"),
        ({"id": "omen-of-light", "primaryValue": True}, r"line 'omen-of-light': primaryValue"),
    ],
)
def test_a_malformed_line_is_refused_with_the_overview_and_the_line_named(line, message):
    with pytest.raises(SourceError, match=r"poe.ninja Ritual: " + message):
        parse_overview(tiny([line]), "Ritual")


def test_a_line_without_an_item_or_listed_twice_is_refused():
    with pytest.raises(SourceError, match=r"poe.ninja Ritual: line 'b' has no item"):
        parse_overview(tiny([{"id": "b", "primaryValue": 1}], [{"id": "a", "name": "A"}]), "Ritual")
    with pytest.raises(SourceError, match=r"line 'a' is listed twice"):
        parse_overview(tiny([{"id": "a", "primaryValue": 1}, {"id": "a", "primaryValue": 2}], [{"id": "a", "name": "A"}]), "Ritual")
    with pytest.raises(SourceError, match=r"item id 'a' is listed twice"):
        parse_overview(tiny([], [{"id": "a", "name": "A"}, {"id": "a", "name": "B"}]), "Ritual")
    with pytest.raises(SourceError, match=r"poe.ninja Ritual: line 1 must be an object"):
        parse_overview(tiny([{"id": "a"}, "b"], [{"id": "a", "name": "A"}]), "Ritual")


def test_missing_rates_or_shape_is_refused():
    answer = tiny([{"id": "a", "primaryValue": 1}])
    del answer["core"]["rates"]["chaos"]
    with pytest.raises(SourceError, match="core.rates"):
        parse_overview(answer, "Currency")
    with pytest.raises(SourceError, match="'items' and 'lines' lists"):
        parse_overview({"core": {}}, "Currency")


@pytest.mark.parametrize("unit", ["Exalted Orb", "Divine Orb"])
def test_an_answer_set_without_a_unit_price_is_refused(unit):
    answer = units(items=())
    answer["lines"] = [line for line in answer["lines"] if line["id"] != unit.split()[0].lower()]
    with pytest.raises(SourceError, match=f"no price for {unit} in 'Runes of Aldur'"):
        build_price_file({"Currency": answer}, LEAGUE, FETCHED_AT)
    with pytest.raises(SourceError, match="no price for Exalted Orb or Divine Orb"):
        build_price_file({"Currency": tiny([])}, LEAGUE, FETCHED_AT)


def test_a_price_of_an_unobtainable_good_is_kept():
    item = {"id": "rec", "name": "Omen of Recombination"}
    built = build_price_file({"Currency": units(), "Ritual": tiny([{"id": "rec", "primaryValue": 2}], [item])}, LEAGUE, FETCHED_AT)
    assert built.prices["Omen of Recombination"].exalted == 1000
    assert "Omen of Recombination" not in built.absent


def test_a_name_in_two_overviews_is_refused():
    answers = {"Currency": tiny([{"id": "a", "primaryValue": 1}]), "Ritual": tiny([{"id": "a", "primaryValue": 2}])}
    with pytest.raises(SourceError, match=r"'A' is listed in both Currency and Ritual"):
        build_price_file(answers, LEAGUE, FETCHED_AT)


# --- the fetch ----------------------------------------------------------------------------------


def test_fetch_reads_each_type_through_the_opener_with_a_pause_between_two():
    answers = recorded()
    asked, slept = [], []

    def opener(url):
        asked.append(url)
        return copy.deepcopy(answers[url.rsplit("type=", 1)[1]])

    fetched = fetch_overviews(LEAGUE, opener, slept.append)
    assert asked == [overview_url(LEAGUE, t) for t in OVERVIEW_TYPES]
    assert asked[0] == "https://poe.ninja/poe2/api/economy/exchange/current/overview?league=Runes%20of%20Aldur&type=Currency"
    assert slept == [1.0] * (len(OVERVIEW_TYPES) - 1)
    assert fetched == answers


def test_the_indexed_league_comes_from_index_state():
    state = {"economyLeagues": [
        {"name": "Forbidden Rites", "indexed": False, "hardcore": False},
        {"name": "Runes of Aldur", "indexed": True, "hardcore": False},
        {"name": "HC Runes of Aldur", "indexed": True, "hardcore": True},
    ]}  # fmt: skip
    assert indexed_league(state) == "Runes of Aldur"
    assert INDEX_STATE_URL == "https://poe.ninja/poe2/api/data/index-state"
    with pytest.raises(SourceError, match="expected one indexed softcore league"):
        indexed_league({"economyLeagues": []})


def test_the_client_name_is_generic():
    assert "crafting" not in USER_AGENT.lower() and "github" not in USER_AGENT.lower()


def test_the_build_command_writes_the_snapshot_and_names_the_goods_with_no_price(tmp_path, capsys):
    from crafting_system_poe2.prices.__main__ import main  # noqa: PLC0415

    out = tmp_path / "prices.json"
    args = ["build", str(RECORDED), "--league", LEAGUE, "--fetched-at", "2026-12-03T09:36:30Z", "--out", str(out)]
    assert main([*args, "--trade-bases", str(TRADE_BASES)]) == 0
    assert out.read_text(encoding="utf-8") == SNAPSHOT.read_text(encoding="utf-8")
    printed = capsys.readouterr().out
    assert "  essence: 32 of 82" in printed
    assert "craft goods with no price: 57" in printed
    assert "  bone: Gnawed Rib (not listed by poe.ninja (Runes of Aldur, 2026-12-03))" in printed
    assert "unobtainable, never priced: 10" in printed
    assert "normal bases: 1\n  Tasalian Greaves, item level 82: 7.4 exalted" in printed


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (["build", "MISSING", "--league", LEAGUE, "--fetched-at", "2026-12-03T09:36:30Z"], "error: "),
        (["build", str(RECORDED), "--league", LEAGUE, "--fetched-at", "garbage"], "--fetched-at must be an ISO timestamp"),
        (
            ["build", str(RECORDED), "--league", "Forbidden Rites", "--fetched-at", "2026-12-03T09:36:30Z", "--trade-bases",
             str(TRADE_BASES)],
            "is not the price file's 'Forbidden Rites': one file, one league",
        ),
    ],
)
def test_the_build_command_reports_bad_input_without_a_traceback(tmp_path, capsys, args, message):
    from crafting_system_poe2.prices.__main__ import main  # noqa: PLC0415

    args = [str(tmp_path / "missing") if a == "MISSING" else a for a in args] + ["--out", str(tmp_path / "p.json")]
    try:
        code = main(args)
    except SystemExit as exit_:  # argparse's error
        code = exit_.code
    assert code != 0
    assert message in capsys.readouterr().err
    assert not (tmp_path / "p.json").exists()


class _Answer:
    def __init__(self, body: bytes, date: str | None):
        self.body, self.headers = body, ({"Date": date} if date else {})

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def read(self):
        return self.body


def test_the_real_opener_sends_the_generic_name_and_keeps_the_server_date(monkeypatch):
    import urllib.error  # noqa: PLC0415

    from crafting_system_poe2.prices import poe_ninja  # noqa: PLC0415

    sent = []

    def urlopen(request, timeout):
        sent.append((request.get_header("User-agent"), timeout))
        return _Answer(b'{"a": 1}', "Thu, 03 Dec 2026 09:36:30 GMT")

    monkeypatch.setattr(poe_ninja.urllib.request, "urlopen", urlopen)
    opener = poe_ninja.HttpOpener()
    assert opener("https://example.invalid/x") == {"a": 1}
    assert sent == [(USER_AGENT, poe_ninja.TIMEOUT_SECONDS)]
    assert opener.last_date == FETCHED_AT

    monkeypatch.setattr(poe_ninja.urllib.request, "urlopen", lambda request, timeout: _Answer(b"{}", "Thu, 03 Dec 2026 09:36:30 -0000"))
    opener("https://example.invalid/x")
    assert opener.last_date == FETCHED_AT

    monkeypatch.setattr(poe_ninja.urllib.request, "urlopen", lambda request, timeout: _Answer(b"<html>", None))
    with pytest.raises(SourceError, match="invalid JSON"):
        opener("https://example.invalid/x")
    assert opener.last_date is None

    def refused(request, timeout):
        raise urllib.error.HTTPError(request.full_url, 403, "Forbidden", {}, None)

    monkeypatch.setattr(poe_ninja.urllib.request, "urlopen", refused)
    with pytest.raises(SourceError, match="HTTP 403"):
        opener("https://example.invalid/x")


# --- the fetch command through the real opener, its network patched (#1843) ---------------------------------------------------


def _served(monkeypatch, date: str | None) -> list[str]:
    """Patch `urlopen` to serve poe.ninja's index-state and the 13 recorded answers, each with `date`; returns the URLs asked."""
    from crafting_system_poe2.prices import poe_ninja  # noqa: PLC0415
    from crafting_system_poe2.prices import __main__ as cli  # noqa: PLC0415

    state = {"economyLeagues": [{"name": LEAGUE, "indexed": True, "hardcore": False}]}
    asked: list[str] = []

    def urlopen(request, timeout):
        asked.append(request.full_url)
        if request.full_url == INDEX_STATE_URL:
            return _Answer(json.dumps(state).encode(), date)
        (kind,) = [t for t in OVERVIEW_TYPES if request.full_url == overview_url(LEAGUE, t)]
        return _Answer((RECORDED / f"{kind}.json").read_bytes(), date)

    monkeypatch.setattr(poe_ninja.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(cli.time, "sleep", lambda seconds: None)
    return asked


def test_the_fetch_command_asks_the_indexed_league_and_writes_what_build_writes(tmp_path, monkeypatch, capsys):
    """`fetch` with no --league, through `HttpOpener`: it asks index-state, then every overview of that league; it saves each raw
    answer, stamps the file with the server's Date, and writes the very file `build` makes of the same answers."""
    from crafting_system_poe2.prices.__main__ import main  # noqa: PLC0415

    asked = _served(monkeypatch, "Thu, 03 Dec 2026 09:36:30 GMT")
    out, raw, state = tmp_path / "prices.json", tmp_path / "raw", tmp_path / "state"
    args = ["fetch", "--out", str(out), "--raw-dir", str(raw), "--trade-bases", str(TRADE_BASES), "--state-dir", str(state)]
    assert main(args) == 0
    assert asked == [INDEX_STATE_URL, *(overview_url(LEAGUE, t) for t in OVERVIEW_TYPES)]
    assert out.read_text(encoding="utf-8") == SNAPSHOT.read_text(encoding="utf-8")
    assert {t: json.loads((raw / f"{t}.json").read_text(encoding="utf-8")) for t in OVERVIEW_TYPES} == recorded()
    assert "Runes of Aldur, 2026-12-03T09:36:30+00:00" in capsys.readouterr().out
    rebuilt = tmp_path / "rebuilt.json"
    build = ["build", str(raw), "--league", LEAGUE, "--fetched-at", "2026-12-03T09:36:30Z", "--out", str(rebuilt)]
    assert main([*build, "--trade-bases", str(TRADE_BASES)]) == 0
    assert rebuilt.read_text(encoding="utf-8") == out.read_text(encoding="utf-8")


def test_the_fetch_command_stops_with_nothing_written_when_the_server_gives_no_date(tmp_path, monkeypatch, capsys):
    from crafting_system_poe2.prices.__main__ import main  # noqa: PLC0415

    _served(monkeypatch, None)
    out = tmp_path / "prices.json"
    args = ["fetch", "--out", str(out), "--league", LEAGUE, "--trade-bases", str(TRADE_BASES), "--state-dir", str(tmp_path / "state")]
    assert main(args) == 1
    assert not out.exists()
    assert "carried no HTTP Date header" in capsys.readouterr().err


def test_no_name_of_the_recorded_answers_is_listed_in_two_overviews():
    """`build_price_file` refuses a name listed in two overviews (two prices of one name cannot both be right). poe.ninja's
    overviews of 0.5 (recorded 2026-12-03) list none twice, so the refusal stops no fetch today; were 1.0's to repeat one, the fetch
    stops naming both overviews, its raw answers already saved (--raw-dir). The refusal is kept (#1843): no data of 1.0 asks
    for another choice."""
    seen: dict[str, str] = {}
    for overview_type, answer in recorded().items():
        for item in answer["items"]:
            assert seen.setdefault(item["name"], overview_type) == overview_type, item["name"]
