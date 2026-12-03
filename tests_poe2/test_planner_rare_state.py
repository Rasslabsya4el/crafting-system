"""The smaller key of a rare item's state (#1896, `abstraction/keying.py`): on a rare item the crafted mark is dropped and a junk mod
is held as its side and the pool weights it blocks, while every offered action reads of a rare only what the pool reads.

Data and prices as `test_planner_rare.py` (the planner's excerpt; the snapshot without its `bases`, the base stated at 1 Exalted
Orb). The small target: rare boots of item level 1 with MovementVelocity1 and FireResist1. At item level 1 the pool is one tier of
each of eleven ladders (`test_planner_rare.test_alchemy_on_each_base_at_item_level_1`): prefixes IncreasedLife1, IncreasedMana1,
LocalIncreasedPhysicalDamageReductionRating1 (group BaseLocalDefences), MovementVelocity1, 1000 each; suffixes
ArmourAppliesToElementalDamage1, ColdResist1, FireResist1, LifeRegeneration1, LightningResist1, Strength1, 1000 each, and
StunThreshold1, 800. No ladder reaches the Greater or Perfect floors (35, 50), so the floors keep each one's only tier
(`currency_tier.best_tier_stays`). So the junk prefixes share one weight class (1000 under each floor), the junk suffixes but
StunThreshold share another, and StunThreshold (800) is a class of its own: two junk groups that share weights, and two that do not.
"""

import dataclasses
import inspect
from fractions import Fraction

import pytest
from test_planner_entry import BOOTS, PRICES, RUIN, RUIN_NAME, data, with_prices  # noqa: F401 (data: the fixture)
from test_planner_rare import BASE, snapshot  # noqa: F401 (snapshot: the fixture)

from crafting_system_poe2 import actions as actions_module
from crafting_system_poe2.abstraction import POOL_ONLY_ON_A_RARE, READS_CRAFTED_AND_ITS_GROUPS, Junk, keying as keying_module
from crafting_system_poe2.actions import ActionRefused, ApplyEssence, Exalted, ReplaceWithEssence
from crafting_system_poe2.items import ExplicitMod, Item, Rarity, Side
from crafting_system_poe2.planner import offers_for, plan_target
from crafting_system_poe2.planner.offers import Offer
from crafting_system_poe2.planner.search import Search
from crafting_system_poe2.prices.price_file import load_price_file
from crafting_system_poe2.targets import MOVEMENT_SPEED_BOOTS, Requirement, Target, resolve_target

SMALL = Target(BOOTS, 1, Rarity.RARE, (Requirement(("MovementVelocity",)), Requirement(("FireResistance",))))
FLOORS = (None, 35, 50)  # the Exalted and Chaos Orbs' floors: plain, Greater, Perfect
PREFIX_1000 = Junk(Side.PREFIX, ((1000, 0),) * 3)
SUFFIX_1000 = Junk(Side.SUFFIX, ((0, 1000),) * 3)
SUFFIX_800 = Junk(Side.SUFFIX, ((0, 800),) * 3)


def rare(data, *mods, item_level=1):
    return Item.build(data, BOOTS, item_level, Rarity.RARE, [mod if isinstance(mod, ExplicitMod) else ExplicitMod(mod) for mod in mods])


def search(data, prices, target=SMALL, extra=(), replacing=True):
    """The search of `target` at `prices`; without `replacing`, the Perfect and Corrupted essences (#1920) are not offered."""
    offered = [offer for offer in offers_for(data, BOOTS, prices).offered if replacing or not isinstance(offer.action, ReplaceWithEssence)]
    offers = (*offered, *extra)
    start = Item.build(data, BOOTS, target.item_level, Rarity.NORMAL)
    return Search(data, resolve_target(target, data), offers, start, BASE.exalted)


def test_junk_groups_that_share_weights_are_one_key_and_those_that_do_not_are_two(data, snapshot):
    key = search(data, snapshot).key
    assert key.reader is None and key.floors == FLOORS
    life_cold = key(rare(data, "MovementVelocity1", "IncreasedLife1", "ColdResist1"))
    mana_lightning = key(rare(data, "MovementVelocity1", "IncreasedMana1", "LightningResist1"))
    life_stun = key(rare(data, "MovementVelocity1", "IncreasedLife1", "StunThreshold1"))
    assert life_cold == mana_lightning
    assert life_cold.junk == (PREFIX_1000, SUFFIX_1000) and life_stun.junk == (PREFIX_1000, SUFFIX_800)
    assert life_cold != life_stun
    assert [slot.groups for slot in life_cold.slots] == [("MovementVelocity",)]  # the goal's groups stay explicit
    fire = key(rare(data, "MovementVelocity1", "IncreasedLife1", "FireResist1"))
    assert [slot.meets for slot in fire.slots] == [(0,), (1,)] and fire.junk == (PREFIX_1000,)
    magic = Item.build(data, BOOTS, 1, Rarity.MAGIC, [ExplicitMod("IncreasedLife1")])
    assert key(magic).junk == () and key(magic).slots[0].groups == ("IncreasedLife",)  # a magic item's state is unchanged


