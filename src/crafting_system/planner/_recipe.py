"""The short recipe of a finished plan (#1816, owner 2026-11-30: «Короткий + полный»): a handful of steps a player follows, priced exactly,
with the price of its simplicity against the full plan.

A recipe is a list of steps. A step is the item as it is, one action, at most `catches` lines that do not overlap, each named by signs a
player sees at once (`signs` of them, one by default: "an outcome is named by the one sign the decision turns on"), where each line leads,
an "otherwise" line, and, where the game refuses the action on some item, a visible line saying where that item goes. Nothing else: no
"may be" mods, no ranges of free slots on an outcome.

`short_recipe(world, draft)` takes the routing (`RecipeDraft`: which action each step uses and where each line leads) and the world it
runs in (a finished `Plan` through `plan_world`, or any `RecipeWorld`), walks the recipe's own reach (every pair step x item state it can
meet), solves its exact mean on that reach (a sparse LU of the absorbing chain; never the plan's number), and returns the `ShortRecipe`:
the typed value a presenter prints. Before pricing, the draft is brought to the reading rules of #1816 without changing its price: a line
whose items the next step's action refuses goes straight to the step that refusal leads to (rule 10), and lines no item takes are
dropped. A draft that breaks a rule the price cannot repair is refused (`RecipeRefused`, with the rule and the step in words).

The search that finds a draft for any plan is `_recipe_search` (#1816 PR 2, #1967); `recipe_beside` calls it when no draft is given.
Pure: no file, no clock, no print.
"""

from __future__ import annotations

import itertools
import math
import time
from collections import defaultdict, deque
from dataclasses import dataclass, field, replace
from typing import Hashable, Iterable, Mapping, Protocol, Sequence

import numpy as np

AGAIN = "again"
START_OVER = "start over"
DONE = "done"
WIPE = "start over with this item"  # a line to a folded wipe (`StartOver`): the item in hand is scoured and rolled again
RARE_STEP_USES = 0.01  # a step used fewer times a craft than this is numbered after the others and printed among the very rare (rule 13)

MOD = "mod"
OPEN_PREFIXES = "open prefixes"
OPEN_SUFFIXES = "open suffixes"
RARITY = "rarity"
FLAG = "flag"
SIGN_KINDS = (MOD, OPEN_PREFIXES, OPEN_SUFFIXES, RARITY, FLAG)
MOD_STATES = ("pass", "present", "absent", "notpass")  # at its wanted tier / at any tier / not on the item / not at its wanted tier
_NEGATED = {"pass": "notpass", "notpass": "pass", "present": "absent", "absent": "present"}
_COUNTS = range(0, 9)  # the open slots an item can show on one side (a rare holds at most 3; 9 is a margin, not a limit of the planner)

CATCHES = 3  # the owner's form, 2026-12-03: at most three catches a step (a setting of the call; his answer on longer crafts is open)
SIGNS = 1  # one sign a catch (dispatcher, 2026-12-03, from the owner's rule "named by the one sign the decision turns on"); two when asked
WALK_SHARE = 0.5  # one walk may grow the process by at most this share of the run's memory net (`_recipe_plan.net_mb`: the run's net,
# else a share of the machine), and fill it to at most `WALK_FULL` of it; past either that draft is refused ("reach too large") and the search
# goes on with the next one, before the process reaches `MEMORY_SHARE_FULL`, which ends the search. A memory guard of the machine, not a rule
# (#2199): it asks the memory the walk holds, where a count of kernels (1.143 per MB of the net, #1967) assumed every kernel took an
# essence's 0.4 MB and refused a reach of small kernels at a tenth of the net
WALK_FULL = 0.8


def walk_ceiling(held0: float) -> float | None:
    """The MB a walk that starts with the process holding `held0` may fill before its draft is refused (`WALK_SHARE`, `WALK_FULL`), or None
    where the process already holds `WALK_FULL` of the net as the walk starts: then the net's own stop (`memory_full`) is the walk's, and
    no draft is refused for memory the process kept from an earlier walk."""
    from ._recipe_plan import net_mb

    net = net_mb()
    if held0 >= WALK_FULL * net:
        return None
    return min(held0 + WALK_SHARE * net, WALK_FULL * net)


LET_GO_EVERY = 20_000  # pairs walked between two calls of the world's `let_go`
REACH_CAP = 2_000_000  # pairs step x state: a guard of the walk; a reach past it is said, not cut (a setting, OR-39)


class RecipeRefused(ValueError):
    """A draft that breaks a rule of the short recipe: `rule` names the rule in short, `step` the draft's step id (None for the whole)."""

    def __init__(self, rule: str, words: str, step: int | None = None) -> None:
        super().__init__(f"{rule}: {words}")
        self.rule, self.words, self.step = rule, words, step


TIME_RULE = "time budget"  # `RecipeRefused.rule` of a walk the search's time budget ended: the draft is not priced, it broke no rule
MEMORY_RULE = "memory limit"  # `RecipeRefused.rule` of a draft or a search stopped by the run's memory limit
MEMORY_SHARE_FULL = 0.85  # a walk or a weighing stops once the process holds this share of the run's memory net


def memory_full() -> bool:
    """Whether the process holds `MEMORY_SHARE_FULL` of the run's memory net (`parallel.memory_net`); False where no net is set or the
    process's memory cannot be read. A walk or a weighing that reaches it stops and says so (no short recipe), instead of being killed."""
    from .. import parallel

    net = parallel.active_memory_net()
    if net is None:
        return False
    held = parallel.own_mb(MEMORY_SHARE_FULL * net)
    return held is not None and held >= MEMORY_SHARE_FULL * net


def _held_mb() -> float | None:
    """The memory this process holds now, in MB: its resident size, read in microseconds (`parallel.own_mb` under no limit), the same
    measure at a walk's start and during it; None where it cannot be read (then no walk is refused by it)."""
    from .. import parallel

    return parallel.own_mb(math.inf)


MEMORY_ASK_SECONDS = 0.25  # a walk or a weighing asks the memory net at least this often, besides every 200 pairs or looks (#2274: on a
# large craft one pair's kernel takes about half a second to build, so 200 pairs between two questions grew R06's walk from 10.4 to 14.9 GB
# past its 12,288 MB net); the pace of the question, never a limit


class MemoryPace:
    """When a walk, a weighing or the world's kernel builds ask the memory net (`memory_full`): every `every` calls of `due` and once at
    least `MEMORY_ASK_SECONDS` has passed since the last question, so the memory the process grows between two questions is bounded by
    time as well as by count (#2274)."""

    def __init__(self, every: int = 200) -> None:
        self.every = every
        self.calls = 0
        self.asked = time.monotonic()

    def due(self) -> bool:
        self.calls += 1
        now = time.monotonic()
        if self.calls % self.every == 0 or now - self.asked >= MEMORY_ASK_SECONDS:
            self.asked = now
            return True
        return False


class RecipeTooLarge(Exception):
    """A walk or a weighing reached the run's memory limit: not a broken rule of one draft (no draft is tried after it) but the end of
    the search, said as "no short recipe: too large for the memory limit" beside the full plan."""

    rule = MEMORY_RULE

    def __init__(self, words: str) -> None:
        super().__init__(words)
        self.words = words


def too_large(net: float | None) -> RecipeTooLarge:
    return RecipeTooLarge(f"too large for the memory limit ({net:,.0f} MB)" if net is not None else "too large for the memory limit")


# ----------------------------------------------------------------------------------------------------------------------------------- signs
@dataclass(frozen=True)
class Look:
    """What a player sees on an item at once: its rarity, each wanted mod's status (0 not on it, 1 on it below the wanted tier, 2 at the
    wanted tier), the open prefix and suffix slots, and the named flags (`fractured:<mod>`, `crafted:<mod>`, `influence:<name>`, `crafted`,
    `fractured`, `corrupted`, `unopened`, `veiled`, `unveiled`, `imprint`)."""

    rarity: str
    status: tuple[int, ...]
    open_prefixes: int
    open_suffixes: int
    flags: frozenset[str] = frozenset()


@dataclass(frozen=True, order=True)
class Sign:
    """One thing a player sees on an item at once.

    `MOD`: wanted mod `leaf` in `state` (`pass` at its wanted tier, `present` at any tier, `absent`, `notpass` missing or below the tier);
    `OPEN_PREFIXES` / `OPEN_SUFFIXES`: the open slots of that side `op` (`=`, `>=`, `<=`) `n`; `RARITY`: the item is `value`; `FLAG`: the flag
    `value` is on the item (`present`) or not."""

    kind: str
    leaf: int = -1
    state: str = ""
    op: str = ""
    n: int = 0
    value: str = ""
    present: bool = True

    def __post_init__(self) -> None:
        if self.kind not in SIGN_KINDS:
            raise ValueError(f"no such sign: {self.kind!r}")
        if self.kind == MOD and (self.state not in MOD_STATES or self.leaf < 0):
            raise ValueError(f"a mod sign names a wanted mod and one of {MOD_STATES}: {self!r}")
        if self.kind in (OPEN_PREFIXES, OPEN_SUFFIXES) and self.op not in ("=", ">=", "<="):
            raise ValueError(f"an open-slot sign is =, >= or <= a count: {self!r}")

    def holds(self, look: Look) -> bool:
        if self.kind == MOD:
            if self.leaf >= len(look.status):
                return False
            v = look.status[self.leaf]
            return {"pass": v == 2, "present": v >= 1, "absent": v == 0, "notpass": v < 2}[self.state]
        if self.kind in (OPEN_PREFIXES, OPEN_SUFFIXES):
            v = look.open_prefixes if self.kind == OPEN_PREFIXES else look.open_suffixes
            return v == self.n if self.op == "=" else (v >= self.n if self.op == ">=" else v <= self.n)
        if self.kind == RARITY:
            return look.rarity == self.value
        return (self.value in look.flags) == self.present

    def negation(self) -> Sign | None:
        """The one sign true exactly where this one is not, or None where no one sign says it (`= n`, a rarity)."""
        if self.kind == MOD:
            return replace(self, state=_NEGATED[self.state])
        if self.kind in (OPEN_PREFIXES, OPEN_SUFFIXES):
            if self.op == ">=":
                return None if self.n <= 0 else replace(self, op="=", n=0) if self.n == 1 else replace(self, op="<=", n=self.n - 1)
            if self.op == "<=":
                return replace(self, op=">=", n=self.n + 1)
            return replace(self, op=">=", n=1) if self.n == 0 else None
        if self.kind == FLAG:
            return replace(self, present=not self.present)
        return None

    def implies(self, other: Sign) -> bool:
        """Whether every item this sign holds on is one `other` holds on (signs of one thing only)."""
        if self == other:
            return True
        if self.kind == MOD and other.kind == MOD and self.leaf == other.leaf:
            return (self.state, other.state) in (("pass", "present"), ("absent", "notpass"))
        if self.kind == other.kind and self.kind in (OPEN_PREFIXES, OPEN_SUFFIXES):
            return all(_count_holds(other, v) for v in _COUNTS if _count_holds(self, v))
        return False


def _count_holds(sign: Sign, v: int) -> bool:
    return v == sign.n if sign.op == "=" else (v >= sign.n if sign.op == ">=" else v <= sign.n)


def implied(sign: Sign, known: Iterable[Sign]) -> bool:
    return any(k.implies(sign) for k in known)


def signs_of_looks(looks: Sequence[Look]) -> tuple[Sign, ...]:
    """The signs true on every one of `looks`, the finest of each thing only (a mod at its tier, not also "present")."""
    if not looks:
        return ()
    out: list[Sign] = []
    rar = {lk.rarity for lk in looks}
    if len(rar) == 1:
        out.append(Sign(RARITY, value=rar.pop()))
    for leaf in range(min(len(lk.status) for lk in looks)):
        vs = {lk.status[leaf] for lk in looks}
        if vs == {2}:
            out.append(Sign(MOD, leaf=leaf, state="pass"))
        elif vs == {0}:
            out.append(Sign(MOD, leaf=leaf, state="absent"))
        else:
            if 0 not in vs:
                out.append(Sign(MOD, leaf=leaf, state="present"))
            if 2 not in vs:
                out.append(Sign(MOD, leaf=leaf, state="notpass"))
    for kind, get in ((OPEN_PREFIXES, lambda lk: lk.open_prefixes), (OPEN_SUFFIXES, lambda lk: lk.open_suffixes)):
        vs = sorted({get(lk) for lk in looks})
        if len(vs) == 1:
            out.append(Sign(kind, op="=", n=vs[0]))
        elif vs[0] >= 1:
            out.append(Sign(kind, op=">=", n=vs[0]))
    common = frozenset.intersection(*(lk.flags for lk in looks))
    named = {f.split(":")[0] for f in common if ":" in f}  # "fractured" said by the fractured mod it names, not twice
    out += [Sign(FLAG, value=f) for f in sorted(common) if f not in named]
    return tuple(out)


