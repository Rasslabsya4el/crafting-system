"""A card shows what the plan's next decision reads (#1725, readers of R08, R14 and R24): a lower tier of a wanted mod is named as such on a
joined card, a mod the plan tells apart by its tag says the tag, and a result whose items the plan goes on with differently draws a card per
kind of item, by the craft board's merge rule (items are one kind when their costs to finish and their next result shares agree).

Rules: OR-15, OR-16, OR-18. Issues: #1725, #1599 (joined cards). The toy plan is the one of `test_page_one_item_tpage9` (the planner's entry
on the toy boots of `listing_support`).
"""

import math

from test_page_one_item_tpage9 import listed_step, toy_plan, toy_view  # noqa: F401  (fixtures)

from crafting_system.cli._route_card import ANY_MOD, ANY_OR_EMPTY, LOWER_TIER, Slot, _below_text, _lower_slots
from crafting_system.cli._route_html import render_page
from crafting_system.cli._route_view import LOOK_SHOWN, LOOK_VALUE_TOL, Page, _agree, build_section, route_input

ES = Slot("#% increased Energy Shield", "wanted", (), LOWER_TIER)
MS = Slot("#% increased Movement Speed", "wanted", (), LOWER_TIER)
ATTACK = Slot("any attack mod", "any")


def test_a_position_every_item_holds_a_lower_tier_at_names_it_and_one_of_lower_or_empty_says_so():
    # R08 step 2 result 4: every item holds one T1 and a lower tier of the other wanted mod, and nothing else on the side
    assert _lower_slots([[ES], [MS]], [1, 1], 2) == [Slot("one of #% increased Energy Shield / #% increased Movement Speed", "wanted", (), LOWER_TIER)]
    assert _lower_slots([[ES], [ES]], [1, 1], 2) == [ES]
    # some hold the lower tier, the others nothing there: never "any mod or empty"
    assert _lower_slots([[ES], []], [1, 0], 2) == [Slot("a lower tier of #% increased Energy Shield or empty", "any")]
    # a lower tier beside another mod at that place: a mod of the count, as before
    assert _lower_slots([[ES], []], [1, 1], 2) == [ANY_MOD]
    assert _lower_slots([[ES], []], [2, 1], 3) == [ANY_MOD, ANY_OR_EMPTY]
    # the counts of mods and of empty slots are the ones the states give, whatever is named
    for lower, counts in (([[ES], [MS], []], [2, 1, 3]), ([[ES, MS], [ES]], [2, 2]), ([[], []], [0, 2])):
        slots = _lower_slots(lower, counts, 3)
        assert len(slots) == max(counts)
        assert sum(slot not in (ANY_OR_EMPTY,) and not slot.text.endswith(" or empty") for slot in slots) == min(counts)


def test_a_mod_told_apart_by_its_tag_says_it_where_every_item_holds_one_there():
    # R14 step 5: results 2 and 5 differ only by an attack mod, and the cards drew both "any mod"
    assert _lower_slots([[ATTACK], [ATTACK]], [1, 1], 3) == [ATTACK]
    assert _lower_slots([[ATTACK], []], [1, 0], 3) == [Slot("any attack mod or empty", "any")]
    assert _lower_slots([[ATTACK], [ES]], [1, 1], 3) == [ANY_MOD]
    assert _lower_slots([[ATTACK], []], [1, 1], 3) == [ANY_MOD]


def test_a_lower_tier_reads_with_no_figure_of_the_asked_tier():
    assert _below_text("35% increased Movement Speed") == "#% increased Movement Speed"
    assert _below_text("(92-100)% increased Energy Shield") == "#% increased Energy Shield"
    assert _below_text("Adds (1-2) to (3-4) Fire Damage") == "Adds # to # Fire Damage"


def test_two_items_are_one_kind_only_when_their_cost_and_next_shares_agree():
    assert _agree(100.0, 100.0 * (1 + LOOK_VALUE_TOL / 2), {"a": 0.5, "b": 0.5}, {"a": 0.505, "b": 0.495})
    assert not _agree(100.0, 100.0 * (1 + 2 * LOOK_VALUE_TOL), None, None)
    assert not _agree(100.0, 100.0, {"a": 0.5, "b": 0.5}, {"a": 0.52, "b": 0.48})
    assert not _agree(None, None, {"a": 1.0}, {"b": 1.0})
    assert _agree(None, None, None, None)  # a figure the plan does not say agrees


