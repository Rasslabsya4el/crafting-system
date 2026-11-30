"""The craft board in the repo (#1818): the capped board built from the plan the planner's entry returns, and its invariants as tests.

The board is the owner's form (memory board-card-is-one-item, OR-46): a card is ONE item as the game shows it (one rarity, every slot a row),
one craft on it, its outcomes with their chances, a summary card beside the goal; at most 45 cards, the rare outcomes folded. The plans here
are toy plans of the planner's one entry (`plan_target`) on the toy boots of `listing_support`, so they run on every system with no game
data; each invariant of the scratch pipeline's `check.py` is shown to hold on a real board of such a plan and to fire on the board broken
on purpose. Two real plans (R10, R12) are compared card for card with the boards the scratch pipeline published, where their saved plans
are at hand: `CRAFTING_BOARD_PLANS` names a folder holding `R10.plan` and `R12.plan` (`--save-plan`, the same code and game data).

Rules: OR-46, OR-53 (no site work: the board is built, not served), OR-57 (Ubuntu and Windows).
"""

import copy
import dataclasses
import json
import os
from pathlib import Path

import pytest
from items_support import DATA  # noqa: F401  (the fixture's data loads the rules the toy plans read)
from listing_support import prices, rare_toy

from crafting_system.board import CARD_CAP, board_page, board_text, build_board, check, report, text_breaches
from crafting_system.board.__main__ import write_board
from crafting_system.planner import PlanSettings, plan_target
from crafting_system.prices import PriceEntry
from crafting_system.targets import parse_target

TARGET = """\
base: Toy Listing Boots
item_level: 86
start_item:
  rarity: rare
start: given
requirements:
  - family: ToyS1
    min_tier: any
  - at_least: 1
    of:
      - family: ToyP1
        min_tier: any
      - family: ToyS2
        min_tier: any
"""
FIXTURES = Path(__file__).parent / "fixtures" / "board"


def toy_board(methods: tuple[str, ...]) -> dict:
    data = rare_toy()
    priced = prices(None)
    extra = {name: PriceEntry(1.0, "fixture") for name in ("Exalted Orb", "Orb of Annulment", "Chaos Orb")}
    plan = plan_target(data, parse_target(TARGET, data, source="toy-board.yaml"), dataclasses.replace(priced, prices={**priced.prices, **extra}),
                       PlanSettings(recipe_starts=False, methods=methods))
    return build_board(plan, data, "TOY")


@pytest.fixture(scope="module")
def board():
    """Exalted Orbs and Orbs of Annulment: 30 cards, every invariant held."""
    return toy_board(("exalted-orb", "annulment-orb"))


@pytest.fixture(scope="module")
def chaos_board():
    """Chaos, Exalted and Annulment: the Chaos Orb's rare results are folded into its step's window, and two cards look alike."""
    return toy_board(("chaos-orb", "exalted-orb", "annulment-orb"))


def breaks(board: dict, change) -> list[str]:
    broken = copy.deepcopy(board)
    change(broken)
    return check(broken)


def card(board: dict, n: int) -> dict:
    return next(it for it in board["items"] if it["n"] == n)


def test_the_board_of_the_entrys_plan_holds_every_invariant(board):
    assert len(board["items"]) <= CARD_CAP
    assert check(board) == []
    text = board_text(board)
    assert text_breaches(text + "\n", board) == []
    assert board["summary"]["mean"] == pytest.approx(board["stats"]["plan_mean"], rel=1e-9)


def test_every_card_is_one_item_of_one_rarity_with_every_slot_a_row(board):
    for it in board["items"]:
        assert it["rarity"] in ("Normal", "Magic", "Rare") and not it.get("rarity_any")
        assert {v["rarity"] for v in it["views"]} == {it["rarity"]}
        # a rare toy boot has three slots a side: each is a named mod, "рандомный …", "… или пусто" or "пусто"
        assert len(it["prefixes"]) == len(it["suffixes"]) == 3
        assert all(not r["any"] or r["text"] in ("any mod", "any mod or empty", "empty") for r in it["prefixes"] + it["suffixes"])


def test_a_step_folds_its_rare_results_and_the_board_says_the_plans_own_same_look_other_action(chaos_board):
    assert any((s.get("folded") or {}).get("rows") for s in chaos_board["steps"])
    # the plan acts otherwise on items that look the same (plan-side, M3 of the merge rule): said, never hidden
    assert [line[:3] for line in check(chaos_board)] == ["M3:"]
    assert text_breaches(board_text(chaos_board) + "\n", chaos_board) == []


