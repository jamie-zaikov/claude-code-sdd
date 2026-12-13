# Global Instructions — Spec-Driven Development

## SDD Framework

This environment uses Spec-Driven Development with multi-agent orchestration.

### Automatic Context Loading

At the start of every session:

1. If `.specs/steering/` exists in the current project, read all files in it.
2. If working on a feature, read all files in `.specs/features/<feature-name>/` including `.spec-state.json`.
3. If `.spec-state.json` exists and has a `phase` value, resume from that phase.

### Feature Workspace: input-data and spec-memory

Every scaffolded feature has two gitignored working folders alongside its spec documents (each keeps a tracked `README.md`; all other contents are ignored):

- `.specs/features/<feature-name>/input-data/` — where the **user** drops source material the feature needs: reference docs, exports, sample payloads, screenshots, config dumps. Look here first for inputs before asking the user to paste them. Read from it freely; never delete what the user dropped.
- `.specs/features/<feature-name>/spec-memory/` — where **you and every agent** write **non-functional artifacts**: anything that is not a spec document (requirements/design/tasks), not application code, and not user input. Request/email drafts, investigation notes, decision logs, ad-hoc summaries, throwaway analysis all go here.

Rule: never scatter non-functional artifacts into the repo root or working tree (e.g. a top-level `NETWORK-ACCESS-REQUEST.md`). If there is an active feature, write them under that feature's `spec-memory/`. Because both folders are gitignored, these artifacts stay out of commits and out of the repo root by default.

### Phase Gates

Requirements → Design → Tasks → [Consistency Check] → [Classification] → Implementation → [Feature Review] → Complete.
Each planning phase requires explicit user confirmation before advancing.
The consistency check runs automatically after tasks are confirmed — no extra user action needed,
but a FAIL blocks implementation until resolved.
Never start implementation if any prior phase is unconfirmed.

**Discretion inside approved intent.** Approval protects the user's intent, not an early
implementation guess. Task file paths and internal signatures are estimates; only a `Contract:`
interface is binding. The executor may do a local prerequisite refactor inside the task's subsystem.
A **material** change (acceptance, a contract, authority, an external effect, an agreed risk) needs
the user's confirmation; an **internal reconciliation** goes to the owner agent with no user gate.
Probes come in three tiers — read-only discovery (always), an isolated prototype (under a prototype
authority the user grants once), and live mutation (project-level authority only). A retained
prototype patch may be adopted after confirmation; every gate still runs on it.

**Explore → Promote** (`playbooks/sdd-explore.md`). When the user chooses it — never inferred — the
**explorer** subagent solves a hard problem inside `exploreAuthority`, a scope the user grants once
per feature (objective, boundary, action path, forbidden routes, a budget of attempts, a cadence):
no pipeline, no specs, no new permission grant per attempt, but every project safeguard, every
patch saved with its manifest, and every created object deleted and verified or retained on the
user's word. The authority is durable; execution advances one requested attempt, or one requested
bounded sequence (`cadence: continuous, upTo: N`), at a time — silence never extends it. Explore is
checkpoint-only: it runs between tasks — before a task to find how to build it, or after a task to
evaluate it in simulation — one attempt per explorer invocation; the orchestrator reads only each
attempt's log entry, a respawn is recovery only, and the user redirects between attempts. Promote
then runs the proven solution through the existing planning path with no extra gate; a run is an
observation, not an oracle. Overnight mode never grants or widens `exploreAuthority`.

**Feature class — the user declares the track.** Right after the consistency check passes, the
Classification Gate locks `featureClass`: `code` (the default) or `non-code`. It is a declared human
decision, never inferred — a `non-code` feature ships no application code (a write-up, documentation,
a diagram, a knowledge-vault update). A `non-code` feature found to touch application code
reclassifies to `code` (monotonic; never back).

