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


def rare(data, *mods, item_level=1, unrevealed=()):
    mods = [mod if isinstance(mod, ExplicitMod) else ExplicitMod(mod) for mod in mods]
    return Item.build(data, BOOTS, item_level, Rarity.RARE, mods, unrevealed=unrevealed)


def search(data, prices, target=SMALL, extra=(), replacing=False):
    """The search of `target` at `prices`; without `replacing`, the Perfect and Corrupted essences (#1920) are not offered."""
    offered = [offer for offer in offers_for(data, BOOTS, prices, replacing_essences=replacing, desecration=False).offered]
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
    key = search(data, snapshot).key
    assert not key.crafted
    crafted = rare(data, "MovementVelocity1", ExplicitMod("FireResist1", crafted=True))
    random = rare(data, "MovementVelocity1", "FireResist1")
    assert key(crafted) == key(random)
    magic = Item.build(data, BOOTS, 1, Rarity.MAGIC, [ExplicitMod("FireResist1", crafted=True)])
    assert key(magic).slots[0].crafted


def test_with_a_perfect_or_corrupted_essence_offered_the_crafted_mark_stays(data, snapshot):
    """The snapshot prices Essence of the Abyss, of Hysteria and of Horror, which act on these boots (#1920): each is refused on an
    item at its crafted limit (`essence.on_item_with_crafted_mod`), so the key keeps the crafted mark on a rare, on a junk mod too
    (`Junk.crafted`); the rest of the smaller key stays (no fall back to `state_of`)."""
    key = search(data, snapshot, replacing=True).key
    replacing = {type(offer.action) for offer in offers_for(data, BOOTS, snapshot, replacing_essences=True, desecration=False).offered} & {ReplaceWithEssence}
    assert replacing and key.reader is None and key.crafted and key.junk
    crafted = rare(data, "MovementVelocity1", ExplicitMod("IncreasedLife1", crafted=True))
    assert key(crafted) != key(rare(data, "MovementVelocity1", "IncreasedLife1"))
    assert key(crafted).junk == (dataclasses.replace(PREFIX_1000, crafted=True),)
    assert key(crafted) == key(rare(data, "MovementVelocity1", ExplicitMod("IncreasedMana1", crafted=True)))
    assert key(rare(data, "MovementVelocity1", "IncreasedLife1")) == key(rare(data, "MovementVelocity1", "IncreasedMana1"))


