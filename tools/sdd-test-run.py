#!/usr/bin/env python3
"""sdd-test-run.py — run a task's affected tests, or the full suite, sized to the host's memory.

    sdd-test-run.py workers [-C DIR]                       -> the worker plan as JSON, exit 0
    sdd-test-run.py select  [-C DIR] [--changed F...]      -> the affected selection as JSON
    sdd-test-run.py run     [-C DIR] (--affected [--changed F...] | --full | --paths P...)
                            [--also P...] [--record PATH] [--lock-wait S] [--heartbeat FILE]

Settings come from `.specs/steering/tech.md`, as list lines (`- Key: value`, backticks optional):

    Test command:              the suite command; `{workers}` is replaced by the worker count
                               (required for `run`). Selected paths are appended at the end.
    Affected tests command:    prints the tests a change set affects, one path or node id a line;
                               `{files}` is replaced by the changed files. Optional.
    Affected tests whole suite: the printed path that means "every test" (default `tests`).
    Full suite triggers:       extra comma-separated globs whose change runs the full suite.
    Test worker memory:        MiB one worker needs (default 1024).
    Test memory reserve:       MiB kept free for the OS and other work (default 2048).
    Test workers max:          an upper bound on workers (default: the core count).
    Test serial workers:       the `{workers}` value of the last, serial attempt (default `0`,
                               which pytest-xdist reads as "no worker processes").

`--affected` takes the changed files from `--changed` or, without it, from git: the uncommitted
changes against HEAD plus untracked, non-ignored files, `.specs/` left out. The selection widens to
the FULL suite — fail closed — when a changed file is test infrastructure, global test
configuration, a lockfile or a `Full suite triggers:` match; when the selector exits non-zero,
prints the whole-suite path, or selects nothing; or when no `Affected tests command:` is declared
and no `--paths` are given. `--also` adds paths (a retry's failing tests) to an affected selection.

Memory. The worker count is planned from the cores and the available memory. A parallel run whose
worker process died (a killed or crashed worker, an out-of-memory exit status) is not a test result:
it is re-run with half the workers, down to a serial run. A test's own failure text never counts as
a memory failure, and a serial run counts as one only on an out-of-memory exit status. Only one run
per host goes at a time (an operating-system file lock); a second run waits (`--lock-wait`, default
540 s, below the 600 s limit of an agent's foreground command).

Heartbeat. A full suite can run for longer than the orchestrator's staleness window (a LAW suite on
WSL takes 21-23 min), while the agent's status file does not change. `--heartbeat FILE` touches the
file's modification time every 60 s while the tests run, so a long run never reads as a stall.

The record (`--record`, JSON) holds the scope, the changed files, the selection, the platform, the
attempts and the tree hash before and after. Exit codes: 0 PASS; 1 FAIL; 2 usage or configuration
error; 3 MEMORY (memory failure even serial); 4 VOID (the tree changed during the run); 5 the host
lock was not free in time. Standard library only.
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import os
import platform
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path, PurePosixPath

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sdd_host import HostLock, LockTimeout, available_memory_mb, logical_cores, plan_workers  # noqa: E402
from sdd_tree import COMMENT, TECH, TreeError, git, identity, spec_inputs  # noqa: E402

EXIT_PASS, EXIT_FAIL, EXIT_USAGE, EXIT_MEMORY, EXIT_VOID, EXIT_LOCK = 0, 1, 2, 3, 4, 5

# A change to one of these can change the result of any test: the full suite runs.
FULL_TRIGGERS = ["conftest.py", "**/conftest.py", "pytest.ini", "tox.ini", "setup.cfg",
                 "pyproject.toml", "noxfile.py", ".python-version", ".gitattributes",
                 "uv.lock", "poetry.lock", "Pipfile", "Pipfile.lock", "requirements*.txt",
                 "**/requirements*.txt", "package.json", "package-lock.json", "yarn.lock",
                 "pnpm-lock.yaml", "jest.config.*", "vitest.config.*", "go.mod", "go.sum",
                 "Cargo.lock"]

# Evidence that a WORKER PROCESS died, not that a test failed: a test's own failure text (an
# assertion that mentions MemoryError, a log line about memory) never counts.
WORKER_CRASH = re.compile(
    r"node down: Not properly terminated|\[gw\d+\] node down|worker '?gw\d+'? crashed|"
    r"replacing crashed worker|^Killed\b", re.M)
# SIGKILL (POSIX and shell form); Windows STATUS_NO_MEMORY and STATUS_COMMITMENT_LIMIT
# (unsigned and signed forms).
MEMORY_STATUS = {-9, 137, 0xC0000017, -1073741801, 0xC000012D, -1073741523}
TEST_PATH = re.compile(r"^[\w.-]+(/[\w.-]+)+(::\S+)?$")
COUNTS = re.compile(r"(\d+) (passed|failed|errors?|skipped|xfailed|xpassed|deselected)")


class ConfigError(Exception):
    pass


def settings(top: Path) -> dict:
    tech = top / TECH
    text = COMMENT.sub("", tech.read_text(encoding="utf-8", errors="replace")) if tech.is_file() else ""
    found: dict = {}
    for m in re.finditer(r"^\s*[-*]\s*\**([A-Za-z][A-Za-z ]+?)\**:\**\s*(.+?)\s*$", text, re.M):
        value = m.group(2).strip()
        if value.startswith("`") and value.endswith("`") and value.count("`") == 2:
            value = value[1:-1]
        found.setdefault(m.group(1).strip().lower(), value)

    def number(key: str, default):
        raw = found.get(key)
        if raw is None:
            return default
        hit = re.match(r"\d+", raw)
        if not hit:
            raise ConfigError(f"tech.md `{key}` is not a number: {raw}")
        return int(hit.group(0))

    return {
        "command": found.get("test command"),
        "selector": found.get("affected tests command"),
        "whole": found.get("affected tests whole suite", "tests").strip("/") or "tests",
        "triggers": [g.strip().strip("`") for g in found.get("full suite triggers", "").split(",")
                     if g.strip()],
        "per_worker": number("test worker memory", 1024),
        "reserve": number("test memory reserve", 2048),
        "max": number("test workers max", None),
        "serial": found.get("test serial workers", "0"),
    }


def changed_files(top: Path) -> list[str]:
    """Uncommitted changes and new files; `.specs/` left out except the declared suite inputs.

    `--no-renames` lists a rename as its old and its new path, so the importers of the old path
    are selected too.
    """
    specs = [":/", ":(top,exclude).specs"]
    inputs = [f":(top,glob){g}" for g in spec_inputs(top)]
    files: list[str] = []
    for pathspec in [specs] + ([inputs] if inputs else []):
        files += git(top, "diff", "--name-only", "--no-renames", "HEAD", "--", *pathspec).splitlines()
        files += git(top, "ls-files", "--others", "--exclude-standard", "--", *pathspec).splitlines()
    return sorted({f.strip() for f in files if f.strip()})


def full_trigger(files: list[str], extra: list[str]) -> str | None:
    for name in files:
        path = PurePosixPath(name)
        for glob in FULL_TRIGGERS + extra:
            if fnmatch.fnmatch(name, glob) or ("/" not in glob and fnmatch.fnmatch(path.name, glob)):
                return f"{name} matches {glob}"
    return None


def argv_of(command: str) -> list[str]:
    if sys.platform == "win32":  # keep backslashes in Windows paths; drop the outer quotes
        argv = [t[1:-1] if len(t) > 1 and t[0] == t[-1] and t[0] in "\"'" else t
                for t in shlex.split(command, posix=False)]
    else:
        argv = shlex.split(command, posix=True)
    exe = shutil.which(argv[0]) if argv else None
    return [exe or argv[0], *argv[1:]] if argv else argv


def select(top: Path, cfg: dict, files: list[str], also: list[str]) -> dict:
    """The selection: {"scope": "affected"|"full", "paths": [...], "why": str, "ignored": [...]}."""
    full = {"scope": "full", "paths": [], "ignored": []}
    if not files and not also:
        return {**full, "why": "no changed file"}
    trigger = full_trigger(files, cfg["triggers"])
    if trigger:
        return {**full, "why": trigger}
    if not cfg["selector"]:
        return {**full, "why": "no `Affected tests command:` in tech.md and no --paths"}
    argv = []
    for token in argv_of(cfg["selector"]):
        argv.extend(files if token == "{files}" else [token])
    try:
        proc = subprocess.run(argv, cwd=top, capture_output=True, text=True, encoding="utf-8",
                              errors="replace")
    except OSError as exc:
        return {**full, "why": f"selector did not start: {exc}"}
    if proc.returncode != 0:
        return {**full, "why": f"selector exit {proc.returncode}: {proc.stderr.strip()[-300:]}"}
    paths, ignored, lost = [], [], []
    for line in proc.stdout.splitlines():
        line = line.strip().replace("\\", "/")
        if not line:
            continue
        if line.rstrip("/") == cfg["whole"]:
            return {**full, "why": "selector chose the whole suite"}
        if (top / line.split("::")[0]).exists():
            paths.append(line)
        elif TEST_PATH.match(line):
            lost.append(line)  # looks like a test path but is not in the tree
        else:
            ignored.append(line)
    if lost:
        return {**full, "why": f"selector printed paths that do not exist: {lost[:5]}",
                "ignored": ignored}
    paths = sorted(set(paths) | set(also))
    if not paths:
        return {**full, "why": "selector selected nothing", "ignored": ignored}
    return {"scope": "affected", "paths": paths, "why": "selector", "ignored": ignored}


def counts_of(output: str) -> dict:
    tail = output[-4000:]
    return {kind.rstrip("s") if kind.startswith("error") else kind: int(n)
            for n, kind in COUNTS.findall(tail)}


def memory_failure(code: int, output: str, serial: bool) -> bool:
    """A memory exit status always counts; a crashed worker counts only for a parallel run."""
    if code in MEMORY_STATUS:
        return True
    return code != 0 and not serial and bool(WORKER_CRASH.search(output))


class Heartbeat:
    """Touch `path` every `interval` seconds until stopped; a missing path is left alone."""

    def __init__(self, path: Path | None, interval: float = 60.0):
        self.path, self.interval = path, interval
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self._beat, daemon=True)

    def _beat(self) -> None:
        while not self.stop.wait(self.interval):
            try:
                os.utime(self.path)  # type: ignore[arg-type]
            except OSError:
                pass

    def __enter__(self) -> "Heartbeat":
        if self.path is not None:
            self.thread.start()
        return self

    def __exit__(self, *exc) -> None:
        self.stop.set()


def attempt(argv: list[str], top: Path, log: Path, lock_fd: int) -> tuple[int, str]:
    lines: list[str] = []
    extra: dict = {}
    if sys.platform != "win32":
        # The child holds the lock too, so a killed runner never lets a second run start beside
        # its still-running tests; its own session lets a stop signal reach every worker.
        extra = {"pass_fds": (lock_fd,), "start_new_session": True}
    with log.open("a", encoding="utf-8") as sink:
        proc = subprocess.Popen(argv, cwd=top, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, encoding="utf-8", errors="replace", **extra)
        assert proc.stdout is not None
        for line in proc.stdout:
            sys.stdout.write(line)
            sink.write(line)
            lines.append(line)
        code = proc.wait()
    sys.stdout.flush()
    return code, "".join(lines)


def worker_plan(cfg: dict) -> dict:
    cores, avail = logical_cores(), available_memory_mb()
    return {"platform": sys.platform, "python": platform.python_version(), "cores": cores,
            "availableMb": avail, "perWorkerMb": cfg["per_worker"], "reserveMb": cfg["reserve"],
            "max": cfg["max"],
            "workers": plan_workers(cores, avail, cfg["per_worker"], cfg["reserve"], cfg["max"])}


def run(top: Path, cfg: dict, sel: dict, record_path: Path | None, lock_wait: float,
        heartbeat: Path | None = None) -> int:
    if not cfg["command"]:
        raise ConfigError("tech.md has no `Test command:` line")
    started = time.time()
    record = {"schema": "sdd-test-record", "version": 1, "scope": sel["scope"], "why": sel["why"],
              "changed": sel.get("changed", []), "selection": sel["paths"], "attempts": []}
    log = Path(tempfile.mkstemp(prefix="sdd-test-run-", suffix=".log")[1])
    beat_every = float(os.environ.get("SDD_HEARTBEAT_SECONDS", "60"))
    with Heartbeat(heartbeat, beat_every), HostLock(wait_seconds=lock_wait) as lock:
        plan = worker_plan(cfg)
        record.update(plan=plan, lockWaitSeconds=round(lock.waited, 1), log=str(log))
        record["treeHash"] = identity(top)
        uses_workers = "{workers}" in cfg["command"]
        workers = plan["workers"]
        result, output = "FAIL", ""
        while True:
            value = str(workers) if workers > 1 or not uses_workers else cfg["serial"]
            argv = [t.replace("{workers}", value) for t in argv_of(cfg["command"])] + sel["paths"]
            t0 = time.monotonic()
            code, output = attempt(argv, top, log, lock.fd)
            oom = memory_failure(code, output, serial=not uses_workers or workers <= 1)
            record["attempts"].append({"workers": value, "exit": code, "memoryFailure": oom,
                                       "seconds": round(time.monotonic() - t0, 1)})
            if not oom:
                result = "PASS" if code == 0 else "FAIL"
                break
            if not uses_workers or workers <= 1:
                result = "MEMORY"
                break
            fits = plan_workers(logical_cores(), available_memory_mb(), cfg["per_worker"],
                                cfg["reserve"], cfg["max"])
            workers = max(1, min(workers // 2, fits))
            print(f"sdd-test-run: memory failure; re-run with {workers if workers > 1 else 'serial'}"
                  " workers", file=sys.stderr)
        record["treeHashAfter"] = identity(top)
    if record["treeHashAfter"] != record["treeHash"]:
        result = "VOID"
    record.update(result=result, counts=counts_of(output), seconds=round(time.time() - started, 1),
                  memoryRetries=sum(a["memoryFailure"] for a in record["attempts"]))
    if record_path:
        record_path.parent.mkdir(parents=True, exist_ok=True)
        record_path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    last = record["attempts"][-1]
    print(f"sdd-test-run: {result} scope={record['scope']} tree={record['treeHash']} "
          f"workers={last['workers']} memoryRetries={record['memoryRetries']} "
          f"platform={sys.platform} seconds={record['seconds']} counts={json.dumps(record['counts'])}")
    return {"PASS": EXIT_PASS, "FAIL": EXIT_FAIL, "MEMORY": EXIT_MEMORY, "VOID": EXIT_VOID}[result]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="sdd-test-run.py", description=__doc__.splitlines()[0])
    parser.add_argument("-C", dest="cwd", default=".")
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("workers")
    sel_p = sub.add_parser("select")
    sel_p.add_argument("--changed", nargs="+")
    sel_p.add_argument("--also", nargs="+", default=[])
    run_p = sub.add_parser("run")
    form = run_p.add_mutually_exclusive_group(required=True)
    form.add_argument("--affected", action="store_true")
    form.add_argument("--full", action="store_true")
    form.add_argument("--paths", nargs="+")
    run_p.add_argument("--changed", nargs="+")
    run_p.add_argument("--also", nargs="+", default=[])
    run_p.add_argument("--record")
    run_p.add_argument("--lock-wait", type=float, default=540)
    run_p.add_argument("--heartbeat", help="a file whose mtime is refreshed every 60 s during the run")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):  # a Windows pipe uses the ANSI code page
        sys.stdout.reconfigure(errors="replace")
    try:
        top = Path(git(Path(args.cwd), "rev-parse", "--show-toplevel").strip())
        cfg = settings(top)
        if args.action == "workers":
            print(json.dumps(worker_plan(cfg), indent=2))
            return EXIT_PASS
        files = args.changed if args.changed is not None else changed_files(top)
        if args.action == "select":
            print(json.dumps({**select(top, cfg, files, args.also), "changed": files}, indent=2))
            return EXIT_PASS
        if args.full:
            sel = {"scope": "full", "paths": [], "why": "--full"}
        elif args.paths:
            sel = {"scope": "paths", "paths": sorted(set(args.paths) | set(args.also)),
                   "why": "--paths"}
            trigger = full_trigger(files, cfg["triggers"])
            if trigger:
                sel = {"scope": "full", "paths": [], "why": trigger}
        else:
            sel = select(top, cfg, files, args.also)
        sel["changed"] = files
        return run(top, cfg, sel, Path(args.record) if args.record else None, args.lock_wait,
                   Path(args.heartbeat) if args.heartbeat else None)
    except (ConfigError, TreeError, ValueError) as exc:
        print(f"sdd-test-run: {exc}", file=sys.stderr)
        return EXIT_USAGE
    except LockTimeout as exc:
        print(f"sdd-test-run: {exc}", file=sys.stderr)
        return EXIT_LOCK


if __name__ == "__main__":
    sys.exit(main())