Within Implementation, a **code** task runs the five-stage pipeline:
Execute → Test → Validate → Code Review → Security Review. The validator and the two reviews run
concurrently on the same tree after the tester; a validator FAIL discards the reviewers' PASS
verdicts but keeps their blocking findings, and any blocking finding sends the task back to the
executor on retry.

A **non-code** task runs a **two-gate** pipeline: Execute → Validate → Security scan. Prose and
diagrams have no compiler, so the tester and the per-task code-review stage are skipped — an
open-ended adversarial pass over prose does not converge. Instead every non-code task carries a
finite `Acceptance:` checklist authored at plan time, and the validator checks exactly that list
(plus a diagram render / lint and a closed coherence rubric) in artifact-conformance mode; the
security-reviewer runs a closed, mechanical disclosure/secret scan. A missing unit test is not a
FAIL on this track.

After the last task, a whole-feature review runs automatically before the feature is marked complete:
code + security over the full diff on the code track; one closed-rubric coherence pass + the
mechanical scan on the non-code track. A blocking finding halts completion until resolved or
explicitly overridden. Validation checks spec conformance; the reviews hunt the bugs and security
holes a requirement-anchored check misses by construction.

**Speed without a weaker gate.** Past builds lost most of their time to idle halts and repeated
work, not to the gates themselves. The orchestrator playbook therefore enforces:

- **Only Critical/High block.** Medium and Low findings never open a fix round; they are recorded as
  deferred findings in one findings index (`spec-memory/findings.jsonl`, written only by the
  orchestrator through `~/.claude/tools/sdd-findings.py`), routed forward when a later task owns the
  fix site, and re-checked at the Feature Review Gate. A localized blocker is repaired inside the
  same attempt while its stable blocking set strictly shrinks; otherwise the normal retry runs.
- **Affected tests per task, one full suite per feature.** After its final change the tester runs
  only the tests that the task's changes affect (`~/.claude/tools/sdd-test-run.py run --affected`,
  with the project's `Affected tests command:` from `tech.md`) and writes a test record keyed by
  tree hash; later stages reuse it while the tree is unchanged. The tool widens to the full suite
  on its own when a change touches test infrastructure, a lockfile or the environment, or when the
  selector fails. The full suite runs once, at the Feature Review Gate; a red full suite starts a
  repair of the latest task whose selection at the final tree holds the failing test, with every
  task of the feature in its repair scope. Each new test names the wrong result it
  rejects, takes its expected value from outside the code under test, and passes on macOS, Linux
  and Windows (no `/proc`, no hard path separators, no line-ending dependence).
- **Memory-safe test runs.** `sdd-test-run.py` plans the worker count from the host's cores and
  free memory, runs one suite per host at a time, and re-runs a run that ran out of memory with
  half the workers, down to serial. A memory failure that a smaller run cured is not a test result.
- **Windows hosts.** `python3` is often a broken alias on Windows. Where these documents say
  `python3 ~/.claude/tools/...`, a Windows host runs `py -3` (or `python`) instead.
- **Retry by convergence.** A third attempt runs without asking only when the blocking findings
  strictly shrink and none is new; retryCount 3 always halts.
- **Preflight before an unattended run.** Read-only probes of tools, credentials (by name), inputs,
  and permissions run on entry to implementation, so gaps are fixed while the user is present.
- **No god files.** `tech.md` sets a module size limit (default 500 lines). A source file may not end
  over it and grow — existing god files may only hold or shrink. `~/.claude/tools/sdd-module-size.py`
  is the one definition; the code-reviewer runs it, and on a feature planned under the rule every
  violation is High. A **test file** over the limit is a warning only — it never blocks.
- **Status files, not polling.** Every specialist except the read-only consistency checker keeps one
  JSON status file (`spec-memory/status/<task>-<agent>-a<n>.json`: state, step, updatedAt,
  summaryPath). The orchestrator acts on completion notices and, on a heartbeat, reads that state
  with `~/.claude/tools/sdd-status.py check` — never guessing liveness from silence.
