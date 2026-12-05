"""A step's note of what the next step throws away gives the share sent there and the share that holds a named mod (#2116), and a few
counts of one say it once (#2115).

#2116: R20 step 4 read "≈45% of uses send the item to step 3 (Essence of Horror), which rerolls the item: there the item loses what it
holds of (31-35)% increased Mine Damage ...". A player read it as 45% of his uses losing the Mine Damage; ≈0.6% of the uses sent an item
holding one. The note now gives both figures, each in the count of the step's own list (uses, or the items that come at a sure craft),
and one figure when every item sent there holds a named mod. Under a side lock it says, in the game's terms, which side the reroll keeps
and which it rerolls, the lock craft among them (R20 step 6: "rerolls the side its lock does not hold, the lock among them").

Hand-worked case (the fixture belt, fractured Cold Resistance wanted, Life wanted, the essence's own mod wanted): step 2 is a Chaos Orb on
the bought belt; its every result goes to step 3, a bench craft (All Damage), and every item there goes to step 4, the Essence of
Hysteria, which rerolls the item. An item the essence leaves without Life goes back to the bench. So the bench is come to once from the
Chaos Orb, holding Life on the Chaos Orb's Life share (its Tier odds: 1 − none), and again after each miss of the essence, holding no Life
(the essence's misses are those without Life): it is come to 1 / (the essence's Life share) times a run, and the share of its items that
hold Life is (1 − the Chaos Orb's none) × (the essence's Life share), ≈0.88 × 0.84 ≈ 74%, while 100% of them go on to the essence.
"""

from __future__ import annotations

import re
from types import SimpleNamespace

from items_support import DATA
from route_view_support import COLD_REQ, FRACTURED_COLD, HYSTERIA_REQ, LIFE, belt, hand_input

from crafting_system.cli import _route_view
from crafting_system.cli._route_view import THROWN_NAMED_MIN, _uses_words, _View, build_section


def _chooser():
    first: dict = {}

    def choose(state, ab):
        first.setdefault("start", state)
        if state == first["start"]:
            return "Chaos Orb"
        return "Essence of Hysteria" if state.crafted else "Benchcraft: All Damage"

    return choose


def _section():
    return build_section(hand_input(belt(FRACTURED_COLD), (COLD_REQ, LIFE, HYSTERIA_REQ), _chooser()), DATA)


def _field(row, label: str) -> list[str]:
    return [line.text for field in row.player if field.label.startswith(label) for line in field.lines]


def _hand_share(section) -> float:
    """(1 − the Chaos Orb's "none" of Life) × the essence's "done" share, both read off the page's own figures."""
    chaos = next(row for row in section.rows if row.title == "Chaos Orb")
    essence = next(row for row in section.rows if row.title.startswith("Essence of Hysteria"))
    none = float(re.search(r"none ≈?([\d.]+)%", " ".join(_field(chaos, "Tier odds"))).group(1)) / 100
    done = float(re.search(r"done \(≈?([\d.]+)% of uses\)", " ".join(_field(essence, "After each use"))).group(1)) / 100
    return (1 - none) * done


def _thrown(row) -> list[str]:
    return [note for note in _field(row, "Note") if "Essence of Hysteria), which rerolls the item" in note]


def test_the_note_gives_the_share_sent_on_and_the_share_that_holds_a_named_mod():
    section = _section()
    bench = next(row for row in section.rows if row.title.startswith("Benchcraft"))
    essence = next(row for row in section.rows if row.title.startswith("Essence of Hysteria"))
    notes = _thrown(bench)
    assert len(notes) == 1, _field(bench, "Note")
    note = notes[0]
    # a sure craft's list counts the items that come here: so does its note (crafter on R20 step 6)
    head = f"100% of the items that come to this step go on to step {essence.number} (Essence of Hysteria), which rerolls the item; "
    assert note.startswith(head), note
    held = re.search(r"; ≈?([\d.]+)% of the items that come to this step go there holding \+# to maximum Life · any tier, and lose that mod there; a fractured mod stays$", note)
    assert held is not None, note
    expected = _hand_share(section)
    assert 0.6 < expected < 0.85  # the case is one where the two figures differ
    assert abs(float(held.group(1)) / 100 - expected) < 0.01, (held.group(1), expected)
    assert "there the item loses what it holds of" not in note


