"""B1's offers and kernels are what they were before the implicits, the quality and the offer joined the contract (ticket #142).

"Done when": on the routes R05 and R10 to R13 the offers (labels, resources, left-out reasons) and the kernels of the start
state (every state by its `repr`, with its integer weight) are byte-identical to those of main before the ticket. The
golden file `tests/golden/b1_unchanged_142.json` was written by `b1_unchanged_support.py` run on the code of main without this ticket (6d0714e; the route R13 was re-made there because #247 made the fossil sets an opt-in kind, which now shows in its left-out kinds; #70 did the same for the Exalted, Annulment, Fracturing and corrupted-essence kinds: only the R13 left-out digest moved, its offers and kernels are byte-identical; the left-out digests of all six routes were re-made for ticket #262, whose new corrupting kind `locus` is now named beside the Vaal Orb as not offered to a target that takes no corrupted item (offers and kernels byte-identical); the kernels digest of the route R12 was re-made for ticket #310, because the Battle Royale cast speed suffix `IncreasedCastSpeed2Royale` left the amulet pool and its kernels' weights moved: with the rule off the old digest comes back, and the offers, the left-out reasons and the start state did not move; the left-out digests were re-made again for ticket #225, whose recombinator moved from the kinds the planner cannot use to the opt-in ones (offers and kernels byte-identical), and for ticket #223, which moved the imprint and the restore from the kinds the planner cannot use to the opt-in ones: offers and kernels byte-identical; and for ticket #943, which names the Orb of Scouring and the Orb of Alchemy apart from the other kinds the planner cannot use, with their reason: offers and kernels byte-identical; and for ticket #832, which made the Awakener's Orb a planner kind, so it left the kinds the planner cannot use: offers and kernels byte-identical; and the limits digests of R05, R10, R10 with 70 life, R11 and R12 for ticket #991, whose bench-craft labels in the left-out crafts write a negative range low-high: the limits are the same once their ranges are read low-high, offers and kernels byte-identical; and the limits digests of all six routes for ticket #405, whose left-out groups name the run's methods setting instead of the target: the old digests come back with the old words, offers and kernels byte-identical; and the limits digests of all six routes for ticket #1125, whose opt-in limit names Hinekora's Lock, off unless the run's methods name it (OR-37): offers and kernels byte-identical; and the limits digests of all six routes for ticket #818, which made the influenced Exalted Orbs a planner kind, so they left the kinds the planner cannot use: offers and kernels byte-identical; and the limits digests of all six routes for ticket #159, which made the catalysts a planner kind, so they left the kinds the planner cannot use, and then names no method that only sets the quality (the catalysts, the quality currency) for a target that asks for none: offers and kernels byte-identical; and the limits digests of all six routes for ticket #1195, which made the Orb of Dominance a planner kind, so it left the kinds the planner cannot use: offers and kernels byte-identical; and the limits digests of all six routes for ticket #973, which made the Orb of Scouring and the Orb of Alchemy planner kinds: under the classic offers they move from the kinds the planner cannot use to the opt-in ones, offers and kernels byte-identical; and the limits digests of all six routes for ticket #1231, which made the Blessed Orb a planner kind, so it left the kinds the planner cannot use, and names it for no target that asks for no implicit roll: offers and kernels byte-identical; and the limits digests of all six routes for ticket #1196, which made the beast influence recipes a planner kind, so they left the kinds the planner cannot use: offers and kernels byte-identical; ticket #1277 took the lists read off the catalog (the kinds not named, the kinds offered only when named, the methods the planner cannot use yet) out of the limits digest, so a new method no longer moves it: the limits digests of all six routes are of the other limits since, offers and kernels byte-identical, and those lists are checked by `test_catalog_lists.py` and `tests/golden/reachability.md`; and the kernels digests of R10, R10 with 70 life and R11 for ticket #1472, which plans their start at item level 85, where a player buys it: the pool gains one suffix on R10's boots and three on R11's helmet, so the kernels' weights moved; offers, limits and the start state did not move; and the limits digests of all six routes for ticket #1442, whose note on the corrupting methods a target that takes no corrupted item is not offered says that each of them corrupts the item (a fossil set only with a Bloodstained Fossil): offers and kernels byte-identical; and the kernels digest of R10 with 70 life for ticket #993, whose Essences of Greed force a Life that a roll limit of 70 tells apart: the forced mod now rolls by its law instead of being refused, so those kernels moved; offers, limits and the start state did not move); the policies and
means of R05, R10 and R11 are pinned the same way by `plans_118.json` (`test_prune_bound.py`), and the routes by the
golden pages of the CLI tests. The fingerprints need the cached dump and skip cleanly without it, as in CI.

Every test here plans with the CLASSIC offers (`cli_support.CLASSIC_KINDS`, `CLASSIC_OFFERS` below): what a target with no
`actions:` was offered before #886 turned every beta method on, so its records of before hold. It is not a test of the default plan:
with every method on, a real route gives no plan within CI's time and memory, and the heavy benchmark records those plans.
"""

import json
from pathlib import Path

import golden_diff
import pytest
from abstraction_support import real_game_data
from b1_unchanged_support import TARGETS, route_fingerprint

CLASSIC_OFFERS = True  # tests/conftest.py: this module plans with `cli_support.CLASSIC_KINDS` (#886)

GOLDEN = json.loads((Path(__file__).parent / "golden" / "b1_unchanged_142.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def real():
    return real_game_data()


def test_the_golden_file_holds_every_route():
    assert set(GOLDEN) == set(TARGETS)


@pytest.mark.parametrize("stem", TARGETS)
def test_the_offers_and_the_kernels_of_the_route_did_not_move(real, stem):
    found = route_fingerprint(real, stem)
    expected = GOLDEN[stem]

    def same(keys: tuple[str, ...], title: str) -> None:
        golden_diff.check_objects({key: expected[key] for key in keys}, {key: found[key] for key in keys}, f"{stem}: {title}")

    same(("offers", "offers_sha"), "the offers moved")
    same(("limits", "limits_sha"), "the limits of the offers moved")
    same(("start",), "the start state moved (its repr is what a B1 state always read)")
    same(("kernels", "kernels_sha"), "a kernel moved")
