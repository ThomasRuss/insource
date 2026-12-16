---
name: insource
description: Opus plans, specs, tests and reviews; a local worker model implements; Opus-written acceptance tests decide. Only when the user types /insource.
argument-hint: "plan <goal | spec file> | run [--unattended] [--on-fail fix|return] | status | qualify | backend stop | <goal> [--unattended]"
disable-model-invocation: true
---

# Insource
Args: `$ARGUMENTS`. O = `python "${CLAUDE_PLUGIN_ROOT}/scripts/insource.py"`, run with Bash from the target repo root. Templates: `${CLAUDE_PLUGIN_ROOT}/templates/`.
You orchestrate; the worker (the local model the backend serves) implements; only your acceptance tests, run by O, decide. The worker's own DONE and its own tests never count.

## Subcommands
- `plan <goal | spec file>`: Plan below. Attended: show the plan and stop for approval.
- `run [--unattended] [--on-fail fix|return]`: Run below, from the first open task. Also resumes after a crash, limit or compaction. `--on-fail` sets this run's failure handling (default: config, `return`); pass it to every `O task` call.
- `status`: `O status`, show the output. `backend stop`: `O backend stop`.
- `qualify [--tasks a,b]`: `O qualify …` with Bash `run_in_background` (it can take over 10 minutes); when it finishes, show its table and verdict. It checks whether the local model can do the worker's job; it needs no git repo.
- anything else = a goal: Plan, show it (skip with `--unattended`), then Run.