def test_a_step_counted_in_uses_says_both_figures_in_uses(monkeypatch):
    monkeypatch.setattr(_View, "sure", staticmethod(lambda action: False))  # the same toy, its bench read as a step whose list counts uses
    section = _section()
    bench = next(row for row in section.rows if row.title.startswith("Benchcraft"))
    note = _thrown(bench)[0]
    assert note.startswith("100% of this step's uses send the item to step "), note
    held = re.search(r"; ≈?([\d.]+)% of this step's uses send it there holding \+# to maximum Life · any tier, and it loses that mod there", note)
    assert held is not None and abs(float(held.group(1)) / 100 - _hand_share(section)) < 0.01, note


def test_one_figure_when_every_item_sent_holds_a_named_mod():
    """The fixture of #1954: the Remove Crafted Mods sends every item to the essence, and every one holds Life."""
    from route_view_support import crafted_damage
    from items_support import roll

    def remove_then_essence(state, ab):
        return "Remove Crafted Mods" if state.crafted else "Essence of Hysteria"

    start = crafted_damage(belt(FRACTURED_COLD, roll("IncreasedLife3")))
    section = build_section(hand_input(start, (COLD_REQ, LIFE, HYSTERIA_REQ), remove_then_essence), DATA)
    remove = next(row for row in section.rows if row.title.endswith("Remove Crafted Mods"))
    essence = next(row for row in section.rows if row.title.startswith("Essence of Hysteria"))
    assert _thrown(remove) == [
        f"100% of the items that come to this step go on to step {essence.number} (Essence of Hysteria), which rerolls the item; every item sent there holds "
        "+# to maximum Life · any tier and loses that mod there; a fractured mod stays"
    ]


def _lock_view(monkeypatch, text: str):
    monkeypatch.setattr(_route_view, "mod_text", lambda mod: mod.text)
    offer = SimpleNamespace(label="Harvest Reforge Fire", offer=SimpleNamespace(kind="harvest-reforge"))
    view = SimpleNamespace(REROLL_KINDS=_View.REROLL_KINDS, REMOVE_KINDS=_View.REMOVE_KINDS, data=SimpleNamespace(mods={"Lock": SimpleNamespace(text=text)}))
    view.plan = SimpleNamespace(offer_of=lambda action: offer)
    view._kind = lambda action: _View._kind(view, action)
    view._lock_texts = lambda states: _View._lock_texts(view, states)
    view.lock_reroll_note = lambda action, step: _View.lock_reroll_note(view, action, step)
    locked = SimpleNamespace(action=offer, states=(SimpleNamespace(slots=(SimpleNamespace(kind="Lock", crafted=True),)),))
    bare = SimpleNamespace(action=offer, states=(SimpleNamespace(slots=()),))
    return view, locked, bare


def test_a_reroll_under_a_side_lock_is_said_by_the_side_it_keeps_and_the_side_it_rerolls(monkeypatch):
    """R20 step 6 crafts Suffixes Cannot Be Changed (a prefix) and sends items to Harvest Reforge Fire: the reforge keeps the suffixes and
    rerolls the prefixes, the lock among them (the wiki's metamod table, #1743), so a named mod is lost when it is a prefix."""
    view, locked, bare = _lock_view(monkeypatch, "Suffixes Cannot Be Changed")
    assert _View._thrown_what(view, locked, True) == (
        "keeps the suffixes, which the item's Suffixes Cannot Be Changed craft locks, and rerolls the prefixes; that craft is itself one of the "
        "prefixes, so the reroll removes it and it is crafted again before the next such use",  # #2143: the lock's removal said plainly
        "prefixes",
    )
    assert _View._thrown_what(view, bare, True) == ("rerolls the item", "")
    assert _View._thrown_what(view, locked, False) == ("takes mods off the item", "")
    view, locked, _ = _lock_view(monkeypatch, "Prefixes Cannot Be Changed")
    what, side = _View._thrown_what(view, locked, True)
    assert what.startswith("keeps the prefixes, which the item's Prefixes Cannot Be Changed craft locks, and rerolls the suffixes; that craft is itself one of the suffixes") and side == "suffixes"
    assert "its lock does not hold" not in what