def test_an_exalted_orb_on_two_items_of_one_key_by_hand(data, snapshot):
    """On MovementVelocity1, IncreasedLife1, StunThreshold1 a plain Exalted Orb draws from 8000: the prefixes IncreasedMana1 and the
    armour (2000, junk of class 1000), the suffixes ArmourAppliesToElementalDamage1, ColdResist1, LifeRegeneration1,
    LightningResist1, Strength1 (5000, junk of class 1000) and FireResist1 (1000, the goal's). Three keys, 2/8, 5/8, 1/8; and the
    same on MovementVelocity1, IncreasedMana1, StunThreshold1, an item of the same key."""
    key = search(data, snapshot).key

    def by_key(item):
        found = {}
        for outcome in Exalted().outcomes(data, item, key.meets):
            found[key(outcome.item)] = found.get(key(outcome.item), 0) + outcome.probability
        return found

    life, mana = (rare(data, "MovementVelocity1", prefix, "StunThreshold1") for prefix in ("IncreasedLife1", "IncreasedMana1"))
    assert key(life) == key(mana)
    found = by_key(life)
    assert found == by_key(mana)
    assert sorted(found.values()) == [Fraction(1, 8), Fraction(2, 8), Fraction(5, 8)]
    assert found[key(rare(data, "MovementVelocity1", "IncreasedLife1", "StunThreshold1", "FireResist1"))] == Fraction(1, 8)
    assert found[key(rare(data, "MovementVelocity1", "IncreasedLife1", "StunThreshold1", "IncreasedMana1"))] == Fraction(2, 8)
    assert found[key(rare(data, "MovementVelocity1", "IncreasedLife1", "StunThreshold1", "ColdResist1"))] == Fraction(5, 8)


def test_the_crafted_mark_is_dropped_on_a_rare_and_kept_on_a_magic_item(data, snapshot):
    key = search(data, snapshot, replacing=False).key
    assert not key.crafted
    crafted = rare(data, "MovementVelocity1", ExplicitMod("FireResist1", crafted=True))
    random = rare(data, "MovementVelocity1", "FireResist1")
    assert key(crafted) == key(random)
    magic = Item.build(data, BOOTS, 1, Rarity.MAGIC, [ExplicitMod("FireResist1", crafted=True)])
    assert key(magic).slots[0].crafted


def test_with_a_perfect_or_corrupted_essence_offered_the_crafted_mark_stays_and_a_crafted_mod_is_never_junk(data, snapshot):
    """The snapshot prices Essence of the Abyss, of Hysteria and of Horror, which act on these boots (#1920): each is refused on an
    item at its crafted limit (`essence.on_item_with_crafted_mod`), so the key keeps the crafted mark on a rare, and a crafted mod of
    a junk group stays a slot of its own; the rest of the smaller key stays (no fall back to `state_of`)."""
    key = search(data, snapshot).key
    replacing = {type(offer.action) for offer in offers_for(data, BOOTS, snapshot).offered} & {ReplaceWithEssence}
    assert replacing and key.reader is None and key.crafted and key.junk
    crafted = rare(data, "MovementVelocity1", ExplicitMod("IncreasedLife1", crafted=True))
    assert key(crafted) != key(rare(data, "MovementVelocity1", "IncreasedLife1"))
    assert [(slot.groups, slot.crafted) for slot in key(crafted).slots] == [(("IncreasedLife",), True), (("MovementVelocity",), False)]
    assert key(crafted).junk == ()
    assert key(rare(data, "MovementVelocity1", "IncreasedLife1")) == key(rare(data, "MovementVelocity1", "IncreasedMana1"))