def test_i1_the_chances_of_a_step_add_up_to_one(board):
    def change(b):
        b["steps"][1]["outcomes"][0]["chance"] += 0.01

    assert any(line.startswith(f"I1 step {board['steps'][1]['n']}: chances sum to") for line in breaks(board, change))


def test_i18_a_result_of_a_fifth_of_the_uses_is_never_folded(chaos_board):
    step = next(s for s in chaos_board["steps"] if (s.get("folded") or {}).get("rows"))

    def change(b):
        s = next(x for x in b["steps"] if x["id"] == step["id"])
        row = s["folded"]["rows"][0]
        s["outcomes"][0]["chance"] -= 0.25 - row["chance"]
        s["folded"]["chance"] += 0.25 - row["chance"]
        row["chance"] = 0.25

    assert f"I18 step {step['n']}: a folded row of 25.0%" in breaks(chaos_board, change)


def test_i21_no_board_has_more_than_45_cards(board):
    def change(b):
        while len(b["items"]) <= CARD_CAP:
            b["items"].append(dict(copy.deepcopy(b["items"][-1]), id=f"x{len(b['items'])}", n=len(b["items"]) + 1))

    assert f"I21 {CARD_CAP + 1} cards (limit 45)" in breaks(board, change)


def test_i26_a_card_drawn_in_one_rarity_stands_for_items_of_that_rarity_only(board):
    n = board["items"][1]["n"]

    def change(b):
        card(b, n)["rarity"] = "Magic"

    assert f"I26 card {n}: drawn Magic, stands for ['Rare']" in breaks(board, change)


def test_i26b_the_goal_card_is_one_rarity_too(board):
    def change(b):
        b["target"]["rarity_any"] = "Magic или Rare"

    assert any(line.startswith("I26b card goal:") for line in breaks(board, change))


def test_i27_a_row_is_a_named_mod_a_random_mod_or_an_empty_slot(board):
    n = board["items"][1]["n"]

    def change(b):
        card(b, n)["prefixes"][-1] = dict(card(b, n)["prefixes"][-1], any=True, text="лишних модов: 0-2")

    assert f"I27 card {n}: an unnamed row 'лишних модов: 0-2'" in breaks(board, change)


def test_i28_a_card_draws_no_mod_an_item_behind_it_lacks(board):
    it = next(it for it in board["items"] if any(r["text"] == "empty" for r in it["prefixes"]))
    named = next(r for x in board["items"] for r in x["prefixes"] if not r["any"])

    def change(b):
        rows = card(b, it["n"])["prefixes"]
        rows[[r["text"] for r in rows].index("empty")] = dict(named)

    assert any(line.startswith(f"I28 card {it['n']}: draws") for line in breaks(board, change))


def test_i29_one_craft_per_step(board):
    step = next(s for s in board["steps"] if s["on"] is not None)

    def change(b):
        s = next(x for x in b["steps"] if x["id"] == step["id"])
        s["title"] += ", затем Orb of Annulment"

    assert any(line.startswith(f"I29 step {step['n']}: more than one craft") for line in breaks(board, change))


def test_i30_the_arrow_over_a_card_names_every_card_that_leads_to_it(board):
    it = next(it for it in board["items"] if (it.get("returns_from") or {}).get("ns"))

    def change(b):
        card(b, it["n"])["returns_from"]["ns"] = it["returns_from"]["ns"][1:]

    assert any(line.startswith(f"I30 card {it['n']}:") for line in breaks(board, change))


def test_i31_the_summary_card_adds_up_to_the_boards_mean(board):
    def change(b):
        b["summary"]["mean"] *= 1.1

    assert any(line.startswith("I31 summary") for line in breaks(board, change))


def test_i32_no_item_fits_two_cards_of_one_craft(board):
    act = {s["on"]: s["action"]["label"] for s in board["steps"]}
    a, b_ = next((x, y) for x in board["items"] for y in board["items"] if x["n"] < y["n"] and act[x["id"]] == act[y["id"]] and x["views"] != y["views"])

    def change(b):
        card(b, b_["n"])["views"] = copy.deepcopy(a["views"]) + card(b, b_["n"])["views"]

    assert any(line.startswith(f"I32 card {b_['n']}: an item behind it also fits card(s) [{a['n']}") for line in breaks(board, change))