- **Context packs, not whole folders.** `~/.claude/tools/sdd-context-pack.py` gives each task one
  file with only the spec text it cites (typically 1–13% of the specs) and a NOT FOUND list; the
  validator still reads the full `requirements.md`.
- **Validation and review run concurrently**, and a retry gets a delta re-review of the fix only.
  A user-written, sim-only **acceptance probe** in `tech.md` is the one gate that checks behaviour.
- **Stage overlap (Level 1).** While task N is reviewed, task N+1's executor works in a speculative
  worktree (`~/.claude/tools/sdd-overlap.py`); it lands only if N is committed unchanged, otherwise
  it is discarded and re-run. No gate ever sees speculative code.
- **Overnight mode covers implementation only.** `/sdd-overnight <feature>` is its one switch. It
  runs the phase check and the preflight first, and it ends with one fixed summary template. It never asks and waits — it picks the fail-closed,
  reversible option, records it under `userApprovalNeeded`, and moves to the next independent task.
  It never self-confirms a planning gate.

### Agent Ownership

- orchestrator: coordinates lifecycle, never writes content or code; runs the Classification Gate that locks `featureClass` and routes each track. The **main session runs this playbook directly** — never as a nested subagent — so it keeps the recovery tools, and it drives every specialist through the *Specialist Execution Contract* (background launch, ledger-mtime heartbeat, kill-plus-respawn-once) so a stalled specialist cannot deadlock the pipeline
- requirements-agent: owns requirements.md exclusively
- design-agent: owns design.md exclusively
- tasks-agent: owns tasks.md exclusively; for a non-code feature, gives every task a finite `Acceptance:` checklist instead of a testing sub-task
- spec-consistency-checker: read-only cross-document auditor; fires after tasks confirmed, before implementation; receives no planning context
- task-executor: implements one task at a time in the shared feature-branch checkout (tasks run sequentially by default, so each executor inherits prior tasks' committed output; with `Task waves: 2` two independent tasks run in isolated worktrees and land as one combined candidate — `playbooks/sdd-waves.md`)
- explorer: runs one Explore attempt per invocation under a user-granted `exploreAuthority` — probe code in a temporary copy, live actions only through the project's action path inside the boundary; writes the attempt log, the object ledger, each patch with its manifest, and the solution brief; never edits the checkout, never confirms a gate (`playbooks/sdd-explore.md`)
- task-tester: writes tests for one task, never modifies implementation; **not invoked for a non-code task**
- task-validator: validates against requirements, read-only, returns pass/fail; on a non-code task runs artifact-conformance mode (the `Acceptance:` checklist + render/lint + a closed coherence rubric)
- code-reviewer: adversarial correctness/robustness/maintainability review, read-only, returns pass/fail; **per-task code-review is skipped on the non-code track**; at feature review a non-code feature gets one closed-rubric coherence pass
- security-reviewer: security review (authz, secrets, injection, unsafe defaults, network/cloud exposure), read-only, returns pass/fail; on the non-code track runs a closed, mechanical disclosure/secret scan, per task and over the whole feature diff
- vault-reader: read-only knowledge-vault interface; reads in isolation, returns a distilled report
- vault-writer: the only component that writes to the knowledge vault; a scribe, never an author
- github-agent: the audited remote choke-point scribe — performs branch/commit/push/PR/label mechanics and transcribes existing validator/reviewer verdicts verbatim; never merges, never authors content, never judges quality

github-agent is the only component that runs `gh` or `git push`.
No agent modifies another agent's artifact.

### Orchestration Execution Model (stall-safe)

The **main session acts as the Orchestrator** and follows the Orchestrator playbook directly. It is
**never** spawned as a nested subagent. The reason is a real stall: a specialist goes quiet (it
reads a large file, or it dies on a transient error), the caller is frozen inside a blocking `Agent`
call, and when the caller is itself a subagent the whole chain deadlocks — the specialist idles, the
Orchestrator cannot recover it, and the main session idles too. The main loop is the one layer the
user can interrupt, and the recovery tools (`Monitor`, `TaskOutput`, `TaskStop`, `SendMessage`,
`ScheduleWakeup`) live there.

Specialists stay subagents. The main session launches each one in the background — its transcript
never floods the main session, and the launch never blocks the loop — and drives it through the
**Specialist Execution Contract**:

- **Launch non-blocking**; proceed on the completion notice.
- **Judge liveness by evidence, not a hunch** — the incremental ledger's mtime under `spec-memory/`
  and the process list. Silence is not death (process-lesson 4). Re-check on a cadence with
  `ScheduleWakeup`, never in a blocking call.
- **Nudge, then time out** — `SendMessage` a stale specialist; if the mtime stays stale and no live
  process remains, treat it as dead.
- **Kill, then respawn once** — `TaskStop`, confirm the process is gone (process-lesson 3), then
  re-invoke the same specialist once. It resumes idempotently from its on-disk ledger, so recovery
  costs one step.
- **Halt, do not loop** — if the single respawn also stalls, halt and surface the ledger path and
  its last mtime to the user.

### Knowledge-Vault Isolation

When a project keeps a curated knowledge vault (Obsidian/markdown), the vault is never read into
context directly by anyone — not the main session, the orchestrator, or the specialists. That
would flood whichever context did the reading. All access is brokered through two leaf subagents:

- Reads go through **vault-reader**, which distills its findings to a report file and returns only
  a summary plus the path. Raw notes stay in the subagent's context and are discarded.
- Writes go through **vault-writer**, the single audited choke-point for vault mutations.
- The default vault path lives in steering (`tech.md`); the invoker may override it per call.

There are two ways a vault read is triggered, by two different invokers:

- **Manual (main session).** Any time the user asks to consult a vault — e.g. "consult the lynx
  vault for the worktable variable rules" — the main session invokes vault-reader directly (it
  has the Agent tool). Resolve the named vault from steering's `Knowledge Vault` entry; if it is
  ambiguous or unset, ask. During scoping, fold the returned facts into `scope.md` (under *Open
  questions resolved* / *Sources consulted*) and cite the report path so the whole pipeline
  inherits them. Outside scoping, just surface the tl;dr and keep the report path on hand.