def test_the_plan_is_the_same_with_the_smaller_key_and_without_it(data, snapshot, monkeypatch):
    """Through the planner's entry: every action of the snapshot offered on the small target, the plan's mean cost is the same with
    the smaller key and with `state_of`'s (every action unclassed, so `Keying` falls back), over fewer states."""
    smaller = plan_target(SMALL, snapshot, data, base_price=BASE, replacing_essences=True, desecration=False)
    monkeypatch.setattr(keying_module, "POOL_ONLY_ON_A_RARE", ())
    monkeypatch.setattr(keying_module, "ESSENCE_FROM", Rarity.RARE)
    full = plan_target(SMALL, snapshot, data, base_price=BASE, replacing_essences=True, desecration=False)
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
    key = search(data, snapshot, target=target).key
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
    """As above with Essence of the Abyss, of Hysteria and of Horror offered (#1920), each also with either Crystallisation omen
    (#1934: its removal over the omen's side only, which the key holds as it holds a side's removable slots): the crafted mark
    stays, so the two rares of one key differ in which junk prefix they hold and its tier, not in a crafted mark. Each essence (its draw first, then a removal over
    one side or both, `essence.replace_mod_drawn_first`) and each rare orb gives them the same distribution over keys, on an item
    with room on both sides, with its prefixes full and with both sides full, with an unrevealed desecrated suffix and with the
    movement speed fractured; a crafted mod makes another key, and two crafted junk prefixes of one weight class are one key."""
    target = Target(BOOTS, 82, Rarity.RARE, (Requirement(("MovementVelocity",)),))
    key = search(data, snapshot, target=target, replacing=True).key
    assert key.reader is None and key.crafted
    replacing = [offer.action for offer in offers_for(data, BOOTS, snapshot, replacing_essences=True, desecration=False).offered if isinstance(offer.action, ReplaceWithEssence)]
    essences = ("CurrencyCorruptedEssenceAbyss", "CurrencyCorruptedEssenceHysteria", "CurrencyCorruptedEssenceHorror")
    # #1934: each essence with each omen too
    omens = ("", " with Omen of Sinistral Crystallisation", " with Omen of Dextral Crystallisation")
    assert {action.name for action in replacing} == {essence + omen for essence in essences for omen in omens}
    orbs = (*(orb(tier) for orb in (Exalted, actions_module.Chaos) for tier in actions_module.OrbTier), actions_module.Annulment())

    def by_key(item, action):
        if action.refusal(data, item) is not None:
            return action.refusal(data, item)
        found = {}
        for outcome in action.outcomes(data, item, key.meets):
            found[key(outcome.item)] = found.get(key(outcome.item), 0) + outcome.probability
        return found

    rest = (("ColdResist3", "ChaosResist2"), ("ColdResist3", "ChaosResist2", "StunThreshold4"))
    speed = ("MovementVelocity5", ExplicitMod("MovementVelocity5", fractured=True))
    for prefixes in ((), ("IncreasedLife5",), ("IncreasedLife5", "LocalIncreasedPhysicalDamageReductionRating5")):
        for suffixes in rest:
            for unrevealed in ((), (Side.SUFFIX,)):
                for movement in speed:
                    if unrevealed and len(suffixes) == 3:
                        continue
                    first = rare(data, movement, *prefixes, *suffixes, item_level=82, unrevealed=unrevealed)
                    swapped = tuple("IncreasedMana7" if mod == "IncreasedLife5" else mod for mod in prefixes)
                    second = rare(data, movement, *swapped, *suffixes, item_level=82, unrevealed=unrevealed)
                    assert key(first) == key(second)
                    for action in (*replacing, *orbs):
                        assert by_key(first, action) == by_key(second, action), (action.name, prefixes, suffixes, unrevealed)
    crafted = rare(data, "MovementVelocity5", ExplicitMod("IncreasedMana7", crafted=True), "ColdResist3", item_level=82)
    assert key(crafted) != key(rare(data, "MovementVelocity5", "IncreasedLife5", "ColdResist3", item_level=82))
    crafted_life = rare(data, "MovementVelocity5", ExplicitMod("IncreasedLife5", crafted=True), "ColdResist3", item_level=82)
    assert key(crafted) == key(crafted_life)
    for action in (*replacing, *orbs):
        assert by_key(crafted, action) == by_key(crafted_life, action), action.name


def test_a_group_a_replacing_essence_reads_is_not_junk(data, snapshot):
    """Essence of Hysteria gives MovementVelocity5 on these boots and is refused on an item that holds the group; with a goal that
    does not use movement speed, the group is junk while no Perfect or Corrupted essence is offered and a slot of its own once
    they are."""
    target = Target(BOOTS, 82, Rarity.RARE, (Requirement(("ColdResistance",)),))
    without = search(data, snapshot, target=target).key
    assert ("MovementVelocity",) in without.junk and not without.read
    key = search(data, snapshot, target=target, replacing=True).key
    assert ("MovementVelocity",) in key.read and ("MovementVelocity",) in key.read_free
    speed, life = (rare(data, "ColdResist3", mod, item_level=82) for mod in ("MovementVelocity5", "IncreasedLife5"))
    assert key(speed).junk == () and [slot.groups for slot in key(speed).slots] == [("MovementVelocity",), ("ColdResistance",)]
    assert len(key(life).junk) == 1
    # crafted, the item is at its crafted limit of one: every replacing essence is refused whatever its groups, so it is junk again
    crafted = rare(data, "ColdResist3", ExplicitMod("MovementVelocity5", crafted=True), item_level=82)
    assert [slot.groups for slot in key(crafted).slots] == [("ColdResistance",)] and key(crafted).junk[0].crafted


