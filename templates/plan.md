# Plan: <goal in one line>

Branch: `insource/<run-name>` · created <YYYY-MM-DD> · mode: attended | unattended
Test command (whole suite): `<cmd>`

Task boxes: `[ ]` open · `[x]` done (add `(Opus)` if you did it yourself) · `[!]` blocked or needs the user (reason on the line).
Each task: id, title, owner (worker/Opus), acceptance criteria, its test command, deps.

## M1: <milestone>
Integration check: <command, or what Opus verifies after the milestone>

- [ ] T1: <title> · worker · test: `<cmd>` · deps: none
  - accept: <1-3 lines: observable behaviour, data formats, error paths>
- [ ] T2: <title> · Opus · test: `<cmd>` · deps: T1
  - accept: <...>

## M2: <milestone>
Integration check: <...>

- [ ] T3: ...
