"""The target card and the title as a player counts them (#1533, #1614), the item bought for a paid opening (#1540), and a use that loses
the item (#1602): small hand-made cases on the fixture's real mods and the toy listing boots.

* #1533: R13's goal card drew the multimod, two `any mod or empty` and a group of three resistances on a belt's three suffixes. A k-of-n group
  whose members are on one side fills `at_least` of that side's slots, each "one of" its members; the side still has its capacity.
* #1614: R14's goal card drew the multimod its two crafted mods need as `any mod or empty`, and its title named those crafted mods as if
  rolled.
* #1540: a start bought as a Normal base (R08, R09) or at any rarity (R14) drew the item the orbs make in step 1; the orbs' step read as the
  free draw's ("Accepts: 4, 5 or 6 mods", the mods as its goal).

#1602 (a use that loses the item says that share first) is held in `test_cli_route_view.py`, on its restart route.
"""

from items_support import DATA, item
from listing_support import magic_toy, prices, rare_toy, target
from test_start_listing_paid import searched_at, with_scouring

from crafting_system.cli import make_plan
from crafting_system.cli._route_card import ANY_OR_EMPTY, EMPTY, Slot, card_of_target
from crafting_system.cli._route_view import build_section, page_title, route_input
from crafting_system.items import Side
from crafting_system.targets import KOfN, Requirement, StartKind, Target, start_price_key

BELT = "Metadata/Items/Belts/Belt3"
FIRE, COLD, LIGHTNING = "FireResist1", "ColdResist1", "LightningResist1"
DAMAGE = "JunMaster2AllDamage2_"  # a crafted prefix
LOCK = "StrMasterItemGenerationCannotChangePrefixes"  # a crafted suffix
MULTIMOD = "StrIntMasterItemGenerationCanHaveMultipleCraftedMods"


def leaf(mod_id: str) -> Requirement:
    return Requirement(None, mod_id, frozenset({mod_id}))  # the stat text is only a label here


def belt_target(*requirements) -> Target:
    return Target(BELT, 86, frozenset(), tuple(requirements), item(base_id=BELT, item_level=86), start=StartKind.GIVEN)


def slots(card) -> list[str]:
    return [slot.text for slot in card.suffixes]


# --- #1533: a group on one side fills its slots ------------------------------------------------------------


def test_a_group_of_two_of_three_suffixes_fills_two_suffix_slots_and_the_side_keeps_its_capacity():
    card = card_of_target(DATA, belt_target(leaf(LOCK), KOfN(2, (leaf(FIRE), leaf(COLD), leaf(LIGHTNING)))))

    # each slot names the members in the one mod format, with the tier they share (#1787: the short names beside the members again read as
    # five or six suffix lines on R13's belt of three)
    one_of = "one of +(6-11)% to Fire Resistance / +(6-11)% to Cold Resistance / +(6-11)% to Lightning Resistance"
    assert slots(card) == ["Prefixes Cannot Be Changed", one_of, one_of]  # three suffixes, never the lock, two open ones and three members
    assert card.suffixes[1] == Slot(one_of, "wanted", note="Fire Resistance, Cold Resistance: T1; Lightning Resistance: T8", stands_for="group")  # each tier with the members it is of, on the fixture's ladders
    (group,) = card.groups  # kept for the title's words, said in its two slots only: the group knows them (OR-15, said once)
    assert len(group.members) == 3 and group.slot == card.suffixes[1] and group.side is Side.SUFFIX
    assert card.prefixes == (ANY_OR_EMPTY,) * 3


def test_a_group_never_draws_more_slots_than_its_side_has_left():
    card = card_of_target(DATA, belt_target(leaf(LOCK), leaf(FIRE), KOfN(2, (leaf(COLD), leaf(LIGHTNING)))))

    # two members wanted, one slot left: the group is said under the card only, its slot open (checker of read13: else it was said twice)
    assert len(card.suffixes) == 3 and slots(card)[2] == "any mod or empty" and card.groups[0].slot is None


# --- #1614: the multimod two crafted mods need, and the title ---------------------------------------------


