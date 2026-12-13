#!/usr/bin/env python3
"""Prose-contract tests for pipeline-throughput Phase B.

Phase B (revised by the tester-affected-tests change): each task runs only its affected tests
through `sdd-test-run.py`; the full suite runs once per feature, at the Feature Review Gate; a red
full suite is attributed to a task from the test records. It also plans integration units and adds
a test-quality rule for the tester. Each pin
names a rule's key words and direction (`prose.near` refuses a negated match), so a pin goes RED
when the rule is removed or inverted and stays GREEN when it is reworded or re-wrapped. Run:
    python3 -m unittest tests.test_throughput_phase_b -v
"""

import unittest
from pathlib import Path

try:
    from tests import prose
except ImportError:  # run from inside tests/
    import prose

ROOT = Path(__file__).resolve().parent.parent


def read(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.orch = read("agents/orchestrator.md")
        cls.tester = read("agents/task-tester.md")
        cls.validator = read("agents/task-validator.md")
        cls.executor = read("agents/task-executor.md")
        cls.tasks = read("agents/tasks-agent.md")
        cls.checker = read("agents/spec-consistency-checker.md")
        cls.claude = read("CLAUDE.md")

    def near(self, text, label, *terms, window=160):
        if not prose.near(text, *terms, window=window):
            self.fail(f"{label}: missing {' … '.join(terms)}")

    def lacks(self, text, pat, label):
        if prose.search(text, pat):
            self.fail(f"{label}: forbidden /{pat}/ present")


class TestScopeRuleTest(Base):
    """Affected tests per task, one full suite per feature, fail closed to the full suite."""

    def test_tasks_run_affected_tests_not_the_full_suite(self):
        self.near(self.orch, "rule", r"affected tests per task, one full suite per feature")
        self.near(self.orch, "tool", r"`sdd-test-run.py run --affected`", r"`Affected tests command:`")
        self.near(self.orch, "once per feature", r"full suite runs \*\*once per feature\*\*",
                  r"Feature Review Gate")
        self.lacks(self.orch, r"full suite runs at least\s+once per accepted candidate",
                   "old per-candidate full suite")

    def test_the_selection_fails_closed_to_the_full_suite(self):
        self.near(self.orch, "widen", r"Widen to the full suite — fail closed")
        for case in (r"test infrastructure", r"(?<!outside )a lockfile", r"`Full suite triggers:`",
                     r"selector fails", r"selects nothing", r"gitignored input",
                     r"installed environment", r"cannot list the importers"):
            self.near(self.orch, f"widen case {case}", r"Widen to the full suite", case, window=900)

    def test_an_affected_record_is_never_full_suite_evidence(self):
        self.near(self.orch, "records", r"`suiteRecord` holds full-suite runs only",
                  r"affected run is never\s+full-suite evidence")
        self.near(self.orch, "test record", r"`taskStatus\[N\]\.testRecord`")

    def test_a_memory_failure_is_a_blocker_never_a_pass(self):
        self.near(self.orch, "memory", r"`MEMORY` result", r"blocker", r"never a\s+PASS")
        self.near(self.orch, "halving", r"half the workers", r"serial")

    def test_feature_review_runs_the_one_full_suite_first(self):
        self.near(self.orch, "settle", r"the feature's one full suite", r"`mode: suite-only` once",
                  r"reviewers start only after a PASS", window=900)
        self.near(self.orch, "reuse", r"equals the suite record's\s+`treeHash`", r"do not\s+run the suite again")

    def test_a_red_full_suite_finds_suspects_and_repairs_with_the_whole_feature(self):
        # rejects: blaming the task whose selection ran the test green (the old records)
        self.near(self.orch, "not evidence", r"old test records are not\s+evidence of the cause")
        self.near(self.orch, "suspects", r"`sdd-test-run.py select --changed <those files>`",
                  r"selection now holds\s+a failing test file", window=300)
        self.near(self.orch, "owner", r"\*\*latest suspect\*\*", r"\*\*last\*\* task when there is no suspect")
        self.near(self.orch, "scope", r"holds \*\*every task of the feature\*\*")
        self.near(self.orch, "counter", r"counts on `featureRepairCount`", r"not on the task's `retryCount`",
                  r"cap of three apply to `featureRepairCount`", window=300)

    def test_repairs_rerun_affected_tests_not_the_full_suite(self):
        # rejects: a full suite per repair round
        self.near(self.orch, "in-attempt", r"tester runs the affected tests once", r"`mode: affected-only`")
        self.near(read("playbooks/sdd-waves.md"), "wave repair", r"affected tests run once more",
                  r"`mode: affected-only`")

    def test_a_retry_adds_the_failing_tests(self):
        self.near(self.orch, "retry scope", r"A retry runs the affected tests plus the tests that failed before")
        self.near(self.tester, "tester retry", r"On a retry", r"`--also")

    def test_no_waiting_state_remains(self):
        for doc, name in ((self.orch, "orchestrator"), (read("commands/sdd-status.md"), "status"),
                          (read("commands/sdd-overnight.md"), "overnight"),
                          (read("playbooks/sdd-waves.md"), "waves"), (self.tasks, "tasks-agent"),
                          (self.checker, "checker"), (self.validator, "validator"),
                          (self.executor, "executor"), (self.tester, "tester")):
            self.lacks(doc, r"(set to|is|are) `awaiting_candidate`", f"{name} waiting state")
        self.near(self.orch, "vocabulary", r"`pending`, `in_progress`, `complete`, or `deferred`")
        self.near(self.orch, "old state", r"older state file's `awaiting_candidate`\s+reads as `complete`")

    def test_the_tester_gets_the_record_path(self):
        self.near(self.orch, "stage 2", r"test record path", r"failing tests for `--also`")


class TesterTest(Base):
    def test_tester_runs_affected_tests_through_the_tool(self):
        self.near(self.tester, "affected", r"After your \*\*final\*\* change, run the \*\*affected tests once\*\*",
                  r"`sdd-test-run.py run --affected")
        self.near(self.tester, "not default", r"full-suite run per task is \*\*not\*\* the default")
        self.near(self.tester, "no selector", r"declares no `Affected tests command:`", r"`--paths",
                  r"direct importers")
        self.near(self.tester, "escape", r"cannot list the importers, use `--full`")
        self.near(self.tester, "record format", r"Test record:", r"scope affected / paths / full",
                  r"memory retries", r"<platform>")
        self.near(self.tester, "memory", r"`MEMORY`", r"never as a pass")
        self.near(self.tester, "heartbeat", r"Pass `--heartbeat <your status file>` on every run",
                  r"never reads the run as a stall", window=300)

    def test_tests_are_portable_across_platforms(self):
        self.near(self.tester, "portable", r"Portable tests", r"macOS, Linux", r"Windows")
        self.near(self.tester, "proc", r"Do not read `/proc`")
        self.near(self.tester, "crlf", r"Do not depend on line endings", r"`core.autocrlf=true`")
        self.near(self.tester, "posix", r"Do not assume a POSIX-only module", r"fake", r"skipif")
        self.lacks(self.tester, r"(may|can|should) read `/proc`", "procfs allowed")

    def test_each_new_test_names_the_wrong_result_it_rejects(self):
        self.near(self.tester, "rejects", r"Each new test names the wrong result it rejects")
        self.near(self.tester, "summary", r"rejects: <the wrong result>", r"expected from:")

    def test_expected_values_come_from_outside_the_code(self):
        self.near(self.tester, "oracle", r"Expected values come from outside the code under test",
                  r"contract", r"calculation")
        self.near(self.tester, "no echo", r"(Never|Not) from\s+a second call to the same production path")
        self.lacks(self.tester, r"(Or|Also|May come) from\s+a second call", "echo oracle allowed")

    def test_important_guards_are_proved_on_a_scratch_copy(self):
        self.near(self.tester, "guard", r"important guard proves itself", r"scratch copy",
                  r"never the checkout", r"turn red")

    def test_prose_checks_accept_rewording(self):
        self.near(self.tester, "prose", r"checks prose", r"accepts an equivalent\s+rewording",
                  r"fails\s+on a change of meaning")

    def test_reuse_counts_only_for_the_same_wrong_result(self):
        self.near(self.tester, "reuse", r"existing test that\s+already rejects the same wrong result")
        self.lacks(self.tester, r"Each cited requirement should have at least one test that verifies it",
                   "old one-test-per-requirement incentive")


class CodexReviewTest(Base):
    """PR #26 Codex review: the unit-repair scope reaches every stage; a guard proof isolates effects."""

    def test_unit_repair_scope_reaches_every_stage(self):
        self.near(self.orch, "scope", r"`unitRepair` scope", r"every task of the feature", r"their\s+files and their requirements")
        self.near(self.orch, "stages", r"Pass `unitRepair` to", r"executor, tester, validator and reviewers")
        self.near(self.orch, "outside", r"change outside `unitRepair` stays scope creep")
        self.near(self.validator, "validator", r"inside the `unitRepair` scope", r"is not scope creep",
                  r"any other\s+change for another task's requirements is")
        self.near(self.tester, "tester", r"passes a `unitRepair` scope", r"may add a regression test",
                  r"requirement it names")

    def test_guard_proof_isolates_effects(self):
        self.near(self.tester, "isolation", r"isolates files only, not\s+effects",
                  r"\*\*only\*\* against an offline fake or spy, or a disposable backend",
                  r"live or shared target", r"unreachable", window=300)
        self.near(self.tester, "blocked", r"cannot\s+establish that isolation", r"do not run the mutation",
                  r"`blocked`")


class ValidatorTest(Base):
    def test_validator_checks_the_test_record_covers_the_diff(self):
        self.near(self.validator, "record", r"tester's \*\*test record\*\*")
        self.near(self.validator, "valid", r"valid only when all of these hold", r"`result` is `PASS`",
                  r"every file in the\s+task's diff", r"`changed` list", window=400)
        self.near(self.validator, "fail", r"`MEMORY` or `VOID` result", r"misses a file of the diff", r"FAIL")
        self.near(self.validator, "enough", r"affected scope is enough", r"Feature Review Gate")

    def test_validator_checks_test_quality(self):
        self.near(self.validator, "quality", r"name the wrong result it rejects",
                  r"not from a second\s+call to the same production path")
        self.near(self.validator, "fail", r"protects nothing", r"FAIL with the test name")


class ExecutorTest(Base):
    def test_repair_retry_may_fix_the_unit(self):
        self.near(self.executor, "unit fix", r"red full suite", r"may fix any file of the tasks",
                  r"`unitRepair` scope")
        self.near(self.executor, "no full suite", r"Do \*\*not\*\* run the full suite", r"affected tests")


class TasksAgentTest(Base):
    def test_integration_units_keep_producer_and_consumer_together(self):
        self.near(self.tasks, "units", r"Integration units", r"producer and the consumer it needs",
                  r"one task")
        self.near(self.tasks, "why", r"leave the suite\s+red or the path unusable")

    def test_no_candidate_marks(self):
        self.near(self.tasks, "scope", r"Test scope", r"only the tests that its changes affect",
                  r"full suite runs once per feature")
        self.near(self.tasks, "no mark", r"do not write a `Candidate:` line")
        self.lacks(self.tasks, r"Write `no` only when", "old candidate mark rule")
        self.lacks(self.checker, r"Candidate marks", "checker still audits candidate marks")


class ClaudeMdTest(Base):
    def test_global_rule_states_the_test_scope_policy(self):
        self.near(self.claude, "bullet", r"Affected tests per task, one full suite per feature",
                  r"sdd-test-run\.py run --affected")
        self.near(self.claude, "widen", r"widens to the full suite", r"test infrastructure", r"lockfile")
        self.near(self.claude, "red", r"red full suite starts a\s+repair", r"every\s+task of the feature")
        self.near(self.claude, "quality", r"names the wrong result it\s+rejects")
        self.near(self.claude, "portable", r"passes on macOS, Linux\s+and Windows")
        self.near(self.claude, "memory", r"Memory-safe test runs", r"half the workers", window=300)
        self.near(self.claude, "windows", r"`python3` is often a broken alias on Windows", r"`py -3`")
        self.lacks(self.claude, r"One full suite per candidate", "old candidate bullet")


if __name__ == "__main__":
    unittest.main(verbosity=2)
