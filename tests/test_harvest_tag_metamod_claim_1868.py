"""The claim of a Harvest reforge under `Cannot roll Attack / Caster Modifiers` (#1868) and where an answer names it.

The evidence (#1868, hand test H87): GGG's 3.27.0 note says the reforges that guarantee a mod type respect these metamods;
Craft of Exile's code still ignores them on every Harvest reforge (its pre-3.27 behaviour), and poedb's table copies it. The
planner keeps its rule (the first mod is filtered, a reforge with no allowed first mod is refused; the numbers are tested in
`test_actions_metamods_reforges.py`), cites the official note and marks the "first mod only" reading approximate.

Every Harvest reforge cites the claim, but the claim acts only on an item that holds one of the two metamods, so an answer names
it only when the item can hold one: on the start item, or put there by an action the policy takes (a bench craft of one, or an
action that adds a crafted mod it does not name, the Wild Bristle Matron). The R12 fixture's golden pages (a Harvest Reforge
Lightning on an amulet with no metamod, `test_cli_route_view.py`) are the run through the command: they do not name it.
"""

from dataclasses import dataclass, field
from types import SimpleNamespace

from items_support import AMULET, DATA

from crafting_system.actions import BenchCraft, HarvestReforge, HarvestReforgeLikelihood
from crafting_system.actions.beast_mods import WildBristleMatron
from crafting_system.cli._marking import HARVEST_TAG_METAMOD_CLAIM, approximate_inputs_of, may_hold_tag_metamod
from crafting_system.items import ExplicitMod, Item, Rarity
from crafting_system.rules import SourceKind, rule_by_id

NO_ATTACK = "IntMasterItemGenerationCannotRollAttackAffixes"
NO_CASTER = "StrDexMasterItemGenerationCannotRollCasterAffixes"
SCBC = "DexMasterItemGenerationCannotChangeSuffixes"
MULTI = "StrIntMasterItemGenerationCanHaveMultipleCraftedMods"


def crafted(mod_id: str) -> ExplicitMod:
    return ExplicitMod(mod_id, tuple(min(stat.min, stat.max) for stat in DATA.mods[mod_id].stats), crafted=True)


def amulet(*mod_ids: str) -> Item:
    return Item.build(DATA, base_id=AMULET, item_level=84, rarity=Rarity.RARE, mods=tuple(crafted(m) for m in mod_ids))


@dataclass(frozen=True)
class Step:
    """A solver action of a hand-made plan: it stands for the offer of one craft."""

    craft: object = field(compare=False)


def plan_of(start: Item) -> SimpleNamespace:
    """The parts of a plan that `approximate_inputs_of` reads, made by hand."""
    return SimpleNamespace(
        target=SimpleNamespace(start_item=start, base_id=start.base_id),
        offer_of=lambda step: SimpleNamespace(offer=SimpleNamespace(action=step.craft)),
        abstraction=SimpleNamespace(enchantment=None),
        starts=None,
    )


def named(plan, *crafts) -> set[str]:
    return {item.claim for item in approximate_inputs_of(plan, [Step(c) for c in crafts], DATA)}


def test_the_claim_cites_ggg_3_27_and_is_marked_approximate():
    rule = rule_by_id(HARVEST_TAG_METAMOD_CLAIM)

    assert rule.source_kind is SourceKind.OFFICIAL
    assert "Version_3.27.0" in rule.url
    assert "will now respect modifiers on items which restrict modifier types" in rule.quote
    assert rule.approximate  # "first mod only" and the likelihood reforges are the planner's reading, stated by no source (OR-23)
    assert "Craft of Exile" in rule.approximate_reason and "#182" in rule.approximate_reason
    assert "igcrca" in rule.statement  # Craft of Exile's contrary reading is named with its code place (OR-22)


def test_every_harvest_reforge_cites_the_claim():
    assert HARVEST_TAG_METAMOD_CLAIM in HarvestReforge("lightning").claims(DATA)
    assert HARVEST_TAG_METAMOD_CLAIM in HarvestReforgeLikelihood(more=True).claims(DATA)


def test_a_reforge_on_an_item_that_never_holds_the_metamod_does_not_name_it():
    plan = plan_of(amulet())

    assert not may_hold_tag_metamod(plan, [Step(HarvestReforge("lightning"))], DATA)
    assert HARVEST_TAG_METAMOD_CLAIM not in named(plan, HarvestReforge("lightning"))
    # a bench craft of another metamod (the suffix lock, the multimod) does not bring it either
    assert HARVEST_TAG_METAMOD_CLAIM not in named(plan, BenchCraft(SCBC), BenchCraft(MULTI), HarvestReforge("lightning"))


def test_a_bench_craft_of_either_metamod_names_it():
    plan = plan_of(amulet())

    for metamod in (NO_ATTACK, NO_CASTER):
        assert HARVEST_TAG_METAMOD_CLAIM in named(plan, BenchCraft(metamod), HarvestReforge("lightning"))


def test_an_action_that_adds_an_unnamed_crafted_mod_names_it():
    assert HARVEST_TAG_METAMOD_CLAIM in named(plan_of(amulet()), WildBristleMatron(), HarvestReforge("lightning"))


def test_a_start_item_that_holds_the_metamod_names_it():
    for metamod in (NO_ATTACK, NO_CASTER):
        assert HARVEST_TAG_METAMOD_CLAIM in named(plan_of(amulet(metamod)), HarvestReforge("lightning"))
    assert HARVEST_TAG_METAMOD_CLAIM not in named(plan_of(amulet(MULTI)), HarvestReforge("lightning"))


def test_a_likelihood_reforge_names_it_only_with_the_metamod():
    assert HARVEST_TAG_METAMOD_CLAIM not in named(plan_of(amulet()), HarvestReforgeLikelihood(more=True))
    assert HARVEST_TAG_METAMOD_CLAIM in named(plan_of(amulet()), BenchCraft(NO_ATTACK), HarvestReforgeLikelihood(more=True))


class Unreadable:
    """An action that cannot say what it adds from the data alone."""

    def adds(self, data=None, item=None):  # noqa: ANN001, ANN201
        raise ValueError("needs the item")


def test_an_action_whose_adds_cannot_be_read_counts_as_one_that_may():
    assert may_hold_tag_metamod(plan_of(amulet()), [Step(Unreadable()), Step(HarvestReforge("lightning"))], DATA)
