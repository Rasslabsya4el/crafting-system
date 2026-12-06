"""The search that finds a short recipe for a finished plan (#1816 PR 2, #1967): the draft `short_recipe` prices, found by one general rule.

The rule, in words (nothing in it names a craft or is sized to one):

1. **Seed.** One step per action the plan uses; every outcome goes to the step of the action the plan takes on it (the plan's own
   routing, by item, not yet by sign). Solved exactly on its own reach, this recipe costs about the plan (+0.01% on the largest plan tried) and gives the
   value of every pair (step, item) it meets.
2. **Choose each step's lines.** For a step, every item its action makes is weighed by how often it is made (the solve's flow) and by
   what sending it to each candidate step costs from there: the recipe's own value of that pair where the walk has it, else the plan's
   one-step value (the action's price and the plan's values of its outcomes) plus that step's mean excess of recipe over plan. The
   candidate steps are the ones the plan sends the step's items to, the step itself ("again") and "start over". A list of at most
   `catches` catches of at most `signs` signs each, which never overlap on an item the action makes, and an otherwise line, is chosen
   to make the weighed sum least: catches are added one at a time where they save most, then each is replaced by a better one while one
   is found. The reading rules are held while choosing, not repaired after: a line that sends an item to a step whose action the game
   refuses on it (a refusal chain, #1967) is legal but pays `chain_price` per item, so a line that needs no chain wins a near tie (a
   hard ban left R10 at one sign with no recipe at all: a catch that tells the refused items apart did not fit); a step that keeps items ("again") keeps every item that looks like one entering it
   (rule 7); the otherwise line is said by signs (the negations of the catches, rule 3).
3. **Keep only what the exact price confirms.** The new lists of every step are tried together, then one step at a time (the step of
   most flow first); a draft is kept only when `short_recipe` accepts it (every rule of #1816) and its exact mean is lower. Rounds go
   on from the kept draft until none is cheaper or the budget ends; the best accepted draft is held all along (anytime).

The budget is a setting of the machine (OR-39, OR-40): `seconds` of search and `reach_cap` pairs a walk may meet. A search that holds
no accepted draft, or only one dearer than `max_over` over the plan, answers `NoShortRecipe` with the reason and, where it has one,
the cheapest figure it priced; the page then shows the full plan (OR-59's label stays the plan's).

A world searched needs, beside `RecipeWorld`, the plan's own action on an item (`plan_action`, None on a goal or an item the plan does
not meet) and its value there (`plan_value`, None where unknown). Pure: no file, no print; it reads the clock for its budget only.
"""

from __future__ import annotations

import math
import time
from collections import defaultdict
from dataclasses import dataclass, field, replace
import numpy as np

from ._recipe import (
    AGAIN,
    CATCHES,
    MEMORY_RULE,
    RecipeTooLarge,
    TIME_RULE,
    MAX_OVER,
    REACH_CAP,
    SIGNS,
    START_OVER,
    DraftLine,
    DraftStep,
    NoShortRecipe,
    RecipeDraft,
    RecipeRefused,
    ShortRecipe,
    Sign,
    DONE_LINE,
    OTHERWISE_LINE,
    RESTART_LINE,
    _Node,
    _solve,
    _route,
    _Walk,
    start_over_cost,
    _walk,
    candidate_signs,
    MemoryPace,
    memory_full,
    too_large,
    known_after,
    short_recipe,
)

SECONDS = 900.0  # the search's time budget (a setting of the caller, OR-39); checked between two prices: one exact price (walk and solve) is
# not cut, so a run on a very large plan can pass it by one price
ROUNDS = 8  # rounds of choosing every step's lines again (each ends early when no draft is cheaper)
ALTERNATIVES = 6  # the steps of most flow whose list is also tried with every other otherwise line, each priced exactly
LOOK_STATES = 64  # items weighed per look of a step (the most frequent; their weight scaled to the look's): a cost guard, not a rule
STEP_ASKS = 200_000  # at most this many (item, destination) values weighed for one step's choice (fewer items a look on a step of many looks)
CHAIN_PRICE = 0.005  # what an item sent into a refusal adds to a line's weighed cost, as a share of the plan's mean: a tie-break for readability, not a price
RESTART_ACTION = "restart"  # the plan's own "buy the start item again" (`_offers.RESTART`)
_INF = 1e300
_UNKNOWN = object()  # an action the world says only by building a new kernel (`PlanWorld.peek`)


@dataclass(frozen=True)
class SearchNote:
    """What the search did, in words, with its figures: shown beside the answer and logged (#1967: a failed search says why)."""

    lines: tuple[str, ...] = ()
    seconds: float = 0.0
    solves: int = 0
    best: float | None = None  # the cheapest recipe it priced that keeps every rule (start item and finish included), None for none
    draft: RecipeDraft | None = None  # that recipe's routing (`RecipeDraft.to_dict` writes it as a recipe file)


