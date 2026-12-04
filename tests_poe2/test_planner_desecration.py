"""Desecration in plans (#2025), offered by default since the price bound (#2047; `desecration=False` turns it off): the bones
with the Necromancy omens, the reveal as the player's choice (with Omen of Abyssal Echoes as a reroll of the options) and the Orb
of Annulment with Omen of Light, offered by `offers_for` and planned by `plan_target`, each plan against a hand equation.

Data and prices: as `test_planner_rare.py` (the planner's excerpt, Tasalian Greaves with its whole pool of domain `item`: no exclusive
desecrated mod, so every reveal here shows ordinary mods; the dated snapshot without its `bases`). Prices of the snapshot (Exalted
Orbs): Orb of Alchemy 2.28833, Preserved Rib 1.5484, Ancient Rib 1494.77, Omen of Sinistral Necromancy 6.50049 (a thin line), Omen
of Dextral Necromancy 8.71036, Omen of Abyssal Echoes 61.0818, Orb of Annulment 201.421, Omen of Light 5527.16. The reveal costs
nothing (`desecration.reveal_costs_nothing`) and is given `FREE_SHARE` (1e-6) of the cheapest offer (`choice.py`), counted in the hand
equations as `free`.

At item level 1 the Greaves' pool is one tier of each of eleven ladders (`test_planner_rare_omens.WEIGHTS`): four prefixes (life,
mana, armour, movement speed: 1000 each) and seven suffixes.
"""

import dataclasses
from fractions import Fraction

from crafting_system.solver import Late

import pytest
from test_planner_entry import BOOTS, data  # noqa: F401 (data: the fixture)
from test_planner_rare import SPEED_1, greaves, only, snapshot  # noqa: F401 (snapshot: the fixture)
from test_planner_rare_omens import ALCHEMY, DEAR, alchemy_classes

from crafting_system_poe2.abstraction import state_of
from crafting_system_poe2.actions import ActionRefused, AnnulDesecrated, Annulment, Desecrate, Reveal, reveal_options
from crafting_system_poe2.items import ExplicitMod, Rarity, Side, StateError
from crafting_system_poe2.planner import NOT_PROVED, BoughtStart, StatedPrice, offers_for, plan_target
from crafting_system_poe2.planner import entry as entry_module
from crafting_system_poe2.planner.choice import FREE_SHARE
from crafting_system_poe2.planner.offers import FREE_WORDS
from crafting_system_poe2.planner.search import Meets

RIB = Fraction("1.5484")
SINISTRAL = Fraction("6.50049")
ECHOES = Fraction("61.0818")
SINISTRAL_NAME, DEXTRAL_NAME = "Omen of Sinistral Necromancy", "Omen of Dextral Necromancy"
ECHOES_NAME, LIGHT_NAME = "Omen of Abyssal Echoes", "Omen of Light"
REVEAL = "Reveal the desecrated mod at the Well of Souls"


def test_the_ribs_with_their_omens_the_reveals_and_light_are_offered_at_their_prices(data, snapshot):
    offers = offers_for(data, BOOTS, snapshot, desecration=True)
    found = {offer.action.name: offer for offer in offers.offered}
    price = {name: entry.exalted for name, entry in snapshot.prices.items()}
    for bone in ("Preserved Rib", "Ancient Rib"):
        assert found[bone].price == pytest.approx(price[bone])
        for omen in (SINISTRAL_NAME, DEXTRAL_NAME):
            assert found[f"{bone} with {omen}"].price == pytest.approx(price[bone] + price[omen])
    assert found[f"Preserved Rib with {SINISTRAL_NAME}"].marked.startswith(f"{SINISTRAL_NAME}: ")  # a thin line, said (OR-8)
    assert not any("Jawbone" in name or "Collarbone" in name or "Cranium" in name for name in found)  # boots take a Rib only
    cheapest = min(offer.price for offer in offers.offered if offer.action != Reveal())
    assert found[REVEAL].price == pytest.approx(FREE_SHARE * cheapest)
    assert found[REVEAL].marked == FREE_WORDS  # a figure that is no market price is said (OR-8)
    assert found[f"{REVEAL} with {ECHOES_NAME}"].price == pytest.approx(price[ECHOES_NAME])
    assert found[f"Orb of Annulment with {LIGHT_NAME}"].price == pytest.approx(price["Orb of Annulment"] + price[LIGHT_NAME])
    assert [item.name for item in offers.unpriced].count("Gnawed Rib") == 1  # no price in the snapshot


