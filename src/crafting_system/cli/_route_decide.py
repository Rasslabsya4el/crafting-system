"""Where a step's items go next, as a list a player reads from the top: the first row whose conditions hold on his item says the step (#1526).

The plan picks the next action by the item a use leaves, so the items of two branches of a step are told apart by what a player sees on
them (the wanted mods held and their tiers, crafted and fractured mods, the mods the target does not need on each side with their attack or
caster tag, the veiled mods, the open slots, the rarity: hand test H63, 0 misses on R11, R13, R14, R17, R20, R24 once the veiled mods are
in). Said branch by branch against every other branch at once, a branch of many kinds of item took four kinds of four conditions each (300
to 600 characters, "with A and B, or with C and D, or ..."), or no words at all. Said as a decision list, each row only parts its items
from the items of the rows below it, so a row takes one to three conditions and the last row none ("any other item").

`decision_list` is the greedy rule learner of H63 (`.claude/scratch/h63/h63.py`, `learn1`): each row is the conjunction of at most
`MOST_CONDITIONS` conditions that covers the most of what is left of one label and nothing of another, the most visits first (a player meets
the common items first), fewer conditions on a tie; it is run once scoring by visits and once by items, and the shorter list is kept. Items
whose conditions are all equal and whose labels differ cannot be parted by any row: the caller gives them one label of their own beforehand
(`_View.decisions`: "items that look alike", which is a question for the planner, not page wording).
"""

from __future__ import annotations

import numpy as np

MOST_CONDITIONS = 3  # the most conditions one row joins: past them a row no longer reads as a check a player makes
TRIPLE_POOL = 24  # the conditions a triple is formed from: the ones that each cover the most of what is left
LAST_TRIED = 3  # the heaviest places tried as the last row ("any other item"): each try is a whole list
SHOWN_ROWS = 8  # the most rows a list of one stage shows before it is said stage by stage (`staged_list`)
SPLIT_DEPTH = 2  # the most times a stage's list is parted again by one more fact (`staged_list`)
SPLIT_POOL = 12  # the facts tried for one such parting: the ones that part the stage's uses most evenly
STAGES_SHOWN = 0.9  # a staged list shows its stages, heaviest first, until they hold 90% of the uses; the rest is folded as rarer groups


def decision_list(tests: np.ndarray, labels: np.ndarray, mass: np.ndarray, negative: np.ndarray | None = None) -> list[tuple[tuple[int, ...] | None, int]]:
    """Rows `(conditions, label)` that send every item to its label: `tests[c, i]` whether condition `c` holds on item `i`, `labels[i]` its
    label (equal conditions on two items imply equal labels), `mass[i]` how often it comes. The last row has conditions None ("any other").
    Of the lists tried, the one of fewest rows, then fewest conditions, then fewest `negative` ones ("without ..."): "with A: X, else Y"
    reads better than "without A: Y, else X"."""
    if not labels.size:
        return []
    views, at = np.unique(tests.T, axis=0, return_inverse=True)  # items a player sees alike are one item to the rows
    at = at.reshape(-1)
    view_labels = np.zeros(len(views), dtype=labels.dtype)
    view_labels[at] = labels
    view_mass = np.bincount(at, weights=mass, minlength=len(views))
    view_tests = np.ascontiguousarray(views.T)
    best, best_size = None, None
    heavy = sorted(np.unique(view_labels).tolist(), key=lambda label: -float(view_mass[view_labels == label].sum()))[:LAST_TRIED]
    for last in (None, *heavy):
        for by_mass in (True, False):
            rows = _learn(view_tests, view_labels, view_mass, by_mass, last)
            used = [c for conditions, _ in rows for c in conditions or ()]
            size = (len(rows), len(used), 0 if negative is None else int(sum(bool(negative[c]) for c in used)))
            if best_size is None or size < best_size:
                best, best_size = rows, size
    return best or []


def _learn(tests: np.ndarray, labels: np.ndarray, mass: np.ndarray, by_mass: bool, last: int | None = None) -> list[tuple[tuple[int, ...] | None, int]]:
    """One greedy list; `last` is a label kept for the last row ("any other item") while a row of another label can be found: the
    exceptions first, then the rule (an Essence step's "this step again" reads as the last row, not as five)."""
    left = np.ones(labels.size, dtype=bool)
    rows: list[tuple[tuple[int, ...] | None, int]] = []
    while left.any():
        open_labels = np.unique(labels[left])
        if open_labels.size == 1:
            rows.append((None, int(open_labels[0])))
            break
        found = None
        if last is not None and last in open_labels:
            found = _best_row(tests, labels, mass, left, by_mass, skip=last)
        if found is None:
            found = _best_row(tests, labels, mass, left, by_mass)
        if found is None:  # no row of `MOST_CONDITIONS` parts what is left: each item of the other places is said by its every fact (exact,
            # as H63's learner isolates a key by its full row: the columns hold "with" and "without" of each fact, so they name the item), the
            # heaviest place last; with no new search, which on R17 took minutes per row
            heaviest = max(open_labels.tolist(), key=lambda label: float(mass[left & (labels == label)].sum()))
            said: set[tuple[tuple[int, ...], int]] = set()
            for j in sorted(np.flatnonzero(left & (labels != heaviest)).tolist(), key=lambda i: -float(mass[i])):
                row = (_isolating(tests, labels, left, j), int(labels[j]))
                if row not in said:  # two items said by the same facts to the same place are one row (crafter on R13: 141 repeated rows)
                    said.add(row)
                    rows.append(row)
            rows.append((None, int(heaviest)))
            break
        conditions, label, covered = found
        rows.append((conditions, label))
        left &= ~covered
    return rows


