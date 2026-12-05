"""A finished `Plan` as the world a short recipe runs in (#1816): the planner's own kernel (`offer_action`), the plan's goal, its start
item and price, its finish steps, what a player sees on an item (`Look`), what an essence or a bench craft always gives, the wanted mods
and the prices in a player's words."""

from __future__ import annotations

import math
import re
from typing import Hashable

from ..actions import NotApplicableError, OutOfScopeError, forced_mod_id, tiers_of
from ..items import Item
from ..items.model import MAX_ITEM_LEVEL, Rarity, capacity
from ..items.tiers import mod_tier
from ..items.words import base_words, mod_words_of
from ..prices.price_marks import price_marks
from ._offers import RESTART, WipeToStart, restarts_at
from ._plan import Plan, offer_action
from ._recipe import FinishLine, Guarantee, Look, MemoryPace, PriceNote, RecipeRefused, StartItem, WantedMod

UNKNOWN = "unknown"  # `peek`: the walked graph does not say (not a refusal)
LET_GO_SHARE = 0.6  # `let_go` drops the abstraction's memos once the process holds this share of its memory net
FULL_SHARE = 0.85  # `memory_full`: the share of the net a walk may fill
PEEK_BUILDS_PER_MB = 2.857  # kernels `peek` builds beyond the plan's graph between two `let_go` calls, per MB of the run's memory net
# (a memory guard of the machine, not a rule: 20,000 at a 7,000 MB net; the share check `_over_share` stops it earlier on large kernels)


def net_mb() -> float:
    """The run's memory net in MB: the one the run set (`parallel.memory_net`), else `budget.default_memory_mb()` (a share of the
    machine), else 8,192 where the machine does not say (OR-40: a setting of the machine, not a constant of one)."""
    from .. import budget, parallel

    return parallel.active_memory_net() or budget.default_memory_mb() or 8_192.0


def peek_builds() -> int:
    return int(PEEK_BUILDS_PER_MB * net_mb())


def _generic(line: str) -> str:
    return re.sub(r"\(?[\d.]+-[\d.]+\)?|[\d.]+", "#", line)


def _first_line(text: str) -> str:
    return text.split(" / ")[0]


