"""Thin poe.ninja lines (#1842): a line with fewer than ten counted trades is not a market price; the league's last market price
stands in, marked old with its date, else the thin price stays, marked thin (OR-8, as for bases).

Hand-made lines use rates of 500 Exalted Orbs per Divine Orb; a line at 0.02 Divine (10 Exalted Orbs) with a volume of
0.02 / 6 x n Divine has n counted trades (`poe_ninja.VOLUME_STEPS`).
"""

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from crafting_system_poe2.prices import __main__ as cli
from crafting_system_poe2.prices.kept_prices import keep_good_bases, load_kept, with_old_prices
from crafting_system_poe2.prices.poe_ninja import (
    MARKET_TRADES,
    OVERVIEW_TYPES,
    VOLUME_STEPS,
    SourceError,
    build_price_file,
    is_thin,
    trades_counted,
)
from crafting_system_poe2.prices.price_file import PriceEntry, PriceFile, load_price_file, price_file_from_document, write_price_file

FIXTURES = Path(__file__).parent / "fixtures" / "prices"
LEAGUE = "Runes of Aldur"
DAY1 = datetime(2026, 12, 3, 9, 0, 0, tzinfo=UTC)
DAY2 = datetime(2026, 12, 4, 9, 0, 0, tzinfo=UTC)


def answer(*lines: tuple[str, float, float | None]) -> dict:
    """A Currency answer: the Exalted and Divine Orbs well traded, plus (name, divine, volume) lines."""
    rows = [("Exalted Orb", 0.002, 0.0), ("Divine Orb", 1.0, 0.0), *lines]  # the units at no volume: never thin all the same
    return {
        "core": {"primary": "divine", "rates": {"exalted": 500, "chaos": 10}},
        "items": [{"id": name, "name": name} for name, _, _ in rows],
        "lines": [
            {"id": name, "primaryValue": divine, **({"volumePrimaryValue": volume} if volume is not None else {})}
            for name, divine, volume in rows
        ],
    }


def traded(n: int, divine: float = 0.02) -> float:
    return divine / VOLUME_STEPS * n


def entry(exalted: float, *, thin: bool | None, counted: int | None = 12, old=False, at=None) -> PriceEntry:
    return PriceEntry(exalted, "poe.ninja", "Essences", None, counted, thin, old, at)


def prices(goods: dict[str, PriceEntry], at=DAY1, league=LEAGUE) -> PriceFile:
    return PriceFile(league, at, 500.0, 50.0, prices=goods)


# --- the rule ------------------------------------------------------------------------------------


def test_a_line_is_thin_below_ten_counted_trades_or_with_no_volume():
    assert MARKET_TRADES == 10
    assert [trades_counted(0.02, traded(n)) for n in (0, 1, 9, 10, 400)] == [0, 1, 9, 10, 400]
    assert trades_counted(0.02, None) is None
    with pytest.raises(SourceError, match="not a count of trades"):
        trades_counted(1e-300, 1e300)
    assert [is_thin(n) for n in (None, 0, 1, 9, 10, 400)] == [True, True, True, True, False, False]


def test_the_price_file_marks_each_line_and_never_the_units():
    built = build_price_file(
        {"Currency": answer(("Essence A", 0.02, traded(9)), ("Essence B", 0.02, traded(10)), ("Essence C", 0.02, None))},
        LEAGUE,
        DAY1,
    )
    got = {name: (e.exalted, e.counted, e.thin) for name, e in built.prices.items()}
    assert got == {
        "Exalted Orb": (1.0, 0, False),
        "Divine Orb": (500.0, 0, False),
        "Essence A": (10.0, 9, True),  # the price is kept, marked thin: never dropped, never zero
        "Essence B": (10.0, 10, False),
        "Essence C": (10.0, None, True),
    }


def test_the_recorded_snapshot_marks_the_floor_lines_thin_and_the_orbs_a_market():
    snapshot = load_price_file(FIXTURES / "prices-2026-12-03.json")
    grounding = snapshot.prices["Essence of Grounding"]  # 1.00015 Exalted Orbs on 0.00067 Divine: poe.ninja's floor
    assert (grounding.exalted, grounding.counted, grounding.thin) == (1.00015, 2, True)
    alchemy = snapshot.prices["Orb of Alchemy"]
    assert (alchemy.counted, alchemy.thin) == (651, False)
    assert all(e.thin is not None for e in snapshot.prices.values())


# --- the price that stands in ----------------------------------------------------------------------


def test_a_thin_line_takes_the_last_market_price_marked_old_with_its_date():
    previous = prices({"Essence A": entry(4.0, thin=False)})
    now = prices({"Essence A": entry(1.0, thin=True, counted=2), "Essence B": entry(6.0, thin=False)}, at=DAY2)
    got = with_old_prices(now, previous).prices
    assert got["Essence A"] == entry(4.0, thin=False, old=True, at=DAY1)
    assert got["Essence B"] == entry(6.0, thin=False)  # a market line keeps its own price
    assert with_old_prices(now, None) is now


@pytest.mark.parametrize("earlier", [entry(4.0, thin=True, counted=3), entry(4.0, thin=None, counted=None)])
def test_with_no_earlier_market_price_a_thin_line_stays_thin(earlier):
    now = prices({"Essence A": entry(1.0, thin=True, counted=2)}, at=DAY2)
    assert with_old_prices(now, prices({"Essence A": earlier})).prices["Essence A"] == entry(1.0, thin=True, counted=2)
    with pytest.raises(ValueError, match="one league's prices only"):
        with_old_prices(now, prices({}, league="Forbidden Rites"))