def test_two_crafted_mods_draw_the_multimod_they_need_never_any_mod():
    card = card_of_target(DATA, belt_target(leaf(DAMAGE), leaf(LOCK)))

    assert slots(card) == ["Prefixes Cannot Be Changed", "Can have up to 3 Crafted Modifiers", "any mod or empty"]
    assert card.suffixes[1].note == "crafted, to hold the other crafted mods" and card.suffixes[1].stands_for == "needed"


def test_one_crafted_mod_or_an_asked_multimod_draws_no_second_multimod():
    assert "Can have up to 3 Crafted Modifiers" not in slots(card_of_target(DATA, belt_target(leaf(LOCK))))
    asked = card_of_target(DATA, belt_target(leaf(DAMAGE), leaf(LOCK), leaf(MULTIMOD)))
    assert slots(asked).count("Can have up to 3 Crafted Modifiers") == 1 and asked.suffixes[1].stands_for == ""


def test_the_title_says_crafted_of_a_crafted_mod_and_names_neither_a_group_slot_nor_the_needed_multimod():
    title = page_title(DATA, belt_target(leaf(DAMAGE), leaf(LOCK), KOfN(1, (leaf(FIRE), leaf(COLD)))))

    assert "crafted Damage" in title and "crafted Prefixes Cannot Be Changed" in title
    assert "Crafted Modifiers" not in title and "one of" not in title and "1 of Fire Resistance / Cold Resistance" in title


# --- #1540: the item bought for a paid opening ------------------------------------------------------------


def paid(data, aim, rarity: str, scouring: bool = False):
    key = start_price_key(data, aim)
    file = searched_at(prices(key), key, rarity)
    return make_plan(data, aim, with_scouring(file) if scouring else file)


def field(row, label: str) -> list[str]:
    return [line.text for entry in row.fields if entry.label == label for line in entry.lines]


def test_a_start_bought_as_a_normal_base_draws_the_normal_base_and_the_alchemy_makes_it_rare_once():
    data = rare_toy()
    plan = paid(data, target(data, rarity="rare", actions="alchemy-orb, chaos-orb", wanted=("ToyP1", "ToyS1")), "normal")

    rows = build_section(route_input(plan), data, None).rows
    assert rows[0].after.properties[0] == "Normal" and rows[0].after.prefixes == (EMPTY,) * 3 and rows[0].after.suffixes == (EMPTY,) * 3
    alchemy = rows[1]
    assert alchemy.title == "Orb of Alchemy on the bought Normal base"
    assert field(alchemy, "Goal")[0] == "a rare item" and all("Toy" not in line for line in field(alchemy, "Goal"))  # never the mods, as if the orb were used again toward them (crafter on R08)
    assert field(alchemy, "Accepts") == []  # the free draw's words (crafter on R09, Q11)
    assert field(alchemy, "Used on")[0] == "the Normal Toy Listing Boots bought in step 1"
    assert field(alchemy, "Used on")[1].startswith("it comes out Rare")


def test_a_start_bought_at_any_rarity_draws_the_item_as_bought_and_the_orbs_make_it_magic():
    data = magic_toy()
    plan = paid(data, target(data, actions="alteration-orb, augmentation-orb"), "nonunique", scouring=True)

    rows = build_section(route_input(plan), data, None).rows
    bought = rows[0].after
    assert bought.properties[0] == "Any rarity but unique" and set(bought.prefixes) == {ANY_OR_EMPTY}  # its mods are any (OR-17)
    opened = rows[1]
    assert field(opened, "Goal")[0] == "a magic item"
    assert field(opened, "Used on")[0] == "the Toy Listing Boots bought in step 1 (any rarity)"
    assert opened.after.properties[0] == "Magic"


def test_a_start_priced_at_its_own_rarity_keeps_the_listing_card_and_the_draw():
    data = magic_toy()
    plan = paid(data, target(data, actions="alteration-orb, augmentation-orb"), "magic")

    rows = build_section(route_input(plan), data, None).rows
    assert rows[0].after.properties[0] == "Magic" and not field(rows[1], "Used on")