def test_the_plan_is_the_same_with_the_smaller_key_and_without_it(data, snapshot, monkeypatch):
    """Through the planner's entry: every action of the snapshot offered on the small target, the plan's mean cost is the same with
    the smaller key and with `state_of`'s (every action unclassed, so `Keying` falls back), over fewer states."""
    smaller = plan_target(SMALL, snapshot, data, base_price=BASE)
    monkeypatch.setattr(keying_module, "POOL_ONLY_ON_A_RARE", ())
    monkeypatch.setattr(keying_module, "ESSENCE_FROM", Rarity.RARE)
    full = plan_target(SMALL, snapshot, data, base_price=BASE)
    assert smaller.mean_cost == pytest.approx(full.mean_cost, rel=1e-9)
    assert smaller.states < full.states


class _ReadsTheCraftedMark:
    """An action not classed by `keying.py`, as a Perfect essence (#1866) would be: it removes a crafted mod from a rare."""

    name = "remove the crafted mod"

    def refusal(self, data, item):
        return None if any(mod.crafted for mod in item.mods) else "no crafted mod"

    def outcomes(self, data, item, lump=None):
        if self.refusal(data, item):
            raise ActionRefused("no crafted mod")
        return (actions_module.Outcome(dataclasses.replace(item, mods=tuple(m for m in item.mods if not m.crafted)), Fraction(1)),)


def test_an_offered_action_that_reads_more_of_a_rare_keeps_the_crafted_mark_and_the_junk(data, snapshot):
    """The day an action that reads the crafted mark (or a junk mod's groups) on a rare is offered, the search keys by `state_of`."""
    reader = _ReadsTheCraftedMark()
    key = search(data, snapshot, extra=(Offer(reader, 1.0),)).key
    assert key.reader is reader
    crafted = rare(data, "MovementVelocity1", ExplicitMod("FireResist1", crafted=True))
    assert key(crafted) != key(rare(data, "MovementVelocity1", "FireResist1"))
    assert key(rare(data, "MovementVelocity1", "IncreasedLife1")) != key(rare(data, "MovementVelocity1", "IncreasedMana1"))
    assert key(crafted).junk == ()


def test_every_action_of_actions_is_classed_and_no_essence_acts_on_a_rare(data):
    """A new action in `actions` fails here until `keying.py` says whether it reads more of a rare than the pool (then it belongs
    outside `POOL_ONLY_ON_A_RARE`, and the key falls back while it is offered). `ApplyEssence` is classed as acting on magic items
    only: every essence of the data, of every tier, is refused on a rare."""
    exported = {
        getattr(actions_module, name) for name in actions_module.__all__
        if inspect.isclass(getattr(actions_module, name)) and hasattr(getattr(actions_module, name), "outcomes")
    }  # fmt: skip
    exported.discard(actions_module.Action)
    assert exported == set(POOL_ONLY_ON_A_RARE) | set(READS_CRAFTED_AND_ITS_GROUPS)
    on_a_rare = rare(data, "MovementVelocity6", item_level=82)
    for essence_id in data.essences:
        with pytest.raises(ActionRefused):
            ApplyEssence(essence_id).outcomes(data, on_a_rare)


def test_at_item_level_82_two_items_of_one_key_give_every_rare_orb_the_same_outcomes_by_key(data, snapshot):
    """Item level 82, where the floors cut (35, 50: several tiers of a ladder, best tier stays) and IncreasedLife and IncreasedMana
    are the one pair of junk prefix groups of equal weights on these boots (9000, 4000, 2000 under no floor, 35, 50). Movement
    speed at the top tier wanted. Two rares that differ in which of the two they hold, in its tier, and in whether it is crafted (the
    Greater Essence of the Mind's IncreasedMana7) are one key, and every Exalted and Chaos Orb (three tiers) and the Orb of Annulment
    give them the same distribution over keys; holding the stun threshold instead (8800, 4800, 3200) is another key."""
    target = Target(BOOTS, 82, Rarity.RARE, (Requirement(("MovementVelocity",)),))
    key = search(data, snapshot, target=target, replacing=False).key
    assert key.junk[("IncreasedLife",)] == key.junk[("IncreasedMana",)] == ((9000, 0), (4000, 0), (2000, 0))
    first = rare(data, "MovementVelocity6", "IncreasedLife5", "ColdResist3", "ChaosResist2", item_level=82)
    second = rare(data, "MovementVelocity6", ExplicitMod("IncreasedMana7", crafted=True), "ColdResist3", "ChaosResist2", item_level=82)
    other = rare(data, "MovementVelocity6", "IncreasedLife5", "ColdResist3", "StunThreshold4", item_level=82)
    assert key(first) == key(second) != key(other)

    def by_key(item, action):
        found = {}
        for outcome in action.outcomes(data, item, key.meets):
            found[key(outcome.item)] = found.get(key(outcome.item), 0) + outcome.probability
        return found

    orbs = (*(orb(tier) for orb in (Exalted, actions_module.Chaos) for tier in actions_module.OrbTier), actions_module.Annulment())
    for orb in orbs:
        assert by_key(first, orb) == by_key(second, orb), orb.name


