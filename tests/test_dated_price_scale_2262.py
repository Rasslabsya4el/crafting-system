"""A price read on another day than the price file's is brought to the file's scale by the Divine Orb (#2262, OR-7, OR-8).

The case: a start item's trade reading of 2026-11-10 (43.8 Chaos) stood beside currency of the 2026-07-31 snapshot unscaled, though the
Divine Orb was 516.2 Chaos on the later day and 176.6 in the snapshot; on the snapshot's scale the start is 43.8 x 176.6 / 516.2 = 14.98
Chaos. The rule (`prices/day_scale.py`): a price whose league and day differ from the file's, and for which the file's `divine_readings`
give the Divine Orb's price on that league and day, enters as read x the file's `chaos_per_divine` / that reading; the page says the day,
the measure and both figures in one line. A price of the file's own day, a day with no reading, and a bulk stand-in already scaled by its
kind's drift (#860, `divided_by`) are unchanged. The numbers below are worked by hand.
"""

import dataclasses
import json

import pytest
from vendor_starts_support import TOY, prices as toy_prices, toy_target

from crafting_system.cli._price_marks import price_uses, use_line
from crafting_system.planner import PlanSettings, plan_target
from crafting_system.prices import PriceEntry, load_price_file, price_marks, write_price_file
from crafting_system.prices.price_file import DivineReading
from crafting_system.prices.price_marks import LATER, RESCALED
from crafting_system.prices.provenance import HAND_SET, HISTORY, TRADE, Provenance
from crafting_system.targets import start_price_key

DAY = "2026-07-31"
LATER_DAY = "2026-11-10"
WORDS = (
    "price read on 2026-11-10 at 43.8 Chaos, brought to the other prices' day (2026-07-31) by the Divine Orb"
    " (516.2 Chaos then, 176.6 Chaos on 2026-07-31): 15 Chaos"
)


def _entry(chaos: float, source: str, provenance: Provenance | None = None, detail: dict | None = None) -> dict:
    out: dict = {"chaos": chaos, "source": source}
    if detail is not None:
        out["detail"] = detail
    if provenance is not None:
        out["provenance"] = {"kind": provenance.kind, "league": provenance.league, "date": provenance.date}
    return out


def _document(readings: list[dict] | None) -> dict:
    document = {
        "unit": "chaos",
        "league": "Allflame",
        "fetched_at": f"{DAY}T00:00:00Z",
        "chaos_per_divine": 176.6,
        "prices": {
            "Chaos Orb": {"chaos": 1, "source": "poe.ninja"},
            "Sorcerer Boots, item level 86-100": _entry(43.8, "trade-api", Provenance(TRADE, "Allflame", LATER_DAY)),
            "Lion Pelt": _entry(20.0, "hand-set", Provenance(HAND_SET, "Allflame", LATER_DAY)),
            "Orb of Alteration": _entry(0.2, "poe.ninja-history", Provenance(HISTORY, "Allflame", DAY)),
            "Murder Boots": _entry(50.0, "trade-api", Provenance(TRADE, "Allflame", "2026-11-12")),  # a day the file has no reading of
            "Hinekora's Lock": _entry(  # a bulk stand-in the snapshot already divided by its kind's rise (#860)
                96198.1, "poe.ninja", Provenance("ninja-exchange", "Allflame", LATER_DAY),
                {"league": "Allflame", "date": LATER_DAY, "reading_chaos": 225589.0, "divided_by": 2.345, "sample": 23, "group": "currency"},
            ),
            "Undated Boots": _entry(7.0, "trade-api", None, {"league": "Allflame", "date": LATER_DAY}),  # a day read from its detail alone
        },
    }
    if readings is not None:
        document["divine_readings"] = readings
    return document


READING = {"league": "Allflame", "date": LATER_DAY, "chaos_per_divine": 516.2, "note": "routes-allflame-2026-11-10.json"}


def _load(tmp_path, readings: list[dict] | None):
    path = tmp_path / "prices.json"
    path.write_text(json.dumps(_document(readings)), encoding="utf-8")
    return load_price_file(path)