def test_a_reroll_under_a_side_lock_says_only_the_other_side_s_wanted_mods_go(monkeypatch):
    """#2142: R20 step 11 (Harvest Reforge Influence under Suffixes Cannot Be Changed) said "on an item that already had a wanted mod, that
    mod usually goes", where the locked suffixes stay and only a wanted prefix (Area Damage T1) can go; the share says its count."""
    view, locked, bare = _lock_view(monkeypatch, "Suffixes Cannot Be Changed")
    view._thrown_what = lambda step, rerolls: _View._thrown_what(view, step, rerolls)
    note = _View.reroll_note(view, locked, 0.037)
    assert note.startswith("Each use rerolls the prefixes (the locked suffixes stay): on an item that already had a wanted prefix, that mod usually goes (≈3.7% of this step's uses lose one)"), note
    assert "wanted mod," not in note
    assert _View.reroll_note(view, bare, 0.029).startswith("Each use rerolls the mods: on an item that already had a wanted mod, that mod usually goes (≈2.9% of this step's uses lose one)")


# --- #2115 ---------------------------------------------------------------------------------------------------------------------------


def test_a_one_use_step_reads_used_once_and_a_mean_near_one_has_no_plural():
    assert _uses_words("1") == "used once"
    assert _uses_words("≈ 1") == "≈ 1 use on average"
    assert _uses_words("≈ 2.5") == "≈ 2.5 uses on average"
    section = _section()
    chaos = next(row for row in section.rows if row.title == "Chaos Orb")  # the bought belt's one Chaos Orb
    cost = " ".join(_field(chaos, "Cost"))
    assert "; used once; " in cost and "1 uses" not in cost, cost


def test_a_closed_element_of_one_card_is_said_in_the_singular():
    from crafting_system.cli._route_html import _others

    assert _others(1, "result") == "the card of the other result"
    assert _others(3, "result") == "the cards of the other 3 results"
    assert _others(1, "row") == "the card of the other row"


def test_a_mod_held_on_a_sliver_of_the_items_sent_is_not_named_and_several_named_read_as_what_it_holds(monkeypatch):
    """Crafter on R14 step 12: the note named Attack Speed T1, held on ≈0.0012% of the uses sent to the start over, beside the gems held on
    ≈2.7%; a mod held on fewer than `THROWN_NAMED_MIN` of the uses is not named, and the share holding counts only the mods named. And
    with several named, "loses what it holds of them" (step 9: "loses that mod" after three mods)."""
    view = _View.__new__(_View)
    there = SimpleNamespace(action=SimpleNamespace(label="Essence of Hysteria"), states=())
    step = SimpleNamespace(action=SimpleNamespace(label="Exalted Orb"), edges=(SimpleNamespace(to=3, chance=0.4, states=()),))
    view.__dict__["flow"] = SimpleNamespace(steps=(None, None, there))
    parts = [(0.1, frozenset({"A"})), (0.05, frozenset({"A", "B"})), (THROWN_NAMED_MIN / 10, frozenset({"C"}))]
    monkeypatch.setattr(_View, "thrown", lambda self, step, edge: (["A", "B", "C"], True, parts))
    monkeypatch.setattr(_View, "rerolls", lambda self, step: False)
    monkeypatch.setattr(_View, "wipe_senders", lambda self, step: [])
    monkeypatch.setattr(_View, "sure", staticmethod(lambda action: False))
    monkeypatch.setattr(_View, "title", lambda self, action, step: "Essence of Hysteria")
    monkeypatch.setattr(_View, "_thrown_what", lambda self, there, rerolls: ("rerolls the item", ""))
    assert _View.thrown_lines(view, step) == [
        "40% of this step's uses send the item to step 4 (Essence of Hysteria), which rerolls the item; 15% of this step's uses send it there holding A or B, and it "
        "loses what it holds of them there"
    ]
    monkeypatch.setattr(_View, "sure", staticmethod(lambda action: True))  # a list that counts items says it of the items
    assert _View.thrown_lines(view, step) == [
        "40% of the items that come to this step go on to step 4 (Essence of Hysteria), which rerolls the item; 15% of the items that come to this step go there holding A or B, and lose "
        "what they hold of them there"
    ]
    # every item sent holds a named mod but a sliver too small to name: one figure, not two that read alike (checker on #2116)
    parts[:] = [(0.4 - THROWN_NAMED_MIN / 10, frozenset({"A"})), (THROWN_NAMED_MIN / 10, frozenset({"C"}))]
    assert _View.thrown_lines(view, step) == [
        "40% of the items that come to this step go on to step 4 (Essence of Hysteria), which rerolls the item; every item sent there holds A and loses that mod there"
    ]
    parts[:] = [(THROWN_NAMED_MIN / 10, frozenset({"C"}))]  # only a sliver holds anything: no note
    monkeypatch.setattr(_View, "thrown", lambda self, step, edge: (["C"], True, parts))
    assert _View.thrown_lines(view, step) == []
