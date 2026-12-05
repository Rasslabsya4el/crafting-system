"""The PoE2 search as a model of the shared solver (`crafting_system.solver`, ADR-0010): states, actions with prices, exact odds.

A state is `abstraction.State`, keyed by the search's `abstraction.Keying` (on a rare item, the crafted mark and which junk mod
stand behind a slot are dropped where no offered action reads them, #1896); the search keeps the first item it met in each state (`item_of`) and applies the actions to it, which
is exact because no action and no goal check tells two items of one state apart (`abstraction/state.py`, `abstraction/keying.py`). Every
outcome is given the one `State` object first met for its key (`add`), not the equal one just keyed: the solver keeps every outcome
of every action until the solve, and a fresh key per outcome (its slots, `Slot` and `Junk` objects) was 61% of a rare search's memory
(#1914: 440 of 725 MB live on movement speed boots, 8,095 states, 966,510 outcomes). An action of a state is
each offered action that is legal on its item, at its price, its outcomes grouped by state with integer weights (the exact fractions
of the pool brought to one denominator: the solver takes integer weights). The actions are asked to lump their draws by the
requirements a mod meets (`actions.draw`: one outcome per side, groups and `meets`), which is what the state holds, so lumping
loses nothing and keeps an Orb of Alchemy's thousands of item outcomes to one per state.

A failed try may restart on a new base: no PoE2 orb resets an item (`absent_methods.no_reroll_orbs`); an Orb of Annulment or a
Chaos Orb takes one mod off, but never makes the item normal again. So every state but the start also has one action "buy a new
base and start again": the base's price, leading to the start (a base is never priced at 0, `offers.start_price`, so the action
costs above zero as the solver requires). One edge a state: before #1891 each state had "buy a new base, then <each start action>"
with the start's outcomes copied in, which an Orb of Alchemy's thousands of outcomes made tens of millions of edges.

The run's limits (`limits.py`, #1881): before it builds a state's actions the search asks the run's clock (time, memory) and counts
the states it knows (a states net: reached once it knows more than the figure); once a limit is reached (`stopped`) every state it builds after keeps only "start again", so the
walk ends with the states it knows and the solve gives the best plan over them. The walk's time limit is `limits.WALK_SHARE` of the
run's, the rest left to the solve after it (`limits.py`); a search the entry runs as one of several (the price bound's
ladder, `bound.py`) may be given an earlier end of its walk (`walk_until`, seconds of the run's clock).

One state's build asks the clock too (#1905; time and memory, not the states net, which stays a count of whole states): before each
offered action after the first, every `KEY_ASK` outcomes it keys, and inside an action's making wherever the making asks
(`budget.asking`: `actions.draw.draws` asks once per draw, so an Orb of Alchemy's thousands of draws are asked). A limit reached
there ends the build: the actions built before it stay the state's (a subset of the legal actions, so the plan is still one the player
can follow, its mean exact), the action being built is dropped with every state it alone had met, and the walk stops as above.

A reveal of a desecrated slot (`actions.Reveal`, #2025) is the player's choice of one shown option: the walk offers it as the plain
action whose player keeps a shown option at random, and keeps its `choice.Choice` in `choices` (its sets of options as the states
they lead to), which the entry's solve turns into the best reaction (`choice.py`).
"""

import math
from collections.abc import Iterator
from dataclasses import dataclass
from fractions import Fraction

from crafting_system.budget import STATES, TIME, Binding, Clock, NetReached, asking
from crafting_system.solver import Action as SolverAction

from crafting_system_poe2.abstraction import Keying, State
from crafting_system_poe2.actions import ActionRefused, Reveal
from crafting_system_poe2.data import GameData
from crafting_system_poe2.items import Item
from crafting_system_poe2.rules import get_rule
from crafting_system_poe2.targets import Goal

from .choice import Choice
from .limits import STAGE, WALK_SHARE
from .method_bound import MethodBound
from .offers import Offer, action_name

NO_RESET = get_rule("absent_methods.no_reroll_orbs")
KEY_ASK = 256  # one state's build asks the clock once every this many outcomes it keys (keying one is about 35 us, #1905)
DRAW_ASK = 64  # ... and an action's making once every this many pieces it reports (`budget.asking`; a draw is about 0.4 ms)


@dataclass(frozen=True, slots=True)
class Move:
    """The label of a solver action: the action's name, or `restart` for "buy a new base and start again" (`RESTART`)."""

    action: str
    restart: bool = False

    def words(self, base: str) -> str:
        return f"buy a new {base} and start again" if self.restart else self.action


RESTART = Move("start again", restart=True)


@dataclass(frozen=True, slots=True)
class Meets:
    """The requirements (by index) each mod meets, as the lump key of the actions: equal for equal goals, so what an action keeps
    per key (an Orb of Alchemy's outcomes, `actions.draw.kept`) is shared by plans of one goal and holds no search alive."""

    accepted: tuple[frozenset[str], ...]  # the mods of each requirement

    def __call__(self, mod_id: str) -> tuple[int, ...]:
        return tuple(index for index, mods in enumerate(self.accepted) if mod_id in mods)


