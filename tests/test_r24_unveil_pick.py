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


ABOUT = {
    CHILL: ("blocks", "Movement Speed", (CHILL, NOT_HIT)),
    LIFE: ("junk", "", (LIFE,)),
    FOCUS: ("junk", "", (FOCUS,)),
    BOTH: ("junk", "", (BOTH,)),
    ONSLAUGHT: ("wanted", "", (ONSLAUGHT,)),
}


def test_the_r24_offers_read_as_onslaught_then_life_then_focus_whenever_shown_and_the_rest_cost_alike():
    # the plan's own picks and ties (handoff-r24-unveil.md table 1): Onslaught alone; on every other offer the picks cost the same, the
    # plan taking Life, else Evasion while Focused on the item with a free prefix and the Chill Movement Speed on the one without
    offers = [
        offer(0.326, (LIFE, FOCUS, ONSLAUGHT), ONSLAUGHT),
        offer(0.430, (LIFE, FOCUS, CHILL), LIFE),
        offer(0.200, (LIFE, BOTH, CHILL), LIFE),
        offer(0.022, (FOCUS, BOTH, CHILL), FOCUS),
        offer(0.022, (FOCUS, BOTH, CHILL), CHILL),
    ]
    ties = [frozenset({ONSLAUGHT}), frozenset({LIFE, FOCUS, CHILL}), frozenset({LIFE, BOTH, CHILL}), frozenset({FOCUS, BOTH, CHILL}), frozenset({FOCUS, BOTH, CHILL})]
    mostly = {ONSLAUGHT: "the target", LIFE: "step 5 (Beastcraft)", FOCUS: "step 5 (Beastcraft)", CHILL: "step 6 (Orb of Annulment)"}
    lines = _View._tied_pick_lines(None, offers, ties, ABOUT, mostly, 1.0)
    assert lines == [
        f"{ONSLAUGHT}, whenever it is shown: taken on ≈33% of unveils; it goes on to the target",
        f"else {LIFE}, whenever it is shown: taken on {chance_text(0.63)} of unveils; it goes on to step 5 (Beastcraft)",
        # the plan took the Chill one on half of these: no destination of its own, and the blocking mod is the one not taken (it costs the same)
        f'else {FOCUS}, whenever it is shown: taken on {chance_text(0.044)} of unveils; where the item goes then is under "{DECIDE}"',
        f"on an offer without {ONSLAUGHT}, which of the mods is taken makes no difference to the cost (the plan's costs of the picks it weighed differ by less than"
        f' {PICK_TIE:.1%}): the order above is the one the list is made for, under "{DECIDE}"',
    ]
    assert not any("on some offers" in line or "blocks" in line for line in lines)  # no tie-break as a rule, no cause for where it goes


def test_a_mod_the_plan_takes_on_some_offers_only_says_what_tells_them_apart_or_that_the_page_cannot():
    apart = [offer(0.6, (LIFE, FOCUS), LIFE), offer(0.4, (LIFE, FOCUS), FOCUS)]
    single = [frozenset({LIFE}), frozenset({FOCUS})]
    rooms = [{"prefix": 1, "suffix": 0}, {"prefix": 0, "suffix": 0}]
    lines = _View._tied_pick_lines(None, apart, single, ABOUT, {}, 1.0, rooms)
    assert lines[0] == f'{LIFE}: taken on an item with 1 open prefix, on {chance_text(0.6)} of unveils; where the item goes then is under "{DECIDE}"'
    assert lines[1] == f'else {FOCUS}: taken on an item with no open prefix (the veiled mod is in the last one), on {chance_text(0.4)} of unveils; where the item goes then is under "{DECIDE}"'
    alike = _View._tied_pick_lines(None, apart, single, ABOUT, {}, 1.0, [rooms[0], rooms[0]])
    assert alike[0].startswith(f"{LIFE}: taken over the others on some offers ({ALIKE_WORDS})")
    assert len(alike) == 2  # no line saying the picks cost alike: they do not


def test_a_mod_of_a_kind_is_said_with_every_mod_of_it():
    lines = _View._tied_pick_lines(None, [offer(1.0, (CHILL, LIFE), CHILL)], [frozenset({CHILL})], ABOUT, {CHILL: "step 6"}, 1.0)
    assert lines == [f"{CHILL} or {NOT_HIT}, whenever it is shown: taken on 100% of unveils; it goes on to step 6"]


class Fake:
    """A view of three offer mods by position, the plan's values of the picks it keeps given by hand."""

    _tie_group = _View._tie_group

    def __init__(self, values, taken, roles, sides=("prefix", "prefix", "prefix")):
        self.values, self.taken, self.roles, self.sides = values, taken, roles, sides
        self.names = (LIFE, FOCUS, CHILL)
        self.ab = SimpleNamespace(offered_kind_ids=lambda state, i: ("chill", "not-hit") if i == 2 else (("life", "focus")[i],))

    def _pick_values(self, made):
        return None if self.values is None else (self.values, {i: [] for i in self.values}, self.taken)

    def _offer_role(self, offered, position):
        return self.roles[position]

    def _mod(self, mod_id):
        return {"life": LIFE, "focus": FOCUS, "chill": CHILL, "not-hit": NOT_HIT}[mod_id]

    def _side_of(self, mod_id):
        return self.sides[("life", "focus", "chill").index(mod_id)]

    def _taken(self, made):
        return self.names[self.taken]


MADE = SimpleNamespace(offered=SimpleNamespace(offer=(SimpleNamespace(mod_id="life"), SimpleNamespace(mod_id="focus"), SimpleNamespace(mod_id="chill"))))
JUNK, BLOCKS = ("junk", ""), ("blocks", "Movement Speed")


def test_picks_within_the_tie_are_one_group_and_a_pick_not_kept_joins_by_its_role_and_side():
    about = {}
    # R24's item with no free prefix: Pick 1 and Pick 3 cost 1,604.7 c, Pick 2 is not in the saved plan; its mod is junk like the Life one
    group = Fake({0: 1604.7, 2: 1604.7 * (1 + PICK_TIE / 2)}, 0, (JUNK, JUNK, BLOCKS))._tie_group(MADE, about)
    assert group == {LIFE, FOCUS, CHILL}
    assert about[CHILL] == ("blocks", "Movement Speed", (CHILL, NOT_HIT))  # named with every mod of its kind
    # a pick not kept of the other side joins no tie of prefixes (checker: it takes another free slot)
    assert Fake({0: 1604.7, 2: 1604.7}, 0, (JUNK, JUNK, BLOCKS), ("prefix", "suffix", "prefix"))._tie_group(MADE, {}) == {LIFE, CHILL}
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