## Plan
1. Read the repo enough to plan: README, layout, test command, conventions. From a clean tree, create branch `insource/<run-name>`. Never touch other branches, never push.
2. `O init` (creates what's missing, keeps existing files). Fill `.insource/notes.md` from `templates/notes.md` (worker context, under 30 lines).
3. Write `.insource/plan.md` from `templates/plan.md`: milestones → tasks with owner, acceptance criteria, test command, deps. Task ids continue after the highest existing one in `.insource/tasks/`.
4. Commit `.insource/` as `plan: <goal>`.

### Task size and owner
Worker: one clearly specified feature across a few files, fixing bugs from symptoms or failing tests, tests for existing code, repetitive edits. Opus: design and interface decisions, vague requirements, large cross-codebase refactors, subtle debugging without a reproducing test, sign-off on security code, and any task where spec + tests cost about as much as doing it.
Too small (under ~20 lines of code, or the spec would be longer than the code): merge it into a neighbouring task, as long as the merged task still fits the worker's scope (one feature, a few files). Otherwise do it yourself or split differently.

## Run
Start: read `plan.md`, `decisions.md` and `O status`. Switch to the run branch; the tree must be clean. `O backend start` in its own Bash call.
Per open task, in plan order, skipping tasks whose deps aren't `[x]`:
1. Owner Opus: implement, run the test command, commit `<id>: <summary>` with the box ticked `[x] … (Opus)`. Next task.
2. Write `.insource/tasks/<id>/spec.md` from `templates/spec.md` and the acceptance tests (Spec rules). Run the tests: they must fail because the feature is missing, not because the tests are broken.
3. Commit spec + tests as `tests: <id>`, nothing else.
4. `O task --id <id> --spec .insource/tasks/<id>/spec.md --test "<cmd>" --suite "<plan.md's whole-suite cmd>"` (pass `--suite` on `--retry` too; the worker may run it, but only `--test` decides). Foreground, Bash timeout 600000. The defaults (worker 480 s + tests 90 s) fit under 10 min. For a slow suite (a first `cargo build` etc.) pass `--test-timeout S` and lower `--timeout`, so the two together stay ≤ 570.
5. Act on the exit code:
   - `0` pass → Review. OK: commit `<id>: <summary>` with the box ticked. Small problem: fix it yourself, then commit with `fixed by Opus: <what>` in the body.
   - `1` fail / `2` blocked or timeout: follow O's `next:` line. If BLOCKED names a real spec gap, fix the spec instead: `O reset --id <id>`, commit the fix with `tests: <id> (v2)`, run a fresh attempt.
     - `next: return (round k/2)`: `O task … --retry --diagnosis "<1–3 lines>"`. It resumes the worker's session with the failing test output and your diagnosis: what is wrong (which behaviour, which input), never how to fix it.
     - `next: fix` (on_fail=fix) or `next: escalate` (budget used, or a round made no progress): fix it yourself on top of the worker's work, run the tests, commit with `fixed by Opus: <what>` in the body, and say so in chat. Unattended, you may instead `O reset --id <id>` and split it (new ids in plan.md) or mark it `[!] blocked: <reason>`. Log the choice in `decisions.md` as `escalated: <id> (<fix|split|blocked>)`.
     - Brake: the 3rd escalated task of a run (a task the worker didn't pass and you took over, in either mode) → stop and revisit the specs; attended: tell the user.
   - `3` infra: O already waited and retried once. `O reset --id <id>`, then a fresh attempt of the same task. 3 infra failures in a row → stop (attended: tell the user).
   - `4` git state / `5` usage or config: fix the cause (commit, branch, arguments). Never force or bypass.
6. After the last task of a milestone, run its integration check, including bad paths and bad input at the boundaries. If it fails, fix it (yourself or a new task). Unattended: failing twice → stop.
End: write `.insource/report-<run-name>.md` from `templates/report.md` (one file per run; `plan.md` and `decisions.md` stay shared). Numbers come from `log.jsonl`, counting only this run's task ids. You can't read `/usage` yourself: fill in the worker's totals and leave the Opus usage placeholder for the user; if you have the `get_usage` tool, add its 5-hour and weekly percentages (optional). Commit `report: <goal>`, run `O backend stop`, then tell the user which branch to review and merge. Nothing runs after the report: the milestone checks were the last verification.

### Spec rules
State the goal, the files, the exact interface with **example calls and data formats**, how other code uses it, edge cases and errors, and the exact test command (it must work in Git Bash and cmd.exe). The worker fills gaps with plausible but wrong guesses: write down every assumption. The acceptance tests are yours. They cover the examples, edge cases and error paths, and they check behaviour, not implementation details.
Boundaries (CLI arguments, file/DB/network I/O, user input): every failure there gets a defined result (e.g. one stderr line, exit 1) and a test, in your own tasks too. Not every internal function.

### Review
O's result shows the changed files, the test tail and the worker's summary. Then:
- Read the diff of the key files (`git diff`) and run the whole suite in the same Bash call.
- Check scope: no files outside the spec, no new dependencies.
- `restored: …` in the header means the worker edited your acceptance tests. Read that diff carefully.

## Unattended
Never ask the user. Log every non-obvious decision in `decisions.md` (date, decision, why). A task that needs the user (credentials, playtest, a design choice) goes in `human.md`; mark it `[!] needs user: …` and continue with tasks that don't depend on it.
Stop when: the Opus usage limit is hit (state is in files; `run` resumes), there are 3 infra failures in a row, 3 tasks were escalated, a milestone check fails twice, or no runnable tasks are left. Always finish with the report and `O backend stop`.

## Resume, or after compaction
Re-read `plan.md`, `decisions.md` and `O status` before doing anything. Keep the run's `on_fail` (shown per attempt in `O status`). If `O status` prints `INTERRUPTED: <id>`, O was killed mid-attempt. Run `O reset --id <id>` (it stops the orphaned worker), then start a fresh attempt. Otherwise look at the newest commit:
- `tests: <id>` at HEAD and a logged failure → follow its `next:` (step 5).
- `tests: <id>` at HEAD and the last logged attempt passed → Review, then commit (step 5, `0`).
- `tests: <id>` at HEAD and no attempt logged → start at step 4.
Not resuming now (e.g. stopped on a usage limit): `/insource backend stop`, so the backend doesn't hold the VRAM until the next run.
