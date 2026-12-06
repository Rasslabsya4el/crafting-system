"""The planner's one entry: a target, prices and settings in, a `Plan` out (ticket #880).

`plan_target` is what a caller of the planner calls: the command line, the benchmark command and, later, the website. It loads no
file and reads no date: the caller loads the game data, the target and the prices, and says in `PlanSettings` what a
run may do (the day prices are judged on is `PlanSettings.today`). It times its own stages (the run's budget, `crafting_system.budget`) and takes the number of worker processes from `crafting_system.parallel`. Today it is `_starts.plan_with_starts` under one name, so the plan is the one the command printed before the planner
left `cli` (with `recipe_starts` off it is `_plan.make_plan`).
"""

import math
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import date

from crafting_system import parallel
from crafting_system.actions import OutOfScopeError
from crafting_system.budget import NO_PLAN, Budget
from crafting_system.data import GameData
from crafting_system.prices import PriceFile
from crafting_system.prices.price_source import DEFAULT_GAP_PERCENT, DEFAULT_PRICE_SOURCE
from crafting_system.targets import Target

from . import _hint, _implicit_finish, _limits, _packed, _quality_finish, _rounds
from ._envelope import Standing
from ._limits import Limit
from ._offers import unmodelled_labels
from ._plan import Plan, PlanError, StartPrice, make_plan, with_finishes
from ._proof_words import HELD, PROVED, proof_words
from ._starts import plan_with_starts, with_break_evens
from ._usable import USABLE_STEP_USES, UnusablePlan, check_usable


