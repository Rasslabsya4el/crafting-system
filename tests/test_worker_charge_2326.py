"""#2326: a forked worker is charged what workers measurably held of their own, from the run's first measured pool on, not a full copy of its
parent for every kind of pool not measured yet and for every parent under 1 GB.

The measure of 6 Dec (`.claude/scratch/t2326/result.md`): of 100 pools cut in that day's logs, 98 forked one to five of six workers because a
worker was charged 100% of its parent (its kind not measured yet, or its parent under 1,024 MB, where nothing was noted), while a worker held 7 to
9 MB of its own pages and the scope grew at most 0.17 of the parent a worker. Since #2326 a worker's own pages are noted in two parts
(`parallel.worker_pages`): what it copied of its parent, in the mappings it inherited, charged as a share of the parent; and what it made, in
mappings of its own, charged in MB. A kind not measured yet is charged the run's figure over every kind, never above a full copy.

The memory readings are hand-made (`held_mb`, `budget.process_mb`), except in the tests that fork on this machine.
"""

import multiprocessing
import sys
import threading

import pytest

from crafting_system import budget, parallel
from crafting_system.parallel import WorkerPool

pytestmark = pytest.mark.skipif(not parallel.can_inherit(), reason="no fork here: a spawned worker holds no copy of its parent (OR-57)")

NET = 6_144.0


def _memory(monkeypatch, held: float, own: float) -> None:
    monkeypatch.setattr(parallel, "held_mb", lambda under=None, paced=True: held)
    monkeypatch.setattr(budget, "process_mb", lambda pid=None: own)


def test_the_runs_first_pool_is_charged_a_full_copy_and_forks_what_fits(monkeypatch):
    # annul's first pool, beside a 253 MB parent: nothing of the run is measured, a full copy each, and six fit
    _memory(monkeypatch, held=236.0, own=253.0)
    with parallel.memory_net(NET):
        assert parallel.fork_room(6, "first") == 6
    assert parallel.worker_share("first", 253.0) == (1.0, "no worker of this run measured yet: a full copy")
    # a parent that leaves room for two copies only: two fork (the first pool's charge is #1813's)
    _memory(monkeypatch, held=2_000.0, own=2_000.0)
    with parallel.memory_net(NET):
        assert parallel.fork_room(6, "first") == 2


def test_a_kind_not_measured_yet_is_charged_the_runs_figure(monkeypatch):
    # annul at 319 s on baf98783: "a pool forks 2 of the 6 workers asked for ... charged 100% of this process's 1,969 MB (no worker of this kind
    # measured yet)". The run's first pool was measured beside 253 MB: its workers copied 9 MB and made 443 MB each (the hand run's peak).
    parallel.record_worker("first", 9.0 + 443.0, 253.0, made=443.0)
    _memory(monkeypatch, held=1_950.0, own=1_969.0)
    share, why = parallel.worker_share("later", 1_969.0)
    # 1.5 x (9/253 + 443/1,969) = 0.39: measured beside 253 MB only, under a third of 1,969, so at least R14's 0.34 at once; 0.39 is above it
    assert share == pytest.approx(1.5 * (9.0 / 253.0 + 443.0 / 1_969.0))
    assert why == "1.5 times the most a worker of any kind of this run copied at once, 4%, and 443 MB it made"
    with parallel.memory_net(NET):
        assert parallel.fork_room(6, "later") == 5  # 4,194 MB of room, 768 MB a worker: 5 (a full copy: 2)
    # once a pool of the run was measured beside a parent of 1 GB or more (no 443 MB made there), the same pool forks all six
    parallel.forget_workers()
    parallel.record_worker("middle", 20.0, 1_200.0)
    with parallel.memory_net(NET):
        assert parallel.fork_room(6, "later") == 6  # the least charge, 0.20 of 1,969 MB: 394 MB a worker
    assert parallel.worker_share("middle", 1_969.0)[1] == "the least charge (the most a worker of this kind copied at once was 2%)"


def test_a_parent_under_one_gigabyte_is_measured(monkeypatch):
    # fracturing beside 912 MB: before, nothing noted under 1,024 MB, and 13 pools forked 5 of 6 at a full copy all run long
    parallel.record_worker("fracture", 30.0, 912.0, made=20.0)  # 10 MB copied (1%), 20 MB made
    _memory(monkeypatch, held=1_000.0, own=912.0)
    with parallel.memory_net(NET):
        assert parallel.fork_room(6, "fracture") == 6
    assert parallel.worker_share("fracture", 912.0)[0] == parallel.LEAST_SHARE


