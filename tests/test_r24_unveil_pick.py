"""R24 step 9, the pick from the unveil offer (read13 tally2 and tally3, `.claude/scratch/handoff-r24-unveil.md`).

The page said a Movement Speed mod with Avoid being Chilled was "taken over the mods below on some offers" and that it "blocks the Movement
Speed asked, so it goes on to step 6". The plan's own values say otherwise: on every offer without the Onslaught mod the picks it keeps
cost the same to the end within 0.04%, so which is taken makes no difference, and the items go on by their prefixes. The pick lines are
now read off the plan's values (`PICK_TIE`): a mod that is the one best pick wherever it is shown is taken whenever it is shown; picks
that tie are one "any of the mods shown" line, which names each blocking mod with every mod of its kind (the Chill and the not-Hit-Recently
Movement Speed are one kind of the offer).
"""

from types import SimpleNamespace

import pytest
from abstraction_support import real_game_data

from crafting_system.abstraction import Abstraction, Goal, Wanted
from crafting_system.actions import Pick, Unveil, VeiledChaosOrb
from crafting_system.cli._route_view import ALIKE_WORDS, DECIDE, PICK_TIE, _View, chance_text
from crafting_system.items import Item, Rarity, veiled_placeholder

ONSLAUGHT = "MS / Onslaught"
CHILL = "MS / Avoid Chilled"
NOT_HIT = "MS / if not Hit Recently"
LIFE = "Life / Mana regen"
FOCUS = "Evasion while Focused"
BOTH = "Evasion / ES / Life"


def offer(share, shown, taken):
    return (share, tuple(shown), taken)


def test_the_r24_offers_read_as_take_onslaught_whenever_shown_else_any_of_them():
    # the plan's own shares (handoff-r24-unveil.md table 1): Onslaught shown 32.6%, the rest 67.4% where every pick costs the same
    offers = [
        offer(0.326, (LIFE, FOCUS, ONSLAUGHT), ONSLAUGHT),
        offer(0.652, (LIFE, FOCUS, CHILL), LIFE),
        offer(0.022, (LIFE, FOCUS, BOTH), LIFE),
    ]
    ties = [frozenset({ONSLAUGHT}), frozenset({LIFE, FOCUS, CHILL}), frozenset({LIFE, FOCUS, BOTH})]
    blockers = {CHILL: ("Movement Speed", (CHILL, NOT_HIT))}
    mostly = {ONSLAUGHT: "the target", LIFE: "step 5 (Beastcraft)"}
    lines = _View._tied_pick_lines(None, offers, ties, blockers, mostly, 1.0)
    assert lines[0] == f"{ONSLAUGHT}, whenever it is shown: taken on ≈33% of unveils; it goes on to the target"
    assert lines[1] == (
        f"else any of the mods shown: which one is taken makes no difference to the cost (the plan's costs for them differ by less than {PICK_TIE:.1%}),"
        f" and that includes {CHILL} and {NOT_HIT}, which each block the Movement Speed asked (one family): the later steps replace them;"
        f' taken on ≈67% of unveils; where the item goes then is under "{DECIDE}"'
    )
    assert len(lines) == 2  # no third line: the mod taken on ties is no rule of its own, and no cause is given for where it goes
    assert not any("on some offers" in line or "so it goes on to" in line for line in lines)


def test_a_mod_best_on_some_offers_only_says_what_tells_them_apart_or_that_the_page_cannot():
    # the Chill mod is the one best beside the Evasion / ES / Life mod alone, and one of a tie beside Life and Focus
    apart = [offer(0.5, (LIFE, FOCUS, CHILL), LIFE), offer(0.3, (CHILL, BOTH), CHILL), offer(0.2, (BOTH, ONSLAUGHT), ONSLAUGHT)]
    ties = [frozenset({LIFE, FOCUS, CHILL}), frozenset({CHILL}), frozenset({ONSLAUGHT})]
    lines = _View._tied_pick_lines(None, apart, ties, {}, {CHILL: "step 6", ONSLAUGHT: "the target"}, 1.0)
    assert lines[0].startswith(f"{ONSLAUGHT}, whenever it is shown")
    assert lines[1] == f"else {CHILL}: taken only when the window shows none of the mods below, on {chance_text(0.3)} of unveils; it goes on to step 6"
    # the same mod passed over on an offer that shows it with a mod of the tie: no condition the page can name
    mixed = [offer(0.5, (LIFE, FOCUS, CHILL), LIFE), offer(0.3, (CHILL, LIFE, BOTH), CHILL)]
    lines = _View._tied_pick_lines(None, mixed, [frozenset({LIFE, FOCUS, CHILL}), frozenset({CHILL})], {}, {}, 1.0)
    assert lines[0].startswith(f"{CHILL}: taken over the others on some offers ({ALIKE_WORDS})")
    assert lines[1].startswith("else any of the mods shown")


