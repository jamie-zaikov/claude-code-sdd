"""Tests of hooks/question-check.py, its settings entry and the /sdd-one-by-one command.

Each test names the wrong result it rejects. Expected values come from the Communication Style
rule in CLAUDE.md (a lone id is denied, an id after plain words in parentheses passes; one-by-one
mode allows one question per call), not from the hook's own output.
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOOK = ROOT / "hooks" / "question-check.py"
sys.path.insert(0, str(ROOT))
from sdd_install import settings as sdd_settings  # noqa: E402

try:
    from tests import prose
except ImportError:
    import prose


def question(text, header="Choice", options=None):
    return {"question": text, "header": header, "multiSelect": False,
            "options": options or [{"label": "Yes", "description": "Go on."},
                                   {"label": "No", "description": "Stop."}]}


class HookTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.mode = Path(self.tmp.name) / "mode"

    def denied(self, *questions, tool="AskUserQuestion", raw=None):
        payload = raw if raw is not None else json.dumps(
            {"tool_name": tool, "tool_input": {"questions": list(questions)}})
        env = dict(os.environ, SDD_QUESTION_MODE_FILE=str(self.mode))
        proc = subprocess.run([sys.executable, str(HOOK)], input=payload, capture_output=True,
                              text=True, env=env)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        if not proc.stdout.strip():
            return None
        out = json.loads(proc.stdout)["hookSpecificOutput"]
        self.assertEqual(out["permissionDecision"], "deny")
        return out["permissionDecisionReason"]

    def test_a_lone_id_is_denied_with_a_rewrite_hint(self):
        # rejects: "FR-5.16 fails" reaching the user
        reason = self.denied(question("Does FR-5.16 still hold?"))
        self.assertIn("FR-5.16", reason)
        self.assertIn("plain", reason)

    def test_ids_in_every_field_are_checked(self):
        # rejects: a lone id hidden in a header, label or option description
        for q in (question("Keep the default?", header="OQ-D3"),
                  question("Keep it?", options=[{"label": "Per DD-4", "description": "x"},
                                                {"label": "No", "description": "y"}]),
                  question("Keep it?", options=[{"label": "Yes", "description": "As RA-20 says."},
                                                {"label": "No", "description": "y"}])):
            with self.subTest(q=q):
                self.assertIsNotNone(self.denied(q))

    def test_an_explained_id_passes(self):
        # rejects: blocking the allowed form, plain words first and the id in parentheses
        self.assertIsNone(self.denied(question(
            "Does the rule that a lock never waits forever (FR-5.16) still hold?")))
        self.assertIsNone(self.denied(question("Keep the spin speed (see OQ-N3 (open))?")))

    def test_lab_names_code_spans_and_paths_pass(self):
        # rejects: denying gene, compound, cell-line and part names that look like ids
        for text in ("Stain for PD-L1 and PD-1 before the sort?", "Add SR-1 to the medium?",
                     "Use the TC-1 line?", "Order the RT-2 cable?", "Keep `FR-12` in the code?",
                     "Edit .specs/notes/FR-12.md now?", "Is FR-12.md the right file?",
                     "Keep the AC-130 part?"):
            with self.subTest(text=text):
                self.assertIsNone(self.denied(question(text)))

    def test_every_spec_id_kind_is_caught(self):
        # rejects: a spec id kind that slips through (requirement, open question, decision, amendment)
        for text in ("Keep NFR-2?", "Answer OQ-D3 now?", "Answer OQ-7 now?", "Keep DD-16?",
                     "Apply RA-20?", "Does FR-5.16 hold?"):
            with self.subTest(text=text):
                self.assertIsNotNone(self.denied(question(text)))

    def test_newer_option_fields_are_checked(self):
        # rejects: a lone id hidden in an option field the hook did not know about
        self.assertIsNotNone(self.denied(question("Keep it?", options=[
            {"label": "Yes", "description": "Go on.", "preview": "Applies DD-4."},
            {"label": "No", "description": "Stop."}])))

    def test_mode_file_follows_the_claude_config_folder(self):
        # rejects: a mode set by /sdd-one-by-one in a custom config folder that the hook never sees
        env = {k: v for k, v in os.environ.items() if k != "SDD_QUESTION_MODE_FILE"}
        env["CLAUDE_CONFIG_DIR"] = self.tmp.name
        (Path(self.tmp.name) / "sdd-question-mode").write_text("one-by-one\n")
        payload = json.dumps({"tool_name": "AskUserQuestion", "tool_input": {"questions": [
            question("Question 1 of 2: a?"), question("Question 2 of 2: b?")]}})
        proc = subprocess.run([sys.executable, str(HOOK)], input=payload, capture_output=True,
                              text=True, env=env)
        self.assertIn("one-by-one mode is on", proc.stdout)

    def test_plain_questions_and_other_tools_pass(self):
        # rejects: a check that blocks ordinary questions or other tools
        self.assertIsNone(self.denied(question("Do you want the hook?")))
        self.assertIsNone(self.denied(question("FR-12?"), tool="Bash"))

    def test_malformed_input_is_allowed(self):
        # rejects: a style check that blocks every question when its input is odd
        self.assertIsNone(self.denied(raw="not json"))
        self.assertIsNone(self.denied(raw=json.dumps({"tool_name": "AskUserQuestion",
                                                      "tool_input": {"questions": "x"}})))

    def test_one_by_one_mode_allows_one_question_per_call(self):
        # rejects: several questions in one call while the user asked for one at a time
        two = (question("Question 1 of 2: hook?"), question("Question 2 of 2: default?"))
        self.assertIsNone(self.denied(*two))  # mode off: two related questions may share a call
        self.mode.write_text("one-by-one\n")
        self.assertIn("one-by-one mode is on", self.denied(*two))
        self.assertIsNone(self.denied(two[0]))
        self.mode.write_text("off\n")
        self.assertIsNone(self.denied(*two))


class SettingsTest(unittest.TestCase):
    def entries(self, settings):
        return [(g.get("matcher"), h) for g in settings.get("hooks", {}).get("PreToolUse", [])
                for h in g.get("hooks", []) if sdd_settings.is_managed(h, sdd_settings.QUESTION_HOOK)]

    def test_merge_adds_one_entry_and_is_idempotent(self):
        # rejects: a missing registration, a duplicate on re-install, or a wrong matcher
        hooks = Path("/h")
        once = sdd_settings.merge_question({}, "/py", hooks)
        twice = sdd_settings.merge_question(once, "/py", hooks)
        self.assertEqual(once, twice)
        found = self.entries(twice)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0][0], "AskUserQuestion")

    def test_secret_merge_keeps_the_question_entry(self):
        # rejects: a secret-handling re-install that silently drops the question check
        hooks = Path("/h")
        both = sdd_settings.merge(sdd_settings.merge_question({}, "/py", hooks), "/py", hooks)[0]
        self.assertEqual(len(self.entries(both)), 1)

    def test_unmerge_removes_it(self):
        # rejects: an uninstall that leaves settings pointing at a deleted hook
        merged = sdd_settings.merge_question({"hooks": {"PreToolUse": [
            {"matcher": "Bash", "hooks": [{"type": "command", "command": "mine.sh"}]}]}}, "/py", Path("/h"))
        after = sdd_settings.unmerge(merged, [])
        self.assertEqual(self.entries(after), [])
        self.assertEqual(after["hooks"]["PreToolUse"][0]["hooks"][0]["command"], "mine.sh")

    def test_uninstall_removes_the_script(self):
        # rejects: a hook file left behind after uninstall
        text = (ROOT / "uninstall.py").read_text()
        self.assertIn('("hooks", "hooks", "question-check.py")', text)

    def test_installer_self_test_proves_both_directions(self):
        # rejects: registering a hook that denies nothing, or denies everything
        sys.path.insert(0, str(ROOT))
        import importlib.util
        spec = importlib.util.spec_from_file_location("sdd_install_main", ROOT / "install.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        self.assertEqual(mod.check_question([sys.executable, str(HOOK)]), [])
        self.assertNotEqual(mod.check_question([sys.executable, "-c", "pass"]), [])


class InstallTest(unittest.TestCase):
    def setUp(self):
        self.base = Path(tempfile.mkdtemp(prefix="sdd question test "))
        self.addCleanup(__import__("shutil").rmtree, self.base, ignore_errors=True)
        (self.base / "home").mkdir()
        self.dest = self.base / "claude home"

    def run_script(self, script, *args):
        env = {k: v for k, v in os.environ.items() if k != "CLAUDE_CONFIG_DIR"}
        env.update(HOME=str(self.base / "home"), USERPROFILE=str(self.base / "home"), NO_COLOR="1")
        return subprocess.run([sys.executable, str(ROOT / script), "--claude-home", str(self.dest),
                               "--yes", *args], stdin=subprocess.DEVNULL, capture_output=True,
                              text=True, env=env, timeout=300)

    def question_entries(self):
        data = json.loads((self.dest / "settings.json").read_text(encoding="utf-8"))
        return [h for g in data.get("hooks", {}).get("PreToolUse", []) for h in g.get("hooks", [])
                if sdd_settings.is_managed(h, sdd_settings.QUESTION_HOOK)]

    def test_a_fresh_install_writes_no_backup(self):
        # rejects: SDD's own settings saved as the user's "pre-install" backup
        proc = self.run_script("install.py", "--no-pre-push")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(len(self.question_entries()), 1)
        for name in ("settings.json.bak", "settings.json.sdd-orig.bak"):
            self.assertFalse((self.dest / name).exists(), name)

    def test_the_check_has_its_own_opt_out(self):
        # rejects: the question check tied to the secret-handling flag
        proc = self.run_script("install.py", "--no-pre-push", "--no-question-check")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(self.question_entries(), [])
        self.assertTrue((self.dest / "hooks" / "secret-guard.py").exists())

    def test_no_hooks_skips_it_unless_asked(self):
        # rejects: a hook installed after the user said no hooks, or the explicit flag ignored
        proc = self.run_script("install.py", "--no-pre-push", "--no-hooks")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertFalse((self.dest / "settings.json").exists())
        proc = self.run_script("install.py", "--no-pre-push", "--no-hooks", "--question-check")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(len(self.question_entries()), 1)

    def test_uninstall_removes_entry_and_file(self):
        # rejects: a registration left pointing at a deleted hook
        self.assertEqual(self.run_script("install.py", "--no-pre-push").returncode, 0)
        proc = self.run_script("uninstall.py")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertFalse((self.dest / "hooks" / "question-check.py").exists())
        if (self.dest / "settings.json").exists():
            self.assertEqual(self.question_entries(), [])


class DocsTest(unittest.TestCase):
    def test_command_and_rule_describe_the_mode(self):
        # rejects: a mode the user cannot set, or a rule that allows rewording past the check
        cmd = (ROOT / "commands" / "sdd-one-by-one.md").read_text()
        self.assertTrue(prose.near(cmd, r"`on`", r"`one-by-one`", r"mode file"))
        self.assertTrue(prose.near(cmd, r"Never change the mode on your own"))
        claude = (ROOT / "CLAUDE.md").read_text()
        self.assertTrue(prose.near(claude, r"question check enforces part of this",
                                   r"lone id", window=500))
        self.assertTrue(prose.near(claude, r"never reword only\s+to get past the check"))


if __name__ == "__main__":
    unittest.main()