def test_a_group_across_both_sides_reserves_no_slot_and_a_crafted_member_is_titled_crafted():
    card = card_of_target(DATA, belt_target(KOfN(1, (leaf(DAMAGE), leaf(FIRE)))))

    assert set(card.prefixes) == {ANY_OR_EMPTY} and set(card.suffixes) == {ANY_OR_EMPTY}  # which side the member takes is not known
    assert "1 of crafted Damage / Fire Resistance" in page_title(DATA, belt_target(KOfN(1, (leaf(DAMAGE), leaf(FIRE)))))


def test_the_needed_multimod_never_draws_a_line_past_the_side():
    card = card_of_target(DATA, belt_target(leaf(DAMAGE), leaf(LOCK), leaf(FIRE), leaf(COLD)))

    assert len(card.suffixes) == 3 and "Can have up to 3 Crafted Modifiers" not in slots(card)


def test_the_title_never_says_crafted_twice():
    title = page_title(DATA, belt_target(leaf(DAMAGE), leaf(MULTIMOD)))

    assert "crafted Damage" in title and "crafted Can have" not in title and "Can have up to 3 Crafted Modifiers" in title


def test_a_normal_item_made_magic_has_the_goal_a_magic_item():
    """Crafter on R14 step 14: the Transmutation after a Scouring read "a rare item" (`gains` said rare of any rarity made)."""
    from types import SimpleNamespace

    from crafting_system.cli._route_view import _View
    from crafting_system.items import Rarity

    def state(rarity):
        return SimpleNamespace(flags=SimpleNamespace(rarity=rarity), status=(), fractured=(), slots=())

    view = SimpleNamespace(plan=SimpleNamespace(leaf_labels=()), _passing_in_all=lambda states: set(), _fractured=lambda s: set(), _crafted=lambda s: set(), _grouped=lambda entries: [text for text, _ in entries])
    step = SimpleNamespace(states=[state(Rarity.NORMAL)])
    edges = [SimpleNamespace(states=[state(Rarity.MAGIC)])]
    assert _View.gains(view, step, edges) == ["a magic item"]


def test_the_title_names_a_hybrid_mod_by_each_of_its_lines():
    """#1625: R24's unveiled "Movement Speed / Onslaught" mod was titled "Movement Speed T1", a different mod to a player."""
    from crafting_system.cli._route_view import _titled

    hybrid = Slot("(25-30)% increased Movement Speed / (13-16)% chance to gain Onslaught for 4 seconds on Kill", "wanted", note="T1")

    assert _titled(hybrid) == "Movement Speed / gain Onslaught for 4 seconds on Kill T1"


# --- #1787, #1657: a group of one side is said in that side's slots, on a step's card too ---------------------------------------


def test_a_step_card_says_the_held_group_members_in_its_any_mod_slots_not_under_the_card():
    from crafting_system.cli._route_card import ANY_MOD, ItemCard, with_group_slots

    target = card_of_target(DATA, belt_target(leaf(LOCK), KOfN(2, (leaf(FIRE), leaf(COLD), leaf(LIGHTNING)))))
    (group,) = target.groups
    fire = group.members[0]
    # the item holds the lock, one resistance every item holds (named) and another only some hold: "any mod" where it holds it (#1657)
    card = ItemCard("Leather Belt", ("Rare",), (), (), (ANY_OR_EMPTY,) * 3, (Slot("Prefixes Cannot Be Changed", "crafted"), Slot(fire.text, "wanted", (), fire.note), ANY_MOD))
    said = with_group_slots(card, group, 2)

    assert [slot.text for slot in said.suffixes] == ["Prefixes Cannot Be Changed", fire.text, group.slot.text]
    assert said.prefixes == card.prefixes and said.groups == ()  # no heading, no member lines under it
    # two members held, none named: both "any mod" slots say the group; a held member already named in full is not said again
    both = replace_suffixes(card, (Slot("Prefixes Cannot Be Changed", "crafted"), ANY_MOD, ANY_OR_EMPTY))
    assert [slot.text for slot in with_group_slots(both, group, 2).suffixes] == ["Prefixes Cannot Be Changed", group.slot.text, group.slot.text]
    assert with_group_slots(said, group, 2) == said
    # a member held as the bench made it (a group of crafts) is named by its crafted line: nothing more to say (R11's crafted Strength, read13)
    crafted = replace_suffixes(card, (Slot("Prefixes Cannot Be Changed", "crafted"), Slot(fire.text, "crafted", ("crafted",)), Slot(group.members[1].text, "wanted")))
    assert with_group_slots(crafted, group, 2) == crafted
    # no slot left that could hold them: None, the caller draws the group under the card as before
    assert with_group_slots(replace_suffixes(card, (Slot("Prefixes Cannot Be Changed", "crafted"), Slot(fire.text, "wanted"), EMPTY)), group, 2) is None


