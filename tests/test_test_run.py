"""Tests of tools/sdd-test-run.py and tools/sdd_host.py — affected tests and memory-safe runs.

Each test names the wrong result it rejects. Expected values come from the documented rules (the
tool's docstring and the tester contract), not from a second call to the tool.
"""

import json
import os
import shlex
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOL = ROOT / "tools" / "sdd-test-run.py"
sys.path.insert(0, str(ROOT / "tools"))
import sdd_host  # noqa: E402

PY = shlex.quote(sys.executable)

# A fake suite: it "runs out of memory" above MAXW workers, fails when FAIL_ME exists, and writes
# a file when TOUCH exists (a run that changes the tree). It echoes its arguments.
FAKE_SUITE = textwrap.dedent("""
    import os, sys
    workers = sys.argv[1]
    print("args:", " ".join(sys.argv[1:]))
    maxw = int(os.environ.get("MAXW", "99"))
    if maxw < 0:  # MAXW=-1: even the serial run is killed by the out-of-memory killer
        print("Killed")
        sys.exit(137)
    if workers != "0" and int(workers) > maxw:
        print("[gw3] node down: Not properly terminated")
        sys.exit(1)
    if os.path.exists("RED_MEMORY_TEXT"):  # a real red test whose message mentions memory
        print("E   AssertionError: expected MemoryError, got out of memory")
        print("1 failed, 2 passed in 0.1s")
        sys.exit(1)
    if os.path.exists("SLOW"):
        import time
        time.sleep(1.5)
    if os.path.exists("TOUCH"):
        open("made-by-run.txt", "w").write("x")
    if os.path.exists("FAIL_ME"):
        print("1 failed, 2 passed in 0.1s")
        sys.exit(1)
    print("3 passed in 0.1s")
""")

FAKE_SELECTOR = textwrap.dedent("""
    import os, sys
    mode = os.environ.get("SEL", "paths")
    if mode == "fail":
        sys.exit(2)
    if mode == "whole":
        print("tests"); sys.exit(0)
    if mode == "none":
        print("impact select: no test selected"); sys.exit(0)
    if mode == "lost":
        print("tests/test_a.py")
        print("tests/test_gone.py")
        sys.exit(0)
    print("impact select: 1 file selected")  # a notice line, not a path
    print("tests/test_a.py")
""")


