"""`python -m crafting_system_poe2.planner TARGET PRICES [--start FILE]` (#2035), run in-process (`__main__.main`) on the committed
excerpt of `fixtures/planner/` (Tasalian Greaves with every mod its tags let roll) and the dated snapshot
`fixtures/prices/prices-2026-12-03.json` without the rare-item orbs of #1891, as `test_planner_entry.py` reads them.

The small target is `test_planner_entry.py`'s narrowed reference craft 1 (movement speed at the top tier, chaos resistance tier 3 or
better, a rare) on the snapshot alone, whose plan that file hand-works: a Greater Transmutation on each base (prefixes 18000,
suffixes 32000 of 50000); on MovementVelocity6 (1000) a Greater Augmentation for ChaosResist4-6 (750 of 32000), on ChaosResist4-6
(750) a Perfect Augmentation for MovementVelocity6 (1000 of 6000); then Greater Essence of the Mind; anything else a new base at
7.4 Exalted Orbs. The same hand computation is repeated here, so the printed cost is checked against it, not against the planner.
"""

import dataclasses
import io
import json
from fractions import Fraction
from pathlib import Path

import pytest

from crafting_system_poe2.data import normalize as normalize_module
from crafting_system_poe2.data.load import normalize_game_data
from crafting_system_poe2.data.pin import PinnedFile, WeightsPin
from crafting_system_poe2.data.weights import parse_coe
from crafting_system_poe2.planner import plan_target
from crafting_system_poe2.planner import __main__ as command
from crafting_system_poe2.planner.__main__ import BAD_ARGUMENTS, PLAN, REFUSED, load_target, main
from crafting_system_poe2.planner.text import _visits, plan_text
from crafting_system_poe2.prices.price_file import load_price_file, write_price_file

HERE = Path(__file__).parent
FIXTURES = HERE / "fixtures" / "planner"
PRICES = HERE / "fixtures" / "prices" / "prices-2026-12-03.json"
WEIGHTS_PIN = WeightsPin("Craft of Exile", "0.5.5.5", "2026-11-26", "https://example.invalid", (PinnedFile("data.json", "0" * 64, 1),))
RARE_ORBS = frozenset(
    {f"{tier}{orb}" for tier in ("", "Greater ", "Perfect ") for orb in ("Regal Orb", "Exalted Orb", "Chaos Orb")}
    | {"Orb of Alchemy", "Orb of Annulment"}
)

BASE = Fraction("7.4")  # the snapshot's normal Tasalian Greaves of item level 82, read on the trade site
GREATER_TRANSMUTATION = Fraction("0.500076")
GREATER_AUGMENTATION = Fraction("0.100015")
PERFECT_AUGMENTATION = Fraction("29.8407")
GREATER_MIND = Fraction("0.0952479")
BOUGHT = Fraction(20)  # the stated price of the bought magic boots with MovementVelocity6, a test input

SMALL_TARGET = {
    "base": "Tasalian Greaves",
    "item_level": 82,
    "rarity": "rare",
    "requirements": [{"groups": ["MovementVelocity"]}, {"groups": ["ChaosResistance"], "worst_tier": 3}],
}
BOUGHT_START = {
    "base": "Tasalian Greaves",
    "item_level": 82,
    "rarity": "magic",
    "mods": ["MovementVelocity6"],
    "price": {"exalted": float(BOUGHT), "source": "a figure the test states"},
}