def candidate_signs(looks: Iterable[Look]) -> list[Sign]:
    """Every one-sign question a player could ask of `looks`, in a fixed order: the wanted mods, the open slots, the flags, the rarity."""
    looks = list(looks)
    out: list[Sign] = []
    n_leaf = max((len(lk.status) for lk in looks), default=0)
    out += [Sign(MOD, leaf=i, state=s) for i in range(n_leaf) for s in MOD_STATES]
    for kind in (OPEN_PREFIXES, OPEN_SUFFIXES):
        for n in _COUNTS:
            out.append(Sign(kind, op="=", n=n))
        for n in range(1, _COUNTS.stop):
            out.append(Sign(kind, op=">=", n=n))
    flags = sorted(set().union(*(lk.flags for lk in looks))) if looks else []
    out += [Sign(FLAG, value=f, present=p) for f in flags for p in (True, False)]
    out += [Sign(RARITY, value=r) for r in sorted({lk.rarity for lk in looks})]
    return out


def known_after(catches: Sequence[Sequence[Sign]], known: Sequence[Sign] = ()) -> tuple[tuple[Sign, ...], tuple[tuple[Sign, ...], ...]]:
    """What a player knows of an item that matched none of `catches` (rule 3 of #1816): the negations of one-sign catches, and of a catch of
    several signs reduced by the signs already known (its last open sign negated); what stays open is returned as groups "not all of these"."""
    k = list(known)
    seen: list[Sign] = []
    left = [list(c) for c in catches]
    for _ in range(len(left) + 1):
        rest = []
        for c in left:
            c = [s for s in c if not implied(s, k)]
            if not c:
                continue  # every sign already known true: the catch would have taken the item, so no item comes here by it
            if len(c) == 1 and (neg := c[0].negation()) is not None:
                if not implied(neg, k):
                    k.append(neg)
                    seen.append(neg)
                continue
            rest.append(c)
        if len(rest) == len(left):
            left = rest
            break
        left = rest
    return tuple(seen), tuple(tuple(c) for c in left)


# ----------------------------------------------------------------------------------------------------------------------------------- draft
Target = int | str  # a step id, AGAIN or START_OVER


@dataclass(frozen=True)
class DraftLine:
    signs: tuple[Sign, ...]
    to: Target


@dataclass(frozen=True)
class DraftStep:
    """One step of a draft: its id, the action (an offer's label), its catches in order, where the rest goes (`otherwise`: a step id,
    AGAIN, START_OVER, or None where every outcome is caught or done), and where an item the game refuses the action on goes (`refused`)."""

    id: int
    action: str
    catches: tuple[DraftLine, ...] = ()
    otherwise: Target | None = AGAIN
    refused: Target | None = None


@dataclass(frozen=True)
class RecipeDraft:
    steps: tuple[DraftStep, ...]
    start_step: int

    def step(self, sid: int) -> DraftStep:
        for s in self.steps:
            if s.id == sid:
                return s
        raise RecipeRefused("unknown step", f"a line leads to step id {sid}, which the draft does not hold")

    @staticmethod
    def from_dict(d: Mapping) -> RecipeDraft:
        """A draft from the recipe file of the hand prototype (`.claude/scratch/steps/sign/`: steps with `id`, `action`, `catches` of
        `when` atoms and `next`, `else` and `refused`). A count of wanted mods is not a sign (rule 4 of the prototype) and is refused."""

        def target(x) -> Target:
            if isinstance(x, int):
                return x
            if x in (AGAIN, START_OVER):
                return x
            raise RecipeRefused("unknown line", f"a line leads to {x!r}")

        steps = []
        for s in d["steps"]:
            catches = tuple(DraftLine(tuple(_sign_of_atom(a) for a in c["when"]), target(c["next"])) for c in s.get("catches", ()))
            e = s.get("else") or {}
            do = e.get("do")
            otherwise: Target | None = {"again": AGAIN, "start over": START_OVER}.get(do) if do != "go" else int(e["next"])
            r = s.get("refused")
            refused: Target | None = None
            if r:
                if "go" not in r:
                    raise RecipeRefused("hidden refusal", f"step {s['id']}: the game refuses its action and the file names no step for it (rule 1)", s["id"])
                refused = target(r["go"]) if r["go"] is not None else START_OVER
            steps.append(DraftStep(int(s["id"]), str(s["action"]), catches, otherwise, refused))
        return RecipeDraft(tuple(steps), int(d.get("start_step", steps[0].id)))

    def to_dict(self) -> dict:
        def tgt(x):
            return x if isinstance(x, int) else x

        out = []
        for s in self.steps:
            out.append({
                "id": s.id, "action": s.action,
                "catches": [{"when": [_atom_of_sign(g) for g in c.signs], "next": tgt(c.to)} for c in s.catches],
                "else": ({"do": "go", "next": s.otherwise} if isinstance(s.otherwise, int) else {"do": s.otherwise or "none"}),
                "refused": None if s.refused is None else {"go": s.refused},
            })
        return {"start_step": self.start_step, "steps": out}


def _sign_of_atom(a: Mapping) -> Sign:
    kind = a.get("sign")
    if kind == "mod":
        return Sign(MOD, leaf=int(a["leaf"]), state=str(a["state"]))
    if kind in ("free prefixes", "free suffixes", OPEN_PREFIXES, OPEN_SUFFIXES):
        return Sign(OPEN_PREFIXES if "prefix" in kind else OPEN_SUFFIXES, op=str(a["op"]), n=int(a["n"]))
    if kind == "rarity":
        return Sign(RARITY, value=str(a["is"]))
    if kind == "flag":
        return Sign(FLAG, value=str(a["flag"]), present=bool(a["present"]))
    raise RecipeRefused("not a sign", f"{a.get('text', a)!r} is not one thing a player sees at once (a count of wanted mods is counted, not seen)")


def _atom_of_sign(s: Sign) -> dict:
    if s.kind == MOD:
        return {"sign": "mod", "leaf": s.leaf, "state": s.state}
    if s.kind in (OPEN_PREFIXES, OPEN_SUFFIXES):
        return {"sign": "free prefixes" if s.kind == OPEN_PREFIXES else "free suffixes", "op": s.op, "n": s.n}
    if s.kind == RARITY:
        return {"sign": "rarity", "is": s.value}
    return {"sign": "flag", "flag": s.value, "present": s.present}


# ----------------------------------------------------------------------------------------------------------------------------------- world
@dataclass(frozen=True)
class Guarantee:
    """What an action always puts on the item, and on which side (rules 6 and 12): an essence's mod, a bench craft's mod."""

    mod: str
    side: str  # "prefix" or "suffix"
    rerolls_rest: bool  # an essence: every other mod is rolled anew but a fractured one


@dataclass(frozen=True)
class StartItem:
    """The start item as an instruction (rules 6 and 11): what to buy, as it is."""

    base: str
    rarity: str
    item_level: int | None
    influences: tuple[str, ...]
    fractured: tuple[str, ...]
    other_mods: str  # "none", or what else it holds in words
    price: float
    as_listed: bool = False  # a bought listing whose mods the plan does not look at


@dataclass(frozen=True)
class FinishLine:
    """A finish the target asks after the mods (quality by catalyst, an implicit), drawn as the last step (rules 5 and 15)."""

    action: str
    goal: str
    uses: float
    price: float
    approximate: str = ""

    @property
    def cost(self) -> float:
        return self.uses * self.price


@dataclass(frozen=True)
class WantedMod:
    """A wanted mod of the target in a player's words: its line at the wanted tier, its line with no numbers, its side."""

    name: str
    generic: str
    side: str


@dataclass(frozen=True)
class PriceNote:
    """One price the recipe pays (rule 16): the thing, Chaos a unit, and its marks (a stand-in, a hand price, few units ...)."""

    name: str
    chaos: float
    marks: tuple[str, ...] = ()


class RecipeWorld(Protocol):
    """What a recipe runs in. A finished plan gives one (`plan_world`); a test gives a small invented one."""

    start: Hashable
    start_price: float
    restart_price: float  # what starting over costs: the plan's restart offer (a re-buy, or a given start's wipe); inf where it has none (#2154)
    plan_mean: float  # the full plan's mean, start and finish included
    finish: tuple[FinishLine, ...]
    start_item: StartItem
    wanted: tuple[WantedMod, ...]
    price_day: str

    def prices_of(self, actions: Sequence[str]) -> tuple[PriceNote, ...]: ...

    def use(self, state: Hashable, action: str) -> tuple[float, Sequence[tuple[Hashable, float]]] | None: ...

    def is_goal(self, state: Hashable) -> bool: ...

    def look(self, state: Hashable) -> Look: ...

    def guarantee(self, action: str) -> Guarantee | None: ...

    def flag_words(self, flag: str) -> str: ...


def start_over_cost(world: RecipeWorld, state: Hashable) -> float | None:
    """What sending `state` to "start over" costs: the world's restart price, None where it has none (a given start item with no restart: it
    is never bought again, #2154) or where its restart cannot be used on that item (`restarts_at`: the wipe of a given start, one Orb of
    Scouring, only where it gives the start back, #1691). A world that does not say `restarts_at` restarts every item."""
    price = float(world.restart_price)
    if not math.isfinite(price):
        return None
    at = getattr(world, "restarts_at", None)
    if at is not None and not at(state):
        return None
    return price


def no_start_over(world: RecipeWorld) -> RecipeRefused:
    """The refusal of a recipe that starts an item over where the plan cannot (`start_over_cost`)."""
    if not math.isfinite(float(world.restart_price)):
        return RecipeRefused("no start over", "the start item is given and the plan has no way to start it over, so no line may start over")
    return RecipeRefused("no start over", "a line starts over an item the plan's restart cannot be used on (one Orb of Scouring does not give the start back)")


# ----------------------------------------------------------------------------------------------------------------------------------- result
@dataclass(frozen=True)
class Catch:
    signs: tuple[Sign, ...]
    to: str | int  # a step number, AGAIN, START_OVER or WIPE
    chance: float  # a use
    said_as: tuple[Sign, ...] = ()  # one wanted mod a player sees that picks exactly this line's items among the step's outcomes (#2135 h):
    # said in place of `signs` where they are not a wanted mod at all (a count of open slots, "no X"); () where `signs` say it already
    then_has: tuple[Sign, ...] = ()  # wanted mods every item on this line holds that not every item entering the step held: the action may
    # have added them, and the line says so (#2135: rule 4 read by what the player held)
    slot_change: tuple[str, int] = ()  # ("prefix" or "suffix", -1 or +1): a count of open slots that says one mod of that side went (+1
    # open) or came (-1 open) against every item entering, on items of the same rarity (#2135 h: said by what the player sees)
    lost: tuple[Sign, ...] = ()  # wanted mods every item entering the step held that no item on this line holds (#2135 a)


@dataclass(frozen=True)
class Otherwise:
    to: str | int
    chance: float  # a use
    seen: tuple[Sign, ...]  # what the player sees on an item that matched no catch (rule 3)
    not_all: tuple[tuple[Sign, ...], ...] = ()  # groups of signs not all true on it, where no one sign says it
    common: tuple[Sign, ...] = ()  # what every item that takes this line holds (on the recipe's reach), beyond the step's own items
    then_has: tuple[Sign, ...] = ()  # as `Catch.then_has`
    lost: tuple[Sign, ...] = ()  # as `Catch.lost`


@dataclass(frozen=True)
class Refused:
    to: str | int
    times: float  # a craft
    why: tuple[str, ...] = ()  # the game's reasons for the refusal on the items refused there, most frequent first (the action's own words, #2260)


@dataclass(frozen=True)
class Arrival:
    source: str  # "start", "catch", "otherwise", "refused"
    step: int | None  # the step number it comes from
    signs: tuple[Sign, ...]  # what the line it comes by names
    times: float  # a craft


@dataclass(frozen=True)
class RecipeStep:
    number: int
    action: str
    price: float  # a use
    guarantee: Guarantee | None
    entering: tuple[Sign, ...]  # true on every item in this step
    arrivals: tuple[Arrival, ...]
    done_chance: float  # a use: the item is the target
    done_to: str  # DONE, or "step N" where a finish step follows (rule 15)
    catches: tuple[Catch, ...]
    otherwise: Otherwise | None
    refused: Refused | None
    uses: float  # a craft
    entries: float  # a craft
    cost: float  # a craft
    needs: str = ""  # what one use takes where it is more than the action's own orb, in words (a beast craft's beasts; #2135 c)
    phase: int = 1  # the number of the phase it is in (`Phase`)

    @property
    def lines(self) -> int:
        return len(self.catches) + (self.otherwise is not None)


