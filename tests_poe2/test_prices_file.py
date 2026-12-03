"""The PoE2 price file (#1838): the committed snapshot loads, a wrong unit and a malformed row are refused with the row named."""

import json
from pathlib import Path

import pytest

from crafting_system_poe2.prices.price_file import (
    UNIT,
    load_price_file,
    missing_prices,
    price_file_from_document,
    write_price_file,
)
from crafting_system_poe2.prices.price_names import CRAFT_GOODS, KINDS, parse_craft_goods

SNAPSHOT = Path(__file__).parent / "fixtures" / "prices" / "prices-2026-12-03.json"


def minimal() -> dict:
    return {
        "unit": "exalted",
        "league": "Runes of Aldur",
        "fetched_at": "2026-12-03T09:36:30Z",
        "exalted_per_divine": 496.6,
        "exalted_per_chaos": 66.2133,
        "prices": {
            "Exalted Orb": {"exalted": 1, "source": "poe.ninja"},
            "Omen of Light": {"exalted": 5527.16, "source": "poe.ninja", "overview": "Ritual", "volume": 786.5},
        },
        "absent": {"Essence of Ruin": {"reason": "not listed by poe.ninja", "kind": "essence"}},
    }


# --- the committed snapshot -------------------------------------------------------------------


def test_the_committed_snapshot_loads():
    snapshot = load_price_file(SNAPSHOT)
    assert snapshot.league == "Runes of Aldur"
    assert snapshot.fetched_at.isoformat() == "2026-12-03T09:36:30+00:00"
    assert (snapshot.exalted_per_divine, snapshot.exalted_per_chaos) == (496.6, 66.2133)
    assert snapshot.prices["Exalted Orb"].exalted == 1
    assert snapshot.prices["Divine Orb"].exalted == 496.6
    assert snapshot.to_divine(993.2) == 2


def test_the_snapshot_prices_or_explains_every_craft_good():
    snapshot = load_price_file(SNAPSHOT)
    counts = {kind: sum(name in snapshot.prices for name in CRAFT_GOODS.by_kind[kind]) for kind in KINDS}
    assert counts == {"currency": 22, "essence": 32, "omen": 23, "bone": 9, "catalyst": 21}
    for name in CRAFT_GOODS.names():
        assert (name in snapshot.prices) != (name in snapshot.absent), name
        if name in snapshot.absent:
            assert snapshot.absent[name].kind == CRAFT_GOODS.kind_of(name)
    assert all(name in snapshot.absent for name in CRAFT_GOODS.unobtainable)
    assert all(entry.exalted > 0 for entry in snapshot.prices.values())
    assert missing_prices(["Fracturing Orb", "Gnawed Rib", "Gnawed Rib"], snapshot) == ["Gnawed Rib"]


def test_a_written_file_loads_back_the_same(tmp_path):
    loaded = price_file_from_document(minimal(), "minimal")
    path = tmp_path / "prices.json"
    write_price_file(path, loaded)
    assert load_price_file(path) == loaded
    assert json.loads(path.read_text(encoding="utf-8"))["unit"] == UNIT


# --- refusals ---------------------------------------------------------------------------------


def test_a_file_in_another_unit_is_refused():
    document = minimal() | {"unit": "chaos"}
    with pytest.raises(ValueError, match=r"unit must be 'exalted' \(Exalted Orbs\), not 'chaos'"):
        price_file_from_document(document, "file.json")


@pytest.mark.parametrize(
    ("row", "message"),
    [
        ({"exalted": 0, "source": "poe.ninja"}, r"price 'Omen of Light': exalted must be a number above zero, not 0"),
        ({"exalted": "5", "source": "poe.ninja"}, r"price 'Omen of Light': exalted must be a number above zero"),
        ({"exalted": 5}, r"price 'Omen of Light': source must be a non-empty string"),
        ({"exalted": 5, "source": "x", "volume": -1}, r"price 'Omen of Light': volume must be a number"),
        ({"exalted": 5, "source": "x", "chaos": 3}, r"price 'Omen of Light': unknown key 'chaos'"),
        ([5], r"price 'Omen of Light' must be an object"),
    ],
)
def test_a_malformed_price_row_is_refused_with_the_row_named(row, message):
    document = minimal()
    document["prices"]["Omen of Light"] = row
    with pytest.raises(ValueError, match=r"file.json: " + message):
        price_file_from_document(document, "file.json")


def test_the_unit_is_always_one():
    document = minimal()
    document["prices"]["Exalted Orb"]["exalted"] = 1.01
    with pytest.raises(ValueError, match=r"price 'Exalted Orb': the unit is always 1"):
        price_file_from_document(document, "file.json")


def test_a_malformed_absent_row_or_a_good_both_priced_and_absent_is_refused():
    document = minimal()
    document["absent"]["Essence of Ruin"] = {"reason": ""}
    with pytest.raises(ValueError, match=r"absent 'Essence of Ruin': reason must be a non-empty string"):
        price_file_from_document(document, "file.json")
    document = minimal()
    document["absent"]["Omen of Light"] = {"reason": "gone"}
    with pytest.raises(ValueError, match=r"price 'Omen of Light' is also listed as absent"):
        price_file_from_document(document, "file.json")


@pytest.mark.parametrize("key", ["unit", "exalted_per_divine", "exalted_per_chaos", "fetched_at"])
def test_a_missing_or_bad_header_is_refused(key):
    document = minimal()
    del document[key]
    with pytest.raises(ValueError, match=f"missing key '{key}'"):
        price_file_from_document(document, "file.json")
    with pytest.raises(ValueError, match="fetched_at must be an ISO timestamp with a time zone"):
        price_file_from_document(minimal() | {"fetched_at": "2026-12-03T09:36:30"}, "file.json")


# --- the craft goods list ---------------------------------------------------------------------


def test_the_shipped_craft_goods():
    assert {kind: len(names) for kind, names in CRAFT_GOODS.by_kind.items()} == {
        "currency": 22, "essence": 82, "omen": 23, "bone": 11, "catalyst": 26,
    }  # fmt: skip
    assert CRAFT_GOODS.kind_of("Fracturing Orb") == "currency"
    assert CRAFT_GOODS.kind_of("Perfect Regal Orb") == "currency"
    assert CRAFT_GOODS.kind_of("Mirror of Kalandra") is None
    assert CRAFT_GOODS.unobtainable["Omen of Homogenising Exaltation"] == "drop-disabled since 0.4.0"


def test_a_craft_good_listed_twice_is_refused():
    document = {"patch": "0.5.5h", "kinds": {k: [f"{k} good"] for k in KINDS}, "unobtainable": {}}
    document["kinds"]["currency"] = ["Exalted Orb", "omen good"]
    with pytest.raises(ValueError, match=r"'omen good' is listed under 'currency' and 'omen'"):
        parse_craft_goods(document)
    document["kinds"]["currency"] = ["Exalted Orb"]
    document["unobtainable"] = {"bone good": "gone"}
    with pytest.raises(ValueError, match=r"'bone good' is both obtainable"):
        parse_craft_goods(document)