# The printed plan of the small target, up to its list of what was considered (the golden of #2035).
GOLDEN = """\
Mean cost: 2813 Exalted Orbs (best plan found, not proved).
Start: buy a normal Tasalian Greaves, item level 82: 7.4 Exalted Orbs (the mean of the cheapest 5 of 186 instant-buyout listings of a normal Tasalian Greaves of item level 82 (pathofexile.com/trade2, Runes of Aldur, read 2026-12-03T13:30:38Z)).

Step 1. Normal Tasalian Greaves with no mod
   Greater Orb of Transmutation (0.5001 Exalted Orbs a use)
   - if it turns magic and gains 35% increased Movement Speed · T1 (2%): step 2
   - if it turns magic and gains +(16-19)% to Chaos Resistance · T3 or better (1.5%): step 3
   - else (96.5%): buy a new Tasalian Greaves and start again (step 1)
Step 2. Magic Tasalian Greaves: 35% increased Movement Speed · T1
   Greater Orb of Augmentation (0.1 Exalted Orbs a use)
   - if it gains +(16-19)% to Chaos Resistance · T3 or better (2.34%): step 4
   - else (97.7%): buy a new Tasalian Greaves and start again (step 1)
Step 3. Magic Tasalian Greaves: +(16-19)% to Chaos Resistance · T3 or better
   Perfect Orb of Augmentation (29.84 Exalted Orbs a use)
   - if it gains 35% increased Movement Speed · T1 (16.7%): step 4
   - else (83.3%): buy a new Tasalian Greaves and start again (step 1)
Step 4. Magic Tasalian Greaves: 35% increased Movement Speed · T1; +(16-19)% to Chaos Resistance · T3 or better
   Greater Essence of the Mind (0.09525 Exalted Orbs a use)
   - then it turns rare and gains +(80-89) to maximum Mana · Greater Essence of the Mind: done
"""


@pytest.fixture(scope="module")
def data():
    raw = {name: json.loads((FIXTURES / "repoe" / name).read_text(encoding="utf-8")) for name in normalize_module.REPOE_FILES}
    return normalize_game_data(raw, parse_coe((FIXTURES / "coe" / "data.json").read_bytes()), version="0.5.5.10", weights_pin=WEIGHTS_PIN)


@pytest.fixture(scope="module")
def files(tmp_path_factory):
    """The target, the price file (the snapshot without `RARE_ORBS`) and the bought start, written where the command reads them."""
    folder = tmp_path_factory.mktemp("command")
    prices = load_price_file(PRICES)
    write_price_file(folder / "prices.json", dataclasses.replace(
        prices, prices={name: entry for name, entry in prices.prices.items() if name not in RARE_ORBS}
    ))  # fmt: skip
    (folder / "target.json").write_text(json.dumps(SMALL_TARGET), encoding="utf-8")
    (folder / "start.json").write_text(json.dumps(BOUGHT_START), encoding="utf-8")
    return folder


def run(data, *argv, desecration=False):
    """The command in-process. The plans this file hand-works are without desecration, which the command offers by default (#2047):
    `--no-desecration` is added unless `desecration` (then the argv is the caller's alone, and the command's defaults stand)."""
    out = io.StringIO()
    code = main([str(arg) for arg in argv] + ([] if desecration else ["--no-desecration"]), data=data, out=out)
    return code, out.getvalue()


def solved(constant, multiple, restart_price):
    """S = constant + multiple * (restart_price + S): the start's value; the mean cost is restart_price + S."""
    return restart_price + (constant + multiple * restart_price) / (1 - multiple)


def test_the_small_target_prints_its_steps_and_its_hand_worked_cost(data, files):
    # each state's value as (constant, multiple of a new start): see the module docstring
    speed = (GREATER_AUGMENTATION + Fraction(750, 32000) * GREATER_MIND, Fraction(31250, 32000))
    chaos = (PERFECT_AUGMENTATION + Fraction(1000, 6000) * GREATER_MIND, Fraction(5000, 6000))
    constant = GREATER_TRANSMUTATION + Fraction(1000, 50000) * speed[0] + Fraction(750, 50000) * chaos[0]
    multiple = Fraction(1000, 50000) * speed[1] + Fraction(750, 50000) * chaos[1] + Fraction(48250, 50000)
    mean = solved(constant, multiple, BASE)
    assert f"{float(mean):.4g}" == "2813"

    code, text = run(data, files / "target.json", files / "prices.json")
    assert code == PLAN
    assert text.startswith(GOLDEN)
    assert f"Mean cost: {float(mean):.4g} Exalted Orbs (best plan found, not proved)." in text.splitlines()
    tail = text[len(GOLDEN):].splitlines()
    assert tail[0] == "" and tail[1].startswith("Considered: Orb of Transmutation (0.005681 Exalted Orbs), ")
    assert tail[2].startswith("Left out, no price in the price file: Regal Orb, ") and "Greater Essence of Ruin" in tail[2]
    assert any(line.startswith("Not used unless you add --desecration: Preserved Rib") for line in tail)  # `--no-desecration` (#2047)
    thin = "a thin market, not a market price: {} trades counted that day (poe.ninja Essences, Runes of Aldur, read 2026-12-03)"
    assert "Not used unless you add --fracturing: Fracturing Orb." in tail
    assert (
        f"Not used unless you add --replacing-essences: Essence of Horror ({thin.format(2)}), Essence of Hysteria ({thin.format(3)}), "
        "Essence of the Abyss, Omen of Sinistral Crystallisation, Omen of Dextral Crystallisation."
    ) in tail


