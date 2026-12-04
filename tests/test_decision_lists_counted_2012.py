"""Decision lists counted at once (#2012): R17's hinted page stood over an hour in the lists of where a step's items go next, because the
learner tried each single, pair and triple of up to 91 conditions as a mask and an `np.unique` of its labels, row after row. The learner now
counts every candidate per label with products of the condition columns and weighs only the few that may score best exactly, so the lists
must be the very lists the one-by-one search gave (`one_by_one` below is that search, as it was), and a list of R17's size is made in
bounded time.
"""

import numpy as np
import pytest

from crafting_system.cli import _route_decide
from crafting_system.cli._route_decide import MOST_CONDITIONS, TRIPLE_POOL, decision_list, staged_list


def one_by_one(tests, labels, mass, left, by_mass, skip=None, memo=None):
    """The search before #2012: each candidate a mask and an `np.unique`, the best score kept."""
    useful = [c for c in range(tests.shape[0]) if (tests[c] & left).any() and (left & ~tests[c]).any()]
    best, best_score = None, None

    def consider(conditions):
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
                for c in pool[j + 1 :]:
                    consider(tuple(sorted((a, pool[j], c))))
    return best


def isolating_one_by_one(tests, labels, left, memo):
    """The item said by its facts before #2012: per held condition, the still covered items it rules out, as masks."""

    def said(j):
        other = left & (labels != labels[j])
        chosen = []
        while other.any():
            c = max((c for c in range(tests.shape[0]) if tests[c, j]), key=lambda c: int((other & ~tests[c]).sum()))
            if not (other & ~tests[c]).any():
                break
            chosen.append(c)
            other &= tests[c]
        return tuple(sorted(chosen))

    return said


def own_one_by_one(at, tests, labels, mass, negative, views=None):
    """A part's list before #2012: `decision_list` on the part's items, sorted into views again."""
    if np.unique(labels[at]).size == 1:
        return [(None, int(labels[at][0]))]
    return _route_decide.heavy_first(decision_list(tests[:, at], labels[at], mass[at], negative), tests[:, at], labels[at], mass[at])


def table(seed: int, facts: int, items: int, places: int, tied: bool):
    """Items told by `facts` facts (a column "with" and one "without" each), each pattern sent to one place by a hidden rule of two or
    three facts with some noise; `tied` masses are small whole numbers, so many candidates weigh the same and the tie-break decides."""
    rng = np.random.default_rng(seed)
    bits = rng.random((facts, items)) < rng.uniform(0.2, 0.8, size=(facts, 1))
    tests = np.concatenate((bits, ~bits))
    views, at = np.unique(tests.T, axis=0, return_inverse=True)
    rule = (views[:, 0].astype(int) + 2 * views[:, 1] + 3 * (views[:, 2] & views[:, 3])) % places
    noise = rng.random(len(views)) < 0.15
    rule[noise] = rng.integers(0, places, size=int(noise.sum()))
    labels = rule[at.reshape(-1)]
    mass = rng.integers(1, 4, size=items).astype(float) if tied else rng.random(items)
    return tests, labels, mass


def lists(tests, labels, mass, stage, negative):
    flat = decision_list(tests, labels, mass, negative)
    staged = staged_list(flat, tests, labels, mass, stage, negative, pairs=[(c, c + tests.shape[0] // 2) for c in range(3, 6)])
    if staged is not None:
        rows, stages = staged
        staged = (rows, [(key, share, rare, mask.tobytes(), split) for key, share, rare, mask, split in stages])
    return flat, staged


@pytest.mark.parametrize("seed", range(12))
def test_the_counted_search_gives_the_lists_of_the_one_by_one_search(monkeypatch, seed):
    tied = seed % 2 == 0
    tests, labels, mass = table(seed, facts=6 + seed % 4, items=300 + 40 * seed, places=3 + seed % 4, tied=tied)
    negative = np.arange(tests.shape[0]) >= tests.shape[0] // 2
    stage = tests[:2].T.astype(np.int64)

    counted = lists(tests, labels, mass, stage, negative)
    monkeypatch.setattr(_route_decide, "_best_row", one_by_one)
    monkeypatch.setattr(_route_decide, "_Isolating", isolating_one_by_one)
    monkeypatch.setattr(_route_decide, "_own", own_one_by_one)
    before = lists(tests, labels, mass, stage, negative)

    assert counted == before


def test_a_list_of_many_patterns_and_conditions_weighs_few_candidates_one_by_one(monkeypatch):
    """A step of the size R17's Exalted step gave the probe of #2012: 14,787 patterns of 845,767 items, 91 conditions. Here 15,000
    patterns of 100,000 items, 90 conditions (45 facts with and without), sent by three facts with a few patterns sent elsewhere, so no short
    row parts what is left and each other item is said by its facts. The one-by-one search weighed 4,005 pairs and up to 2,024 triples
    one by one for each row it looked for (168 s on the server); the counted one weighs only the few within reach of the best (3 s). No test
    reads a clock (ADR-0014): the work is counted instead, and the times are the PR's."""
    rng = np.random.default_rng(7)
    base = rng.random((45, 15000)) < rng.uniform(0.2, 0.8, size=(45, 1))
    rule = base[0].astype(int) + 2 * base[1] + 4 * base[2]
    noise = rng.random(15000) < 0.0005
    rule[noise] = rng.integers(0, 18, size=int(noise.sum()))
    pick = rng.integers(0, 15000, size=100000)
    tests = np.concatenate((base[:, pick], ~base[:, pick]))
    labels, mass = rule[pick], rng.random(100000)
    assert np.unique(tests.T, axis=0).shape[0] > 14000
    searches, weighed = [], []
    finalists, best_row = _route_decide._finalists, _route_decide._best_row

    def counted_finalists(*args):
        found = finalists(*args)
        weighed.append(len(found))
        return found

    def counted_best_row(*args, **kwargs):
        searches.append(1)
        return best_row(*args, **kwargs)

    monkeypatch.setattr(_route_decide, "_finalists", counted_finalists)
    monkeypatch.setattr(_route_decide, "_best_row", counted_best_row)

    rows = decision_list(tests, labels, mass)

    assert rows[-1][0] is None
    sample = rng.choice(labels.size, size=2000, replace=False)
    first = [next(label for conditions, label in rows if conditions is None or tests[list(conditions), i].all()) for i in sample]
    assert (np.array(first) == labels[sample]).all()
    assert searches and sum(weighed) <= 10 * len(searches), f"{sum(weighed)} candidates weighed one by one in {len(searches)} searches"