@dataclass(frozen=True)
class Phase:
    """A part of the recipe in play order (#2135 g): the steps from one step every finished item passes through (a step of the road) up to
    the next one, the road's last steps with nothing beside them joined into one linear phase. `makes` is what every item entering the next
    phase holds that not every item entering this one did (the wanted mods it makes, or the state), the target's missing mods for the last;
    `loops` whether its steps send the item back among themselves; `actions` its actions in play order."""

    number: int
    steps: tuple[int, ...]  # step numbers, play order
    makes: tuple[Sign, ...]
    loops: bool
    actions: tuple[str, ...]
    last: bool = False


@dataclass(frozen=True)
class TableRow:
    """A row of a phase's table: the signs an item fits it by (() for the last row, "otherwise"), the action the player then takes (and
    looks at the item again), or where the item leaves the phase (`to`: a step number, START_OVER or WIPE; `action` empty); how often a
    craft the row is taken and what it costs a craft."""

    signs: tuple[Sign, ...]
    action: str
    to: str | int | None
    times: float  # a craft: uses of the action on items that fit the row, or items that leave by it
    cost: float  # a craft


@dataclass(frozen=True)
class PhaseTable:
    """A looping phase written as one table (#1816, board line D): after every action the player looks at the item and takes the first
    row that fits. It is given only where the recipe routes every item of the phase by what the item looks like (the same look goes to the
    same action, or leaves to the same place, from every step of the phase and from every line that enters it), so the table is the
    recipe's own routing and its price is the recipe's to the cent."""

    phase: int
    steps: tuple[int, ...]  # the step numbers the table stands for
    rows: tuple[TableRow, ...]
    entries: tuple[int, ...] = ()  # the steps the table is entered at (the lines that lead to them now lead to the table)
    members: frozenset = frozenset()  # the draft's step ids it stands for


@dataclass(frozen=True)
class StartOver:
    """A wipe folded into one line (#2135 g): steps that only scour the item and roll it as the start step rolls a bought one. A line that
    leads there reads "start over with this item"; the item then goes on by the lines of step `then`."""

    actions: tuple[str, ...]
    price: float  # a start over
    uses: float  # a craft
    cost: float  # a craft
    then: int


@dataclass(frozen=True)
class FinderRow:
    """Rule 8 and 14: where an item in hand is in a long recipe: the step, its action, what the item holds, where it comes from.

    `statuses` says each wanted mod by the exact set of states the items there hold it in (0 none, 1 below its tier, 2 at it), where that is
    not every state; `apart` the signs added so that no item of another row fits this one (#2135 e); `ties` the rows an item of which looks
    exactly like one of this row (no sign tells them apart: the step it came from does)."""

    step: int
    action: str
    holds: tuple[Sign, ...]
    rarity: str
    came_from: tuple[int, ...]
    statuses: tuple[tuple[int, tuple[int, ...]], ...] = ()
    apart: tuple[Sign, ...] = ()
    ties: tuple[int, ...] = ()
    after_start_over: bool = False
    one_of: bool = False  # every item here holds exactly one of the mods `statuses` gives as "at its tier or none" (two or more of them)


@dataclass(frozen=True)
class ShortRecipe:
    start: StartItem
    wanted: tuple[WantedMod, ...]
    steps: tuple[RecipeStep, ...]
    finish: tuple[tuple[int, FinishLine], ...]  # (step number, finish)
    mean: float  # the recipe's exact mean in Chaos: start item + its steps + the finish
    plan_mean: float
    price_day: str
    prices: tuple[PriceNote, ...]
    outline: tuple[str, ...] = ()  # over LONG steps: the main road, one line a step of it (rule 14)
    finder: tuple[FinderRow, ...] = ()  # over LONG steps (rule 8)
    normalised: tuple[str, ...] = ()  # what the draft was changed by before pricing (rule 10), in words
    catches_cap: int = CATCHES
    signs_cap: int = SIGNS
    flag_names: tuple[tuple[str, str], ...] = ()  # (flag, a player's words for it) of every flag a sign of the recipe names
    searched: tuple[str, ...] = ()  # what the search that found the draft did, in words (`_recipe_search`); () for a draft given by hand
    phases: tuple[Phase, ...] = ()
    start_over: StartOver | None = None
    price_words: str = ""  # where the prices come from, as the route page says it ("league Allflame, fetched 2026-07-31")
    tables: tuple[PhaseTable, ...] = ()  # the looping phases written as one table each (`PhaseTable`)
    restart_wipe: tuple[str, ...] = ()  # what a start over takes where it wipes the item in hand (a given start, #1691, #2176): its orbs;
    # () where a start over buys a new start item
    restart_price: float = math.inf  # a start over's price (the orbs of the wipe, or the start item bought again)
    # the goods the recipe takes in a craft on average, every step, start over and finish counted, as (goods, units), most units first
    # (#2260: the bulk currency to stock, the recipe's own count, not the full plan's); () where the world cannot say what a use takes
    stock: tuple[tuple[str, float], ...] = ()

    def flag_name(self, flag: str) -> str:
        return dict(self.flag_names).get(flag, flag)

    @property
    def over_plan(self) -> float:
        """The price of simplicity: how much dearer the recipe is than the full plan, as a share (0.19 = 19%)."""
        return self.mean / self.plan_mean - 1.0 if self.plan_mean > 0 else 0.0


LONG = 10  # a recipe over this many steps opens with an outline and a finder (rule 14: "over about 10 steps")
TABLE_ROWS = 15  # a looping phase is written as one table only within this many rows (#1816, board line D: the fold's bound of a page a player reads, 15 lines; a setting)
TABLE_SIGNS = 2  # at most this many signs on one row of a table


# ----------------------------------------------------------------------------------------------------------------------------------- walk
# The reach is kept as pairs (step, item state) and NODES: the pairs of one step whose action has one outcome law share one node (their
# routing depends on the step and the outcome looks only), so an action whose law is the same on thousands of items (a reforge, an
# essence) is routed and stored once. The solve is exact on that form (`_solve`).
DONE_LINE, OTHERWISE_LINE, REFUSED_LINE, RESTART_LINE = -1, -2, -3, -4  # a node's line codes; a catch is its number, 0 up


def _key(j, code: int) -> tuple:
    if code >= 0:
        return ("catch", j, code)
    return {DONE_LINE: ("done", j), OTHERWISE_LINE: ("otherwise", j), REFUSED_LINE: ("refused", j), RESTART_LINE: ("restart",)}[code]


class _Node:
    """A node of the reach: its step, its kind ("use", "refused" or "restart") and its edges as arrays (a big reach holds millions:
    R17's hinted plan), the destination pair (-1 for done), the chance and the line's code (`_key` gives the line's key)."""

    __slots__ = ("step", "kind", "dst", "p", "line")

    def __init__(self, step, kind: str, dst, p, line) -> None:
        self.step, self.kind = step, kind
        self.dst = np.asarray(dst, np.int64)
        self.p = np.asarray(p, float)
        self.line = np.asarray(line, np.int32)

    @property
    def edges(self):
        """(destination pair or -1 for done, chance, line key) of each edge."""
        j = self.step
        return [(d, p, _key(j, c)) for d, p, c in zip(self.dst.tolist(), self.p.tolist(), self.line.tolist())]


@dataclass
class _Walk:
    pairs: list  # (step id, state)
    index: dict
    node_of: list  # per pair: its node
    cost: list  # per pair: the price of one use (0 for a refused one)
    nodes: list  # _Node
    looks: dict  # state -> Look (one object a look: items that look alike share it)

    def pair_steps(self) -> np.ndarray:
        """The step id of each pair (-1 for the restart pairs); ids are numbers 0 up."""
        return np.array([j if isinstance(j, int) else -1 for j, _ in self.pairs], np.int64)

    def outcomes(self, j):
        """(state, chance, line key) of every outcome step `j`'s action makes that is not done, node by node (a state may repeat)."""
        for nd in self.nodes:
            if nd.step == j and nd.kind == "use":
                for d, p, c in zip(nd.dst.tolist(), nd.p.tolist(), nd.line.tolist()):
                    if d >= 0:
                        yield self.pairs[d][1], p, _key(j, c)


def _resolve(t: Target, here: int) -> Target:
    return here if t == AGAIN else t


def _route(step: DraftStep, look: Look) -> tuple[Target | None, tuple]:
    to, code = _route_code(step, look)
    return to, _key(step.id, code)


def _route_code(step: DraftStep, look: Look) -> tuple[Target | None, int]:
    for i, c in enumerate(step.catches):
        if all(s.holds(look) for s in c.signs):
            return _resolve(c.to, step.id), i
    if step.otherwise is None:
        return None, OTHERWISE_LINE
    return _resolve(step.otherwise, step.id), OTHERWISE_LINE


def _walk(world: RecipeWorld, draft: RecipeDraft, cap: int = REACH_CAP, by_item: Mapping | None = None, deadline: float | None = None) -> _Walk:
    """The recipe's reach. `by_item` (the search's use only): steps routed item by item, step id -> (item -> target), not by their signs.
    `deadline` (the search's): past it the walk stops, `RecipeRefused` of `TIME_RULE` (no price, no rule broken)."""
    steps = {s.id: s for s in draft.steps}
    by_item = by_item or {}
    w = _Walk([], {}, [], [], [], {})
    node_index: dict = {}
    keep: dict = {}  # law objects by id, kept alive so an id is never reused within a walk

    one_look: dict = {}
    routed: dict = {}  # (step, look) -> (target, line code)

    def look(s):
        lk = w.looks.get(s)
        if lk is None:
            lk = world.look(s)
            lk = w.looks[s] = one_look.setdefault(lk, lk)
        return lk

    def pair(j, s) -> int:
        if j == START_OVER:
            j = ("restart",)
        key = (j, s)
        i = w.index.get(key)
        if i is None:
            if len(w.pairs) >= cap:
                raise RecipeRefused("reach too large", f"the recipe meets over {cap:,} pairs of a step and an item (a setting of the machine)")
            i = w.index[key] = len(w.pairs)
            w.pairs.append(key)
            look(s)
        return i

    pair(draft.start_step, world.start)
    let_go = getattr(world, "let_go", None)  # a plan's world drops the kernels it built now and then (a big reach builds many)
    held0 = _held_mb()  # what the process holds as the walk starts: the walk's own growth is read against it (#2199)
    ceiling = walk_ceiling(held0) if held0 is not None else None
    q = 0
    pace = MemoryPace()
    while q < len(w.pairs):
        j, s = w.pairs[q]
        q += 1
        if let_go is not None and q % LET_GO_EVERY == 0:
            let_go()
        if pace.due():  # every 200 pairs, and by time: one pair's kernel can take half a second (#2274)
            if memory_full():
                from .. import parallel

                raise too_large(parallel.active_memory_net())
            if deadline is not None and time.monotonic() > deadline:  # a walk freed of the kernel count can run for minutes (#2199)
                raise RecipeRefused(TIME_RULE, f"the search's time budget ended while the recipe's reach was walked ({len(w.pairs):,} pairs)")
            held = _held_mb() if ceiling is not None else None
            if held is not None and held > ceiling:
                raise RecipeRefused("reach too large", f"the recipe's reach grew the process from {held0:,.0f} to {held:,.0f} MB in {len(w.pairs):,} "
                                    f"pairs, past the {ceiling:,.0f} MB one walk may fill (a memory guard of the machine: a walk takes at most half "
                                    "the run's memory net, and leaves a fifth of it free)")
        if j == ("restart",):
            k = node_index.get(("restart",))
            if k is None:
                k = node_index[("restart",)] = len(w.nodes)
                w.nodes.append(_Node(j, "restart", [pair(draft.start_step, world.start)], [1.0], [RESTART_LINE]))
            paid = start_over_cost(world, s)
            if paid is None:
                raise no_start_over(world)
            w.node_of.append(k); w.cost.append(paid)
            continue
        if j not in steps:
            raise RecipeRefused("unknown step", f"a line leads to step id {j}, which the draft does not hold")
        st = steps[j]
        got = world.use(s, st.action)
        if got is None:
            if st.refused is None:
                raise RecipeRefused("hidden refusal", f"the game refuses '{st.action}' on an item this step meets, and the step names no line for it (rule 1)", j)
            if st.refused == AGAIN or st.refused == j:
                raise RecipeRefused("refused line to itself", f"the refused line of '{st.action}' leads back to its own step", j)
            w.node_of.append(len(w.nodes)); w.cost.append(0.0)
            w.nodes.append(_Node(j, "refused", [pair(st.refused, s)], [1.0], [REFUSED_LINE]))
            continue
        cost, outs = got
        keep[id(outs)] = outs
        nkey = (j, id(outs))
        k = node_index.get(nkey)
        if k is None:
            tot = sum(p for _, p in outs if p > 0)  # integer weights may pass a float's range: divided as integers
            ds, ps, cs = [], [], []
            for t, p in outs:
                if p <= 0:
                    continue
                ps.append(float(p / tot))
                if world.is_goal(t):
                    ds.append(-1); cs.append(DONE_LINE)
                    continue
                lk = look(t)
                if j in by_item:
                    to, code = by_item[j](t), OTHERWISE_LINE
                else:
                    got_route = routed.get((j, lk))
                    if got_route is None:
                        got_route = routed[(j, lk)] = _route_code(st, lk)
                    to, code = got_route
                if to is None:
                    raise RecipeRefused("outcome with no line", f"an outcome of '{st.action}' matches no catch and the step has no otherwise line (rule 2)", j)
                ds.append(pair(to, t)); cs.append(code)
            k = node_index[nkey] = len(w.nodes)
            w.nodes.append(_Node(j, "use", ds, ps, cs))
        w.node_of.append(k); w.cost.append(float(cost))
    return w