def test_the_command_offers_desecration_by_default(data, files):
    """Without `--no-desecration` the bones and the reveal are offered (#2047): the small target's plan considers the Preserved Rib,
    and its cost is no dearer than without them."""
    code, text = run(data, files / "target.json", files / "prices.json", desecration=True)
    assert code == PLAN
    considered = next(line for line in text.splitlines() if line.startswith("Considered: "))
    assert "Preserved Rib (" in considered and "--desecration:" not in text
    without = run(data, files / "target.json", files / "prices.json")[1]
    cost = lambda words: float(words.splitlines()[0].split()[2].replace(",", ""))  # noqa: E731
    assert cost(text) <= cost(without) * (1 + 1e-3)


def test_the_states_that_differ_only_in_a_mod_the_target_does_not_use_are_one_step(data, files):
    """Movement speed alone on a magic pair: a Greater Transmutation gives MovementVelocity6 (1000 of 50000), a suffix (32000, of
    many groups: many states of the search) or another prefix (17000, a new base); on any suffix a Greater Augmentation draws
    MovementVelocity6 1000 of 18000. The suffix states are one step, its chance theirs."""
    target = files / "speed.json"
    target.write_text(json.dumps({**SMALL_TARGET, "rarity": "magic", "requirements": [{"groups": ["MovementVelocity"]}]}), encoding="utf-8")
    on_suffix = (GREATER_AUGMENTATION, Fraction(17000, 18000))
    constant = GREATER_TRANSMUTATION + Fraction(32000, 50000) * on_suffix[0]
    multiple = Fraction(32000, 50000) * on_suffix[1] + Fraction(17000, 50000)
    mean = solved(constant, multiple, BASE)
    code, text = run(data, target, files / "prices.json")
    assert code == PLAN
    lines = text.splitlines()
    assert lines[0] == f"Mean cost: {float(mean):.4g} Exalted Orbs (best plan found, not proved)."
    assert lines[3:13] == [
        "Step 1. Normal Tasalian Greaves with no mod",
        "   Greater Orb of Transmutation (0.5001 Exalted Orbs a use)",
        "   - if it turns magic and gains 35% increased Movement Speed · T1 (2%): done",
        "   - if it turns magic and gains any suffix the target does not use (64%): step 2",
        "   - else (34%): buy a new Tasalian Greaves and start again (step 1)",
        "Step 2. Magic Tasalian Greaves: any suffix the target does not use",
        "   Greater Orb of Augmentation (0.1 Exalted Orbs a use)",
        "   - if it gains 35% increased Movement Speed · T1 (5.56%): done",
        "   - else (94.4%): buy a new Tasalian Greaves and start again (step 1)",
        "",
    ]


