"""An imprint and the imprint made over the one an item holds, as one step of the route page (#2119, OR-18).

The planner holds two actions for one beast where an item keeps one imprint at most (ADR-0060): the imprint of an item that holds none,
and the imprint that takes the place of the one it holds ("..., replacing imprint 1"). A player does one thing in both cases: he takes the
item to the beast's recipe, and the new imprint is the one he keeps. Drawn as the planner holds them, R17's page had step 8 "Imprint with
the Fenumal Plagued Arachnid" and step 14 "... again (a new imprint; this route only ever restores the newest one)", the same beast, the
same price and the same next step, told apart only by an imprint the item holds, which the player cannot see on it.

`joined_imprints` makes the chain the page draws: the states of the two actions are one step, under the key of the imprint made with no
imprint held (the first of them the page meets otherwise). Nothing else changes: each state keeps its own kernel and price, so the
chances, the uses and the cost are the plan's. Two imprints are joined only when they are one purchase (the same goods: the beast), at
one price, and the item holds one imprint at most; several imprints held keep their numbers, which tell them apart.
"""

from __future__ import annotations

from collections.abc import Callable, Hashable

import numpy as np

from ._route_flow import Chain


def joined_imprints(chain: Chain, offer_of: Callable[[Hashable], object | None]) -> Chain:
    """`chain` with each imprint step and its replacing twin one step (see the module); `chain` itself where there is none to join.
    `offer_of(label)` is the priced offer of an action label (None for a label of no offer, as the restart's). Kept on `chain`, so the views
    of one chain (the page's, the text report's, the guide's cost rows) read one joined chain and its one solve of the steps."""
    cached = chain.__dict__.get("_joined_imprints")
    if cached is None:
        cached = _joined(chain, offer_of)
        object.__setattr__(chain, "_joined_imprints", cached)
    return cached


def _joined(chain: Chain, offer_of: Callable[[Hashable], object | None]) -> Chain:
    groups: dict[tuple, list[int]] = {}  # (the purchase, its price) -> the keys of the steps that make it
    replacing: dict[int, bool] = {}
    for k, key in enumerate(chain.keys):
        if not (isinstance(key, tuple) and len(key) == 2 and key[0] == "action"):
            continue
        priced = offer_of(key[1])
        if priced is None:
            continue
        move = priced.offer.action.imprint_move()
        if move is None or move.restore or move.held != 1:
            continue
        # one purchase: the same goods (the beast and its rare beasts) at the same price, whatever slot the planner's label names
        groups.setdefault((tuple(sorted(priced.offer.resources.items())), float(priced.cost)), []).append(k)
        replacing[k] = move.index is not None
    used = set(np.unique(chain.key).tolist()) if chain.m else set()
    remap = np.arange(len(chain.keys), dtype=np.int64)
    for keys in groups.values():
        keys = [k for k in keys if k in used]
        if len(keys) < 2:
            continue
        plain = [k for k in keys if not replacing[k]]
        if not plain:  # every one replaces another imprint: the one held may be told apart by its number, nothing to join
            continue
        for k in keys:
            remap[k] = plain[0]
    if np.array_equal(remap, np.arange(len(chain.keys))):
        return chain
    key = remap[chain.key]
    first = {}  # the first state of each joined key: the step's action is the imprint made with no imprint held, whichever state comes first
    for k in {int(remap[j]) for j in range(len(remap)) if remap[j] != j}:  # the joined keys only: one pass over the states each
        at = np.flatnonzero(chain.key == k)
        if at.size:
            first[k] = int(at[0])
    action_of = chain.action_of

    def joined_action_of(i: int):
        k = int(key[i])
        return action_of(first[k]) if int(chain.key[i]) != k and k in first else action_of(i)

    joined = Chain(chain.states, chain.goals, key, chain.keys, chain.cost, chain.kernel, chain.kernels, joined_action_of)
    for name in ("_solved", "_met", "_edges"):  # what depends on the states and kernels alone is the chain's own (no second solve)
        if name in chain.__dict__:
            object.__setattr__(joined, name, chain.__dict__[name])
    return joined