@dataclass
class _Solved:
    V: np.ndarray
    N: np.ndarray  # mean visits of each pair from the start
    Z: np.ndarray  # mean visits of each node
    mean: float


def _solve(w: _Walk) -> _Solved:
    """Exact: V = c + S y with (I - E S) y = E c, S the pairs -> their node, E the nodes -> outcome pairs (chances); the visits by the
    transposed system. The node system is as small as the number of distinct (step, outcome law)."""
    import scipy.sparse as sp  # imported only when a recipe is priced: planning imports no scipy (ADR-0010 amended)
    import scipy.sparse.linalg as spl
    from scipy.sparse.csgraph import breadth_first_order

    if memory_full():  # the solve's arrays and factors are made in single calls no pace can stop: it starts only under the share (#2274)
        from .. import parallel

        raise too_large(parallel.active_memory_net())
    n, nk = len(w.pairs), len(w.nodes)
    done = np.array([bool((nd.dst < 0).any()) for nd in w.nodes], bool)
    keep = [nd.dst >= 0 for nd in w.nodes]
    e_node = np.concatenate([np.full(int(m.sum()), k, np.int64) for k, m in enumerate(keep)] or [np.zeros(0, np.int64)])
    e_dst = np.concatenate([nd.dst[m] for nd, m in zip(w.nodes, keep)] or [np.zeros(0, np.int64)])
    e_p = np.concatenate([nd.p[m] for nd, m in zip(w.nodes, keep)] or [np.zeros(0)])
    del keep
    node_of = np.asarray(w.node_of, np.int64)
    # finishing for certain: every pair must reach done (graph pairs -> nodes -> pairs, walked backwards from done)
    D = n + nk
    src = np.concatenate([np.arange(n), n + e_node, n + np.flatnonzero(done)])
    dst = np.concatenate([n + node_of, e_dst, np.full(int(done.sum()), D)])
    rev = sp.csr_matrix((np.ones(len(src), np.int8), (dst, src)), shape=(D + 1, D + 1))
    can = np.zeros(D + 1, bool)
    can[breadth_first_order(rev, D, return_predecessors=False)] = True
    if not can[:n].all():
        stuck = np.flatnonzero(~can[:n])
        j = w.pairs[int(stuck[0])][0]
        steps = sorted({w.pairs[i][0] for i in stuck.tolist() if isinstance(w.pairs[i][0], int)})
        refused = RecipeRefused("never finishes", f"an item the recipe meets can never be finished by it (it loops without the target; "
                                f"{len(stuck):,} of {n:,} pairs, at {len(steps)} step(s))", j if isinstance(j, int) else None)
        refused.steps = tuple(steps)  # every step an item can be stuck at (the search mends them all at once)
        stuck_looks: dict = defaultdict(set)
        for i in stuck.tolist():
            sj, st = w.pairs[i]
            if isinstance(sj, int):
                stuck_looks[sj].add(w.looks[st])
        refused.looks = dict(stuck_looks)  # per step, the looks of the items stuck there
        raise refused
    S = sp.csr_matrix((np.ones(n), (np.arange(n), node_of)), shape=(n, nk))
    E = sp.csr_matrix((e_p, (e_node, e_dst)), shape=(nk, n))
    C = (sp.identity(nk, format="csr") - (E @ S)).tocsr()
    c = np.asarray(w.cost, float)
    e0 = np.zeros(n); e0[0] = 1.0
    b_value, b_visits = np.asarray(E @ c, float), np.asarray(S.T @ e0, float)
    if nk <= DIRECT_NODES:
        lu = spl.splu(C.tocsc())
        y = lu.solve(b_value)
        Z = lu.solve(b_visits, trans="T")
    else:  # a big reach (R17's hinted plan: 307k nodes): the factors would not fit; an iterative solve to the float's last digits
        y = _iterate(C, b_value)
        Z = _iterate(C.T.tocsr(), b_visits)
    V = c + S @ y
    N = e0 + E.T @ Z
    if nk > DIRECT_NODES:  # an iterated answer is taken only when its two halves agree: the expected uses times the prices give its cost.
        # The check catches an error of one of the two solves (they are independent iterations); an error common to both (the same
        # matrix scaled) passes it, which is why each solve must also reach `RESIDUAL_FLOOR` on its own (`_iterate`).
        by_uses = float(N @ c)
        if not math.isclose(by_uses, float(V[0]), rel_tol=AGREE, abs_tol=1e-9):
            raise RuntimeError(f"the iterated solve of {nk:,} nodes does not agree with itself: {float(V[0]):,.6f} c from the values, "
                               f"{by_uses:,.6f} c from the expected uses (the residual alone does not bound the cost of a chain that cycles long)")
    return _Solved(V, N, Z, float(V[0]))


DIRECT_NODES = 20_000  # up to this many nodes the system is factored (exact); above it, solved by iteration (a cost guard, not a rule)
RESTART_EVERY = 200  # GMRES's Krylov space before a restart
ITERATIONS = 30  # GMRES restarts at most: a recipe whose chain needs more is not priced (RuntimeError: never a price)
RESIDUAL = 1e-9  # the relative residual an iterative answer aims at (and 100 times lower inside), after refinement
AGREE = 1e-6  # an iterated solve's cost from the values and from the expected uses times the prices agree to this share (audit 150)
RESIDUAL_FLOOR = 1e-5  # what is accepted where the float's own floor stops it (a chain whose items cycle long: R17 drafts stop at 1e-6)


def _iterate(A, b: np.ndarray) -> np.ndarray:
    """x with A x = b for A = I - (a substochastic chain), by restarted GMRES with the diagonal as preconditioner (R17's hinted plan,
    307k nodes: 5 s, residual 1e-11; BiCGSTAB broke down on the transposed system), refined while the residual falls; RuntimeError
    where the residual is not reached (the caller gives no price)."""
    import scipy.sparse as sp
    import scipy.sparse.linalg as spl

    if not np.any(b):
        return np.zeros_like(b)
    d = A.diagonal()
    M = sp.diags(np.where(d != 0, 1.0 / d, 1.0))
    scale = float(np.linalg.norm(b))
    x = np.zeros_like(b)
    for _ in range(3):
        r = b - A @ x
        if float(np.linalg.norm(r)) <= RESIDUAL / 100 * scale:
            return x
        dx, info = spl.gmres(A, r, rtol=RESIDUAL / 100, atol=0.0, restart=RESTART_EVERY, maxiter=ITERATIONS, M=M)
        if not np.all(np.isfinite(dx)):
            break
        x = x + dx
        if info != 0:
            break
    r = float(np.linalg.norm(b - A @ x))
    if r <= RESIDUAL_FLOOR * scale:
        return x
    # a chain the diagonal does not tame (a draft whose items cycle long before they finish): an incomplete LU as preconditioner, the
    # settings of R17's route-page flow solve (#2013, cli/_route_flow.py: drop 1e-5, fill 4)
    try:
        ilu = spl.spilu(A.tocsc(), drop_tol=1e-5, fill_factor=4)
    except (RuntimeError, MemoryError) as failed:
        raise RuntimeError(f"the chain of {A.shape[0]:,} nodes was not solved (residual {r / scale:.1e}; no incomplete LU: {failed})") from failed
    P = spl.LinearOperator(A.shape, ilu.solve)
    for _ in range(3):
        rr = b - A @ x
        if float(np.linalg.norm(rr)) <= RESIDUAL / 100 * scale:
            return x
        dx, info = spl.gmres(A, rr, rtol=RESIDUAL / 100, atol=0.0, restart=RESTART_EVERY, maxiter=ITERATIONS, M=P)
        if not np.all(np.isfinite(dx)):
            break
        x = x + dx
    r = float(np.linalg.norm(b - A @ x))
    if r <= RESIDUAL_FLOOR * scale:
        return x
    raise RuntimeError(f"the chain of {A.shape[0]:,} nodes was not solved within {ITERATIONS:,} restarts (residual {r / scale:.1e})")


# ----------------------------------------------------------------------------------------------------------------------------------- rules
def _check_caps(draft: RecipeDraft, catches: int, signs: int) -> None:
    for s in draft.steps:
        if len(s.catches) > catches:
            raise RecipeRefused("too many catches", f"step '{s.action}' has {len(s.catches)} catches; at most {catches} are asked", s.id)
        for c in s.catches:
            if not c.signs:
                raise RecipeRefused("catch with no sign", f"step '{s.action}' has a catch that names nothing (that is the otherwise line)", s.id)
            if len(c.signs) > signs:
                raise RecipeRefused(
                    "too many signs",
                    f"step '{s.action}' has a catch of {len(c.signs)} signs ({len(c.signs)} things to check at once); "
                    f"{signs} {'is' if signs == 1 else 'are'} asked (two signs a catch is a setting the caller asks for)", s.id)


def _check_overlap(draft: RecipeDraft, w: _Walk) -> None:
    """The catches of a step never overlap on an outcome it produces: their order means nothing to the player."""
    for s in draft.steps:
        if len(s.catches) < 2:
            continue
        for lk in {w.looks[t] for t, _, _ in w.outcomes(s.id)}:
            hit = [i for i, c in enumerate(s.catches) if all(g.holds(lk) for g in c.signs)]
            if len(hit) > 1:
                raise RecipeRefused("catches overlap", f"an outcome of '{s.action}' matches {len(hit)} of its catches", s.id)


def _sums(a: np.ndarray, b: np.ndarray, x: np.ndarray):
    """((a, b), sum of x) over the distinct pairs of a and b."""
    if not len(a):
        return []
    pairs, inv = np.unique(np.stack([a, b.astype(np.int64)]), axis=1, return_inverse=True)
    tot = np.bincount(inv.ravel(), weights=x, minlength=pairs.shape[1])
    return [((int(pairs[0, i]), int(pairs[1, i])), float(tot[i])) for i in range(pairs.shape[1])]


def _drop_unused(draft: RecipeDraft, w: _Walk) -> RecipeDraft:
    used = defaultdict(float)
    for nd in w.nodes:
        for c in np.unique(nd.line[nd.p > 0]).tolist():
            used[_key(nd.step, c)] += 1.0
    steps = []
    for s in draft.steps:
        catches = tuple(c for i, c in enumerate(s.catches) if used.get(("catch", s.id, i), 0.0) > 0)
        otherwise = s.otherwise if used.get(("otherwise", s.id), 0.0) > 0 else None
        refused = s.refused if used.get(("refused", s.id), 0.0) > 0 else None
        steps.append(replace(s, catches=catches, otherwise=otherwise, refused=refused))
    return replace(draft, steps=tuple(steps))


def _refused_chain(draft: RecipeDraft, k: int, states: Sequence, world_use) -> Target | None:
    """Where items all refused at step k end up, following refused lines while every one of them is refused there too."""
    seen = set()
    cur: Target = k
    while isinstance(cur, int) and cur not in seen:
        seen.add(cur)
        st = draft.step(cur)
        if not all(world_use(s, st.action) is None for s in states):
            return cur
        if st.refused is None:
            return None
        cur = st.refused
    return cur if cur == START_OVER else None