class PlanWorld:
    """`RecipeWorld` of a finished plan."""

    def __init__(self, plan: Plan) -> None:
        self.plan = plan
        ab = plan.abstraction
        self.data = data = ab.data
        self.base_id = ab.base_id
        self.offers = {str(o.label): o for o in plan.offers}
        self._walked = getattr(plan.policy, "walked", None)  # a packed plan's policy keeps the graph it was solved on
        self._laws: dict = {}
        self._built = 0  # kernels `peek` built since the last `let_go`
        self._builds = 0  # kernels built beyond the walked graph in all
        self._pace = MemoryPace()  # when `peek`'s builds ask the memory net: every 200, and by time (a large craft's kernel takes ~0.5 s, #2274)
        self._tag_label = [str(o.label) for o in self._walked.offers] if self._walked is not None else []
        self.start = plan.start
        self.start_price = float(plan.start_price.chaos)
        # starting over is the plan's restart offer, at its price: a given start item has none (it is never bought again), and then no line
        # starts over (#2154: the start price, 0 for a given item, made 'start over' free); where the offer is the wipe of a given start (one
        # Orb of Scouring, #1691) it is used only where the plan's own kernel takes it (`restarts_at`)
        r = self._restart = self.offers.get(RESTART)
        self.restart_price = float(r.cost) if r is not None else math.inf
        # how the recipe says its start over (#2176): the wipe of the item in hand (its orb), or () for a new start item bought again
        self.restart_wipe = tuple(r.offer.resources) if r is not None and isinstance(r.offer.action, WipeToStart) else ()
        self._restarts: dict = {}
        self.finish = tuple(FinishLine(f.label, f.goal, float(f.uses), float(f.priced.cost), f.approximate) for f in plan.finish_steps)
        self.plan_mean = float(plan.craft_mean) + self.start_price
        self._caps = {}
        self._sides = {}
        self._essences = {}  # the mods the recipe's essences force (`_route_essences`), set by `wanted_for`; none until then
        self._tiers = None  # the tiers of the mods that can spawn on the base with the start's influences (`_tier`)
        self.wanted = tuple(self._wanted(leaf) for leaf in ab.goal.leaves)
        self.start_item = self._start_item()
        self.price_day = plan.prices.fetched_at.date().isoformat()
        self.price_words = f"league {plan.prices.league}, fetched {self.price_day}"  # as the route page's "Prices" field says it
        self._notes = self._prices()

    def restarts_at(self, state) -> bool:
        """Whether the plan's restart can be used on `state`, by the planner's own law (`_offers.restarts_at`, the one the search keeps): never
        at the start itself, a re-buy everywhere else, a wipe where one Orb of Scouring gives the start back; False where the plan has none."""
        r = self._restart
        if r is None:
            return False
        found = self._restarts.get(state)
        if found is None:
            found = self._restarts[state] = restarts_at(self.plan.abstraction, r.offer.action, state, self.plan.start)
        return found

    # -- the kernel
    def _graph(self, state, action: str):
        """The action's (cost, outcomes) as the plan's walked graph holds them, or None where it does not (a state not walked, an offer
        pruned there or merged into a cheaper one of the same kernel): read the same as `offer_action`'s, without computing them again."""
        W = self._walked
        if W is None:
            return None
        i = W.index.get(state)
        if i is None:
            return None
        g = W.graph
        for a in range(int(g.act_ptr[i]), int(g.act_ptr[i + 1])):
            if self._tag_label[int(g.act_tag[a])] == action:
                k = int(g.act_kernel[a])
                law = self._laws.get(k)
                if law is None:  # one list per kernel: items that share a law share it (the recipe routes it once)
                    succ = g.k_succ[g.k_ptr[k] : g.k_ptr[k + 1]].tolist()
                    law = self._laws[k] = tuple((W.states[j], w) for j, w in zip(succ, g.kernel_weights(k)) if w > 0)
                return float(g.act_cost[a]), law
        return None

    def use(self, state: Hashable, action: str):
        o = self.offers.get(action)
        if o is None:
            return None
        if (got := self._graph(state, action)) is not None:
            return got
        self._builds += 1
        try:
            a = offer_action(self.plan.abstraction, o, state, self.plan.start)
        except NotApplicableError:
            return None
        except OutOfScopeError as error:  # the model has no rule here: not a refusal of the game, and never priced as one (OR-13)
            raise RecipeRefused("not modelled", f"'{action}' meets an item no admitted rule covers ({error}); no price is given") from error
        if a.extra_inputs:
            raise RecipeRefused("second item", f"'{action}' takes a second item: not a step of a short recipe")
        return float(a.cost), tuple((t, w) for t, w in a.outcomes if w > 0)  # not kept here: a big search builds many (R17, 8 GB)

    def peek(self, state: Hashable, action: str):
        """What the search may ask without building a kernel: the action's (cost, outcomes) where the plan's walked graph holds it, None
        where the game refuses it; where the graph does not hold it (a state the plan never walked, an action pruned there) the kernel is
        built, up to `peek_builds()` since the last `let_go`, then `UNKNOWN` (R17: unbounded, those kernels filled 8 GB)."""
        if self._walked is None:
            return self.use(state, action)
        got = self._graph(state, action)
        if got is not None:
            return got
        if self._built >= peek_builds():
            return UNKNOWN
        if self._pace.due() and self._over_share():  # a memory net, not only a count: an essence's kernel is large
            self._built = peek_builds()
            return UNKNOWN
        self._built += 1
        return self.use(state, action)

    def built(self) -> int:
        """How many kernels this world built beyond the plan's walked graph so far."""
        return self._builds

    @staticmethod
    def memory_full() -> bool:
        """Whether the process holds `FULL_SHARE` of its memory net (a walk stops there: a draft whose reach does not fit is not priced)."""
        from .. import parallel

        held = parallel.own_mb()
        return held is not None and held >= FULL_SHARE * net_mb()

    @staticmethod
    def _over_share() -> bool:
        from .. import parallel

        share = LET_GO_SHARE * net_mb()
        held = parallel.own_mb(share)  # the resident size, read in microseconds, answers while under the share (#2274: asked by time now)
        return held is not None and held >= share

    def let_go(self) -> None:
        """Between a search's stages and every so many pairs of a walk: start counting `peek`'s builds again, and drop the abstraction's
        memos (the label distributions its kernels are built from) once the process holds `LET_GO_SHARE` of its memory net."""
        self._built = 0
        if not self._over_share():
            return  # the memos are what makes the next kernels cheap (R17: dropping them each time cut a walk to 50 pairs a second)
        release = getattr(self.plan.abstraction, "release_memos", None)
        if release is not None:
            release()

    def is_goal(self, state) -> bool:
        return bool(self.plan.is_goal(state))

    # -- the plan itself (what the recipe search reads, `_recipe_search`)
    def plan_action(self, state) -> str | None:
        """The label of the plan's own action on `state`, None on a goal or an item the plan does not meet."""
        pol = self.plan.policy
        offer = getattr(pol, "offer", None)
        if offer is not None:  # a packed policy names its offer without building the action
            try:
                return str(offer(state).label)
            except KeyError:
                return None
        a = pol.get(state)
        return None if a is None else str(a.label)

    def plan_value(self, state) -> float | None:
        """The plan's expected cost of the mods from `state` (the finish, the same on every goal, left out), None where it has none."""
        v = self.plan.solution.values.get(state)
        return None if v is None else float(v)

    # -- what a player sees
    def _side(self, mod_id: str) -> str | None:
        if mod_id not in self._sides:
            m = self.data.mods.get(mod_id)
            self._sides[mod_id] = getattr(m, "generation_type", None)
        return self._sides[mod_id]

    def _cap(self, rarity: str) -> tuple[int, int]:
        if rarity not in self._caps:
            c = capacity(self.data, self.base_id, Rarity(rarity))
            self._caps[rarity] = (c.prefix, c.suffix)
        return self._caps[rarity]

    def look(self, s) -> Look:
        f = s.flags
        flags = set()
        pre = suf = 0
        for x in s.slots:
            if x.side.value == "prefix":
                pre += 1
            else:
                suf += 1
            c = any(int(v) for v in x.contribution)
            if x.crafted:
                flags.add("crafted"); flags.add("crafted:" + x.kind)
            elif x.kind.startswith("Veiled"):
                flags.add("veiled")
            elif x.kind.startswith("^") and not c:
                flags.add("unveiled")
        for e in s.fractured:
            flags.add("fractured"); flags.add("fractured:" + e.mod_id)
            side = self._side(e.mod_id)
            if side == "prefix":
                pre += 1
            elif side == "suffix":
                suf += 1
        if f.corrupted:
            flags.add("corrupted")
        if f.unopened:
            flags.add("unopened")
        for i in f.influences:
            flags.add("influence:" + i.value)
        if s.imprints:
            flags.add("imprint")
        for e in s.offer:
            flags.add("offer")
        cp, cs = self._cap(f.rarity.value)
        return Look(f.rarity.value, tuple(int(v) for v in s.status), cp - pre, cs - suf, frozenset(flags))

    def guarantee(self, action: str) -> Guarantee | None:
        """The one mod the action always adds, by the action's own contract (`Action.adds`: an essence's forced mod, a bench craft's mod),
        and whether it rolls every other mod anew (an essence erases the rest but the fractured mods)."""
        o = self.offers.get(action)
        if o is None:
            return None
        try:
            adds = o.offer.action.adds(self.data, self.plan.simulated_start)
        except Exception:  # an action whose contract cannot say it for this item: nothing is claimed
            return None
        if not adds.named or len(adds.named) != 1:
            return None
        (mid,) = adds.named
        name = self._mod_name(mid)
        if action in {e.name for e in self.data.essences.values()}:  # an essence's own mod, by its essence (OR-47)
            word, sep, _ = action.partition(" ")
            name = f"{_first_line(mod_words_of(self.data, mid))} · " + (f"from the {word} essence" if sep else f"from the {action}")
        return Guarantee(name, self._side(mid) or "", bool(adds.draws and not adds.keeps_crafted))

    # -- words
    def flag_words(self, flag: str) -> str:
        head, _, rest = flag.partition(":")
        if head == "fractured":
            return f"{self._mod_name(rest)} · fractured" if rest else "a fractured mod"
        if head == "crafted":
            return f"{_first_line(mod_words_of(self.data, rest))} · crafted" if rest else "a bench-crafted mod"
        if head == "influence":
            return f"{rest.capitalize()} influence"
        return {"corrupted": "corrupted", "unopened": "as bought, its mods not looked at", "veiled": "a Veiled mod",
                "unveiled": "an unveiled mod", "imprint": "an imprint of it kept", "offer": "an unveil choice open"}.get(head, head)

    def _tier(self, mid: str) -> int | None:
        """The mod's tier on the base with the start item's influences, as the route page reads it (`page_tiers`, #980: a Hunter bow's
        Chaos Damage over Time is tier 1 of its own ladder); the base's own ladder where the influences add none."""
        if self._tiers is None:
            table: dict = {}
            influences = frozenset(self.plan.start.flags.influences)
            if influences:
                try:
                    probe = Item.build(self.data, base_id=self.base_id, item_level=MAX_ITEM_LEVEL, rarity=Rarity.RARE, influences=influences)
                    table = dict(tiers_of(self.data, probe))
                except Exception:  # an item class with no influence pool: the base's ladder
                    table = {}
            self._tiers = table
        if mid in self._tiers:
            return int(self._tiers[mid])
        try:
            return mod_tier(self.data, self.base_id, mid)
        except Exception:
            return None

    def _route_essences(self) -> dict:
        """The mods the essences the recipe uses force on the base, each with the note of its essence (`from the Shrieking essence`), as the
        route page reads them from the essences the route uses (OR-47, `_route_card.essence_notes`); set by `wanted_for`."""
        return self._essences

    def wanted_for(self, actions) -> tuple[WantedMod, ...]:
        """The wanted mods as a recipe of `actions` says them: a mod an essence among them forces carries that essence (OR-47)."""
        by_name = {e.name: e for e in self.data.essences.values()}
        found: dict = {}
        for label in dict.fromkeys(actions):
            e = by_name.get(label)
            mid = None if e is None else forced_mod_id(self.data, e, self.base_id)
            if mid is not None:
                word, sep, _ = e.name.partition(" ")
                note = f"from the {word} essence" if sep else f"from the {e.name}"
                found[mid] = note if mid not in found else f"{found[mid]} or {note}"
        self._essences = found
        try:
            return tuple(self._wanted(leaf) for leaf in self.plan.abstraction.goal.leaves)
        finally:
            self._essences = {}

    def _note(self, mid: str) -> str:
        """The note of a mod line in the one format of the route page (OR-15, OR-47): `T1`, `crafted`, and for a mod an essence of the
        plan forces `T2` (the same mod rolled with no essence keeps its tier; a recipe step can be reached
        both ways), the essence alone for a mod with no tier; "" where none applies."""
        if "Master" in mid:
            return "crafted"
        t = self._tier(mid)
        essence = self._route_essences().get(mid)
        if t:
            # its tier alone: the same mod rolled with no essence keeps its tier (OR-47; #2106: "T1 or from the Deafening essence" read as two mods)
            return f"T{t}"
        if essence:
            return essence
        found = sorted((e.level, e.name) for e in self.data.essences.values() if forced_mod_id(self.data, e, self.base_id) == mid)
        if found:
            word, sep, _ = found[0][1].partition(" ")
            return f"from the {word} essence" if sep else f"from the {found[0][1]}"
        m = self.data.mods.get(mid)
        return "essence only" if m is not None and getattr(m, "is_essence_only", False) else ""

    def _mod_name(self, mid: str) -> str:
        words = _first_line(mod_words_of(self.data, mid)) if " / " not in mod_words_of(self.data, mid) else mod_words_of(self.data, mid)
        note = self._note(mid)
        return f"{words} · {note}" if note else words

    def _wanted(self, leaf) -> WantedMod:
        ok = sorted(leaf.tier_ok if leaf.tier_ok is not None else leaf.mod_ids)
        if not ok:
            ok = sorted(leaf.mod_ids)
        tiers = [(self._tier(mid), mid) for mid in ok]
        lines = [_first_line(mod_words_of(self.data, mid)) for _, mid in tiers]
        side = self._side(ok[0]) or "" if ok else ""
        generic = _generic(lines[0]) if lines else "?"
        known = sorted(t for t, _ in tiers if t is not None)
        if all(mid.startswith(("EinharMaster", "JunMaster")) or "Master" in mid for mid in ok):
            return WantedMod(f"{lines[0]} · crafted", generic, side)
        if not known:
            note = self._note(ok[0]) if ok else ""
            return WantedMod(f"{lines[0]} · {note}" if lines and note else (lines[0] if lines else generic), generic, side)
        if len(known) == 1:
            return WantedMod(f"{lines[0]} · T{known[0]}", generic, side)  # its tier alone (OR-47, #2106)
        by_tier = sorted((t, line) for (t, _), line in zip(tiers, lines) if t is not None)
        if len(by_tier) <= 3:  # each accepted roll with its tier (exact tiers, the owner's reading rule)
            return WantedMod(" or ".join(f"{line} · T{t}" for t, line in by_tier), generic, side)
        return WantedMod(f"{generic} · T{known[0]} to T{known[-1]}", generic, side)

    def _start_item(self) -> StartItem:
        s = self.plan.start
        f = s.flags
        others = "none"
        if s.slots:
            others = "; ".join(("bench craft " + x.kind) if x.crafted else (f"a wanted {x.side.value}" if any(int(v) for v in x.contribution) else f"an unwanted {x.side.value}") for x in s.slots)
        rarity = f.rarity.value
        if f.unopened:  # a listing bought as it is: the rarity is the one its price was looked up for (#2135 d), not the state's stand-in
            rarity = _listed_rarity(self.plan.start_price.searched) or rarity
        return StartItem(
            base=base_words(self.data, self.base_id), rarity=rarity, item_level=self.plan.abstraction.item_level,
            influences=tuple(sorted(i.value for i in f.influences)), fractured=tuple(self._mod_name(e.mod_id) for e in s.fractured),
            other_mods=others, price=self.start_price, as_listed=bool(f.unopened))

    def prices_of(self, actions) -> tuple[PriceNote, ...]:
        sp = self.plan.start_price
        marks = tuple(x for x in (sp.taken_for, sp.mark, None if sp.taken_for or sp.mark else f"price source: {sp.source}") if x)
        out = {"start item": PriceNote(f"the start item ({self.start_item.base})", float(sp.chaos), marks)}
        for a in actions:
            for n in self._notes.get(a, ()):
                out.setdefault(n.name, n)
        return tuple(out.values())

    def _stand_ins(self, o) -> dict:
        try:
            return dict(o.offer.action.stand_ins(self.data))
        except Exception:  # an action that cannot say it: its resources as priced
            return {}

    def needs(self, action: str) -> str:
        """What one use of `action` takes, in words, where that is more than one thing (a beast craft: its beast and the rare beasts of
        any kind, #2135 c); "" otherwise."""
        o = self.offers.get(action)
        if o is None:
            return ""
        stand = self._stand_ins(o)
        parts = []
        for resource, count, _, _ in o.parts:
            if resource in stand:
                s = stand[resource]
                parts.append(f"{s.count} × {s.goods}")
            else:
                parts.append(f"{count:g} × {resource}")
        named = any(resource not in action for resource, *_ in o.parts)  # a bench craft paid in Divine or Chaos Orbs: its label names none
        return " and ".join(parts) if len(parts) > 1 or stand or named else ""

    def refusal(self, state, action: str) -> str:
        """Why the game refuses `action` on `state`, in the action's own words (its `NotApplicableError`), a mod id in them said as the mod's
        line (#2260); "" where it does not refuse it or says nothing."""
        o = self.offers.get(action)
        if o is None:
            return ""
        try:
            offer_action(self.plan.abstraction, o, state, self.plan.start)
        except NotApplicableError as error:
            return re.sub(r"\b[A-Za-z_][A-Za-z0-9_]{5,}\b", lambda m: _first_line(mod_words_of(self.data, m.group(0))) if m.group(0) in self.data.mods else m.group(0), str(error))
        except Exception:  # noqa: BLE001  (a reason is words for the player; a model gap is said elsewhere)
            return ""
        return ""

    def parts_of(self, action: str) -> tuple[tuple[str, float], ...]:
        """What one use of `action` (a step's or a finish's) takes, unit by unit: (goods, count) of each part, goods paid as another
        resource said as the goods (#2135 c), as the full plan's shopping list counts them; () for an action that takes nothing."""
        o = self.offers.get(action)
        if o is None:
            o = next((f.priced for f in self.plan.finish_steps if f.label == action), None)
        if o is None:
            return ()
        stand = self._stand_ins(o) if hasattr(o, "offer") else {}
        out: dict[str, float] = {}
        for resource, count, _, _ in o.parts:
            if resource in stand:
                out[stand[resource].goods] = out.get(stand[resource].goods, 0.0) + float(stand[resource].count)
            else:
                out[resource] = out.get(resource, 0.0) + float(count)
        return tuple(out.items())

    def _prices(self) -> dict:
        pf = self.plan.prices
        by: dict = {}
        out: dict = {}
        for o in tuple(self.plan.offers) + tuple(f.priced for f in self.plan.finish_steps):
            stand = self._stand_ins(o) if hasattr(o, "offer") else {}
            for resource, count, chaos, source in o.parts:
                if resource in stand:  # goods no price list holds, paid as another resource: listed as the goods (#2135 c)
                    s = stand[resource]
                    note = out.setdefault(s.goods, PriceNote(s.goods, float(s.each), ("no price list holds them: a fixed price is used",)))
                    by.setdefault(str(o.label), []).append(note)
                    continue
                if resource in out:
                    by.setdefault(str(o.label), []).append(out[resource])
                    continue
                entry = pf.prices.get(resource)
                marks = ()
                if entry is not None and source != "fixed":  # a Chaos Orb is the unit, 1 c by definition (`price_offers`): nothing approximate
                    try:
                        marks = tuple(m.reason for m in price_marks(entry, pf, None))
                    except Exception:
                        marks = ()
                out[resource] = PriceNote(resource, chaos / count if count else chaos, marks)
                by.setdefault(str(o.label), []).append(out[resource])
        return by


def _listed_rarity(searched) -> str | None:
    """The rarity a bought listing's price was looked up for, in words: "any rarity but Unique" for the trade site's `nonunique`."""
    try:
        option = searched["query"]["filters"]["type_filters"]["filters"]["rarity"]["option"]
    except (KeyError, TypeError):
        return None
    return {"nonunique": "any rarity but Unique"}.get(option, option)


def plan_world(plan: Plan) -> PlanWorld:
    return PlanWorld(plan)
