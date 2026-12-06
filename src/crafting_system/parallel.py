"""A process pool that gives the same answers for any number of workers (ticket #250).

Shared infrastructure, outside the twelve modules: it imports none of them (like `config.py`), only `budget`, which imports nothing.

`worker_count()` is the pool size: the cores of the machine, or `CRAFTING_WORKERS` (1 means serial: no process is
started and the callers run their own serial code, unchanged). A caller that can split a job into independent
pieces makes a `WorkerPool(factory, args)` and `map`s a module-level function over the pieces:

* the pieces are cut in fixed-size chunks in the order given, and the results come back in that order, so the list
  `map` returns is the list a plain loop would build, whatever the number of workers or the order they finish in;
* each worker builds its own state once, `factory(*args)`, and the function reads it with `context()`; nothing is shared
  between workers, so what a piece returns may depend only on the piece and on what the factory built from `args`;
* a piece never draws from a random stream shared with another piece (a random job gives each piece its own seed).

A run with a memory net (`memory_net(mb)`, ticket #626, OR-12) reads, while it waits on the workers, the memory of this process and its
workers together (`held_mb`): the workers are processes of their own, and a net that read this process alone let four of them take a
runner's 16 GB while the caller held 0.7 GB. Past the limit the workers are killed and `MemoryNetReached` says so. A reading comes too late
for what a fork takes at once, though: a forked worker copies the pages of this process as it reads its objects, about 1.6 GB a second, so
before the workers are forked the net is asked for what each worker will hold of its own, and a pool forks only the workers it has room for
(`fork_room`, #1813). A worker is charged what the workers of its kind of pool were measured to hold of their own (their private pages,
`COPY_SECONDS` after their fork or at the pool's end if sooner): the share of this process they copied, and the MB they made in mappings of
their own (#2326), times a margin (`MARGIN`), never under `LEAST_SHARE` of this process; a kind not measured yet is charged what the workers of
any kind of this run were measured to hold, and only before any worker of the run was measured a full copy (#2074, #2326). A pool that forks
fewer workers than asked says so (`say_to`).

Where `fork` exists (Linux, macOS) the workers are forked, so `args` are inherited and not pickled; elsewhere (Windows)
they are spawned and `args` are pickled once per worker, which is why the game data's read-only mappings get a pickler
here (`types.MappingProxyType` has none).

A forked pool holds the objects of this process frozen (`gc.freeze`) from just before the fork until the pool closes (#1345). A fork shares
its parent's pages until either side writes one, and the cyclic garbage collector writes into the header of every object it walks: the first
collections in a worker walked the parent's whole heap and made each worker a private copy of most of it within a second (R13, a 5 GB
process: about 1.7 GB per worker in one second and 2 GB in 20 s, so three workers took the run to its 12 GB net at the search's round 2; a
stand-in heap of 2.3 GB: 1.7 GB per worker in one second, and 10 to 20 MB once frozen). Frozen objects are walked by neither the workers'
collections nor this process's while the pool lives, so the pages stay shared; the objects made after the fork are collected as before, and
the frozen ones go back to the collector when the pool closes (`gc.unfreeze`, which like `gc.freeze` moves a list and does not walk it). A
pool forked while something else (not a pool) holds objects frozen leaves them frozen when it closes: it cannot tell its own from the others.
Pools open at once in one process share the freeze: the last one to close thaws.
"""

import bisect
import contextlib
import copyreg
import gc
import math
import multiprocessing
import os
import signal
import sys
from collections.abc import Callable, Iterable, Sequence
import time
from concurrent.futures import FIRST_EXCEPTION, Future, ProcessPoolExecutor, wait
from types import MappingProxyType

from crafting_system import budget

WORKERS_ENV = "CRAFTING_WORKERS"
MIN_CHUNK = 1  # a chunk is never smaller than this many pieces
ABANDON_SECONDS = 30.0  # the most an abandoned pool waits for its executor's thread to end (it ends at once once its workers are dead; a bound, not a measure)
WATCH_SECONDS = 0.5  # how often the wait on the workers asks the caller's `stop`, and reads the memory where no memory net is watched
LOOK_SECONDS = 0.1  # how often the wait on the workers reads the memory while a memory net is watched (#2289: its pace by time, `_Pace`)
READ_SHARE = 20.0  # a net's question reads the proportional sizes at most once per this many times what the last reading took (`held_mb`, #1252)

MARGIN = 1.5  # a forked worker is charged this many times the most a worker of its kind copied at once (`worker_share`, #2074)
LEAST_SHARE = 0.20  # and never under this share of this process: what a worker grew to over minutes beside a parent it copied 0.08 to 0.15 of
VOUCH = 3.0  # a kind's measure vouches for a parent up to this many times the largest it was measured beside; past it the charge is at least:
AT_ONCE_SHARE = 0.34  # what R14's search copied at once beside 5.3 GB (#1813: six workers took 10.7 GB in 4 s)
START_SHARE = 1.0  # the share charged before any worker of the run has been measured, and the most a kind not measured yet is charged: a full copy (#1813)
COPY_SECONDS = 10.0  # a pool's workers are measured once: at its first look this many seconds after the fork, or at its end if it lived less

_memory_net: float | None = None  # the limit in MB of the run's memory net (`memory_net`), None when no net is set
# kind of pool -> {the parent's size a worker of it was measured beside, in MB: (the largest share of that parent a worker copied at once, the most
# MB a worker made in mappings of its own)}; the key None holds the same over every kind of the run (`record_worker`, #2326)
_shares: dict[str | None, dict[float, tuple[float, float]]] = {}
_sink: list = [None]  # where a pool that forks fewer workers than asked says so (`say_to`), None: nowhere
_frozen: list = [0, False]  # how many forked pools of this process hold its objects frozen now, and whether they thaw them when the last closes
_dear: list = [-math.inf, None, None]  # when a net's question may next read the proportional sizes, the last reading, and the group's figure read with it (`held_mb`)


class MemoryNetReached(Exception):
    """The memory of this process and its workers passed the run's memory net while it waited on them; the workers were killed."""


class NoRoomToFork(MemoryNetReached):
    """The memory net left no room for one forked worker's copy of this process (`fork_room`, #1813): nothing was forked. Unlike a net met while
    the workers ran, the work fits in this process alone, which holds no copy: a caller may run it here."""


class Stopped(Exception):
    """The caller's own question (`gather`'s `stop`) gave a reason to stop while it waited on the workers; the workers were killed."""