def test_a_bought_start_prints_its_buy_line_and_restarts_on_another_such_item(data, files):
    """From magic boots with MovementVelocity6 bought at 20: a Greater Augmentation for ChaosResist4-6 (750 of 32000), then Greater
    Essence of the Mind; anything else buys another such pair."""
    mean = solved(GREATER_AUGMENTATION + Fraction(750, 32000) * GREATER_MIND, Fraction(31250, 32000), BOUGHT)
    code, text = run(data, files / "target.json", files / "prices.json", "--start", files / "start.json")
    assert code == PLAN
    lines = text.splitlines()
    assert lines[:3] == [
        f"Mean cost: {float(mean):.4g} Exalted Orbs (best plan found, not proved).",
        "Start: buy a magic Tasalian Greaves, item level 82, with 35% increased Movement Speed · T1: 20 Exalted Orbs (stated by "
        "the caller: a figure the test states).",
        "",
    ]
    assert lines[3:7] == [
        "Step 1. Magic Tasalian Greaves: 35% increased Movement Speed · T1",
        "   Greater Orb of Augmentation (0.1 Exalted Orbs a use)",
        "   - if it gains +(16-19)% to Chaos Resistance · T3 or better (2.34%): step 2",
        "   - else (97.7%): buy another such item and start again (step 1)",
    ]


def test_a_refused_target_prints_the_reason_and_exits_1(data, files):
    """Reference craft 1 whole on the snapshot alone: its chaos resistance needs Greater Essence of Ruin, which has no price there."""
    code, text = run(data, "poe2-r01-movement-speed-boots", files / "prices.json")
    assert code == REFUSED
    assert text.startswith("No plan: no sequence of the offered actions reaches the target from a normal Tasalian Greaves")
    assert "the most requirements one item met at once was 2 of 3" in text and "Greater Essence of Ruin" in text

    start = files / "wrong-level.json"
    start.write_text(json.dumps({**BOUGHT_START, "item_level": 80}), encoding="utf-8")
    code, text = run(data, files / "target.json", files / "prices.json", "--start", start)
    assert code == REFUSED and "No plan: the bought start differs from the target: its item level is 80" in text


@pytest.mark.parametrize(
    ("change", "words"),
    [
        ({"colour": "red"}, "unknown key 'colour'"),
        ({"requirements": [{"groups": "MovementVelocity"}]}, "groups must be a list"),
        ({"item_level": 0}, "item level 0 is outside"),
    ],
)
def test_a_bad_target_file_exits_2_with_what_is_wrong(data, files, capsys, change, words):
    target = files / "bad-target.json"
    target.write_text(json.dumps({**SMALL_TARGET, **change}), encoding="utf-8")
    with pytest.raises(SystemExit) as exit_:
        run(data, target, files / "prices.json")
    assert exit_.value.code == BAD_ARGUMENTS and words in capsys.readouterr().err


def test_a_bought_start_that_meets_the_target_prints_no_step(data, files):
    target = files / "speed-only.json"
    target.write_text(json.dumps({**SMALL_TARGET, "rarity": "magic", "requirements": [{"groups": ["MovementVelocity"]}]}), encoding="utf-8")
    code, text = run(data, target, files / "prices.json", "--start", files / "start.json")
    lines = text.splitlines()
    assert code == PLAN and lines[0] == "Mean cost: 20 Exalted Orbs (best plan found, not proved)."
    assert lines[2] == "It meets the target as bought: no step." and lines[3] == "" and lines[4].startswith("Considered: ")


def _speed_plan(data, files):
    """The plan of movement speed alone on a magic pair (`test_the_states_that_differ_only_...`) and two of the suffix states its
    step 2 merges, a state that meets the target and one that starts again."""
    target = files / "speed-only.json"
    target.write_text(json.dumps({**SMALL_TARGET, "rarity": "magic", "requirements": [{"groups": ["MovementVelocity"]}]}), encoding="utf-8")
    plan = plan_target(load_target(str(target)), load_price_file(files / "prices.json"), data, desecration=False)
    acting = [step for step in plan.steps if not step.move.restart and step.state != plan.start]
    first, second = acting[0], acting[1]
    restart = next(step for step in plan.steps if step.move.restart)
    goal = next(outcome for outcome, _ in plan.steps[0].outcomes if all(outcome != step.state for step in plan.steps))
    return plan, first, second, restart, goal