def _redirect_refused(world: RecipeWorld, draft: RecipeDraft, w: _Walk, catches: int, signs: int) -> tuple[RecipeDraft, list[str]]:
    """Rule 10 of #1816: a line never sends an item to a step whose action the game refuses on it; it points straight at where that
    refusal leads. A line whose items are all refused there is retargeted; a line whose items are refused only in part gets a catch of
    one sign that tells those items apart, where the caps allow it. Same price: a refused use costs nothing and moves the same item."""
    notes: list[str] = []
    steps = {s.id: s for s in draft.steps}
    by_line: dict = defaultdict(dict)
    for j in steps:
        for t, _, key in w.outcomes(j):
            by_line[key][t] = None
    by_line = {k: list(v) for k, v in by_line.items()}
    cache: dict = {}

    def use(s, a):
        k = (s, a)
        if k not in cache:
            cache[k] = world.use(s, a)
        return cache[k]

    for key, states in sorted(by_line.items(), key=lambda kv: repr(kv[0])):
        j = key[1]
        st = steps[j]
        line_to = st.catches[key[2]].to if key[0] == "catch" else st.otherwise
        k = _resolve(line_to, j)
        if not isinstance(k, int):
            continue
        target = steps[k]
        if target.refused is None:
            continue
        refused = [s for s in states if use(s, target.action) is None]
        if not refused:
            continue
        if len(refused) == len(states):
            end = _refused_chain(draft, k, states, use)
            if end is None or end == k:
                continue
            new_to = AGAIN if end == j else end
            if key[0] == "catch":
                cs = list(st.catches); cs[key[2]] = replace(cs[key[2]], to=new_to)
                st = replace(st, catches=tuple(cs))
            else:
                st = replace(st, otherwise=new_to)
            steps[j] = st
            notes.append(f"step id {j}: the line to step id {k} sent only items '{target.action}' cannot take; it now leads to "
                         f"{'this step again' if new_to == AGAIN else new_to if new_to == START_OVER else 'step id ' + str(new_to)}")
            continue
        # refused in part: one sign that tells the refused items from the others, on their looks
        rl = {w.looks[s] for s in refused}
        ok = {w.looks[s] for s in states if use(s, target.action) is not None}
        if rl & ok:
            continue
        end = _refused_chain(draft, k, refused, use)
        if end is None or end == k:
            continue
        end_to = AGAIN if end == j else end
        x = next((g for g in candidate_signs(rl | ok) if all(g.holds(lk) for lk in rl) and not any(g.holds(lk) for lk in ok)), None)
        if x is None:
            continue
        if key[0] == "catch":
            c = st.catches[key[2]]
            nx = x.negation()
            if nx is None or len(c.signs) + 1 > signs or len(st.catches) + 1 > catches:
                continue
            cs = list(st.catches)
            cs[key[2]] = replace(c, signs=c.signs + (nx,))
            cs.insert(key[2] + 1, DraftLine(c.signs + (x,), end_to))
            st = replace(st, catches=tuple(cs))
        else:
            if len(st.catches) + 1 > catches:
                continue
            outs = {w.looks[t] for t, _, _ in w.outcomes(j)}
            over = [c for c in st.catches if any(x.holds(lk) and all(g.holds(lk) for g in c.signs) for lk in outs)]
            new_signs: tuple[Sign, ...] = (x,)
            if over:
                if len(over) != 1 or len(over[0].signs) != 1 or over[0].signs[0].negation() is None or signs < 2:
                    continue
                new_signs = (x, over[0].signs[0].negation())
            st = replace(st, catches=st.catches + (DraftLine(new_signs, end_to),))
        steps[j] = st
        notes.append(f"step id {j}: the items '{target.action}' cannot take now leave by their own catch to "
                     f"{'this step again' if end_to == AGAIN else end_to if end_to == START_OVER else 'step id ' + str(end_to)}")
    return replace(draft, steps=tuple(steps[s.id] for s in draft.steps)), notes


def _entering_states(w: _Walk) -> dict:
    out = defaultdict(set)
    for (j, s) in w.pairs:
        if isinstance(j, int):
            out[j].add(s)
    return out


def _arrivals(draft: RecipeDraft, w: _Walk, refused: bool = True) -> dict:
    """Per step id: the states that arrive from outside it (the start, another step's line, and a refused line unless `refused` is
    False)."""
    out = defaultdict(set)
    out[draft.start_step].add(w.pairs[0][1])
    pstep = w.pair_steps()
    for nd in w.nodes:
        j = nd.step
        if not isinstance(j, int):
            continue
        to = np.where(nd.dst >= 0, pstep[np.maximum(nd.dst, 0)], -1)
        m = (to >= 0) & (to != j)
        if not refused:
            m &= nd.line != REFUSED_LINE
        for d in nd.dst[m].tolist():
            k, t = w.pairs[d]
            out[k].add(t)
    return out


def _held_on_entry(w: _Walk, states: Mapping, j: int) -> set[int]:
    """The wanted mods (leaf numbers) present, at any tier, on every item entering step `j`."""
    looks = [w.looks[s] for s in states.get(j, ())]
    if not looks:
        return set()
    return {leaf for leaf in range(min(len(lk.status) for lk in looks)) if all(lk.status[leaf] >= 1 for lk in looks)}


def _check_relies(draft: RecipeDraft, w: _Walk) -> None:
    """Rule 4: a line names every wanted mod the next step relies on. A wanted mod that every item in the next step holds and that the
    action does not leave on every item it makes must be named by the line (a catch's own signs, or what an otherwise line tells), unless
    it was on every item entering the step: the player held it before the action and sees it still there (#2135, H103). A mod the action
    may have ADDED, or one only some entering items held, must still be named (the 3 Dec case: an Exalted Orb may add the mod the next
    step stands on, and the line has to say it)."""
    states = _entering_states(w)
    steps = {s.id: s for s in draft.steps}
    for j, st in steps.items():
        outs = {w.looks[t] for t, _, _ in w.outcomes(j)}
        if not outs:
            continue
        kept = _held_on_entry(w, states, j)
        lines = [(c.signs, c.to) for c in st.catches]
        if st.otherwise is not None:
            seen, _ = known_after([c.signs for c in st.catches])
            lines.append((seen, st.otherwise))
        for named, to in lines:
            k = _resolve(to, j)
            if not isinstance(k, int) or k == j:
                continue
            there = [w.looks[s] for s in states.get(k, ())]
            if not there:
                continue
            for leaf in range(len(there[0].status)):
                need = Sign(MOD, leaf=leaf, state="present")
                if leaf in kept:
                    continue
                if all(need.holds(lk) for lk in there) and not all(need.holds(lk) for lk in outs) and not implied(need, named):
                    raise RecipeRefused("catch does not name a mod", f"the line of '{st.action}' to '{steps[k].action}' does not name wanted mod {leaf + 1}, "
                                        "which every item there holds, the action does not always leave, and was not on every item entering (rule 4)", j)


def _check_stay(draft: RecipeDraft, w: _Walk, world_use) -> None:
    """Rule 7: a stay line is not narrower than the items that enter the step: an outcome that looks exactly like an item that entered the
    step by a line of another step or as the start item stays in the step when the step has a way to stay. Where an outcome goes is
    where it ends up: through the refused lines of the steps it is sent to (an item every next action refuses comes back for nothing).
    An item that comes back because another step's action was refused on it is not one the step was meant for, and is not counted. Judged
    on the draft as given, before rule 10 points its lines past the refusals (same items, same places)."""
    arr = _arrivals(draft, w, refused=False)
    steps = {s.id: s for s in draft.steps}

    def ends(t, k):
        seen = set()
        while isinstance(k, int) and k not in seen and world_use(t, steps[k].action) is None and steps[k].refused is not None:
            seen.add(k)
            k = _resolve(steps[k].refused, k)
        return k

    for st in draft.steps:
        stays = st.otherwise == AGAIN or any(c.to == AGAIN for c in st.catches)
        if not stays:
            continue
        enter = {w.looks[s] for s in arr.get(st.id, ())}
        for t, _, key in w.outcomes(st.id):
            if w.looks[t] not in enter:
                continue
            to = st.catches[key[2]].to if key[0] == "catch" else st.otherwise
            k = _resolve(to, st.id)
            if k != st.id and ends(t, k) != st.id:
                raise RecipeRefused("stay line narrower than the items that enter",
                                    f"'{st.action}' sends away an item that looks exactly like one it takes in (rule 7)", st.id)


# ----------------------------------------------------------------------------------------------------------------------------------- entry
def short_recipe(world: RecipeWorld, draft: RecipeDraft, *, catches: int = CATCHES, signs: int = SIGNS, reach_cap: int = REACH_CAP,
                 deadline: float | None = None) -> ShortRecipe:
    """The short recipe `draft` describes, run in `world`, priced exactly on its own reach; raises `RecipeRefused` for a draft that breaks
    a rule (see the module text). `deadline` (a `time.monotonic` reading, the search's use) ends a walk still running past it: the draft
    gets no price (`TIME_RULE`), it breaks no rule."""
    if hasattr(world, "abstraction") and hasattr(world, "offers"):  # a finished Plan
        from ._recipe_plan import plan_world

        world = plan_world(world)
    _check_caps(draft, catches, signs)
    if len({st.id for st in draft.steps}) != len(draft.steps):
        raise RecipeRefused("step twice", "the draft names one step id twice")
    if any(st.id < 0 for st in draft.steps):
        raise RecipeRefused("step id", "a step id is a number from 0 up")
    w = _walk(world, draft, reach_cap, deadline=deadline)
    _check_overlap(draft, w)
    first = _solve(w)
    before = first.mean
    draft = _drop_unused(draft, w)
    w = _walk(world, draft, reach_cap, deadline=deadline)  # the line keys of the walk count the catches that are left
    cache: dict = {}

    def use(s, a):
        k = (s, a)
        if k not in cache:
            cache[k] = world.use(s, a)
        return cache[k]

    _check_stay(draft, w, use)

    notes: list[str] = []
    for _ in range(4):
        new, got = _redirect_refused(world, draft, w, catches, signs)
        if not got:
            break
        notes += got
        draft = new
        w = _walk(world, draft, reach_cap, deadline=deadline)
        draft = _drop_unused(draft, w)
    w = _walk(world, draft, reach_cap, deadline=deadline)
    # the same routing walks to the same pairs and nodes in the same order: without a change of rule 10, the first solve stands
    solved = first if not notes and len(w.pairs) == len(first.V) else _solve(w)
    exact = len(w.nodes) <= DIRECT_NODES  # an iterated solve is good to about 1e-9 of its residual, not to the last digit
    if not (math.isfinite(solved.mean) and math.isclose(solved.mean, before, rel_tol=1e-9 if exact else 1e-4, abs_tol=1e-9)):
        raise RecipeRefused("price not kept", f"bringing the draft to rule 10 moved its price ({before!r} -> {solved.mean!r}): a fault of this code")
    _check_caps(draft, catches, signs)
    _check_overlap(draft, w)
    _check_relies(draft, w)
    return _build(world, draft, w, solved, notes, catches, signs)


MAX_OVER = 0.25  # a recipe dearer than the full plan by more than this share is not offered as the short recipe (#1816; a setting)
NOT_SEARCHED = "none has been looked for on this target yet"  # no draft and a world the search cannot read (no plan in it)
# a plan that holds no recipe (`Plan.recipe` None, `held_recipe`): saved before the recipe was searched with its plan (#2261), or made by a run
# whose setting asks for none (`PlanSettings.recipe_share`)
NOT_KEPT = "none was searched when this plan was made (it was saved before the planner kept a recipe with its plan, or its run asked for none)"


@dataclass(frozen=True)
class NoShortRecipe:
    """The plan has no short recipe, and why, in a player's words: shown beside the full plan, which is then the plan to follow (OR-59's
    label stays the plan's). `rule` names the rule a draft broke (None when no draft was given or it was too dear); `over_plan` is the
    share a too-dear recipe cost above the plan (None otherwise); `searched` what the search did, in words."""

    reason: str
    plan_mean: float
    rule: str | None = None
    over_plan: float | None = None
    searched: tuple[str, ...] = ()


def held_recipe(plan) -> ShortRecipe | NoShortRecipe:
    """The short recipe a plan holds (`Plan.recipe`, searched in the run that made it, #2261), or `NoShortRecipe` with its reason: the
    search's own, or `NOT_KEPT` for a plan that holds none. Searches nothing."""
    kept = getattr(plan, "recipe", None)
    if isinstance(kept, (ShortRecipe, NoShortRecipe)):
        return kept
    return NoShortRecipe(NOT_KEPT, float(plan.craft_mean + plan.start_price.chaos))


def recipe_beside(world, draft: RecipeDraft | None = None, *, catches: int = CATCHES, signs: int = SIGNS, max_over: float = MAX_OVER,
                  reach_cap: int = REACH_CAP, seconds: float | None = None, memory_mb: float | None = None) -> ShortRecipe | NoShortRecipe:
    """What the planner gives beside a finished plan: its short recipe, or `NoShortRecipe` with the reason (a rule the draft breaks, a
    recipe dearer than the plan by more than `max_over`, or a search that found none). With no draft, the recipe is searched for
    (`_recipe_search.find_recipe`, within `seconds`, a setting of the machine). `memory_mb` is the run's memory limit (a setting, OR-40;
    None keeps the net the caller set): a plan whose recipe does not fit it gets `NoShortRecipe` "too large for the memory limit".
    Never raises for a draft; many plans have no short recipe."""
    if memory_mb is not None:
        from .. import parallel

        with parallel.memory_net(memory_mb):
            return recipe_beside(world, draft, catches=catches, signs=signs, max_over=max_over, reach_cap=reach_cap, seconds=seconds)
    if hasattr(world, "abstraction") and hasattr(world, "offers"):
        from ._recipe_plan import plan_world

        world = plan_world(world)
    plan_mean = float(world.plan_mean)
    if draft is None:
        if not (hasattr(world, "plan_action") and hasattr(world, "plan_value")):
            return NoShortRecipe(NOT_SEARCHED, plan_mean)
        from ._recipe_search import SECONDS, find_recipe

        found, _ = find_recipe(world, catches=catches, signs=signs, max_over=max_over, reach_cap=reach_cap,
                               seconds=SECONDS if seconds is None else seconds)
        return found
    try:
        r = short_recipe(world, draft, catches=catches, signs=signs, reach_cap=reach_cap)
    except RecipeTooLarge as large:
        return NoShortRecipe(large.words, plan_mean, MEMORY_RULE)
    except RecipeRefused as refused:
        return NoShortRecipe(f"the draft breaks a rule of the short recipe: {refused.words}", plan_mean, refused.rule)
    if r.over_plan > max_over:
        return NoShortRecipe(f"the shortest recipe found costs {r.mean:,.2f} c, {100 * r.over_plan:.1f}% over the full plan; "
                             f"a short recipe is offered only within {100 * max_over:.0f}%", plan_mean, None, r.over_plan)
    return r


