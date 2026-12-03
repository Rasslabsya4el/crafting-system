"""The craft board (#1818): a finished plan drawn as the owner's board. May import only: data, rules, items, actions, abstraction, solver, risk,
simulator, prices, targets, planner, cli.

A card is ONE item as the trade site shows it (one rarity, every slot a row: the named mod, "рандомный префикс / суффикс", or empty), one craft
is applied to it, and its outcomes follow with their chances, each leading to another card; a summary card beside the goal says the whole
cost, the actions and the steps. Rerolls whose results differ only in how many random mods they hold are one card ("… или пусто", the owner's
variant A of 2026-11-28). The form is the CAPPED one: at most `CARD_CAP` (45) cards, the rare outcomes folded into each step's window.

* `build_board(plan, data, craft)`: the board as a dict (`board.json`), from a `Plan` as the planner's entry returns it (`plan_target`), or
  as a saved plan gives it back (`cli.load_plan`). It reads the route page's own item rows and flow solve (`cli`'s names for the board), so
  the board and the page draw the same items. No planning happens here.
* `check(board)` and `text_breaches(dump, board)`: the invariants (I1 to I33, I26b one rarity, V1 one veiled row, M3), each breach in words;
  `report(board)`: the notes that are not breaches.
* `board_text(board)`: the board as plain text, card by card and step by step, as a reader reads it; `text_lint(board, text)` its lint.
* `board_page(board, craft, fonts, images)`: the self-contained HTML page.
* `python -m crafting_system.board PLAN_FILE`: the command (`__main__`).

Every word on the board comes from a general rule and the vocabulary `vocab.ru.json`; no mod, base or craft name decides anything. The module
was moved from the scratch pipeline `craftboard` (commit c5ec7d7) as it was, with its other forms (the root form, the main-path form, the
reroll loop, variant B) left out.
"""

from ._build import CARD_CAP, build_board
from ._check import check, report, text_breaches
from ._dump import dump as board_text
from ._dump import lint as text_lint
from ._page import board_page

__all__ = ["CARD_CAP", "board_page", "board_text", "build_board", "check", "report", "text_breaches", "text_lint"]