def test_no_bone_priced_offers_no_reveal_and_names_each_missing_good_once(data, snapshot):
    prices = dataclasses.replace(snapshot, prices={n: e for n, e in snapshot.prices.items() if not n.endswith(" Rib")})
    offers = offers_for(data, BOOTS, prices, desecration=True)
    assert not any(isinstance(offer.action, Desecrate | Reveal | AnnulDesecrated) for offer in offers.offered)
    unpriced = [item.name for item in offers.unpriced]
    assert all(unpriced.count(name) == 1 for name in ("Gnawed Rib", "Preserved Rib", "Ancient Rib"))


def test_an_ancient_bone_keeps_its_floor_with_the_slot_and_the_reveal_reads_it(data):
    """An Ancient Rib's slot keeps the reveal floor 40 (`desecration.ancient_floor_on_reveal`) on the item and in the state; a Preserved
    Rib's keeps none. An Orb of Annulment taking the slot off takes the floor with it. `Reveal.choices` shows the sets of
    `reveal_options` at the item's floor, each option the item with the slot revealed as that mod, marked desecrated."""
    item = greaves(data, Rarity.RARE, "IncreasedLife7", "FireResist7")
    (ancient,) = Desecrate("Ancient Rib", SINISTRAL_NAME).outcomes(data, item)
    (preserved,) = Desecrate("Preserved Rib", SINISTRAL_NAME).outcomes(data, item)
    assert ancient.item.unrevealed == (Side.PREFIX,) and ancient.item.unrevealed_floor == 40
    assert preserved.item.unrevealed == (Side.PREFIX,) and preserved.item.unrevealed_floor is None
    meets = Meets((frozenset({"MovementVelocity6"}),))
    assert state_of(ancient.item, data, meets) != state_of(preserved.item, data, meets)
    assert state_of(ancient.item, data, meets).unrevealed_floor == 40
    (annulled,) = [o for o in Annulment().outcomes(data, ancient.item) if not o.item.unrevealed]
    assert annulled.item.unrevealed_floor is None and annulled.item == item
    for bone, floor in ((ancient, 40), (preserved, None)):
        sets = Reveal().choices(data, bone.item, meets)
        expected = reveal_options(data, bone.item, Side.PREFIX, floor=floor, lump=meets)
        assert [probability for _, probability in sets] == [found.probability for found in expected]
        for (options, _), found in zip(sets, expected, strict=True):
            assert {next(m.mod_id for m in option.mods if m.desecrated) for option in options} == set(found.options)
            assert all(not option.unrevealed and option.unrevealed_floor is None for option in options)
    assert Reveal().choices(data, ancient.item, meets) != Reveal().choices(data, preserved.item, meets)  # the floor cuts low tiers
    with pytest.raises(StateError, match="no unrevealed slot"):
        dataclasses.replace(item, unrevealed_floor=40)


def test_light_removes_the_desecrated_mod_revealed_or_not_and_is_refused_without_one(data):
    item = greaves(data, Rarity.RARE, "IncreasedLife7", "FireResist7")
    slot = dataclasses.replace(item, unrevealed=(Side.PREFIX,), unrevealed_floor=40)
    assert [o.item for o in AnnulDesecrated().outcomes(data, slot)] == [item]
    revealed = dataclasses.replace(item, mods=(*item.mods, ExplicitMod("MovementVelocity6", desecrated=True)))
    assert [(o.item, o.probability) for o in AnnulDesecrated().outcomes(data, revealed)] == [(item, 1)]
    assert "no desecrated mod" in AnnulDesecrated().refusal(data, item)
    with pytest.raises(ActionRefused):
        AnnulDesecrated().outcomes(data, item)
    assert "no unrevealed" in Reveal().refusal(data, item)