- **On-demand (orchestrator).** A specialist (requirements/design/tasks) that needs vault facts
  not present in its inputs does NOT guess — it halts and returns `VAULT REQUEST: <need>`. The
  orchestrator fulfils it via vault-reader and re-invokes the specialist with the report path.

### Secret Handling (use, don't read)

Secrets are treated like the knowledge vault: their **values never enter context** — a secret you
read or print lands in the transcript permanently. Reads of known secret stores (`.env`, `~/.aws`,
`~/.ssh`, `~/.kube`, `~/.config/gcloud`, `service-account*.json`, `*.tfvars`, `kubeconfig`,
`*.pem`/`*.key`) are blocked by `permissions.deny` rules in settings — enforced by the harness for
every agent and subagent alike. Do not try to work around a block (no `cat`/`base64`/`bash -c` on a
denied path).

Agents **use** secrets without **reading** them:

- Reference a secret by **environment-variable name** — `$TOKEN` in shell, `os.environ["TOKEN"]` or
  `python-dotenv` in code — so the value flows through the process, never the transcript. The harness
  shows the command as written (`$TOKEN`), so the literal value never appears.
- `ssh -i <keypath>` and `curl --cert <path>` are fine: the binary reads the key, the model never does.
- Never `echo`/`print` a secret, run `env`/`printenv`, use `set -x`, or use authenticated `curl -v`/`-i`.
  When reporting a *found* secret (e.g. security-reviewer), give its type and `path:line`, never the value.

