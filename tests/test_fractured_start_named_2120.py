"""A start bought with a wanted mod fractured, under a methods setting that names single actions (#2120, OR-5, OR-13, OR-43, OR-59).

The methods setting names actions for the whole craft. Before #2120 a named label that no item of a start option takes (an Orb of
Transmutation on a start bought with a fractured mod, which is never Normal again) refused that start whole, in the setting's words, so a
run that named its guide's methods (R17 since #2090) never weighed a fractured start. Now such a label is left out of that start's offers
and said as a limit ("labels-not-reached", the plan unaffected), and the start is planned with the named actions it can take.

The toy boots of `test_fractured_starts` (#354), planned from a Normal start with the orbs of a Magic item and the Chaos Orb named by label:
from the fractured start only the Chaos Orb applies, so its crafting cost is worked by hand from the Chaos Orb's own chance, C = 1 / q, as in
#354, and its break-even is the plan's own total minus C. Through the planner's entry (`plan_target`), named methods on (by label, by kind)
and off; a stated price under the break-even makes the fractured start the plan, one above it leaves the plain start.
"""

import dataclasses
from types import SimpleNamespace

import pytest
from test_fractured_starts import SPEED, SPEED_KEY, STATED_ON, TARGET, fractured_key, hand, row
from vendor_starts_support import TOY, prices, toy_target

from crafting_system.actions import DRAW_LABEL
from crafting_system.cli._route_player import not_covered
from crafting_system.cli._route_view import limit_line
from crafting_system.items import Rarity
from crafting_system.planner import PlanSettings, plan_target
from crafting_system.planner._limits import NAMED_UNREACHED
from crafting_system.planner._start_types import NOT_PRICED
from crafting_system.prices import PriceEntry
from crafting_system.targets import start_price_key

MAGIC_LABELS = ("Orb of Transmutation", "Orb of Alteration", "Orb of Augmentation", "Regal Orb")
BY_LABEL = PlanSettings(methods=(*MAGIC_LABELS, "Chaos Orb"))
BY_KIND = PlanSettings(methods=("transmutation-orb", "alteration-orb", "augmentation-orb", "regal-orb", "chaos-orb"))
PLAIN_PRICE = 1.0


def normal_target():
    return toy_target(TARGET.replace("rarity: rare", "rarity: normal"), methods=None)


def price_file(fractured: float | None = None):
    """The toy prices with the Normal plain start at 1 Chaos and, when given, the fractured boots at a stated (hand-set) price."""
    entries = dict(prices(flask=None).prices)  # no Quicksilver Flask: the vendor recipe start is not priced, so the plain start is the one to beat
    entries[start_price_key(TOY, normal_target())] = PriceEntry(PLAIN_PRICE, "fixture", None, None, STATED_ON)
    if fractured is not None:
        entries[fractured_key()] = PriceEntry(fractured, "hand-set", None, None, STATED_ON)
    return dataclasses.replace(prices(flask=None), prices=entries)


def crafting():
    """C = 0.1 + (1 - q) / q: the draw of the listing's other mods (#656), then Chaos Orbs until a roll keeps the fracture and adds the Life (`test_fractured_starts.hand`)."""
    return hand()[1]


@pytest.mark.parametrize("settings", [BY_LABEL, BY_KIND], ids=["by-label", "by-kind"])
def test_with_no_price_the_fractured_start_is_planned_with_the_named_actions_it_takes_and_gets_its_break_even(settings):
    assert normal_target().start_item.rarity is Rarity.NORMAL

    plan = plan_target(TOY, normal_target(), price_file(), settings)

    assert plan.starts.chosen.key == "plain" and not [limit for limit in plan.limits if limit.kind == NAMED_UNREACHED]  # a Normal start takes them all
    speed = row(plan, SPEED_KEY)
    assert speed.outcome == NOT_PRICED and "action label" not in speed.note and "no plan from it" not in speed.note
    assert speed.mean_remaining == pytest.approx(crafting(), rel=1e-9)
    assert speed.break_even == pytest.approx(plan.starts.total - crafting(), rel=1e-9) and speed.break_even > 0


def test_named_methods_by_label_or_by_kind_give_the_fractured_start_the_same_break_even():
    by_label, by_kind = (row(plan_target(TOY, normal_target(), price_file(), settings), SPEED_KEY) for settings in (BY_LABEL, BY_KIND))
    assert by_label.break_even == pytest.approx(by_kind.break_even, rel=1e-12)


def test_with_no_methods_named_the_fractured_start_is_still_weighed():
    plan = plan_target(TOY, normal_target(), price_file(), PlanSettings())
    speed = row(plan, SPEED_KEY)
    assert speed.outcome == NOT_PRICED and speed.mean_remaining is not None and speed.mean_remaining <= crafting() * (1 + 1e-9)


def test_a_stated_price_under_the_break_even_makes_the_fractured_start_the_plan_and_says_the_actions_it_cannot_take():
    unpriced = plan_target(TOY, normal_target(), price_file(), BY_LABEL)
    even = row(unpriced, SPEED_KEY).break_even
    price = even - 1.0

    plan = plan_target(TOY, normal_target(), price_file(price), BY_LABEL)

    assert plan.starts.chosen.key == SPEED_KEY and plan.target.start_item.fractured_mods[0].mod_id == SPEED
    assert plan.start_price.chaos == price and plan.mean_remaining + plan.finish_value == pytest.approx(crafting(), rel=1e-9)
    assert plan.starts.total == pytest.approx(unpriced.starts.total - 1.0, rel=1e-9)
    (unreached,) = [limit for limit in plan.limits if limit.kind == NAMED_UNREACHED]
    assert set(unreached.labels) == set(MAGIC_LABELS) and unreached.guarantee.startswith("The plan is unaffected")
    assert {offer.label for offer in plan.offers} - {"restart"} == {"Chaos Orb", DRAW_LABEL}  # the draw of the listing's other mods (#656)
    view = SimpleNamespace(plan_kinds=lambda: set(), proof=None, page_limit_list=lambda: (unreached,), plain=lambda label: label, limit_line=limit_line)
    (said,) = not_covered(view)  # the page's list of what the plan does not cover: under "Cannot help this target", the plan unaffected
    assert said.startswith("Cannot help this target: ") and "Orb of Transmutation (no item made from this start item takes it)" in said


def test_a_stated_price_above_the_break_even_leaves_the_plain_start():
    unpriced = plan_target(TOY, normal_target(), price_file(), BY_LABEL)
    even = row(unpriced, SPEED_KEY).break_even

    plan = plan_target(TOY, normal_target(), price_file(even + 1.0), BY_LABEL)

    assert plan.starts.chosen.key == "plain" and plan.starts.total == pytest.approx(unpriced.starts.total, rel=1e-9)
    bought = row(plan, SPEED_KEY)
    assert bought.outcome == "planned" and bought.total == pytest.approx(unpriced.starts.total + 1.0, rel=1e-9)
