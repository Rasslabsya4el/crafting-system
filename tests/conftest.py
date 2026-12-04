"""Shared pytest setup: the network guard of the price tests, and the split of the suite over CI jobs (#165)."""

import importlib
import os
import socket
from fnmatch import fnmatch

import pytest

# The split of the suite over CI jobs (ticket #165): `pytest --shard 3/32 --shard-durations tests/shard_durations.json` runs the third
# 32nd of the suite, whole groups of tests only; `run_shard.py` runs four such slots at once on a runner. The hooks live in
# `shard_support`, so `tests_poe2/conftest.py` takes the same ones (#2063). Without `--shard` nothing changes.
from shard_support import (  # noqa: F401  (pytest finds a hook by its name in this module)
    pytest_addoption,
    pytest_collection_modifyitems,
    pytest_runtest_logreport,
    pytest_sessionfinish,
)

import crafting_system.cli  # noqa: F401  (it names the page to the planner: a test that imports only `crafting_system.planner` still finishes its plans, issue #882)

os.environ.setdefault("CRAFTING_WORKERS", "1")  # ticket #250: the suite is serial inside a CI slot (4 slots run at once); a test of the pool sets its own size

LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost"})
PRICE_TEST_FILES = "test_prices_*.py"


@pytest.fixture(autouse=True)
def fixed_clock(monkeypatch):
    """Every place that defaults to the real clock reads `clock_support.FIXED_NOW` instead (ticket #542).

    The committed price fixtures age with the calendar (`MAX_AGE_DAYS` = 7), so a test must not read the age against the day it runs
    on. A test that passes `today` / `now` is unaffected. `CRAFTING_TEST_REAL_CLOCK=1` turns this off.
    """
    if os.environ.get("CRAFTING_TEST_REAL_CLOCK") == "1":
        return
    try:
        import clock_support  # imported here: the tests that copy this conftest into a bare project have no such module
    except ModuleNotFoundError:
        return
    for name in clock_support.CLOCK_READERS:
        monkeypatch.setattr(importlib.import_module(name), "datetime", clock_support.FrozenDatetime)


@pytest.fixture(autouse=True)
def progress_sink_restored(monkeypatch):
    """Where the planner says the phases of a long plan (`planner._packed.PROGRESS`) is put back after each test.

    A script run in the test's own process (`state_bloat.main`, `family_bench`, ...) sets it to a printer and leaves it set; a later test of
    the same shard then found those lines in what it captured (`test_planner_entry`, PR #944).
    """
    from crafting_system import parallel
    from crafting_system.planner import _packed

    monkeypatch.setattr(_packed, "PROGRESS", _packed.PROGRESS)
    monkeypatch.setattr(parallel, "_sink", [parallel._sink[0]])  # and where a cut pool says so (`parallel.say_to`, #2074)
    parallel.forget_workers()  # a test's pools are charged the start value, not the shares a pool of an earlier test was measured at (#2074)


# The net of the suite's machine (#886, OR-39: a planner limit is a setting of the machine a run is on; docs/ci.md, "The suite's machine
# net").
# * A run that has a budget (the command's default, `Budget.default()`) takes `budget.MEMORY_SHARE` of the machine divided among the
#   pytest processes sharing it: `CRAFTING_TEST_SLOTS`, which `run_shard.py` sets to its `--procs` (1 when unset, as on a serial run). It
#   is set once for the whole process, module fixtures included; a module of the budget itself (`OWN_NET = True`) sees the undivided share.
#   This share is the planner's own memory net and does move a plan: a run with the default budget in a process that already holds the
#   real game data of an earlier module (4.4 GB, over a share of about 3.2 GB) stops at once, so a test of a page or a plan that runs
#   the command with its default budget is counted in states (`Budget.in_states`, no memory net), as `test_cli_route_view.py` is.
# * Where the machine has `SIGALRM` (Linux, the CI runners), a watchdog wakes every `WATCH_SECONDS` during a test's setup, call and
#   teardown, and past `SUITE_TEST_SECONDS` of wake-ups the phase fails by name (`pytest.fail`, a `BaseException` no `except Exception`
#   of the planner catches). It reads no clock (it counts its wake-ups) and puts no cap on the process.
# There is no memory watchdog (nothing fails a test for the memory held): three rules in three PR CI runs (a fixed 3,500 MB a process, 44021960386; a share of the machine, 44024487664;
# growth of the call while the machine was short, 44027659418) each could fail a passing test, since four processes each holding 4.4 GB
# of loaded game data on a 16 GB runner is this suite's normal state. A runner killed for memory is fixed in the tests that plan too much.
# The planner itself is not touched: a plan with no budget still runs its exact proof, and a test that passes its own budget keeps it.
# `CRAFTING_TEST_SECONDS` sets another figure; 0 turns that net off.
SLOTS_PER_RUNNER = max(1, int(os.environ.get("CRAFTING_TEST_SLOTS", "1")))
SUITE_TEST_SECONDS = int(os.environ.get("CRAFTING_TEST_SECONDS", "300"))
WATCH_SECONDS = 1
_MACHINE_SHARE: list[float] = []  # the undivided `budget.MEMORY_SHARE`, kept for the modules that test the budget itself