def test_the_cheapest_plan_puts_a_sure_sided_slot_with_a_rib_and_keeps_movement_speed(data, snapshot):
    """Rare Greaves of item level 1 with MovementVelocity1 (`SPEED_1`), only the Orb of Alchemy, the Preserved Rib and Omen of
    Sinistral Necromancy priced, the base stated at 5,000 (`DEAR`, so a plan that can fail is dear). An Orb of Alchemy (2.28833) gives
    four mods (`test_planner_rare_omens.alchemy_classes`): movement speed among them (met), or k prefixes of the other three:

    - k = 1 (three suffixes: the suffix side full): a plain Rib (1.5484) puts the slot on the prefix side, the only free one; the
      reveal shows three of the three prefixes not held, movement speed among them, which the player keeps;
    - k = 2 (two prefixes, two suffixes): the Rib with Omen of Sinistral Necromancy (1.5484 + 6.50049) puts the slot on the prefix
      side; the reveal shows the two prefixes not held, movement speed one of them. The plain Rib would put it there with chance 1/2
      only, the rest a restart at 5,000;
    - k = 3 (the prefix side full): the Rib with Sinistral Necromancy removes one of the three prefixes and the slot is a prefix; the
      reveal shows the removed one and movement speed.

    Each reveal costs `free`. S = 2.28833 + p1 (1.5484 + free) + (p2 + p3) (1.5484 + 6.50049 + free); the mean is 5,000 + S. A player
    keeping a shown option at random would meet the target 1/3, 1/2 and 1/2 of the time: the plan's mean is the choice's."""
    classes = alchemy_classes()
    p1, p2, p3 = classes[1], classes[2], classes[3]
    free = Fraction(FREE_SHARE) * RIB
    hand = Fraction(DEAR.exalted) + ALCHEMY + p1 * (RIB + free) + (p2 + p3) * (RIB + SINISTRAL + free)

    priced = only(snapshot, "Orb of Alchemy", "Preserved Rib", SINISTRAL_NAME)
    plan = plan_target(SPEED_1, priced, data, base_price=DEAR, desecration=True)
    assert plan.mean_cost == pytest.approx(float(hand), rel=1e-12)
    assert plan.label == NOT_PROVED and plan.settled
    moves = {step.move.action for step in plan.steps}
    assert {"Orb of Alchemy", "Preserved Rib", f"Preserved Rib with {SINISTRAL_NAME}", REVEAL} <= moves
    assert plan.preferences and all(pref.tiers[0] == ("MovementVelocity1",) for _, pref in plan.preferences)
    text = "\n".join(plan.lines())
    assert "keep the first shown of, in this order: MovementVelocity1; then " in text
    without = plan_target(SPEED_1, only(snapshot, "Orb of Alchemy"), data, base_price=DEAR)
    assert plan.mean_cost < without.mean_cost
    assert plan_target(SPEED_1, priced, data, base_price=DEAR).mean_cost == plan.mean_cost  # offered by default (#2047)
    not_asked = plan_target(SPEED_1, priced, data, base_price=DEAR, desecration=False)  # turned off by the caller
    assert not_asked.mean_cost == pytest.approx(without.mean_cost) and not not_asked.preferences
    assert {item.name for item in not_asked.not_asked} >= {"Preserved Rib", f"Preserved Rib with {SINISTRAL_NAME}", REVEAL}
    assert any(line.startswith("Left out, desecration turned off by the caller (#2047): Preserved Rib") for line in not_asked.lines())


START_PRICE = StatedPrice(1000.0, "stated by #2025's test: a bought rare Greaves of item level 1 with three suffixes")
THREE_SUFFIXES = BoughtStart(BOOTS, 1, Rarity.RARE, ("ColdResist1", "FireResist1", "LightningResist1"), START_PRICE)


