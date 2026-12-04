"""A lower bound per method (#2075): a rare state from which every action costs, by a lower bound, at least an upper figure `U` of
the plan's mean is not searched; it only starts again, which is a cheapest action there.

PoE1's envelope search (`crafting_system.planner._envelope`, `_missing_mods`) is the model, copied in idea and never imported
(ADR-0066): a small abstract problem whose value at each abstract state is a lower bound of the least expected cost to the goal of
every item it stands for, with one law per method (each offered action) that never promises more than the action gives.

**The game the bound is of.** Let `M = p + V*(s0)` be the mean of the cheapest plan over the offers of one search (`p` the start's
price). Every state but the start may start again (`search.Search.actions`), which costs `M` from there on. So `V*(s) = min(M, W(s))`
at such a state, `W(s)` the least `Q*(s, a)` over the actions `a` other than starting again. Let `G_U` be the game in which starting
again is replaced by a stop that costs `U` and ends the game; its values are `V_U >= V* - (U - M)` when `U >= M` (a stop is paid at
most once, with chance at most 1), and its `W_U(s) = min_a c(a) + E[V_U(s')]`, so `W(s) >= W_U(s) - (U - M)`. Hence: **when a lower
bound of `W_U(s)` is at least `U`, `W(s) >= M`**, and starting again (worth exactly `M`) is a cheapest action at `s`. The search then
builds no action there (`Search.actions` yields only "start again"): the plan's mean is unchanged and its solve is over the states
it built, a plan of the whole search (no limit reached), not "best found" in the sense of OR-13. `U` must be at least `M` of this
search's own offers: the entry passes the price bound's upper figure only to a search that holds every offer priced at most it
(`bound.py`: then the search's cheapest plan is the cheapest over every offer, whose mean is at most `U`).

**An action's cut** (`dear`). The same argument for one action: `Q*(s, a) >= Q_U(s, a) - (U - M)`, and its lower figure
`c(a) + L_a(phi(s), h)` bounds `Q_U(s, a)`; at or above `U`, the action costs at least starting again at `s`, so the search does not
build it there (a state that is not pruned keeps its other actions and "start again"): no state's value changes. On reference craft
1 with desecration (#2075's hand test on the whole search, `.claude/scratch/t2075/`) the state prune alone at the exact mean leaves
36,349 of 162,202 states to build; with the action cut 31,951 (85,849 at the first plan's figure, 4,367.93), and the search ends in
497 s at the whole search's mean, 1,200.54, where it stopped at 600 s with 1,434.40 before.

**The abstract state** (`Abstract`) of a rare item: which requirements its mods meet (a multiset: a requirement met by two mods is
there twice, as removing one leaves it met), how many of its mods meet none on each side ("junk", a desecrated one included), the
side and reveal floor of its unrevealed desecrated slot, and which of its slots is the desecrated one (a met requirement's or a junk
one of a side). Every other item is off the model (`of` gives None, its bound 0): a normal or magic item, a corrupted, mirrored or
sanctified one, one with a fractured mod, one holding the Mark of the Abyssal Lord, a mod meeting two requirements, or two
unrevealed slots. No action makes a rare item normal or magic again, so the model's states lead only to its own or to off ones.

**The theorem** (PoE1's `_missing_mods`, the stop added). Let `h` be bounded, `h = 0` at a goal and off the model, `h <= U`, and for
every item `s` of an abstract state `x` and every offered action `a` legal on it, `h(x) <= c(a) + E[h(phi(s'))]`. Then `h(phi(s)) <=
V_U(s)`: stop at the first goal, off-model item or stop, `tau`; `h(phi(s_t)) + costs paid` is a submartingale up to `tau`, and at
`tau` it is at most what the game paid (0 at a goal, 0 <= the rest off the model, `U` at a stop). The laws below give, for each
action `a` and abstract state `x`, a figure `L_a(x, h) <= E[h(phi(s'))]` for every item of `x` (`law`), and `h` is iterated from 0 as
`h <- min(U, min_a c(a) + L_a(h))`: each iterate is at most the next one (the map is monotone), so each satisfies the premise, and
the walk may use any of them. The figure a state is judged by is `min_a c(a) + L_a(x, h)` without the stop (`lower`), a lower bound of
`W_U(s)`.

**The laws.** Each is the action's exact rule on what the abstract state holds, with the one unknown, which mod a random add draws,
bounded above:

- an add (Exalted, Chaos after its removal) on the sides with room `S`, under the orb's floor `f`: it meets requirement `r` with
  chance at most `w_r(f) / T_min(S, f)`, `w_r` the weight of `r`'s mods in the floored pool of the base made rare, `T_min` the
  floored pool's weight on `S` less, on each side, the `k` largest weights a held mod can block there (`k` the mods held on that side;
  a mod blocks the mods sharing a group with it). Else it adds a junk mod to a side of `S`. The bound of `E[h]` over outcomes whose
  chances are bounded above (and sum to 1) is the least one: the outcomes in order of `h`, each given its most (`_least`);
- the Greater Exaltation omen's two adds: the second add's least figure from each outcome of the first, then the first's;
- a removal (Chaos, Annulment, with a side omen or not, a bone on a full side): uniform over the removable slots (every slot,
  none being fractured, and the unrevealed one), exact on the abstract state's counts;
- a bone: the slot goes where `desecration.free_side_even` and the omens say, exact; refused on an item with a desecrated mod or slot;
- a reveal: one shown option meets `r` with chance at most `w_r / T_min(side)` for an ordinary option (its pool cut by the slot's
  floor and by the held mods and the two other options) or `e_r / E_min(side)` for an exclusive one; over the three shown (six with
  Omen of Abyssal Echoes) at most that many times the larger, whatever the player keeps;
- Omen of Light: the desecrated slot removed, exact;
- an action the model does not know on a rare (the Fracturing Orb, a Perfect or Corrupted essence): its price, as if it reached the
  goal at once; one that never acts on a rare (Transmutation, Augmentation, Regal, Alchemy, a lower essence): no law.

**Where it is off** (`MethodBound.off`, the reason): a requirement whose mods are on both sides, a mod that meets two requirements, a
mod whose added tags change whether another mod rolls (`mod_weight.explicit_mods_add_tags`), a mod one of whose groups holds mods of
the other side, or a floor's tier ladder whose mods do not share their groups (the floored pool of an item would not be the floored
pool of the base less the blocked groups). Off, it prunes nothing.
"""

