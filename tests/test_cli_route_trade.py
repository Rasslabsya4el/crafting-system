"""The buy step of the route view: the buy filter in words and the trade-site search link (#78)."""

import json
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from repoe_support import fixture_game_data

from crafting_system.cli._route_trade import buy_step, defence_words
from crafting_system.prices import BuyMod, BuySpec, load_buy_spec
from crafting_system.prices.trade_stats import parse_trade_stats, recorded_trade_stats

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "trade"
R12_SPEC = load_buy_spec(FIXTURES / "r12_buy_spec.yaml")
STATS = parse_trade_stats(json.loads((FIXTURES / "stats_excerpt.json").read_text(encoding="utf-8")))
MODS = tuple(fixture_game_data().mods.values())


def query_of(url: str) -> dict:
    return json.loads(parse_qs(urlparse(url).query)["q"][0])


INFLUENCES = ("crusader", "elder", "hunter", "redeemer", "shaper", "warlord")


def none_of(*names: str) -> dict:
    """The NOT group of the influences an item must not have (#1716), as the link writes it: the trade site's pseudo stats, sorted."""
    return {"type": "not", "filters": [{"id": f"pseudo.pseudo_has_{name}_influence", "disabled": False} for name in names]}


def test_the_link_opens_the_search_of_the_league_with_the_query_of_the_spec():
    step = buy_step(R12_SPEC, "Allflame", MODS, STATS)

    assert step.url.startswith("https://www.pathofexile.com/trade/search/Allflame?q=")
    query = query_of(step.url)["query"]
    assert query["stats"] == [
        {"type": "and", "filters": [{"id": "fractured.stat_1671376347", "disabled": False}]},
        none_of(*INFLUENCES),  # "no influence" is filtered, not only said (#1716)
    ]
    assert query["filters"]["type_filters"]["filters"]["category"] == {"option": "accessory.amulet"}
    assert query["filters"]["misc_filters"]["filters"]["ilvl"] == {"min": 75}
    assert step.unresolved == ()


def test_the_link_is_one_url_without_spaces_or_raw_quotes():
    step = buy_step(R12_SPEC, "Mirage of Echoes", MODS, STATS)

    assert " " not in step.url and '"' not in step.url
    assert "/Mirage%20of%20Echoes?q=" in step.url
    assert unquote(step.url).count("?") == 1


def test_the_accepts_lines_are_the_buy_filter_one_per_line():
    step = buy_step(R12_SPEC, "Allflame", MODS, STATS)

    assert step.accepts == (
        "Rare, any amulet base",  # a spec with no base type takes any base of its category (#937)
        "item level 75 or more",
        "no influence",
        "not corrupted",
        "fractured: +#% to Lightning Resistance",
    )


def test_without_a_stat_list_the_link_has_no_mod_filter_and_the_mod_is_named_as_unresolved():
    step = buy_step(R12_SPEC, "Allflame", MODS, None)

    assert query_of(step.url)["query"]["stats"][0] == {"type": "and", "filters": []}
    assert step.unresolved == ("+#% to Lightning Resistance",)


def test_a_mod_the_stat_list_does_not_know_is_unresolved_and_the_rest_still_filters():
    spec = BuySpec(
        "Spec", category="accessory.amulet", mods=(BuyMod("LightningResistance"), BuyMod("a mod no list has"))
    )

    step = buy_step(spec, "Allflame", MODS, STATS)

    assert [f["id"] for f in query_of(step.url)["query"]["stats"][0]["filters"]] == ["explicit.stat_1671376347"]
    assert step.unresolved == ("a mod no list has",)


def test_influence_corruption_item_level_range_and_a_minimum_are_spelled_out():
    spec = BuySpec(
        "Spec",
        base_type="Onyx Amulet",
        rarity="normal",
        item_level_min=80,
        item_level_max=86,
        influences=("shaper",),
        corrupted=True,
        mods=(BuyMod("LightningResistance", minimum=30),),
    )

    step = buy_step(spec, "Allflame", MODS, STATS)

    assert step.accepts == (
        "Normal Onyx Amulet",  # the base is named (the page used to leave it out, #470 point 4)
        "item level 80 or more",  # the link asks the floor (#1716); the note says what the plan's chances are for
        "Shaper influence",
        "no other influence",
        "corrupted",
        "+#% to Lightning Resistance (at least 30)",
    )
    query = query_of(step.url)["query"]
    assert query["stats"][1] == none_of("crusader", "elder", "hunter", "redeemer", "warlord")  # every influence but the Shaper's
    assert {"id": "pseudo.pseudo_has_shaper_influence", "disabled": False, "value": {"min": 1}} in query["stats"][0]["filters"]
    assert step.notes == (
        "the plan's chances are worked out for item level 80 to 86; an item of a higher level serves too, but it can roll higher tiers,"
        " so its chances differ from the plan's",
    )


def test_the_link_asks_for_instant_buyout_listings_of_any_age():
    query = query_of(buy_step(R12_SPEC, "Allflame", MODS, STATS).url)["query"]

    assert query["status"] == {"option": "securable"}
    assert "trade_filters" not in query["filters"]


