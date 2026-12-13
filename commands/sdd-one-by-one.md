---
description: "Turn one-by-one questions on or off: each question to you comes alone, in an option selector"
---

Argument: `on`, `off`, or `status` (no argument means `status`).

The mode file is `sdd-question-mode` in the Claude config folder (`$CLAUDE_CONFIG_DIR` when that is
set, else `~/.claude`; `$SDD_QUESTION_MODE_FILE` overrides both). The
question-check hook reads it: while the file starts with `one-by-one`, the hook sends back every
`AskUserQuestion` call that holds more than one question.

- `on`: write the single line `one-by-one` to the mode file. Reply: "One-by-one questions are on.
  I ask each question alone and wait for your answer before the next one."
- `off`: delete the mode file. Reply: "One-by-one questions are off."
- `status`: say whether the mode file exists and starts with `one-by-one`, and whether the question
  check is registered (a `PreToolUse` entry in `settings.json` of the same folder that runs
  `question-check.py`). If it is not registered, say: "The mode is a rule only; run the installer
  with the question check to enforce it."

When the user turns the mode on or off in their own words ("ask me one by one", "stop one by
one"), do the same as `on` or `off`. Never change the mode on your own.