def test_the_kinds_of_a_result_split_its_items_by_the_merge_rule_and_keep_its_share(toy_view):
    step = listed_step(toy_view)
    landing = toy_view._landing_shares(step)
    seen = 0
    for outcome, states in zip(toy_view.outcomes(step)[1:], toy_view.decision_items(step), strict=True):
        if not outcome.looks:
            continue
        seen += 1
        assert len(outcome.looks) >= 2
        assert math.isclose(math.fsum(look.chance for look in outcome.looks), math.fsum(landing[state][0] for state in states), rel_tol=1e-9)
        assert [look.chance for look in outcome.looks] == sorted((look.chance for look in outcome.looks), reverse=True)
        total = math.fsum(look.chance for look in outcome.looks)
        assert all(look.folded == (look.chance < LOOK_SHOWN * total) for look in outcome.looks)
        assert len({look.card for look in outcome.looks}) == len(outcome.looks) or len({look.to for look in outcome.looks}) > 1  # no two kinds alike
        # two kinds never hold items the rule makes one: their seeds disagree on the cost to finish or on the next shares
        values = [toy_view._finish_value(state) for state in states]
        assert any(value is not None for value in values)
    assert seen  # the toy step has a result of several kinds


def test_a_result_of_several_kinds_draws_a_captioned_card_per_kind(toy_plan):
    data, plan = toy_plan
    section = build_section(route_input(plan), data, None)
    html = render_page(Page("toy", (section,)))
    for row in section.rows:
        for at, outcome in enumerate(row.outcomes, 1):
            if outcome.looks:
                assert f"Result {at}, kind 1 of {len(outcome.looks)} (" in html
                assert "kinds of item, each its card below" in html


def test_the_counts_of_a_joined_side_never_change_whatever_is_named():
    import random

    rng = random.Random(1725)
    kinds = [ES, MS, ATTACK]
    for _ in range(3000):
        n = rng.randint(1, 4)
        counts = [rng.randint(0, 3) for _ in range(n)]
        lower = [sorted((rng.choice(kinds) for _ in range(rng.randint(0, count))), key=lambda row: (row.tone != "wanted", row.text)) for count in counts]
        room = rng.randint(0, 3)
        slots = _lower_slots(lower, counts, room)
        assert len(slots) == min(max(counts), room)
        assert sum(not slot.text.endswith("or empty") for slot in slots) == min(min(counts), room)


def test_no_x_mod_of_any_roll_is_never_said_of_items_that_hold_a_mod_of_x_family(toy_view):
    from types import SimpleNamespace

    from crafting_system.abstraction import Status

    index = next(i for i in range(len(toy_view.ab.goal.leaves)) if toy_view.leaf_group(i) is None)
    family = next(f for mod_id in toy_view.ab.goal.leaves[index].mod_ids for f in toy_view.data.mods[mod_id].families)
    status = tuple(Status.ABSENT for _ in toy_view.ab.goal.leaves)
    bare = SimpleNamespace(status=status, slots=())
    holding = SimpleNamespace(status=status, slots=(SimpleNamespace(kind=family, crafted=False),))  # its family, giving the leaf nothing
    assert toy_view._absent_said(index, [bare])
    assert not toy_view._absent_said(index, [bare, holding])  # R24: a plain Movement Speed where the Onslaught hybrid is asked


def test_the_legend_lists_no_tag_where_no_item_is_told_apart_by_one(toy_view):
    assert toy_view.tagged_mods() == [] and toy_view.tagged_mods() is toy_view.tagged_mods()  # kept once made


