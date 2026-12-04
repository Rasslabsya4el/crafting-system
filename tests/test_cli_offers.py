"""What the CLI's model offers for a target, and the restart (ticket #60), on the fixture belt and amulet.

The rule under test: a bench craft is offered ONLY WHEN ITS MOD COUNTS TOWARD A REQUIREMENT. Every other
action of this slice erases crafted mods, so a craft that gives the goal nothing only takes a slot and
costs currency; leaving it out is exact (see `offers_for`). Since #886 the planner also offers the blocking
crafts by default (`_offers.BLOCKING_CRAFTS`, tested in `test_planner_blocking_crafts.py`); this module turns
that rule off and tests the requirement rule beneath it.
"""

import dataclasses
import random

import pytest
from cli_support import R12, START, given, price_file
from items_support import AMULET, DATA, item, roll
from limits_support import labels_of, only

from crafting_system.abstraction import Goal, Wanted
from crafting_system.actions import ApplyEssence, BenchCraft, ChaosOrb, RemoveCraftedMods, bench_crafts
from crafting_system.cli import RESTART, BuyStartItem, make_plan, offers_for
from crafting_system.items import Rarity
from crafting_system.planner import _offers
from crafting_system.targets import load_target

BELT = "Metadata/Items/Belts/Belt3"
DAMAGE_1, DAMAGE_2 = "JunMaster2AllDamage2_", "JunMaster2AllDamage3"  # prefixes, Ring and Belt only
HYBRID = "JunMaster2ArmourAndEnergyShield1"  # a prefix of Belts, not wanted below
LIFE = "IncreasedLife1"
CORRUPTED_ESSENCES = {"Essence of Hysteria", "Essence of Insanity", "Essence of Horror", "Essence of Delirium"}  # on a rare item too (#886)


@pytest.fixture(autouse=True)
def requirement_rule_only(monkeypatch):
    monkeypatch.setattr(_offers, "BLOCKING_CRAFTS", False)


def with_currency_names(data):
    """The fixture data with the currency base items that the bench prices name (the fixture has none)."""
    template = next(iter(data.base_items.values()))
    names = {
        "CurrencyRerollRare": "Chaos Orb",
        "CurrencyAddModToRare": "Exalted Orb",
        "CurrencyRerollMagic": "Orb of Alteration",
        "CurrencyModValues": "Divine Orb",
        "CurrencyConvertToNormal": "Orb of Scouring",
    }
    extra = {
        f"Metadata/Items/Currency/{key}": dataclasses.replace(
            template, id=f"Metadata/Items/Currency/{key}", name=name, item_class="StackableCurrency"
        )
        for key, name in names.items()
    }
    return dataclasses.replace(data, base_items={**data.base_items, **extra})


PRICED_DATA = with_currency_names(DATA)


def offered(goal: Goal, *, base_id: str = BELT, start=None):
    start = start if start is not None else item(base_id=base_id)
    return offers_for(PRICED_DATA, goal, base_id, start)


def crafts_for(item_class: str) -> int:
    """How many crafts of the fixture bench are offered for `item_class`."""
    return sum(item_class in craft.option(DATA).item_classes for craft in bench_crafts(DATA))


def crafts(offer_set) -> set[str]:
    return {offer.action.mod_id for offer in offer_set.offers if isinstance(offer.action, BenchCraft)}


def test_a_craft_whose_mod_counts_toward_a_requirement_is_offered_and_the_others_are_left_out():
    chosen = offered(Goal((Wanted(frozenset({DAMAGE_1})),)))

    assert crafts(chosen) == {DAMAGE_1}
    left = only(chosen.limits, "crafts")
    assert len(left.labels) == crafts_for("Belt") - 1  # every other craft of the belt
    assert any(isinstance(offer.action, RemoveCraftedMods) for offer in chosen.offers)


def test_two_crafts_of_one_text_are_told_apart_by_their_roll_range_in_the_label_and_in_the_limit():
    """#500: the tiers of a craft share their text; the label has the range, as the card of a craft reads."""
    assert BenchCraft(DAMAGE_1).label(DATA) == "Bench craft (12-14)% increased Damage"
    assert BenchCraft(DAMAGE_2).label(DATA) == "Bench craft (15-17)% increased Damage"

    chosen = offered(Goal((Wanted(frozenset({DAMAGE_1})),)))

    left = only(chosen.limits, "crafts").labels
    assert "Bench craft (15-17)% increased Damage" in left  # the tier left out is named, not "Bench craft #% increased Damage"
    assert not any(label.startswith("Bench craft #") for label in left)


