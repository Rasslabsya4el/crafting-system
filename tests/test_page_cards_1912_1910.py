"""Route page cards and start-over costs left open by #1885 and #1840, each pinned as a rule of the page on a small case:

#1912 (checker on #1885):
1. a card whose items hold different counts of mods, and whose free slots ("any mod or empty" on both sides) would span a wider count,
   says the items' own count ("holds 4 to 6 mods"); a card whose slots span its items' count says nothing more;
2. a start over in two orbs (an Orb of Scouring, then the Orb of Transmutation of the next row) counts its second orbs: its Cost field gives
   the step with both orbs, and the block against the guide counts both under the start over's kind, none under the orb's own;
3. where the second orb's row is also reached from elsewhere, the start over's "What it does" and "Cost" still name the second orb.

#1910 (crafter on #1840, R06 step 2): two results that draw the same card and go different ways are told apart on the card by the sign the
row names (an unwanted prefix that is one of the named mods); a result whose kinds of item all go one way and that the plan goes on with
alike draws one card, not dozens.

Rules: OR-15, OR-16, OR-18; the owner's 2026-12-02 rule that an outcome is named by the one sign the decision turns on.
"""

import math
import re
from types import SimpleNamespace

from test_growth_reset_closure import _page_text
from test_page_one_item_tpage9 import listed_step, toy_plan, toy_view  # noqa: F401  (fixtures)

from crafting_system.cli._route_card import ANY_MOD, ANY_OR_EMPTY, EMPTY, ItemCard, Slot, _count_property
from crafting_system.cli._route_card import SIDES
from crafting_system.cli._route_view import SECOND_ORB, StepRow, _agree, _View, against_guide

# --- #1912 point 1: the count of a card's items -------------------------------------------------------------------------------------


def _sides(prefixes, suffixes):
    side = {each.value: each for each in SIDES}
    return {side["prefix"]: tuple(prefixes), side["suffix"]: tuple(suffixes)}


def test_a_card_whose_free_slots_span_more_than_its_items_hold_says_their_count():
    # a Chaos Orb's items of four to six mods, each side drawn one to three: the slots alone read two to six
    loose = _sides([ANY_MOD, ANY_OR_EMPTY, ANY_OR_EMPTY], [ANY_MOD, ANY_OR_EMPTY, ANY_OR_EMPTY])
    assert _count_property([4, 5, 6], loose) == ("holds 4 to 6 mods",)
    assert _count_property([3, 3], loose) == ("holds 3 mods",)
    assert _count_property([2, 6], loose) == ()  # the slots span the items' own count: nothing more to say
    exact = _sides([ANY_MOD, ANY_MOD, EMPTY], [Slot("+# to ToyC", "wanted"), EMPTY, EMPTY])
    assert _count_property([3], exact) == ()


def test_every_card_of_the_toy_steps_says_its_items_count_where_its_slots_would_not(toy_view):
    reader = toy_view.reader
    seen = 0
    for step in toy_view.flow.steps:
        if step.action is None:
            continue
        for outcome, states in zip(toy_view.outcomes(step)[-len(toy_view.decision_items(step)) or len(toy_view.outcomes(step)) :], toy_view.decision_items(step)):
            if not states or outcome.card is None:
                continue
            totals = [sum(len(reader.read(state).rows[side]) + reader.read(state).junk[side] for side in SIDES) for state in states]
            slots = [*outcome.card.prefixes, *outcome.card.suffixes]
            least = sum(1 for slot in slots if slot.text != EMPTY.text and not slot.text.endswith(" or empty"))
            most = least + sum(1 for slot in slots if slot.text.endswith(" or empty"))
            said = [each for each in outcome.card.properties if each.startswith("holds ")]
            if (least, most) == (min(totals), max(totals)):
                assert not said
            else:
                seen += 1
                low, high = min(totals), max(totals)
                assert said == [f"holds {low} mod{'' if low == 1 else 's'}" if low == high else f"holds {low} to {high} mods"]
    assert seen  # the toy's Chaos Orb draws such a card


# --- #1912 points 2 and 3: a start over in two orbs counts its second orbs -----------------------------------------------------------


def _figure(text: str) -> float:
    return float(re.sub(r"[^\d.]", "", text))