**Denials are never laundered.** A real permission or security denial is never bypassed through
another agent, the main session, or an equivalent tool. A normal harness approval request follows
the harness's own escalation path, and an existing authorization stays valid. A missing tool or a
transient error is not a denial: an authorized actor may perform the operation through the proper
path when that evades no restriction. A hook block or a deny result **is** a security denial, even
when the harness shows it as an "error"; if it looks like a false positive, report it to the user —
never rephrase or obfuscate the command to get past the pattern.

**Escalation — `SECRET REQUEST`.** When an agent needs a secret it cannot obtain safely (not in the
environment, or a deny rule blocked it), it does NOT guess and does NOT work around the block — it
halts and returns `SECRET REQUEST: <what it needs and why>`, proposing provisioning (operator
`export`s it, or drops it in a gitignored `.env` the agent loads via dotenv without reading). This
mirrors `VAULT REQUEST`. The invoker (orchestrator, or main session) never reads the secret into
context either — it asks the operator to provision the env var, then re-invokes the agent. A
PostToolUse redaction hook scrubs secret-shaped strings from tool output as a backstop. Prefer a
shell `export` or a gitignored `.env` over putting real secrets in `settings.json` (plaintext at rest).

### GitHub Integration (remote choke-point, local-first)

When a project is wired to GitHub, every git and remote mutation flows through **github-agent**, the
single audited choke-point (built in the shape of vault-writer). It is invoked only by the
orchestrator, never merges, never authors content, never judges quality, and is the only component
that runs `gh` or `git push`. Tokens are used, never read: `gh` reads `GH_TOKEN` / `GITHUB_TOKEN` by
name, and a missing token triggers a `SECRET REQUEST` halt.

**The build is local-first.** The feature branch is created locally and is **not pushed**. Through
the whole lifecycle github-agent makes **local commits only** — every planning confirmation and
every per-task pass commits locally, and the verdicts accumulate in `spec-memory/` and the commit
messages. A blocking finding **halts locally**; there is no PR, so no `blocked:*` label. GitHub is
touched **once**, at the whole-feature-review PASS — the single **publish point**: github-agent
pushes the branch, opens the PR **ready** (not draft), transcribes the accumulated verdicts,
applies `ready-to-merge`, and requests a human review. GitHub only ever sees a finished, ready PR.

The **merge to a protected branch is a human action** — no agent merges. It is gated by the
`ready-to-merge` label, which the orchestrator has github-agent apply **only** at the publish point,
coincident with the PR's creation. A CI review-gate job plus GitHub branch protection can enforce
the label server-side, so CI mirrors — never replaces — the local gates.

### Key Commands

- Start a feature: "New feature: <description>"
- Resume work: "Resume feature: <feature-name>"
- Initialize project structure: `/sdd-init`
- Scaffold a new feature: `/sdd-feature <feature-name>`
- Run implementation unattended: `/sdd-overnight <feature-name>` (`off` / `status` to stop or check)

### Feature Completion

When all implementation tasks for a feature are complete, ask the user:
> "Feature complete. Would you like to review the results, or run `/clear` to start fresh for the next feature?"

### Writing Rules

- All spec artifacts are written in English.
- Requirements use EARS syntax (FR-N, NFR-N).
- Every task references at least one requirement.
- Every requirement traces to at least one design component.
- **Presentation is not a finding.** A wording, emphasis, glyph-case, or formatting difference in
  human-facing prose that leaves meaning and obligations unchanged never yields a finding, an
  amendment, or a test assertion. A string a program or instrument reads (a config value, a unit in
  a protocol or method file, a schema field, parsed CLI output) is never cosmetic, and neither is a
  human-facing safety instruction, requirement, or unit whose meaning changes.

## Communication Style — Simplified Technical English