def test_m3_the_visits_of_a_look_the_plan_treats_otherwise_stay_within_the_bound(board):
    def change(b):
        b["stats"]["merge"]["same_look_other_action"] = 0.02

    assert "M3: 2.000% of visits share a look with another action (bound 0.5%)" in breaks(board, change)


def test_v1_a_card_draws_at_most_one_veiled_row(board):
    n = board["items"][1]["n"]
    veiled = {"side": "prefix", "text": "Veiled Prefix", "tier": {"tag": "", "roll_min": None, "essence": None}, "source": "veiled", "wanted": False,
              "any": False, "key": "prefix|Veiled Prefix||veiled"}

    def change(b):
        card(b, n)["prefixes"][-2:] = [dict(veiled), dict(veiled)]

    assert f"V1 card {n}: 2 veiled rows" in breaks(board, change)


def test_the_report_of_a_held_board_holds_no_breach(board):
    assert not any(line.startswith(("I", "V1", "M3")) for line in report(board))


def test_the_command_writes_the_board_its_text_and_its_page(board, tmp_path):
    assert write_board(board, "TOY", tmp_path) == []
    assert json.loads((tmp_path / "board.json").read_text(encoding="utf-8"))["items"] == board["items"]
    assert (tmp_path / "dump.txt").read_text(encoding="utf-8") == board_text(board) + "\n"
    page = (tmp_path / "TOY.html").read_text(encoding="utf-8")
    assert page.startswith("<!doctype html>") and "const DATA = " in page and "const VOCAB = " in page
    assert "@font-face" not in page and "data:image/png" not in page  # no game font or image without the folders that hold them


def test_the_page_embeds_the_fonts_and_images_of_the_folders_it_is_given(board, tmp_path):
    fonts, images = tmp_path / "fonts", tmp_path / "images"
    fonts.mkdir()
    images.mkdir()
    for name in ("Fontin-Regular.otf", "Fontin-SmallCaps.otf", "CVCyrSerif-Regular.ttf"):
        (fonts / name).write_bytes(b"font")
    for name in ("header-rare-left.png", "header-rare-middle.png", "header-rare-right.png"):
        (images / name).write_bytes(b"png")
    page = board_page(board, "TOY", fonts, images)
    assert page.count("@font-face") == 3 and ".ib-head-rare.ib-single{background:url(data:image/png;base64," in page


REAL = os.environ.get("CRAFTING_BOARD_PLANS")


def cards_of(board: dict) -> dict:
    """What a player reads on a board, card for card: each card's item (rarity, every slot) and the rows of the step on it (chance, the card
    it leads to, its words). Step titles are left out: the scratch pipeline's last rules (c5ec7d7) worded some after the boards were
    published (R12's Harvest step names the game's own craft text)."""
    rows = lambda it: [(r["side"], r["text"], r.get("source"), (r.get("tier") or {}).get("tag"), r.get("tag")) for r in it["prefixes"] + it["suffixes"]]  # noqa: E731
    steps = {s["on"]: s for s in board["steps"]}
    out = []
    for it in board["items"]:
        s = steps.get(it["id"], {})
        out.append({"n": it["n"], "rarity": it["rarity"], "rows": [list(r) for r in rows(it)],
                    "outcomes": [[round(o["chance"], 9), o["to"], o.get("words")] for o in s.get("outcomes", [])]})
    return {"cards": out, "goal": [list(r) for r in rows(board["target"])], "mean": round(board["summary"]["mean"], 6)}


@pytest.mark.skipif(not REAL, reason="CRAFTING_BOARD_PLANS names no folder of saved plans (R10.plan, R12.plan)")
@pytest.mark.parametrize("craft", ["R10", "R12"])
def test_the_boards_of_r10_and_r12_equal_the_published_scratch_boards_card_for_card(craft):
    from abstraction_support import real_game_data

    from crafting_system.cli import load_plan

    data = real_game_data()
    plan = load_plan(Path(REAL) / f"{craft}.plan", data).plan
    built = build_board(plan, data, craft)
    assert check(built) == []
    assert cards_of(built) == json.loads((FIXTURES / f"{craft}.cards.json").read_text(encoding="utf-8"))