def _lines_of(st: DraftStep) -> list[Target | None]:
    return [c.to for c in st.catches] + [st.otherwise, st.refused]


def _wipe(draft: RecipeDraft, looks_in: Mapping, reached: set) -> tuple[frozenset, int] | None:
    """A wipe of the recipe (#2135 g), or None: a step k other than the start step that holds the start step's items (the same signs on
    every item entering it) and routes them by the same lines, entered only from steps that do one action and go to k for certain. Those
    steps and k only start the item over: (the entering steps, k)."""
    steps = {s.id: s for s in draft.steps}
    start = steps[draft.start_step]

    def norm(t: Target | None, at: int):
        r = _resolve(t, at) if t is not None else None
        return "self" if r in (at, start.id) else r

    def lines(st: DraftStep):
        return (tuple((c.signs, norm(c.to, st.id)) for c in st.catches), norm(st.otherwise, st.id), norm(st.refused, st.id))

    for k in sorted(reached):
        if k == start.id or lines(steps[k]) != lines(start):
            continue
        senders = {j for j in reached if j != k and any(_resolve(t, j) == k for t in _lines_of(steps[j]) if t is not None)}
        if not senders or any(steps[j].catches or steps[j].refused is not None or _resolve(steps[j].otherwise, j) != k for j in senders):
            continue
        if len({steps[j].action for j in senders}) != 1:  # one start over is one action then k's: senders of two actions are two ways, not one
            continue
        bought = Sign(FLAG, value="unopened")  # the start item's mark "as bought": not a sign of the item the start step rolls
        if start.id in senders or [g for g in signs_of_looks(looks_in[k]) if g != bought] != [g for g in signs_of_looks(looks_in[start.id]) if g != bought]:
            continue
        return frozenset(senders), k
    return None


def _dominators(nodes: Sequence, preds: Mapping, root) -> dict:
    dom = {n: set(nodes) for n in nodes}
    dom[root] = {root}
    changed = True
    while changed:
        changed = False
        for n in nodes:
            if n == root:
                continue
            ps = [dom[p] for p in preds.get(n, ()) if p in dom]
            new = {n} | (set.intersection(*ps) if ps else set())
            if new != dom[n]:
                dom[n], changed = new, True
    return dom


def _said_as(signs: tuple[Sign, ...], took: set, outs: set, entering: Sequence[Look] = ()) -> tuple[Sign, ...]:
    """One wanted mod at its tier, or present, that holds on exactly the looks `took` among `outs` (#2135 h), where `signs` is no such sign
    and not the loss of a mod every entering item held (that reads "X is gone", which a player sees as well)."""
    if len(signs) == 1 and signs[0].kind == MOD and signs[0].state in ("pass", "present"):
        return ()
    if len(signs) == 1 and signs[0].kind == MOD and signs[0].state == "absent" and entering and all(
            signs[0].leaf < len(lk.status) and lk.status[signs[0].leaf] >= 1 for lk in entering):
        return ()
    if not took:
        return ()
    n_leaf = min((len(lk.status) for lk in outs), default=0)
    for state in ("pass", "present"):
        for leaf in range(n_leaf):
            g = Sign(MOD, leaf=leaf, state=state)
            if all(g.holds(lk) for lk in took) and not any(g.holds(lk) for lk in outs - took):
                return (g,)
    return ()


def _slot_change(signs: tuple[Sign, ...], took: set, entering: Sequence[Look], outs: set) -> tuple[str, int] | tuple:
    """("prefix" or "suffix", +1 or -1) where the one sign is a count of open slots that every item on the line has one more (a mod of that
    side went) or one fewer (one came) than every entering item, on a step whose every outcome has exactly one mod fewer (an Annulment)
    or one more (an Exalted Orb) than every entering item, all of one rarity; () otherwise (an Alteration rolls the item anew)."""
    if len(signs) != 1 or signs[0].kind not in (OPEN_PREFIXES, OPEN_SUFFIXES) or signs[0].op != "=" or not took or not entering:
        return ()
    get = (lambda lk: lk.open_prefixes) if signs[0].kind == OPEN_PREFIXES else (lambda lk: lk.open_suffixes)
    if len({lk.rarity for lk in outs} | {lk.rarity for lk in entering}) != 1 or len({get(lk) for lk in entering}) != 1:
        return ()
    total = {lk.open_prefixes + lk.open_suffixes for lk in entering}
    moved = {lk.open_prefixes + lk.open_suffixes for lk in outs}
    if len(total) != 1 or len(moved) != 1 or abs(next(iter(moved)) - next(iter(total))) != 1:
        return ()
    move = signs[0].n - get(entering[0])
    if move not in (1, -1) or any(get(lk) != signs[0].n for lk in took):
        return ()
    return ("prefix" if signs[0].kind == OPEN_PREFIXES else "suffix", move)


def _then_has(took: set, entering: Sequence[Look], said: Sequence[Sign]) -> tuple[Sign, ...]:
    """The wanted mods every look of `took` holds that not every entering look held, at their tier where they all are (#2135)."""
    if not took or not entering:
        return ()
    out = []
    for leaf in range(min(len(lk.status) for lk in took)):
        vs = {lk.status[leaf] for lk in took}
        before = {lk.status[leaf] for lk in entering if leaf < len(lk.status)}
        if vs == {2} and before != {2}:
            g = Sign(MOD, leaf=leaf, state="pass")
        elif 0 not in vs and 0 in before:
            g = Sign(MOD, leaf=leaf, state="present")
        else:
            continue
        if not implied(g, said):
            out.append(g)
    return tuple(out)


def _lost(took: set, entering: Sequence[Look], said: Sequence[Sign]) -> tuple[Sign, ...]:
    """The wanted mods every entering look held, at any tier, that no look of `took` holds: the action took them (#2135 a)."""
    if not took or not entering:
        return ()
    out = []
    for leaf in range(min(len(lk.status) for lk in entering)):
        if all(lk.status[leaf] >= 1 for lk in entering) and all(lk.status[leaf] == 0 for lk in took):
            g = Sign(MOD, leaf=leaf, state="absent")
            if not implied(g, said):
                out.append(g)
    return tuple(out)


def _fits(holds: Sequence[Sign], statuses: Mapping, look: Look) -> bool:
    if any(leaf < len(look.status) and look.status[leaf] not in vs for leaf, vs in statuses.items()):
        return False
    return all(g.holds(look) for g in holds if g.kind != MOD)


def _finder(rows: list[tuple[int, str, list[Look], tuple[int, ...], bool]]) -> tuple[FinderRow, ...]:
    """Rule 8 and 14, with rows that cannot both fit one item (#2135 e): each wanted mod said by the exact states the row's items hold it in;
    where an item of another row still fits, one sign more that tells the two apart, else the two rows named as a tie."""
    base = []
    for number, action, looks, came, wiped in rows:
        holds = signs_of_looks(looks)
        statuses = {}
        for leaf in range(min((len(lk.status) for lk in looks), default=0)):
            vs = frozenset(lk.status[leaf] for lk in looks)
            if len(vs) < 3:
                statuses[leaf] = vs
        base.append((number, action, looks, came, wiped, holds, statuses))
    out = []
    for number, action, looks, came, wiped, holds, statuses in base:
        apart: list[Sign] = []
        ties = []
        mine = set(looks)
        for other in base:
            if other[0] == number:
                continue
            fit = [lk for lk in other[2] if _fits(tuple(holds) + tuple(apart), statuses, lk)]
            if not fit:
                continue
            if mine & set(fit):  # the same look enters both steps: no sign tells them apart
                ties.append(other[0])
                continue
            left = set(fit)
            cands = [g for g in candidate_signs(list(looks) + fit) if all(g.holds(lk) for lk in looks)]
            added: list[Sign] = []
            while left and len(added) < 3:  # the fewest signs true on every item of this row that, together, leave out every one of the other's
                best = max(cands, key=lambda g: sum(not g.holds(lk) for lk in left), default=None)
                if best is None or not any(not best.holds(lk) for lk in left):
                    break
                added.append(best)
                left = {lk for lk in left if best.holds(lk)}
            if left:
                ties.append(other[0])
            else:
                apart += [g for g in added if g not in apart]
        rarity = next((g.value for g in holds if g.kind == RARITY), "any")
        either = [leaf for leaf, vs in statuses.items() if vs == frozenset({0, 2})]
        one_of = len(either) >= 2 and all(sum(lk.status[leaf] == 2 for leaf in either) == 1 for lk in looks)
        out.append(FinderRow(number, action, holds, rarity, came, tuple((leaf, tuple(sorted(vs))) for leaf, vs in sorted(statuses.items())),
                             tuple(apart), tuple(sorted(ties)), wiped, one_of))
    return tuple(out)