@dataclass(frozen=True)
class PlanSettings:
    """What one run of the planner may do; every default is the planner's own (`plan_with_starts`, `make_plan`).

    * `recipe_starts`: also compare the start items a vendor recipe can make (ADR-0059); off, the plan starts from the target's own item.
    * `start_price`: what the target's own start item costs in Chaos for this run; None reads the price file.
    * `price_source`, `price_gap_percent`, `today`: how a bought start item is priced (`ninja`, `trade` or `both`; ticket #357).
    * `budget`: the run's aim and its net of time and memory (`crafting_system.budget`, OR-33), and the proof it owes (`Budget.gap`,
      OR-32, OR-39: the search stops once its plan is proved at most 1% above the cheapest); None is no aim and no net, and the proof is exact.
    * `watch`: told where the search stands, from its first executable plan on (`Standing`: the best plan's cost so far and the figure no plan
      can cost less than, both after the start item), so a caller can show a plan while the proof goes on; with start options, once per option.
    * `strands`: consider Memory Strands.
    * `solver`: the search, one of `SOLVERS` (`auto` by default).
    * `judges_route`: the caller will judge a given route against the plan. It changes nothing since #986: the route is evaluated on its own
      reach (as objects, or on packed arrays when that reach is big), so `auto` takes the envelope search for it as for any plan, and nothing
      walks the whole graph for it.
    * `route_actions`: the labels the judged route names (`cli._route.route_actions`, read without a plan), or None when they are not known.
      Known, they lead the first round of the offers, so a target whose offers are searched in rounds is searched so for a judged route too, and
      the plan holds every action the route takes (#1110); not known, a judged route may name any offer and the offers are searched at once.
    * `time_limit_seconds`: the time limit one request asks for (#1577, OR-40): the run stops at it and says so, as at the budget's own net.
      It is a request's limit within the machine's: `budget.seconds` is the machine's maximum, and a request may ask for less or as much,
      never more (`PlanError`); None is the budget's own net. A request that asks for more time asks for a run of its own: it starts over.
    * `methods`: the methods the run may use (the user's setting, #405, OR-5, OR-13, OR-41): kinds of the catalog (`chaos-orb`, `essence`)
      or labels of single actions ("Essence of Insanity"), as `kinds()` and the offers name them; None is every beta method the planner
      offers by default (OR-37). A target never names them (its file's `actions:` key is refused); a run with fewer says so in its answer
      ("Methods this run's setting leaves out").
    * `usable_step_uses`: the most expected uses of one step a plan may need and still be answered as a plan (`_usable`, #1628, OR-12: a
      stop-and-say-so net on the answer, never a cut in the search); past it the entry raises `UnusablePlan`, "no usable plan found within
      the limit". None: no such net.
    * `second_limit_seconds`: the second time limit (#1712, OR-40: a setting of the machine, the planner settings' `second_time_limit_seconds`,
      4 hours by default there): a craft whose plan is not proved when the first limit (the budget's net) ends, and whose search did not
      finish, is planned again to this limit, counted from the start of the craft, and keeps the cheaper plan (`plan_target`). None: one
      stage. A request that names its own `time_limit_seconds` has one stage: its limit is the whole craft's.
    * `found`: told each plan the run holds while it goes on, so a caller shows it meanwhile (#1712, #1759): in a run that may plan on to a
      second limit, every plan the search holds that is usable and the first or cheaper than the one told before (start item included,
      `plan_cost`), as soon as the rounds hold it, in either stage, and the first limit's plan when the run plans on, if it is cheaper still. The plan returned is
      the answer; each one told is the plan in hand then, without its risk and the Lock's foresight, which only the answer is given. A run
      of one stage on the clock tells the same, as its rounds hold each plan (#2312: a run of one stage whose later search the kernel killed
      for its memory had held a plan for minutes and gave the user nothing); one with no time net, or counted in states, tells nothing (its
      answer comes at its end); a run given a hint tells the hint's plan, and every cheaper one after it.
    * `hint`: a group of methods to search first (#1927, `_hint`), in the words of `methods` (the methods of a stored route of the same
      item, or the user's choice); its plan is the first plan, the usual search over every method follows in the time left, and the answer
      is the cheaper (`plan_target`). None (the default): no group is searched first, and the run is the one with no hint, to the cent.
    * `hint_share`: the share of the craft's time the hint's group may take (`_hint.HINT_SHARE`, a half; above 0 and below 1): of the
      second limit when the run has one, else of the first; time it does not use goes to the usual search.
    * `recipe_share`: search the plan's short recipe in this run, once the answer is final, and keep it with the plan (`Plan.recipe`, #2261,
      OR-62): its time is this share (above 0, at most 1) of the run's first time limit, taken after the plan so the plan's search is never
      shortened for it (OR-39); a run with no time net gives it the recipe finder's own budget (`_recipe_search.SECONDS`). Its memory is the
      run's own net (OR-40). None (the default): no recipe is searched and `Plan.recipe` is None. A setting of the machine: the command line
      reads it from the planner settings' `recipe_time_share` (`config.RECIPE_TIME_SHARE`).
    """

    recipe_starts: bool = True
    start_price: float | None = None
    price_source: str = DEFAULT_PRICE_SOURCE
    price_gap_percent: float = DEFAULT_GAP_PERCENT
    today: date | None = None
    budget: Budget | None = None
    strands: bool = False
    solver: str = "auto"
    judges_route: bool = False
    watch: Callable[[Standing], None] | None = None
    route_actions: tuple[str, ...] | None = None
    methods: tuple[str, ...] | None = None
    time_limit_seconds: float | None = None
    usable_step_uses: float | None = USABLE_STEP_USES
    second_limit_seconds: float | None = None
    found: Callable[[Plan], None] | None = None
    hint: tuple[str, ...] | None = None
    hint_share: float = _hint.HINT_SHARE
    recipe_share: float | None = None


def request_budget(budget: Budget | None, seconds: float | None) -> Budget | None:
    """The budget one request runs under (#1577, OR-40): `budget` (the machine's) with its time net set to the request's `seconds`, which may
    not pass the machine's own net; None for `seconds` keeps `budget` as it is. With no budget, the request's limit is the only net: no aim,
    no memory net and the exact proof, as no budget means. Raises `PlanError` for a limit that is not a number above zero, past the
    machine's maximum, or asked of a run counted in states (its work is counted in states, never in seconds: `Budget.in_states`)."""
    if seconds is None:
        return budget
    try:  # a JSON integer too large for a float is no number of seconds either (it would overflow, not be refused)
        number = float(seconds) if isinstance(seconds, (int, float)) and not isinstance(seconds, bool) else math.nan
    except OverflowError:
        number = math.nan
    if not (math.isfinite(number) and number > 0):
        raise PlanError(f"a request's time limit is a number of seconds above zero; got {str(seconds)[:40]!r}")
    seconds = number
    if budget is None:
        return Budget(aim_seconds=None, seconds=float(seconds), memory_mb=None, gap=0.0)
    if budget.counted:
        raise PlanError("a run counted in states takes no time limit: its work is counted in states, never in seconds")
    if budget.seconds is not None and seconds > budget.seconds:
        raise PlanError(f"the time limit asked, {seconds:,.0f} s, is past this machine's own limit of {budget.seconds:,.0f} s")
    return replace(budget, seconds=float(seconds))