class Fake:
    """A view of three offer mods by position, the plan's values of the picks it keeps given by hand."""

    _tie_group = _View._tie_group

    def __init__(self, values, taken, roles):
        self.values, self.taken, self.roles = values, taken, roles
        self.names = (LIFE, FOCUS, CHILL)
        self.ab = SimpleNamespace(offered_kind_ids=lambda state, i: ("chill", "not-hit") if i == 2 else ("id",))

    def _pick_values(self, made):
        return None if self.values is None else (self.values, self.taken)

    def _offer_role(self, offered, position):
        return self.roles[position]

    def _mod(self, mod_id):
        return {"life": LIFE, "focus": FOCUS, "chill": CHILL, "not-hit": NOT_HIT}[mod_id]

    def _taken(self, made):
        return self.names[self.taken]


MADE = SimpleNamespace(offered=SimpleNamespace(offer=(SimpleNamespace(mod_id="life"), SimpleNamespace(mod_id="focus"), SimpleNamespace(mod_id="chill"))))
JUNK, BLOCKS = ("junk", ""), ("blocks", "Movement Speed")


def test_picks_within_the_tie_are_one_group_and_a_pick_not_kept_joins_by_its_role():
    blockers = {}
    # R24's main item: Pick 1 and Pick 3 cost 922.7 c, Pick 2 is not in the saved plan; its mod is junk like the Life one
    group = Fake({0: 922.7, 2: 922.7 * (1 + PICK_TIE / 2)}, 0, (JUNK, JUNK, BLOCKS))._tie_group(MADE, blockers)
    assert group == {LIFE, FOCUS, CHILL}
    assert blockers == {CHILL: ("Movement Speed", (CHILL, NOT_HIT))}  # named with every mod of its kind
    # a pick dearer than the tie is no member; a mod not kept whose role is in no member stays out
    assert Fake({0: 922.7, 2: 922.7 * (1 + 3 * PICK_TIE)}, 0, (JUNK, BLOCKS, BLOCKS))._tie_group(MADE, {}) == {LIFE}
    # the Onslaught offer: the goal (0) against 922.7: the one best
    assert Fake({0: 922.7, 2: 0.0}, 2, (JUNK, JUNK, ("wanted", "")))._tie_group(MADE, {}) == {CHILL}


def test_no_values_or_a_plan_pick_that_is_not_the_cheapest_leaves_the_old_lines():
    assert Fake(None, 0, (JUNK, JUNK, JUNK))._tie_group(MADE, {}) is None
    assert Fake({0: 950.0, 2: 922.7}, 0, (JUNK, JUNK, JUNK))._tie_group(MADE, {}) is None


BOOTS = "Metadata/Items/Armours/Boots/BootsDexInt1"  # Wrapped Boots, as test_abstraction_veiled_real
MS_ONSLAUGHT = "JunMasterVeiledMovementVelocityAndOnslaughtOnKill"
MS_CHILL = "JunMasterVeiledMovementVelocityAndCannotBeChilled__"
MS_NOT_HIT = "JunMasterVeiledMovementVelocityAndMovementVelocityIfNotHitRecently"
LIFE_REGEN = "JunMasterVeiledBaseLifeAndManaRegen_"
FOCUS_EVASION = "JunMasterVeiledDodgeChanceDuringFocus_"


@pytest.fixture(scope="module")
def data():
    return real_game_data()


def test_the_chill_movement_speed_of_an_offer_stands_for_the_not_hit_one_too_on_real_boots(data):
    goal = Goal((Wanted(frozenset({MS_ONSLAUGHT})),))
    ability = Abstraction(data, goal, BOOTS, 86, [VeiledChaosOrb(), Unveil(), Pick(1), Pick(2), Pick(3)], metamods=True)
    placeholder = veiled_placeholder(data, "VeiledPrefix")
    item = Item.build(data, base_id=BOOTS, item_level=86, rarity=Rarity.RARE, mods=(placeholder,), veil_offer=(FOCUS_EVASION, LIFE_REGEN, MS_CHILL))  # one Movement Speed mod an offer at most
    state = ability.compress(item)
    chill = next(i for i, entry in enumerate(state.offer) if MS_CHILL in ability.offered_kind_ids(state, i) or entry.mod_id == MS_CHILL)
    kinds = ability.offered_kind_ids(state, chill)
    assert MS_CHILL in kinds and MS_NOT_HIT in kinds  # one kind: the same family and nothing either gives the goal
    assert MS_ONSLAUGHT not in kinds
    for other in (i for i in range(len(state.offer)) if i != chill):  # the others stand for no Movement Speed mod
        assert not any("MovementVelocity" in mod_id for mod_id in ability.offered_kind_ids(state, other))
