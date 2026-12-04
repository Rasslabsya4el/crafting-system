"""The rounds keep their pattern model from one round to the next: the growth's and the queue's after it (#2051, board #1434 H94, H101).

Each growth round (`_rounds.widen`) built its bound from nothing, though most rounds offer what the round before offered and a few offers
more or fewer: on R20 four rounds of about 1,000 s each rebuilt the same 4,000 keys, and after the growth 22 rounds of the queue (the plan's
support and one group, a dozen offers) each built from nothing and stopped at a third of them (H101). A `KeptModel` lives for one run of
the rounds (`_rounds.widen`: the growth and the queue after it) and holds the builder
of the last round whose bound was built on the plain path (no offers' floors, no pieces: `_pattern_bound.pattern_lower_bound`), with the
abstraction and the start it was built on.

A round on the plain path asks it for its abstraction (`take`) before its search; a round on the offers' floors (many offers) or counted in
pieces neither asks nor drops it, and the kept model waits for the next plain round. The kept builder serves the round when:

* the abstraction keeps it (`abstraction._keeping.keeps`): enabling the round's actions on the kept abstraction changes no key or kernel it made,
  whether the round's own states are the same or coarser;
* the start is the kept start, the offers of one label are one action, and the ruined keys' test still holds with the round's offers;
* the size rule: extending costs at most what a build from nothing costs, in the build's own unit, a (key, offer) pair (`_pattern.Tally`).
  Extending gives each expanded key of the kept model the offers added; a build from nothing gives each key its model reaches every offer of
  the round, and its model reaches at least the kept keys that the round's held offers reach from the start. So the kept builder is extended
  when `expanded keys x offers added <= keys reached x offers of the round`. A kept model much larger than the round needs (R04's round 3:
  38,780 keys where the round reaches 8,099; 139 s by reuse against 41 s) is built again.

Served, the round runs on the kept abstraction, its own actions enabled (`_keeping.enable`): its bound, its search and its plan, so the keys
the search reads are the model's by construction. It runs on a copy of it that shares its kinds, numbers and memos and has notes of its own
(the model gaps and prunings its search meets), so a plan says only what its own round met. The bound is the kept builder extended by the
offers it lacks, its rows masked to the round's offers (the offer numbers renumbered to their positions in the round), and solved as the
plain path solves its model. A key reached only through a dropped offer stays, unreachable: it changes no value the round reaches. Not
served, the round builds its own and the kept builder waits for a later round: the round's own plain build replaces it once complete. Before
H101 a refused round let it go (one builder in memory), and on R20 one refused group after the growth (a veiled or a fracturing method)
would have left every later group to build from nothing, each stopped at a third of the keys; the cost is the kept builder's memory beside
the round's own build, under the same net. An extension that a net stops or that raises leaves offers built at some keys only: the kept builder is let go, and a stopped
one's bound is the start alone (every key a tip at the cheapest offer), a lower bound all the same.

What the size rule leaves out, said here: a key the added offers find is given every offer the builder holds, the dropped ones too, so the
kept model grows towards the union of the offers held since it was built; and on a finer kept model the keys reached are finer keys, more
than the round's own model would hold. A round that adds no offer builds nothing and is always served: it pays the mask and the solve of
the kept rows, where a build from nothing pays its own solve and every pair.

`KEEPS` False turns it off: every round builds from nothing, as before (the tests compare the two).
"""

import copy
import dataclasses
import time
from collections.abc import Callable, Sequence

import numpy as np

from crafting_system.abstraction import Abstraction, CompressedState
from crafting_system.abstraction._keeping import FINER, enable, keeps
from crafting_system.abstraction._packed_rows import Held, Rows
from crafting_system.abstraction._pattern import CHOICE, PatternBuilder, PatternModel, PatternOffer, Ruin

KEEPS = True  # the rounds keep their model from round to round (#2051); False: every round builds its bound from nothing