class Search:
    """The solver's model of one plan; see the module docstring. `item_of` holds the item of every state met so far."""

    restarts_everywhere = True  # every state but the start has "start again" (`actions`): the premise of the price bound (`bound.py`)

    def __init__(
        self,
        data: GameData,
        goal: Goal,
        offers: tuple[Offer, ...],
        start_item: Item,
        base_price: float,
        clock: Clock | None = None,
        walk_until: float | None = None,
        bound: MethodBound | None = None,
    ) -> None:
        self.data = data
        self.bound = bound  # the lower bound per method (`method_bound.py`, #2075): a state it prunes only starts again
        self.pruned = 0  # the states met that the bound left to start again, unbuilt
        self.left_out = 0  # the (state, action) pairs the bound left out as costing at least starting again
        self.clock = clock
        self.walk_until = walk_until  # the run clock's seconds the walk may reach, below `WALK_SHARE` of its net (`bound.py`)
        self.stopped: Binding | None = None  # the limit that stopped the walk, its `what` empty (the entry words it)
        self.built = 0  # the states whose offered actions were built
        self.goal = goal
        self.offers = offers
        self.base_price = base_price
        self.item_of: dict[State, Item] = {}
        self._known: dict[State, State] = {}  # each state met, to the object first met for it (`add`, #1914)
        self._meets: dict[str, tuple[int, ...]] = {}
        self.choices: list[Choice] = []  # each reveal the walk built (`choice.py`), in the order built
        self.lump = Meets(tuple(frozenset(accepted.tiers) for accepted in goal.accepted))
        self._constants = _constants(start_item)
        self.key = Keying.of(data, start_item, self.meets, (offer.action for offer in offers))
        self.start = self.add(start_item)

    def add(self, item: Item) -> State:
        if _constants(item) != self._constants:
            raise RuntimeError(f"an action changed what a search holds constant (base, item level, implicits, raises): {item}")
        state = self.key(item)
        known = self._known.setdefault(state, state)
        if known is state:
            self.item_of[state] = item
        return known

    def meets(self, mod_id: str) -> tuple[int, ...]:
        found = self._meets.get(mod_id)
        if found is None:
            found = self.lump(mod_id)
            self._meets[mod_id] = found
        return found

    def is_goal(self, state: State) -> bool:
        return self.goal.check(self.item_of[state], self.data).met

    def moves(self, state: State) -> list[tuple[Move, float, tuple[tuple[State, int], ...]]]:
        """Each offered action legal in `state`: its label, its price and its outcomes by state as integer weights (`_weights`'s:
        the exact probabilities over their least common denominator). A time or memory limit reached
        during the build stops it (`stopped`) and keeps the actions built before it (see the module docstring)."""
        item = self.item_of[state]
        found = []
        dear = self.bound.dear(state) if self.bound is not None and state != self.start else frozenset()
        with asking(self._asked if self.clock is not None else None, every=DRAW_ASK):
            for index, offer in enumerate(self.offers):
                if index and self._late():
                    break
                if offer.action in dear:  # it costs at least starting again here, by the lower bound per method (#2075)
                    self.left_out += 1
                    continue
                known = len(self.item_of)
                try:
                    if isinstance(offer.action, Reveal):
                        choice = self._choice(state, item, offer.action, len(found))
                        found.append((Move(action_name(self.data, offer.action)), offer.price, _weights(choice.at_random())))
                        self.choices.append(choice)
                        continue
                    outcomes = offer.action.outcomes(self.data, item, self.lump)
                    # integer sums over one denominator of every outcome (#2080: a Fraction sum was a gcd per outcome); `_reduced`
                    # brings them to `_weights`'s figures
                    denominator = math.lcm(*{outcome.probability.denominator for outcome in outcomes})
                    grouped: dict[State, int] = {}
                    for keyed, outcome in enumerate(outcomes, 1):
                        key = self.add(outcome.item)
                        probability = outcome.probability
                        grouped[key] = grouped.get(key, 0) + probability.numerator * (denominator // probability.denominator)
                        if keyed % KEY_ASK == 0 and self._late():
                            raise NetReached("")
                except ActionRefused:
                    continue
                except NetReached:
                    for met in list(self.item_of)[known:]:  # the states only this unfinished action had met
                        del self.item_of[met]
                        del self._known[met]
                    break
                found.append((Move(action_name(self.data, offer.action)), offer.price, _reduced(grouped)))
        return found

    def _choice(self, state: State, item: Item, reveal: Reveal, position: int) -> Choice:
        """The `Choice` of `reveal` on `item`: its sets of options as indices of the distinct states they lead to."""
        results: dict[State, int] = {}
        options: list[str] = []
        sets: dict[tuple[int, ...], Fraction] = {}
        keys: dict[int, State] = {}  # each option item's key, by the item (`Reveal.choices` shares one item per option, #2080)
        for keyed, (shown, probability) in enumerate(reveal.choices(self.data, item, self.lump), 1):
            indices = set()
            for option in shown:
                key = keys.get(id(option))
                if key is None:
                    key = keys[id(option)] = self.add(option)
                if key not in results:
                    results[key] = len(options)
                    name = next(mod.mod_id for mod in option.mods if mod.desecrated)
                    junk = any(held.desecrated for held in key.junk)  # the option stands for any junk mod of its weights
                    options.append(f"{name} (or another mod the target does not use, of the same pool weights)" if junk else name)
                indices.add(results[key])
            ordered = tuple(sorted(indices))
            sets[ordered] = sets.get(ordered, Fraction(0)) + probability
            if keyed % KEY_ASK == 0 and self._late():
                raise NetReached("")
        return Choice(state, position, reveal.echoes, tuple(results), tuple(options), tuple(sets.items()))

    def _clock_over(self) -> Binding | None:
        """The time or memory limit reached now, if any: the walk's time limit is `WALK_SHARE` of the run's (`limits.py`)."""
        if self.clock is None:
            return None
        seconds = self.clock.budget.seconds
        if seconds is not None:
            spent = self.clock.elapsed()
            share = WALK_SHARE * seconds if self.walk_until is None else min(WALK_SHARE * seconds, self.walk_until)
            if spent >= share:
                return Binding(STAGE, TIME, seconds, spent)
        return self.clock.over(STAGE)

    def _late(self) -> bool:
        """Whether a time or memory limit is reached now; the first one reached stops the walk (`stopped`)."""
        if self.stopped is None:
            reached = self._clock_over()
            if reached is not None:
                self.stopped = self.clock.bind(reached)  # type: ignore[union-attr]
        return self.stopped is not None

    def _asked(self) -> str | None:
        """What an action's making asks (`budget.asking`): the reason once a limit is reached, else None."""
        return self.stopped.words() if self._late() else None  # type: ignore[union-attr]

    def over(self) -> Binding | None:
        """The limit reached now, if any: the states net (the states known, `item_of`), then the time and memory nets."""
        if self.clock is None:
            return None
        states = self.clock.budget.states
        if states is not None and len(self.item_of) > states:
            return Binding(STAGE, STATES, states, len(self.item_of))
        return self._clock_over()

    def actions(self, state: State) -> Iterator[SolverAction[State]]:
        """Plain solver actions only, with no `extra_inputs`: the packed solve refuses a `VariantAction`, a `Peek` or an input with a
        `ValueError`, not a `PlanRefused` (#1931, `test_planner_solver_actions.py`)."""
        if self.stopped is None:
            reached = self.over()
            if reached is not None:
                self.stopped = self.clock.bind(reached)  # type: ignore[union-attr]
        if self.stopped is None:
            if self.bound is not None and state != self.start and self.bound.prunes(state):
                self.pruned += 1
            else:
                self.built += 1
                for move, price, weights in self.moves(state):
                    yield SolverAction(move, price, weights)
        if state != self.start:
            yield SolverAction(RESTART, self.base_price, ((self.start, 1),))


def stop_words(binding: Binding) -> str:
    """`binding` in words (`Binding.words`), except a walk stopped by its share of a time net less than `budget.EARLY_SECONDS` before
    the net, which `Binding.words` would call "at the time limit": it says how long before the net it stopped, to the tenth of a second."""
    if binding.limit == TIME and binding.reached < binding.given and not binding.early:
        return (
            f"{binding.stage} stopped {binding.given - binding.reached:.1f} s before the time limit of {binding.given:,.0f} s, to leave "
            f"room for what follows ({binding.reached:.1f} s spent)" + (f": {binding.what}" if binding.what else "")
        )
    return binding.words()


def _weights(grouped: dict[State, Fraction]) -> tuple[tuple[State, int], ...]:
    """Exact fractions as integer weights over their common denominator."""
    denominator = math.lcm(*(probability.denominator for probability in grouped.values()))
    return tuple((state, probability.numerator * (denominator // probability.denominator)) for state, probability in grouped.items())


def _reduced(grouped: dict[State, int]) -> tuple[tuple[State, int], ...]:
    """Integer weights over one common denominator divided by their greatest common divisor: `_weights` of the same fractions when
    they sum to 1 (an action's outcomes do, `actions.outcomes.merged`). `_weights`'s denominator D is the least common multiple of
    the reduced fractions' denominators, so its weights w_i (w_i / D each fraction) have no common divisor g > 1: g divides their
    sum D, and every fraction would then have a denominator dividing D / g, against D being the least. Any other common denominator
    gives the weights k * w_i, which the greatest common divisor k brings back to w_i."""
    divisor = math.gcd(*grouped.values())
    return tuple((state, weight // divisor) for state, weight in grouped.items())


def _constants(item: Item) -> tuple:
    return (item.base_id, item.item_level, item.implicits, item.raised)
