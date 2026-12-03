"""The PoE2 search as a model of the shared solver (`crafting_system.solver`, ADR-0010): states, actions with prices, exact odds.

A state is `abstraction.State`; the search keeps the first item it met in each state (`item_of`) and applies the actions to it, which
is exact because no action and no goal check tells two items of one state apart (`abstraction/state.py`). An action of a state is
each offered action that is legal on its item, at its price, its outcomes grouped by state with integer weights (the exact fractions
of the pool brought to one denominator: the solver takes integer weights).

A failed try restarts on a new base: no PoE2 orb resets an item (`absent_methods.no_reroll_orbs`), and the actions offered here
remove no mod. So every state but the start also has, for each action legal on the start, "buy a new base, then that action": the
base's price plus the action's, with the start's outcomes. That is exact (it is the two steps in one), and keeps every action's cost
above zero when the base has no price (the solver refuses a free action).
"""

import math
from collections.abc import Iterator
from dataclasses import dataclass
from fractions import Fraction

from crafting_system.solver import Action as SolverAction

from crafting_system_poe2.abstraction import State, state_of
from crafting_system_poe2.actions import ActionRefused, ApplyEssence
from crafting_system_poe2.data import GameData
from crafting_system_poe2.items import GroupConflictError, Item
from crafting_system_poe2.rules import get_rule
from crafting_system_poe2.targets import Goal

from .offers import Offer, action_name

NO_RESET = get_rule("absent_methods.no_reroll_orbs")


@dataclass(frozen=True, slots=True)
class Move:
    """The label of a solver action: the action's name, and whether a new base is bought first."""

    action: str
    restart: bool = False

    def words(self, base: str) -> str:
        return f"buy a new {base}, then {self.action}" if self.restart else self.action


class Search:
    """The solver's model of one plan; see the module docstring. `item_of` holds the item of every state met so far."""

    def __init__(self, data: GameData, goal: Goal, offers: tuple[Offer, ...], start_item: Item, base_price: float) -> None:
        self.data = data
        self.goal = goal
        self.offers = offers
        self.base_price = base_price
        self.item_of: dict[State, Item] = {}
        self._meets: dict[str, tuple[int, ...]] = {}
        self._constants = _constants(start_item)
        self.start = self.add(start_item)
        self._start_moves: list[tuple[Move, float, dict[State, Fraction]]] | None = None

    def add(self, item: Item) -> State:
        if _constants(item) != self._constants:
            raise RuntimeError(f"an action changed what a search holds constant (base, item level, implicits, raises): {item}")
        state = state_of(item, self.data, self.meets)
        self.item_of.setdefault(state, item)
        return state

    def meets(self, mod_id: str) -> tuple[int, ...]:
        found = self._meets.get(mod_id)
        if found is None:
            found = tuple(index for index, accepted in enumerate(self.goal.accepted) if mod_id in accepted.tiers)
            self._meets[mod_id] = found
        return found

    def is_goal(self, state: State) -> bool:
        return self.goal.check(self.item_of[state], self.data).met

    def moves(self, state: State) -> list[tuple[Move, float, dict[State, Fraction]]]:
        """Each offered action legal in `state`: its label, its price and its outcomes by state."""
        item = self.item_of[state]
        found = []
        for offer in self.offers:
            try:
                outcomes = offer.action.outcomes(self.data, item)
            except ActionRefused:
                continue
            except GroupConflictError:
                # Workaround of #1877: an essence whose own mod is already on the item raises this instead of refusing. The
                # items here are valid (the actions made them), so the error is that refusal. Remove when #1877 is fixed.
                if not isinstance(offer.action, ApplyEssence):
                    raise
                continue
            grouped: dict[State, Fraction] = {}
            for outcome in outcomes:
                key = self.add(outcome.item)
                grouped[key] = grouped.get(key, Fraction(0)) + outcome.probability
            found.append((Move(action_name(self.data, offer.action)), offer.price, grouped))
        return found

    def actions(self, state: State) -> Iterator[SolverAction[State]]:
        for move, price, grouped in self.moves(state):
            yield SolverAction(move, price, _weights(grouped))
        if state == self.start:
            return
        if self._start_moves is None:
            self._start_moves = self.moves(self.start)
        for move, price, grouped in self._start_moves:
            yield SolverAction(Move(move.action, restart=True), self.base_price + price, _weights(grouped))


def _weights(grouped: dict[State, Fraction]) -> tuple[tuple[State, int], ...]:
    """Exact fractions as integer weights over their common denominator."""
    denominator = math.lcm(*(probability.denominator for probability in grouped.values()))
    return tuple((state, probability.numerator * (denominator // probability.denominator)) for state, probability in grouped.items())


def _constants(item: Item) -> tuple:
    return (item.base_id, item.item_level, item.implicits, item.raised)