def test_a_merged_steps_chances_are_per_use_weighed_by_how_often_each_state_is_used(data, files):
    """A made-up plan over the real states: the start leads to two suffix states A and B (half each), which look alike and take the
    same action; on A it leaves the item as it was half the time and meets the target else; on B it meets the target a quarter of
    the time and starts again else. A is used 0.5 / (1 - 0.5) = 1 time a try, B 0.5: per use, "nothing changes" 2/3 * 1/2 = 1/3,
    done 2/3 * 1/2 + 1/3 * 1/4 = 5/12, else 1/3 * 3/4 = 1/4."""
    plan, first, second, restart, goal = _speed_plan(data, files)
    start = plan.steps[0]
    made = dataclasses.replace(plan, steps=(
        dataclasses.replace(start, outcomes=((first.state, Fraction(1, 2)), (second.state, Fraction(1, 2)))),
        dataclasses.replace(first, outcomes=((first.state, Fraction(1, 2)), (goal, Fraction(1, 2)))),
        dataclasses.replace(second, outcomes=((goal, Fraction(1, 4)), (restart.state, Fraction(3, 4)))),
        restart,
    ))  # fmt: skip
    lines = plan_text(made, data)
    at = lines.index("Step 2. Magic Tasalian Greaves: any suffix the target does not use")
    assert lines[at + 2:at + 5] == (
        "   - if it gains 35% increased Movement Speed · T1 (41.7%): done",
        "   - if nothing changes (33.3%): use it again",
        "   - else (25%): buy a new Tasalian Greaves and start again (step 1)",
    )


def test_the_reach_of_a_loop_through_two_states(data, files):
    """Start to A; A to B or done, half each; B back to A or a new start, half each: A is reached 1 / (1 - 1/4) = 4/3 times a try,
    B 2/3."""
    plan, first, second, restart, goal = _speed_plan(data, files)
    start = plan.steps[0]
    made = dataclasses.replace(plan, steps=(
        dataclasses.replace(start, outcomes=((first.state, Fraction(1)),)),
        dataclasses.replace(first, outcomes=((second.state, Fraction(1, 2)), (goal, Fraction(1, 2)))),
        dataclasses.replace(second, outcomes=((first.state, Fraction(1, 2)), (restart.state, Fraction(1, 2)))),
        restart,
    ))  # fmt: skip
    visits = _visits(made, {restart.state})
    assert visits[first.state] == pytest.approx(4 / 3, rel=1e-9) and visits[second.state] == pytest.approx(2 / 3, rel=1e-9)


def test_a_bad_start_file_exits_2(data, files, capsys):
    for change in ({"quality": {"percent": "20"}}, {"quality": {"percent": True}}, {"quality": {"percent": 20.5}}, {"mods": "x"}):
        start = files / "bad-start.json"
        start.write_text(json.dumps({**BOUGHT_START, **change}), encoding="utf-8")
        with pytest.raises(SystemExit) as exit_:
            run(data, files / "target.json", files / "prices.json", "--start", start)
        assert exit_.value.code == BAD_ARGUMENTS
    deep = files / "deep.json"
    deep.write_text("[" * 100_000, encoding="utf-8")
    with pytest.raises(SystemExit) as exit_:
        run(data, deep, files / "prices.json")
    assert exit_.value.code == BAD_ARGUMENTS and "not valid JSON" in capsys.readouterr().err


def test_bad_arguments_exit_2(data, files, capsys):
    for argv in ([files / "target.json"], [files / "target.json", files / "no-such-prices.json"],
                 [files / "target.json", files / "prices.json", "--seconds", "0"]):  # fmt: skip
        with pytest.raises(SystemExit) as exit_:
            run(data, *argv)
        assert exit_.value.code == BAD_ARGUMENTS
    assert "no-such-prices.json" in capsys.readouterr().err


def test_the_limits_given_on_the_command_line_bind_the_run(data, files):
    """--seconds and --memory-mb replace the machine's settings: a time net far too short for the walk stops it, and the answer
    says which limit stopped it (a plan over what it searched, or a refusal naming the limit)."""
    code, text = run(data, files / "target.json", files / "prices.json", "--seconds", "0.000001", "--memory-mb", "100000")
    assert code in (PLAN, REFUSED) and "time limit" in text


