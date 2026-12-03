"""Normal base prices (#1876): the trade-site rule on hand-made listings, the recorded search of reference craft 1's base, and the
price file's `bases` section (its round trip and refusals).

Hand-worked: the recorded search (`fixtures/prices/trade-bases-2026-12-03.json`, pathofexile.com/trade2, Runes of Aldur, 2026-12-03
13:30:38 UTC, status `securable`, normal Tasalian Greaves of item level 82, sorted by price) found 186 listings; the cheapest ten
read are 3, 7, 8, 9, 10, 10, 10, 10, 10, 10 Exalted Orbs. The market has enough (186 >= 10 listings, 10 >= 3 usable), so the price is
the mean of the cheapest five: (3 + 7 + 8 + 9 + 10) / 5 = 7.4 Exalted Orbs.
"""

import copy
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from crafting_system_poe2.prices.price_file import (
    BasePrice,
    PriceFile,
    base_price,
    load_price_file,
    price_file_from_document,
    write_price_file,
)
from crafting_system_poe2.prices.trade_bases import (
    TRADE_SOURCE,
    TradeSearch,
    base_price_of,
    load_trade_searches,
    trade_searches_from_document,
    unpriced_searches,
    with_trade_bases,
)

FIXTURES = Path(__file__).parent / "fixtures" / "prices"
SNAPSHOT = FIXTURES / "prices-2026-12-03.json"
TRADE_BASES = FIXTURES / "trade-bases-2026-12-03.json"
LEAGUE = "Runes of Aldur"
SEARCHED_AT = datetime(2026, 12, 3, 13, 30, 38, tzinfo=UTC)
RATES = PriceFile(LEAGUE, SEARCHED_AT, 500.0, 50.0)  # 500 Exalted a Divine, 50 a Chaos


def listing(amount, currency="exalted", item_level=82, rarity="normal"):
    return {"amount": amount, "currency": currency, "item_level": item_level, "rarity": rarity}


def search(listings, total=None):
    return TradeSearch("Tasalian Greaves", 82, SEARCHED_AT, len(listings) if total is None else total, tuple(listings))


# --- the rule ---------------------------------------------------------------------------------


def test_a_full_market_is_the_mean_of_the_cheapest_five():
    price = base_price_of(search([listing(n) for n in (9, 3, 7, 12, 8, 10, 11, 20, 30, 40)]), RATES)
    assert price == BasePrice("Tasalian Greaves", 82, 7.4, TRADE_SOURCE, SEARCHED_AT, counted=5, listed=10, thin=False)


def test_divine_and_chaos_listings_count_at_the_files_rates():
    price = base_price_of(search([listing(0.01, "divine"), listing(0.1, "chaos"), listing(6)], total=12), RATES)
    assert (price.exalted, price.counted, price.thin) == (pytest.approx((5 + 5 + 6) / 3), 3, False)


def test_fewer_than_ten_listings_is_a_thin_market_priced_at_the_mean_of_them_all():
    price = base_price_of(search([listing(2), listing(4), listing(9)]), RATES)
    assert (price.exalted, price.counted, price.listed, price.thin) == (5, 3, 3, True)
    assert "a thin market" in price.words(LEAGUE)


def test_fewer_than_three_usable_listings_is_thin_however_many_were_found():
    unusable = [listing(1, "mirror"), listing(1, item_level=83), listing(1, rarity="magic"), listing(0), listing(-1)]
    price = base_price_of(search([*unusable, listing(4), listing(6)], total=50), RATES)
    assert (price.exalted, price.counted, price.listed, price.thin) == (5, 2, 50, True)


def test_no_usable_listing_gives_no_price_never_zero():
    assert base_price_of(search([]), RATES) is None
    assert base_price_of(search([listing(1, "mirror")]), RATES) is None
    assert base_price_of(search([listing(1e308, "divine")]), RATES) is None  # too large to count: not infinity


def test_a_searched_at_with_fractions_of_a_second_round_trips(tmp_path):
    document = recorded_document()
    document["searches"][0]["searched_at"] = "2026-12-03T13:30:38.75+00:00"
    _, searches = trade_searches_from_document(document, LEAGUE, "recorded")
    built = with_trade_bases(RATES, TRADE_SOURCE, searches)
    write_price_file(tmp_path / "p.json", built)
    assert load_price_file(tmp_path / "p.json") == built


# --- the recorded search of reference craft 1 -------------------------------------------------


