# Tech Stack and Conventions

<!-- Fill this in with your project's technical context. Every agent reads this. -->

## Stack
<!-- Language, framework, runtime, database, etc. -->

## Code Conventions
<!-- Naming, formatting, module structure, import ordering, etc. -->

## Modularity
<!-- The "no god files" rule. Every agent reads this; the code-reviewer enforces it mechanically
     with ~/.claude/tools/sdd-module-size.py. A source file may not end over the limit AND grow.
     Existing god files may only hold or shrink; new code goes into a new module. Test files over
     the limit are reported as a warning and never block. -->
- Module size limit: 500 lines
<!-- Optional: globs the check skips (generated code, vendored code). Docs and data are never checked. -->
<!-- - Module size exempt: generated/**, vendor/** -->

## Acceptance Probe
<!-- Optional, user-written only — no agent writes or edits it. The one gate that checks BEHAVIOUR,
     not text: a consumer build, a simulator run, an invariant sweep. It must never touch a live
     system; agents run it only when it is marked sim-only. A non-zero exit blocks. -->
<!-- - Probe command: `python -m mypkg.check --all-variants` -->
<!-- - Probe when: feature-review          (or: every-task) -->
<!-- - Probe scope: sim-only -->

## Pipeline
<!-- Optional overrides for the orchestrator. -->
<!-- - Specialist grace: 1200 s           (heartbeat staleness window; vault-reader default 2400 s) -->
<!-- - Stage overlap: on                  (set `off` to disable Level 1 overlap) -->
<!-- - Task waves: 2                     (opt-in: run two independent tasks concurrently in
                                            isolated worktrees with one combined gate; absent = off) -->
<!-- - Wave-isolated tests: no           (`yes` when tests use no shared database/port/device/cache) -->
<!-- Spec files your TESTS read stay in the suite-record tree hash; every other `.specs/` file is
     left out (absent = all of `.specs/` left out). Comma-separated git globs under `.specs/`. -->
<!-- - Suite spec inputs: .specs/features/*/design.md -->

## Testing
<!-- Framework, conventions, directory structure, how to run tests -->
<!-- Example: "pytest in tests/, mirror source structure, run with `pytest -v`" -->
<!-- The test settings that ~/.claude/tools/sdd-test-run.py reads. Every task runs only its
     affected tests; the full suite runs once per feature, at the feature review. -->
<!-- - Test command: `uv run pytest -q -n {workers}`   ({workers} = the memory-sized count) -->
<!-- - Affected tests command: `uv run python -m scripts.select_tests --changed {files}`
       (prints one test path or node id a line; printing the whole-suite path means "all") -->
<!-- - Affected tests whole suite: tests -->
<!-- - Full suite triggers: tests/fixtures/**, data/schema/*.json   (extra globs; conftest.py,
       pytest config and lockfiles always trigger the full suite) -->
<!-- - Test worker memory: 1024        (MiB one test worker needs; measure the peak once) -->
<!-- - Test memory reserve: 2048       (MiB kept free for the OS and other work) -->
<!-- - Test workers max: 8 -->
<!-- - Test serial workers: 0          (the {workers} value of a serial run; 0 for pytest-xdist) -->

## Dependencies
<!-- Package manager, how to add dependencies, any restrictions -->

## Build and Run
<!-- How to build, run, lint, format the project -->

## Knowledge Vault
<!-- Optional. If this project has a curated Obsidian/markdown knowledge vault, give its
     absolute root path here. The orchestrator passes this to the vault-reader / vault-writer
     agents as the default; it is never read into the main session directly. -->
<!-- Example: "Vault root: /Users/you/Projects/lynx-manager/vault (MOC: workspace-management.md)" -->
<!-- Vault root: -->