def test_the_link_asks_the_item_level_floor_and_the_note_says_the_window_the_chances_are_for():
    """#1716 (R04 asked 81 to 81, R06 84 to 84, R10 85 to 85: the exact item's few listings): the link asks the floor alone; equal ends
    of the window read as one level in the note, never as "84 to 84"; a window that runs to the top needs no note."""
    one = buy_step(BuySpec("Spec", base_type="Onyx Amulet", item_level_min=84, item_level_max=84), "Allflame", MODS, STATS)
    two = buy_step(BuySpec("Spec", base_type="Onyx Amulet", item_level_min=84, item_level_max=85), "Allflame", MODS, STATS)
    top = buy_step(BuySpec("Spec", base_type="Onyx Amulet", item_level_min=84), "Allflame", MODS, STATS)

    for step in (one, two, top):
        assert query_of(step.url)["query"]["filters"]["misc_filters"]["filters"]["ilvl"] == {"min": 84}
        assert step.accepts[1] == "item level 84 or more"
    assert one.notes[0].startswith("the plan's chances are worked out for item level 84; ")
    assert two.notes[0].startswith("the plan's chances are worked out for item level 84 to 85; ")
    assert top.notes == ()


def test_a_start_with_no_fractured_mod_leaves_fractured_items_out_and_says_so():
    """#1716: a fractured item holds a mod no step can take off, so the plan of an item with none cannot start from it."""
    rare = buy_step(BuySpec("Spec", base_type="Sorcerer Boots", category="armour.boots", item_level_min=86), "Allflame", MODS, STATS)
    normal = buy_step(BuySpec("Spec", base_type="Sorcerer Boots", rarity="normal", item_level_min=86), "Allflame", MODS, STATS)

    assert query_of(rare.url)["query"]["filters"]["misc_filters"]["filters"]["fractured_item"] == {"option": "false"}
    assert "not fractured" in rare.accepts
    assert query_of(normal.url)["query"]["filters"]["misc_filters"]["filters"]["fractured_item"] == {"option": "false"}
    assert "not fractured" not in normal.accepts  # a Normal item is never fractured: no line to read


def test_r10s_fractured_movement_speed_is_filtered_by_its_fractured_stat_of_the_shipped_list():
    """#1716, R10: the start's fractured 30% increased Movement Speed is the fractured group's stat of the trade site's list, at least 30.
    The list ships with the package, so the link filters it on a machine whose cache holds none."""
    spec = BuySpec(
        "Sorcerer Boots, item level 85, fractured 30% increased Movement Speed", base_type="Sorcerer Boots", category="armour.boots",
        item_level_min=85, item_level_max=85, mods=(BuyMod("30% increased Movement Speed", 30, fractured=True),),
    )  # fmt: skip
    step = buy_step(spec, "Allflame", MODS, recorded_trade_stats())
    query = query_of(step.url)["query"]

    assert query["type"] == "Sorcerer Boots"
    assert query["stats"][0] == {"type": "and", "filters": [{"id": "fractured.stat_2250533757", "disabled": False, "value": {"min": 30}}]}
    assert query["filters"]["misc_filters"]["filters"]["fractured_item"] == {"option": "true"}
    assert query["filters"]["misc_filters"]["filters"]["ilvl"] == {"min": 85}
    assert step.unresolved == ()


def test_r09s_two_toned_boots_are_found_by_their_own_implicit_and_named_by_it():
    """#1749, R09: the name Two-Toned Boots holds three bases; the link asks BootsAtlas1's own implicit (Cold and Lightning Resistances,
    the implicit group's stat) and the step says it, so the link finds the base the cards draw."""
    spec = BuySpec(
        "Two-Toned Boots [BootsAtlas1], item level 86", base_type="Two-Toned Boots", category="armour.boots", item_level_min=86,
        mods=(BuyMod("+(8-12)% to Cold and Lightning Resistances", implicit=True, own=True),),
    )  # fmt: skip
    step = buy_step(spec, "Allflame", MODS, recorded_trade_stats())
    query = query_of(step.url)["query"]

    assert query["type"] == "Two-Toned Boots"
    assert query["stats"][0] == {"type": "and", "filters": [{"id": "implicit.stat_4277795662", "disabled": False}]}
    assert "implicit: +#% to Cold and Lightning Resistances" in step.accepts
    assert step.item.startswith("Two-Toned Boots, ") and "implicit +#% to Cold and Lightning Resistances" in step.item

    said = buy_step(spec, "Allflame", MODS, recorded_trade_stats(), defence=defence_words(("dex_int_armour", "boots")))
    assert said.accepts[0] == "Rare Two-Toned Boots (Evasion and Energy Shield)"  # the base in a player's words (#1749)
    assert said.item.startswith("Two-Toned Boots (Evasion and Energy Shield), ")
    assert query_of(said.url) == query_of(step.url)  # the words only: the site's `type` stays the base's name