# ------------------------------------------------------------------------------------------------------------------------------ seed walk
def _seed_walk(world, start_step_of, cap: int) -> tuple[_Walk, dict[int, str]]:
    """The plan's own routing by item: one step per action the plan uses, each outcome sent to the step of the plan's action on it."""
    w = _Walk([], {}, [], [], [], {})
    actions: dict[int, str] = {}
    step_of: dict[str, int] = {}
    node_index: dict = {}
    keep: dict = {}

    def step_for(state):
        if world.is_goal(state):
            return None
        a = world.plan_action(state)
        if a is None or a == RESTART_ACTION:
            return START_OVER
        if a not in step_of:
            step_of[a] = len(step_of)
            actions[step_of[a]] = a
        return step_of[a]

    one_look: dict = {}

    def pair(j, s) -> int:
        if j == START_OVER:
            j = ("restart",)
        key = (j, s)
        i = w.index.get(key)
        if i is None:
            if len(w.pairs) >= cap:
                raise RecipeRefused("reach too large", f"the plan's own routing meets over {cap:,} pairs of a step and an item (a setting of the machine)")
            i = w.index[key] = len(w.pairs)
            w.pairs.append(key)
            if s not in w.looks:
                lk = world.look(s)
                w.looks[s] = one_look.setdefault(lk, lk)
        return i

    first = step_for(world.start)
    if not isinstance(first, int):
        raise RecipeRefused("no plan at the start", "the plan takes no action on the start item")
    start_step_of.append(first)
    pair(first, world.start)
    q = 0
    while q < len(w.pairs):
        j, s = w.pairs[q]
        q += 1
        if j == ("restart",):
            k = node_index.get(("restart",))
            if k is None:
                k = node_index[("restart",)] = len(w.nodes)
                w.nodes.append(_Node(j, "restart", [pair(first, world.start)], [1.0], [RESTART_LINE]))
            paid = start_over_cost(world, s)
            if paid is None:  # the plan's own routing (its restart, or a state its policy does not hold) starts over an item it cannot
                raise RecipeRefused("no start over", "the plan's own routing starts over an item that cannot be started over (the plan has no "
                                    "restart there, or its policy does not hold that item)")
            w.node_of.append(k); w.cost.append(paid)
            continue
        got = world.use(s, actions[j])
        if got is None:
            raise RecipeRefused("plan refused", f"the game refuses the plan's own action '{actions[j]}' on an item the plan sends to it")
        cost, outs = got
        keep[id(outs)] = outs
        nkey = (j, id(outs))
        k = node_index.get(nkey)
        if k is None:
            tot = sum(p for _, p in outs if p > 0)
            ds, ps, cs = [], [], []
            for t, p in outs:
                if p <= 0:
                    continue
                ps.append(float(p / tot))
                to = step_for(t)
                if to is None:
                    ds.append(-1); cs.append(DONE_LINE)
                else:
                    ds.append(pair(to, t)); cs.append(OTHERWISE_LINE)
            k = node_index[nkey] = len(w.nodes)
            w.nodes.append(_Node(j, "use", ds, ps, cs))
        w.node_of.append(k); w.cost.append(float(cost))
    return w, actions


# ------------------------------------------------------------------------------------------------------------------------------- values
@dataclass
class _Values:
    """The values the choice reads: the solved walk, its routing, and per step the mean excess of recipe over plan."""

    w: _Walk
    V: np.ndarray
    Z: np.ndarray
    route: object  # (step, state) -> target the current recipe sends an outcome of that step to (a step id, START_OVER, None = done)
    excess: dict
    restart_value: float


def _values(world, w: _Walk, solved, route) -> _Values:
    num = defaultdict(float)
    den = defaultdict(float)
    N = solved.N
    for i, (j, s) in enumerate(w.pairs):
        if not isinstance(j, int):
            continue
        vp = _plan_value(world, s)
        if vp is None:
            continue
        n = float(N[i]) + 1e-12
        num[j] += n * (float(solved.V[i]) - vp)
        den[j] += n
    excess = {j: num[j] / den[j] for j in den}
    rv = float(world.restart_price) + float(solved.V[0])
    if not math.isfinite(rv):  # no start over (#2154): never a line's choice
        rv = _INF
    return _Values(w, solved.V, solved.Z, route, excess, rv)


def _plan_value(world, s) -> float | None:
    if world.is_goal(s):
        return 0.0
    v = world.plan_value(s)
    return None if v is None or not math.isfinite(v) else float(v)


class _Q:
    """Q(t, d): the cost from an outcome `t` sent to step `d` (module text, point 2), cached by law."""

    def __init__(self, world, vals: _Values, actions: dict[int, str]) -> None:
        self.world, self.vals, self.actions = world, vals, actions
        self._law: dict = {}
        self._use: dict = {}
        self.calls = 0

    def use(self, t, d):
        """d's action on t: (cost, outcomes), None where the game refuses it, `_UNKNOWN` where the world says it only by building a new
        kernel (`peek`): such an item is sent nowhere it is unknown."""
        k = (t, d)
        if k not in self._use:
            self.calls += 1
            peek = getattr(self.world, "peek", None)
            got = peek(t, self.actions[d]) if peek is not None else self.world.use(t, self.actions[d])
            self._use[k] = _UNKNOWN if isinstance(got, str) else got
        return self._use[k]

    def known(self, d, t) -> float | None:
        key = (("restart",) if d == START_OVER else d, t)
        i = self.vals.w.index.get(key)
        return None if i is None else float(self.vals.V[i])

    def h(self, d, o) -> float:
        """The value of an outcome `o` of step d's action, routed as the current recipe routes it."""
        if self.world.is_goal(o):
            return 0.0
        to = self.vals.route(d, o)
        if to is None:
            return 0.0
        if to == START_OVER:
            return self.vals.restart_value if start_over_cost(self.world, o) is not None else _INF
        v = self.known(to, o)
        if v is not None:
            return v
        vp = _plan_value(self.world, o)
        ex = self.vals.excess.get(to, 0.0)
        return (vp + ex) if vp is not None else self._mean_at(to)

    def _mean_at(self, d) -> float:
        if not hasattr(self, "_means"):
            acc = defaultdict(list)
            for i, (j, _) in enumerate(self.vals.w.pairs):
                if isinstance(j, int):
                    acc[j].append(float(self.vals.V[i]))
            self._means = {j: float(np.mean(v)) for j, v in acc.items()}
        return self._means.get(d, self.vals.restart_value)

    def guess(self, t, d) -> float:
        """Q(t, d) where the world cannot say d's action on t without a new kernel: the plan's value of t plus d's mean excess."""
        vp = _plan_value(self.world, t)
        return (vp + self.vals.excess.get(d, 0.0)) if vp is not None else self._mean_at(d)

    def q(self, t, d) -> float:
        if d == START_OVER:  # where the item cannot be started over (#2154), never
            return self.vals.restart_value if start_over_cost(self.world, t) is not None else _INF
        got = self.use(t, d)
        if got is _UNKNOWN:
            return _INF
        if got is None:
            return _INF  # the game refuses d's action on t: its refused line prices it (`_step_view`)
        v = self.known(d, t)
        if v is not None:
            return v
        cost, outs = got
        key = (d, id(outs))
        e = self._law.get(key)
        if e is None:
            tot = sum(p for _, p in outs if p > 0)
            e = sum(float(p / tot) * self.h(d, o) for o, p in outs if p > 0)
            self._law[key] = e
            self._law[(key, "keep")] = outs
        return float(cost) + e