FIRST_STAGE = "The plan of the first time limit"  # `Limit.what` of the record that says which limit the plan came from (#1712)
SECOND_STAGE = "The plan of the second time limit"


def second_budget(budget: Budget | None, settings: PlanSettings) -> Budget | None:
    """The budget of the second stage before its time is counted (#1712, OR-40), or None when the run has no second stage: no second limit is
    set, a request named its own time limit (that limit is the whole craft's, #1577), the first stage has no time net or is counted in
    states (its work is counted in states, never in seconds: the second limit, a setting of the machine, does not apply to it), or the second
    limit is not past the first. Raises `PlanError` for a second limit that is not a number of seconds above zero."""
    if settings.second_limit_seconds is None or settings.time_limit_seconds is not None or budget is None:
        return None
    second = request_budget(None, settings.second_limit_seconds).seconds  # the same check of a number of seconds above zero
    if budget.counted or budget.seconds is None or second <= budget.seconds:
        return None
    return replace(budget, seconds=second)


def plan_cost(plan: Plan) -> float:
    """What the plan costs in all, start item included, as its proof sentence counts it (`_proof_words.proof_words`)."""
    return float(plan.start_price.chaos + (plan.risk.mean.value if plan.risk is not None else plan.craft_mean))


LONGER = (_rounds.STOPPED, _rounds.GAVE_WAY, _rounds.UNTRIED)  # the ends of a group of methods a longer run may change: its share ended it, or none was left


def plans_on(plan: Plan) -> bool:
    """Whether more time may give `plan`'s craft a better plan (#1712): the plan is not proved over every method (OR-59) and its search did
    not finish: a net stopped the search, or a group of methods ended on its share of the time (stopped, gave way) or was not tried. A
    group that a refusal ended took no time from the others and a longer run refuses it again, so a search whose only unfinished groups
    were refused gets no second stage; nor does a plan whose search finished and is still not proved (proved only to a gap past 1%, or an
    imprint rule): a longer run would search the same and say the same. A group the memory net stopped counts as stopped: the groups after
    it had shares of the time left, which a longer run makes larger, though that group itself stops again at the same memory net."""
    if proof_words(plan).case == PROVED:
        return False
    info = plan.search
    if info is not None:
        if info.stopped is None:
            return False
        return not info.widening or any(record.status in LONGER for record in info.widening)
    # a plan with no search record (the Lock's rewrite): its limits say whether the search stopped, as the proof sentence reads them
    return any(
        limit.kind in (_limits.UNTRIED, _limits.REACHED)
        or (limit.kind == _limits.ROUNDS and "not every round finished" in limit.what)
        or (limit.kind == _limits.SOLVE and limit.what == "The search was stopped")
        for limit in plan.limits
    )


def _stopped_with_no_plan(error: PlanError) -> bool:
    """Whether the first stage's refusal is a stop that more time may lift: a net that stopped the search before any plan ("no plan found
    yet", OR-33), or a plan refused as unusable whose search had not finished (`UnusablePlan`, #1628)."""
    if isinstance(error, UnusablePlan):
        return plans_on(error.plan)
    return NO_PLAN in str(error)


def _duration(seconds: float) -> str:
    return f"{seconds / 60:,.0f} minutes" if seconds >= 120 else f"{seconds:,.0f} seconds"


def _staged(plan: Plan, what: str, why: str) -> Plan:
    record = Limit(
        _limits.TIME_STAGES, what, why,
        "Each run's own proof is said with the plan; the plan shown is the cheaper of the two runs, and nothing was left out between them.",
    )  # fmt: skip
    return replace(plan, limits=(*plan.limits, record))


def plan_stage(plan: Plan) -> int | None:
    """Which time limit `plan` came from (#1712): 1 or 2 for a run that planned on to its second limit, None for a run of one stage."""
    for limit in plan.limits:
        if limit.kind == _limits.TIME_STAGES:
            return 2 if limit.what == SECOND_STAGE else 1
    return None


