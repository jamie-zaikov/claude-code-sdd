#!/usr/bin/env python3
"""question-check.py — PreToolUse hook for AskUserQuestion: the plain-terms rule, enforced.

The Communication Style rule in CLAUDE.md asks that a question to the user never leans on a lone
spec or pipeline id, and that in one-by-one mode each question goes in its own call. Prose rules
alone kept failing, so this hook checks every AskUserQuestion call before the user sees it and
denies it, with the reason, when:

1. a question, header or option field holds a lone spec id — a requirement, open question,
   design decision or amendment id such as `FR-5.16`, `NFR-2`, `OQ-D3`, `DD-4`, `RA-20` — outside
   parentheses. Lab and product names that look alike (`PD-L1`, `SR-1`, `TC-1`, `RT-2`) are not
   spec ids and pass, and so does an id inside a code span or a file path. "The lock timeout rule (FR-5.16)" passes: the plain words come first and the id
   follows as a reference. "FR-5.16 fails" is denied.
2. one-by-one mode is on and the call holds more than one question. The mode is on when the file
   `sdd-question-mode` in the Claude config folder (`$CLAUDE_CONFIG_DIR`, else `~/.claude`; or
   `$SDD_QUESTION_MODE_FILE`) starts with `one-by-one`; the
   `/sdd-one-by-one` command writes and removes it.

The agent rewrites the question and calls again. This is a style check, not a security control:
malformed input, another tool, or any error allows the call (exit 0, no output). Stdlib only.
"""

import json
import os
import re
import sys
from pathlib import Path

# Spec and pipeline ids: requirements, open questions, design decisions, review and plan items.
ID = re.compile(r"(?<![\w/.-])(?:(?:N?FR|DD|RA)-\d+(?:\.\d+)*|OQ-[A-Z]?\d+)\b(?![\w/-]|\.[A-Za-z])")
PARENS = re.compile(r"\([^()]*\)")
CODE = re.compile(r"`[^`]*`")


def mode_file() -> Path:
    home = os.environ.get("CLAUDE_CONFIG_DIR") or str(Path.home() / ".claude")
    return Path(os.environ.get("SDD_QUESTION_MODE_FILE") or Path(home) / "sdd-question-mode")


def one_by_one() -> bool:
    try:
        return mode_file().read_text(encoding="utf-8").strip().lower().startswith("one-by-one")
    except OSError:
        return False


def texts(question: dict):
    for key in ("question", "header"):
        if isinstance(question.get(key), str):
            yield question[key]
    for option in question.get("options") or []:
        if isinstance(option, dict):
            for value in option.values():  # label, description and any newer text field
                if isinstance(value, str):
                    yield value


def lone_ids(text: str) -> list:
    outside = CODE.sub(" ", text)
    while True:  # strip nested parentheses from the inside out
        stripped = PARENS.sub(" ", outside)
        if stripped == outside:
            break
        outside = stripped
    return ID.findall(outside)


def problems(tool_input: dict) -> list:
    questions = [q for q in tool_input.get("questions") or [] if isinstance(q, dict)]
    found = []
    if one_by_one() and len(questions) > 1:
        found.append(f"one-by-one mode is on, and this call holds {len(questions)} questions. Ask "
                     "only the first one now, with \"Question 1 of N\" at the start, and wait for the "
                     "answer before the next call.")
    ids = sorted({i for q in questions for t in texts(q) for i in lone_ids(t)})
    if ids:
        found.append("these ids stand alone: " + ", ".join(ids) + ". Say what each one means in plain "
                     "words first; the id may follow in parentheses, for example \"the rule that a "
                     "lock never waits forever (FR-5.16)\".")
    return found


def main() -> int:
    try:
        data = json.load(sys.stdin)
        if data.get("tool_name") != "AskUserQuestion":
            return 0
        found = problems(data.get("tool_input") or {})
    except Exception:  # a style check never blocks on its own failure
        return 0
    if found:
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": "Question check (CLAUDE.md, Communication Style): "
                                        + " ".join(found) + " Rewrite the question and ask again.",
        }}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
