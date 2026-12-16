# Report: <goal>

Branch: `insource/<run-name>` (not merged, not pushed) · <start> → <end> · mode: attended | unattended
Result: <one line: what works now, what doesn't>

## Tasks
| id | title | owner | outcome | attempts | notes |
|---|---|---|---|---|---|
| T1 | ... | worker | pass (1st try) | 1 | |

## Numbers
- on_fail: <fix | return> · Tasks: <n> · worker first-try passes: <n> · passed after return rounds: <n> (rounds: <n>) · escalated (Opus fixed / split / blocked): <n> · done by Opus as owner: <n>
- Opus fixes: <id: what, one line each, or "none">
- Count only this run's task ids. An interrupted attempt (a `started` record followed by `reset`) doesn't count as an attempt.
- Restored acceptance tests (worker edited them): <n> · infra errors: <n>
- Wall time: <h:mm> · worker time (sum of `secs` in log.jsonl): <h:mm>

## Opus usage
<placeholder: the user pastes the orchestrator's `/usage` Session block(s) here: input, output, cache read, cache write, list-price estimate. The worker for comparison: <input> input, <cache read> cache read, <output> output, from log.jsonl.>

## Milestone checks
- M1: <pass/fail, how checked>

## Needs you
<Items from human.md, or "nothing".>

## Decisions taken
<Key entries from decisions.md, or "none beyond the plan".>

## Review and merge
    git log --oneline <base>..insource/<run-name>
    git diff <base>...insource/<run-name>
