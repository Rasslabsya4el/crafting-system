"""The goal card says a wanted mod is fractured where every finished item holds it fractured (a line of #1800, OR-15, OR-47).

R04's route fractures the Essence of Insanity's Pierce with a Fracturing Orb; every quiver it finishes holds the Pierce fractured, but "What
you are making" drew it plain: `card_of_target` marks a leaf "fractured" only where the item it is given holds it fractured (its
fractured-start rule, #895), and the page gave it the start item, which holds none. The view now gives it the start item with the
fractured mods every finished item holds (`_View.finished_start`); a mod only some finished items hold fractured is not added.

Hand-made finished items on the fixture data: a Paua Amulet whose target asks the gem and the lowest Lightning Resistance by its mod.
"""

from collections import namedtuple
from types import SimpleNamespace

from targets_support import DATA

from crafting_system.abstraction import Status
from crafting_system.cli._route_card import card_of_target
from crafting_system.cli._route_view import _View
from crafting_system.items import Item, Rarity
from crafting_system.targets import parse_target

TARGET = """\
base: Paua Amulet
item_level: 84
requirements:
  - stat: "+1 to Level of all Lightning Skill Gems"
  - family: LightningResistance
    mod: LightningResist1
start_item:
  rarity: normal
start: given
"""
P, A = Status.PASSING, Status.ABSENT
Entry = namedtuple("Entry", "mod_id contribution")  # a fractured mod of an item state, as the abstraction keeps it (hashable)


def _view(*finished):
    """A view whose last step's goal edge holds items with the fractured mods `finished` (one tuple of (mod id, contribution) per item)."""
    target = parse_target(TARGET, DATA, source="amulet.yaml")
    states = [SimpleNamespace(fractured=tuple(Entry(mod_id, contribution) for mod_id, contribution in each)) for each in finished]
    step = SimpleNamespace(edges=(SimpleNamespace(kind="goal", states=tuple(states)),))
    ab = SimpleNamespace(goal=SimpleNamespace(leaves=(SimpleNamespace(mod_ids=frozenset({"gem"})), SimpleNamespace(mod_ids=frozenset({"LightningResist1"})))))
    return target, SimpleNamespace(flow=SimpleNamespace(steps=(step,)), start_item=target.start_item, data=DATA, ab=ab)


def _lightning(card):
    return next(slot for slot in card.suffixes if "Lightning Resistance" in slot.text)


def test_a_mod_every_finished_item_holds_fractured_is_marked_on_the_goal_card():
    target, view = _view([("LightningResist1", (A, P))], [("LightningResist1", (A, P))])
    item = _View.finished_start(view)
    assert item.rarity is Rarity.NORMAL and [mod.mod_id for mod in item.fractured_mods] == ["LightningResist1"]
    assert "fractured" in _lightning(card_of_target(DATA, target, item)).marks
    assert "fractured" not in _lightning(card_of_target(DATA, target, target.start_item)).marks  # the start item alone, as before


def test_a_mod_only_some_finished_items_hold_fractured_is_not_marked():
    target, view = _view([("LightningResist1", (A, P))], [])
    assert _View.finished_start(view) is target.start_item


def test_a_fractured_mod_of_a_leaf_that_takes_several_mods_is_not_added():
    """A leaf of several tiers: the abstraction may name a fractured mod of the family by one id for all, no tier a player holds (R12)."""
    target, view = _view([("LightningResist1", (A, P))], [("LightningResist1", (A, P))])
    view.ab.goal.leaves = (view.ab.goal.leaves[0], SimpleNamespace(mod_ids=frozenset({"LightningResist1", "LightningResist2"})))
    assert _View.finished_start(view) is target.start_item


def test_a_fractured_mod_no_wanted_mod_takes_is_not_added():
    target, view = _view([("FireResist1", (A, A))], [("FireResist1", (A, A))])
    assert _View.finished_start(view) is target.start_item


def test_an_unopened_listing_start_still_gets_the_mark():
    target, view = _view([("LightningResist1", (A, P))])
    view.start_item = Item(target.base_id, 84, Rarity.NORMAL, unopened=True)
    item = _View.finished_start(view)
    assert not item.unopened and "fractured" in _lightning(card_of_target(DATA, target, item)).marks