def test_only_market_prices_are_kept_and_a_later_one_replaces_the_kept_one():
    day1 = prices({"A": entry(4.0, thin=False), "B": entry(1.0, thin=True), "C": entry(2.0, thin=None)})
    kept = keep_good_bases(None, day1)
    assert kept.prices == {"A": entry(4.0, thin=False, at=DAY1)}
    day2 = prices({"A": entry(4.0, thin=False, old=True, at=DAY1), "B": entry(3.0, thin=False)}, at=DAY2)
    assert keep_good_bases(kept, day2).prices == {"A": entry(4.0, thin=False, at=DAY1), "B": entry(3.0, thin=False, at=DAY2)}
    day3 = prices({"A": entry(5.0, thin=False)}, at=DAY2)
    assert keep_good_bases(kept, day3).prices["A"] == entry(5.0, thin=False, at=DAY2)


# --- the file and the words of a plan ------------------------------------------------------------


def test_the_marks_are_written_and_read_back(tmp_path):
    file = prices({"A": entry(4.0, thin=False, old=True, at=DAY1), "B": entry(1.0, thin=True, counted=2)}, at=DAY2)
    write_price_file(tmp_path / "p.json", file)
    assert load_price_file(tmp_path / "p.json").prices == file.prices


@pytest.mark.parametrize(
    ("row", "message"),
    [
        ({"thin": "no"}, "thin must be true or false"),
        ({"counted": -1}, "counted must be a whole number"),
        ({"old": True, "thin": True, "observed_at": "2026-12-03T09:00:00Z"}, "an old price is a market price"),
        ({"old": True, "thin": False}, "needs the time it was read"),
    ],
)
def test_a_bad_mark_is_refused(row, message):
    document = {
        "unit": "exalted", "league": LEAGUE, "fetched_at": "2026-12-04T09:00:00Z", "exalted_per_divine": 500,
        "exalted_per_chaos": 50, "prices": {"A": {"exalted": 1.0, "source": "poe.ninja", **row}},
    }  # fmt: skip
    with pytest.raises(ValueError, match=message):
        price_file_from_document(document, "test")


def test_a_plan_can_say_which_price_is_a_market_one():
    file = prices({}, at=DAY2)
    assert entry(6.0, thin=False).words(file) == "a market price (12 trades counted that day; poe.ninja Essences, Runes of Aldur, read 2026-12-04)"
    assert entry(1.0, thin=True, counted=1).words(file) == (
        "a thin market, not a market price: 1 trade counted that day (poe.ninja Essences, Runes of Aldur, read 2026-12-04)"
    )
    assert entry(4.0, thin=False, old=True, at=DAY1).words(file) == (
        "an old price, the market now too thin: the last market price (12 trades counted that day; poe.ninja Essences, "
        "Runes of Aldur, read 2026-12-03)"
    )
    assert entry(1.0, thin=None, counted=None).words(file).startswith("a price not judged as a market")


# --- the command, two refreshes ----------------------------------------------------------------------


def test_two_refreshes_give_a_line_that_turned_thin_its_old_price_with_no_hand_step(tmp_path, capsys):
    """Day one, recorded answers: Greater Essence of Abrasion at 41 counted trades. Day two, by hand: the same line at 3 trades
    and a third of the price. The second build prices it at day one's price, marked old with day one's date."""
    state = tmp_path / "state"
    for day, (raw, at) in enumerate(((FIXTURES / "ninja-2026-12-03", "2026-12-03T09:36:30Z"), (tmp_path / "day2", "2026-12-04T09:00:00Z"))):
        if day == 1:
            raw.mkdir()
            for kind in OVERVIEW_TYPES:
                answer_of = json.loads((FIXTURES / "ninja-2026-12-03" / f"{kind}.json").read_text(encoding="utf-8"))
                if kind == "Essences":
                    line = next(row for row in answer_of["lines"] if row["id"] == "greater-essence-of-abrasion")
                    line["primaryValue"] = round(line["primaryValue"] / 3, 8)
                    line["volumePrimaryValue"] = line["primaryValue"] / VOLUME_STEPS * 3
                (raw / f"{kind}.json").write_text(json.dumps(answer_of), encoding="utf-8")
        out = tmp_path / f"prices-{day}.json"
        assert cli.main(["build", str(raw), "--league", LEAGUE, "--fetched-at", at, "--out", str(out), "--state-dir", str(state)]) == 0
    first, second = (load_price_file(tmp_path / f"prices-{day}.json").prices["Greater Essence of Abrasion"] for day in (0, 1))
    assert (first.exalted, first.counted, first.thin, first.old) == (12.1121, 41, False, False)
    assert (second.exalted, second.counted, second.old) == (12.1121, 41, True)
    assert second.observed_at == datetime(2026, 12, 3, 9, 36, 30, tzinfo=UTC)
    out = capsys.readouterr().out
    assert "Greater Essence of Abrasion: an old price, the market now too thin" in out
    day1, day2 = out.split("Runes of Aldur, 2026-12-04T")
    assert "craft goods at a thin price (fewer than 10 trades counted): 36" in day1  # 24 essences, 5 omens, 5 catalysts, ...
    assert "craft goods at a thin price (fewer than 10 trades counted): 36" in day2  # Abrasion is old, not thin
    assert "craft goods at an old price, the market now too thin: 1" in day2
    kept = load_kept(state, LEAGUE, DAY2).prices["Greater Essence of Abrasion"]
    assert (kept.exalted, kept.old, kept.observed_at) == (12.1121, False, second.observed_at)  # day one's, kept with its time