@contextlib.contextmanager
def memory_net(mb: float | None):
    """Set the run's memory net (MB) for the block: every pool `map` inside it watches `held_mb` while it waits (None sets no net)."""
    global _memory_net
    saved, _memory_net = _memory_net, mb
    try:
        yield
    finally:
        _memory_net = saved


def active_memory_net() -> float | None:
    """The limit of the memory net set now, or None."""
    return _memory_net


def _proc_mb(pid: int | str) -> float | None:
    """The proportional resident size (PSS) of a process in MB from /proc, or its resident size where PSS is not given; None without /proc."""
    for name, field in (("smaps_rollup", "Pss:"), ("status", "VmRSS:")):
        try:
            with open(os.path.join(os.sep, "proc", str(pid), name), encoding="utf-8") as handle:
                for line in handle:
                    if line.startswith(field):
                        return int(line.split()[1]) / 1024
        except (OSError, ValueError):
            continue
    return None


def private_mb(pid: int | str) -> float | None:
    """The pages a process holds of its own, in MB (`Private_Clean` and `Private_Dirty` of its `smaps_rollup`: what no other process shares), or
    None where /proc does not give them. A forked worker's private pages are what it copied of its parent and what it made (#2074)."""
    try:
        with open(os.path.join(os.sep, "proc", str(pid), "smaps_rollup"), encoding="utf-8") as handle:
            found = [int(line.split()[1]) for line in handle if line.startswith(("Private_Clean:", "Private_Dirty:"))]
    except (OSError, ValueError, IndexError):
        return None
    return sum(found) / 1024 if len(found) == 2 else None


def mapped_ranges(pid: int | str = "self") -> list[tuple[int, int]] | None:
    """The address ranges a process maps (its `maps` under /proc), sorted, or None where /proc does not give them: read at a fork, they tell a
    worker's pages copied from its parent from those it made (`worker_pages`, #2326)."""
    found = []
    try:
        with open(os.path.join(os.sep, "proc", str(pid), "maps"), encoding="utf-8") as handle:
            for line in handle:
                low, high = line.split(None, 1)[0].split("-")
                found.append((int(low, 16), int(high, 16)))
    except (OSError, ValueError, IndexError):
        return None
    return sorted(found)