def test_movement_speed_on_tasalian_greaves_costs_what_it_cost_before_over_fewer_states(data):
    """T1 of the hand count on #1896: rare Tasalian Greaves of item level 82 with movement speed at the top tier, every action of the
    dated snapshot offered (its rare orbs and its base at 7.4 included) and Greater Essence of Ruin at 144 (`RUIN`). Before #1896 the
    search went through 39,537 states (the `state_of` key; 410 s and 5.15 GB on the server) to a mean cost of 91.45391608510009
    Exalted Orbs (measured on main 506b0de7); the smaller key gives the same plan over 8,095 states, the hand count's figure for it.
    The Perfect and Corrupted essences are not offered by default (#1920, #1936): with Essence of the Abyss, of Hysteria and of
    Horror offered (`replacing_essences=True`) the plan costs 91.43760168912335 over 31,268 states (138 s, 3.49 GB on the server).
    The 8,095 states are the search of every offer at once (`price_bound=False`); the price bound (#2047) gives the same mean over
    fewer."""
    prices = with_prices(load_price_file(PRICES), {RUIN_NAME: float(RUIN)})
    target = dataclasses.replace(MOVEMENT_SPEED_BOOTS, requirements=(Requirement(("MovementVelocity",)),))
    plan = plan_target(target, prices, data, price_bound=False, desecration=False)  # every offer at once: the key's own count
    assert plan.mean_cost == pytest.approx(91.45391608510009, rel=1e-9)
    assert plan.states == 8095
    bounded = plan_target(target, prices, data, desecration=False)  # the price bound (#2047): the same plan over the offers no dearer than it
    assert bounded.mean_cost == pytest.approx(plan.mean_cost, rel=1e-9) and bounded.states < plan.states
    thin = "a thin market, not a market price: {} trades counted that day (poe.ninja Essences, Runes of Aldur, read 2026-12-03)"
    assert plan.lines()[-1] == (  # a thin price named with its words (OR-8, #1947)
        f"Left out, offered only when asked (#1936, #2042): Fracturing Orb, Essence of Horror ({thin.format(2)}), Essence of Hysteria ({thin.format(3)}), "
        "Essence of the Abyss, Omen of Sinistral Crystallisation, Omen of Dextral Crystallisation."  # the omens: #1934
    )
    assert not any("Essence of the Abyss (" in line for line in plan.lines())


def test_the_planner_offers_a_perfect_or_corrupted_essence_as_a_replacement_and_a_lower_one_as_apply(data, snapshot):
    """`offers_for` (#1920): an essence of tier Perfect or Corrupted as `ReplaceWithEssence` when asked (`replacing_essences`), a
    lower one as `ApplyEssence`, each named by its English name in the plan; by default no Perfect or Corrupted essence (#1936)."""
    default = offers_for(data, BOOTS, snapshot, desecration=False).offered
    assert not any(isinstance(offer.action, ReplaceWithEssence) for offer in default)
    assert {type(offer.action) for offer in default} >= {ApplyEssence, Exalted}
    from crafting_system_poe2.planner.offers import action_name

    essences = [offer.action for offer in offers_for(data, BOOTS, snapshot, replacing_essences=True, desecration=False).offered if hasattr(offer.action, "essence_id")]
    for action in essences:
        tier = data.essences[action.essence_id].tier
        assert isinstance(action, ReplaceWithEssence) is (tier in ("Perfect", "Corrupted")), (action, tier)
        assert isinstance(action, ApplyEssence) is (tier not in ("Perfect", "Corrupted"))
    assert "Essence of the Abyss" in {action_name(data, action) for action in essences}


