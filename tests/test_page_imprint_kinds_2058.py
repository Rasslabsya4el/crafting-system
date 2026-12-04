"""#2058: an imprint step that takes items of several kinds draws a card to each kind, not one card that blends them.

R17's step 8 (Imprint with the Fenumal Plagued Arachnid) took items with +1 Skill Gems alone and with +1 Skill Gems and +1 Lightning Gems,
and drew one card, "+1 to Level of all Skill Gems · T1" then "any mod or empty" in every other slot, "holds 1 to 5 mods": a player could not
tell which item he imprints, nor check the later lists' "an imprint that holds ..." against it. Now a step that makes an imprint, or
restores one, names each kind of item it takes by the wanted mods it holds (the one sign the later lists read), with its share of the
step's uses and the steps it comes from, each under its own card.

An invented plan, through the planner's entry: a magic Paua Amulet that wants +1 to Level of all Lightning Skill Gems (a prefix) and a
Lightning Resistance of 46 or more (a suffix), made with Alterations, Augmentations, a Craicic Croaker at 0.05 c and its restore, with the
rule that imprints only an item worth coming back to turned off (`_plan.IMPRINTS_WORTH_SAVING`, as `test_imprint_worth_saving` does): the
plan then imprints a magic item that holds either wanted mod alone, two kinds at one step. Rules: OR-7, OR-46.
"""

from html import escape

import pytest
from cli_support import price_file
from targets_support import DATA

from crafting_system.cli._route_html import render_page
from crafting_system.cli._route_view import Page, build_section, route_input
from crafting_system.planner import PlanSettings, _plan, plan_target
from crafting_system.prices import PriceEntry
from crafting_system.targets import parse_target

TARGET = """base: Paua Amulet
item_level: 84
requirements:
  - stat: "+1 to Level of all Lightning Skill Gems"
  - family: LightningResistance
    min_roll: 46
start_item:
  rarity: magic
start: given
"""
GEMS, RESIST = "+1 to Level of all Lightning Skill Gems · T1", "+#% to Lightning Resistance · any tier, roll 46 or more"


@pytest.fixture(scope="module")
def section():
    prices = price_file()
    for name, chaos in (("Craicic Croaker", 0.05), ("Orb of Alteration", 1.0), ("Orb of Augmentation", 0.5)):
        prices.prices[name] = PriceEntry(chaos, "poe.ninja")
    settings = PlanSettings(recipe_starts=False, solver="envelope", methods=("alteration-orb", "augmentation-orb", "imprint", "restore"))
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(_plan, "IMPRINTS_WORTH_SAVING", False)
        plan = plan_target(DATA, parse_target(TARGET, DATA, source="amulet.yaml"), prices, settings)
    return build_section(route_input(plan), DATA)


def _slots(card) -> list[str]:
    return [slot.text for slot in (*card.prefixes, *card.suffixes)]


def test_the_imprint_step_draws_a_card_to_each_kind_it_takes_named_by_what_the_imprint_holds(section):
    (row,) = [row for row in section.rows if row.title.startswith("Imprint with the Craicic Croaker")]
    assert not row.outcomes and len(row.kinds) == 2
    captions = [kind.caption for kind in row.kinds]
    assert {caption.rsplit(": the item and its imprint hold ", 1)[1] for caption in captions} == {GEMS, RESIST}
    for k, caption in enumerate(captions, 1):
        assert caption.startswith(f"{row.caption}, kind {k} of 2 (") and " uses a craft on average, crafts that never take this kind counted as 0), items from step" in caption
    # the kinds' uses add up to the step's own count (#2070): a player budgets each kind from its figure
    said = [float(caption.split(" (", 1)[1].split(" uses", 1)[0].removeprefix("≈ ").replace(",", "")) for caption in captions]
    assert sum(said) == pytest.approx(row.uses, rel=0.02)
    # each card is one item: the wanted mod its kind holds named, the other side empty, never "any mod or empty" over both kinds
    for kind in row.kinds:
        slots = _slots(kind.card)
        assert "any mod or empty" not in slots and "empty" in slots
        assert any(GEMS.startswith(text) or RESIST.startswith(text) for text in slots)
    assert _slots(row.kinds[0].card) != _slots(row.kinds[1].card)
    assert not any(kind.folded for kind in row.kinds)  # each at 5% of the step's uses or more (`LOOK_SHOWN`): both open
    page = render_page(Page("x", (section,)))
    assert escape(f"{row.caption}: 2 kinds of item, each its card below") in page
    for caption in captions:
        assert escape(caption) in page