def worker_pages(pid: int | str, inherited: Sequence[tuple[int, int]]) -> tuple[float, float] | None:
    """The pages a forked worker holds of its own, in MB, split in two (#2326): those in the mappings it inherited (`inherited`, its parent's
    `mapped_ranges` at the fork), which it copied of its parent as one of them wrote a shared page, and those in mappings it made since, which it
    made; or None where its `smaps` under /proc cannot be read.

    Why the split: a worker's copy grows with its parent (it copies a share of what the parent's objects hold as it reads them), what it makes
    does not (it is its own work). Counted as one share of the parent, a small parent's worker that made 200 MB in its first seconds read as two
    copies of it (annul's first pool beside 253 MB), and a large parent's pool was charged that share again; so a share was noted only beside a
    parent of 1 GB and more, and every pool forked from a smaller one was charged a full copy all run long (fracturing beside 912 MB: 13 pools
    cut). By hand (`.claude/scratch/t2326/proto/split.py`, a 255 MB parent of tuples): a worker that reads them copies 162 MB, all in its
    inherited mappings; one that builds 190 MB of its own holds 1 MB there and 191 MB in new ones (the kernel does not merge a forked process's
    new mapping with an inherited one). A mapping that overlaps those inherited counts as copied at most the size of the overlap, the rest made
    (a heap the allocator grew in place); what a worker makes in an inherited mapping's free room (its allocator reuses free room first) is
    counted as copied, which charges more, never less."""
    starts = [low for low, _ in inherited]
    copied = made = 0
    here: tuple[int, int] | None = None
    own = 0

    def close() -> None:
        nonlocal copied, made
        if here is None:
            return
        # the bytes of this mapping inside the inherited ranges: a mapping inherited and grown in place since (the allocator's brk heap) holds
        # at most that many copied, the rest it made (checker of #2326: 200 MB of medium blocks a worker made in the heap read as copied)
        inside, at = 0, bisect.bisect_right(starts, here[0]) - 1
        at = max(at, 0)
        while at < len(inherited) and inherited[at][0] < here[1]:
            inside += max(0, min(here[1], inherited[at][1]) - max(here[0], inherited[at][0]))
            at += 1
        part = min(own, inside // 1024)
        copied += part
        made += own - part

    try:
        with open(os.path.join(os.sep, "proc", str(pid), "smaps"), encoding="utf-8") as handle:
            for line in handle:
                first = line.split(None, 1)[0] if line.strip() else ""
                if first.startswith(("Private_Clean:", "Private_Dirty:")):
                    own += int(line.split()[1])
                elif "-" in first and not first.endswith(":"):
                    close()
                    low, high = first.split("-")
                    here, own = (int(low, 16), int(high, 16)), 0
    except (OSError, ValueError, IndexError):
        return None
    close()
    return copied / 1024, made / 1024


def own_mb(under: float | None = None) -> float | None:
    """The memory this process alone holds, in MB (its proportional size on Linux, so that a forked worker does not count its parent's pages as
    its own), or None where it cannot be read (#738: a run of the cost figures reads it against the memory net).

    `under` is the limit of the net that asks: while the resident size (`budget.process_mb`, microseconds) is under it, it is the answer, since
    the proportional size is not above it (`held_mb`, #1252)."""
    if under is not None:
        cheap = budget.process_mb()
        if cheap is not None and cheap < under:
            return cheap
    own = _proc_mb("self")
    return own if own is not None else budget.process_mb()


def held_mb(under: float | None = None, paced: bool = True) -> float | None:
    """The memory this process and its live workers hold, in MB, or None where it cannot be read.

    On Linux the sum of the proportional sizes (a page that a fork shares is counted once, split between the processes that share it); on Windows
    and macOS the sum of the resident sizes (`budget.process_mb`: the working set, the resident size; #540, #825), workers included.

    `under` is the limit of a net that asks (#1252). The proportional size (`smaps_rollup` under `/proc`) costs about 8 ms per GB the process
    maps (up to 2.4 s for a process and four workers near a 12 GB net), while two upper figures of the proportional sum cost microseconds
    (`_upper_sum`): the resident sum, since no process's proportional size is above its resident size, and on Linux the group's figure, the
    anonymous pages of the run's control group counted once plus the file pages each process maps (#1258). The cheaper of the two is read
    first, and while it is under `under` it is the answer: the proportional sum is under the limit too, and the net is not reached. Only once it
    reaches the limit is the proportional sum read. With `paced` that reading is made at most once per `READ_SHARE` times what the last one
    took, so the questions of a net take at most about 1/`READ_SHARE` of the time at any size. In between, the answer is the last reading plus
    what the group's figure (`_group_sum`) has grown since it was read with it, never less than the last reading (#1411: the bare reading, up to
    ~48 s stale near 12 GB with four workers growing ~50 MB/s, let R14's bound build pass a 12,288 MB net by 2.4 GB). The proportional sum grows
    by no more than that figure does, but for the file pages' gap (tens of MB): a new or copied anonymous page is counted once in the group's
    `anon`. So a reading that said "under" stops the net at the first question after the memory has passed it. The resident sum is no such
    measure of growth (a copy-on-write copy leaves it as it was: each process already counted the shared page), so where the group's figure
    cannot be read, at the reading or now (no own control group; a worker that has just ended), the last reading is the answer as before, and
    the stop can come up to `READ_SHARE` readings late; on Windows and macOS no workers share pages that way. Without `paced` it is read at each
    question past the upper figure, never late: the wait on the workers asks so (#1258: paced there, four workers passed a 12,000 MB net by up
    to 3 GB). Without `under` the proportional sum is read every time: a figure that is said, and the room check before the arrays grow (#839).
    """
    if under is not None:
        cheap = _upper_sum()
        if cheap is not None and cheap < under:
            return cheap
        if not paced:
            return _proportional_sum()
        now = _now()
        group = _group_sum()
        if now < _dear[0] and _dear[1] is not None:
            if group is None or _dear[2] is None:
                return _dear[1]
            return _dear[1] + max(group - _dear[2], 0.0)
        held = _proportional_sum()
        _dear[0], _dear[1], _dear[2] = now + READ_SHARE * max(_now() - now, 0.0), held, group
        return held
    return _proportional_sum()


def say_to(sink: "Callable[[str], None] | None") -> "Callable[[str], None] | None":
    """Say from now on to `sink` each pool that forks fewer workers than asked, with its figures (None: to nobody); returns the sink before,
    for the caller to put back (the planner's `say_progress_to` sets it with the phases of a plan, #2074)."""
    previous, _sink[0] = _sink[0], sink
    return previous


def record_worker(kind: str, own: float, parent_mb: float, made: float = 0.0) -> None:
    """Note that a worker of a pool of this kind held `own` MB of its own (its private pages) beside a parent of `parent_mb` (its resident size at
    the fork), `made` MB of them in mappings it made after the fork and the rest copied of its parent (`worker_pages`, #2326): what the next pools
    of the kind are charged for a worker is never under the largest so noted (`worker_share`), and so for a kind not measured yet over every kind
    of the run. Noted beside a parent of any size: the pages a worker made are noted in MB, not as a share of its parent (#2326; before, a parent
    under 1 GB noted nothing, since R24's worker held 90 MB beside 298 MB, and every pool forked beside one was charged a full copy)."""
    if parent_mb > 0.0 and own >= 0.0:
        made = max(min(max(made, 0.0), own), own - parent_mb)  # (a worker copies at most its parent: what it holds past that, it made)
        beside = float(round(parent_mb))
        for key in (kind, None):
            measures = _shares.setdefault(key, {})
            share, most = measures.get(beside, (0.0, 0.0))
            measures[beside] = (max(share, (own - made) / parent_mb), max(most, made))


def worker_share(kind: str | None, own: float | None = None) -> tuple[float, str]:
    """The share of this process a forked worker of a pool of this kind is charged at the fork (`fork_room`), and where it comes from (#2074).

    `MARGIN` times the largest share a worker of the kind was measured to hold of its own in this process `COPY_SECONDS` after its fork, or at its
    pool's end if sooner (`record_worker`, `WorkerPool._measure`: what it copied at once, not what it made later, which the wait's readings
    follow), and never under `LEAST_SHARE`; before any was measured, `START_SHARE` (a full copy, #1813's charge: nothing better is known before a
    worker has lived). The largest share, not the last: a kind whose workers once copied a third of their parent can again. Since #2326, once a
    measure beside a parent of at least a third of this one (`VOUCH`) is there, only those measures give the share: a worker's first pages are
    its interpreter's whatever its parent's size (about 90 MB), which reads as a large share of a small parent.

    The figures (`.claude/scratch/t2074/copy-*.log`, a reading a second of the workers' first 40 s; `h100/R24/mem.log`, audit 150): workers copy
    0.08 to 0.29 of their parent in their first 10 s (R24 beside 5.4 GB: 0.12 to 0.15; R06: 0.12 to 0.23; R14: 0.21 to 0.29), and over the next
    minutes grow to about 1.4 to 2 times that (R24's six workers beside 5.38 GB took the tree to 11.3 to 12.0 GB: 0.20 a worker). The margin
    covers that growth at the fork, the wait's net the rest. Against #1813's case: R14's search copied 0.34 at once (six workers took 10.7 GB of
    a 5.3 GB parent in 4 s) and R20's round 3 0.33 within 44 s; R14's own pools measure 0.21 to 0.29 at 10 s, charged 0.32 to 0.44, so beside
    5.3 GB R14 forks 2 to 4, whose at-once copies (5.3 + 4 x 1.8 = 12.5 GB at most) the wait stops under the 16 GB of its scope; and a kind
    measured only beside a parent under a third of the one it forks from (`VOUCH`) is charged at least what R14's search copied at once
    (`AT_ONCE_SHARE`), since the copy of a larger parent is not shown by it (checker: R14's pools were measured beside 1.1 GB only). A constant
    0.35 floor left R24 3 of 6 workers beside 5.4 GB for 50 of its 55 minutes of pools, about 51 minutes later to its 29 Nov plan (audit 150).
    (Over a pool's whole life workers held more, what they made included: R06's first keys build 0.51 to 0.83, R14 0.57 to 0.64, R20 0.80 to
    0.87; H91, H100. The wait stops those as they grow.)

    Since #2326 a worker's own pages are noted in two parts (`worker_pages`): the share of its parent it copied, charged as a share of this
    process, and the MB it made in mappings of its own, charged as MB (`own` is this process's size: with no `own` the made part is left out).
    And a kind not measured yet is charged the same figures over every kind of this run (`record_worker`), never above a full copy: before,
    the first pool of each kind was charged a full copy, and of 100 pools cut in the logs of 6 Dec (`.claude/scratch/t2326/result.md`) 98 forked
    one to five of six workers at 100% of the parent where its workers, measured by hand, held 7 to 9 MB of their own pages, and the scope grew
    at most 0.17 of the parent a worker (annul at 319 s: 2 of 6 forked beside 1,969 MB, a worker charged 1,969 MB). Only before any worker of
    the run was measured is a worker charged a full copy: nothing better is known before one has lived (#1813), and the run's first pools are
    forked from its smallest parent."""
    whose = "this kind"
    measured = _shares.get(kind) if kind is not None else None
    if measured is None:
        measured, whose = _shares.get(None), "any kind of this run"
        if measured is None:
            return START_SHARE, "no worker of this run measured yet: a full copy"
    # the measures that vouch for this process's size (beside a parent of at least a third of it): once one does, a share copied beside a smaller
    # parent is not charged (annul on the first head of #2326: a worker's ~90 MB beside 253 MB, its own interpreter's pages as in R24's 90 MB
    # beside 298 MB, read 35% and cut 14 pools beside 1.8 GB to 4 of 6 where the same kind's workers measured beside 1.8 GB copied a few MB)
    vouching = [beside for beside in measured if own is None or VOUCH * beside >= own]
    seen = max(measured[beside][0] for beside in (vouching or measured))
    beside = max(measured)
    made = max(most for _, most in measured.values())
    part = made / own if own is not None and own > 0.0 else 0.0
    what = f"{seen:.0%}" if part == 0.0 else f"{seen:.0%}, and {made:,.0f} MB it made"
    if MARGIN * (seen + part) <= LEAST_SHARE:
        share, why = LEAST_SHARE, f"the least charge (the most a worker of {whose} copied at once was {what})"
    else:
        share, why = MARGIN * (seen + part), f"{MARGIN:g} times the most a worker of {whose} copied at once, {what}"
    if not vouching and share < AT_ONCE_SHARE:
        # measured only beside a parent under a third of this one (R14's pools beside 1.1 GB, its search of #1813 beside 5.3 GB): what a
        # worker copies at once of a larger parent is not shown, and R14's search copied 0.34 of 5.3 GB in 4 s
        share, why = AT_ONCE_SHARE, f"what R14's search copied at once: {whose} was measured beside {beside:,.0f} MB at most ({why})"
    if whose != "this kind" and share > START_SHARE:
        share, why = START_SHARE, f"a full copy, the most a kind not measured yet is charged ({why})"
    return share, why


def forget_workers() -> None:
    """Forget every worker's figures noted so far (`record_worker`), the run's included: the next pools are charged the start value again (a new
    run in this process)."""
    _shares.clear()


def _say(text: str) -> None:
    if _sink[0] is not None:
        _sink[0](text)


def fork_room(workers: int, kind: str | None = None) -> int:
    """How many of `workers` forked workers the memory net leaves room for (#1813): at most `workers`, at least 1; with no net, or no reading,
    `workers`. Raises `NoRoomToFork` (a `MemoryNetReached`) when it leaves room for none. `kind` names the pool's kind of work (`WorkerPool` gives
    its factory's name): the workers of a kind are charged what workers of that kind were measured to hold (`worker_share`, #2074).

    A forked worker shares this process's pages until either side writes one, and reading a Python object writes its count: a worker that
    walks this process's objects copies their pages as it goes, at about 1.6 GB a second (`.claude/scratch/t1813`: six workers forked from
    a 1.1 GB process held 6 GB of copies 0.5 s later). A pool of them can pass a net within the half second between two readings of the wait
    (`WATCH_SECONDS`), far before the reading can stop it: R14's search forked six workers from a 5.3 GB process under a 12,288 MB net, and its
    run's 16 GB were taken within 4 s (#1813). The fork is therefore asked first, as the search's arrays are asked before they grow (#839): the
    memory this process and its live workers hold now (`held_mb`, read in full) plus each worker's charge must stay under the net. The charge is
    the kind's share of this process's resident size (`worker_share`; a kind not measured yet, the run's, #2326): #1813 charged a full copy, which a 7 to 10 GB process left room for 0 to 2
    workers under 12 GB where its workers held 3% to 19% of it each (R06, R24: H100), and four-hour plans came out dearer. What a worker makes
    beyond the charge grows at the pace of its work, which the wait's readings follow as before.

    The nets are the ones the wait reads (`memory_net`, and the run's own where the clock is watched); the count changes the speed, never a
    result (the module's note). A pool cut to fewer workers than asked says so (`say_to`) with the figures. Not asked where the workers are
    spawned (Windows): a spawned worker holds no copy of this process."""
    clock = _watched_clock()
    limits = [limit for limit in (_memory_net, clock.budget.memory_mb if clock is not None else None) if limit is not None]
    if not limits:
        return workers
    limit = min(limits)
    own = budget.process_mb()
    held = held_mb()
    if own is None or held is None or own <= 0.0:
        return workers
    share, why = worker_share(kind, own)
    charge = share * own
    fits = min(workers, int((limit - held) // charge))
    figures = (
        f"this process and its workers held {held:,.0f} MB, the limit is {limit:,.0f} MB, and a forked worker is charged {share:.0%} of this "
        f"process's {own:,.0f} MB ({why}): {charge:,.0f} MB"
    )
    if fits < 1:
        raise NoRoomToFork(f"{figures}: no worker was forked")
    if fits < workers:
        _say(f"a pool forks {fits} of the {workers} workers asked for: {figures}")
    return fits


def forget_reading() -> None:
    """Drop the last proportional reading `held_mb` keeps for its paced questions: the next one reads anew (a caller that has just stopped
    workers the reading held, #1384)."""
    _dear[0], _dear[1], _dear[2] = -math.inf, None, None


def _now() -> float:
    return time.perf_counter()


def _resident_sum() -> float | None:
    """The sum of the resident sizes of this process and its live workers (`budget.process_mb`), in MB, or None where it cannot be read."""
    own = budget.process_mb()
    if own is None:
        return None
    return own + sum(budget.process_mb(child.pid) or 0.0 for child in multiprocessing.active_children())


def _upper_sum() -> float | None:
    """An upper figure of `_proportional_sum` read in microseconds: the least of the resident sum and the group's figure, or None where neither
    can be read."""
    figures = [figure for figure in (_resident_sum(), _group_sum()) if figure is not None]
    return min(figures) if figures else None


def _group_sum() -> float | None:
    """An upper figure of the proportional sum of this process and its live workers from the control group they run in (cgroup v2, Linux), in MB,
    or None where it cannot be read (no such group, or a worker in another group): the group's anonymous pages (`anon` of its `memory.stat`)
    plus the file and shared pages each process maps (`RssFile` and `RssShmem` of its `status` under `/proc`), #1258.

    Why it is not under the proportional sum: a process's proportional size counts each page it maps at its share (1/n for n mappers). An
    anonymous page is charged once, to the group of the process that made it, and a fork's child stays in its parent's group, so each anonymous
    page of these processes is in the group's `anon` once, however many of them share it, and their shares of it add up to at most 1. A file or
    shared page may be charged to another group (a library another program loaded first), so those are added in full, as each process maps them.
    The group's own pages that none of these processes maps (another program in the same group) only raise the figure. What it assumes: no
    process of the run moved to another group after it made its pages (a move leaves them charged to the old group); the run never moves one.
    The kernel adds a group's counts up in batches per core, so `anon` may lag the pages by some MB either way: nothing against a net of GBs.
    It is cheap only where the group is the run's own (`systemd-run --scope`, a container, a CI job): in a group that holds other heavy
    programs too it is past the net, and the wait reads the proportional sizes as before, slower but never late.

    Its cost: one `memory.stat` (about 13 us on the owner's server) and one `status` and `cgroup` file under `/proc` per process; the
    proportional sizes it stands for cost seconds near a 12 GB net with four workers."""
    group = _cgroup_of("self")
    if group is None:
        return None
    pids = ["self"] + [str(child.pid) for child in multiprocessing.active_children()]
    mapped = 0.0
    for pid in pids:
        if pid != "self" and _cgroup_of(pid) != group:
            return None
        fields = _status_fields(pid, ("RssFile:", "RssShmem:"))
        if fields is None:
            return None
        mapped += sum(fields)
    anon = _anon_of(group)
    return None if anon is None else anon + mapped


def _cgroup_of(pid: str) -> str | None:
    """The cgroup v2 path of a process (its `0::` line under `/proc`), or None."""
    try:
        with open(os.path.join(os.sep, "proc", pid, "cgroup"), encoding="utf-8") as handle:
            for line in handle:
                if line.startswith("0::"):
                    return line[3:].strip()
    except OSError:
        pass
    return None


def _status_fields(pid: str, names: tuple[str, ...]) -> list[float] | None:
    """The named fields of a process's `status` under `/proc`, in MB, in the order named, or None when one is missing."""
    found: dict[str, float] = {}
    try:
        with open(os.path.join(os.sep, "proc", pid, "status"), encoding="utf-8") as handle:
            for line in handle:
                name = line.split(None, 1)[0] if line.strip() else ""
                if name in names:
                    found[name] = int(line.split()[1]) / 1024
    except (OSError, ValueError, IndexError):
        return None
    return [found[name] for name in names] if len(found) == len(names) else None


def _anon_of(group: str) -> float | None:
    """The anonymous memory charged to a cgroup v2 group and its children (`anon` of its `memory.stat`), in MB, or None."""
    try:
        with open(os.path.join(os.sep, "sys", "fs", "cgroup", group.lstrip("/"), "memory.stat"), encoding="utf-8") as handle:
            for line in handle:
                if line.startswith("anon "):
                    return int(line.split()[1]) / 2**20
    except (OSError, ValueError, IndexError):
        pass
    return None


def _proportional_sum() -> float | None:
    """`held_mb` read in full: the sum of the proportional sizes where /proc gives them, else the sum of the resident sizes."""
    own = _proc_mb("self")
    if own is not None:
        return own + sum(_proc_mb(child.pid) or 0.0 for child in multiprocessing.active_children())
    return _resident_sum()


def _watched_clock() -> "budget.Clock | None":
    """The run's clock when a pool's wait must watch it: a run with a time or memory net, in a stage that stops at checkpoints (#825)."""
    clock = budget.active()
    if clock is None or not clock.stops or (clock.budget.seconds is None and clock.budget.memory_mb is None):
        return None
    return clock


_context: object = None  # the state of this process's worker (set by `_initialise`)


def worker_count(env: dict[str, str] | None = None) -> int:
    """The pool size: `CRAFTING_WORKERS` if set (a whole number of 1 or more), else the cores this process may use."""
    value = (os.environ if env is None else env).get(WORKERS_ENV, "").strip()
    if value:
        try:
            count = int(value)
        except ValueError:
            count = 0
        if count < 1:
            raise ValueError(f"{WORKERS_ENV} must be a whole number of 1 or more, got {value!r}")
        return count
    try:
        return max(1, len(os.sched_getaffinity(0)))
    except AttributeError:  # no affinity call on Windows and macOS
        return max(1, os.cpu_count() or 1)


def can_inherit() -> bool:
    """Whether workers can be forked, so that what a caller cannot pickle (a closure) reaches them anyway."""
    return "fork" in multiprocessing.get_all_start_methods()


def context() -> object:
    """What the factory built in this worker process (read by the functions `WorkerPool.map` runs)."""
    return _context


def _fresh_streams() -> None:
    """New `sys.stdout` and `sys.stderr` on the same files, for a forked worker (ticket #535).

    A fork copies the parent's stream objects with their locks as they were at that moment. When another thread of the parent
    was writing (a progress thread printing to a slow pipe), the copy's lock is held by a thread that does not exist in the
    worker, and the worker's first print waits on it forever: R14's risk hung so in heavy runs 42946872857 and 42957520245,
    caught by py-spy in 42964753874 (a worker in `print`, `PyThread_acquire_lock`, its attempt run done).
    """
    for name, number in (("stdout", 1), ("stderr", 2)):
        old = getattr(sys, name)
        if old is None:
            continue
        try:
            fresh = open(number, "w", encoding=getattr(old, "encoding", None), errors=getattr(old, "errors", None), buffering=1, closefd=False)
        except OSError:
            continue
        setattr(sys, name, fresh)


def _initialise(factory: Callable[..., object], args: tuple, forked: bool = False) -> None:
    global _context
    if forked:
        _fresh_streams()
    _context = factory(*args)


def _run_chunk(function: Callable, chunk: Sequence) -> list:
    return [function(piece) for piece in chunk]


def _run_whole(function: Callable, chunk: Sequence) -> object:
    return function(chunk)


def _read_only(mapping: dict) -> MappingProxyType:
    return MappingProxyType(mapping)


def _pickle_mapping_proxy(proxy: MappingProxyType) -> tuple:
    return _read_only, (dict(proxy),)


def _growth_figure() -> tuple[str, float] | None:
    """A figure of this process's and its live workers' memory whose growth between two looks of a wait is their growth (`_Pace`, #2289), with
    its source: the group's figure (`_group_sum`: each anonymous page counted once, so a worker's copy of its parent's page shows), else the
    resident sum (a worker's new pages show, its copies of shared ones do not), else None. The two are not compared with each other: the
    resident sum counts each worker's shared pages in full, gigabytes above the group's figure."""
    group = _group_sum()
    if group is not None:
        return "group", group
    resident = _resident_sum()
    return None if resident is None else ("resident", resident)


class _Pace:
    """How much the memory of this process and its workers may grow before the wait's next look (#2289): as much as it grew over any one
    interval between two looks of this wait so far.

    The wait reads the memory every `LOOK_SECONDS`, and stopped at the first reading past the net, so its stop came as late as one interval's
    growth past it. The intervals are longer than the step: a reading of the proportional sizes takes up to a second and more near a 12 GB net,
    and while the executor's thread unpacked a worker's result (a label distribution of 330,000 entries) the collector's full collections it set
    off held the interpreter for seconds, the wait's look waiting (the wait now keeps the collector off, #2304; a reading of the proportional
    sizes and a busy machine still stretch an interval). R06's first plan's chain, six workers making label distributions beside a 3.5 GB parent under a 12,288 MB net
    (`.claude/scratch/t2289/rows/R06-probe`): the memory grew about 0.9 GB a second, and the looks came 0.5 s apart, then 1.3, 1.9, 2.4, 3.0 and
    3.2 s apart as the results grew (1.0 GB grown over the longest), so the stop read 12,308 MB, the group's pages at 12,679 MB; another run
    read 14,096 MB, its scope at 15,974 MiB of 16 GB. Such an interval comes again with the next result, so the wait stops once the memory plus
    the most it grew over one interval reaches the net (`WorkerPool._wait`), before it is passed. A figure that shrank, the first look, a look
    with no figure, and a look whose figure has another source than the last (the group's figure unread once, a worker ending) add no growth.

    The trade: once the memory jumped by some amount within one interval (a large result unpacked, a fork's copy), the wait stops the workers
    when they come within that amount of the net, though the memory may then hold still; such a stop costs speed (the caller goes on alone, as
    with no workers), never a result."""

    def __init__(self) -> None:
        self.at, self.figure = _now(), _growth_figure()
        self.most = 0.0  # the most the memory grew over one interval between two looks of this wait
        self.seconds = 0.0  # the interval in which it grew so

    def look(self) -> float:
        """Note a look now; the growth in MB forecast before the next one."""
        now, figure = _now(), _growth_figure()
        if figure is not None and self.figure is not None and figure[0] == self.figure[0] and figure[1] - self.figure[1] > self.most:
            self.most, self.seconds = figure[1] - self.figure[1], max(now - self.at, 0.0)
        self.at, self.figure = now, figure
        return self.most


class WorkerPool:
    """Workers that each hold `factory(*args)`; `map` runs a function over pieces and returns the results in order.

    Use it as a context manager. With `workers` below 2 there is no pool: `map` runs the function in this process
    on a context built here, the same code the workers run (this is how the tests compare 1 and N).
    """

    def __init__(self, factory: Callable[..., object], args: tuple = (), *, workers: int | None = None) -> None:
        self.workers = worker_count() if workers is None else workers
        if self.workers < 1:
            raise ValueError(f"workers must be 1 or more, got {self.workers}")
        self._factory, self._args = factory, args
        self._executor: ProcessPoolExecutor | None = None
        self._local: object = None
        self._have_local = False
        self._froze = False  # whether this pool holds the objects of this process frozen for its forked workers (`_freeze`)
        self.kind = f"{getattr(factory, '__module__', '')}.{getattr(factory, '__qualname__', repr(factory))}"  # its kind of work (`fork_room`)
        self._parent_mb: float | None = None  # this process's resident size at the fork, where a net asked it: its workers are measured (`_measure`)
        self._forked_at: float | None = None  # when its workers were forked, until they are measured (`_measure`)
        self._mapped: list[tuple[int, int]] | None = None  # the ranges this process mapped at the fork (`worker_pages`, #2326)

    def __enter__(self) -> "WorkerPool":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def close(self) -> None:
        try:
            self._measure(ending=True)
            if self._executor is not None:
                self._executor.shutdown(wait=True, cancel_futures=True)
                self._executor = None
        finally:
            self._thaw()

    def _freeze(self) -> None:
        """Freeze the objects of this process before the fork of this pool's workers (the module's note, #1345)."""
        if not self._froze:
            self._froze = True
            if _frozen[0] == 0:
                _frozen[1] = gc.get_freeze_count() == 0
            _frozen[0] += 1
            gc.freeze()

    def _thaw(self) -> None:
        """Give the objects frozen for the forks back to the collector once the last forked pool of this process closes (#1345)."""
        if self._froze:
            self._froze = False
            _frozen[0] -= 1
            if _frozen[0] == 0 and _frozen[1]:
                gc.unfreeze()

    def _measure(self, ending: bool = False, pause: bool = False) -> None:
        """Note what each live worker holds of its own (`record_worker`), once, `COPY_SECONDS` after the fork, where a net asked the fork (#2074):
        what it copied of this process and what it made, told apart by the mappings this process had at the fork (`worker_pages`, #2326). What a worker holds then is what it copied of this process at once (about 1.6 GB a second, done within seconds)
        and the first of what it made; what it makes later grows at the pace of its work, which the wait's readings follow, and is not charged
        at the next fork: noted at the close it held R06's first keys build at 83% of its parent and cut every later keys build to 2 or 3
        workers (the branch's first R06 run, 4 Dec), where its workers' copy was a tenth of that.

        With `ending` (the pool closes or is abandoned) a pool not yet measured that lived under `COPY_SECONDS` is measured now: what its workers
        hold is what they copied at once and under `COPY_SECONDS` of work, the same figure, and a kind made of short pools is measured at all
        (R24 on 938e5aa3: its pools of a 2.9 GB parent ended within 10 s, were never noted, and forked 3 of 6 at a full copy for eight minutes
        and more). Not at its first look instead: a look half a second after the fork comes before the copy is done (1.6 GB a second a worker).
        A pool that lived longer and was not looked at after `COPY_SECONDS` is not measured at its end: its workers hold what they made too.
        With `pause` (the pool is abandoned, often because the net was just passed) the workers are stopped (`SIGSTOP`) before they are read, so
        the reading (about 30 ms a worker of 3 GB) lets none of them copy more before the kill."""
        executor, parent, forked = self._executor, self._parent_mb, self._forked_at
        if executor is None or parent is None or forked is None or (_now() - forked < COPY_SECONDS) != ending:
            return
        self._forked_at = None
        pids = list((executor._processes or {}).keys())
        if pause and hasattr(signal, "SIGSTOP"):
            for pid in pids:
                with contextlib.suppress(OSError):
                    os.kill(pid, signal.SIGSTOP)
        for pid in pids:
            split = worker_pages(pid, self._mapped) if self._mapped is not None else None
            if split is not None:
                record_worker(self.kind, split[0] + split[1], parent, made=split[1])
            elif (own := private_mb(pid)) is not None:  # (no split: every page of its own is counted as copied, which charges more)
                record_worker(self.kind, own, parent)

    def abandon(self) -> None:
        """Kill the workers and drop the pool without waiting on them (a worker that does not return must not hold the caller, #535)."""
        try:
            self._measure(ending=True, pause=True)  # (a pool the net stopped within its first seconds copied the most: R14's search of #1813)
            executor, self._executor = self._executor, None
            if executor is not None:
                results = executor._result_queue  # (the shutdown below drops it)
                workers = list((executor._processes or {}).values())
                manager = executor._executor_manager_thread
                executor.kill_workers()  # kills the live workers and shuts the executor down without waiting (Python 3.14)
                # A worker killed while it was sending a result leaves part of a message in the result pipe: the executor's thread reads on for the rest
                # and never ends, and the interpreter waits for that thread at exit (#1179: R14 stopped at its memory net, wrote its answer, and did not
                # exit). The workers are dead, so closing this process's own end for writing gives that read an end of file: the thread sees a broken
                # pool and ends. It is waited for here: a thread still winding down holds its own lock, and a pool forked next would copy that lock held,
                # so its workers would hang at their own exit and the next pool's thread with them (seen in `tests/test_parallel.py`, one run in two).
                for worker in workers:
                    worker.join()
                if results is not None:
                    results._writer.close()
                if manager is not None:
                    manager.join(ABANDON_SECONDS)
        finally:
            self._thaw()

    def _start(self) -> ProcessPoolExecutor:
        if self._executor is None:
            methods = multiprocessing.get_all_start_methods()
            method = "fork" if "fork" in methods else "spawn"
            if method != "fork":
                copyreg.pickle(MappingProxyType, _pickle_mapping_proxy)
            else:  # the workers are forked at the first submit, after this: their parent's objects are frozen by then (#1345)
                self.workers = fork_room(self.workers, self.kind)  # (raises `MemoryNetReached` when the net leaves room for none, before anything is forked)
                self._parent_mb, self._forked_at, self._mapped = None, None, None
                if _memory_net is not None or _watched_clock() is not None:
                    self._parent_mb, self._forked_at, self._mapped = budget.process_mb(), _now(), mapped_ranges()
                self._freeze()
            self._executor = ProcessPoolExecutor(
                max_workers=self.workers,
                mp_context=multiprocessing.get_context(method),
                initializer=_initialise,
                initargs=(self._factory, self._args, method == "fork"),
            )
        return self._executor

    def map(self, function: Callable, pieces: Iterable, *, chunk: int | None = None, timeout: float | None = None) -> list:
        """`[function(p) for p in pieces]`, in that order, spread over the workers.

        `function` must be a module-level function (it is sent by name). `chunk` is how many pieces go to a worker
        at a time; the default cuts about eight chunks per worker. It changes the speed, never the result.

        `timeout` (seconds) bounds the wait on the workers: when a chunk has not come back by then the workers are killed
        (`abandon`) and `TimeoutError` is raised; the chunks that did come back are dropped with the rest. A worker that dies
        raises `BrokenProcessPool` either way. Without
        workers (`workers` below 2) the pieces run here and `timeout` is not applied.

        Inside a run with a time or memory net (`budget.running`, in a stage that stops at checkpoints) the wait watches it too: past the net, with
        this process's and the workers' memory read by `held_mb`, the workers are killed and the run's stop is raised (`budget.BudgetExceeded`,
        which no `except Exception` of the caller takes for a failed worker; #702, #825).
        """
        items = list(pieces)
        if self.workers < 2 or len(items) < 2:
            global _context
            if not self._have_local:
                self._local, self._have_local = self._factory(*self._args), True
            saved, _context = _context, self._local
            try:
                return [function(piece) for piece in items]
            finally:
                _context = saved
        size = chunk if chunk is not None else max(MIN_CHUNK, -(-len(items) // (self.workers * 8)))
        chunks = [items[start : start + size] for start in range(0, len(items), size)]
        executor = self._start()
        results: list = []
        clock = _watched_clock()
        if timeout is None and _memory_net is None and clock is None:
            for part in executor.map(_run_chunk, [function] * len(chunks), chunks):
                results.extend(part)
            return results
        futures = [executor.submit(_run_chunk, function, part) for part in chunks]
        self._wait(futures, timeout, clock)
        for future in futures:
            results.extend(future.result())
        return results

    def _wait(self, futures: list, timeout: float | None, clock: "budget.Clock | None" = None, stop: Callable[[], str | None] | None = None) -> None:
        """Wait on the futures; past `timeout` raise `TimeoutError`, past the memory net `MemoryNetReached`, past the run's net (`clock`) the run's
        stop, at a reason of `stop` `Stopped`, the workers killed in every case."""
        limits = [limit for limit in (_memory_net, clock.budget.memory_mb if clock is not None else None) if limit is not None]
        paused = bool(limits) and gc.isenabled()  # the collector waits while the memory is watched (`_wait_watching`, #2304)
        if paused:
            gc.disable()
        try:
            self._wait_watching(futures, timeout, clock, stop, limits)
        finally:
            if paused:
                gc.enable()

    def _wait_watching(self, futures: list, timeout: float | None, clock: "budget.Clock | None", stop: Callable[[], str | None] | None, limits: list) -> None:
        """`_wait`'s loop. While a memory net is watched it runs with the cyclic garbage collector off (#2304): the results the executor's thread
        unpacks between two looks are new objects, and their count sets off the collector's full collections, each of which walks every object
        made since the fork (the objects before it are frozen, #1345), the results already unpacked among them, without letting go of the
        interpreter, so no look of this wait could run: R06's label distributions (dicts of 150,000 to 330,000 Fraction entries) stretched the
        looks to 1.3, 1.9, 2.4, 3.0 and 3.2 s apart, growing with the results kept, and its workers grew 1.3 GB within one such interval past a
        12,288 MB net (`.claude/scratch/t2289/rows/R06-probe`). By hand (`.claude/scratch/t2304/gil_probe2.py`), eight such results unpacked one
        after the other: each full collection held the interpreter 0.2 s, then 0.7, 0.9, 1.1, 1.3, 1.5 and 2.1 s, and with the collector off
        no other thread waited more than 37 ms, the unpacking itself several times faster. Results are data with no cycles, and nothing else
        runs in this process while it waits but the caller's `stop` (for a caller of one thread: the switch is the process's, so a second thread
        that waits at once finds it off and does not turn it on). What was made in the wait is collected once the collector is back: one
        collection of the results, in the caller's own work after the wait (about 2 s after eight of R06's results), where no look of a wait
        runs; the many collections that each walked them again are gone. A collection in the caller's work while the workers of a `submit` run
        on is not this wait's (filed as #2329). A caller that turned the collector off keeps it off."""
        deadline = None if timeout is None else time.monotonic() + max(0.0, timeout)
        waiting = futures
        pace = _Pace() if _memory_net is not None else None  # the memory net's look by time and its growth before the next look (#2289)
        every = LOOK_SECONDS if pace is not None else WATCH_SECONDS
        asked = time.monotonic()  # the caller's `stop` is asked every `WATCH_SECONDS`, whatever the pace of the memory's looks
        while waiting:
            left = None if deadline is None else max(0.0, deadline - time.monotonic())
            watching = _memory_net is not None or clock is not None or stop is not None
            step = left if not watching else every if left is None else min(left, every)
            _, waiting = wait(waiting, timeout=step, return_when=FIRST_EXCEPTION)
            self._measure()
            failed = next((future for future in futures if future.done() and not future.cancelled() and future.exception() is not None), None)
            if failed is not None:  # raised now, not after a chunk that may hang: its workers are stopped as at the timeout (#535)
                error = failed.exception()
                if waiting:
                    self.abandon()
                raise error
            if not waiting:
                return
            ahead = pace.look() if pace is not None else 0.0
            # an upper figure under both limits (less what the memory may grow before the next look), else read in full (#1258, #2289)
            held = held_mb(under=max(min(limits) - ahead, 0.0), paced=False) if limits else None
            if _memory_net is not None and held is not None and held >= _memory_net:
                self.abandon()
                raise MemoryNetReached(f"this process and its workers held {held:,.0f} MB, the limit is {_memory_net:,.0f} MB; the workers were stopped")
            if _memory_net is not None and held is not None and held + ahead >= _memory_net:
                self.abandon()
                raise MemoryNetReached(
                    f"this process and its workers held {held:,.0f} MB and once grew {ahead:,.0f} MB between two looks ({pace.seconds:.1f} s), so they "
                    f"could pass the limit of {_memory_net:,.0f} MB before the next look; the workers were stopped"
                )  # fmt: skip
            if clock is not None and (found := clock.over(clock.stage, clock.what, held=held if clock.budget.memory_mb is not None else None)) is not None:
                self.abandon()
                raise budget.BudgetExceeded(clock.bind(found))
            if stop is not None and time.monotonic() - asked >= WATCH_SECONDS:
                asked = time.monotonic()
                if (reason := stop()) is not None:
                    self.abandon()
                    raise Stopped(reason)
            if deadline is not None and time.monotonic() >= deadline:
                self.abandon()
                raise TimeoutError(f"{len(waiting)} of {len(futures)} chunks did not come back in {timeout:.0f} s; their workers were stopped")

    def submit(self, function: Callable, pieces: Sequence) -> Future:
        """Start `function(pieces)` (on the whole list) in a worker now and return its future, for `gather`: the caller works on while the
        workers do (#1340). A pool asked for two workers or more only (the memory net may leave room for one, `fork_room`: it is forked)."""
        if self._executor is None and self.workers < 2:
            raise ValueError("submit needs a pool of two workers or more: with one, the caller runs its own code")
        return self._start().submit(_run_whole, function, pieces)

    def gather(self, futures: Sequence[Future], stop: Callable[[], str | None] | None = None) -> list:
        """The results of `submit`'s futures, in their order, waited on as `map` waits: the memory net and the run's net are watched, and past
        either the workers are killed and the stop raised (`MemoryNetReached`, `budget.BudgetExceeded`). `stop`, asked every `WATCH_SECONDS`,
        is the caller's own net: once it gives a reason the workers are killed and `Stopped` raised with it, so that a caller that waits on its
        workers stops when it would have stopped working alone (#1340: R12's search waited on three kernels its net would have cut)."""
        self._wait(list(futures), None, _watched_clock(), stop)
        return [future.result() for future in futures]

    def map_chunks(self, function: Callable, pieces: Iterable, *, chunk: int) -> list:
        """`[function(c) for c in chunks]`, where the chunks are consecutive runs of `chunk` pieces (the last may be shorter).

        For a function that can share work, or compact what it sends back, across the pieces of a chunk. The results come
        back in chunk order; a caller whose answer must not depend on the chunking joins them in a way that does not.
        """
        items = list(pieces)
        chunks = [items[start : start + chunk] for start in range(0, len(items), chunk)]
        if self.workers < 2 or len(chunks) < 2:
            global _context
            if not self._have_local:
                self._local, self._have_local = self._factory(*self._args), True
            saved, _context = _context, self._local
            try:
                return [function(part) for part in chunks]
            finally:
                _context = saved
        executor = self._start()
        if _memory_net is None:
            return list(executor.map(_run_whole, [function] * len(chunks), chunks))
        futures = [executor.submit(_run_whole, function, part) for part in chunks]
        self._wait(futures, None)
        return [future.result() for future in futures]