def _isolating(tests: np.ndarray, labels: np.ndarray, left: np.ndarray, j: int) -> tuple[int, ...]:
    """Conditions that hold on item `j` and on no item of another label among `left`: each the one that rules out the most of what is still
    covered (greedy; the item's every condition rules out all, since the columns hold "with" and "without" of each fact)."""
    other = left & (labels != labels[j])
    chosen: list[int] = []
    while other.any():
        c = max((c for c in range(tests.shape[0]) if tests[c, j]), key=lambda c: int((other & ~tests[c]).sum()))
        if not (other & ~tests[c]).any():
            break  # nothing parts the rest (equal conditions): the caller's labels promise it never happens
        chosen.append(c)
        other &= tests[c]
    return tuple(sorted(chosen))


def _best_row(tests: np.ndarray, labels: np.ndarray, mass: np.ndarray, left: np.ndarray, by_mass: bool, skip: int | None = None):
    """The conjunction of at most `MOST_CONDITIONS` conditions that covers only items of one label among `left`, scoring the most covered."""
    useful = [c for c in range(tests.shape[0]) if (tests[c] & left).any() and (left & ~tests[c]).any()]
    best, best_score = None, None

    def consider(conditions: tuple[int, ...]) -> None:
        nonlocal best, best_score
        covered = left.copy()
        for c in conditions:
            covered &= tests[c]
        if not covered.any():
            return
        held = np.unique(labels[covered])
        if held.size != 1 or int(held[0]) == skip:
            return
        weight, size = float(mass[covered].sum()), int(covered.sum())
        score = ((weight, size) if by_mass else (size, weight), -len(conditions), [-c for c in conditions])
        if best_score is None or score > best_score:
            best, best_score = (conditions, int(held[0]), covered), score

    for c in useful:
        consider((c,))
    for i, a in enumerate(useful):
        for b in useful[i + 1 :]:
            consider((a, b))
    if MOST_CONDITIONS >= 3 and (best is None or len(best[0]) > 1):
        pool = sorted(useful, key=lambda c: -float(mass[left & tests[c]].sum()))[:TRIPLE_POOL]
        for i, a in enumerate(pool):
            for j in range(i + 1, len(pool)):
                ab = tests[a] & tests[pool[j]] & left
                if not ab.any():
                    continue
                for c in pool[j + 1 :]:
                    consider(tuple(sorted((a, pool[j], c))))
    return best


def staged_list(flat, tests: np.ndarray, labels: np.ndarray, mass: np.ndarray, stage: np.ndarray, negative: np.ndarray | None = None, pairs=()):
    """A long list said stage by stage (#1664): `stage[i]` (a row of numbers) is what a player sees first on item `i` (on the page, which
    wanted mods it holds at the asked tier: the stage of H63 and of the craft board), and each stage gets a list of its own (`decision_list`
    on its items only). A stage whose list still runs past `SHOWN_ROWS` rows is parted again by one more fact the player sees (`pairs`:
    conditions `(c, d)` where `d` holds exactly where `c` does not, as "with a fractured Life" and "without"), the one that leaves the
    shortest lists, at most `SPLIT_DEPTH` times. The stages part the items, so a stage's rows send each of its items to its label, as the
    flat list `flat` does, and a stage folded on the page hides no row another stage's items need. Returns the rows `(conditions, label,
    stage index)` and the stages `(key, share, rare, mask, split)`, the heaviest key first and a key's parts together, heaviest first (`mask` the items of the stage; `split` the conditions of
    `pairs` that part it from its siblings; `rare` past `STAGES_SHOWN` of the mass, and never one rare stage alone); None where the items
    are of one stage or the stages do not shorten what a player checks (`staged_check`) against `flat`'s rows."""
    keys = [tuple(int(v) for v in stage[i]) for i in range(labels.size)]
    groups: dict[tuple, list[int]] = {}
    for i, key in enumerate(keys):
        groups.setdefault(key, []).append(i)
    if len(groups) < 2:
        return None
    order = sorted(groups, key=lambda key: (-float(mass[groups[key]].sum()), key))
    total = float(mass.sum())
    rows: list[tuple[tuple[int, ...] | None, int, int]] = []
    stages: list[tuple] = []
    covered = 0.0
    for key in order:
        for split, at, own in _parts(np.array(groups[key], dtype=np.int64), tests, labels, mass, negative, pairs, SPLIT_DEPTH):
            mask = np.zeros(labels.size, dtype=bool)
            mask[at] = True
            share = float(mass[at].sum())
            stages.append((key, share, covered >= STAGES_SHOWN * total, mask, split))
            covered += share
            rows.extend((conditions, label, len(stages) - 1) for conditions, label in own)
    if sum(stage[2] for stage in stages) == 1:  # one rare stage alone is shown: a fold of one group saves nothing
        stages = [(key, share, False, mask, split) for key, share, _, mask, split in stages]
    if staged_check(stages, rows) >= len(flat):
        return None
    return rows, stages