# ------------------------------------------------------------------------------------------------------------------------------ chooser
@dataclass
class _StepView:
    """One step as the chooser sees it: the distinct looks of the items its action makes (goal items left out), their flow, the cost of
    each look sent to each candidate destination, and which looks also enter the step from elsewhere (rule 7)."""

    step: int
    looks: list
    flow: np.ndarray
    dests: list
    cost: np.ndarray  # looks x dests, flow-weighted
    entering: np.ndarray  # bool per look

    @property
    def capped(self) -> np.ndarray:
        got = self.__dict__.get("_capped")
        if got is None:
            got = self.__dict__["_capped"] = _capped(self)
        return got


@dataclass
class _Gathered:
    """A step's items before the refused lines are known: per look its flow; per look and destination the weighed cost of the items
    the destination takes, and the items it refuses (flow, item), scaled to the look's flow."""

    step: int
    looks: list
    flow: np.ndarray
    dests: list
    taken: np.ndarray  # looks x dests
    refused: list  # [look][dest] -> list of (flow, item)


def _gather(j: int, vals: _Values, Q: _Q, flow_of: dict, dests: list, deadline: float) -> _Gathered | None:
    w = vals.w
    if not flow_of:
        return None
    by_look: dict = defaultdict(list)
    for t, f in flow_of.items():
        by_look[w.looks[t]].append((f, t))
    looks = sorted(by_look, key=lambda lk: -sum(f for f, _ in by_look[lk]))
    flow = np.array([sum(f for f, _ in by_look[lk]) for lk in looks])
    taken = np.zeros((len(looks), len(dests)))
    refused: list = []
    per_look = max(1, min(LOOK_STATES, STEP_ASKS // max(1, len(looks) * len(dests))))
    pace = MemoryPace()  # inside a look its kernel asks build kernels: the net is asked by count and by time there too (#2274)
    for a, lk in enumerate(looks):
        items = sorted(by_look[lk], key=lambda x: -x[0])
        top = items[:per_look]
        fs = sum(f for f, _ in top)
        scale = flow[a] / fs if fs > 0 else 0.0
        row = []
        for d_i, d in enumerate(dests):
            ref = []
            acc = 0.0
            known = 0.0  # the flow of the sampled items whose fate at d is known (`_UNKNOWN`: only a new kernel could say)
            unknown = []
            for f, t in top:
                if d != START_OVER and pace.due() and memory_full():
                    from .. import parallel

                    raise too_large(parallel.active_memory_net())
                got = None if d == START_OVER else Q.use(t, d)
                if d != START_OVER and got is None:
                    ref.append((scale * f, t))
                    known += f
                elif got is _UNKNOWN:
                    unknown.append((f, t))
                else:
                    acc += scale * f * Q.q(t, d)
                    known += f
            if unknown:  # weighed like the known items of the look, or, where none is known, at the plan's value plus d's excess
                if known > 0:
                    acc *= fs / known
                    ref = [(x * fs / known, t) for x, t in ref]
                else:
                    acc = sum(scale * f * Q.guess(t, d) for f, t in unknown)
            taken[a, d_i] = acc
            row.append(ref)
        refused.append(row)
        if time.monotonic() > deadline:
            return None
        if memory_full():  # the weighing's kernel asks fill the run's memory: the search stops and says so
            from .. import parallel

            raise too_large(parallel.active_memory_net())
    return _Gathered(j, looks, flow, dests, taken, refused)


def _refused_lines(gathered: dict, actions: dict, Q: _Q) -> dict:
    """Where each step sends an item its action is refused on (rule 1: a visible line): the destination, other than the step itself,
    that is cheapest for the items the candidate lines would send it and it refuses (start over where it refuses none)."""
    items: dict = defaultdict(lambda: defaultdict(float))
    for g in gathered.values():
        for row in g.refused:
            for d_i, ref in enumerate(row):
                d = g.dests[d_i]
                for f, t in ref:
                    items[d][t] += f
    out = {}
    for d in actions:
        got = items.get(d)
        if not got:
            out[d] = START_OVER
            continue
        best, best_cost = START_OVER, sum(f * Q.q(t, START_OVER) for t, f in got.items())
        for e in actions:
            if e == d:
                continue
            c = sum(f * Q.q(t, e) for t, f in got.items())
            if c < best_cost:
                best, best_cost = e, c
        out[d] = best
    for d in actions:  # refused lines never go round in a circle (an item every step of the circle refuses would loop for nothing)
        seen, cur = {d}, out[d]
        while isinstance(cur, int):
            if cur in seen:
                out[d] = START_OVER
                break
            seen.add(cur)
            cur = out.get(cur, START_OVER)
    return out


def _step_view(g: _Gathered, refused_to: dict, Q: _Q, chain_price: float) -> _StepView:
    """The cost of each look sent to each destination: the items it takes at their value there, the items it refuses at their value
    where its refused line leads, plus `chain_price` for each item sent into a refusal (a refusal chain is legal but harder to read:
    the search prefers a line that needs none where it costs no more, #1967)."""
    cost = g.taken.copy()
    for a in range(len(g.looks)):
        for d_i, ref in enumerate(g.refused[a]):
            if not ref:
                continue
            r = refused_to.get(g.dests[d_i], START_OVER)
            extra = sum(f * Q.q(t, r) for f, t in ref)
            cost[a, d_i] = _INF if extra >= _INF else cost[a, d_i] + extra + chain_price * sum(f for f, _ in ref)
    return _StepView(g.step, g.looks, g.flow, g.dests, cost, np.zeros(len(g.looks), bool))


@dataclass(frozen=True)
class _List:
    catches: tuple  # (signs, dest index, mask)
    otherwise: int  # dest index
    cost: float


def _capped(view: _StepView) -> np.ndarray:
    """The cost matrix with each forbidden cell (a refusal its refused line cannot take, an action only a new kernel could say) at a
    finite price far above any allowed one: a look no allowed line takes still goes somewhere, the least of such looks is chosen."""
    C = view.cost.copy()
    bad = C >= _INF
    if bad.any():
        per = np.where(view.flow > 0, view.flow, 1.0)[:, None]
        top = float((C[~bad] / np.broadcast_to(per, C.shape)[~bad]).max()) if (~bad).any() else 1.0
        C[bad] = (np.broadcast_to(per, C.shape) * FORBIDDEN * max(top, 1.0))[bad]
    return C


FORBIDDEN = 1_000.0  # a forbidden cell costs this many times the dearest allowed one, per item


def _list_cost(view: _StepView, catches, otherwise: int, own: int) -> float:
    n = len(view.looks)
    dest = np.full(n, otherwise)
    for _, d, m in catches:
        dest[m] = d
    c = float(view.capped[np.arange(n), dest].sum())
    if own >= 0 and (otherwise == own or any(d == own for _, d, _ in catches)):
        if np.any(view.entering & (dest != own)):  # rule 7: a step that keeps items keeps every item that looks like one entering it
            return _INF
    return c


def _sign_masks(view: _StepView, signs: int) -> list:
    looks = view.looks
    one = []
    for g in candidate_signs(looks):
        m = np.array([g.holds(lk) for lk in looks], bool)
        if not m.any() or m.all():
            continue
        if signs == 1 and g.negation() is None:  # rule 3: the otherwise line is said by the catches' negations
            continue
        one.append(((g,), m))
    seen = {m.tobytes() for _, m in one}
    out = list(one)
    if signs >= 2:
        for a in range(len(one)):
            for b in range(a + 1, len(one)):
                m = one[a][1] & one[b][1]
                if not m.any() or m.tobytes() in seen:
                    continue
                gs = one[a][0] + one[b][0]
                if gs[0].kind == gs[1].kind and gs[0].leaf == gs[1].leaf:
                    continue
                seen.add(m.tobytes())
                out.append((gs, m))
    return out


def _readable(catches) -> bool:
    _, not_all = known_after([s for s, _, _ in catches])
    return not not_all


def _alternatives(view: _StepView, signs_cap: int, catches_cap: int, own: int, own_free: int = 0) -> list:
    """The step's lists, one for each otherwise line (and the free choice), cheapest first."""
    out = [_choose_one(view, signs_cap, catches_cap, own, own_free, None)]
    for o in range(len(view.dests)):
        if (own_free >= 1 and o == own) or o == out[0].otherwise:
            continue
        x = _choose_one(view, signs_cap, catches_cap, own, own_free, o)
        if x.cost < _INF:
            out.append(x)
    return sorted(out, key=lambda x: x.cost)


def _choose(view: _StepView, signs_cap: int, catches_cap: int, own: int, own_free: int = 0) -> _List:
    """The cheapest of the step's lists (`_alternatives`)."""
    return _alternatives(view, signs_cap, catches_cap, own, own_free)[0]


def _choose_one(view: _StepView, signs_cap: int, catches_cap: int, own: int, own_free: int = 0, otherwise_to: int | None = None) -> _List:
    """At most `catches_cap` catches that never overlap, and an otherwise line, of least weighed cost (module text, point 2). `own_free`
    1: the otherwise line does not keep items (a draft looped there); 2: no line keeps them."""
    C = view.capped.copy()
    if own_free >= 2:
        C[:, own] = _INF
    cands = _sign_masks(view, signs_cap)
    catches: list = []

    def best_otherwise(cs):
        covered = np.zeros(len(view.looks), bool)
        for _, _, m in cs:
            covered |= m
        rest = C[~covered].sum(axis=0)
        if own_free >= 1:
            rest[own] = _INF * 2
        if otherwise_to is not None:
            return otherwise_to, _list_cost(view, cs, otherwise_to, own)
        order = np.argsort(rest)
        for o in order[:4]:
            c = _list_cost(view, cs, int(o), own)
            if c < _INF:
                return int(o), c
        return int(order[0]), _list_cost(view, cs, int(order[0]), own)

    def try_add(cs, o, cur):
        covered = np.zeros(len(view.looks), bool)
        for _, _, m in cs:
            covered |= m
        top = None
        for gs, m in cands:
            if (m & covered).any():
                continue
            base = C[m, o].sum()
            alt = C[m].sum(axis=0) - base  # < 0 saves
            for d in np.argsort(alt)[:3]:
                if alt[d] >= 0 or d == o:
                    continue
                trial = cs + [(gs, int(d), m)]
                if signs_cap > 1 and not _readable(trial):
                    continue
                o2, c2 = best_otherwise(trial)
                if c2 < cur - 1e-12 * max(1.0, abs(cur)) and (top is None or c2 < top[0]):
                    top = (c2, trial, o2)
                break
        return top

    otherwise, best = best_otherwise(catches)
    while len(catches) < catches_cap:
        got = try_add(catches, otherwise, best)
        if got is None:
            break
        best, catches, otherwise = got
    improved = True
    passes = 0
    while improved and passes < 3:
        improved = False
        passes += 1
        for i in range(len(catches)):
            rest = catches[:i] + catches[i + 1:]
            o, c = best_otherwise(rest)
            got = try_add(rest, o, c)
            cand = got if got is not None else (c, rest, o)
            if cand[0] < best - 1e-12 * max(1.0, abs(best)):
                best, catches, otherwise = cand
                improved = True
                break
    return _List(tuple(catches), otherwise, best)


# ------------------------------------------------------------------------------------------------------------------------------- drafts
def _draft_of(lists: dict, actions: dict[int, str], start: int) -> RecipeDraft:
    steps = []
    for j, (lst, dests, refused) in sorted(lists.items()):
        def tgt(d_i):
            d = dests[d_i]
            return AGAIN if d == j else d

        catches = tuple(DraftLine(tuple(gs), tgt(d)) for gs, d, _ in lst.catches)
        steps.append(DraftStep(j, actions[j], catches, tgt(lst.otherwise), refused))
    return RecipeDraft(tuple(steps), start)


def _draft_route(draft: RecipeDraft, world, looks: dict):
    steps = {s.id: s for s in draft.steps}

    def route(d, o):
        st = steps.get(d)
        if st is None:
            return START_OVER
        lk = looks.get(o)
        if lk is None:
            lk = looks[o] = world.look(o)
        to, _ = _route(st, lk)
        return to

    return route


@dataclass
class _Tried:
    mean: float
    recipe: ShortRecipe | None
    refused: str | None
    rule: str | None = None
    step: int | None = None
    steps: tuple = ()  # a draft that never finishes: every step an item is stuck at


def _price(world, draft: RecipeDraft, catches: int, signs: int, reach_cap: int, deadline: float | None = None) -> _Tried:
    try:
        r = short_recipe(world, draft, catches=catches, signs=signs, reach_cap=reach_cap, deadline=deadline)
    except RecipeRefused as refused:
        if refused.rule == TIME_RULE:  # the budget ended in its walk: no price, no rule broken
            return _Tried(_INF, None, NOT_PRICED)
        return _Tried(_INF, None, f"{refused.rule}: {refused.words}", refused.rule, refused.step, getattr(refused, "steps", ()))
    except (RuntimeError, MemoryError) as failed:  # a factor that could not be made: no answer for this draft (never a price)
        return _Tried(_INF, None, f"no exact price: {failed}")
    return _Tried(r.mean, r, None)


NOT_PRICED = "not priced"  # a draft the time budget ended before: no rule it broke (#2199: "the last draft broke this rule: not priced")
STAY = "stay line narrower than the items that enter"
NEVER = "never finishes"
FIXES = 6  # a draft that breaks rule 7 or loops is mended step by step at most this many times before it is dropped


def _settle(world, cand: dict, views: dict, own_free: dict, mends, actions, start, catches, signs, reach_cap, deadline, say=lambda words: None):
    """Price the draft of `cand`; where it breaks rule 7 at a step, that step's lines are chosen again with the items that now enter it
    kept (rule 7 is judged on the draft's own arrivals, which only the draft knows); where an item loops for ever at a step, that step's
    otherwise line may no longer keep items. Returns (tried, draft, lists, solves)."""
    cand = dict(cand)
    entering: dict = {}
    solves = 0
    tried = _Tried(_INF, None, NOT_PRICED)
    draft = None
    for _ in range(FIXES + 1):
        if time.monotonic() > deadline:
            break
        draft = _draft_of(cand, actions, start)
        tried = _price(world, draft, catches, signs, reach_cap, deadline)
        solves += 1
        j = tried.step
        if tried.recipe is not None or tried.rule not in (STAY, NEVER):
            break
        mends[tried.rule] += 1
        if tried.rule == STAY:
            if j is None or j not in views:
                break
            view, dests = views[j]
            say(f"draft mended at step '{actions[j]}' ({tried.rule})")
            try:
                arr = _entering_looks(_walk(world, draft, reach_cap, deadline=deadline), start).get(j, set())
            except RecipeRefused as refused:  # the time budget ended in this walk, or (unlikely: the draft was just walked) a rule broke
                tried = _Tried(_INF, None, NOT_PRICED) if refused.rule == TIME_RULE else _Tried(_INF, None, f"{refused.rule}: {refused.words}", refused.rule)
                break
            entering[j] = entering.get(j, set()) | arr
            view = replace(view, entering=np.array([lk in entering[j] for lk in view.looks], bool))
            cand[j] = (_choose(view, signs, catches, dests.index(j), own_free.get(j, 0)), dests, cand[j][2])
            continue
        # never finishes: every step an item is stuck at keeps items no more (its otherwise first, then every line), and at last sends
        # what no catch takes to start over, which always finishes
        stuck = [x for x in (tried.steps or ((j,) if j is not None else ())) if x in cand]
        if not stuck:
            break
        say(f"draft mended at {len(stuck)} step(s) where items loop ({', '.join(actions[x] for x in stuck)})")
        for x in stuck:
            own_free[x] = own_free.get(x, 0) + 1
            lst, dests, ref = cand[x]
            if x in views:
                view = views[x][0]
                if own_free[x] >= 3:
                    lst = _choose_one(view, signs, catches, dests.index(x), 2, dests.index(START_OVER))
                else:
                    lst = _choose(view, signs, catches, dests.index(x), own_free[x])
            else:
                lst = replace(lst, otherwise=dests.index(START_OVER))
            cand[x] = (lst, dests, ref)
    return tried, draft, cand, solves


CONVERT_TRIES = 3  # a step's cheapest lists tried, each priced exactly, when the plan's routing is turned into signs one step at a time


def _convert(world, lists: dict, views: dict, actions, start, wish, signs, catches, reach_cap, deadline, say):
    """A base that finishes, where every step's new lists at once do not (R17: items sent into a loop before they hold what it needs):
    the plan's routing by item is turned into signs one step at a time, the step of most flow first; each step takes the cheapest of its
    lists whose mixed draft (the steps not yet turned still routed item by item) finishes, priced exactly on its own reach; a step none
    of whose lists finishes keeps its first list and the next steps go on. Returns the lists and the number of prices."""
    out = dict(lists)
    plain = {j: (lambda t: _plain_target(wish(t))) for j in lists}
    solves = 0
    for j in sorted(views, key=lambda j: -views[j][0].flow.sum()):
        if time.monotonic() > deadline:
            break
        view, dests = views[j]
        best = None
        rest = {k: f for k, f in plain.items() if k != j}
        for alt in _alternatives(view, signs, catches, dests.index(j))[:CONVERT_TRIES]:
            v = view
            for _ in range(STUCK_MENDS + 1):  # items stuck at this step: their look may not go where it went, the list is chosen again
                if time.monotonic() > deadline:
                    break
                trial = dict(out); trial[j] = (alt, dests, lists[j][2])
                solves += 1
                try:
                    w = _walk(world, _draft_of(trial, actions, start), reach_cap, by_item=rest, deadline=deadline)
                    mean = _solve(w).mean
                except (RecipeRefused, RuntimeError, MemoryError) as failed:
                    if getattr(failed, "rule", None) == TIME_RULE:
                        break  # the time budget ended in the walk: the loop above stops at its next reading of the clock
                    stuck = getattr(failed, "looks", {})
                    say(f"step '{actions[j]}', a list of {len(alt.catches)} catches: {failed}")
                    nv = _forbid(v, alt, stuck)
                    if nv is None:
                        break
                    v = nv
                    alt = _choose(v, signs, catches, dests.index(j))
                    continue
                if best is None or mean < best[0]:
                    best = (mean, alt)
                break
        if best is not None:
            out[j] = (best[1], dests, lists[j][2])
            plain.pop(j, None)
            say(f"step '{actions[j]}' turned into signs: {best[0]:,.2f} c before the start item and finish")
        elif time.monotonic() <= deadline:
            say(f"step '{actions[j]}': none of its lists finishes with the other steps as the plan routes them")
    return out, solves


STUCK_MENDS = 3


def _forbid(view: _StepView, lst: _List, stuck: dict) -> _StepView | None:
    """The view with each of the step's outcome looks forbidden where `lst` sent it, when items of that look are stuck there (`stuck`:
    step id -> looks); None when no look of the step was sent where items are stuck."""
    n = len(view.looks)
    dest = np.full(n, lst.otherwise)
    for _, d, m in lst.catches:
        dest[m] = d
    cost = view.cost.copy()
    hit = False
    for a, lk in enumerate(view.looks):
        to = view.dests[dest[a]]
        if isinstance(to, int) and lk in stuck.get(to, ()) and cost[a, dest[a]] < _INF:
            cost[a, dest[a]] = _INF
            hit = True
    return replace(view, cost=cost) if hit else None


def _plain_target(x):
    return START_OVER if x is None else x


def _drop_dead(draft: RecipeDraft, world, reach_cap: int) -> RecipeDraft:
    """The draft with only the steps its walk reaches (a step no line leads to is not a step of the recipe)."""
    w = _walk(world, draft, reach_cap)
    reached = {p[0] for p in w.pairs if isinstance(p[0], int)}
    return replace(draft, steps=tuple(s for s in draft.steps if s.id in reached))


# -------------------------------------------------------------------------------------------------------------------------------- entry
def find_recipe(world, *, catches: int = CATCHES, signs: int = SIGNS, max_over: float = MAX_OVER, seconds: float = SECONDS,
                reach_cap: int = REACH_CAP, rounds: int = ROUNDS, chain_price: float = CHAIN_PRICE,
                progress=None) -> tuple[ShortRecipe | NoShortRecipe, SearchNote]:
    """The short recipe the search finds for the plan `world` runs (module text), or `NoShortRecipe` with the reason; with what it did.
    `progress` (optional) is called with a line of words at each stage (a heavy run's log); the search itself prints nothing."""
    began = time.monotonic()
    deadline = began + seconds

    def say(words: str) -> None:
        if progress is not None:
            progress(f"[{time.monotonic() - began:,.0f} s] {words}")

    class _Notes(list):
        def append(self, words):  # every note is also said
            super().append(words)
            say(words)

    notes = _Notes()
    solves = 0
    plan_mean = float(world.plan_mean)

    def stop(reason: str, best: float | None):
        notes.append(reason)
        return NoShortRecipe(reason, plan_mean, searched=tuple(notes)), SearchNote(tuple(notes), time.monotonic() - began, solves, best)

    start_list: list[int] = []
    try:
        w, actions = _seed_walk(world, start_list, reach_cap)
        say(f"the plan's own routing walked: {len(w.pairs):,} pairs, {len(w.nodes):,} nodes")
        solved = _solve(w)
    except RecipeRefused as refused:
        return stop(f"no short recipe was searched: {refused.words}", None)
    except RecipeTooLarge as large:  # the run's memory limit reached before the plan's own routing was priced (#2274)
        notes.append(f"the search stopped: {large.words}")
        return stop(large.words, None)
    except (RuntimeError, MemoryError) as failed:
        return stop(f"no short recipe was searched: the plan's own routing could not be priced ({failed})", None)
    solves += 1
    start = start_list[0]
    seed_total = solved.mean + float(world.start_price) + sum(f.cost for f in world.finish)
    notes.append(f"the plan's own routing, one step per action ({len(actions)} steps): {seed_total:,.2f} c")

    step_of = {a: j for j, a in actions.items()}
    wishes: dict = {}

    def wish(o):
        """The step of the plan's own action on `o` (START_OVER where the plan restarts or does not meet `o`, None on a goal)."""
        x = wishes.get(o, 0)
        if x == 0:
            if world.is_goal(o):
                x = None
            else:
                a = world.plan_action(o)
                x = step_of.get(a, START_OVER) if a is not None else START_OVER
            wishes[o] = x
        return x

    def route_seed(d, o):
        return wish(o)

    vals = _values(world, w, solved, route_seed)
    del w, solved  # held by `vals` while a round chooses, let go before the drafts are priced (R17: a walk is 2.5 GB)
    mends: dict = defaultdict(int)
    best: _Tried | None = None
    best_draft: RecipeDraft | None = None
    last_refusal: str | None = None
    cur_lists: dict | None = None

    too_large_words = None
    try:
        for rnd in range(rounds):
            if time.monotonic() > deadline:
                notes.append(f"the time budget ({seconds:,.0f} s) ended in round {rnd + 1}")
                break
            Q = _Q(world, vals, actions)
            lists: dict = {}
            views: dict = {}
            own_free: dict = {}
            flows = _step_flows(vals.w, vals.Z)
            outs, goes = _outcome_flows(vals.w, vals.Z)
            gathered: dict = {}
            for j in sorted(actions, key=lambda j: -flows.get(j, 0.0)):
                dests = _dests(j, outs.get(j, {}), goes.get(j, set()), wish)
                g = _gather(j, vals, Q, outs.get(j, {}), dests, deadline)
                if g is not None:
                    gathered[j] = g
                    say(f"round {rnd + 1}: step '{actions[j]}' weighed: {len(g.looks):,} looks, {len(dests)} destinations, {Q.calls:,} kernel asks so far")
            refused_to = _refused_lines(gathered, actions, Q)
            chain = chain_price * plan_mean
            for j in sorted(actions, key=lambda j: -flows.get(j, 0.0)):
                g = gathered.get(j)
                if g is None:
                    if cur_lists is not None and j in cur_lists:
                        lists[j] = cur_lists[j]
                    elif flows.get(j, 0.0) > 0 or rnd == 0:
                        dests = [j, START_OVER]
                        lists[j] = (_List((), 1, _INF), dests, refused_to.get(j, START_OVER))
                    continue
                view = _step_view(g, refused_to, Q, chain)
                views[j] = (view, g.dests)
                lists[j] = (_choose(view, signs, catches, g.dests.index(j)), g.dests, refused_to[j])
            if time.monotonic() > deadline and best is None:
                notes.append(f"the time budget ({seconds:,.0f} s) ended while the lines of round {rnd + 1} were chosen")
            del Q, gathered, outs, goes, vals  # the choice is made: the walk it read and its kernel asks are let go before pricing
            if hasattr(world, "let_go"):
                world.let_go()
            # proposals: every step's new list at once, then each step's new list alone and its other lists (every other otherwise line),
            # each applied to the best lists kept so far (first improvement: a kept change is the base of the next proposal)
            proposals: list = [None]
            fewer = {}  # where two signs a catch are allowed, the lists of one sign too: a recipe of fewer signs is one of the form
            if signs > 1:
                fewer = {j: (_choose(v, 1, catches, d.index(j)), d, lists[j][2]) for j, (v, d) in views.items()}
                fewer = {j: x for j, x in fewer.items() if not _same(x, lists[j])}
                if fewer:
                    proposals.append(("all", {**lists, **fewer}))
            for j in sorted(lists, key=lambda j: -flows.get(j, 0.0)):
                proposals.append((j, lists[j]))
                if j in fewer:
                    proposals.append((j, fewer[j]))
            for j in sorted(views, key=lambda j: -flows.get(j, 0.0))[:ALTERNATIVES]:
                view, dests = views[j]
                for cap in sorted({signs, 1}, reverse=True):
                    for alt in _alternatives(view, cap, catches, dests.index(j)):
                        if not _same((alt, dests, lists[j][2]), lists[j]):
                            proposals.append((j, (alt, dests, lists[j][2])))
            improved = False
            for prop in proposals:
                if time.monotonic() > deadline:
                    notes.append(f"the time budget ({seconds:,.0f} s) ended in round {rnd + 1}")
                    break
                if prop is None:
                    cand = lists
                elif prop[0] == "all":
                    cand = prop[1]
                else:
                    if cur_lists is None or (prop[0] in cur_lists and _same(prop[1], cur_lists[prop[0]])):
                        continue
                    cand = dict(cur_lists); cand[prop[0]] = prop[1]
                tried, draft, cand, n = _settle(world, cand, views, own_free, mends, actions, start, catches, signs, reach_cap, deadline, say)
                solves += n
                if tried.refused == NOT_PRICED:  # the budget ended inside this proposal's walk: said here, the loop's own check comes too late
                    notes.append(f"the time budget ({seconds:,.0f} s) ended in round {rnd + 1}")
                    break
                say(f"round {rnd + 1}: proposal {'all steps' if prop is None else prop[0] if prop[0] == 'all' else actions[prop[0]]!r} priced: "
                    + (f"{tried.mean:,.2f} c" if tried.recipe is not None else f"refused ({tried.refused})"))
                if tried.recipe is None:
                    if tried.refused != NOT_PRICED:
                        last_refusal = tried.refused
                    if prop is None and best is None and cur_lists is None:  # no base: the plan's routing turned into signs step by step
                        conv, n = _convert(world, lists, views, actions, start, wish, signs, catches, reach_cap, deadline, say)
                        solves += n
                        tried, draft, conv, n = _settle(world, conv, views, own_free, mends, actions, start, catches, signs, reach_cap, deadline, say)
                        solves += n
                        say(f"round {rnd + 1}: the step-by-step base priced: " + (f"{tried.mean:,.2f} c" if tried.recipe is not None else f"refused ({tried.refused})"))
                        if tried.recipe is not None:
                            best, best_draft, cur_lists = tried, draft, conv
                            notes.append(f"round {rnd + 1}: a recipe of {len(tried.recipe.steps)} steps, {tried.mean:,.2f} c (turned into signs step by step)")
                            improved = True
                        elif tried.refused != NOT_PRICED:
                            last_refusal = tried.refused
                        else:
                            notes.append(f"the time budget ({seconds:,.0f} s) ended in round {rnd + 1}")
                    continue
                if best is None or tried.mean < best.mean - 1e-9 * max(1.0, best.mean):
                    best, best_draft, cur_lists = tried, draft, cand
                    notes.append(f"round {rnd + 1}: a recipe of {len(tried.recipe.steps)} steps, {tried.mean:,.2f} c")
                    improved = True
            if not improved:
                break
            # values of the kept draft for the next round
            try:
                w2 = _walk(world, best_draft, reach_cap)
                vals = _values(world, w2, _solve(w2), _draft_route(best_draft, world, w2.looks))
                del w2
                solves += 1
            except (RecipeRefused, RuntimeError, MemoryError) as failed:
                notes.append(f"the kept recipe could not be solved again for the next round: {failed}")
                break
    except RecipeTooLarge as large:  # the run's memory limit reached: the search ends here; a recipe kept before it still stands
        too_large_words = large.words
        notes.append(f"the search stopped: {large.words}")
    secs = time.monotonic() - began
    if mends:
        notes.append("drafts mended: " + ", ".join(f"{n} for '{rule}'" for rule, n in sorted(mends.items())))
    if best is None and too_large_words is not None:
        return stop(too_large_words, None)
    if best is None:
        why = f"; the last draft broke this rule: {last_refusal}" if last_refusal else ""
        return stop(f"the search found no recipe of at most {catches} checks a step that keeps every rule within {secs:,.0f} s{why}", None)
    r = best.recipe
    assert r is not None
    try:
        best_draft = _drop_dead(best_draft, world, reach_cap)  # the routing as a recipe file: only the steps a craft meets
    except RecipeTooLarge:
        pass  # the memory limit is reached: the file keeps every step of the draft (the price is the draft's own either way)
    note = SearchNote(tuple(notes), secs, solves, r.mean, best_draft)
    if r.over_plan > max_over:
        reason = (f"the cheapest recipe of at most {catches} checks a step the search found costs {r.mean:,.2f} c, {100 * r.over_plan:.1f}% over "
                  f"the full plan; a short recipe is offered only within {100 * max_over:.0f}%")
        if any("time budget" in n for n in notes):
            reason += f" (the search's time budget of {seconds:,.0f} s ended before it was done: a longer one may find a cheaper recipe)"
        notes.append(reason)
        return NoShortRecipe(reason, plan_mean, None, r.over_plan, tuple(notes)), replace(note, lines=tuple(notes))
    return replace(r, searched=tuple(notes)), replace(note, lines=tuple(notes))


def _same(a, b) -> bool:
    (la, da, ra), (lb, db, rb) = a, b
    if da != db or ra != rb or la.otherwise != lb.otherwise or len(la.catches) != len(lb.catches):
        return False
    return all(x[0] == y[0] and x[1] == y[1] for x, y in zip(la.catches, lb.catches))


def _step_flows(w: _Walk, Z) -> dict:
    out = defaultdict(float)
    for k, nd in enumerate(w.nodes):
        if isinstance(nd.step, int) and nd.kind == "use":
            out[nd.step] += float(Z[k])
    return out


def _entering_looks(w: _Walk, start: int) -> dict:
    """Per step: the looks of the items that enter it from the start or from another step's line (a refused line not counted)."""
    out = defaultdict(set)
    out[start].add(w.looks[w.pairs[0][1]])
    pstep = w.pair_steps()
    for nd in w.nodes:
        if nd.kind != "use":
            continue
        to = np.where(nd.dst >= 0, pstep[np.maximum(nd.dst, 0)], -1)
        for d in nd.dst[(to >= 0) & (to != nd.step)].tolist():
            k, t = w.pairs[d]
            out[k].add(w.looks[t])
    return out


def _outcome_flows(w: _Walk, Z) -> tuple[dict, dict]:
    """Per step: each item its action makes (goal items left out) with how often a craft it is made; and the steps those items go to now."""
    src, dst, fl = [], [], []
    for k, nd in enumerate(w.nodes):
        if not isinstance(nd.step, int) or nd.kind != "use":
            continue
        z = float(Z[k])
        if z <= 0:
            continue
        m = nd.dst >= 0
        src.append(np.full(int(m.sum()), nd.step, np.int64)); dst.append(nd.dst[m]); fl.append(z * nd.p[m])
    out: dict = defaultdict(lambda: defaultdict(float))
    goes: dict = defaultdict(set)
    if not src:
        return out, goes
    src_a, dst_a, fl_a = np.concatenate(src), np.concatenate(dst), np.concatenate(fl)
    pstep = w.pair_steps()
    for j in np.unique(src_a).tolist():
        sel = src_a == j
        tot = np.bincount(dst_a[sel], weights=fl_a[sel], minlength=len(w.pairs))
        o = out[j]
        for d in np.flatnonzero(tot).tolist():
            o[w.pairs[d][1]] += float(tot[d])
        goes[j] = {int(x) for x in np.unique(pstep[dst_a[sel]]).tolist() if x >= 0}
    return out, goes


def _dests(j: int, flow_of: dict, goes: set, wish) -> list:
    """The candidate destinations of step j: the steps its items go to now or under the plan's own routing, itself, and start over."""
    seen = set(goes)
    for t in flow_of:
        to = wish(t)
        if isinstance(to, int):
            seen.add(to)
    return [j] + sorted(d for d in seen if d != j) + [START_OVER]