def test_a_start_over_in_two_orbs_gives_the_step_with_both_orbs():
    text = _page_text()  # Scouring 1 c, Transmutation 0.2 c: the start over is step 6, its Transmutation step 7
    row = text[text.index("6. Start over on the same item", text.index("What you are making")) :]
    six = re.search(r"Orb of Scouring: 1 c each, you use about ≈?\s?([\d.,]+) \(step 6\)", text).group(1)  # the shopping list's count
    # one figure for the step, the one with both orbs: the Scourings alone are not a second total (crafter on #1961)
    assert re.search(r"Cost [^R]*?(?<!with both orbs)\b c for the step The Orb", row) is None
    assert "Orb of Transmutation: 0.2 c each, you use about" in text and re.search(r"Orb of Transmutation: 0\.2 c each, you use about [^()]*\(step 6\)", text)
    both = re.search(r"both orbs 1\.2 c a start over; ≈ ([\d.,]+) c for the step with both orbs", row)
    assert both is not None, row[:1500]
    # one Transmutation (0.2 c) to each Scouring (1 c): the step's Scourings and as many Transmutations
    assert math.isclose(_figure(both.group(1)), _figure(six) * 1.2, rel_tol=0.01)  # each Scouring (1 c) and its Transmutation (0.2 c)
    seven = row[row.index("7. Orb of Transmutation") :]
    seven = seven[: seven.index("Result of row 1")]
    # the second orb's row has no figure of its own: its orbs are in step 6's (#1961, OR-18)
    assert "free: nothing is used here; the Orb of Transmutation was used in step 6, and its cost is in the figure for both orbs there" in seven
    assert " c for the step" not in seven and " a use" not in seven and "you come to this step" not in seven
    # and every field of the row says what the start over's orb did, never a use to make here (checker on #1961)
    assert "What it does The Orb of Transmutation of step 6 makes a normal item magic" in seven
    assert "After each use" not in seven and "After it Look at the item" in seven
    # its note of what the next reroll throws away counts the items, not uses of a row that has none (checker on #1954)
    assert "of uses send the item" not in seven and re.search(r"of the items that come to this step go on to step \d+ \(.*\), which rerolls the item", seven), seven


def _row(number: int, title: str, cost: float, uses: float | None = None, second=None) -> StepRow:
    card = ItemCard("Toy Boots", ("Rare",), (), (), (), ())
    return StepRow(number, title, (), card, f"s{number}", cost=cost, uses=uses, second=second)


OVER = "Start over on the same item: Orb of Scouring, then Orb of Transmutation"


def test_the_block_against_the_guide_counts_a_start_overs_second_orbs_under_the_start_over():
    planned = (
        _row(1, "Buy", 5.0),
        _row(2, "Chaos Orb", 20.0, 20.0),
        _row(6, OVER, 2.89, 2.89, second=("Orb of Transmutation", 0.578)),
        _row(7, f"Orb of Transmutation{SECOND_ORB}6", 0.578, 2.89),
    )
    given = (_row(1, "Buy", 5.0), _row(2, "Chaos Orb", 60.0, 60.0))
    lines = [line.text for line in against_guide(planned, given).lines]
    assert lines[0].startswith("this plan ≈ 28.5 c, the guide's route 65 c")  # the total is unchanged: only where it is counted moves
    assert any(line.startswith(f"this plan spends ≈ 3.47 c (2.89 uses) on {OVER}") for line in lines), lines
    assert not any("Orb of Transmutation:" in line or "on Orb of Transmutation;" in line for line in lines), lines
    # an orb also used elsewhere keeps its own uses there: only the start over's share moves
    planned = (*planned[:3], _row(7, "Orb of Transmutation", 1.0, 5.0))
    lines = [line.text for line in against_guide(planned, given).lines]
    assert any(line.startswith(f"this plan spends ≈ 3.47 c (2.89 uses) on {OVER}") for line in lines), lines
    assert "this plan spends 0.422 c (2.11 uses) on Orb of Transmutation; the guide's route does not use it" in lines, lines


def test_a_start_over_whose_second_orb_s_row_is_reached_from_elsewhere_still_names_the_second_orb(monkeypatch):
    monkeypatch.setattr(_View, "wipe_senders", lambda self, step: [])
    text = _page_text()
    row = text[text.index("6. Start over on the same item", text.index("What you are making")) :]
    row = row[: row.index("7. Orb of Transmutation")]
    assert "Then the Orb of Transmutation: makes a normal item magic" in row
    assert "then go to step 7 and use its Orb of Transmutation once" in row
    assert re.search(r"The Orb of Transmutation of step 7, 0\.2 c a use, is counted under that step; both orbs 1\.2 c a start over; ≈ [\d.]+ c for the step with both orbs", row), row


# --- #1910: twins told apart on the card; one-way kinds are one card -----------------------------------------------------------------