class _Telling:
    """What `plan_target` tells `PlanSettings.found` while it runs (#1759): each plan in hand that is usable (`check_usable`) and the first
    told or cheaper than the one told before it (`plan_cost`, start item included), so a craft whose first stage ends with no plan shows the
    plan its second stage holds at the minute it holds it, not when that stage ends (R04 in launch mode: 17,359 c held at minute 31, shown
    after four hours). A plan dearer than the one told is not told: what was shown stays the cheapest found so far. Telling is the caller's
    business: a show that fails, or a plan that cannot be read, loses neither the plan nor the run, and nothing here changes the search."""

    def __init__(self, found: Callable[[Plan], None] | None, uses: float | None) -> None:
        self.found, self.uses, self.cost = found, uses, None  # `cost`: the cost of the plan told last, None before the first

    def tell(self, plan: Plan) -> None:
        if self.found is None:
            return
        try:
            cost = plan_cost(plan)
            if self.cost is not None and not cost < self.cost * (1 - 1e-9):
                return
            check_usable(plan, self.uses)  # a plan the answer would refuse as unusable (#1628) is not shown either
            self.found(plan)
        except Exception:  # noqa: BLE001 (showing the plan in hand is the caller's; a show that fails must not lose the plan or the run)
            return
        self.cost = cost

    def round_plan(self, plan: object) -> None:
        """A plan the rounds hold (`_rounds.FOUND`, told on by `make_plan` with its finishes). What its round proved is of that round's
        methods alone, so the plan told reads as the search's best so far, never as proved (OR-59, #1182): a copy whose search record says
        the search goes on; the round's own plan, which the search goes on with, is left as it is."""
        try:  # (whatever fails here is the telling's alone: the search goes on as if nobody listened)
            info = plan.search if isinstance(plan, Plan) else None
            if info is None or plan.packed is None:  # (a round's plan of the envelope search always has its record)
                return
            if self.found is None or (self.cost is not None and not plan_cost(plan) < self.cost * (1 - 1e-9)):
                return  # (not told: no copy made)
            record = replace(info, exact=False, within=None, stopped=HELD, widening=())
            held = replace(plan, packed=replace(plan.packed, info={**plan.packed.info, "envelope": record}))
        except Exception:  # noqa: BLE001
            return
        self.tell(held)

    def answer(self, plan: Plan) -> None:
        """A stage's answer: told when it is the first or cheaper than the plan told before it. The same plan already told as the rounds
        held it is not told twice (R17: 97,990.08 told at 1,031 s and again at 1,043 s): what was shown says the search goes on, which it
        does, into the second stage."""
        self.tell(plan)


def plan_target(data: GameData, target: Target, prices: PriceFile, settings: PlanSettings = PlanSettings()) -> Plan:
    """The cheapest plan for `target` at `prices` under `settings`; raises `PlanError` where no plan can be made (`plan_with_starts`), or
    where the request's time limit cannot be had (`request_budget`), and its `UnusablePlan` where the plan the search ended with needs more
    uses of one step than `settings.usable_step_uses` (#1628).

    **Two time limits (#1712, OR-39, OR-40, OR-59).** The search runs under the first limit (the budget's net). When `second_limit_seconds`
    is set and the plan of that run is not proved and its search did not finish (`plans_on`), or it stopped before any plan, the plan in
    hand is handed to `found` to be shown meanwhile, and the search starts over with the time left to the second limit, counted from
    the start of the craft (and every cheaper plan the search holds meanwhile, in either stage, is handed to `found` as it holds it: `_Telling`). It starts over, not on: every group of methods takes a share of the time left (`_rounds`), so a longer net
    changes the first rounds whose share binds, and the first run's rounds cannot be carried on. The plan returned is the second run's when
    it costs less than the first's (or the same and is proved), the first's otherwise, and a record of its limits says which
    (`plan_stage`). A proved plan at the first limit is returned at once, as with no second limit. A run of one stage on the clock hands each
    cheaper plan in hand to `found` as its rounds hold it too (#2312), so a later search's death does not take it with it.

    **A method hint (#1927, `_hint`).** With `settings.hint`, the hint's methods are checked (`_hint.check_hint`: an unknown or unpriced one,
    or one the run's methods do not offer, is refused by name before anything is searched), and that group alone is searched first, under
    `hint_share` of the craft's time (of the second limit when the run has one, else of the first; a run counted in states gives it the
    same states net as the usual search, and a run with no net runs it to its end). Its plan is the first plan told to `found`. Then the
    usual search above runs as with no hint, in the time left: its first limit less the time the hint took (none left: one stage, to the
    second limit), its second limit counted from the start of the craft. The answer is the usual search's plan unless the hint's costs
    less (`plan_cost`), and a record of its limits says which gave it and what the other cost (`_hint.hint_record`, `plan_hint`). The hint's
    group is searched with no judged route's actions (`route_actions`: they lead the first group of the usual search, and may name methods
    the hint does not); the usual search gets them as with no hint. With no hint the run is the one above, to the cent.

    **Starts with no price (#354).** Once the answer is final, each start option it lists with no price gets its break-even, worked out on
    what is left of the craft's limit (`_break_evens`): nothing of the answer's search, risk or proof waits for it or shares its time."""
    budget = request_budget(settings.budget, settings.time_limit_seconds)
    second = second_budget(budget, settings)
    check_recipe_share(settings.recipe_share)
    began = time.perf_counter()
    plan = _answer(data, target, prices, settings, budget, second, began)
    plan = _break_evens(data, target, prices, settings, plan, budget, second, began)
    return _with_recipe(plan, settings.recipe_share, budget)