WIDER_RING = {
    "query": {
        "status": {"option": "securable"},
        "stats": [{"type": "and", "filters": [{"id": "fractured.stat_1379411836", "disabled": False, "value": {"min": 13}}]}],
        "filters": {
            "type_filters": {"filters": {"rarity": {"option": "rare"}, "category": {"option": "accessory.ring"}}},
            "misc_filters": {"filters": {"ilvl": {"min": 75}, "corrupted": {"option": "false"}, "fractured_item": {"option": "true"}}},
        },
    },
    "sort": {"price": "asc"},
}  # R05's stored search (2026-11-10): any ring base of item level 75 or more, no `type`


def test_a_start_priced_from_a_wider_search_links_the_plans_item_and_the_priced_search_second():
    """#1716 (was #937): R05's ring is priced from a search of any ring base of item level 75 or more (OR-7). The link finds the Amethyst
    Ring the plan is worked out on (a ring of another base does not end as the target), and the stored search is the second link, the
    listings the price came from, said in words."""
    spec = BuySpec(
        "Amethyst Ring, item level 75, fractured +(13-16) to all Attributes", base_type="Amethyst Ring", category="accessory.ring",
        item_level_min=75, item_level_max=75, mods=(BuyMod("+(13-16) to all Attributes", 13, fractured=True),),
    )  # fmt: skip
    step = buy_step(spec, "Allflame", MODS, recorded_trade_stats(), WIDER_RING)
    query = query_of(step.url)["query"]

    assert query["type"] == "Amethyst Ring"
    assert query["filters"]["type_filters"]["filters"] == {"rarity": {"option": "rare"}, "category": {"option": "accessory.ring"}}
    assert query["stats"] == [
        {"type": "and", "filters": [{"id": "fractured.stat_1379411836", "disabled": False, "value": {"min": 13}}]},
        none_of(*INFLUENCES),
    ]
    assert query["filters"]["misc_filters"]["filters"]["ilvl"] == {"min": 75}
    assert step.accepts[:3] == ("Rare Amethyst Ring", "item level 75 or more", "no influence")
    assert step.item == "Amethyst Ring, item level 75 or more, fractured +# to all Attributes (at least 13)"
    assert query_of(step.priced_url) == WIDER_RING
    assert step.priced_item == "any ring, item level 75 or more, fractured +# to all Attributes (at least 13)"


def test_a_start_priced_from_its_own_search_has_no_second_link():
    step = buy_step(R12_SPEC, "Allflame", MODS, STATS)

    assert step.priced_url == "" and step.priced_item == ""


WIDER_BOW = {
    "query": {
        "status": {"option": "securable"},
        "type": "Thicket Bow",
        "stats": [{"type": "and", "filters": [{"id": "pseudo.pseudo_has_hunter_influence", "disabled": False, "value": {"min": 1}}]}],
        "filters": {
            "type_filters": {"filters": {"rarity": {"option": "nonunique"}, "category": {"option": "weapon.bow"}}},
            "misc_filters": {"filters": {"ilvl": {"min": 78}, "corrupted": {"option": "false"}, "mirrored": {"option": "false"}}},
        },
    },
    "sort": {"price": "asc"},
}  # R14's stored search (2026-11-10): a Thicket Bow of any rarity but unique, item level 78 or more, Hunter influence


def test_a_wider_search_of_any_rarity_but_unique_with_an_influence_gives_the_link_its_rarity_and_no_other_influence():
    """R14: the magic Thicket Bow of item level 78-79 is priced from a search of any rarity but unique and item level 78 or more, with the
    Hunter influence; the plan scours what it buys (#1537), so the link keeps the stored rarity, and it asks the Hunter influence and none
    of the five others (#1716). The words never say the trade site's option `nonunique`."""
    spec = BuySpec(
        "Thicket Bow, magic, item level 78-79, Hunter influence", base_type="Thicket Bow", category="weapon.bow", rarity="magic",
        item_level_min=78, item_level_max=79, influences=("hunter",),
    )  # fmt: skip
    step = buy_step(spec, "Allflame", MODS, STATS, WIDER_BOW)
    query = query_of(step.url)["query"]

    assert query["type"] == "Thicket Bow" and query["filters"]["type_filters"]["filters"]["rarity"] == {"option": "nonunique"}
    assert query["stats"] == [
        {"type": "and", "filters": [{"id": "pseudo.pseudo_has_hunter_influence", "disabled": False, "value": {"min": 1}}]},
        none_of("crusader", "elder", "redeemer", "shaper", "warlord"),
    ]
    assert query["filters"]["misc_filters"]["filters"]["fractured_item"] == {"option": "false"}
    assert step.accepts[:2] == ("Any rarity but unique Thicket Bow", "item level 78 or more")
    assert step.item == "Thicket Bow, any rarity but unique, item level 78 or more, Hunter influence"
    assert query_of(step.priced_url) == WIDER_BOW
    assert "nonunique" not in step.item and not any("nonunique" in line for line in step.accepts)