import math
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass

from crafting_system_poe2.actions import (
    AnnulDesecrated,
    Annulment,
    ApplyEssence,
    Alchemy,
    Augmentation,
    Chaos,
    Desecrate,
    Exalted,
    Regal,
    Reveal,
    Transmutation,
    bone_floor,
    floor_of,
    floored,
)
from crafting_system_poe2.actions import essence as essence_rules
from crafting_system_poe2.actions import magic as magic_rules
from crafting_system_poe2.actions import rare as rare_rules
from crafting_system_poe2.actions.desecration import ABYSS_MARK, DESECRATED_DOMAIN, OMEN_SIDES, OPTIONS, SIDE_CHANCE
from crafting_system_poe2.abstraction import State
from crafting_system_poe2.data import GameData
from crafting_system_poe2.items import Item, Rarity, Side, pool
from crafting_system_poe2.items.model import base_of
from crafting_system_poe2.targets import Goal

from .offers import Offer

ISSUE = "#2075"
SIDES = (Side.PREFIX, Side.SUFFIX)
ASK = 64  # the laws' build asks the run's limit once every this many abstract states
ROUNDS = 10_000  # the most sweeps of the value iteration; any sweep's figures are a lower bound
SETTLED = 1e-9  # ... it ends when no figure rose by more than this share of `U` in a sweep
ACTS_ON = {  # the actions whose rule reads the rarity first: the rarities they act on (a rare among them is checked)
    Transmutation: (magic_rules.TRANSMUTATION_FROM,),
    Augmentation: (magic_rules.AUGMENTATION_ON,),
    Regal: (rare_rules.REGAL_FROM,),
    Alchemy: tuple(rare_rules.ALCHEMY_FROM),
    ApplyEssence: (essence_rules.FROM,),
}


@dataclass(frozen=True, slots=True)
class Abstract:
    """A rare item as the bound sees it; see the module docstring."""

    met: tuple[int, ...]  # sorted requirement indices, one per mod that meets one
    junk: tuple[int, int]  # mods that meet none, prefixes and suffixes
    unrevealed: Side | None = None
    floor: int | None = None  # the unrevealed slot's reveal floor
    desecrated: tuple[str, int | Side] | None = None  # ("meet", r) or ("junk", side): the desecrated mod's slot


