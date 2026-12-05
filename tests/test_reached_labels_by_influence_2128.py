"""A named label only an influenced item takes is not said to be out of reach of an uninfluenced start (#2128 point 1, OR-13).

The offers are listed by rarity, one item of each the start reaches (`_offers.reached_items`): an action listed for an item's influences
(the Harvest Reforge Influence) is not listed for an item without one. A run that names it on an uninfluenced start was refused as naming
an unknown label, and once known it would have been said as taken by "no item made from this start item", which the listing by rarity does
not prove; it is now said as a listing gap. A label no item of any influence takes stays "labels-not-reached" (#2120).
"""

import pytest
from items_support import item, roll
from limits_support import only
from test_cli_offers import BELT, LIFE, PRICED_DATA

from crafting_system.abstraction import Goal, Wanted
from crafting_system.cli import offers_for

INFLUENCE_REFORGE = "Harvest Reforge Influence"


def test_a_label_an_influenced_item_of_the_start_s_rarity_takes_is_a_listing_gap_not_out_of_reach():
    goal = Goal((Wanted(frozenset({LIFE})),))
    rare = item(roll(LIFE), base_id=BELT)
    assert not rare.influences

    listed = offers_for(PRICED_DATA, goal, BELT, rare, ["chaos-orb", INFLUENCE_REFORGE])

    assert INFLUENCE_REFORGE not in {offer.label for offer in listed.offers}
    assert not [limit for limit in listed.limits if limit.kind == "labels-not-reached"]
    gap = only(listed.limits, "kinds-model-gap")
    assert gap.labels == (INFLUENCE_REFORGE,) and "another influence" in gap.why and "could be cheaper" in gap.guarantee


def test_a_label_no_item_of_any_influence_takes_stays_out_of_reach():
    goal = Goal((Wanted(frozenset({LIFE})),))
    fractured = item(roll(LIFE, fractured=True), base_id=BELT)  # a Scouring leaves it Magic, never Normal: no essence of a Normal item

    left = offers_for(PRICED_DATA, goal, BELT, fractured, ["chaos-orb", "Whispering Essence of Hatred", INFLUENCE_REFORGE])

    assert only(left.limits, "labels-not-reached").labels == ("Whispering Essence of Hatred",)
    assert only(left.limits, "kinds-model-gap").labels == (INFLUENCE_REFORGE,)


FLASK = "Metadata/Items/Flasks/FlaskLife1"
JEWEL = "Metadata/Items/Jewels/JewelInt"  # Cobalt Jewel


@pytest.mark.parametrize("base_id", [FLASK, JEWEL])
def test_a_class_that_takes_no_influence_is_never_probed_with_one(base_id):
    """Checker on #2128: a flask or a jewel holds no influence, so a label only an influenced item takes is unknown there, as before, and a
    misspelt label is refused as unknown, never as a model gap of an influenced probe."""
    from abstraction_support import real_game_data

    from crafting_system.items import Item, Rarity
    from crafting_system.planner._offers import _influenced, unmodelled_labels

    data = real_game_data()
    start = Item.build(data, base_id=base_id, rarity=Rarity.MAGIC, mods=(), item_level=84)

    assert not list(_influenced(data, [start]))
    assert unmodelled_labels(data, start, [INFLUENCE_REFORGE, "no such label"]) == (INFLUENCE_REFORGE, "no such label")


def test_a_guide_s_route_reads_only_the_labels_its_start_item_bears():
    """Checker on #2128: a guide's route is evaluated on its own start item, so a label only an influenced item bears stays 'not modelled' for
    it (`_entry.guide_plan` reads `unmodelled_labels(..., influenced=False)`), while the run's methods know it."""
    from crafting_system.planner._offers import unmodelled_labels

    rare = item(roll(LIFE), base_id=BELT)

    assert unmodelled_labels(PRICED_DATA, rare, [INFLUENCE_REFORGE], influenced=False) == (INFLUENCE_REFORGE,)
    assert unmodelled_labels(PRICED_DATA, rare, [INFLUENCE_REFORGE]) == ()