def test_a_price_read_on_a_later_day_enters_on_the_file_s_scale_by_the_divine_orb(tmp_path):
    loaded = _load(tmp_path, [READING])

    boots = loaded.prices["Sorcerer Boots, item level 86-100"]
    assert boots.chaos == pytest.approx(43.8 * 176.6 / 516.2) and boots.chaos == pytest.approx(14.9847, abs=1e-4)
    assert loaded.prices["Lion Pelt"].chaos == pytest.approx(20.0 * 176.6 / 516.2)  # a hand-set start is a price of its day like any other
    assert loaded.prices["Undated Boots"].chaos == pytest.approx(7.0 * 176.6 / 516.2)
    assert boots.scaled is not None and boots.scaled.read_chaos == 43.8 and boots.scaled.measure_then == 516.2 and boots.scaled.measure_now == 176.6


def test_a_price_of_the_file_s_own_day_a_day_with_no_reading_and_a_stand_in_already_scaled_are_unchanged(tmp_path):
    loaded = _load(tmp_path, [READING])

    assert loaded.prices["Orb of Alteration"].chaos == 0.2 and loaded.prices["Orb of Alteration"].scaled is None
    assert loaded.prices["Murder Boots"].chaos == 50.0 and loaded.prices["Murder Boots"].scaled is None
    assert loaded.prices["Hinekora's Lock"].chaos == 96198.1 and loaded.prices["Hinekora's Lock"].scaled is None
    murder = price_marks(loaded.prices["Murder Boots"], loaded, 1.0)
    assert [mark.code for mark in murder][:1] == [LATER]  # no reading: the "newer" mark of before, the price as read


def test_a_file_with_no_readings_is_read_as_before(tmp_path):
    """A file with no `divine_readings` block (the shipped week-one files had none before #2262's data PR): every price stays as read."""
    loaded = _load(tmp_path, None)

    assert loaded.prices["Sorcerer Boots, item level 86-100"].chaos == 43.8 and loaded.divine_readings == ()
    (later, *_) = price_marks(loaded.prices["Sorcerer Boots, item level 86-100"], loaded, 1.0)
    assert later.code == LATER and later.reason == "price of 2026-11-10, 102 days newer than the other prices (of 2026-07-31)"


def test_the_mark_says_the_day_the_measure_and_both_figures_in_one_line(tmp_path):
    loaded = _load(tmp_path, [READING])

    marks = price_marks(loaded.prices["Sorcerer Boots, item level 86-100"], loaded, 1.0)
    assert [mark.reason for mark in marks if mark.code == RESCALED] == [WORDS]
    assert LATER not in [mark.code for mark in marks]  # the line replaces the "newer" mark: the price is no longer of another scale
    hand = price_marks(loaded.prices["Lion Pelt"], loaded, 1.0)
    assert [mark.code for mark in hand] == ["hand-set", RESCALED]  # a hand-set price says it too


def test_saving_writes_the_figure_read_so_a_saved_file_is_never_scaled_twice(tmp_path):
    loaded = _load(tmp_path, [READING])
    again = tmp_path / "again.json"
    write_price_file(again, loaded)

    document = json.loads(again.read_text(encoding="utf-8"))
    assert document["prices"]["Sorcerer Boots, item level 86-100"]["chaos"] == 43.8
    assert document["divine_readings"] == [READING]
    reloaded = load_price_file(again)
    assert reloaded.prices["Sorcerer Boots, item level 86-100"].chaos == loaded.prices["Sorcerer Boots, item level 86-100"].chaos


@pytest.mark.parametrize(
    ("reading", "words"),
    [
        ({"league": "Allflame", "date": "2026-11-31", "chaos_per_divine": 516.2}, "date must be an ISO date"),
        ({"league": "Allflame", "date": LATER_DAY, "chaos_per_divine": 0}, "chaos_per_divine must be a number above zero"),
        ({"league": "", "date": LATER_DAY, "chaos_per_divine": 516.2}, "league must be a non-empty string"),
        ({"league": "Allflame", "date": DAY, "chaos_per_divine": 200.0}, "the file's own day"),
    ],
)
def test_a_bad_reading_is_refused_with_its_reason(tmp_path, reading, words):
    with pytest.raises(ValueError, match=words):
        _load(tmp_path, [reading])


def test_two_readings_of_one_league_and_day_are_refused(tmp_path):
    with pytest.raises(ValueError, match="twice"):
        _load(tmp_path, [READING, {**READING, "chaos_per_divine": 500.0}])


# --- through the planner's entry --------------------------------------------------------------------------------------------------


def _goal():
    return toy_target(
        """\
base: Toy Boots
item_level: 86
start_item:
  rarity: rare
  mods: []
start: bought
requirements:
  - family: MovementVelocity
    mod: MovementVelocity5
""",
        methods=None,
    )