def _build(world: RecipeWorld, draft: RecipeDraft, w: _Walk, solved: _Solved, notes: list[str], catches: int, signs: int) -> ShortRecipe:
    steps = {s.id: s for s in draft.steps}
    # breadth first from the start, by the order of the lines: the order within a phase
    bfs: list[int] = []
    q = deque([draft.start_step])
    while q:
        j = q.popleft()
        if j in bfs or j not in steps:
            continue
        bfs.append(j)
        for t in _lines_of(steps[j]):
            if isinstance(t, int):
                q.append(t)
    reached = {p[0] for p in w.pairs if isinstance(p[0], int)}
    bfs = [j for j in bfs if j in reached]
    N = solved.N
    uses = defaultdict(float); spend = defaultdict(float); refused_times = defaultdict(float)
    refused_at = defaultdict(lambda: defaultdict(float))  # per step: the items refused there, with their visits a craft
    line_flow = defaultdict(float); done_flow = defaultdict(float); entries = defaultdict(float)
    arrivals = defaultdict(lambda: defaultdict(float))
    arrivals[draft.start_step][("start", None)] += 1.0
    for i, (j, s) in enumerate(w.pairs):
        if not isinstance(j, int):
            continue
        n = float(N[i])
        if w.nodes[w.node_of[i]].kind == "refused":
            refused_times[j] += n
            refused_at[j][s] += n
        else:
            uses[j] += n
            spend[j] += n * w.cost[i]
    pstep = w.pair_steps()
    for k, nd in enumerate(w.nodes):
        j = nd.step
        if not isinstance(j, int):
            continue
        z = float(solved.Z[k])
        f = z * nd.p
        done = nd.dst < 0
        done_flow[j] += float(f[done].sum())
        rest = ~done
        dst, code, f = nd.dst[rest], nd.line[rest], f[rest]
        for c in np.unique(code).tolist():
            line_flow[_key(j, c)] += float(f[code == c].sum())
        to = pstep[dst]
        away = (to >= 0) & (to != j)
        for (kk, c), x in _sums(to[away], code[away], f[away]):
            key = _key(j, c)
            arrivals[kk][(key[0], j, key[2] if key[0] == "catch" else None)] += x
    entries[draft.start_step] += 1.0
    for k, arr in arrivals.items():
        for a, f in arr.items():
            if a[0] != "start":
                entries[k] += f
    states = _entering_states(w)
    looks_in = {j: [w.looks[s] for s in states[j]] for j in reached}

    # a wipe folded into one "start over with this item" line (#2135 g)
    wiped = _wipe(draft, looks_in, reached)
    folded: set = set()
    start_over = None
    if wiped is not None:
        senders, k = wiped
        folded = set(senders) | {k}
        acts = tuple(dict.fromkeys([steps[j].action for j in sorted(senders)] + [steps[k].action]))
        n_over = sum(uses[j] for j in senders)
        start_over = StartOver(acts, sum(spend[j] for j in folded) / n_over if n_over else 0.0, n_over, sum(spend[j] for j in folded), 0)
    live = [j for j in bfs if j not in folded]
    goes_to = {j: [t for t in (_resolve(x, j) for x in _lines_of(steps[j]) if x is not None) if isinstance(t, int) and t in live and t != j]
               for j in live}

    # phases (#2135 g): the road is every step all finished items pass through; each step joins the phase of the last road step before it
    DONE_NODE = "done"
    preds: dict = defaultdict(set)
    for j in live:
        for t in goes_to[j]:
            preds[t].add(j)
        if done_flow[j] > 0:
            preds[DONE_NODE].add(j)
    dom = _dominators(live + [DONE_NODE], preds, draft.start_step)
    road = sorted(dom[DONE_NODE] - {DONE_NODE}, key=lambda j: len(dom[j])) or [draft.start_step]
    head = {j: max((r for r in dom[j] if r in road), key=lambda r: len(dom[r]), default=draft.start_step) for j in live}
    groups = [[j for j in live if head[j] == r] for r in road]
    merged: list[list[int]] = []
    for g in groups:  # the road's last steps with nothing beside them: one linear phase
        single = len(g) == 1 and g[0] not in goes_to.get(g[0], ()) and steps[g[0]].otherwise != AGAIN and not any(c.to == AGAIN for c in steps[g[0]].catches)
        if single and merged and merged[-1][-1] == "linear":
            merged[-1].insert(-1, g[0])
        else:
            merged.append(g + (["linear"] if single else []))
    groups = [[j for j in g if j != "linear"] for g in merged]
    flow_to: dict = defaultdict(float)  # the items a craft that go from one step to another, by the lines between them
    for j in live:
        st = steps[j]
        for i, c in enumerate(st.catches):
            flow_to[(j, _resolve(c.to, j))] += line_flow[("catch", j, i)]
        if st.otherwise is not None:
            flow_to[(j, _resolve(st.otherwise, j))] += line_flow[("otherwise", j)]
    played: list[list[int]] = []
    for g in groups:  # within a phase: breadth first from its first step, by the order of the lines
        members, seen, qq = set(g), [], deque([g[0]])
        while qq:
            j = qq.popleft()
            if j in seen or j not in members:
                continue
            seen.append(j)
            qq.extend(sorted((t for t in goes_to[j] if t in members), key=lambda t: -flow_to[(j, t)]))  # the most travelled line first: play order
        played.append(seen + [j for j in bfs if j in members and j not in seen])
    common_order = [j for g in played for j in g if uses[j] >= RARE_STEP_USES] + [j for g in played for j in g if uses[j] < RARE_STEP_USES]
    num = {j: i + 1 for i, j in enumerate(common_order)}
    phase_of = {j: i + 1 for i, g in enumerate(played) for j in g}
    if start_over is not None:
        start_over = replace(start_over, then=num[draft.start_step])
    done_to = f"step {len(common_order) + 1}" if world.finish else DONE

    def to_of(t: Target | None, here: int):
        if t is None:
            return None
        t = _resolve(t, here)
        if t == here:
            return AGAIN
        if t in folded:
            return WIPE
        return t if t == START_OVER else num.get(t, t)

    out_steps = []
    for j in common_order:
        st = steps[j]
        u = uses[j]
        outs_by: dict = defaultdict(set)
        for t, _, key in w.outcomes(j):
            outs_by[key].add(w.looks[t])
        outs = set().union(*outs_by.values()) if outs_by else set()
        cs = []
        for i, c in enumerate(st.catches):
            took = outs_by.get(("catch", j, i), set())
            said = _said_as(c.signs, took, outs, looks_in[j])
            cs.append(Catch(c.signs, to_of(c.to, j), line_flow[("catch", j, i)] / u if u else 0.0, said,
                            _then_has(took, looks_in[j], tuple(c.signs) + said), () if said else _slot_change(c.signs, took, looks_in[j], outs),
                            _lost(took, looks_in[j], tuple(c.signs) + said)))
        ow = None
        if st.otherwise is not None:
            seen, not_all = known_after([c.signs for c in st.catches])
            made = signs_of_looks(list(outs))  # true on everything the action makes: not news
            took = outs_by.get(("otherwise", j), set())
            common = tuple(g for g in signs_of_looks(list(took)) if g not in made and not implied(g, seen))
            ow = Otherwise(to_of(st.otherwise, j), line_flow[("otherwise", j)] / u if u else 0.0, seen, not_all, common,
                           _then_has(took, looks_in[j], tuple(seen) + (common if not_all else ())),
                           _lost(took, looks_in[j], tuple(seen) + (common if not_all else ())))
        rf = None if st.refused is None else Refused(to_of(st.refused, j), refused_times[j], _refusal_reasons(world, st.action, refused_at[j]))
        arr = []
        for a, f in sorted(arrivals[j].items(), key=lambda kv: -kv[1]):
            if a[0] == "start":
                arr.append(Arrival("start", None, (), f))
            elif a[1] in folded:
                arr.append(Arrival("start over", None, (), f))
            elif a[0] == "catch":
                arr.append(Arrival("catch", num.get(a[1]), steps[a[1]].catches[a[2]].signs, f))
            else:
                arr.append(Arrival(a[0], num.get(a[1]), (), f))
        needs = getattr(world, "needs", None)
        out_steps.append(RecipeStep(
            number=num[j], action=st.action, price=spend[j] / u if u else 0.0, guarantee=world.guarantee(st.action),
            entering=signs_of_looks(looks_in[j]), arrivals=tuple(arr),
            done_chance=done_flow[j] / u if u else 0.0, done_to=done_to, catches=tuple(cs), otherwise=ow, refused=rf,
            uses=u, entries=entries[j], cost=spend[j], needs=needs(st.action) if needs is not None else "", phase=phase_of[j]))
    finish_cost = sum(f.cost for f in world.finish)
    mean = solved.mean + float(world.start_price) + finish_cost
    phases = []
    for i, g in enumerate(played):
        nxt = played[i + 1][0] if i + 1 < len(played) else None
        now = signs_of_looks(looks_in[g[0]])
        if nxt is not None:
            makes = tuple(x for x in signs_of_looks(looks_in[nxt]) if not implied(x, now))
        else:
            makes = tuple(Sign(MOD, leaf=leaf, state="pass") for leaf in range(len(world.wanted)) if not implied(Sign(MOD, leaf=leaf, state="pass"), now))
        members = set(g)
        loops = any(t in members and num[t] <= num[j] for j in g for t in goes_to[j]) or any(
            steps[j].otherwise == AGAIN or any(c.to == AGAIN for c in steps[j].catches) for j in g)
        acts = tuple(dict.fromkeys(steps[j].action for j in sorted(g, key=lambda j: num[j])))
        phases.append(Phase(i + 1, tuple(sorted(num[j] for j in g)), makes, loops, acts, nxt is None))
    tables = []
    lines_of = {j: len(steps[j].catches) + (steps[j].otherwise is not None) for j in steps}
    for ph, g in zip(phases, played):
        # a long recipe's looping phase of three steps or more (where its steps send the item back and forth: a graph, #2137) is
        # written as a table when that takes fewer rows than its steps have lines
        taken = {j for tb in tables for j in tb.members}
        if len(phases) > 1 and len(out_steps) + len(world.finish) > LONG and ph.loops and len(g) >= 3 and not taken & set(g):
            grown = list(g)
            tb = _phase_table(ph.number, grown, steps, w, solved, to_of, num)
            # a step the table leaves to whose every line leads back into the table (or to a start over) is one more row of it, not a
            # step of its own: the player who takes it looks at the item again as after any other row (the table must stay a table)
            id_of = {n: j for j, n in num.items()}
            while tb is not None:
                for r in tb.rows:
                    k = id_of.get(r.to) if isinstance(r.to, int) else None
                    if k is None or k in grown or k in taken:
                        continue
                    tos = [_resolve(x, k) for x in _lines_of(steps[k]) if x is not None]
                    if tos and all(t in grown or t == k or t == START_OVER or t in folded for t in tos):
                        bigger = _phase_table(ph.number, grown + [k], steps, w, solved, to_of, num)
                        if bigger is not None:
                            grown.append(k); tb = bigger
                            break
                else:
                    break
            if tb is not None and len(tb.rows) < sum(lines_of[j] for j in grown):
                tables.append(tb)
    outline: tuple[str, ...] = ()
    finder: tuple[FinderRow, ...] = ()
    if len(out_steps) + len(world.finish) > LONG:
        outline = _outline(out_steps, world.finish)
        rows = []
        for s in out_steps:
            j = common_order[s.number - 1]
            came = tuple(sorted({a.step for a in s.arrivals if a.step is not None}))
            rows.append((s.number, s.action, looks_in[j], came, any(a.source == "start over" for a in s.arrivals)))
        finder = _finder(rows)
    flags = sorted({g.value for st in out_steps for g in _all_signs(st) if g.kind == FLAG})
    stock = _stock(world, out_steps, start_over)
    priced = [s.action for s in out_steps] + ([a for a in start_over.actions] if start_over else [])
    return ShortRecipe(
        flag_names=tuple((f, world.flag_words(f)) for f in flags),
        start=world.start_item, wanted=_wanted_of(world, [st.action for st in draft.steps]), steps=tuple(out_steps),
        finish=tuple((len(common_order) + 1 + i, f) for i, f in enumerate(world.finish)), mean=mean, plan_mean=float(world.plan_mean),
        price_day=world.price_day, prices=world.prices_of(priced + [f.action for f in world.finish]), outline=outline, finder=finder,
        normalised=tuple(notes), catches_cap=catches, signs_cap=signs, phases=tuple(phases), start_over=start_over,
        price_words=str(getattr(world, "price_words", "") or ""), tables=tuple(tables),
        restart_wipe=tuple(getattr(world, "restart_wipe", ()) or ()), restart_price=float(world.restart_price), stock=stock)


REASON_ITEMS = 24  # the refused items of a step whose reasons are asked, the most visited first (a bound of the work, not of the reasons)


def _refusal_reasons(world: RecipeWorld, action: str, refused: Mapping) -> tuple[str, ...]:
    """Why the game refuses `action` on the items a step meets and refuses (`refused`: item -> visits a craft), in the action's own words
    (`world.refusal`), each said once, the most visited first; () where the world cannot say."""
    refusal = getattr(world, "refusal", None)
    if refusal is None or not refused:
        return ()
    weight: dict[str, float] = {}
    for state, n in sorted(refused.items(), key=lambda kv: -kv[1])[:REASON_ITEMS]:
        why = refusal(state, action)
        if why:
            weight[why] = weight.get(why, 0.0) + n
    return tuple(sorted(weight, key=lambda why: -weight[why]))


def _stock(world: RecipeWorld, steps: Sequence[RecipeStep], start_over: StartOver | None) -> tuple[tuple[str, float], ...]:
    """The goods the recipe takes in a craft on average (`ShortRecipe.stock`): each step's uses, each start over and each finish's uses
    times what one use takes (`parts_of`, the world's); () where the world does not say what a use takes."""
    parts_of = getattr(world, "parts_of", None)
    if parts_of is None:
        return ()
    units: dict[str, float] = {}

    def add(action: str, uses: float) -> None:
        for goods, count in parts_of(action):
            units[goods] = units.get(goods, 0.0) + count * uses

    for s in steps:
        add(s.action, s.uses)
    if start_over is not None:
        for action in start_over.actions:
            add(action, start_over.uses)
    for f in world.finish:
        add(f.action, f.uses)
    return tuple(sorted(((g, u) for g, u in units.items() if u > 0), key=lambda gu: -gu[1]))