def pytest_configure(config):
    from crafting_system import budget as budget_module

    try:
        import former_keys  # the target files that named methods before #405 are read with them in the suite (`former_keys`)
    except ModuleNotFoundError:  # the tests that copy this conftest into a bare project have no such module
        pass
    else:
        former_keys.install()

    _MACHINE_SHARE.append(budget_module.MEMORY_SHARE)
    budget_module.MEMORY_SHARE = budget_module.MEMORY_SHARE / SLOTS_PER_RUNNER


@pytest.fixture(autouse=True)
def suite_net(request, monkeypatch):
    """A module of the budget itself (`OWN_NET = True`) sees the machine's share undivided (see `SLOTS_PER_RUNNER`)."""
    if getattr(request.module, "OWN_NET", False):
        from crafting_system import budget as budget_module

        monkeypatch.setattr(budget_module, "MEMORY_SHARE", _MACHINE_SHARE[0])


@pytest.fixture(scope="module", autouse=True)
def classic_offers_of_module(request):
    """A module that sets `CLASSIC_OFFERS = True` plans with the classic offers (`cli_support.CLASSIC_KINDS`), its module fixtures included."""
    if not getattr(request.module, "CLASSIC_OFFERS", False):
        yield
        return
    from cli_support import classic_offers

    with pytest.MonkeyPatch.context() as patch:
        classic_offers(patch)
        yield


def _watched(phase: str):
    """The watchdog of one phase of a test (its setup, a module's fixtures included, its call or its teardown), where `SIGALRM` is."""
    import signal

    if not hasattr(signal, "SIGALRM") or SUITE_TEST_SECONDS <= 0:
        yield
        return
    woken = [0]

    def wake(signum, frame):
        woken[0] += 1
        if woken[0] * WATCH_SECONDS >= SUITE_TEST_SECONDS:
            pytest.fail(f"the {phase} ran past the suite's {SUITE_TEST_SECONDS} s (conftest.SUITE_TEST_SECONDS, #886)", pytrace=False)

    previous = signal.signal(signal.SIGALRM, wake)
    signal.setitimer(signal.ITIMER_REAL, WATCH_SECONDS, WATCH_SECONDS)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0, 0)
        signal.signal(signal.SIGALRM, previous)


@pytest.hookimpl(wrapper=True)
def pytest_runtest_setup(item):
    yield from _watched("setup")
    return None


@pytest.hookimpl(wrapper=True)
def pytest_runtest_call(item):
    yield from _watched("test")
    return None


@pytest.hookimpl(wrapper=True)
def pytest_runtest_teardown(item, nextitem):
    yield from _watched("teardown")
    return None


@pytest.fixture(autouse=True)
def network_guard(request, monkeypatch):
    """Any connection (or name lookup) to a host other than loopback fails with AssertionError.

    Scoped to price tests: it runs for every `test_prices_*.py` module, with no import, and for no
    other module. The local `http.server` tests of the real transport still work; the pathofexile.com
    host never gets a packet, not even a DNS question.
    """
    if not fnmatch(request.node.path.name, PRICE_TEST_FILES):
        return

    def check(host) -> None:
        if isinstance(host, bytes):
            host = host.decode("ascii", errors="replace")
        if host not in LOOPBACK_HOSTS:
            raise AssertionError(f"the test used the network: {host!r}")

    real_connect, real_connect_ex = socket.socket.connect, socket.socket.connect_ex
    real_getaddrinfo, real_create_connection = socket.getaddrinfo, socket.create_connection

    def connect(self, address, *args, **kwargs):
        if isinstance(address, tuple):
            check(address[0])
        return real_connect(self, address, *args, **kwargs)

    def connect_ex(self, address, *args, **kwargs):
        if isinstance(address, tuple):
            check(address[0])
        return real_connect_ex(self, address, *args, **kwargs)

    def getaddrinfo(host, *args, **kwargs):
        check(host)
        return real_getaddrinfo(host, *args, **kwargs)

    def create_connection(address, *args, **kwargs):
        check(address[0])
        return real_create_connection(address, *args, **kwargs)

    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket.socket, "connect_ex", connect_ex)
    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
    monkeypatch.setattr(socket, "create_connection", create_connection)