def check_recipe_share(share: float | None) -> None:
    """Raise `PlanError` for a recipe share (`PlanSettings.recipe_share`) that is neither None nor a number above 0 and at most 1."""
    if share is None:
        return
    if isinstance(share, bool) or not isinstance(share, (int, float)) or not (0.0 < float(share) <= 1.0):
        raise PlanError(f"the short recipe's share of the time limit is a number above 0 and at most 1; got {str(share)[:40]!r}")


def recipe_seconds(budget: Budget | None, share: float) -> float:
    """The seconds the short recipe search of a run may take (#2261): `share` of the run's first time limit, or the recipe finder's own
    budget (`_recipe_search.SECONDS`, a setting) for a run with no time net (no budget, none set, or one counted in states)."""
    from ._recipe_search import SECONDS

    if budget is None or budget.seconds is None or budget.counted:
        return SECONDS
    return share * float(budget.seconds)


def recipe_memory_mb(budget: Budget | None) -> float | None:
    """The memory net the short recipe search of a run runs under (#2261, OR-40): the run's own (`Budget.memory_mb`, None when the run's
    setting says "none"); for a run given no budget, the net a caller already set (`parallel.memory_net`), else the default share of the
    machine (`budget.default_memory_mb`), so the search's memory checks (`_recipe.memory_full`, #2274) always have a net to ask."""
    if budget is not None:
        return budget.memory_mb
    if parallel.active_memory_net() is not None:
        return None  # `recipe_beside` keeps the caller's net
    from crafting_system.budget import default_memory_mb

    return default_memory_mb()


RECIPE_APPROXIMATE = "none is built for an approximate answer"  # `_with_recipe`: an approximate plan's recipe is not searched
RECIPE_FAULT = "the search stopped on a fault of this code"  # `_with_recipe`: the search raised; the plan is kept and the fault said


def _with_recipe(plan: Plan, share: float | None, budget: Budget | None) -> Plan:
    """`plan` with its short recipe searched and kept (`Plan.recipe`), under the run's limits (`recipe_seconds`, the run's memory net); the
    plan itself as it is where no share is set. An approximate answer keeps `RECIPE_APPROXIMATE` (no recipe is built for one, as no route
    page is), and a search that raises keeps `RECIPE_FAULT` with the error: the plan the run made is never lost to its recipe."""
    if share is None:
        return plan
    from ._recipe import NoShortRecipe, recipe_beside

    plan_mean = float(plan.craft_mean + plan.start_price.chaos)
    if plan.approximation is not None:
        return replace(plan, recipe=NoShortRecipe(RECIPE_APPROXIMATE, plan_mean))
    say = progress()
    seconds = recipe_seconds(budget, share)
    if say is not None:
        say(f"short recipe: searching, within {seconds:,.0f} s")
    began = time.perf_counter()
    try:
        recipe = recipe_beside(plan, seconds=seconds, memory_mb=recipe_memory_mb(budget))
    except (MemoryError, parallel.MemoryNetReached):  # the memory limit, not a fault: said as the search's own stop says it
        from ._recipe import MEMORY_RULE, too_large

        recipe = NoShortRecipe(too_large(recipe_memory_mb(budget) or parallel.active_memory_net()).words, plan_mean, MEMORY_RULE)
    except Exception as error:  # noqa: BLE001  (the recipe is beside the plan: a fault of its search never loses the plan the run made)
        recipe = NoShortRecipe(f"{RECIPE_FAULT} ({error!r:.200})", plan_mean)
    if say is not None:
        found = "found" if not hasattr(recipe, "reason") else f"none ({recipe.reason})"
        say(f"short recipe: {found}, in {time.perf_counter() - began:,.1f} s")
    return replace(plan, recipe=recipe)