def _toy_file(tmp_path, day: str):
    """The toy price file (dated 2026-10-30, 300 Chaos per Divine) with the start bought at 30 Chaos read on `day`, and the Divine Orb at
    900 Chaos on 2026-11-10: a reading three times dearer, so a start of that day is 10 Chaos on the file's scale."""
    goal = _goal()
    base = toy_prices()
    start = PriceEntry(30.0, "hand-set", None, None, Provenance(HAND_SET, "Test", day))
    file = dataclasses.replace(
        base, prices={**base.prices, start_price_key(TOY, goal): start}, divine_readings=(DivineReading("Test", "2026-11-10", 900.0),)
    )
    path = tmp_path / f"toy-{day}.json"
    write_price_file(path, file)
    return goal, load_price_file(path)


def test_through_the_planner_a_later_day_s_start_is_bought_on_the_file_s_scale_and_said_with_its_day_measure_and_figures(tmp_path):
    goal, file = _toy_file(tmp_path, "2026-11-10")

    plan = plan_target(TOY, goal, file, PlanSettings(methods=("chaos-orb",), recipe_starts=False))

    assert plan.start_price.name == start_price_key(TOY, goal) and plan.start_price.chaos == pytest.approx(10.0)
    (line,) = [use_line(use) for use in price_uses(plan, None, solve_uses=False) if use.name == plan.start_price.name]
    assert (
        "price read on 2026-11-10 at 30 Chaos, brought to the other prices' day (2026-10-30) by the Divine Orb"
        " (900 Chaos then, 300 Chaos on 2026-10-30): 10 Chaos"
    ) in line


def test_through_the_planner_a_start_of_the_file_s_own_day_is_unchanged(tmp_path):
    goal, file = _toy_file(tmp_path, "2026-10-30")

    plan = plan_target(TOY, goal, file, PlanSettings(methods=("chaos-orb",), recipe_starts=False))

    assert plan.start_price.chaos == 30.0
    (line,) = [use_line(use) for use in price_uses(plan, None, solve_uses=False) if use.name == plan.start_price.name]
    assert "brought to the other prices' day" not in line


def test_a_rebuilt_snapshot_keeps_its_template_s_divine_readings_so_a_kept_start_is_still_brought_to_scale(tmp_path):
    """A rebuild passes the file itself as its first template (`week_snapshot`, step 4): its hand-set start is kept as read and the readings
    go with it, so the rebuilt file read again gives the same scaled start, never the figure of the later day."""
    from datetime import UTC, date, datetime  # noqa: PLC0415

    from crafting_system.prices import PriceFile  # noqa: PLC0415
    from crafting_system.prices.week_snapshot import DayRow, build_snapshot  # noqa: PLC0415

    start = PriceEntry(43.8, "hand-set", None, None, Provenance(HAND_SET, "Allflame", LATER_DAY))
    template = PriceFile("Allflame", datetime(2026, 7, 31, tzinfo=UTC), 176.6, {"Chaos Orb": PriceEntry(1.0, "poe.ninja"), "Boots": start},
                         divine_readings=(DivineReading("Allflame", LATER_DAY, 516.2),))  # fmt: skip
    rows = {("Allflame", "divine-orb"): [DayRow(date(2026, 7, 31), 176.6, 10000.0)]}
    snapshot, _ = build_snapshot([("t.json", template)], lambda league, slug: rows.get((league, slug), []), "Allflame", date(2026, 7, 24), date(2026, 7, 31), None)
    path = tmp_path / "rebuilt.json"
    write_price_file(path, snapshot)

    assert json.loads(path.read_text(encoding="utf-8"))["prices"]["Boots"]["chaos"] == 43.8
    assert load_price_file(path).prices["Boots"].chaos == pytest.approx(43.8 * 176.6 / 516.2)


# --- the checker's cases: every path a scaled price can take ----------------------------------------------------------------------