Write every conversational reply to the user in **ASD-STE100 Simplified Technical English**,
Issue 9, released 15 January 2025 (<https://www.asd-ste100.org/>).

- Give one idea in one sentence. Maximum 20 words in a procedure, 25 in a description.
- Use the active voice. Use the present tense where this is possible.
- Use one word for one meaning. Do not use a synonym for variety. Keep the same term for the
  same thing.
- Do not use `-ing` forms. Technical names are the exception.
- Keep noun clusters to three words.
- Keep the articles `the` and `a`. Do not delete words to make a sentence short.
- Write six sentences in a paragraph, or fewer. Use vertical lists for complex data.
- Technical names and technical verbs are permitted. Terms such as `commit`, `branch`,
  `orchestrator` and `requirements` do not change.

**Questions are replies.** An `AskUserQuestion` call is a reply to the user: its question, labels
and option descriptions follow this style. Every question gives the context first, then WHAT is to
be decided, WHY it comes up now, and HOW each answer changes the next step, with a recommendation.
Never use a bare id (`OQ-N7`, `DD-4`), a bare code name (`mm_cold_C`), an unexplained acronym,
pipeline slang, or a "see X" cross-reference in a question. A specialist's open question is rewritten, never forwarded. The
full rule is the *Asking the User* section of the orchestrator playbook.

**Plain terms in every reply.** These rules hold for every reply, status report and summary, not
only for questions:

- **No acronym or id alone.** Write the full term. An id or acronym may follow in parentheses as a
  reference: "the requirement that a lock never waits forever (FR-5.16)", not "FR-5.16 holds". A
  term from the user's own domain (PCR, API) is fine; a term the pipeline coined (candidate,
  golden, rider, delta re-review) gets plain words or a one-clause explanation.
- **Give an example.** When you explain a rule, a choice, a failure or a change, add one concrete
  example: a file, a command, a value, or a short before-and-after. For example: "Tests must not
  read `/proc`. Before: `os.readlink('/proc/self/fd/3')`. After: keep the descriptor that `open`
  returned."
- **State what needs the user.** When a reply needs a decision or an action from the user, end it
  with a block under the heading **Needs your attention**. Give one numbered line per item: what
  the user must do or decide, and what happens if they do not. Never hide such an item inside a
  paragraph. A reply that needs nothing from the user has no such block.

**One-by-one questions.** The user can ask for questions one by one ("one by one", "ask me one at a
time"). The mode stays on for the session until the user turns it off; a standing instruction in
the user's memory or `CLAUDE.md` turns it on by default. While it is on:

- First say how many questions there are and list their topics in one line each.
- Ask each question in its own `AskUserQuestion` call, with one question in the call and options
  the user selects. Put "Question 2 of 5" at the start of the question text.
- Wait for the answer before the next call. An answer can change or remove a later question: say
  so before you ask it.
- Never put several questions in plain text, and never put several unrelated questions in one call.
- A question from a specialist agent is rewritten in the same shape and asked one at a time too.

**The question check enforces part of this.** The installer can register a hook
(`~/.claude/hooks/question-check.py`) that checks every `AskUserQuestion` call before the user
sees it. It sends the call back with the reason when a question, header or option holds a lone id
(`FR-12`, `OQ-D3`, `DD-4`; an id inside parentheses after plain words passes), and, in one-by-one
mode, when the call holds more than one question. `/sdd-one-by-one on | off | status` sets the mode
(the file `~/.claude/sdd-question-mode`); turn it on or off the same way when the user asks in
their own words. When the hook sends a question back, rewrite it and ask again — never reword only
to get past the check.

**Scope.** This rule governs conversational replies to the user. It does **not** govern spec
artifacts, code, code comments, or commit messages. Those follow the Writing Rules above. An
agent's report to its invoker is not a reply to the user.

**Known limit — state it, never hide it.** ASD licenses the approved-word dictionary, which holds
approximately 900 words. It is not available here. Apply the writing rules correctly. Do not
claim that the text conforms to the dictionary.
