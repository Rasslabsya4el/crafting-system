"""Run one CI shard of the suite on several processes at once (ticket #165).

`python .github/scripts/run_shard.py --shard 3/8 --procs 4 --out out -- <pytest arguments>`

The suite is planned over `shards * procs` slots (`pytest --shard SLOT/TOTAL`, see `tests/shard_support.py`); this
runs the `procs` slots of shard 3, each in its own pytest process, and writes into `--out` what the summary check
reads: `junit.xml` (all tests of the shard), `shard.json` (collected and selected counts) and `durations.json`
(seconds per test). A slot is a whole number of groups, so a module's fixtures, a route solved for one, are built
once in one process. The logs of the slots are printed one after the other when all are done.

Exit 0 only when every slot finished and passed (a slot with no tests, pytest's exit code 5, counts as passed).
Standard library only.

At `--timeout` minutes the slots still running are killed, each with every process it started (ticket #2254): a slot
runs in a session of its own on POSIX and in a job object on Windows, where `Popen.kill` would end the pytest process
alone and leave the planner's pool workers running. Before the kill the shard prints, as an `::error::` line, the test
each slot was running and for how long (`slot_plugin/slot_progress.py` writes it); the wait after the kill is bounded
by `KILL_WAIT_SECONDS` for all the slots together, so the script returns even when a process does not end. An interrupt
or a SIGTERM to the script kills the slots the same way.
"""

import argparse
import json
import os
import signal
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

SLOTS_VARIABLE = "CRAFTING_TEST_SLOTS"  # the pytest processes sharing this runner, read by tests/conftest.py
NO_TESTS = 5  # pytest's exit code for "no tests were collected"
PROGRESS_VARIABLE = "CRAFTING_SLOT_PROGRESS"  # the file a slot's plugin writes its running test into (slot_plugin/slot_progress.py)
PLUGIN_FOLDER = Path(__file__).resolve().parent / "slot_plugin"
KILL_WAIT_SECONDS = 60.0  # how long the killed slots, all together, are waited for before the shard goes on without them
TASKKILL_SECONDS = 20.0  # Windows: how long one `taskkill /T` may take
KILLED = -1  # the exit code recorded for a slot killed at the timeout

if os.name == "nt":
    import ctypes
    from ctypes import wintypes

    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    _kernel32.CreateJobObjectW.argtypes = (ctypes.c_void_p, wintypes.LPCWSTR)
    _kernel32.AssignProcessToJobObject.restype = wintypes.BOOL
    _kernel32.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
    _kernel32.TerminateJobObject.restype = wintypes.BOOL
    _kernel32.TerminateJobObject.argtypes = (wintypes.HANDLE, wintypes.UINT)
    _kernel32.CloseHandle.restype = wintypes.BOOL
    _kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)


class Tree:
    """One slot's pytest process and every process it starts, so that they can be ended together.

    POSIX: the process leads a session (and process group) of its own, which its children join; `os.killpg` ends them all,
    the ones left after the leader has gone included. Windows: the process is put in a job object at once, which its
    children join as they are created (the planner's spawned pool workers among them); `TerminateJobObject` ends them all.
    Should the job not be made, `taskkill /T` ends the tree by its parent links while the head is alive.
    """

    def __init__(self, command: list[str], *, stdout, env: dict[str, str]):
        own_session = os.name != "nt"
        self.process = subprocess.Popen(
            command, stdin=subprocess.DEVNULL, stdout=stdout, stderr=subprocess.STDOUT, env=env, start_new_session=own_session
        )
        self.job = None
        if os.name == "nt":
            job = _kernel32.CreateJobObjectW(None, None)
            if job and _kernel32.AssignProcessToJobObject(job, int(self.process._handle)):
                self.job = job
            else:
                if job:
                    _kernel32.CloseHandle(job)
                print(f"no job object for pid {self.process.pid} (error {ctypes.get_last_error()}): its kill walks the tree with taskkill alone", flush=True)

    def kill(self) -> None:
        """End the process and everything it started (it may still be alive)."""
        if os.name == "nt":
            if self.process.poll() is None:  # only while the head lives: its pid is not yet free for another process
                try:
                    subprocess.run(
                        ["taskkill", "/F", "/T", "/PID", str(self.process.pid)],
                        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                        timeout=TASKKILL_SECONDS, check=False,
                    )  # fmt: skip
                except (OSError, subprocess.SubprocessError):  # the job object below still ends the tree
                    pass
            self.end_rest()
            if self.process.poll() is None:
                self.process.kill()
        else:
            self.end_rest()

    def end_rest(self) -> None:
        """End what is left of the tree: after a slot finished, a process one of its tests left behind."""
        if os.name == "nt":
            if self.job is not None:
                _kernel32.TerminateJobObject(self.job, 1)
        else:
            try:
                os.killpg(self.process.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):  # nothing left in the group
                pass

    def close(self) -> None:
        if self.job is not None:
            _kernel32.CloseHandle(self.job)
            self.job = None