def test_a_craft_giving_the_goal_nothing_is_not_offered_and_neither_is_remove_crafted_mods():
    # the kinds named are the ones of this rule: since #886 a default target is also offered methods that add a crafted mod (a Beastcraft
    # metamod), and with them Remove Crafted Mods
    goal = Goal((Wanted(frozenset({LIFE})),))
    chosen = offers_for(PRICED_DATA, goal, BELT, item(base_id=BELT), ["chaos-orb", "harvest-reforge", "essence", "bench-craft", "remove-crafted-mods"])

    assert crafts(chosen) == set()
    assert not any(isinstance(offer.action, RemoveCraftedMods) for offer in chosen.offers)
    left = only(chosen.limits, "crafts")
    assert len(left.labels) == crafts_for("Belt") and all(label.startswith("Bench craft ") for label in left.labels)


def test_a_requirement_that_refuses_a_crafted_mod_does_not_count_the_craft():
    chosen = offered(Goal((Wanted(frozenset({DAMAGE_1}), not_crafted=True),)))

    assert crafts(chosen) == set()


def test_a_craft_counts_only_when_the_leaf_accepts_it_as_a_crafted_mod():
    # a leaf that asks a tier (`tier_ok` holds the natural-tier mods only) never counts a bench craft: it has no natural tier (OR-1)
    tier_leaf = Wanted(frozenset({DAMAGE_1}), tier_ok=frozenset())
    named_leaf = Wanted(frozenset({DAMAGE_1}))  # `mod:` or a roll limit asks no tier

    assert crafts(offered(Goal((tier_leaf,)))) == set()
    assert crafts(offered(Goal((named_leaf,)))) == {DAMAGE_1}


def test_a_craft_of_another_item_class_is_not_listed():
    chosen = offered(Goal((Wanted(frozenset({DAMAGE_1})),)), base_id=AMULET)

    assert crafts(chosen) == set()
    assert len(labels_of(chosen.limits, "crafts")) == crafts_for("Amulet")  # only the crafts of its class
    assert all(("increased Damage" not in label) for label in labels_of(chosen.limits, "crafts"))  # Ring and Belt


def test_a_start_item_with_a_crafted_mod_gets_remove_crafted_mods_without_any_craft():
    start = item(roll(DAMAGE_1, crafted=True), base_id=BELT)

    chosen = offered(Goal((Wanted(frozenset({LIFE})),)), start=start)

    assert any(isinstance(offer.action, RemoveCraftedMods) for offer in chosen.offers)


def test_the_rerolls_and_the_essences_of_the_item_class_are_offered_by_their_names():
    chosen = offered(Goal((Wanted(frozenset({LIFE})),)))

    assert any(isinstance(offer.action, ChaosOrb) for offer in chosen.offers)
    assert any(offer.label == "Harvest Reforge Lightning" for offer in chosen.offers)
    # level 1 works on a normal item only: it is offered for the Normal item an Orb of Scouring leaves (#973); the corrupted essences work
    # on a rare item and are offered by default since #886
    assert {offer.label for offer in chosen.offers if isinstance(offer.action, ApplyEssence)} <= CORRUPTED_ESSENCES | {"Whispering Essence of Hatred"}
    without_scouring = offers_for(PRICED_DATA, Goal((Wanted(frozenset({LIFE})),)), BELT, item(base_id=BELT), ["chaos-orb", "essence", "corrupted-essence"])
    assert {offer.label for offer in without_scouring.offers if isinstance(offer.action, ApplyEssence)} <= CORRUPTED_ESSENCES


def test_a_low_essence_is_offered_for_a_normal_start_item_only():
    goal = Goal((Wanted(frozenset({LIFE})),))
    normal = offered(goal, start=item(base_id=BELT, rarity=Rarity.NORMAL))

    essences = [o.label for o in normal.offers if isinstance(o.action, ApplyEssence)]
    assert [label for label in essences if label not in CORRUPTED_ESSENCES] == ["Whispering Essence of Hatred"]


def test_the_restart_is_an_action_of_every_state_but_the_start_and_ends_in_the_start():
    target = load_target(R12, DATA)
    plan = make_plan(DATA, target, price_file(start=4.0))
    restart = next(priced for priced in plan.offers if priced.label == RESTART)

    assert restart.cost == 4.0 and restart.parts == ((START, 1, 4.0, "trade-api"),)
    assert isinstance(restart.offer.action, BuyStartItem)
    action = plan.offer_of(plan.policy[plan.start])  # the start state itself never restarts
    assert action.label != RESTART