def test_two_results_of_one_card_going_different_ways_name_the_sign_on_the_card():
    card = ItemCard("Toy Boots", ("Rare",), (), (), (Slot("+# to ToyA", "wanted"), ANY_MOD, ANY_MOD), (EMPTY, EMPTY, EMPTY))
    junk = {"a1": {("prefix", "~1"), ("prefix", "~9")}, "a2": {("prefix", "~2"), ("prefix", "~9")}, "b1": {("prefix", "~9"), ("prefix", "~8")}}
    names = {"~1": "Flask Effect", "~2": "Chaos Damage", "~8": "Mana", "~9": "Life"}
    view = SimpleNamespace(_junk_types=lambda state: junk[state], _type_names=lambda side, kinds: [names[kind] for kind in sorted(kinds)])
    rows = ["two unwanted prefixes, one of them being Flask Effect or Chaos Damage", "an unwanted prefix that is Mana", "anything else"]
    named = _View.named_cards(view, [(card, 3, ["a1", "a2"], rows[0]), (card, 4, ["b1"], rows[1]), (card, 3, [], rows[2])])
    assert named[0].prefixes[1] == Slot("Flask Effect or Chaos Damage", "any", (), "the unwanted prefix this result turns on")
    assert named[0].prefixes[0] == card.prefixes[0] and named[0].prefixes[2] == ANY_MOD  # one slot names it; the rest stay
    assert named[1].prefixes[1].text == "Mana"  # the other result's own sign, held by every one of its items and by none of the first's
    assert named[2] is card
    # more than two mods: the slot names the row's list by reference, one sign, never "A, B or C" (the owner's rule of 2026-12-02)
    junk["a3"] = {("prefix", "~3")}
    names["~3"] = "Armour"
    many = _View.named_cards(view, [(card, 3, ["a1", "a2", "a3"], "two unwanted prefixes, one of them being Flask Effect, Chaos Damage or Armour"), (card, 4, ["b1"], rows[1])])
    assert many[0].prefixes[1].text == "one of the 3 unwanted prefixes this result's row names"
    # the same card going the same way, or another card: nothing to tell apart
    assert _View.named_cards(view, [(card, 3, ["a1"], rows[0]), (card, 3, ["b1"], rows[1])]) == [card, card]
    # a row that does not name the mods its items alone hold ("anything else") keeps its card
    assert _View.named_cards(view, [(card, 3, ["a1", "a2"], rows[0]), (card, 4, ["b1"], rows[2])])[1] is card


def test_the_toy_step_names_the_sign_of_a_result_whose_card_another_result_going_elsewhere_draws(toy_view):
    step = listed_step(toy_view)
    outcomes = [outcome for outcome in toy_view.outcomes(step) if not outcome.final]
    named = [outcome for outcome in outcomes if outcome.card is not None and any(slot.note.endswith(" this result turns on") for slot in outcome.card.prefixes + outcome.card.suffixes)]
    assert named
    for outcome in named:
        slot = next(slot for slot in outcome.card.prefixes + outcome.card.suffixes if slot.note.endswith(" this result turns on"))
        assert slot.text in outcome.words  # the sign is the one its row names


def test_a_result_whose_items_go_one_way_and_on_alike_draws_one_card(toy_view):
    for step in toy_view.flow.steps:
        if step.action is None or not toy_view.decisions(step):
            continue
        landing = toy_view._landing_shares(step)
        outcomes = toy_view.outcomes(step)
        for outcome, states in zip(outcomes[len(outcomes) - len(toy_view.decision_items(step)) :], toy_view.decision_items(step)):
            if len(states) < 2:
                continue
            places = {landing.get(state, (0.0, None))[1] for state in states}
            values = [toy_view._finish_value(state) for state in states]
            shares = [toy_view._next_shares(state) for state in states]
            if len(places) == 1 and all(_agree(values[0], value, shares[0], share) for value, share in zip(values, shares)):
                # one kind, or the parts of one count each that `_by_count` splits by (#1885): never one per column the list reads
                counts = {tuple(len(toy_view.reader.read(state).rows[side]) + toy_view.reader.read(state).junk[side] for side in SIDES) for state in states}
                assert len(outcome.looks) <= (len(counts) if len(counts) > 1 else 0), (outcome.words, len(outcome.looks))


def test_a_free_step_is_no_difference_against_the_guide():
    """#2088 (R13 step 2): the check of the bought item costs the planner's epsilon on one route and nothing on the other; it is no spend."""
    planned = (_row(1, "Buy", 5.0), _row(2, "Check the mods the bought item came with", 1e-9, 1.0), _row(3, "Chaos Orb", 20.0, 20.0))
    given = (_row(1, "Buy", 5.0), _row(2, "Chaos Orb", 60.0, 60.0))
    lines = [line.text for line in against_guide(planned, given).lines]
    assert not any("Check the mods" in line for line in lines), lines
    assert any("Chaos Orb" in line for line in lines), lines