class Repo:
    def __init__(self, selector=True, extra=""):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "tests").mkdir()
        (self.root / "tests" / "test_a.py").write_text("x = 1\n")
        (self.root / "src.py").write_text("y = 1\n")
        (self.root / "suite.py").write_text(FAKE_SUITE)
        (self.root / "sel.py").write_text(FAKE_SELECTOR)
        steer = self.root / ".specs" / "steering"
        steer.mkdir(parents=True)
        lines = [f"- Test command: `{PY} suite.py {{workers}}`",
                 "- Test worker memory: 1000", "- Test memory reserve: 1000"]
        if selector:
            lines.append(f"- Affected tests command: `{PY} sel.py {{files}}`")
        lines.append("<!-- - Test workers max: 1 -->")  # a commented line is not a setting
        (steer / "tech.md").write_text("## Testing\n" + "\n".join(lines) + "\n" + extra)
        for cmd in (["init", "-q"], ["add", "-A"],
                    ["-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "base"]):
            subprocess.run(["git", *cmd], cwd=self.root, check=True, capture_output=True)
        self.lock = self.root.parent / f"{self.root.name}.lock"

    def tool(self, *args, **env):
        environ = dict(os.environ, SDD_TEST_LOCK=str(self.lock), **env)
        environ.setdefault("SDD_CORES", "16")  # plans must not depend on this host's cores
        return subprocess.run([sys.executable, str(TOOL), "-C", str(self.root), *args],
                              capture_output=True, text=True, env=environ)

    def run_record(self, *args, **env):
        rec = self.root.parent / f"{self.root.name}-record.json"
        proc = self.tool("run", *args, "--record", str(rec), **env)
        data = json.loads(rec.read_text()) if rec.exists() else None
        return proc, data


class SelectionTest(unittest.TestCase):
    def setUp(self):
        self.repo = Repo()
        self.addCleanup(self.repo.tmp.cleanup)

    def select(self, *files, **env):
        proc = self.repo.tool("select", "--changed", *files, **env)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout)

    def test_selector_paths_are_the_affected_scope(self):
        # rejects: running the full suite for a plain source change the selector maps
        sel = self.select("src.py")
        self.assertEqual(sel["scope"], "affected")
        self.assertEqual(sel["paths"], ["tests/test_a.py"])
        self.assertIn("impact select: 1 file selected", sel["ignored"])

    def test_a_printed_test_path_that_does_not_exist_widens_to_full(self):
        # rejects: an affected run that silently drops part of the selector's answer
        sel = self.select("src.py", SEL="lost")
        self.assertEqual(sel["scope"], "full")
        self.assertIn("tests/test_gone.py", sel["why"])

    def test_a_rename_lists_the_old_path_too(self):
        # rejects: the importers of a moved module left out of the selection
        subprocess.run(["git", "mv", "src.py", "moved.py"], cwd=self.repo.root, check=True)
        sel = json.loads(self.repo.tool("select").stdout)
        self.assertEqual(sel["changed"], ["moved.py", "src.py"])

    def test_declared_spec_inputs_count_as_changes(self):
        # rejects: a spec file the tests read left out of the changed files
        repo = Repo(extra="- Suite spec inputs: .specs/features/*/design.md\n")
        self.addCleanup(repo.tmp.cleanup)
        design = repo.root / ".specs" / "features" / "f" / "design.md"
        design.parent.mkdir(parents=True)
        design.write_text("d\n")
        (repo.root / ".specs" / "features" / "f" / "notes.md").write_text("n\n")
        sel = json.loads(repo.tool("select").stdout)
        self.assertEqual(sel["changed"], [".specs/features/f/design.md"])

    def test_test_infrastructure_and_lockfiles_widen_to_full(self):
        # rejects: an affected run after a change that can alter any test's result
        for name in ("tests/conftest.py", "conftest.py", "uv.lock", "pyproject.toml",
                     "requirements-dev.txt", ".gitattributes"):
            with self.subTest(name=name):
                self.assertEqual(self.select("src.py", name)["scope"], "full")

    def test_selector_failure_whole_and_empty_widen_to_full(self):
        # rejects: an empty or broken selection read as "no test is affected"
        for mode in ("fail", "whole", "none"):
            with self.subTest(mode=mode):
                self.assertEqual(self.select("src.py", SEL=mode)["scope"], "full")

    def test_no_selector_widens_to_full(self):
        # rejects: a silent empty run when the project declares no selector
        repo = Repo(selector=False)
        self.addCleanup(repo.tmp.cleanup)
        sel = json.loads(repo.tool("select", "--changed", "src.py").stdout)
        self.assertEqual(sel["scope"], "full")

    def test_declared_trigger_widens_to_full(self):
        # rejects: ignoring the project's own `Full suite triggers:` globs
        repo = Repo(extra="- Full suite triggers: data/*.json, `fixtures/**`\n")
        self.addCleanup(repo.tmp.cleanup)
        sel = json.loads(repo.tool("select", "--changed", "data/x.json").stdout)
        self.assertEqual(sel["scope"], "full")

    def test_changed_files_come_from_git_without_specs(self):
        # rejects: a spec edit counted as a code change, or a new untracked test missed
        (self.repo.root / "src.py").write_text("y = 2\n")
        (self.repo.root / "tests" / "test_new.py").write_text("z = 1\n")
        (self.repo.root / ".specs" / "steering" / "product.md").write_text("p\n")
        sel = json.loads(self.repo.tool("select").stdout)
        self.assertEqual(sel["changed"], ["src.py", "tests/test_new.py"])


class RunTest(unittest.TestCase):
    def setUp(self):
        self.repo = Repo()
        self.addCleanup(self.repo.tmp.cleanup)
        (self.repo.root / "src.py").write_text("y = 2\n")

    def test_affected_run_appends_the_selection(self):
        # rejects: the selection computed but the whole suite run anyway
        proc, rec = self.repo.run_record("--affected", SDD_AVAILABLE_MB="5000")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("args: 4 tests/test_a.py", proc.stdout)  # (5000-1000)//1000 = 4 workers
        self.assertEqual((rec["result"], rec["scope"], rec["changed"]), ("PASS", "affected", ["src.py"]))
        self.assertEqual(rec["counts"], {"passed": 3})
        self.assertEqual(rec["plan"]["platform"], sys.platform)

    def test_memory_failure_retries_with_fewer_workers(self):
        # rejects: an out-of-memory worker crash reported as a red test
        proc, rec = self.repo.run_record("--full", SDD_AVAILABLE_MB="9000", MAXW="2")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual([a["workers"] for a in rec["attempts"]], ["8", "4", "2"])
        self.assertEqual((rec["result"], rec["memoryRetries"]), ("PASS", 2))

    def test_a_red_test_that_mentions_memory_is_a_fail(self):
        # rejects: a real failure re-run and reported as MEMORY because of its message text
        (self.repo.root / "RED_MEMORY_TEXT").write_text("")
        proc, rec = self.repo.run_record("--full", SDD_AVAILABLE_MB="9000")
        self.assertEqual(proc.returncode, 1)
        self.assertEqual((rec["result"], len(rec["attempts"])), ("FAIL", 1))

    def test_memory_failure_down_to_serial_is_memory_not_pass(self):
        # rejects: a PASS, or a plain FAIL, when every attempt ran out of memory
        proc, rec = self.repo.run_record("--full", SDD_AVAILABLE_MB="4000", MAXW="-1")
        self.assertEqual(proc.returncode, 3)
        self.assertEqual(rec["attempts"][-1]["workers"], "0")  # the serial value
        self.assertEqual(rec["result"], "MEMORY")

    def test_real_failure_is_not_retried(self):
        # rejects: a red test re-run until it looks green
        (self.repo.root / "FAIL_ME").write_text("")
        proc, rec = self.repo.run_record("--full", SDD_AVAILABLE_MB="5000")
        self.assertEqual(proc.returncode, 1)
        self.assertEqual((rec["result"], len(rec["attempts"])), ("FAIL", 1))
        self.assertEqual(rec["counts"], {"failed": 1, "passed": 2})

    def test_low_memory_runs_serial_from_the_start(self):
        # rejects: a planned worker count the free memory cannot hold
        proc, rec = self.repo.run_record("--full", SDD_AVAILABLE_MB="1500")
        self.assertEqual(rec["attempts"][0]["workers"], "0")
        self.assertEqual(rec["result"], "PASS")

    def test_a_run_that_changes_the_tree_is_void(self):
        # rejects: a record keyed to a tree the run itself changed
        (self.repo.root / "TOUCH").write_text("")
        proc, rec = self.repo.run_record("--full", SDD_AVAILABLE_MB="5000")
        self.assertEqual(proc.returncode, 4)
        self.assertEqual(rec["result"], "VOID")

    def test_paths_mode_still_widens_on_a_trigger(self):
        # rejects: a tester-derived scope that skips the full suite after a lockfile change
        (self.repo.root / "uv.lock").write_text("lock\n")
        proc, rec = self.repo.run_record("--paths", "tests/test_a.py", SDD_AVAILABLE_MB="5000")
        self.assertEqual(rec["scope"], "full")
        self.assertNotIn("tests/test_a.py", proc.stdout.splitlines()[0])

    def test_also_adds_failing_tests_to_the_selection(self):
        # rejects: a retry that drops the tests that failed before
        (self.repo.root / "tests" / "test_b.py").write_text("b = 1\n")
        proc, rec = self.repo.run_record("--affected", "--also", "tests/test_b.py",
                                         SDD_AVAILABLE_MB="5000")
        self.assertEqual(rec["selection"], ["tests/test_a.py", "tests/test_b.py"])

    def test_a_long_run_refreshes_the_heartbeat_file(self):
        # rejects: a long suite whose status file goes stale and reads as a stalled agent
        (self.repo.root / "SLOW").write_text("")
        status = self.repo.root.parent / f"{self.repo.root.name}-status.json"
        status.write_text("{}")
        self.addCleanup(status.unlink, missing_ok=True)
        os.utime(status, (1_000_000, 1_000_000))  # an old mtime
        proc, rec = self.repo.run_record("--full", "--heartbeat", str(status),
                                         SDD_AVAILABLE_MB="5000", SDD_HEARTBEAT_SECONDS="0.2")
        self.assertEqual(rec["result"], "PASS")
        self.assertGreater(status.stat().st_mtime, 1_000_000 + 1)

    def test_a_held_lock_times_out(self):
        # rejects: two suite runs on one host at the same time
        with sdd_host.HostLock(path=self.repo.lock, wait_seconds=0):
            proc, _ = self.repo.run_record("--full", "--lock-wait", "0", SDD_AVAILABLE_MB="5000")
        self.assertEqual(proc.returncode, 5)

    def test_a_leftover_lock_file_never_blocks(self):
        # rejects: a crashed run's empty or corrupt lock file blocking every later run
        self.repo.lock.write_text("")
        self.addCleanup(self.repo.lock.unlink, missing_ok=True)
        proc, rec = self.repo.run_record("--full", "--lock-wait", "0", SDD_AVAILABLE_MB="5000")
        self.assertEqual(rec["result"], "PASS")

    def test_the_lock_is_free_again_after_a_run(self):
        # rejects: a lock that outlives the run that took it
        self.addCleanup(self.repo.lock.unlink, missing_ok=True)
        self.repo.run_record("--full", SDD_AVAILABLE_MB="5000")
        with sdd_host.HostLock(path=self.repo.lock, wait_seconds=0):
            pass


class PlanTest(unittest.TestCase):
    def test_plan_workers_fits_memory_and_cores(self):
        # rejects: workers above the cores, above free memory, or zero (expected: hand arithmetic)
        self.assertEqual(sdd_host.plan_workers(14, 6750, 1024, 2048), 4)   # the lab PC figures
        self.assertEqual(sdd_host.plan_workers(2, 18100, 1024, 2048), 2)   # the 2-core VM
        self.assertEqual(sdd_host.plan_workers(14, 1024 + 2048 - 1, 1024, 2048), 1)  # just short
        self.assertEqual(sdd_host.plan_workers(8, None, 1024, 2048), 8)
        self.assertEqual(sdd_host.plan_workers(8, 1000, 1024, 2048), 1)
        self.assertEqual(sdd_host.plan_workers(8, 99999, 1024, 2048, max_workers=3), 3)

    def test_this_host_reports_a_memory_figure(self):
        # rejects: a platform reader that silently returns nothing on a supported OS
        if sys.platform in ("darwin", "win32") or sys.platform.startswith("linux"):
            env = os.environ.pop("SDD_AVAILABLE_MB", None)
            try:
                self.assertGreater(sdd_host.available_memory_mb() or 0, 0)
            finally:
                if env is not None:
                    os.environ["SDD_AVAILABLE_MB"] = env


if __name__ == "__main__":
    unittest.main()