def test_the_legend_lists_every_tag_any_step_tells_apart_with_its_mods_by_side(monkeypatch):
    from types import SimpleNamespace

    import crafting_system.actions as pool
    from crafting_system.cli import _route_view
    from crafting_system.cli._route_view import _View

    mods = {
        "A1": SimpleNamespace(tags={"attack"}, generation_type="prefix", text="Adds (1-2) to (3-4) Fire Damage to Attacks"),
        "A2": SimpleNamespace(tags={"attack"}, generation_type="suffix", text="(5-7)% increased Attack Speed"),
        "C1": SimpleNamespace(tags={"caster"}, generation_type="suffix", text="(8-10)% increased Cast Speed"),
        "N1": SimpleNamespace(tags=set(), generation_type="prefix", text="+(10-20) to maximum Life"),
    }
    monkeypatch.setattr(pool, "drawable_mod_ids", lambda data, item: frozenset(mods))
    monkeypatch.setattr(_route_view, "protected_tags", lambda mod: frozenset(mod.tags))
    monkeypatch.setattr(_route_view, "mod_text", lambda mod: mod.text)

    def step(*kinds):
        return SimpleNamespace(states=(SimpleNamespace(slots=tuple(SimpleNamespace(kind=kind) for kind in kinds)),))

    view = SimpleNamespace(data=SimpleNamespace(mods=mods), start_item=None, flow=SimpleNamespace(steps=(step("~1"), step("~3@attack"), step("~4@caster"))), imprint_lines=lambda: [])  # no imprint on this plan (#2073: the legend's imprint line comes first)
    lines = _View.tagged_mods(view)
    assert lines == [
        "attack mods on this base (the ones a 'Cannot roll Attack Modifiers' craft blocks): prefixes: Adds # to # Fire Damage to Attacks; suffixes: #% increased Attack Speed",
        "caster mods on this base (the ones a 'Cannot roll Caster Modifiers' craft blocks): suffixes: #% increased Cast Speed",
    ]  # a tag of a later step too (checker: the first version stopped at the first step holding one)
    assert _View.tagged_mods(view) is lines


# --- the facts a reader doubts that the game rules settle (#1743, checked in #1724) ------------------------------------------------------


def _offer(label, kind, cost=0.0, named=()):
    from types import SimpleNamespace

    action = SimpleNamespace(adds=lambda data, item: SimpleNamespace(named=named))
    return SimpleNamespace(label=label, cost=cost, offer=SimpleNamespace(kind=kind, action=action))


def _note_view(monkeypatch, mods, offers=(), steps=()):
    from types import SimpleNamespace

    from crafting_system.cli import _route_view
    from crafting_system.cli._route_view import _View

    monkeypatch.setattr(_route_view, "mod_text", lambda mod: mod.text)
    view = SimpleNamespace(REROLL_KINDS=_View.REROLL_KINDS, data=SimpleNamespace(mods=mods), flow=SimpleNamespace(steps=steps))
    view._lock_texts = lambda states: _View._lock_texts(view, states)
    view.plan = SimpleNamespace(
        offers=offers, offer_of=lambda action: next(o for o in offers if o.label == action.label), target=SimpleNamespace(start_item=None)
    )
    view._kind = lambda action: _View._kind(view, action)
    return view


def test_a_reroll_under_a_side_lock_says_the_lock_goes_and_is_crafted_again(monkeypatch):
    from types import SimpleNamespace

    from crafting_system.cli._route_view import _View

    lock = SimpleNamespace(text="Suffixes Cannot Be Changed")
    offers = tuple(_offer(label, kind) for label, kind in (
        ("Harvest Reforge Life", "harvest-reforge"), ("Chaos Orb", "chaos-orb"), ("Veiled Chaos Orb", "veiled-chaos-orb"),
        ("Orb of Scouring", "scouring-orb"), ("Harvest Reforge Fire more likely", "harvest-reforge-likelihood"),
        ("Harvest Reforge Influence", "harvest-reforge-influence"), ("Eldritch Chaos Orb", "eldritch-chaos-orb"), ("Exalted Orb", "exalted-orb"),
    ))  # fmt: skip
    view = _note_view(monkeypatch, {"Lock": lock}, offers=offers)
    locked = SimpleNamespace(states=(SimpleNamespace(slots=(SimpleNamespace(kind="Lock", crafted=True),)),))
    bare = SimpleNamespace(states=(SimpleNamespace(slots=()),))
    view.REMOVE_KINDS = _View.REMOVE_KINDS
    for offer in offers[:-1]:
        said = _View.lock_reroll_note(view, offer, locked)
        assert said and said.startswith("Suffixes Cannot Be Changed is itself a mod of the other side")
        if offer.label == "Orb of Scouring":  # a removal: it rerolls nothing, fills no slot, and its next step is not itself (#1949, R20 step 12)
            assert "removes every mod of the other side but a fractured one, the lock among them" in said
            assert "reroll" not in said and "open slot" not in said and "crafted again" not in said
        else:
            assert "this reroll keeps every mod of the locked side" in said and "crafted again" in said  # R04 step 13, R24 step 8
        assert _View.lock_reroll_note(view, offer, bare) is None  # no lock on the items: nothing to say
    assert _View.lock_reroll_note(view, offers[-1], locked) is None  # not a reroll