def test_with_abyssal_echoes_the_player_rerolls_when_movement_speed_is_not_shown(data, snapshot):
    """A bought rare Greaves of item level 1 with three suffixes (no prefix) at 1,000 (`THREE_SUFFIXES`), only the Preserved Rib and
    Omen of Abyssal Echoes priced. The Rib (1.5484) puts the slot on the prefix side (the suffix side is full); the reveal shows three
    of the four prefixes, all of weight 1000, so movement speed is the one left out with chance 1/4. A miss leaves a desecrated mod
    and nothing more to do: buy another such item (1,000) and start again.

    - with Echoes (61.0818) the player rerolls when movement speed is not shown: a miss 1/16. V = 1.5484 + 61.0818 + (1/16)(1000 + V),
      V = (62.6302 + 62.5) x 16/15 = 133.472;
    - without: V = 1.5484 + free + (1/4)(1000 + V) = 335.40, dearer.

    The mean is 1,000 + V."""
    free = Fraction(FREE_SHARE) * RIB
    price = Fraction(START_PRICE.exalted)
    echoes = (RIB + ECHOES + price / 16) / (1 - Fraction(1, 16))
    plain = (RIB + free + price / 4) / (1 - Fraction(1, 4))
    assert echoes < plain
    priced = only(snapshot, "Preserved Rib", ECHOES_NAME)
    plan = plan_target(SPEED_1, priced, data, start=THREE_SUFFIXES, desecration=True)
    assert plan.mean_cost == pytest.approx(float(price + echoes), rel=1e-12)
    assert [step.move.action for step in plan.steps if not step.move.restart] == ["Preserved Rib", f"{REVEAL} with {ECHOES_NAME}"]
    # the three other prefixes are junk of one pool weight (1000 prefix): one state, desecrated junk (`Junk.desecrated`), restarts
    assert sum(step.move.restart for step in plan.steps) == 1
    reveal = plan.steps[1]
    assert sorted(probability for _, probability in reveal.outcomes) == [Fraction(1, 16), Fraction(15, 16)]
    ((_, chosen),) = plan.preferences
    assert chosen.tiers == (("MovementVelocity1",), ("IncreasedLife1 (or another mod the target does not use, of the same pool weights)",))
    assert chosen.reroll_unless == ("MovementVelocity1",)
    assert "reroll the options once when none of MovementVelocity1 is shown" in "\n".join(plan.lines())
    no_omen = plan_target(SPEED_1, only(snapshot, "Preserved Rib"), data, start=THREE_SUFFIXES, desecration=True)
    assert no_omen.mean_cost == pytest.approx(float(price + plain), rel=1e-12)


def test_a_round_of_the_choice_that_does_not_end_leaves_the_last_rounds_plan(data, snapshot, monkeypatch):
    """A solve of the reaction loop past the first that a deadline stops (`Late`) does not refuse the plan (OR-39): the plan is the
    last round's, here the first, the walk's kernel, whose player keeps one of the distinct states a set shows at random. The three
    prefixes other than movement speed are one state (desecrated junk of one weight), so a set shows {junk} (1/4) or {movement
    speed, junk} (3/4), kept at random: met 3/4 x 1/2 = 3/8. The plain reveal (free) is taken over the Echoes one (its kernel the
    same, at 61.0818). V = (1.5484 + free + (5/8) 1000) / (3/8); the mean is 1,000 + V."""
    real = entry_module.solve_packed
    calls = []

    def stopped_after_one(*args, **kwargs):
        calls.append(1)
        if len(calls) > 1:
            raise Late("stopped by the test", 0.0, "a round")
        return real(*args, **kwargs)

    monkeypatch.setattr(entry_module, "solve_packed", stopped_after_one)
    plan = plan_target(SPEED_1, only(snapshot, "Preserved Rib", ECHOES_NAME), data, start=THREE_SUFFIXES, desecration=True)
    free = Fraction(FREE_SHARE) * RIB
    met = Fraction(3, 8)
    value = (RIB + free + (1 - met) * Fraction(START_PRICE.exalted)) / met
    assert not plan.settled and plan.rounds == 1 and len(calls) == 2
    assert plan.mean_cost == pytest.approx(float(Fraction(START_PRICE.exalted) + value), rel=1e-12)
    assert any(line.startswith("The choice at the reveals was still improving after 1 solves") for line in plan.lines())