def test_what_a_worker_made_is_charged_in_mb_and_its_copy_as_a_share():
    # a worker beside a small parent that made most of what it holds (R24's first pool: 90 MB beside 298 MB) is not charged 30% of a large
    # parent: its 80 MB made are 80 MB beside any parent, its 10 MB copied a share
    parallel.record_worker("keys", 90.0, 298.0, made=80.0)
    big, _ = parallel.worker_share("keys", 850.0)
    assert big == parallel.LEAST_SHARE and 1.5 * (10.0 / 298.0 + 80.0 / 850.0) < big  # (a share of 30% x 1.5 was 45%)
    small, _ = parallel.worker_share("keys", 298.0)
    assert small == pytest.approx(1.5 * 90.0 / 298.0)  # beside its own parent: what it held, x 1.5
    huge, why = parallel.worker_share("keys", 5_000.0)  # beside a parent over three times the largest it was measured beside: R14's at once
    assert huge == parallel.AT_ONCE_SHARE and why.startswith("what R14's search copied at once: this kind was measured beside 298 MB at most")


def test_the_runs_figure_never_charges_a_kind_not_measured_yet_more_than_a_full_copy():
    parallel.record_worker("builds", 2_000.0, 1_000.0, made=1_900.0)  # a kind whose workers made twice their parent
    assert parallel.worker_share("builds", 1_000.0)[0] == pytest.approx(1.5 * 2.0)  # its own measure: what it held
    share, why = parallel.worker_share("other", 1_000.0)
    assert share == 1.0 and why.startswith("a full copy, the most a kind not measured yet is charged")


def test_a_parent_that_holds_most_of_the_net_is_still_cut(monkeypatch):
    # caster at 383 s: the plan in hand held 4,554 MB of the 6,144 MB net; at the least charge (911 MB) one worker fits
    parallel.record_worker("kind", 10.0, 4_000.0)
    _memory(monkeypatch, held=4_554.0, own=4_554.0)
    with parallel.memory_net(NET):
        assert parallel.fork_room(6, "kind") == 1


def sleeps(piece: int) -> int:
    threading.Event().wait(30)  # a worker still at work while the wait reads the memory
    return piece


def make_base(offset: int) -> dict:
    return {"offset": offset}


def test_a_pool_forked_whole_under_a_low_charge_is_still_stopped_when_its_workers_grow_past_the_net(monkeypatch):
    # the charge at the fork leaves room for all six; then the workers grow (what they make), and the wait stops them at the net
    parallel.record_worker(f"{make_base.__module__}.{make_base.__qualname__}", 10.0, 2_000.0)
    readings = iter([2_000.0] + [7_000.0] * 1_000)  # the fork's question, then the wait's looks
    monkeypatch.setattr(parallel, "held_mb", lambda under=None, paced=True: next(readings))
    monkeypatch.setattr(budget, "process_mb", lambda pid=None: 2_000.0)
    with parallel.memory_net(NET):
        with WorkerPool(make_base, (0,), workers=6) as pool:
            with pytest.raises(parallel.MemoryNetReached, match="7,000 MB.*6,144 MB"):
                pool.map(sleeps, list(range(6)), chunk=1)
            assert pool.workers == 6
    assert not multiprocessing.active_children()


def walks_and_keeps(piece: int) -> int:
    rows, _ = parallel.context()
    return sum(row[1] for row in rows) + piece  # reading each row writes its count: the worker copies the pages of its parent's rows


def builds(rows: list) -> tuple:
    return rows, [(i, str(i), float(i)) for i in range(600_000)]  # built in the worker, in mappings of its own: about 110 MB made


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the memory is read from /proc")
def test_on_this_machine_a_worker_s_pages_are_split_into_copied_and_made():
    rows = [(i, i, str(i)) for i in range(800_000)]  # about 140 MB of objects, which a worker walking them copies in part
    parent = budget.process_mb()
    with parallel.memory_net(parallel.held_mb() + 40.0 * parent):
        with WorkerPool(builds, (rows,), workers=2) as pool:
            assert pool.map(walks_and_keeps, [0, 1], chunk=1) == [sum(range(800_000)) + piece for piece in range(2)]
            kind = pool.kind
    ((beside, (copied, made)),) = parallel._shares[kind].items()
    assert made >= 60.0, parallel._shares[kind]  # what the factory built is counted made, not as a share of the parent
    assert 0.0 < copied * beside < 2.0 * parent, parallel._shares[kind]
    assert parallel._shares[None] == parallel._shares[kind]  # and noted for the run too