def test_at_item_level_82_with_the_replacing_essences_offered_two_items_of_one_key_give_the_same_outcomes_by_key(data, snapshot):
    """As above with Essence of the Abyss, of Hysteria and of Horror offered (#1920): the crafted mark stays, so the two rares of one
    key differ in which junk prefix they hold and its tier, not in a crafted mark. Each essence (its draw first, then a removal over
    one side or both, `essence.replace_mod_drawn_first`) and each rare orb gives them the same distribution over keys, on an item
    with room on both sides, with its prefixes full and with both sides full; a crafted mod makes another key."""
    target = Target(BOOTS, 82, Rarity.RARE, (Requirement(("MovementVelocity",)),))
    key = search(data, snapshot, target=target).key
    assert key.reader is None and key.crafted
    replacing = [offer.action for offer in offers_for(data, BOOTS, snapshot).offered if isinstance(offer.action, ReplaceWithEssence)]
    assert {action.name for action in replacing} == {
        "CurrencyCorruptedEssenceAbyss",
        "CurrencyCorruptedEssenceHysteria",
        "CurrencyCorruptedEssenceHorror",
    }
    orbs = (*(orb(tier) for orb in (Exalted, actions_module.Chaos) for tier in actions_module.OrbTier), actions_module.Annulment())

    def by_key(item, action):
        if action.refusal(data, item) is not None:
            return action.refusal(data, item) is not None
        found = {}
        for outcome in action.outcomes(data, item, key.meets):
            found[key(outcome.item)] = found.get(key(outcome.item), 0) + outcome.probability
        return found

    rest = (("ColdResist3", "ChaosResist2"), ("ColdResist3", "ChaosResist2", "StunThreshold4"))
    for prefixes in ((), ("IncreasedLife5",), ("IncreasedLife5", "LocalIncreasedPhysicalDamageReductionRating5")):
        for suffixes in rest:
            first = rare(data, "MovementVelocity5", *prefixes[:1], *prefixes[1:], *suffixes, item_level=82)
            swapped = tuple("IncreasedMana7" if mod == "IncreasedLife5" else mod for mod in prefixes)
            second = rare(data, "MovementVelocity5", *swapped, *suffixes, item_level=82)
            assert key(first) == key(second)
            for action in (*replacing, *orbs):
                assert by_key(first, action) == by_key(second, action), (action.name, prefixes, suffixes)
    crafted = rare(data, "MovementVelocity5", ExplicitMod("IncreasedMana7", crafted=True), "ColdResist3", item_level=82)
    assert key(crafted) != key(rare(data, "MovementVelocity5", "IncreasedLife5", "ColdResist3", item_level=82))


def test_a_group_a_replacing_essence_reads_is_not_junk(data, snapshot):
    """Essence of Hysteria gives MovementVelocity5 on these boots and is refused on an item that holds the group; with a goal that
    does not use movement speed, the group is junk while no Perfect or Corrupted essence is offered and a slot of its own once
    they are."""
    target = Target(BOOTS, 82, Rarity.RARE, (Requirement(("ColdResistance",)),))
    assert ("MovementVelocity",) in search(data, snapshot, target=target, replacing=False).key.junk
    assert ("MovementVelocity",) not in search(data, snapshot, target=target).key.junk


def test_movement_speed_on_tasalian_greaves_costs_what_it_cost_before_over_fewer_states(data):
    """T1 of the hand count on #1896: rare Tasalian Greaves of item level 82 with movement speed at the top tier, every action of the
    dated snapshot offered (its rare orbs and its base at 7.4 included) and Greater Essence of Ruin at 144 (`RUIN`). Before #1896 the
    search went through 39,537 states (the `state_of` key; 410 s and 5.15 GB on the server) to a mean cost of 91.45391608510009
    Exalted Orbs (measured on main 506b0de7); the smaller key gives the same plan over 8,095 states, the hand count's figure for it."""
    prices = with_prices(load_price_file(PRICES), {RUIN_NAME: float(RUIN)})
    target = dataclasses.replace(MOVEMENT_SPEED_BOOTS, requirements=(Requirement(("MovementVelocity",)),))
    plan = plan_target(target, prices, data)
    assert plan.mean_cost == pytest.approx(91.45391608510009, rel=1e-9)
    assert plan.states == 8095
