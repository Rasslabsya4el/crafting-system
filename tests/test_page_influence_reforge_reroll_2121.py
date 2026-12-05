"""#2121: every Harvest reforge rerolls the item's mods, the influence one and the 'more likely' ones too, so a step that sends the item on
to one says which wanted mods it holds are thrown away there.

The crafter on R20 (#2116's branch): step 6 sent ≈79% of its items to step 11, Harvest Reforge Influence, and its note named only step
10's Harvest Reforge Fire. `_View.rerolls` counted the offer kinds `harvest-reforge`, `fossil-set`, `chaos-orb` and `alteration-orb`, not
`harvest-reforge-influence` nor `harvest-reforge-likelihood`, so `thrown` read the influence reforge as a step that must take a mod off on
every outcome, which it does not. Now one set holds every Harvest reforge (`HARVEST_REFORGES`), read by `rerolls` and by the side lock's
rule (`_View.REROLL_KINDS`).

Hand-worked case (the fixture belt of `test_page_thrown_back_1954`; the fixture data holds no influence mods, so the reforge here is the
"less likely" one, of the same kind as the influence one before the fix): the start holds a fractured Cold Resistance (wanted, kept by any
reroll), a Life mod (wanted) and a crafted All Damage. Step 2 takes the crafted mod off, and every item goes to step 3, the reforge, which
rerolls every mod but the fractured one: some outcomes lack Life. So step 2 says the Life it holds is thrown away there. Rules: OR-18, OR-46.
"""

from __future__ import annotations

import dataclasses
from types import SimpleNamespace

import pytest
import route_view_support as support
from items_support import DATA, roll
from route_view_support import COLD_REQ, FRACTURED_COLD, LIFE, belt, crafted_damage, hand_input

from crafting_system.actions import HarvestReforgeLikelihood
from crafting_system.cli import Offer
from crafting_system.targets import Requirement
from crafting_system.cli._route_view import HARVEST_REFORGES, REROLLING_KINDS, _View, build_section
from crafting_system.prices import PriceEntry

ACTION = HarvestReforgeLikelihood(more=False)  # "less likely": the held Life is likelier to go, so some outcomes lack it
REFORGE = ACTION.label()
FIRE_REQ = Requirement("FireResistance", None, frozenset({"FireResist1"}))  # a suffix the start lacks: the reforge can finish the item


def _notes(row) -> list[str]:
    return next((list(line.text for line in field.lines) for field in row.player if field.label == "Note"), [])


@pytest.fixture
def likelihood_offers(monkeypatch):
    action = ACTION
    monkeypatch.setattr(support, "OFFERS", (*support.OFFERS, Offer(REFORGE, action, dict(action.resources(DATA)), kind="harvest-reforge-likelihood")))
    monkeypatch.setattr(support, "ACTIONS", (*support.ACTIONS, action))
    prices = dict(support.PRICES.prices)
    for name in action.resources(DATA):
        prices[name] = PriceEntry(0.01, "poe.ninja", None, None, support.EXCHANGE_LINE)
    monkeypatch.setattr(support, "PRICES", dataclasses.replace(support.PRICES, prices=prices))


def test_every_harvest_reforge_counts_as_a_reroll_in_one_place():
    assert HARVEST_REFORGES == {"harvest-reforge", "harvest-reforge-influence", "harvest-reforge-likelihood"}
    assert HARVEST_REFORGES <= REROLLING_KINDS and HARVEST_REFORGES <= _View.REROLL_KINDS
    for kind in HARVEST_REFORGES:
        offer = SimpleNamespace(label="any reforge", offer=SimpleNamespace(kind=kind))
        view = SimpleNamespace(plan=SimpleNamespace(offer_of=lambda action, offer=offer: offer), data=SimpleNamespace(essences={}))
        assert _View.rerolls(view, SimpleNamespace(action=SimpleNamespace(label="any reforge")))


def test_a_step_that_sends_the_item_to_a_likelihood_reforge_names_the_wanted_mods_it_throws_away_there(likelihood_offers):
    start = crafted_damage(belt(FRACTURED_COLD, roll("IncreasedLife3")))
    section = build_section(hand_input(start, (COLD_REQ, LIFE, FIRE_REQ), lambda state, ab: "Remove Crafted Mods" if state.crafted else REFORGE), DATA)
    remove = next(row for row in section.rows if row.title.endswith("Remove Crafted Mods"))
    reforge = next(row for row in section.rows if row.title.startswith(REFORGE))
    thrown = [note for note in _notes(remove) if f"(step {reforge.number}" in note or f"step {reforge.number} ({REFORGE})" in note]
    assert len(thrown) == 1, _notes(remove)
    assert "which rerolls the item" in thrown[0] and "maximum Life" in thrown[0] and "Cold Resistance" not in thrown[0], thrown[0]
    assert any(note.startswith("Each use rerolls the mods") for note in _notes(reforge)), _notes(reforge)  # the reforge says so itself