class KeptModel:
    """The pattern builder the rounds keep from one to the next (see the module text)."""

    def __init__(self, say: Callable[[str], None] | None = None) -> None:
        self.say = say or (lambda _text: None)
        self.builder: PatternBuilder | None = None
        self.ab: Abstraction | None = None
        self.armed: Abstraction | None = None  # the abstraction `take` gave the round whose bound is to extend the kept builder
        self.asked = 0.0  # when the last round asked (`take`)
        self.reused = 0  # rounds whose bound extended the kept builder (for the tests and the run's lines)
        self.verdicts: list[str] = []  # each round's verdict, in order: "same", "finer", "refused: ...", "rebuilt: ...", "none kept"

    def drop(self) -> None:
        if self.builder is not None:
            self.builder.close()
        self.builder = self.ab = self.armed = None

    def take(self, own: Abstraction, start: CompressedState, item, offers: Sequence[PatternOffer]) -> tuple[Abstraction, CompressedState]:
        """The abstraction and start the round runs on: the kept ones when the kept builder serves it (`armed`), else its own (`own`, `start`)."""
        self.armed = None
        if self.builder is None:
            self.verdicts.append("none kept")
            return own, start
        self.asked = time.perf_counter()
        keeping = keeps(self.ab, own)
        if keeping.verdict is None:
            return self._refuse(f"refused: {keeping.why}", own, start)
        kept_start = self.ab.compress(item)
        if kept_start != self.builder.start:
            return self._refuse("refused: another start", own, start)
        held = {offer.label: offer for offer in self.builder.offers}
        if any(offer.label in held and held[offer.label].action != offer.action for offer in offers):
            return self._refuse("refused: a label names another action", own, start)
        adding = [offer for offer in offers if offer.label not in held]
        work, scratch = self._sizes(offers, len(adding))
        if work > scratch:
            return self._refuse(f"rebuilt: extending costs {work:,} key-offer pairs, a build from nothing at least {scratch:,}", own, start)
        if self.builder.ruin is not None and Ruin.of(self.ab, [*self.builder.offers, *adding]) is None:
            return self._refuse("refused: the ruined keys' test does not hold with the round's offers", own, start)
        enable(self.ab, own._actions)  # the actions `keeps` judged: those the round's own abstraction was made with
        twin = self.builder.pattern._twin
        if twin is not None:
            enable(twin, own._actions)
        self.verdicts.append(keeping.verdict)
        self.say(
            f"kept model: the round's states are {'finer in' if keeping.verdict == FINER else 'those of'} the kept model's; it is extended by "
            f"{len(adding):,} offers ({work:,} key-offer pairs, against at least {scratch:,} from nothing; asked in {time.perf_counter() - self.asked:.1f} s)"
        )
        # the round's own view of the kept abstraction: the same kinds, numbers and memos (one object each), and notes of its own, so the model
        # gaps and prunings its search meets are its plan's alone (`_plan.finished` reads them off the plan's abstraction), as on a round of its own
        mine = copy.copy(self.ab)
        mine.gaps, mine.prunings = own.gaps, own.prunings  # the round's own notes (what was solved on `own` before, its donors', included)
        mine.__dict__.pop("prime_stopped", None)  # a stop of the side-by-side work is said of the round it stopped
        self.armed = mine
        return mine, kept_start

    def _refuse(self, why: str, own: Abstraction, start: CompressedState) -> tuple[Abstraction, CompressedState]:
        """The round builds its own bound; the kept model stays for a later round (its own build replaces it once complete, `adopt`)."""
        self.verdicts.append(why)
        self.say(f"kept model: not used, {why}; the bound is built from nothing, the kept model waits (asked in {time.perf_counter() - self.asked:.1f} s)")
        return own, start

    def _sizes(self, offers: Sequence[PatternOffer], adding: int) -> tuple[int, int]:
        """The key-offer pairs of extending the kept builder by `adding` offers, and of a build from nothing of `offers` (a lower count: the
        kept keys the round's held offers reach from the start, each given every offer of the round)."""
        builder = self.builder
        work = int(sum(builder.expanded)) * adding
        if adding == 0:
            return 0, 0
        rows = builder.rows.frozen()
        labels = {offer.label for offer in offers}
        ok = np.array([offer.label in labels for offer in builder.offers] + [True], dtype=bool)  # the last: CHOICE, a step of a relaxed draw
        offer = np.where(rows.offer == CHOICE, len(builder.offers), rows.offer)
        usable = ok[offer]
        seen = np.zeros(len(rows), dtype=bool)
        seen[builder.start_id] = True
        frontier, kernels, met = [builder.start_id], builder.kernels, set()
        while frontier:
            found = []
            for k in frontier:
                a, b = int(rows.ptr[k]), int(rows.ptr[k + 1])
                for j in range(a, b):
                    kernel = int(rows.kernel[j])
                    if not usable[j] or kernel in met:
                        continue
                    met.add(kernel)
                    for successor in kernels[kernel][0]:
                        if successor >= 0 and not seen[successor]:
                            seen[successor] = True
                            found.append(successor)
            frontier = found
        return work, int(seen.sum()) * len(offers)

    def adopt(self, builder: PatternBuilder, abstraction: Abstraction) -> None:
        """Keep `builder`, whose complete model a round built from nothing on the plain path."""
        if self.builder is not builder:
            self.drop()
        self.builder, self.ab = builder, abstraction

    def serves(self, abstraction: Abstraction) -> bool:
        """Whether the bound of a round on `abstraction` extends the kept builder (`take` armed it for that abstraction)."""
        return self.armed is not None and self.armed is abstraction and self.builder is not None

    def extend(self, offers: Sequence[PatternOffer], stop, say) -> tuple[PatternModel, str | None]:
        """The kept builder extended by the offers of `offers` it lacks, its model masked to `offers` (offer number = position in `offers`), and
        the reason a net stopped the extension (the model is then the start alone, and the kept builder is let go)."""
        builder = self.builder
        self.armed = None
        held = {offer.label for offer in builder.offers}
        adding = [offer for offer in offers if offer.label not in held]
        builder.stop, builder.progress, builder.began, builder.grow = stop, say, time.perf_counter(), True
        try:
            model = builder.extend(adding)
        except BaseException:  # the offers added are built at some keys only: the builder serves no later round
            self.drop()
            raise
        finally:
            if self.builder is not None:
                builder.close()
        if model.stopped is not None:  # the kept keys do not all hold the offers added: only the start stands (every key a tip)
            reason = model.stopped
            self.drop()
            start = model.keys[0]
            alone = dataclasses.replace(
                model, keys=[start], goal=[model.goal[0]], actions=Rows.of([[]]), kernels=[], index={start: 0}, expanded=[False], narrow=Held(),
                ruined=None, stats=dataclasses.replace(model.stats, keys=1, goal_keys=int(model.goal[0]), kernels=0, abstract_actions=0, abstract_edges=0),
            )  # fmt: skip
            return alone, reason
        self.reused += 1
        where = {offer.label: p for p, offer in enumerate(offers)}
        position = np.array([where.get(offer.label, -1) for offer in builder.offers] + [CHOICE], dtype=np.int64)
        rows = model.actions
        mapped = position[np.where(rows.offer == CHOICE, len(builder.offers), rows.offer)]
        keep = mapped != -1
        owner = rows.owner()[keep]
        ptr = np.zeros(len(rows) + 1, dtype=np.int64)
        np.cumsum(np.bincount(owner, minlength=len(rows)), out=ptr[1:])
        masked = dataclasses.replace(model, actions=Rows(ptr, mapped[keep].astype(rows.offer.dtype), rows.kernel[keep]), narrow=Held())
        return masked, None