def test_the_recorded_search_prices_the_reference_base_at_the_hand_worked_figure():
    source, searches = load_trade_searches(TRADE_BASES, LEAGUE)
    assert source == TRADE_SOURCE and [(s.name, s.item_level, s.total) for s in searches] == [("Tasalian Greaves", 82, 186)]
    assert [listing["amount"] for listing in searches[0].listings] == [3, 7, 8, 9, 10, 10, 10, 10, 10, 10]
    assert searches[0].listings[0].keys() >= {"amount", "currency", "item_level", "rarity"}
    assert all("account" not in listing and "seller" not in listing for listing in searches[0].listings)  # no seller is recorded
    query = json.loads(TRADE_BASES.read_text(encoding="utf-8"))["searches"][0]["query"]["query"]
    assert query["status"] == {"option": "securable"}  # instant buyout only (OR-7)
    assert query["filters"]["misc_filters"]["filters"]["ilvl"] == {"min": 82, "max": 82}

    snapshot = load_price_file(SNAPSHOT)
    price = base_price(snapshot, "Tasalian Greaves", 82)
    assert price == BasePrice("Tasalian Greaves", 82, 7.4, TRADE_SOURCE, SEARCHED_AT, counted=5, listed=186, thin=False)
    assert base_price(snapshot, "Tasalian Greaves", 81) is None and base_price(snapshot, "Tasalian Greaves", 83) is None
    assert price.words(snapshot.league) == (
        "the mean of the cheapest 5 of 186 instant-buyout listings of a normal Tasalian Greaves of item level 82 "
        "(pathofexile.com/trade2, Runes of Aldur, read 2026-12-03T13:30:38Z)"
    )


def test_a_recorded_search_of_another_league_is_refused():
    with pytest.raises(ValueError, match="'Runes of Aldur' is not the price file's 'Forbidden Rites': one file, one league"):
        load_trade_searches(TRADE_BASES, "Forbidden Rites")


def recorded_document():
    return json.loads(TRADE_BASES.read_text(encoding="utf-8"))


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda d: d.update(source=" "), "source must be a non-empty string"),
        (lambda d: d.update(searches={}), "searches must be a list"),
        (lambda d: d["searches"][0].update(item_level=0), "item_level must be a whole number from 1"),
        (lambda d: d["searches"][0].update(total=True), "total must be a whole number"),
        (lambda d: d["searches"][0].update(total=3), "10 listings read but the search found 3"),
        (lambda d: d["searches"][0].update(listings=[1]), "listings must be a list of objects"),
        (lambda d: d["searches"][0].update(searched_at="2026-12-03T13:30:38"), "searched_at must be an ISO timestamp"),
        (lambda d: d["searches"].append(copy.deepcopy(d["searches"][0])), "Tasalian Greaves of item level 82 is searched twice"),
    ],
)
def test_a_malformed_recorded_search_is_refused(change, message):
    document = recorded_document()
    change(document)
    with pytest.raises(ValueError, match=message):
        trade_searches_from_document(document, LEAGUE, "recorded")


# --- the price file's bases -------------------------------------------------------------------


def test_bases_round_trip_and_a_file_without_them_writes_none(tmp_path):
    snapshot = load_price_file(SNAPSHOT)
    out = tmp_path / "prices.json"
    write_price_file(out, snapshot)
    assert load_price_file(out) == snapshot
    plain = PriceFile(LEAGUE, SEARCHED_AT, 500.0, 50.0)
    write_price_file(out, plain)
    assert "bases" not in json.loads(out.read_text(encoding="utf-8")) and load_price_file(out).bases == {}


def test_a_search_with_no_usable_listing_adds_no_base_and_is_named():
    empty = TradeSearch("Tasalian Greaves", 82, SEARCHED_AT, 0, ())
    assert with_trade_bases(RATES, TRADE_SOURCE, (empty,)).bases == {}
    assert unpriced_searches(RATES, TRADE_SOURCE, (empty,)) == ["Tasalian Greaves, item level 82: no usable listing of 0 found"]


def snapshot_document():
    return json.loads(SNAPSHOT.read_text(encoding="utf-8"))


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda b: b.update(exalted=0), "exalted must be a number above zero"),
        (lambda b: b.update(source=""), "source must be a non-empty string"),
        (lambda b: b.update(counted=200), "counted 200 listings of 186 found"),
        (lambda b: b.update(item_level=1.5), "item_level must be a whole number from 1"),
        (lambda b: b.update(thin="no"), "thin must be true or false"),
        (lambda b: b.update(observed_at="yesterday"), "observed_at must be an ISO timestamp"),
        (lambda b: b.update(extra=1), "unknown key 'extra'"),
        (lambda b: b.pop("observed_at"), "missing key 'observed_at'"),
    ],
)
def test_a_malformed_base_row_is_refused_with_the_row_named(change, message):
    document = snapshot_document()
    change(document["bases"][0])
    with pytest.raises(ValueError, match=message):
        price_file_from_document(document, "file")


def test_a_base_listed_twice_is_refused():
    document = snapshot_document()
    document["bases"].append(dict(document["bases"][0]))
    with pytest.raises(ValueError, match="'Tasalian Greaves' of item level 82 is listed twice"):
        price_file_from_document(document, "file")


# --- the edges of the thin rule and the Exceptional listings (#1895) ----------------------------


def test_nine_listings_found_is_thin_even_with_every_one_usable():
    price = base_price_of(search([listing(n) for n in (2, 4, 6, 8, 10, 12, 14, 16, 18)]), RATES)
    assert (price.exalted, price.counted, price.listed, price.thin) == (10, 9, 9, True)