def test_the_restore_step_names_each_imprint_it_goes_back_to(section):
    (row,) = [row for row in section.rows if row.title.startswith("Restore the item to its imprint")]
    assert len(row.kinds) == 2
    assert {kind.caption.rsplit(": back to an imprint that holds ", 1)[1] for kind in row.kinds} == {GEMS, RESIST}


def test_a_step_of_one_kind_keeps_its_one_card(section):
    for row in section.rows:
        if not row.title.startswith(("Imprint", "Restore")):
            assert row.kinds == ()


def test_a_start_priced_as_any_base_names_no_planned_base_on_the_kinds_cards(monkeypatch):
    """#937's rule on the kinds' cards too (checker on #2058): where the start is priced as any base of its kind, no card promises the
    planned base's name or implicit."""
    from crafting_system.cli import _route_view

    monkeypatch.setattr(_route_view._View, "any_base", lambda self: ("Paua Amulet", "Amulet, any base"))
    prices = price_file()
    for name, chaos in (("Craicic Croaker", 0.05), ("Orb of Alteration", 1.0), ("Orb of Augmentation", 0.5)):
        prices.prices[name] = PriceEntry(chaos, "poe.ninja")
    settings = PlanSettings(recipe_starts=False, solver="envelope", methods=("alteration-orb", "augmentation-orb", "imprint", "restore"))
    monkeypatch.setattr(_plan, "IMPRINTS_WORTH_SAVING", False)
    plan = plan_target(DATA, parse_target(TARGET, DATA, source="amulet.yaml"), prices, settings)
    (row,) = [row for row in build_section(route_input(plan), DATA).rows if row.title.startswith("Imprint with the Craicic Croaker")]
    assert len(row.kinds) == 2 and all(kind.card.name == "Amulet, any base" and kind.card.implicits == () for kind in row.kinds)


def test_a_kind_under_its_share_of_the_steps_uses_sits_in_a_closed_element(monkeypatch):
    """R17's step 8 takes 16 kinds: those under `LOOK_SHOWN` of the step's uses are drawn in one closed element, as a result's rarer kinds are."""
    from crafting_system.cli import _route_view

    monkeypatch.setattr(_route_view, "LOOK_SHOWN", 0.1)  # the gems kind (≈5% of uses) is then a rarer kind
    prices = price_file()
    for name, chaos in (("Craicic Croaker", 0.05), ("Orb of Alteration", 1.0), ("Orb of Augmentation", 0.5)):
        prices.prices[name] = PriceEntry(chaos, "poe.ninja")
    settings = PlanSettings(recipe_starts=False, solver="envelope", methods=("alteration-orb", "augmentation-orb", "imprint", "restore"))
    monkeypatch.setattr(_plan, "IMPRINTS_WORTH_SAVING", False)
    plan = plan_target(DATA, parse_target(TARGET, DATA, source="amulet.yaml"), prices, settings)
    section = build_section(route_input(plan), DATA)
    (row,) = [row for row in section.rows if row.title.startswith("Imprint with the Craicic Croaker")]
    assert [kind.folded for kind in row.kinds] == [False, True]
    page = render_page(Page("x", (section,)))
    before, closed = page.split(escape(f"the cards of the rarer kind of step {row.number}"), 1)
    closed = closed.split("</details>", 1)[0]
    assert "Kind 2 of 2" in closed and escape(row.kinds[1].caption) not in closed and escape(row.kinds[0].caption) not in closed  # the line once
    assert escape(row.kinds[1].caption) in before.rsplit("<details>", 1)[0]  # its line stays in sight above the closed cards