def test_a_group_of_both_sides_keeps_its_heading_and_its_slot_less_members():
    target = card_of_target(DATA, belt_target(KOfN(1, (leaf(FIRE), leaf(DAMAGE)))))
    (group,) = target.groups
    assert group.slot is None and group.side is None and len(group.members) == 2


def test_a_group_slot_says_the_ways_of_its_members_once():
    from crafting_system.cli._route_card import group_slot

    members = (Slot("+(46-48)% to Fire Resistance", "wanted", ("suffix",), "T1"), Slot("+(46-48)% to Cold Resistance", "wanted", ("suffix",), "T1, which the Deafening essence also makes"))
    # each note said of the members it is true of: no essence of the route gives the Fire Resistance (an A/B reader of R13, read13)
    note = "Fire Resistance: T1; Cold Resistance: T1, which the Deafening essence also makes"
    assert group_slot(members) == Slot("one of +(46-48)% to Fire Resistance / +(46-48)% to Cold Resistance", "wanted", (), note, "group")
    same = (members[1], Slot("+(46-48)% to Lightning Resistance", "wanted", ("suffix",), members[1].note))
    assert group_slot(same).note == "T1, which the Deafening essence also makes"  # one note for all: said once
    tiers = (Slot("(7-8)% increased Mana Reservation", "wanted", (), "from the Shrieking essence"), Slot("(9-10)% increased Mana Reservation", "wanted", (), "from the Deafening essence"))
    assert group_slot(tiers).note == "(7-8)%: from the Shrieking essence; (9-10)%: from the Deafening essence"  # the figures tell two tiers apart
    fire = Slot("+(29-35)% to Fire Resistance", "wanted", (), "crafted")
    assert group_slot((fire, *tiers)).note.startswith("Fire Resistance: crafted; (7-8)%: ")  # only the names said twice give way to figures


def replace_suffixes(card, suffixes):
    from dataclasses import replace

    return replace(card, suffixes=suffixes)


def test_a_member_the_start_item_holds_fractured_is_its_own_slot_and_the_group_says_the_rest():
    # checker of read13: the group's slot kept only the marks every member has, so a fractured member lost its mark
    from items_support import roll

    start = item(roll(FIRE, fractured=True), base_id=BELT, item_level=86)
    target = Target(BELT, 86, frozenset(), (KOfN(2, (leaf(FIRE), leaf(COLD), leaf(LIGHTNING))),), start, start=StartKind.GIVEN)
    card = card_of_target(DATA, target)
    (group,) = card.groups

    fire = card.suffixes[0]
    assert "fractured" in fire.marks and "+(6-11)% to Fire Resistance" in fire.text  # the held member, with its mark
    assert card.suffixes[1] == group.slot and group.slot.text == "one of +(6-11)% to Cold Resistance / +(6-11)% to Lightning Resistance"
    assert card.suffixes[2] == ANY_OR_EMPTY  # 2 of 3: the fractured one and one more, the third slot open


def test_a_group_its_side_has_no_room_for_is_said_under_the_card_only():
    # checker of read13: a second group with one slot left drew one "one of" slot and its heading too
    card = card_of_target(DATA, belt_target(KOfN(2, (leaf(FIRE), leaf(COLD), leaf(LIGHTNING))), KOfN(2, (leaf(FIRE), leaf(COLD)))))
    first, second = card.groups

    assert first.slot is not None and second.slot is None  # the second has one slot left for its two: said under the card
    assert [slot.stands_for for slot in card.suffixes] == ["group", "group", ""]