def test_three_usable_of_ten_found_is_a_market_and_two_is_not():
    unusable = [listing(1, rarity="magic")] * 7
    three = base_price_of(search([*unusable, listing(4), listing(5), listing(9)], total=10), RATES)
    assert (three.exalted, three.counted, three.thin) == (6, 3, False)
    two = base_price_of(search([*unusable[:6], listing(4), listing(5)], total=10), RATES)
    assert (two.exalted, two.counted, two.thin) == (4.5, 2, True)


def test_an_exceptional_listing_counts_as_the_base_and_without_them_the_reference_would_be_8_8():
    exceptional = {**listing(3), "type_line": "Exceptional Tasalian Greaves"}
    plain = [{**listing(n), "type_line": "Tasalian Greaves"} for n in (7, 8, 9, 10)]
    assert base_price_of(search([exceptional, *plain], total=20), RATES).exalted == 7.4
    _, (recorded,) = load_trade_searches(TRADE_BASES, LEAGUE)
    assert sum(item["type_line"].startswith("Exceptional") for item in recorded.listings) == 4
    plain_only = TradeSearch(
        recorded.name, recorded.item_level, recorded.searched_at, recorded.total,
        tuple(item for item in recorded.listings if not item["type_line"].startswith("Exceptional")),
    )  # fmt: skip
    assert base_price_of(plain_only, RATES).exalted == 8.8  # (7 + 8 + 9 + 10 + 10) / 5, the docstring's figure


# --- OR-8's old price: the last read while the market had enough ---------------------------------


EARLIER = datetime(2026, 12, 1, 8, 0, 0, tzinfo=UTC)


def test_a_thin_search_takes_the_last_price_read_while_the_market_had_enough_marked_old():
    earlier = BasePrice("Tasalian Greaves", 82, 6.0, TRADE_SOURCE, EARLIER, counted=5, listed=40)
    price = base_price_of(search([listing(30), listing(40)]), RATES, previous=earlier)
    assert price == BasePrice("Tasalian Greaves", 82, 6.0, TRADE_SOURCE, EARLIER, counted=5, listed=40, old=True)
    assert "an old price" in price.words(LEAGUE) and "2026-12-01" in price.words(LEAGUE)
    assert base_price_of(search([listing(n) for n in range(1, 11)]), RATES, previous=earlier).old is False  # a market: read now


def test_a_thin_earlier_price_is_not_taken_and_a_search_with_no_listing_stays_unpriced():
    thin = BasePrice("Tasalian Greaves", 82, 6.0, TRADE_SOURCE, EARLIER, counted=2, listed=2, thin=True)
    assert base_price_of(search([listing(30), listing(40)]), RATES, previous=thin).thin is True
    earlier = BasePrice("Tasalian Greaves", 82, 6.0, TRADE_SOURCE, EARLIER, counted=5, listed=40)
    assert base_price_of(search([], total=0), RATES, previous=earlier) is None  # no listing at all falls to OR-7
    assert base_price_of(search([listing(1, rarity="magic")]), RATES) is None


def test_listings_with_none_usable_still_take_the_earlier_price_and_are_not_named_unpriced():
    earlier = BasePrice("Tasalian Greaves", 82, 6.0, TRADE_SOURCE, EARLIER, counted=5, listed=40)
    none_usable = search([listing(1, rarity="magic")])
    assert base_price_of(none_usable, RATES, previous=earlier).old is True
    previous = PriceFile(LEAGUE, EARLIER, 500.0, 50.0, bases={("Tasalian Greaves", 82): earlier})
    assert unpriced_searches(RATES, TRADE_SOURCE, (none_usable,), previous) == []
    assert unpriced_searches(RATES, TRADE_SOURCE, (none_usable,)) != []


def test_an_old_price_round_trips_and_a_previous_file_of_another_league_is_refused(tmp_path):
    earlier = BasePrice("Tasalian Greaves", 82, 6.0, TRADE_SOURCE, EARLIER, counted=5, listed=40)
    previous = PriceFile(LEAGUE, EARLIER, 500.0, 50.0, bases={("Tasalian Greaves", 82): earlier})
    priced = with_trade_bases(RATES, TRADE_SOURCE, (search([listing(30)]),), previous)
    path = tmp_path / "prices.json"
    write_price_file(path, priced)
    assert load_price_file(path).bases[("Tasalian Greaves", 82)].old is True
    other = PriceFile("Forbidden Rites", EARLIER, 500.0, 50.0)
    with pytest.raises(ValueError, match="one league's prices only"):
        with_trade_bases(RATES, TRADE_SOURCE, (), other)


def test_an_old_and_thin_base_row_is_refused():
    document = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    document["bases"][0].update(old=True, thin=True)
    with pytest.raises(ValueError, match="an old price is not thin"):
        price_file_from_document(document, "test")