def test_a_free_start_item_has_no_restart():
    target = load_target(R12, DATA)
    plan = make_plan(DATA, given(target), price_file(start=None))

    assert all(priced.label != RESTART for priced in plan.offers)


def test_buying_again_gives_back_the_start_item_whatever_it_was():
    target = load_target(R12, DATA)
    buy = BuyStartItem(target.start_item)

    assert buy.outcomes(DATA, item(base_id=AMULET)).sample(random.Random(1)) == target.start_item


@pytest.mark.parametrize("label", ["Chaos Orb", "Harvest Reforge Lightning"])
def test_r12_keeps_its_two_rerolls(label, monkeypatch):
    # what is offered is read off the plan's offers, those of the round that made it: so main's widening alone, whose last round holds every
    # offer (the plan-led growth, #1414, holds the plan's support and the methods it names)
    from crafting_system.planner import _growth

    monkeypatch.setattr(_growth, "GROWS", False)
    plan = make_plan(DATA, load_target(R12, DATA), price_file())

    assert label in [priced.label for priced in plan.offers]


def test_a_target_naming_action_kinds_is_offered_those_kinds_only_and_the_rest_is_listed():
    goal = Goal((Wanted(frozenset({DAMAGE_1})),))
    start = item(base_id=BELT)

    chosen = offers_for(PRICED_DATA, goal, BELT, start, ["chaos-orb", "bench-craft", "remove-crafted-mods"])

    labels = {offer.label for offer in chosen.offers}
    assert "Chaos Orb" in labels and not any(label.startswith("Harvest") or "Essence" in label for label in labels)
    assert crafts(chosen) == {DAMAGE_1}
    named = only(chosen.limits, "kinds-not-named")
    assert "Essences" in named.labels and "Harvest reforges" in named.labels and "Chaos Orb" not in named.labels
    assert named.guarantee == "The plan is the cheapest among the kinds offered."  # OR-13


def test_an_unknown_action_kind_is_refused_with_the_kinds_there_are():
    with pytest.raises(ValueError, match="unknown action kind.*chaos-orb"):
        offers_for(PRICED_DATA, Goal((Wanted(frozenset({LIFE})),)), BELT, item(base_id=BELT), ["chaos-orbs"])


MAGIC_ORBS = {"Orb of Transmutation", "Orb of Alteration", "Orb of Augmentation", "Regal Orb"}


def test_a_rare_start_item_is_offered_the_orbs_of_magic_items_only_for_the_item_an_orb_of_scouring_leaves():
    """#973: the offers are listed for every rarity the offered actions reach, not for the start item's alone."""
    goal = Goal((Wanted(frozenset({LIFE})),))
    rare = item(roll(LIFE), base_id=BELT)  # rare: the start items of R10, R11, R05 and R12
    normal = item(base_id=BELT, rarity=Rarity.NORMAL)
    magic_kinds = ["transmutation-orb", "alteration-orb", "augmentation-orb", "regal-orb", "alchemy-orb"]

    scoured = {offer.label for offer in offers_for(PRICED_DATA, goal, BELT, rare).offers}
    assert MAGIC_ORBS | {"Orb of Scouring", "Orb of Alchemy"} <= scoured
    assert not MAGIC_ORBS & {offer.label for offer in offers_for(PRICED_DATA, goal, BELT, rare, ["chaos-orb", *magic_kinds]).offers}
    assert MAGIC_ORBS | {"Orb of Alchemy"} <= {offer.label for offer in offers_for(PRICED_DATA, goal, BELT, normal).offers}


def test_a_label_of_a_rarity_the_start_never_reaches_is_left_out_and_said_and_one_it_reaches_is_offered():
    """#973: a label is checked against the items the start can be turned into, so no named action is left out unsaid (OR-13); #2120: one
    no item of this start takes is left out of this start's offers with a limit, never a refusal of the start (the setting is the craft's)."""
    goal = Goal((Wanted(frozenset({LIFE})),))
    fractured = item(roll(LIFE, fractured=True), base_id=BELT)  # a Scouring leaves it Magic, never Normal
    left = offers_for(PRICED_DATA, goal, BELT, fractured, ["chaos-orb", "Whispering Essence of Hatred"])
    assert "Chaos Orb" in {offer.label for offer in left.offers} and not any("Essence" in offer.label for offer in left.offers)
    unreached = only(left.limits, "labels-not-reached")
    assert unreached.labels == ("Whispering Essence of Hatred",) and "fractured mod is never Normal again" in unreached.why
    assert unreached.guarantee.startswith("The plan is unaffected")