def test_a_bench_metamod_says_why_not_the_matron(monkeypatch):
    from types import SimpleNamespace

    from crafting_system.cli._route_view import _View

    mods = {"Atk": SimpleNamespace(families=("NoAttack",)), "Three": SimpleNamespace(families=("ThreeCrafted",)),
            "Gems": SimpleNamespace(families=("SupportGems",))}  # fmt: skip
    matron = _offer("Beastcraft Wild Bristle Matron (add a metamod)", "wild-bristle-matron", 238.0)
    matron.offer.action.reads = lambda data: SimpleNamespace(families=frozenset({"NoAttack", "ThreeCrafted"}))  # the Matron's own metamods
    cheap = _offer("Bench craft Cannot roll Attack Modifiers", "bench-craft", 177.0, ("Atk",))
    dear = _offer("Bench craft Can have up to 3 Crafted Modifiers", "bench-craft", 353.0, ("Three",))
    gems = _offer("Bench craft +2 to Level of Socketed Support Gems", "bench-craft", 10.0, ("Gems",))
    view = _note_view(monkeypatch, mods, offers=(matron, cheap, dear, gems))
    assert "it costs more than this craft" in _View.bench_not_matron_note(view, cheap, None)  # R04 step 10, R14 step 6
    assert "may add another metamod" in _View.bench_not_matron_note(view, dear, None)  # R04 step 8, R14 step 8
    assert _View.bench_not_matron_note(view, gems, None) is None  # no metamod
    assert _View.bench_not_matron_note(_note_view(monkeypatch, mods, offers=(cheap,)), cheap, None) is None  # no Matron offered


def test_an_unveil_only_mod_says_only_the_unveil_gives_it_and_elsewhere_that_the_item_already_had_it(monkeypatch):
    from types import SimpleNamespace

    from crafting_system.abstraction import Status
    from crafting_system.cli._route_view import _View
    from crafting_system.items.model import UNVEILED_DOMAIN

    mods = {"MSOnslaught": SimpleNamespace(domain=UNVEILED_DOMAIN), "Life": SimpleNamespace(domain="item")}
    unveil, annul = _offer("Unveil", "unveil"), _offer("Orb of Annulment", "annulment-orb")
    view = _note_view(monkeypatch, mods, offers=(unveil, annul), steps=(SimpleNamespace(number=8, action=unveil),))
    view.ab = SimpleNamespace(goal=SimpleNamespace(leaves=(SimpleNamespace(mod_ids=("MSOnslaught",)), SimpleNamespace(mod_ids=("Life",)))))
    view._unveiled_leaves = lambda: _View._unveiled_leaves(view)
    view.leaf_text = lambda i: "(25-30)% increased Movement Speed / Onslaught · T1"
    has, lacks = SimpleNamespace(status=(Status.PASSING, Status.ABSENT)), SimpleNamespace(status=(Status.ABSENT, Status.PASSING))
    holding = SimpleNamespace(states=(lacks, has), edges=(SimpleNamespace(states=(has,)),))  # some items come without it
    lacking = SimpleNamespace(states=(lacks,), edges=(SimpleNamespace(states=(lacks,)),))
    view.plan.start = lacks
    assert "only this Unveil does" in _View.unveiled_note(view, unveil, holding)
    assert "already had it from the Unveil (step 9)" in _View.unveiled_note(view, annul, holding)  # R24 step 6
    assert _View.unveiled_note(view, annul, lacking) is None
    # #2210: where it came from as the plan has it, and nothing where the step neither adds nor removes it
    kept = SimpleNamespace(states=(has,), edges=(SimpleNamespace(states=(has,)),))
    assert _View.unveiled_note(view, annul, kept) is None  # every item comes and leaves holding it
    view.plan.start = has
    assert "already had it from the Unveil (step 9) or the item the route starts from" in _View.unveiled_note(view, annul, holding)
    view.flow = SimpleNamespace(steps=())  # no Unveil step
    said = _View.unveiled_note(view, annul, holding)
    assert said.endswith("already had it from the item the route starts from: this step never adds it, no step of this plan adds it") and "Unveil" not in said
    view.plan.start = lacks
    assert _View.unveiled_note(view, annul, holding) is None  # no Unveil and a start without it: no source to name
