"""The exact price bound (#2047): an offer that costs more a use than a whole plan already found is in no cheapest plan.

**The argument** (in full, with each case, in the handoff of #2047 and the PR). Let `p` be the start's price (a normal base, or a bought
start's stated price, #2016) and `U` at least the mean cost `M = p + V*(s0)` of the cheapest plan over every offer. Every state but
the start offers "start again" (`search.Search.actions`: price `p`, back to the start), so `V*(s) <= p + V*(s0) = M` at every state
but the start, and `V*(s0) = M - p < M` there. An action `a` used at a state pays its price and what follows, never less than its
price (every price is above zero, so every value is at least zero; a reveal's choice among shown options too): `Q*(s, a) >= c(a)`.
So an offer with `c(a) > U >= M >= V*(s)` is strictly worse than the best action at every state, no cheapest plan uses it, and
leaving it out changes no state's value: the plan over the offers priced at most `U` has the same mean. A tie (`c(a) = U`) is kept.
It is PoE1's cut (`crafting_system.planner._price_cut`, #1069: `c(a) >= p + U1` with `U1` the mean after the start item): `U` here is
the whole mean, the start's price in it, which is `p + U1`. Without the start's price it would not hold: a state one step from
starting again is worth `M`, more than `M - p`.

**What `U` is** (`upper_figure`): the mean of a plan the player can follow from the same start at the same prices, over some of the
offers (a plan over fewer offers is a plan over all of them), taken at the upper end of its certified range (`Plan.mean_range`: the
solver certifies `V*(s0) <= V(s0) (1 + error_bound)`), never the mean alone. A plan of a walk a limit stopped is such a plan (a state
past the built ones only starts again; a state cut mid-build keeps the actions built before), and so is the last round of a reveal's
reaction loop that did not settle (a fixed reaction is a choice the player can follow). A figure that is not finite bounds nothing.

**Where it does not hold, it is not applied** (`applies`): a search with a state other than the start that cannot start again (an item
the player cannot buy again: PoE1's given start, OR-6). No PoE2 search has one today (`Search.restarts_everywhere`). An owned start whose retries buy a normal base instead (#2021) changes
the premise: "start again" then leads to another start at another price, and `U` must bound that start's mean too before the
bound is applied there. An offer whose
price is a sum of goods (an orb with its omen, a bone with a Necromancy omen) is judged by the sum, as it is paid a use. The free
reveal's token price (`offers.FREE_WORDS`) is set by `offers_for` over every offer and never set again here, so a bounded plan carries
the same token as an unbounded one.

**The ladder** (`entry._bounded`): the offers are priced once (`offers_for`); the entry solves with the offers priced at most a
ceiling, starting at the start's price and growing `GROWTH` times a step while no plan is found. A step whose plan's `U` is at most
its own ceiling held every offer the bound keeps, so its plan is the cheapest over every offer (no limit reached); else the next
ceiling is `U` itself, and that step is the last. (Growing the ceiling a few times more before jumping to `U` was measured slower on
reference craft 1: a step just under the mean is about as large as the last one, #2047.) A step a limit stopped gives a plan and a `U` too:
under a time net a step that finds no plan yet may walk until `FIRST_SHARE` of the walk time left (a step at or above a plan's
`U`, a step of every offer, and the one after a step that stopped, at the tighter ceiling the stopped plan gave, take all that is
left); a tighter ceiling is a smaller search that goes further in the same time (the
probe of #2047: reference craft 1 at 600 s, 1,431.00 at a ceiling of 2,916.88, 1,235.45 at 1,486.75). The first step at or above
a plan's `U` under a time net walks only `PROBE_SHARE` of the walk time left (#2078): a step that ends in that time is the same step
(nothing else differs); one that stops gives a followable plan, whose `U` (still at least `M`, above) is the next step's ceiling and
pruning figure when it is lower, and otherwise the same step walks again with all the time left. What it costs is at most that share
of the walk time, on a search the probe could not tighten, and there a search that would have ended in the last fifth of its walk
share now stops (and says so, OR-13); what it saves is the states a looser figure lets through (reference craft 1 with desecration
under a 600 s net, the states the ladder's last search knew: 164,478 at the first plan's 4,367.93, 106,431 at the probe's 1,379.66,
the same mean). The share is not sized to a craft's time: it is a fraction of whatever time the run's net leaves. Its value, 0.2, is
no derived figure: it is the best of 0.05, 0.1 and 0.2 measured on that one craft (247, 239 and 207 s; 294 s with no probe), and a
measure on other crafts near their net is open (#2092). The limits are the run's
(OR-39, OR-40): no figure here is sized for a machine. A states net (`Budget.in_states`) is a count per search, so a ladder of
several searches may count more states in all; it still gives the same plan on every machine.
"""

import math
from collections.abc import Iterable
from dataclasses import dataclass

from .offers import Offer

@dataclass(frozen=True, slots=True)
class LeftOut:
    """An offer the bound left out: its name, its price a use, and the price's words when it is not a market price (OR-8)."""

    name: str
    price: float
    marked: str | None = None

    def words(self) -> str:
        return f"{self.name} ({self.price:,.4g}" + (f"; {self.marked}" if self.marked else "") + ")"


GROWTH = 4.0  # the ladder of ceilings: the start's price, then this many times the last
FIRST_SHARE = 0.5  # under a time net, the share of the walk time left a step may take, unless the step before it stopped
PROBE_SHARE: float | None = 0.2  # under a time net, the share of the walk time left the first search at a plan's figure walks (#2078)


def upper_figure(mean_cost: float, start_price: float, error_bound: float) -> float:
    """At least the cheapest mean over every offer, from a followable plan's mean: the upper end of its certified range."""
    if not (math.isfinite(mean_cost) and math.isfinite(error_bound)):
        return math.inf
    return start_price + (mean_cost - start_price) * (1.0 + error_bound)


def within(offers: Iterable[Offer], ceiling: float) -> tuple[tuple[Offer, ...], tuple[Offer, ...]]:
    """(the offers priced at most `ceiling`, the others), in their order; a ceiling that is not finite keeps every offer."""
    offers = tuple(offers)
    if not math.isfinite(ceiling):
        return offers, ()
    return tuple(o for o in offers if o.price <= ceiling), tuple(o for o in offers if o.price > ceiling)


def applies(restarts_everywhere: bool, start_price: float) -> bool:
    """Whether the bound's premise holds: every state but the start can start again, at a price above zero."""
    return restarts_everywhere and math.isfinite(start_price) and start_price > 0