THIN_OMEN = (
    "Omen of Sinistral Necromancy: a thin market, not a market price: 6 trades counted that day (poe.ninja Ritual, Runes of Aldur, read "
    "2026-12-03)"
)
FREE_REVEAL = "free at the Well of Souls"  # the reveal's price note in a player's words, the solver's token left to the code (#2067)
DESECRATION_LINE = (  # the small target's desecration goods with a price in the snapshot (#2047), not asked for
    f"Not used unless you add --desecration: Preserved Rib, Ancient Rib, Preserved Rib with Omen of Sinistral Necromancy ({THIN_OMEN}), "
    f"Preserved Rib with Omen of Dextral Necromancy, Ancient Rib with Omen of Sinistral Necromancy ({THIN_OMEN}), Ancient Rib with Omen "
    f"of Dextral Necromancy, Reveal the desecrated mod at the Well of Souls ({FREE_REVEAL}), Reveal the desecrated mod at the Well of "
    "Souls with Omen of Abyssal Echoes."
)


def prices_of(files):
    return load_price_file(files / "prices.json")


def test_the_goods_left_out_unless_asked_for_print_one_line_for_each_option_that_asks(data, files):
    """#2056: desecration's goods (`Plan.not_asked`) print as the other groups do (`Plan.not_offered`), each on a line naming the
    option that asks for them, after what was left out for want of a price."""
    plan = plan_target(load_target(str(files / "target.json")), prices_of(files), data, desecration=False)
    lines = plan_text(plan, data)
    asked = [line for line in lines if line.startswith(("Not used unless you add", "Left out, offered only when asked"))]
    assert [line.split(":")[0] for line in asked] == [
        "Not used unless you add --fracturing", "Not used unless you add --replacing-essences", "Not used unless you add --desecration",
    ]  # fmt: skip
    assert asked[-1] == DESECRATION_LINE and lines[-1] == DESECRATION_LINE


def test_the_command_prints_the_plan_its_defaults_make_with_every_group_left_out(data, files):
    """The command's words are `plan_text`'s of `plan_target`'s plan with its own defaults, whichever goods those leave out."""
    target, prices = load_target(str(files / "target.json")), prices_of(files)
    code, text = run(data, files / "target.json", files / "prices.json", desecration=True)  # no option: the defaults
    assert code == PLAN
    assert text.splitlines() == list(plan_text(plan_target(target, prices, data), data))


def test_the_options_that_ask_for_left_out_goods_reach_the_plan(data, files, monkeypatch):
    """--desecration, --fracturing and --replacing-essences (and their --no- forms) reach `plan_target`; without them, nothing is
    passed and its defaults stand, whichever they are. A plan made with --fracturing no longer names the Fracturing Orb among the
    goods left out, one made with --no-fracturing does."""
    asked = []

    def spy(*args, **options):
        asked.append({name: options[name] for name in ("desecration", "fracturing", "replacing_essences") if name in options})
        return plan_target(*args, **{**options, "desecration": False})  # desecration's search is the slow one; its words are above

    monkeypatch.setattr(command, "plan_target", spy)
    for argv, wanted in (
        ((), {}), (("--desecration",), {"desecration": True}), (("--no-desecration",), {"desecration": False}),
        (("--fracturing",), {"fracturing": True}), (("--no-fracturing",), {"fracturing": False}),
        (("--replacing-essences",), {"replacing_essences": True}),
        (("--desecration", "--fracturing", "--replacing-essences"), {"desecration": True, "fracturing": True, "replacing_essences": True}),
    ):  # fmt: skip
        code, text = run(data, files / "target.json", files / "prices.json", *argv, desecration=True)  # the argv alone
        assert code == PLAN
        assert asked[-1] == wanted, argv
        lines = text.splitlines()
        assert ("Not used unless you add --fracturing: Fracturing Orb." in lines) is (not wanted.get("fracturing", False))
        assert any(line.startswith("Not used unless you add --replacing-essences") for line in lines) is (
            not wanted.get("replacing_essences", False)
        )