def _answer(data: GameData, target: Target, prices: PriceFile, settings: PlanSettings, budget: Budget | None, second: Budget | None, began: float) -> Plan:
    """`plan_target`'s answer, before the break-evens of its unpriced start options."""
    if settings.hint is None:
        # a run on the clock tells its plans in hand, one stage or two (#2312): a run of one stage that a later search's memory took past
        # its scope (the kernel's kill, which nothing in the process outlives) had held a plan for minutes and gave nothing, where a plan
        # told is written by the caller as it is told. A run with no time net, or counted in states (the records and the tests), tells
        # nothing: its answer comes at its end, and what it prints is the same on every machine
        timed = budget is not None and budget.seconds is not None and not budget.counted
        tell = _Telling(settings.found if timed else None, settings.usable_step_uses)
        return _search(data, target, prices, settings, budget, second, began, tell)
    names = _hint.check_hint(data, target, prices, settings.hint, settings.methods, settings.price_source)
    timed = budget is not None and budget.seconds is not None and not budget.counted
    craft = second.seconds if second is not None else budget.seconds if timed else None
    seconds = _hint.hint_seconds(craft, settings.hint_share)
    tell = _Telling(settings.found, settings.usable_step_uses)
    hinted, hint_said = None, ""
    try:
        with _rounds.telling(tell.round_plan if tell.found is not None else None):
            plan = _with_starts(data, target, prices, settings, replace(budget, seconds=seconds) if timed else budget, methods=names, route_actions=None)
        hinted = check_usable(plan, settings.usable_step_uses)
    except PlanError as error:  # the hint's group gave no plan (a net, a refusal of its methods alone): the usual search still runs
        hint_said = _said(error)
    else:
        tell.round_plan(hinted)  # told as the plan the search holds so far: its proof is of its group only, and the search goes on (OR-59)
    hint_cost = plan_cost(hinted) if hinted is not None else None
    spent = time.perf_counter() - began
    over = max(spent - seconds, 0.0) if timed else 0.0  # past its share (a build that ends nearly done may): the usual search keeps the rest of the craft's time all the same
    try:
        usual = _search(data, target, prices, settings, budget, second, began + over, tell, spent - over if timed else 0.0)
    except PlanError as error:
        if hinted is None:
            raise
        said = _said(error)
        return _hinted(hinted, _hint.hint_record(names, True, hint_cost, hint_said, None, said))
    usual_cost = plan_cost(usual)
    if hinted is not None and hint_cost < usual_cost * (1 - 1e-9):
        return _hinted(hinted, _hint.hint_record(names, True, hint_cost, hint_said, usual_cost, ""))
    return _hinted(usual, _hint.hint_record(names, False, hint_cost, hint_said, usual_cost, ""))


def _said(error: PlanError) -> str:
    """The first line of a refusal's words, for a hint's record."""
    words = str(error).strip()
    return words.splitlines()[0][:300] if words else "a refusal with no words"


def _hinted(plan: Plan, record: Limit) -> Plan:
    return replace(plan, limits=(*plan.limits, record))


def plan_hint(plan: Plan) -> bool | None:
    """Whether `plan` came from the group of methods a hint named (#1927): True for that group's plan, False for the usual search's plan of a
    run given a hint, None for a run given none."""
    for limit in plan.limits:
        if limit.kind == _limits.HINT:
            return limit.what == _limits.HINT_KEPT
    return None


def _with_starts(data: GameData, target: Target, prices: PriceFile, settings: PlanSettings, under: Budget | None, *, methods, route_actions) -> Plan:
    return plan_with_starts(
        data, target, prices, recipe_starts=settings.recipe_starts, start_price=settings.start_price, price_source=settings.price_source,
        price_gap_percent=settings.price_gap_percent, today=settings.today, budget=under, strands=settings.strands,
        solver=settings.solver, judges_route=settings.judges_route, watch=settings.watch,
        route_actions=route_actions, methods=methods, break_evens=False,
    )  # fmt: skip