def test_a_read_group_set_of_weights_another_junk_set_shares_stays_explicit_even_crafted():
    """`keying._read_free` (checker of #1920): a read set is junk when crafted only if its weights are zero or its own. Were the
    read set ("A",) of the weights of ("B",), an Exalted Orb on an item holding crafted A would add B's mods (junk) and on one
    holding crafted B would add A's (an explicit slot): not one key."""
    shared, own, zero = ((10, 0), (5, 0)), ((7, 0), (5, 0)), ((0, 0), (0, 0))
    junk = {("A",): shared, ("B",): shared, ("C",): own, ("D",): zero, ("E",): zero}
    assert keying_module._read_free(junk, frozenset({("A",), ("C",), ("D",)})) == {("C",), ("D",)}


def test_every_outcome_of_the_search_holds_the_state_object_first_met_for_its_key(data, snapshot):
    """#1914: the solver keeps every outcome of every action until the solve, so an outcome holds the one `State` object the search
    first met for its key (the key of `item_of`), never an equal copy of its own: a copy per outcome was 61% of a rare search's
    memory. Walked over the small target with every action of the snapshot offered."""
    found = search(data, snapshot)
    seen, queue, outcomes = {found.start}, [found.start], 0
    while queue:
        built = list(found.actions(queue.pop()))
        held = {id(state) for state in found.item_of}
        for action in built:
            for outcome in action.outcomes:
                outcomes += 1
                assert id(outcome.state) in held, outcome.state
                if outcome.state not in seen:
                    seen.add(outcome.state)
                    queue.append(outcome.state)
    assert outcomes > len(seen) > 100


def test_with_essence_of_the_abyss_offered_a_rare_states_words_mark_its_crafted_mods(data, snapshot):
    """#1935: while a Perfect or Corrupted essence is offered the key keeps the crafted mark on a rare (`Keying.crafted`, #1920), so
    the plan's words of a rare state print '(crafted)' on its crafted mods and drop "crafted or not"; without one they keep them. The
    small target at item level 1 with the replacing essences offered (428 states, about 2 s): the plan uses Essence of the Abyss, and
    a lower essence makes rares with a crafted mod."""
    plan = plan_target(SMALL, snapshot, data, base_price=BASE, replacing_essences=True, desecration=False)
    lines = plan.lines()
    assert plan.crafted_kept and any(line.startswith("Essence of the Abyss (") for line in lines)
    assert not any("crafted or not" in line for line in lines)
    crafted_rares = [step for step in plan.steps if step.item.rarity is Rarity.RARE and any(mod.crafted for mod in step.item.mods)]
    assert crafted_rares
    for step in crafted_rares:  # a line names the first state of its move (`Plan.lines`): this one put first
        first = dataclasses.replace(plan, steps=(step, *(other for other in plan.steps if other is not step)))
        mods = ", ".join(f"{mod.mod_id}{' (crafted)' if mod.crafted else ''}" for mod in step.item.mods)
        words = f"on a rare item with {mods} (or another tier of the same groups that meets the same requirements; a mod"
        assert any(words in line for line in first.lines()), mods
    plain = plan_target(SMALL, snapshot, data, base_price=BASE, desecration=False)
    assert not plain.crafted_kept and not any("(crafted)" in line for line in plain.lines() if "on a rare item" in line)
    assert any("crafted or not" in line for line in plain.lines() if "on a rare item" in line)


def test_a_rare_states_words_follow_what_the_key_holds(data):
    """#1935: the words of a rare state by what the key holds: the crafted mark dropped and junk merged (the default key), the mark
    kept (`Keying.crafted`), and a key that is `state_of`'s (`Keying.reader` set: mark kept, no junk merged)."""
    from crafting_system_poe2.planner.entry import _described

    item = rare(data, "MovementVelocity1", ExplicitMod("FireResist1", crafted=True))
    same = "another tier of the same groups that meets the same requirements"
    junk = "; a mod the target does not use may also be one of another group of the same side and pool weights"
    assert _described(item, False) == f"a rare item with FireResist1, MovementVelocity1 (or {same}; crafted or not{junk})"
    assert _described(item, True) == f"a rare item with FireResist1 (crafted), MovementVelocity1 (or {same}{junk})"
    assert _described(item, True, False) == f"a rare item with FireResist1 (crafted), MovementVelocity1 (or {same})"