def test_a_hand_price_of_the_divine_orb_is_the_file_s_measure_for_its_prices_of_other_days_too(tmp_path):
    """`load_prices`: an override of the Divine Orb changes `chaos_per_divine`; a price of another day follows it (43.8 x 200 / 516.2)."""
    from crafting_system.prices import load_prices  # noqa: PLC0415

    path = tmp_path / "prices.json"
    path.write_text(json.dumps(_document([READING])), encoding="utf-8")
    overrides = tmp_path / "price_overrides.toml"
    overrides.write_text('[prices]\n"Divine Orb" = 200\n', encoding="utf-8")

    boots = load_prices(path, overrides).prices["Sorcerer Boots, item level 86-100"]
    assert boots.chaos == pytest.approx(43.8 * 200 / 516.2) and boots.scaled is not None and boots.scaled.measure_now == 200


def test_an_estimate_is_never_scaled_and_a_previous_league_s_price_with_a_reading_is_and_says_so(tmp_path):
    document = _document([READING, {"league": "Mirage", "date": "2026-03-13", "chaos_per_divine": 150.0}])
    document["prices"]["Guess"] = _entry(30.0, "estimate", Provenance("estimate", "Allflame", LATER_DAY))
    document["prices"]["Old Fossil"] = _entry(6.0, "poe.ninja-previous-league", Provenance("ninja-previous-league", "Mirage", "2026-03-13"))
    path = tmp_path / "prices.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    loaded = load_price_file(path)

    assert loaded.prices["Guess"].chaos == 30.0 and loaded.prices["Guess"].scaled is None
    fossil = loaded.prices["Old Fossil"]
    assert fossil.chaos == pytest.approx(6.0 * 176.6 / 150.0)  # 7.064
    reasons = [mark.reason for mark in price_marks(fossil, loaded, None)]
    assert reasons[0] == "previous league's price (Mirage, 2026-03-13)"
    assert "price read in Mirage on 2026-03-13 at 6 Chaos, brought to the other prices' day (2026-07-31) by the Divine Orb (150 Chaos then, 176.6 Chaos on 2026-07-31): 7.06 Chaos" in reasons


def test_a_recipe_row_follows_its_anchor_and_a_stand_in_s_recipe_row_is_not_scaled(tmp_path):
    """A vendor-recipe row is a third of its anchor, dated with the anchor's day: it is scaled as its anchor is (1.5 = a third of 4.5 read on
    the later day), and left as written where its anchor is a stand-in its kind's rise already scaled (#860)."""
    document = _document([READING])
    document["prices"]["Deafening Essence of Ire"] = _entry(4.5, "trade-api", Provenance(TRADE, "Allflame", LATER_DAY))
    document["prices"]["Shrieking Essence of Ire"] = _entry(
        1.5, "upgrade-recipe", Provenance("upgrade-recipe", "Allflame", LATER_DAY), {"anchor": "Deafening Essence of Ire", "of": "Deafening Essence of Ire", "per": 3, "steps": 1}
    )
    document["prices"]["Shrieking Essence of Lock"] = _entry(
        32066.0, "upgrade-recipe", Provenance("upgrade-recipe", "Allflame", LATER_DAY), {"anchor": "Hinekora's Lock", "of": "Hinekora's Lock", "per": 3, "steps": 1}
    )
    path = tmp_path / "prices.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    loaded = load_price_file(path)

    anchor, row = loaded.prices["Deafening Essence of Ire"], loaded.prices["Shrieking Essence of Ire"]
    assert row.chaos == pytest.approx(anchor.chaos / 3) and row.chaos == pytest.approx(1.5 * 176.6 / 516.2)
    assert loaded.prices["Shrieking Essence of Lock"].chaos == 32066.0


def test_a_refresh_keeps_the_readings_so_a_kept_trade_price_of_another_day_stays_on_the_file_s_scale(tmp_path):
    """`merge_trade_prices`: a re-fetch of poe.ninja keeps the old file's trade prices; it keeps the readings they are measured by too, and
    brings each kept price to the new file's measure from the figure read (43.8 x 200 / 516.2 on a new file of 200 Chaos per Divine)."""
    from datetime import UTC, datetime  # noqa: PLC0415

    from crafting_system.prices import PriceFile  # noqa: PLC0415
    from crafting_system.prices.trade_pricing import merge_trade_prices  # noqa: PLC0415

    old = _load(tmp_path, [READING])
    new = PriceFile("Allflame", datetime(2026, 8, 2, tzinfo=UTC), 200.0, {"Chaos Orb": PriceEntry(1.0, "poe.ninja")})

    merged, _ = merge_trade_prices(new, old)

    boots = merged.prices["Sorcerer Boots, item level 86-100"]
    assert set(old.divine_readings) <= set(merged.divine_readings)  # and the old file's own day beside them
    assert boots.chaos == pytest.approx(43.8 * 200 / 516.2) and boots.scaled is not None and boots.scaled.read_chaos == 43.8