def test_a_label_a_recombinator_donor_takes_is_offered_and_never_said_unreached():
    """Checker on #2120: the donor of a recombinator is a Normal item of the base, so a named Orb of Transmutation is offered for it even on a
    fractured start, and the limit of the labels no item takes must not name it."""
    goal = Goal((Wanted(frozenset({LIFE})),))
    fractured = item(roll(LIFE, fractured=True), base_id=BELT)
    listed = offers_for(PRICED_DATA, goal, BELT, fractured, ["chaos-orb", "Orb of Transmutation", "recombinator"])
    assert any(offer.kind == "recombinator" for offer in listed.offers)
    assert "Orb of Transmutation" in {offer.label for offer in listed.offers}
    assert not [limit for limit in listed.limits if limit.kind == "labels-not-reached"]
    plain = offers_for(PRICED_DATA, goal, BELT, item(roll(LIFE), base_id=BELT), ["scouring-orb", "Whispering Essence of Hatred"])
    assert {offer.label for offer in plain.offers} == {"Orb of Scouring", "Whispering Essence of Hatred"}


def test_a_kind_that_exists_but_the_planner_cannot_use_yet_is_refused_as_such():
    with pytest.raises(ValueError, match=r"tempering cannot be used by the planner yet; the kinds the planner can use are"):
        offers_for(PRICED_DATA, Goal((Wanted(frozenset({LIFE})),)), BELT, item(base_id=BELT), ["tempering"])


# --- kinds named, and single actions named by label (ticket #70) ---------------------------------------------------

DEFAULT_OFF = {"Orb of Annulment", "Fracturing Orb", "Exalted Orb"}  # offered only when named until #886, by default since (OR-41)


def test_exalted_annulment_and_fracturing_are_offered_by_default_and_alone_when_named():
    goal = Goal((Wanted(frozenset({LIFE})),))
    rare = item(roll(LIFE), base_id=BELT)

    assert DEFAULT_OFF <= {offer.label for offer in offers_for(PRICED_DATA, goal, BELT, rare).offers}
    named = offers_for(PRICED_DATA, goal, BELT, rare, ["exalted-orb", "annulment-orb", "fracturing-orb"])
    assert {offer.label for offer in named.offers} == DEFAULT_OFF


def test_a_normal_start_item_is_offered_the_orbs_that_need_mods_when_the_target_names_them():
    goal = Goal((Wanted(frozenset({LIFE})),))
    normal = item(base_id=BELT, rarity=Rarity.NORMAL)

    named = offers_for(PRICED_DATA, goal, BELT, normal, ["exalted-orb", "annulment-orb", "fracturing-orb"])

    assert {offer.label for offer in named.offers} == DEFAULT_OFF


def test_a_name_may_be_the_label_of_one_action_and_only_that_action_of_its_kind_is_offered():
    goal = Goal((Wanted(frozenset({LIFE})),))
    rare = item(roll(LIFE), base_id=BELT)

    chosen = offers_for(PRICED_DATA, goal, BELT, rare, ["Exalted Orb", "chaos-orb"])

    assert {offer.label for offer in chosen.offers} == {"Exalted Orb", "Chaos Orb"}


def test_a_craft_named_by_label_is_offered_though_it_counts_toward_no_requirement():
    goal = Goal((Wanted(frozenset({DAMAGE_1})),))
    start = item(base_id=BELT)
    other = next(craft for craft in bench_crafts(DATA) if craft.mod_id == HYBRID)
    label = other.label(DATA)

    not_named = offers_for(PRICED_DATA, goal, BELT, start, ["bench-craft"])
    chosen = offers_for(PRICED_DATA, goal, BELT, start, ["bench-craft", label])

    assert HYBRID not in crafts(not_named) and crafts(not_named) == {DAMAGE_1}
    assert crafts(chosen) == {DAMAGE_1, HYBRID}


def test_a_name_that_is_neither_a_kind_nor_the_label_of_an_action_is_refused():
    with pytest.raises(ValueError, match="unknown action kind.*Essence of Nothing"):
        offers_for(PRICED_DATA, Goal((Wanted(frozenset({LIFE})),)), BELT, item(base_id=BELT), ["Essence of Nothing"])