def _break_evens(data: GameData, target: Target, prices: PriceFile, settings: PlanSettings, plan: Plan, budget: Budget | None, second: Budget | None, began: float) -> Plan:
    """The answer with the break-even of each start option it lists with no price (#354), worked out after the whole answer on what is left
    of the limit the answer ran under (the second limit when its stage ran, else the first; OR-39, OR-40), so it takes nothing from the answer
    and a plan proved at the first limit does not wait for the second."""
    under = budget
    ran_second = second is not None and plan_stage(plan) == 2  # the limit the answer ran under: a proved first stage returns at once (checker, F1)
    limit = second.seconds if ran_second else budget.seconds if budget is not None else None
    if budget is not None and limit is not None and not budget.counted:
        under = replace(budget, seconds=max(limit - (time.perf_counter() - began), 0.0))
    return with_break_evens(
        data, target, prices, plan, under, price_source=settings.price_source, strands=settings.strands, solver=settings.solver, methods=settings.methods,
    )  # fmt: skip


def _search(
    data: GameData, target: Target, prices: PriceFile, settings: PlanSettings, budget: Budget | None, second: Budget | None, began: float,
    tell: _Telling, hint_took: float = 0.0,
) -> Plan:
    """The usual search of `plan_target` (one stage, or two with a second limit). `hint_took`: the seconds a hint's group took before it, off
    the first limit (the second limit counts from `began`, the start of the craft); 0 with no hint."""

    def run(under: Budget | None) -> Plan:
        with _rounds.telling(tell.round_plan if tell.found is not None else None):
            plan = _with_starts(data, target, prices, settings, under, methods=settings.methods, route_actions=settings.route_actions)
        return check_usable(plan, settings.usable_step_uses)

    if hint_took > 0 and budget is not None and budget.seconds is not None:
        if budget.seconds - hint_took <= 0:  # the hint's group took the whole first limit: the usual search runs once, to the second limit
            assert second is not None and second.seconds is not None  # (with no second limit the hint's share is below the first)
            return run(replace(second, seconds=max(second.seconds - (time.perf_counter() - began), 0.0)))
        first_budget = replace(budget, seconds=budget.seconds - hint_took)
    else:
        first_budget = budget
    try:
        first = run(first_budget)
    except PlanError as error:
        if second is None or not _stopped_with_no_plan(error):
            raise
        first, refused = None, error
    else:
        if second is None or not plans_on(first):
            return first
        refused = None
    assert budget is not None and budget.seconds is not None and second.seconds is not None  # `second_budget` gave a second stage
    spent = time.perf_counter() - began
    left = second.seconds - spent
    if left <= 0:  # the first stage took the whole second limit: nothing is left to plan on with, and the run is of one stage
        if first is None:
            assert refused is not None
            raise refused
        return first
    if first is not None:
        tell.answer(first)  # the first limit's answer, when no plan as cheap was told while the rounds ran (a search of one round tells none)
    limits = (
        f"the plan was not proved within the first time limit of {_duration(budget.seconds)}, and the search had not finished every group of "
        f"methods, so it started over with the time left to the second limit of {_duration(second.seconds)}"
    )
    try:
        later = run(replace(second, seconds=left))
    except PlanError:
        if first is None:
            raise
        return _staged(first, FIRST_STAGE, f"{limits}; that run ended with no plan it could answer with, so the plan of the first limit is kept")
    took = _duration(time.perf_counter() - began)
    if first is None:
        assert refused is not None
        return _staged(later, SECOND_STAGE, f"{limits}, since the first run stopped with no plan; {took} in all")
    before, after = plan_cost(first), plan_cost(later)
    if after < before * (1 - 1e-9) or (after <= before * (1 + 1e-9) and proof_words(later).case == PROVED):
        return _staged(later, SECOND_STAGE, f"{limits}; it made this plan at {after:,.2f} Chaos, against {before:,.2f} Chaos at the first limit; {took} in all")
    return _staged(first, FIRST_STAGE, f"{limits}; its best plan cost {after:,.2f} Chaos, no less than the {before:,.2f} Chaos of this plan, so this plan is kept; {took} in all")


class NotModelled(PlanError):
    """A given route names an action the model does not hold for its target's item (a deferred method, OR-37, or a label no action bears):
    its route cannot be priced, and `labels` are the actions, by name (#1442)."""

    def __init__(self, labels: tuple[str, ...]) -> None:
        self.labels = labels
        super().__init__(f"{', '.join(labels)} {'is' if len(labels) == 1 else 'are'} not modelled")