def test_a_worker_copies_at_most_its_parent_what_it_holds_past_that_it_made():
    # checker of #2326: 200 MB noted as copied beside a 100 MB parent read as a share of 2, charged 3 parents beside any parent
    parallel.record_worker("k", 200.0, 100.0)
    assert parallel._shares["k"] == {100.0: (1.0, 100.0)}


def test_once_a_measure_vouches_for_the_parent_a_share_copied_beside_a_small_one_is_not_charged(monkeypatch):
    # annul on the first head of this branch: its workers' first pages beside 253 MB (the interpreter's, about 90 MB) read 35% copied, and a
    # later kind beside 1,811 MB was charged 1.5 x 35% + 34 MB made: 992 MB, 4 of 6, in 14 pools, while its workers beside 1.8 GB copied a few MB
    parallel.record_worker("pools", 90.0 + 34.0, 253.0, made=34.0)
    _memory(monkeypatch, held=1_792.0, own=1_811.0)
    with parallel.memory_net(NET):
        assert parallel.fork_room(6, "pools") == 4  # no measure vouches for 1,811 MB: the largest share, as before (992 MB a worker)
        assert parallel.worker_share("pools", 1_811.0)[0] == pytest.approx(1.5 * (90.0 / 253.0 + 34.0 / 1_811.0))
    parallel.record_worker("pools", 8.0, 1_800.0)  # the same kind measured beside 1.8 GB: 8 MB copied
    with parallel.memory_net(NET):
        assert parallel.worker_share("pools", 1_811.0) == (
            parallel.LEAST_SHARE, "the least charge (the most a worker of this kind copied at once was 0%, and 34 MB it made)"
        )
        assert parallel.fork_room(6, "pools") == 6
    # and a measure beside a larger parent vouches for a smaller one: R14's 0.34 beside 5,300 MB is charged beside 2,000 MB
    parallel.record_worker("search", 1_800.0, 5_300.0)
    assert parallel.worker_share("search", 2_000.0)[0] == pytest.approx(1.5 * 1_800.0 / 5_300.0)


def _smaps(tmp_path, monkeypatch, text: str) -> None:
    (tmp_path / "proc" / "7").mkdir(parents=True)
    (tmp_path / "proc" / "7" / "smaps").write_text(text)
    real = parallel.os.path.join
    monkeypatch.setattr(parallel.os.path, "join", lambda *parts: real(str(tmp_path), *parts[1:]) if parts[:2] == (parallel.os.sep, "proc") else real(*parts))


def _vma(low: int, high: int, clean: int, dirty: int, name: str = "") -> str:
    return f"{low:x}-{high:x} rw-p 00000000 00:00 0 {name}\nRss: {clean + dirty} kB\nPrivate_Clean: {clean} kB\nPrivate_Dirty: {dirty} kB\n"


def test_worker_pages_splits_inherited_grown_and_new_mappings(tmp_path, monkeypatch):
    mb = 2**20
    inherited = [(0x1000_0000, 0x1000_0000 + 100 * mb), (0x3000_0000, 0x3000_0000 + 50 * mb)]
    _smaps(tmp_path, monkeypatch, "".join([
        _vma(0x1000_0000, 0x1000_0000 + 300 * mb, 0, 250 * 1024, "[heap]"),  # inherited 100 MB, grown in place to 300: 250 MB private
        _vma(0x3000_0000, 0x3000_0000 + 50 * mb, 1024, 9 * 1024),  # inherited, 10 MB copied
        _vma(0x3000_0000 + 50 * mb, 0x3000_0000 + 90 * mb, 0, 40 * 1024),  # adjacent to an inherited one, new: made
        _vma(0x5000_0000, 0x5000_0000 + 20 * mb, 0, 20 * 1024),  # new: made
    ]))
    copied, made = parallel.worker_pages(7, inherited)
    assert (copied, made) == (110.0, 150.0 + 40.0 + 20.0)


def test_worker_pages_reads_nothing_from_an_empty_smaps_and_none_from_a_missing_one(tmp_path, monkeypatch):
    _smaps(tmp_path, monkeypatch, "")
    assert parallel.worker_pages(7, []) == (0.0, 0.0)
    assert parallel.worker_pages(8, []) is None  # no such file