class MethodBound:
    """The lower bound per method of one search: built once from its goal, its start, its offers and an upper figure `upper` of
    its plan's mean; `prunes(state)` says whether a state needs no action but starting again (module docstring)."""

    def __init__(
        self, data: GameData, goal: Goal, start_item: Item, offers: tuple[Offer, ...], upper: float, late: Callable[[], bool] | None = None
    ) -> None:
        self.upper = upper
        self._late = late or (lambda: False)  # the run's limit reached (the walk's time share or memory): the bound stops its work
        self.off: str | None = None
        self.pruned = 0
        self._lower: dict[Abstract, float] = {}
        self._zero = 0.0
        if not math.isfinite(upper) or upper <= 0:
            self.off = "no finite upper figure of the plan's mean"
            return
        rare = Item.build(data, start_item.base_id, start_item.item_level, Rarity.RARE, implicits=start_item.implicits,
                          raised=start_item.raised)  # fmt: skip
        self.cap = {side: rare.free(data, side) for side in SIDES}
        self.reqs = len(goal.accepted)
        self.mark = ABYSS_MARK.value["group"]
        self.off = self._figures(data, goal, rare, offers)
        if self.off is not None:
            return
        self._states = self._all()
        self._index = {x: i for i, x in enumerate(self._states)}
        if not self._compile():
            self.off = "the run's limit came before the bound's laws were built"
            return
        self._solve()
        self._actions = {x: self._figures_of(i) for i, x in enumerate(self._states)}
        self._lower = {x: min(figures.values(), default=math.inf) if not self.goal_met(x) else 0.0 for x, figures in self._actions.items()}

    # --- what the laws read of the data
    def _figures(self, data: GameData, goal: Goal, rare: Item, offers: tuple[Offer, ...]) -> str | None:
        accepted = [frozenset(item.tiers) for item in goal.accepted]
        self.req_side: list[Side] = []
        for index, mods in enumerate(accepted):
            sides = {Side(data.mods[mod_id].generation_type) for mod_id in mods}
            if len(sides) != 1:
                return f"requirement {index} has mods on both sides"
            self.req_side.append(sides.pop())
        for mod_id in set().union(*accepted) if accepted else ():
            if sum(1 for mods in accepted if mod_id in mods) > 1:
                return f"{mod_id} meets two requirements"
        domain = base_of(data, rare.base_id).domain
        tags = rare.tags(data)
        candidates = [
            mod for mod in data.mods.values()
            if mod.generation_type in (Side.PREFIX.value, Side.SUFFIX.value) and mod.domain in (domain, DESECRATED_DOMAIN)
        ]  # fmt: skip
        rolling = [mod for mod in candidates if mod.required_level <= rare.item_level and data.weights.weight(mod.id, rare.base_id)]
        for mod in candidates:
            if mod.adds_tags:
                added = tags | frozenset(mod.adds_tags)
                touched = next((other.id for other in rolling if other.can_roll_on(tags) != other.can_roll_on(added)), None)
                if touched is not None:
                    return f"{mod.id} adds tags that change whether {touched} rolls"
        rolling_groups = {side.value: set() for side in SIDES}
        for mod in rolling:
            rolling_groups[mod.generation_type].update(mod.groups)
        for mod in candidates:  # a held mod blocks only its own side's draws (one holding the mark is off the model)
            other = rolling_groups[Side.SUFFIX.value if mod.generation_type == Side.PREFIX.value else Side.PREFIX.value]
            if self.mark not in mod.groups and other & set(mod.groups):
                return f"{mod.id} blocks a mod group of the other side"
        ladders: dict[tuple, set[frozenset[str]]] = defaultdict(set)
        for mod in rolling:
            ladders[(mod.type, mod.generation_type, mod.domain)].add(frozenset(mod.groups))
        split = next((key for key, groups in ladders.items() if len(groups) > 1), None)
        if split is not None:
            return f"the tier ladder {split[0]} holds mods of different groups"
        laws = []
        floors = {None}
        for offer in offers:
            action = offer.action
            if Rarity.RARE not in ACTS_ON.get(type(action), (Rarity.RARE,)):
                continue  # refused on every rare item
            if isinstance(action, Exalted):
                floors.add(floor_of("exalted_orb", action.tier))
            elif isinstance(action, Chaos):
                floors.add(floor_of("chaos_orb", action.tier))
            elif isinstance(action, Desecrate):
                floors.add(bone_floor(action.bone))
            laws.append(offer)
        self.offers = tuple(laws)
        self.bone_floors = sorted(
            {bone_floor(offer.action.bone) for offer in laws if isinstance(offer.action, Desecrate)}, key=lambda f: -1 if f is None else f
        )
        base = pool(data, rare)
        self.total: dict[tuple, int] = {}
        self.wanted: dict[tuple, int] = {}
        self.top: dict[tuple, list[int]] = {}
        groups_of = {mod.id: frozenset(mod.groups) for mod in candidates}
        for floor in floors:
            cut = floored(data, base, floor)
            for side in SIDES:
                entries = [(entry.mod_id, entry.weight) for entry in cut.entries if entry.side is side]
                self.total[floor, side] = sum(weight for _, weight in entries)
                for index, mods in enumerate(accepted):
                    self.wanted[floor, side, index] = sum(weight for mod_id, weight in entries if mod_id in mods)
                self.top[floor, side] = _tops(
                    [mod for mod in candidates if mod.generation_type == side.value], entries, groups_of
                )
        self.exclusive: dict[Side, tuple[int, list[int], list[int], int]] = {}
        for side in SIDES:
            entries = [
                (mod.id, data.weights.weight(mod.id, rare.base_id)) for mod in rolling
                if mod.domain == DESECRATED_DOMAIN and mod.generation_type == side.value and not mod.is_essence_only and mod.can_roll_on(tags)
            ]  # fmt: skip
            meets = [sum(weight for mod_id, weight in entries if mod_id in mods) for mods in accepted]
            marks = sum(weight for mod_id, weight in entries if self.mark in groups_of[mod_id])
            tops = _tops([mod for mod in candidates if mod.generation_type == side.value], entries, groups_of)
            self.exclusive[side] = (sum(weight for _, weight in entries), meets, tops, marks)
        return None

    # --- the abstract states
    def _all(self) -> list[Abstract]:
        found = []
        sizes = sum(self.cap.values())

        def combos(start: int, left: int, chosen: tuple[int, ...]):
            yield chosen
            if left:
                for r in range(start, self.reqs):
                    yield from combos(r, left - 1, (*chosen, r))

        for met in combos(0, sizes, ()):
            used = {side: sum(1 for r in met if self.req_side[r] is side) for side in SIDES}
            if any(used[side] > self.cap[side] for side in SIDES):
                continue
            for prefixes in range(self.cap[Side.PREFIX] - used[Side.PREFIX] + 1):
                for suffixes in range(self.cap[Side.SUFFIX] - used[Side.SUFFIX] + 1):
                    junk = (prefixes, suffixes)
                    marks = [None, *(("meet", r) for r in sorted(set(met))), *(("junk", s) for s, j in zip(SIDES, junk, strict=True) if j)]
                    for desecrated in marks:
                        found.append(Abstract(met, junk, None, None, desecrated))
                    for side in SIDES:
                        if used[side] + junk[SIDES.index(side)] < self.cap[side]:
                            found.extend(Abstract(met, junk, side, floor, None) for floor in self.bone_floors)
        return found

    def goal_met(self, x: Abstract) -> bool:
        return len(set(x.met)) == self.reqs

    def taken(self, x: Abstract, side: Side) -> int:
        return self.held_on(x, side) + (1 if x.unrevealed is side else 0)

    def held_on(self, x: Abstract, side: Side) -> int:
        return sum(1 for r in x.met if self.req_side[r] is side) + x.junk[SIDES.index(side)]

    def _node(self, x: Abstract):
        """The index of `x`'s figure; a goal's is the constant 0 (None)."""
        return None if self.goal_met(x) else self._index[x]

    def _with_met(self, x: Abstract, r: int, desecrated: bool = False) -> Abstract:
        return Abstract(tuple(sorted((*x.met, r))), x.junk, x.unrevealed, x.floor, ("meet", r) if desecrated else x.desecrated)

    def _with_junk(self, x: Abstract, side: Side, desecrated: bool = False) -> Abstract:
        junk = list(x.junk)
        junk[SIDES.index(side)] += 1
        return Abstract(x.met, (junk[0], junk[1]), x.unrevealed, x.floor, ("junk", side) if desecrated else x.desecrated)

    def _removals(self, x: Abstract, side: Side | None = None) -> list[tuple[float, Abstract]]:
        """A removal uniform over the removable slots (of `side`): each abstract state it leaves, with its chance."""
        found: list[tuple[int, Abstract]] = []
        for r in sorted(set(x.met)):
            if side is not None and self.req_side[r] is not side:
                continue
            count = x.met.count(r)
            left = list(x.met)
            left.remove(r)
            if x.desecrated == ("meet", r):
                found.append((1, Abstract(tuple(left), x.junk, x.unrevealed, x.floor, None)))
                if count > 1:
                    found.append((count - 1, Abstract(tuple(left), x.junk, x.unrevealed, x.floor, x.desecrated)))
            else:
                found.append((count, Abstract(tuple(left), x.junk, x.unrevealed, x.floor, x.desecrated)))
        for i, held_side in enumerate(SIDES):
            if (side is not None and held_side is not side) or not x.junk[i]:
                continue
            junk = list(x.junk)
            junk[i] -= 1
            fewer = (junk[0], junk[1])
            if x.desecrated == ("junk", held_side):
                found.append((1, Abstract(x.met, fewer, x.unrevealed, x.floor, None)))
                if x.junk[i] > 1:
                    found.append((x.junk[i] - 1, Abstract(x.met, fewer, x.unrevealed, x.floor, x.desecrated)))
            else:
                found.append((x.junk[i], Abstract(x.met, fewer, x.unrevealed, x.floor, x.desecrated)))
        if x.unrevealed is not None and (side is None or x.unrevealed is side):
            found.append((1, Abstract(x.met, x.junk, None, None, x.desecrated)))
        count = sum(weight for weight, _ in found)
        return [(weight / count, y) for weight, y in found]

    def _add(self, x: Abstract, floor, sides) -> tuple | None:
        """One random add on `sides` with room: a greedy node over its outcomes, or None when no side has room."""
        open_sides = [side for side in sides if self.taken(x, side) < self.cap[side]]
        if not open_sides:
            return None
        pool_left = sum(self.total[floor, side] - self.top[floor, side][min(self.held_on(x, side), len(self.top[floor, side]) - 1)]
                        for side in open_sides)  # fmt: skip
        outcomes = []
        for r in range(self.reqs):
            side = self.req_side[r]
            weight = self.wanted[floor, side, r]
            if side in open_sides and weight:
                outcomes.append((1.0 if pool_left <= 0 else min(1.0, weight / pool_left), self._node(self._with_met(x, r))))
        outcomes.extend((1.0, self._node(self._with_junk(x, side))) for side in open_sides)
        return ("least", outcomes)

    def _law(self, offer: Offer, x: Abstract):
        """`(price, node)` with `node` the lower figure of E[h] after the action, or None when it is refused on every item of `x`."""
        action, price = offer.action, offer.price
        if isinstance(action, Exalted):
            floor = floor_of("exalted_orb", action.tier)
            sides = SIDES if action.omen is None else (action.omen,)
            first = self._add(x, floor, sides)
            if first is None or not action.greater:
                return None if first is None else (price, first)
            if sum(max(self.cap[s] - self.taken(x, s), 0) for s in sides) < rare_rules.GREATER_ADDS:
                return None
            outcomes = []
            for chance, node in first[1]:
                if node is None:  # a goal after one add: the second leaves it one
                    outcomes.append((chance, None))
                    continue
                second = self._add(self._states[node], floor, sides)
                if second is not None:
                    outcomes.append((chance, second))
            return (price, ("least", outcomes)) if outcomes else None
        if isinstance(action, Chaos):
            removed = self._removals(x, action.omen)
            if not removed:
                return None
            floor = floor_of("chaos_orb", action.tier)
            parts = []
            for chance, y in removed:
                added = self._add(y, floor, SIDES)
                parts.append((chance, added if added is not None else self._node(y)))
            return price, ("sum", parts)
        if isinstance(action, Annulment):
            removed = self._removals(x, action.omen)
            return (price, ("sum", [(chance, self._node(y)) for chance, y in removed])) if removed else None
        if isinstance(action, AnnulDesecrated):
            if x.unrevealed is not None:
                return price, self._node(Abstract(x.met, x.junk, None, None, x.desecrated))
            if x.desecrated is None:
                return None
            kind, what = x.desecrated
            if kind == "meet":
                left = list(x.met)
                left.remove(what)
                return price, self._node(Abstract(tuple(left), x.junk, None, None, None))
            junk = list(x.junk)
            junk[SIDES.index(what)] -= 1
            return price, self._node(Abstract(x.met, (junk[0], junk[1]), None, None, None))
        if isinstance(action, Desecrate):
            return self._bone(action, price, x)
        if isinstance(action, Reveal):
            return self._reveal(action, price, x)
        return price, None  # an action the model does not know on a rare: as if it reached the goal at once

    def _bone(self, action: Desecrate, price: float, x: Abstract):
        if x.unrevealed is not None or x.desecrated is not None:
            return None
        floor = bone_floor(action.bone)
        omen = OMEN_SIDES.get(action.omen) if action.omen is not None else None

        def slot(y: Abstract, side: Side):
            return self._node(Abstract(y.met, y.junk, side, floor, None))

        if omen is not None:
            if self.taken(x, omen) < self.cap[omen]:
                return price, slot(x, omen)
            removed = self._removals(x, omen)
            return (price, ("sum", [(chance, slot(y, omen)) for chance, y in removed])) if removed else None
        free = [side for side in SIDES if self.taken(x, side) < self.cap[side]]
        if not free:
            parts = []
            for chance, y in self._removals(x):
                side = next(s for s in SIDES if self.taken(y, s) < self.cap[s])
                parts.append((chance, slot(y, side)))
            return (price, ("sum", parts)) if parts else None
        if len(free) == 1:
            return price, slot(x, free[0])
        return price, ("sum", [(float(SIDE_CHANCE[side]), slot(x, side)) for side in SIDES])

    def _reveal(self, action: Reveal, price: float, x: Abstract):
        if x.unrevealed is None:
            return None
        side, floor = x.unrevealed, x.floor
        base = Abstract(x.met, x.junk, None, None, None)
        blocked = self.held_on(x, side) + OPTIONS - 1  # the held mods and the two other options
        tops = self.top[floor, side]
        pool_left = self.total[floor, side] - tops[min(blocked, len(tops) - 1)]
        exclusive_total, exclusive_meets, exclusive_tops, marks = self.exclusive[side]
        exclusive_left = exclusive_total - exclusive_tops[min(blocked, len(exclusive_tops) - 1)]
        shown = OPTIONS * (2 if action.echoes else 1)

        def chance(weight: int, left: int) -> float:
            return 0.0 if not weight else (1.0 if left <= 0 else weight / left)

        outcomes = []
        for r in range(self.reqs):
            if self.req_side[r] is not side:
                continue
            one = max(chance(self.wanted[floor, side, r], pool_left), chance(exclusive_meets[r], exclusive_left))
            if one:
                outcomes.append((min(1.0, shown * one), self._node(self._with_met(base, r, desecrated=True))))
        if marks:  # an option holding the Mark of the Abyssal Lord: off the model, figure 0
            outcomes.append((min(1.0, shown * chance(marks, exclusive_left)), None))
        outcomes.append((1.0, self._node(self._with_junk(base, side, desecrated=True))))
        return price, ("least", outcomes)

    # --- the figures
    def _compile(self) -> bool:
        """Each abstract state's laws; False when the run's limit came first."""
        self._laws: list[list[tuple[float, object]]] = []
        self._law_actions: list[list[object]] = []  # the action of each law
        for i, x in enumerate(self._states):
            if i % ASK == 0 and self._late():
                return False
            laws, actions = [], []
            if not self.goal_met(x):
                for offer in self.offers:
                    found = self._law(offer, x)
                    if found is not None:
                        laws.append(found)
                        actions.append(offer.action)
            self._laws.append(laws)
            self._law_actions.append(actions)
        return True

    def _value(self, node, h: list[float]) -> float:
        if node is None:
            return 0.0
        if isinstance(node, int):
            return h[node]
        if isinstance(node, float):
            return node
        kind, parts = node
        if kind == "sum":
            return sum(chance * self._value(part, h) for chance, part in parts)
        return _least([(chance, self._value(part, h)) for chance, part in parts])

    def _solve(self) -> None:
        h = [0.0] * len(self._states)
        for _ in range(ROUNDS):
            if self._late():  # every sweep's figures are a lower bound: stop with them (OR-39, OR-40)
                break
            rose = 0.0
            for i, laws in enumerate(self._laws):
                if not laws and self.goal_met(self._states[i]):
                    continue
                best = self.upper
                for price, node in laws:
                    figure = price + self._value(node, h)
                    if figure < best:
                        best = figure
                if best > h[i]:
                    rose = max(rose, best - h[i])
                    h[i] = best
            if rose <= SETTLED * self.upper:
                break
        self._h = h

    def _figures_of(self, i: int) -> dict[object, float]:
        """Each action's lower figure at abstract state `i` (its price and the least E[h] after it), by action; the actions refused
        on every item of the state are not in it."""
        return {
            action: price + self._value(node, self._h)
            for action, (price, node) in zip(self._law_actions[i], self._laws[i], strict=True)
        }

    def figure(self, x: Abstract) -> float:
        """The lower bound of `x` with the stop at `upper` (`h`), for a test or a line of the plan."""
        return 0.0 if self.goal_met(x) else self._h[self._index[x]]

    # --- a state of the search
    def of(self, state: State) -> Abstract | None:
        """The abstract state of a search's state, or None when it is off the model (module docstring)."""
        if state.rarity is not Rarity.RARE or state.corrupted or state.sanctified or state.mirrored or len(state.unrevealed) > 1:
            return None
        met: list[int] = []
        junk = [0, 0]
        desecrated = None
        if sum(slot.desecrated for slot in state.slots) + sum(held.desecrated for held in state.junk) > 1:
            return None  # two desecrated mods (a bought start): the model holds one
        for slot in state.slots:
            if slot.fractured or self.mark in slot.groups or len(slot.meets) > 1:
                return None
            if slot.meets:
                met.append(slot.meets[0])
                if slot.desecrated:
                    desecrated = ("meet", slot.meets[0])
            else:
                junk[SIDES.index(slot.side)] += 1
                if slot.desecrated:
                    desecrated = ("junk", slot.side)
        for held in state.junk:
            if held.fractured:
                return None
            junk[SIDES.index(held.side)] += 1
            if held.desecrated:
                desecrated = ("junk", held.side)
        side = state.unrevealed[0] if state.unrevealed else None
        x = Abstract(tuple(sorted(met)), (junk[0], junk[1]), side, state.unrevealed_floor if side else None, desecrated)
        return x if x in self._lower else None

    def lower(self, state: State) -> float:
        """The lower bound of the least cost, over the actions other than starting again, from `state` in the game that stops at
        `upper` (0 off the model)."""
        if self.off is not None:
            return 0.0
        x = self.of(state)
        return 0.0 if x is None else self._lower[x]

    def dear(self, state: State) -> frozenset[object]:
        """The actions whose lower figure at `state` is at least `upper`: each costs at least starting again there, so leaving it out
        changes no state's value (the state keeps "start again"); empty off the model. Not for the start, which cannot start again."""
        if self.off is not None:
            return frozenset()
        x = self.of(state)
        if x is None:
            return frozenset()
        return frozenset(action for action, figure in self._actions[x].items() if figure >= self.upper)

    def prunes(self, state: State) -> bool:
        """Whether starting again is a cheapest action at `state` by the bound: its lower figure is at least `upper`."""
        if self.lower(state) >= self.upper:
            self.pruned += 1
            return True
        return False


def _least(outcomes: list[tuple[float, float]]) -> float:
    """The least expectation over outcomes whose chances are bounded above (`(most chance, figure)`) and sum to 1: the outcomes in
    order of their figure, each given its most chance until the chances reach 1."""
    total = 0.0
    left = 1.0
    for chance, figure in sorted(outcomes, key=lambda outcome: outcome[1]):
        take = min(chance, left)
        total += take * figure
        left -= take
        if left <= 0.0:
            break
    return total


def _tops(holders, entries: list[tuple[str, int]], groups_of: dict[str, frozenset[str]]) -> list[int]:
    """`tops[k]`: the most weight of `entries` that `k` held mods of `holders` can block (each the entries sharing a group with it)."""
    blocks = sorted(
        (sum(weight for mod_id, weight in entries if groups_of.get(mod_id, frozenset()) & frozenset(holder.groups)) for holder in holders),
        reverse=True,
    )
    tops = [0]
    for block in blocks:
        tops.append(tops[-1] + block)
    return tops