def _phase_table(number: int, g: Sequence[int], steps: Mapping, w: _Walk, solved: _Solved, to_of, num: Mapping) -> PhaseTable | None:
    """The looping phase of draft steps `g` as one table, or None where the recipe does not route its items by look alone.

    Every item a step of the phase makes, and every item a line from outside brings in, is labelled by what happens to it next: the
    action of the step it goes to (inside the phase) or where it leaves to. The phase is a table when each look has one label: then
    "look at the item, do what its row says" walks exactly the recipe's own reach, at its price. The rows are found greedily: each row the
    conjunction of at most `TABLE_SIGNS` signs that fits only items of one label and the most items a craft among those not yet taken; the
    last row is "otherwise". A phase that needs more than `TABLE_ROWS` rows, or holds a refused line, stays as steps."""
    members = set(g)
    label: dict = {}
    weight: dict = defaultdict(float)
    leave: list = []

    def put(lk, lab) -> bool:
        return label.setdefault(lk, lab) == lab

    j0, s0 = w.pairs[0]
    for kk, t in w.pairs:  # every item a step of the phase meets, however it came there (a line, a refused line, the start)
        if isinstance(kk, int) and kk in members and not put(w.looks[t], ("do", steps[kk].action)):
            return None
    for k, nd in enumerate(w.nodes):
        j = nd.step
        if not isinstance(j, int):
            continue
        if j in members and nd.kind == "refused":
            return None
        if nd.kind != "use":
            continue
        z = float(solved.Z[k])
        if j in members and bool((nd.dst < 0).any()):  # a goal item has no look in the walk: a phase that finishes items stays as steps
            return None
        for d, p in zip(nd.dst.tolist(), nd.p.tolist()):
            if d < 0:
                continue
            kk, t = w.pairs[d]
            lk = w.looks[t]
            inside = isinstance(kk, int) and kk in members
            if j in members:
                if inside:
                    lab = ("do", steps[kk].action)
                else:
                    lab = ("go", START_OVER if kk == ("restart",) else to_of(kk, j))
                    leave.append((lk, z * p))
            elif inside:
                lab = ("do", steps[kk].action)
            else:
                continue
            if not put(lk, lab):
                return None
    if len({lab for lab in label.values()}) < 2:
        return None
    for i, (j, s) in enumerate(w.pairs):
        if j in members:
            weight[w.looks[s]] += float(solved.N[i])
    for lk, f in leave:
        weight[lk] += f
    looks = sorted(label, key=lambda lk: (-weight[lk], repr(lk)))
    cands = candidate_signs(looks)
    conj = [(c,) for c in cands] + (list(itertools.combinations(cands, 2)) if TABLE_SIGNS >= 2 else [])
    left = list(looks)
    found: list = []
    bought = Sign(FLAG, value="unopened")
    as_bought = [lk for lk in left if bought.holds(lk)]
    if as_bought and len({label[lk] for lk in as_bought}) == 1:  # the item as bought is said first, by that sign alone: no other
        found.append(((bought,), label[as_bought[0]]))           # row then has to tell it apart
        left = [lk for lk in left if not bought.holds(lk)]
    while left:
        labs = {label[lk] for lk in left}
        if len(labs) == 1:
            found.append(((), labs.pop()))
            break
        if len(found) >= TABLE_ROWS - 1:
            return None
        best = None
        for c in conj:
            cov = [lk for lk in left if all(x.holds(lk) for x in c)]
            if not cov or len({label[lk] for lk in cov}) != 1:
                continue
            score = (sum(weight[lk] for lk in cov), len(cov), -len(c))
            if best is None or score > best[0]:
                best = (score, c, label[cov[0]], set(cov))
        if best is None:
            return None
        found.append((best[1], best[2]))
        left = [lk for lk in left if lk not in best[3]]

    def row_of(lk) -> int:
        return next(n for n, (c, _) in enumerate(found) if all(x.holds(lk) for x in c))

    times = [0.0] * len(found)
    cost = [0.0] * len(found)
    for i, (j, s) in enumerate(w.pairs):
        if j in members:
            r = row_of(w.looks[s])
            times[r] += float(solved.N[i]); cost[r] += float(solved.N[i]) * w.cost[i]
    for lk, f in leave:
        times[row_of(lk)] += f
    rows = tuple(TableRow(tuple(c), lab[1] if lab[0] == "do" else "", lab[1] if lab[0] == "go" else None, times[n], cost[n])
                 for n, (c, lab) in enumerate(found))
    entries = set()
    pstep = w.pair_steps()
    for nd in w.nodes:
        if isinstance(nd.step, int) and nd.step not in members:
            for d in nd.dst[nd.dst >= 0].tolist():
                if int(pstep[d]) in members:
                    entries.add(num[int(pstep[d])])
    if j0 in members:
        entries.add(num[j0])
    return PhaseTable(number, tuple(sorted(num[j] for j in g)), rows, tuple(sorted(entries)), frozenset(g))


def _wanted_of(world, actions) -> tuple[WantedMod, ...]:
    """The wanted mods as the recipe of `actions` says them (`PlanWorld.wanted_for`: an essence the recipe uses names its mod, OR-47)."""
    said = getattr(world, "wanted_for", None)
    return tuple(said(actions)) if said is not None else tuple(world.wanted)


def _all_signs(st: RecipeStep) -> list[Sign]:
    out = list(st.entering)
    for c in st.catches:
        out += c.signs
    for a in st.arrivals:
        out += a.signs
    if st.otherwise is not None:
        out += st.otherwise.seen
        for g in st.otherwise.not_all:
            out += g
    return out


def _outline(steps: Sequence[RecipeStep], finish: Sequence[FinishLine]) -> tuple[str, ...]:
    """Rule 14: the idea of a long recipe in at most five lines: the main road from the start, each step's most travelled line, merged
    where one action repeats."""
    by = {s.number: s for s in steps}
    road: list[RecipeStep] = []
    cur = steps[0].number if steps else None
    while cur is not None and cur in by and by[cur] not in road:
        s = by[cur]
        road.append(s)
        nxt = [(c.chance, c.to) for c in s.catches if isinstance(c.to, int) and c.to != s.number]
        if s.otherwise is not None and isinstance(s.otherwise.to, int) and s.otherwise.to != s.number:
            nxt.append((s.otherwise.chance, s.otherwise.to))
        if s.done_chance > 0 and (not nxt or s.done_chance >= max(nxt)[0]):
            break
        cur = max(nxt)[1] if nxt else None
    lines = [f"step {s.number}: {s.action}" for s in road]
    lines += [f"step {i}: {f.action} to {f.goal}" for i, f in enumerate(finish, start=len(steps) + 1)]
    if len(lines) > 5:
        lines = lines[:4] + [f"... then {len(lines) - 4} more steps to the end"]
    return tuple(lines)


# ----------------------------------------------------------------------------------------------------------------------------------- record
def record_world(world: RecipeWorld, draft: RecipeDraft | None, *, catches: int = CATCHES, signs: int = SIGNS, reach_cap: int = REACH_CAP,
                 seconds: float | None = None) -> dict:
    """The world as far as the recipe of `draft` reads it, as plain data (`RecordedWorld.from_dict` reads it back): every state it meets
    with its look and goal mark, and every (state, action) it asks with the answer (a price and outcome chances, or refused). A recipe
    re-priced on the record equals the one priced on the world, without the plan file (the committed test of #1816). With no draft, the
    world as far as the search reads it (`_recipe_search.find_recipe` with these settings), the plan's own action and value on every
    state included: the same search on the record finds the same recipe (#1967)."""
    if hasattr(world, "abstraction") and hasattr(world, "offers"):
        from ._recipe_plan import plan_world

        world = plan_world(world)
    ids: dict = {}
    uses: dict = {}
    peeks: dict = {}
    laws: dict = {}  # an outcome law -> its number: many items share one (an essence's law hardly depends on the item it rerolls)

    def sid(s) -> int:
        if s not in ids:
            ids[s] = len(ids)
        return ids[s]

    class _Logged:
        def __getattr__(self, name):
            return getattr(world, name)

        def use(self, s, a):
            got = world.use(s, a)
            if got is None:
                uses[f"{sid(s)}|{a}"] = None
                return None
            cost, outs = got
            tot = sum(p for _, p in outs if p > 0)
            law = tuple((sid(t), float(p / tot)) for t, p in outs if p > 0)
            uses[f"{sid(s)}|{a}"] = [float(cost), laws.setdefault(law, len(laws))]
            return got

    if hasattr(world, "peek"):
        def peek(self, s, a):  # the search's graph-only ask (`PlanWorld.peek`): recorded as asked, "unknown" kept as such
            got = world.peek(s, a)
            if isinstance(got, str):
                peeks[f"{sid(s)}|{a}"] = got
                return got
            peeks[f"{sid(s)}|{a}"] = "use"
            return _Logged.use(self, s, a)

        _Logged.peek = peek

    sid(world.start)
    if draft is not None:
        short_recipe(_Logged(), draft, catches=catches, signs=signs, reach_cap=reach_cap)
    else:
        from ._recipe_search import SECONDS, find_recipe

        find_recipe(_Logged(), catches=catches, signs=signs, reach_cap=reach_cap, seconds=SECONDS if seconds is None else seconds)
    looks = []
    for s in ids:
        lk = world.look(s)
        looks.append({"rarity": lk.rarity, "status": list(lk.status), "open_prefixes": lk.open_prefixes, "open_suffixes": lk.open_suffixes,
                      "flags": sorted(lk.flags), "goal": bool(world.is_goal(s))})
    actions = sorted({x.action for x in draft.steps} if draft is not None else {k.split("|", 1)[1] for k in uses})
    flags = sorted({f for x in looks for f in x["flags"]})
    plan = [[world.plan_action(s), world.plan_value(s)] for s in ids] if draft is None else None
    return ({"plan": plan, "peeks": peeks} if plan is not None else {}) | {
        "start": ids[world.start], "start_price": world.start_price, "restart_price": world.restart_price if math.isfinite(world.restart_price) else None, "plan_mean": world.plan_mean,
        "finish": [vars(f) | {} for f in world.finish], "start_item": vars(world.start_item) | {}, "wanted": [vars(m) | {} for m in (_wanted_of(world, [x.action for x in draft.steps]) if draft is not None else world.wanted)],
        "price_day": world.price_day,
        "prices": {a: [vars(p) | {} for p in world.prices_of([a])] for a in actions + [f.action for f in world.finish]},
        "guarantees": {a: (None if (g := world.guarantee(a)) is None else vars(g) | {}) for a in actions},
        "flag_words": {f: world.flag_words(f) for f in flags},
        "needs": {a: needs(a) for a in actions if (needs := getattr(world, "needs", None)) is not None and needs(a)},
        "price_words": str(getattr(world, "price_words", "") or ""),
        "states": looks, "laws": [[list(x) for x in law] for law in laws], "uses": uses,
    } | _restarts_record(world, ids)


def _restarts_record(world: RecipeWorld, ids) -> dict:
    """Where the restart can be used, by state number, for `RecordedWorld` (#2154); nothing where it can be used on every item recorded (a
    re-buy), so a record of such a plan is what it was before."""
    at = getattr(world, "restarts_at", None)
    if at is None:
        return {}
    found = [bool(at(s)) or s == world.start for s in ids]  # (the start is never restarted: it says nothing)
    return {} if all(found) else {"restarts": found}


class RecordedWorld:
    """A world read back from `record_world`: states are numbers. An action the record does not hold on a state is refused there."""

    def __init__(self, d: Mapping) -> None:
        self.start = int(d["start"])
        self.start_price = float(d["start_price"])
        self.restart_price = math.inf if d["restart_price"] is None else float(d["restart_price"])  # None: no restart (strict JSON has no inf)
        self._restarts = d.get("restarts")  # where the restart can be used, by state number; None: everywhere (#2154)
        self.plan_mean = float(d["plan_mean"])
        self.finish = tuple(FinishLine(**f) for f in d["finish"])
        si = dict(d["start_item"])
        si["influences"] = tuple(si["influences"]); si["fractured"] = tuple(si["fractured"])
        self.start_item = StartItem(**si)
        self.wanted = tuple(WantedMod(**m) for m in d["wanted"])
        self.price_day = str(d["price_day"])
        self._prices = {a: tuple(PriceNote(p["name"], p["chaos"], tuple(p["marks"])) for p in ps) for a, ps in d["prices"].items()}
        self._g = {a: (None if v is None else Guarantee(**v)) for a, v in d["guarantees"].items()}
        self._flags = dict(d.get("flag_words", {}))
        self._needs = dict(d.get("needs", {}))
        self.price_words = str(d.get("price_words", ""))
        self._states = d["states"]
        self._looks = [Look(x["rarity"], tuple(x["status"]), x["open_prefixes"], x["open_suffixes"], frozenset(x["flags"])) for x in d["states"]]
        laws = [[(int(t), float(p)) for t, p in law] for law in d["laws"]]
        self._uses = {k: (None if v is None else (float(v[0]), laws[int(v[1])])) for k, v in d["uses"].items()}
        plan = d.get("plan")
        peeks = d.get("peeks")
        if peeks:  # the search's graph-only asks, as recorded
            self.peek = lambda state, action: peeks[f"{state}|{action}"] if peeks.get(f"{state}|{action}", "use") != "use" else self.use(state, action)
        if plan is not None:  # a record of the search: the plan's own action and value on each state (a record of a draft has none)
            self.plan_action = lambda state: plan[state][0]
            self.plan_value = lambda state: None if plan[state][1] is None else float(plan[state][1])

    def use(self, state, action):
        return self._uses.get(f"{state}|{action}")

    def restarts_at(self, state) -> bool:
        return self._restarts is None or bool(self._restarts[int(state)])

    def is_goal(self, state) -> bool:
        return bool(self._states[state]["goal"])

    def look(self, state) -> Look:
        return self._looks[state]

    def guarantee(self, action):
        return self._g.get(action)

    def flag_words(self, flag: str) -> str:
        return self._flags.get(flag, flag)

    def needs(self, action: str) -> str:
        return self._needs.get(action, "")

    def prices_of(self, actions):
        out = {}
        for a in actions:
            for n in self._prices.get(a, ()):
                out.setdefault(n.name, n)
        return tuple(out.values())