# --- the checker's second round: a refresh, then the recipe, then a save ------------------------------------------------------------


def _essence_file(tmp_path):
    """A file of 2026-07-31 holding a Deafening essence read at 90 Chaos on 2026-11-10 (the Divine Orb at 516.2 that day)."""
    document = _document([READING])
    document["prices"]["Deafening Essence of Greed"] = _entry(90.0, "trade-api", Provenance(TRADE, "Allflame", LATER_DAY))
    path = tmp_path / "essence.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    return load_price_file(path)


def test_a_recipe_row_made_from_a_scaled_anchor_is_saved_as_read_and_read_again_on_the_same_scale(tmp_path):
    """`apply_upgrade_recipe` over a scaled anchor, then a save and a load (the `fetch` command's order): the row is a third of its anchor on
    both sides of the save, 90 / 3 x 176.6 / 516.2 = 10.26, never scaled a second time (the checker's 3.33 against 10)."""
    from crafting_system.prices.essence_recipe import apply_upgrade_recipe  # noqa: PLC0415

    made, _ = apply_upgrade_recipe(_essence_file(tmp_path), ["Shrieking Essence of Greed"])
    path = tmp_path / "saved.json"
    write_price_file(path, made)
    again = load_price_file(path)

    anchor = 90.0 * 176.6 / 516.2
    assert made.prices["Shrieking Essence of Greed"].chaos == pytest.approx(anchor / 3)
    assert again.prices["Deafening Essence of Greed"].chaos == pytest.approx(anchor)
    assert again.prices["Shrieking Essence of Greed"].chaos == pytest.approx(anchor / 3)
    assert json.loads(path.read_text(encoding="utf-8"))["prices"]["Shrieking Essence of Greed"]["chaos"] == pytest.approx(30.0)  # as read


def test_a_refresh_measures_a_kept_price_of_the_old_file_s_own_day_by_that_day_s_divine_orb(tmp_path):
    """A trade price the old file read on its own day (2026-07-31, 176.6 Chaos per Divine), kept by a refresh of 2026-08-07 at 200: the old
    file's own Divine Orb becomes a reading, so 10 Chaos read enters as 10 x 200 / 176.6 = 11.33 and says so."""
    from datetime import UTC, datetime  # noqa: PLC0415

    from crafting_system.prices import PriceFile  # noqa: PLC0415
    from crafting_system.prices.trade_pricing import merge_trade_prices  # noqa: PLC0415

    document = _document(None)
    document["prices"]["Fresh Ring"] = _entry(10.0, "trade-api", Provenance(TRADE, "Allflame", DAY))
    path = tmp_path / "old.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    new = PriceFile("Allflame", datetime(2026, 8, 7, tzinfo=UTC), 200.0, {"Chaos Orb": PriceEntry(1.0, "poe.ninja")})

    merged, _ = merge_trade_prices(new, load_price_file(path))

    assert merged.prices["Fresh Ring"].chaos == pytest.approx(10.0 * 200 / 176.6)
    assert DivineReading("Allflame", DAY, 176.6, "the Divine Orb of the price file this one refreshed") in merged.divine_readings


def test_a_same_day_refresh_drops_a_reading_of_its_own_day_so_the_saved_file_loads(tmp_path):
    """The new file's own league and day is its `chaos_per_divine`: a carried reading of that day (another figure) is left out, never
    written into a file that would then be refused on loading."""
    from datetime import UTC, datetime  # noqa: PLC0415

    from crafting_system.prices import PriceFile  # noqa: PLC0415
    from crafting_system.prices.trade_pricing import merge_trade_prices  # noqa: PLC0415

    old = _load(tmp_path, [READING])
    new = PriceFile("Allflame", datetime(2026, 11, 10, tzinfo=UTC), 520.0, {"Chaos Orb": PriceEntry(1.0, "poe.ninja")})

    merged, _ = merge_trade_prices(new, old)
    path = tmp_path / "same-day.json"
    write_price_file(path, merged)

    assert ("Allflame", LATER_DAY) not in {(each.league, each.date) for each in merged.divine_readings}
    assert load_price_file(path).prices["Sorcerer Boots, item level 86-100"].chaos == 43.8  # of the new file's own day: as read