def guide_plan(data: GameData, target: Target, prices: PriceFile, labels: tuple[str, ...], settings: PlanSettings = PlanSettings()) -> Plan:
    """The plan a given route (a guide's) is priced on with its OWN actions (#1442): the target's own start item, and the actions of the
    catalog that bear the route's `labels` (`cli._route.route_actions`) as the offers, priced at `prices`, with nothing solved.

    The route is a fixed policy, evaluated exactly on its own reach (`cli._route.evaluate_route`), so its cost needs no search and no plan of
    the planner's: only its actions, the model of the item they act on and the start. It is therefore the same whichever offers the
    planner's own search happened to run (the groups of `_rounds`). The plan is made as one a route is judged against (`judges_route`): the
    quality and the implicit stay in the model, since a guide may name the catalyst or the orb that sets them. A catalyst quality or a base
    implicit that NO action of the route changes is left out of the model instead, as the planner's own plan leaves it to a finish after
    the mods (`_quality_finish`, `_implicit_finish`): the route could never reach it, so the plan gets those finishes as its last steps
    (`Plan.finish_steps`), which follow the route's goals when it is evaluated, and the route's cost is of the whole craft as the planner's
    plan's is (#1234); a finish the route keeps in its model is in its own steps. Raises `NotModelled` naming each label no action of the catalog bears on this item, and `PlanError` as `make_plan` does (a label
    the catalog bears but the item never takes, no price for the start item)."""
    if not labels:
        raise PlanError("the guide's route names no action (only `restart`, or a file that cannot be read): there is nothing to price")
    missing = unmodelled_labels(data, target.start_item, labels, influenced=False)  # a route's step is read on this item's own labels (#2128)
    if missing:
        raise NotModelled(missing)

    def made(asked: Target, start: StartPrice | None = None) -> Plan:
        return make_plan(
            data, asked, prices, start_price=settings.start_price, start_price_of=start, price_source=settings.price_source, solve_it=False,
            with_risk=False, judges_route=True, route_actions=labels, methods=labels, strands=settings.strands,
        )  # fmt: skip

    plan = made(target)
    named = [priced.offer.action for priced in plan.offers if priced.label in labels]
    # an action that sets, changes or reads the quality (or the implicits), or corrupts the item, keeps it in the model, as `holds` keeps it for the planner
    quality_left = _quality_finish.applies(target) and not any(
        (adds := action.adds(data)).quality or adds.only_quality or adds.corrupts or action.reads(data).quality for action in named
    )
    implicit_left = _implicit_finish.applies(data, target) and not any(
        (adds := action.adds(data)).implicits or adds.corrupts or action.reads(data).implicits for action in named
    )
    if not (quality_left or implicit_left):
        return plan
    # the start item is the one the target describes, priced as it (OR-3): its key is computed from the whole target (`make_plan`'s `priced_as`)
    mods = replace(target, quality=None if quality_left else target.quality, implicits=() if implicit_left else target.implicits)
    plan = made(mods, plan.start_price)
    # what the route leaves out it does after its mods as the planner's plan does: the finish steps follow its goals, so its cost is of the
    # whole craft as the plan's is (#1234; the catalysts and orbs of every type, as the planner's own finish takes them)
    try:
        quality = _quality_finish.plan_quality_finish(data, target, prices, settings.price_source) if quality_left else None
        implicit = _implicit_finish.plan_implicit_finish(data, target, prices, settings.price_source) if implicit_left else None
    except (_quality_finish.QualityFinishRefused, _implicit_finish.ImplicitFinishRefused, OutOfScopeError) as error:
        raise PlanError(str(error)) from error
    return with_finishes(plan, quality, implicit)


def progress() -> Callable[[str], None] | None:
    """Where the phases of a long plan are said (`_packed.PROGRESS`), or None when nobody listens."""
    return _packed.PROGRESS


def say_progress_to(sink: Callable[[str], None] | None) -> Callable[[str], None] | None:
    """Say the phases of a long plan to `sink` from now on (None: to nobody); returns the sink before, for the caller to put back."""
    previous = _packed.PROGRESS
    _packed.PROGRESS = sink
    parallel.say_to(sink)  # and each pool that forks fewer workers than asked (#2074)
    return previous