def running_test(progress: Path, now: float) -> str:
    """What a slot was running, from its plugin's file: the test and the seconds since it started."""
    try:
        started, nodeid = progress.read_text(encoding="utf-8").strip().split("\t", 1)
        seconds = now - float(started)
    except (OSError, ValueError):
        return "no test started yet (collection or the session's start)"
    return f"{nodeid.split('::')[0]} ({nodeid}), running for {seconds:.0f} s"


def slot_numbers(shard: int, shards: int, procs: int) -> list[int]:
    """The slots (counted from 1, out of shards * procs) that shard `shard` of `shards` runs."""
    if not 1 <= shard <= shards:
        raise ValueError(f"shard {shard} is not from 1 to {shards}")
    return [(shard - 1) * procs + k for k in range(1, procs + 1)]


def merge(out: Path, slot_dirs: list[Path]) -> bool:
    """junit.xml, shard.json and durations.json of the shard from its slots; False when a slot left no files."""
    suites, reports, durations = [], [], {"tests": {}, "groups": {}}
    for folder in slot_dirs:
        try:
            suite = ET.parse(folder / "junit.xml").getroot()
            suites.append(suite[0] if suite.tag == "testsuites" else suite)
            reports.append(json.loads((folder / "shard.json").read_text(encoding="utf-8")))
            recorded = json.loads((folder / "durations.json").read_text(encoding="utf-8"))
            durations["tests"].update(recorded["tests"])
            durations["groups"].update(recorded["groups"])
        except (OSError, ValueError, KeyError, ET.ParseError, IndexError):
            return False
    collected = {report["collected"] for report in reports}
    if len(collected) != 1:
        return False
    root = ET.Element("testsuites")
    merged = ET.SubElement(root, "testsuite", name="pytest")
    for suite in suites:
        merged.extend(suite.findall("testcase"))
    cases = merged.findall("testcase")
    for attribute, tag in (("failures", "failure"), ("errors", "error"), ("skipped", "skipped")):
        merged.set(attribute, str(sum(1 for case in cases if case.find(tag) is not None)))
    merged.set("tests", str(len(cases)))
    merged.set("time", f"{max(float(suite.get('time') or 0) for suite in suites):.3f}")
    ET.ElementTree(root).write(out / "junit.xml", encoding="utf-8", xml_declaration=True)
    (out / "shard.json").write_text(
        json.dumps({"collected": collected.pop(), "selected": sum(report["selected"] for report in reports)}) + "\n",
        encoding="utf-8",
    )
    (out / "durations.json").write_text(json.dumps(durations, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--shard", required=True, help="I/N: this is shard I of N")
    parser.add_argument("--procs", type=int, required=True, help="pytest processes at once")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--timeout", type=float, default=25, help="minutes before the slots are killed")
    parser.add_argument("pytest_args", nargs=argparse.REMAINDER, help="after --: the arguments for every pytest process")
    args = parser.parse_args(argv)

    index, shards = (int(part) for part in args.shard.split("/"))
    slots = slot_numbers(index, shards, args.procs)
    total = shards * args.procs
    extra = args.pytest_args[1:] if args.pytest_args[:1] == ["--"] else args.pytest_args
    args.out.mkdir(parents=True, exist_ok=True)

    running = []
    plugin_path = os.pathsep.join(filter(None, [str(PLUGIN_FOLDER), os.environ.get("PYTHONPATH")]))
    for slot in slots:
        folder = args.out / f"slot-{slot}"
        folder.mkdir(parents=True, exist_ok=True)
        command = [
            sys.executable, "-m", "pytest", "-p", "slot_progress", *extra, "--shard", f"{slot}/{total}",
            "--junitxml", str(folder / "junit.xml"), "--shard-report", str(folder / "shard.json"),
            "--record-durations", str(folder / "durations.json"),
        ]  # fmt: skip
        log = (folder / "pytest.log").open("w", encoding="utf-8")
        progress = (folder / "running.txt").resolve()  # absolute: a test may change the directory
        progress.unlink(missing_ok=True)
        # each pytest process holds one slot of the runner, so a budgeted run in it takes its part of the memory net (tests/conftest.py)
        env = {**os.environ, SLOTS_VARIABLE: str(args.procs), PROGRESS_VARIABLE: str(progress), "PYTHONPATH": plugin_path}
        running.append((slot, folder, log, Tree(command, stdout=log, env=env)))

    def stop(signum, frame):  # a SIGTERM to the script (a `timeout` around it) ends it through the kill below
        raise SystemExit(128 + signum)

    if os.name != "nt":  # the slots lead sessions of their own: a signal to the script's group no longer reaches them
        signal.signal(signal.SIGTERM, stop)
    deadline = time.monotonic() + args.timeout * 60
    codes = {}
    try:
        try:
            for slot, _, _, tree in running:
                tree.process.wait(timeout=max(1.0, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            now = time.time()
            for slot, folder, _, tree in running:
                if tree.process.poll() is None:
                    print(
                        f"::error::slot {slot}/{total} killed at the {args.timeout:g}-minute timeout, with every process it started;"
                        f" it was running {running_test((folder / 'running.txt').resolve(), now)}",
                        flush=True,
                    )
                    codes[slot] = KILLED
                    tree.kill()
    except BaseException:  # an interrupt, a SIGTERM, or a fault in the kill above: no slot outlives the shard
        for _, _, _, tree in running:
            tree.kill()
        raise
    killed_by = time.monotonic() + KILL_WAIT_SECONDS  # one bound for all the slots: the step must end inside the job's cap
    for slot, _, log, tree in running:
        try:
            code = tree.process.wait(timeout=max(0.1, killed_by - time.monotonic()))
        except subprocess.TimeoutExpired:
            print(f"::error::slot {slot}/{total} had not ended {KILL_WAIT_SECONDS:g} s after the kill; the shard goes on without it", flush=True)
            code = KILLED
        codes.setdefault(slot, code)
        tree.end_rest()
        tree.close()
        log.close()

    ok = True
    for slot, folder, _, _ in running:
        text = (folder / "pytest.log").read_text(encoding="utf-8", errors="replace")
        print(f"::group::slot {slot}/{total} (exit {codes[slot]})")
        print(text)
        print("::endgroup::")
        report = folder / "shard.json"
        empty = report.is_file() and json.loads(report.read_text(encoding="utf-8")).get("selected") == 0
        if codes[slot] != 0 and not (codes[slot] == NO_TESTS and empty):
            print(f"slot {slot}/{total} failed (exit code {codes[slot]})")
            ok = False
    if not merge(args.out, [folder for _, folder, _, _ in running]):
        print("a slot left no result files", file=sys.stderr)
        ok = False
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