def _own(at: np.ndarray, tests: np.ndarray, labels: np.ndarray, mass: np.ndarray, negative):
    """The first-match list of the items `at` alone, heavier rows first where exact."""
    if np.unique(labels[at]).size == 1:
        return [(None, int(labels[at][0]))]
    return heavy_first(decision_list(tests[:, at], labels[at], mass[at], negative), tests[:, at], labels[at], mass[at])


def _parts(at: np.ndarray, tests, labels, mass, negative, pairs, depth: int):
    """The items `at` of one stage as `(split, items, rows)` parts, heaviest first: the stage whole when its list has at most `SHOWN_ROWS`
    rows (or `depth` is spent), else parted by the pair of `pairs` that leaves the shortest longest list, when that is shorter."""
    own = _own(at, tests, labels, mass, negative)
    if len(own) <= SHOWN_ROWS or depth <= 0 or not len(pairs):
        return [((), at, own)]
    whole = float(mass[at].sum()) or 1.0
    candidates = []
    for c, d in pairs:
        on = tests[c, at]
        if on.all() or not on.any():
            continue
        candidates.append((min(float(mass[at[on]].sum()), float(mass[at[~on]].sum())) / whole, int(on.sum()), c, d))
    best, best_size = None, None
    for _, _, c, d in sorted(candidates, reverse=True)[:SPLIT_POOL]:  # the most even parts first: they part the most
        on = tests[c, at]
        sides = [(((c, True),), at[on]), (((d, True),), at[~on])]
        lists = [(split, side, _own(side, tests, labels, mass, negative)) for split, side in sides]
        size = (max(len(rows) for *_, rows in lists), sum(len(rows) for *_, rows in lists))
        if best_size is None or size < best_size:
            best, best_size = lists, size
    if best is None or best_size[0] >= len(own):
        return [((), at, own)]
    found = []
    for split, side, _ in sorted(best, key=lambda part: -float(mass[part[1]].sum())):
        found.extend(((*split, *more), part, rows) for more, part, rows in _parts(side, tests, labels, mass, negative, pairs, depth - 1))
    return found


def staged_check(stages, rows) -> int:
    """What a player checks at most on a staged list before he knows where his item goes: the usual stages' heads to find his own, the
    fold of the rarer ones, and the rows of the longest stage."""
    shown = sum(not stage[2] for stage in stages) + any(stage[2] for stage in stages)
    return shown + max(sum(1 for *_, at in rows if at == s) for s in range(len(stages)))


def _taken(rows, tests: np.ndarray) -> list[np.ndarray]:
    """Per row of a first-match list, the items it takes."""
    left = np.ones(tests.shape[1], dtype=bool)
    found = []
    for conditions, _ in rows:
        taken = left.copy()
        for c in conditions or ():
            taken &= tests[c]
        found.append(taken)
        left &= ~taken
    return found


def heavy_first(rows, tests: np.ndarray, labels: np.ndarray, mass: np.ndarray):
    """The rows of a first-match list reordered so a row that takes more uses comes before a lighter one above it, wherever the swap sends
    no item elsewhere (#1664: the usual case first): two neighbouring rows swap only when no item that reaches them holds both rows'
    conditions with another label than the upper row's. The last row ("any other item") stays last. Checked item by item after each swap."""
    rows = list(rows)
    moved = True
    while moved:
        moved = False
        taken = _taken(rows, tests)
        weights = [float(mass[t].sum()) for t in taken]
        for r in range(len(rows) - 2):  # the pair (r, r + 1), neither the last row
            upper, lower = rows[r], rows[r + 1]
            if weights[r + 1] <= weights[r] or lower[0] is None:
                continue
            both = taken[r].copy()
            for c in lower[0]:
                both &= tests[c]
            if upper[1] != lower[1] and both.any():
                continue
            trial = [*rows[:r], lower, upper, *rows[r + 2 :]]
            if any((labels[t] != label).any() for t, (_, label) in zip(_taken(trial, tests), trial)):
                continue
            rows = trial
            moved = True
            break
    return rows
