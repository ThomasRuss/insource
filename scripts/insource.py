"""insource.py - dispatch script for the Insource plugin.

Runs one task on the local worker model (headless `claude -p` against a local Anthropic-API server), then runs the
acceptance tests itself: only that test run decides whether a task passed. Run from inside the target repo.

  insource.py task  --id T3 --spec .insource/tasks/T3/spec.md --test "<cmd>" [--on-fail fix|return]
                     [--retry [--diagnosis "<1-3 lines>"]] [--timeout S]
  insource.py reset --id T3              restore the working tree to T3's base commit
  insource.py backend start|stop|status
  insource.py qualify [--tasks a,b]      can the local model do the worker's job? (eval tasks with hidden tests)
  insource.py status                     progress from plan.md + log.jsonl
  insource.py init                       create the .insource/ skeleton

Exit codes: 0 pass, 1 tests fail, 2 blocked/timeout, 3 infra, 4 git state wrong, 5 config/usage error.
Config: config/insource.default.toml, merged with insource.toml in ~/.claude/insource/ (or the folder named by
INSOURCE_HOME). Standard library only.
"""
import argparse
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib
import urllib.error
import urllib.request
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_CONFIG = os.path.normpath(os.path.join(HERE, "..", "config", "insource.default.toml"))
EVAL = os.path.normpath(os.path.join(HERE, "..", "eval"))
ORCH = ".insource"


def user_dir():
    return os.environ.get("INSOURCE_HOME") or os.path.join(os.path.expanduser("~"), ".claude", "insource")
SKELETON = {".gitignore": "jobs/\nlog.jsonl\nhome/\n", "plan.md": "# Plan\n\n", "decisions.md": "# Decisions\n\n",
            "human.md": "# Needs the user\n\n"}
CONTRACT = ("Implement the task. Only touch files needed for it; don't edit the acceptance tests. Run the test command "
            "to check your work, exactly as given: no pipes or redirects (`| tail`, `2>&1`), other commands are denied. "
            "Don't commit. End with `## SUMMARY` (<= 10 lines) and a last line `DONE` or `BLOCKED: <reason>`.")
INFRA = re.compile(r"API Error|RAM (low|critical)|ECONNREFUSED|ECONNRESET|socket hang up|fetch failed|"
                   r"Connection error|overloaded|5\d\d\b|timed out", re.I)
EXIT = {"pass": 0, "fail": 1, "claimed-done-but-fail": 1, "blocked": 2, "timeout": 2, "infra": 3}


class Fail(Exception):
    def __init__(self, code, msg):
        super().__init__(msg)
        self.code = code


def say(msg):
    print(msg, file=sys.stderr, flush=True)


# ---------- config ----------

def merge(a, b):
    out = dict(a)
    for k, v in b.items():
        out[k] = merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def load_config():
    user = os.path.join(user_dir(), "insource.toml")
    paths = [DEFAULT_CONFIG] + ([user] if os.path.exists(user) else [])
    cfg = {}
    for p in paths:
        try:
            with open(p, "rb") as f:
                cfg = merge(cfg, tomllib.load(f))
        except (OSError, tomllib.TOMLDecodeError) as e:
            raise Fail(5, f"config {p}: {e}")
    return cfg


# ---------- processes ----------

def kill_tree(pid):
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)], capture_output=True)
    else:
        os.kill(pid, 9)


def run_logged(cmd, cwd, env, timeout, stem, stdin_path=None, shell=False, on_start=None, watchdog=None):
    """Run cmd with stdout/stderr going to <stem>.out/.err (files, not pipes: a surviving grandchild can't block us).
    Kills the whole process tree on timeout or Ctrl+C. on_start(pid) runs right after launch; watchdog(pid) every
    10 s while it runs. Returns (rc, out, err, secs, timed_out)."""
    t0 = time.time()
    with open(stem + ".out", "w+b") as fo, open(stem + ".err", "w+b") as fe, \
            open(stdin_path or os.devnull, "rb") as fi:
        p = subprocess.Popen(cmd, cwd=cwd, env=env, shell=shell, stdin=fi, stdout=fo, stderr=fe)
        timed_out = False
        try:
            if on_start:
                on_start(p.pid)
            while True:
                left = t0 + timeout - time.time()
                if left <= 0:
                    raise subprocess.TimeoutExpired(cmd, timeout)
                try:
                    p.wait(timeout=min(left, 10))
                    break
                except subprocess.TimeoutExpired:
                    if watchdog:
                        watchdog(p.pid)
        except subprocess.TimeoutExpired:
            kill_tree(p.pid)
            p.wait()
            timed_out = True
        except BaseException:
            kill_tree(p.pid)
            raise
        fo.seek(0)
        fe.seek(0)
        dec = lambda b: b.decode("utf-8", errors="replace")  # noqa: E731
        return p.returncode, dec(fo.read()), dec(fe.read()), time.time() - t0, timed_out


def clean_env():
    """The parent env minus everything Claude/Anthropic: the Opus session exports its own endpoint, tokens and ids."""
    return {k: v for k, v in os.environ.items() if not k.upper().startswith(("CLAUDE", "ANTHROPIC"))}


SHELLS = {"bash.exe", "sh.exe", "cmd.exe", "conhost.exe", "powershell.exe", "pwsh.exe"}


def stuck_killer(limit, killed):
    """Watchdog for a worker run: kill any command the worker started (a test run, a build) that has been running
    for more than `limit` s, so its Bash call returns. Claude Code's own Bash timeout doesn't always stop a
    command's child processes on Windows (a `node --test` that never exits held a worker for 9 minutes).
    The shells around the command are left alone; killing the command lets them return."""
    def check(root):
        ps = ("Get-CimInstance Win32_Process | ForEach-Object { '{0} {1} {2} {3}' -f $_.ProcessId, $_.ParentProcessId, "
              "[int]((Get-Date) - $_.CreationDate).TotalSeconds, $_.Name }")
        out = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True).stdout
        procs = {}
        for line in out.splitlines():
            f = line.split(None, 3)
            if len(f) == 4 and f[0].isdigit() and f[1].isdigit():
                procs[int(f[0])] = (int(f[1]), int(f[2]) if f[2].lstrip("-").isdigit() else 0, f[3].lower())
        tree, todo = set(), [root]
        while todo:
            parent = todo.pop()
            kids = [pid for pid, (ppid, _, _) in procs.items() if ppid == parent and pid not in tree]
            tree.update(kids)
            todo += kids
        for pid in sorted(tree):
            ppid, age, name = procs[pid]
            if age > limit and name not in SHELLS and procs.get(ppid, (0, 0, ""))[2] in SHELLS:
                kill_tree(pid)
                killed.append(f"{name} ({age} s)")
                say(f"killed a worker command stuck for {age} s: {name} (pid {pid})")
    return check


def worker_env(cfg, home):
    w, m = cfg["worker"], cfg["worker"]["model"]
    env = clean_env()
    env.update({str(k): str(v) for k, v in w["env"].items()})
    env.update({"ANTHROPIC_BASE_URL": cfg["backend"]["url"], "ANTHROPIC_AUTH_TOKEN": w["auth_token"],
                "ANTHROPIC_MODEL": m, "ANTHROPIC_DEFAULT_FABLE_MODEL": m, "ANTHROPIC_DEFAULT_OPUS_MODEL": m,
                "ANTHROPIC_DEFAULT_SONNET_MODEL": m, "ANTHROPIC_DEFAULT_HAIKU_MODEL": m,
                "CLAUDE_CODE_SUBAGENT_MODEL": m, "CLAUDE_CONFIG_DIR": home})
    return env


# ---------- git ----------

def git(root, *args):
    p = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if p.returncode:
        raise Fail(4, f"git {' '.join(args)}: {p.stderr.strip()}")
    return p.stdout.strip()


def repo_root():
    p = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True)
    if p.returncode:
        raise Fail(4, "not inside a git repository")
    return os.path.normpath(p.stdout.strip())


def check_branch(root, cfg):
    branch = git(root, "rev-parse", "--abbrev-ref", "HEAD")
    prefix = cfg["git"]["branch_prefix"]
    if not branch.startswith(prefix):
        raise Fail(4, f"on branch {branch!r}; Insource only works on a {prefix}* branch")


def untracked(root):
    return git(root, "ls-files", "--others", "--exclude-standard").splitlines()


def restore_base(root, base, keep):
    """Back to the base commit: tracked files reset, untracked files the task created removed (older ones kept)."""
    git(root, "reset", "-q", "--hard", base)
    for f in set(untracked(root)) - set(keep):
        os.remove(os.path.join(root, f))


def restore_tests(root, base):
    """If the base commit is the task's `tests:` commit, put back any of its files the worker changed or deleted."""
    if not git(root, "log", "-1", "--format=%s", base).lower().startswith("tests:"):
        return []
    files = git(root, "diff-tree", "--no-commit-id", "--name-only", "-r", "--root", "--diff-filter=d", base).splitlines()
    changed = git(root, "diff", "--name-only", base, "--", *files).splitlines() if files else []
    if changed:
        git(root, "checkout", base, "--", *changed)
    return changed


# ---------- state files ----------

def ensure_skeleton(root):
    d = os.path.join(root, ORCH)
    os.makedirs(os.path.join(d, "tasks"), exist_ok=True)
    created = []
    for name, text in SKELETON.items():
        path = os.path.join(d, name)
        if not os.path.exists(path):
            with open(path, "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
            created.append(name)
    return created


def read_log(root):
    path = os.path.join(root, ORCH, "log.jsonl")
    out = []
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            for line in f:
                try:
                    out.append(json.loads(line))
                except json.JSONDecodeError:
                    pass
    return out


def append_log(root, entry):
    with open(os.path.join(root, ORCH, "log.jsonl"), "a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def interrupted(entries):
    """Tasks whose last log record is a worker launch without a result: insource.py died mid-attempt."""
    last = {}
    for e in entries:
        last[e.get("task")] = e
    return [e for e in last.values() if e.get("event") == "started"]


def cmdline_of(pid):
    ps = f"(Get-CimInstance Win32_Process -Filter \"ProcessId={int(pid)}\").CommandLine"
    return subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True).stdout.strip()


def kill_worker(rec):
    """Tree-kill an orphaned worker, but only if that PID still runs our session (PIDs get reused)."""
    if rec.get("session_id") and rec["session_id"] in cmdline_of(rec["pid"]):
        kill_tree(rec["pid"])
        return True
    return False


# ---------- backend ----------

def backend_state(cfg):
    """'loaded' when ready; 'loading' etc. while starting (some servers report this); 'down' when nothing answers.
    A server that answers without a status (or without /v1/models at all) counts as ready."""
    try:
        with urllib.request.urlopen(cfg["backend"]["url"].rstrip("/") + "/v1/models", timeout=5) as r:
            data = json.load(r)
        return ((data.get("data") or [{}])[0].get("status") or {}).get("value") or "loaded"
    except urllib.error.HTTPError:
        return "loaded"
    except Exception:  # noqa: BLE001
        return "down"


def pid_file():
    return os.path.join(user_dir(), "backend.json")


def launch_backend(cfg):
    """Start [backend] start in its own console window and remember the window's pid, so stop kills only that."""
    start = cfg["backend"].get("start") or ""
    if not start:
        raise Fail(3, f"backend not answering at {cfg['backend']['url']}; start it yourself, or set [backend] start "
                      f"in {os.path.join(user_dir(), 'insource.toml')}")
    # break away from the caller's job object so the server outlives this script and the tool call
    for extra in (0x01000000, 0):  # CREATE_BREAKAWAY_FROM_JOB, then without
        try:
            p = subprocess.Popen(f'cmd.exe /c "{start}"', creationflags=subprocess.CREATE_NEW_CONSOLE | extra)
            break
        except OSError:
            if not extra:
                raise
    os.makedirs(user_dir(), exist_ok=True)
    with open(pid_file(), "w", encoding="utf-8") as f:
        json.dump({"pid": p.pid, "cmdline": cmdline_of(p.pid)}, f)


def ensure_backend(cfg, limit=None):
    state = backend_state(cfg)
    if state == "loaded":
        return
    if state == "down":
        say("backend is down; starting it in its own window ...")
        launch_backend(cfg)
    limit = min(cfg["backend"]["startup_timeout"], limit or cfg["backend"]["startup_timeout"])
    deadline = time.time() + limit
    while time.time() < deadline:
        time.sleep(1)
        state = backend_state(cfg)
        if state == "loaded":
            return
    raise Fail(3, f"backend not ready within {limit} s (state: {state})")


def stop_backend(cfg):
    """Kill the window Insource started, if that pid still runs the same command line (pids get reused).
    A server you started yourself is never touched."""
    try:
        with open(pid_file(), encoding="utf-8") as f:
            rec = json.load(f)
    except (OSError, json.JSONDecodeError):
        return []
    os.remove(pid_file())
    if not rec.get("cmdline") or cmdline_of(rec["pid"]) != rec["cmdline"]:
        return []
    kill_tree(rec["pid"])
    for _ in range(30):
        if backend_state(cfg) == "down":
            return [rec["pid"]]
        time.sleep(1)
    raise Fail(3, f"backend still answering after killing {rec['pid']}")


# ---------- task ----------

def last_status(text):
    lines = [l.strip().strip("*`").strip() for l in (text or "").splitlines() if l.strip()]
    last = lines[-1].upper() if lines else ""
    return "DONE" if last.startswith("DONE") else "BLOCKED" if last.startswith("BLOCKED") else "none"


def clip(s, n):
    """Keep the start and the end of s within n chars."""
    s = (s or "").strip()
    if len(s) <= n:
        return s
    half = max(n // 2 - 10, 0)
    return s[:half] + "\n[...cut...]\n" + s[-half:]


def parse_json(out):
    for text in (out, (out.strip().splitlines() or [""])[-1]):
        try:
            data = json.loads(text)
            return data if isinstance(data, dict) else None
        except (json.JSONDecodeError, TypeError):
            pass
    return None


def build_prompt(root, task_id, spec, test_cmd, suite=None):
    parts = []
    notes = os.path.join(root, ORCH, "notes.md")
    if os.path.exists(notes):
        with open(notes, encoding="utf-8") as f:
            parts.append("# Project notes\n\n" + f.read().strip())
    parts += [f"# Task {task_id}\n\n{spec.strip()}", f"# Acceptance test command\n\n    {test_cmd}"]
    if suite:
        parts.append(f"# Whole test suite\n\n    {suite}\n\nRun it before you finish, to check nothing else broke.")
    parts.append("# Rules\n\n" + CONTRACT)
    return "\n\n".join(parts) + "\n"


def retry_prompt(prev, test_cmd, diagnosis=None):
    if prev.get("outcome") == "timeout":
        why = "Your last attempt timed out before it finished. Continue the task."
    else:
        why = (f"The acceptance tests still fail after your last attempt. Output of `{test_cmd}`, run by the "
               f"orchestrator:\n\n```\n{prev.get('test_tail', '')}\n```\n\nFix the implementation, not the tests.")
    if diagnosis:
        why += f"\n\nThe orchestrator's diagnosis (what is wrong; how to fix it is up to you):\n{diagnosis.strip()}"
    return why + "\n\n" + CONTRACT + "\n"


def failed_tests(out):
    """Failing tests from the runner's summary (unittest or pytest); None if there is no summary to read, or if a test
    module didn't load (it counts as 1 error however many tests it holds, so a later count isn't comparable)."""
    if re.search(r"_FailedTest|errors? during collection", out):
        return None
    m = re.findall(r"^FAILED \(([^)]*)\)", out, re.M)
    if m:
        return sum(int(n) for n in re.findall(r"(?:failures|errors)=(\d+)", m[-1]))
    m = re.findall(r"^=+ (.*\b(?:passed|failed|errors?)\b.*) in [\d.]+s", out, re.M)
    if m:
        return sum(int(n) for n in re.findall(r"(\d+) (?:failed|errors?)\b", m[-1]))
    return 0 if re.search(r"^OK\b", out, re.M) else None


def next_step(on_fail, outcome, chain, rounds):
    """What follows a non-passing attempt. chain = this attempt's results since the last fresh attempt, oldest first."""
    if outcome in ("pass", "infra"):
        return None
    if on_fail == "fix":
        return "fix (on_fail=fix): Opus repairs it"
    used = len(chain) - 1
    if used >= rounds:
        return f"escalate (budget used: {used} return rounds)"
    if len(chain) > 1:
        prev, cur = chain[-2].get("failed_tests"), chain[-1].get("failed_tests")
        if prev is not None and cur is not None and cur >= prev:
            return f"escalate (no progress: {cur} failing, before {prev})"
    return f"return (round {used + 1}/{rounds})"


def job_settings(cfg, test_cmd, suite=None):
    return worker_settings(cfg, [r for c in dict.fromkeys(filter(None, (test_cmd, suite)))
                                 for r in (f"Bash({c})", f"Bash({c}:*)")])


def worker_settings(cfg, extra_allow):
    allow = ["Read", "Edit", "Write", "Glob", "Grep", "Bash(git status:*)", "Bash(git diff:*)", *extra_allow]
    deny = list(cfg["worker"]["deny"]) + [f"{tool}(**/{p})" for p in cfg["secrets"]["patterns"]
                                          for tool in ("Read", "Edit", "Write")]
    return {"permissions": {"allow": allow, "deny": deny},
            "claudeMdExcludes": ["**/CLAUDE.md", "**/CLAUDE.local.md"], "autoMemoryEnabled": False}


def compact(header, files, test_out, summary, limit):
    head = f"{header}\n## changed files\n{clip(files, limit // 5) or '(none)'}\n"
    room = max(limit - len(head) - 40, 0)
    body = f"## test output\n{clip(test_out, room // 2) or '(not run)'}\n## worker summary\n"
    return (head + body + clip(summary, max(limit - len(head) - len(body), 0)))[:limit]


def worker_exe(cfg):
    if not cfg["worker"]["model"]:
        raise Fail(5, f"set [worker] model in {os.path.join(user_dir(), 'insource.toml')} to the model name your server uses")
    exe = shutil.which(cfg["worker"]["claude"][0])
    if not exe:
        raise Fail(5, f"worker command not found: {cfg['worker']['claude'][0]}")
    return exe


def worker_cmd(cfg, exe, settings_path):
    """Headless, isolated Claude Code: no MCP servers, slash commands, setting files or permission prompts."""
    return [exe, *cfg["worker"]["claude"][1:], "-p", "--output-format", "json",
            "--strict-mcp-config", "--disable-slash-commands", "--setting-sources", "",
            "--tools", cfg["worker"]["tools"], "--permission-mode", "acceptEdits", "--permission-prompts", "none",
            "--settings", settings_path]


def cmd_task(a, cfg):
    root = repo_root()
    check_branch(root, cfg)
    spec_path = os.path.join(root, a.spec)
    if not os.path.isfile(spec_path):
        raise Fail(5, f"spec not found: {a.spec}")
    exe = worker_exe(cfg)
    ensure_skeleton(root)
    log = read_log(root)
    for rec in interrupted(log):
        raise Fail(4, f"attempt {rec.get('attempt')} of {rec.get('task')} was interrupted (worker pid {rec.get('pid')}); "
                      f"run `insource.py reset --id {rec.get('task')}` first")
    entries = [e for e in log if e.get("task") == a.id]
    attempt = max([e.get("attempt", 0) for e in entries], default=0) + 1
    head = git(root, "rev-parse", "HEAD")
    results = [e for e in entries if not e.get("event")]
    on_fail = a.on_fail or cfg["run"]["on_fail"]
    if on_fail not in ("fix", "return"):
        raise Fail(5, f"on_fail must be fix or return, not {on_fail!r}")
    if a.diagnosis and (not a.retry or len([l for l in a.diagnosis.splitlines() if l.strip()]) > 3):
        raise Fail(5, "--diagnosis needs --retry and at most 3 lines: what is wrong, not how to fix it")
    if a.retry:
        prev = results[-1] if results else {}
        if not prev.get("session_id"):
            raise Fail(4, f"--retry: no earlier attempt of {a.id} to resume")
        if not (prev.get("next") or "return").startswith("return"):
            raise Fail(5, f"--retry refused: attempt {prev.get('attempt')} says next: {prev['next']}")
        if prev.get("base") != head or entries[-1].get("event") == "reset":
            raise Fail(4, f"--retry: HEAD moved or the tree was reset since attempt {prev.get('attempt')}; "
                          "start a fresh attempt")
        session, keep = prev["session_id"], next(e for e in entries if e.get("base") == head).get("untracked", [])
        with open(spec_path, encoding="utf-8"):  # spec must still exist
            prompt = retry_prompt(prev, a.test, a.diagnosis)
    else:
        if git(root, "status", "--porcelain", "--untracked-files=no"):
            raise Fail(4, "uncommitted changes to tracked files; commit the acceptance tests (`tests: <task>`) first")
        session, keep = str(uuid.uuid4()), untracked(root)
        with open(spec_path, encoding="utf-8") as f:
            prompt = build_prompt(root, a.id, f.read(), a.test, a.suite)

    jobs = os.path.join(root, ORCH, "jobs")
    os.makedirs(jobs, exist_ok=True)
    stem = os.path.join(jobs, f"{a.id}-{attempt}")
    home = os.path.normpath(os.path.join(root, os.path.expanduser(cfg["worker"]["home"])))
    os.makedirs(home, exist_ok=True)
    with open(stem + ".prompt.md", "w", encoding="utf-8", newline="\n") as f:
        f.write(prompt)
    with open(stem + ".settings.json", "w", encoding="utf-8") as f:
        json.dump(job_settings(cfg, a.test, a.suite), f, indent=1)
    base_cmd = worker_cmd(cfg, exe, os.path.abspath(stem + ".settings.json"))
    # one worker budget covers waiting for the backend, both launches and the infra wait; tests get their own timeout
    budget_end = time.time() + (a.timeout or cfg["worker"]["timeout"])
    test_timeout = a.test_timeout or cfg["worker"]["test_timeout"]

    stuck = []

    def started(pid):
        append_log(root, {"event": "started", "ts": dt.datetime.now().isoformat(timespec="seconds"), "task": a.id,
                          "attempt": attempt, "pid": pid, "session_id": session, "base": head, "untracked": keep})

    infra_retries, data, out, err, secs, timed_out, infra = 0, None, "", "", 0.0, False, False
    while True:
        try:
            ensure_backend(cfg, max(budget_end - time.time(), 1))
        except Fail as e:
            if e.code != 3:
                raise
            infra, out, err = True, "", str(e)
        else:
            left = max(budget_end - time.time(), 1)
            say(f"[{a.id} attempt {attempt}] worker running (timeout {left:.0f} s) ...")
            cmd = base_cmd + (["--resume", session] if a.retry else ["--session-id", session])
            _, out, err, secs, timed_out = run_logged(cmd, root, worker_env(cfg, home), left, stem + ".worker",
                                                      stdin_path=stem + ".prompt.md", on_start=started,
                                                      watchdog=stuck_killer(cfg["worker"]["command_timeout"], stuck))
            data = parse_json(out)
            is_err = data is None or bool(data.get("is_error"))
            infra = not timed_out and is_err and bool(INFRA.search((data or {}).get("result") or out + err))
        if not infra or infra_retries:
            break
        if budget_end - time.time() - cfg["worker"]["infra_retry_wait"] < 30:
            say(f"[{a.id}] infra error and too little time left for a retry")
            break
        infra_retries += 1
        say(f"[{a.id}] infra error, retrying in {cfg['worker']['infra_retry_wait']} s: {clip(err or out, 200)!r}")
        time.sleep(cfg["worker"]["infra_retry_wait"])
        if not a.retry:  # fresh attempt: start over from the base commit with a new session
            restore_base(root, head, keep)
            session = str(uuid.uuid4())

    data = data or {}
    result = data.get("result") or ""
    status = last_status(result)
    restored, test_out = [], ""
    if timed_out:
        outcome = "timeout"
    elif infra:
        outcome = "infra"
    else:
        restored = restore_tests(root, head)
        trc, tout, terr, _, ttimed = run_logged(a.test, root, clean_env(), test_timeout, stem + ".test", shell=True)
        test_out = tout + terr + ("\n[test command timed out]" if ttimed else "")
        passed = trc == 0 and not ttimed
        outcome = "pass" if passed else {"DONE": "claimed-done-but-fail", "BLOCKED": "blocked"}.get(status, "fail")

    code = EXIT[outcome]
    failed = failed_tests(test_out) if test_out and "[test command timed out]" not in test_out else None
    files = git(root, "status", "--porcelain")
    usage = data.get("usage") or {}
    entry = {"ts": dt.datetime.now().isoformat(timespec="seconds"), "task": a.id, "attempt": attempt,
             "mode": "retry" if a.retry else "fresh", "outcome": outcome, "exit": code, "secs": round(secs, 1),
             "turns": data.get("num_turns"), "input_tokens": usage.get("input_tokens"),
             "cache_read_tokens": usage.get("cache_read_input_tokens"), "output_tokens": usage.get("output_tokens"),
             "session_id": data.get("session_id") or session, "base": head, "status_line": status,
             "restored": restored, "infra_retries": infra_retries, "files": files.splitlines(),
             "test_tail": clip(test_out, 3000), "untracked": keep, "failed_tests": failed, "on_fail": on_fail,
             "diagnosis": a.diagnosis, "stuck_killed": stuck}
    fresh = max([i for i, e in enumerate(results) if e.get("mode") == "fresh"], default=-1)
    chain = (results[fresh:] if a.retry and fresh >= 0 else []) + [entry]
    entry["next"] = next_step(on_fail, outcome, chain, cfg["run"]["return_rounds"])
    append_log(root, entry)

    header = (f"[{a.id} attempt {attempt}] {outcome} (exit {code}) | {secs:.0f} s | turns {entry['turns']} | "
              f"worker said {status} | session {entry['session_id']}")
    if restored:
        header += f" | worker changed acceptance tests, restored: {', '.join(restored)}"
    if infra_retries:
        header += f" | infra retries {infra_retries}"
    if stuck:
        header += f" | killed stuck worker commands: {', '.join(stuck)}"
    if failed is not None and outcome != "pass":
        header += f" | failing tests {failed}"
    if entry["next"]:
        header += f"\nnext: {entry['next']}"
    summary = result[result.find("## SUMMARY"):] if "## SUMMARY" in result else (result or clip(err or out, 1500))
    with open(stem + ".md", "w", encoding="utf-8", newline="\n") as f:
        f.write(f"{header}\n\n## changed files\n{files}\n\n## worker result\n{result or out}\n\n"
                f"## worker stderr\n{err}\n\n## test output\n{test_out}\n")
    shown = "\n".join([l for l in test_out.splitlines() if l.strip()][-3:]) if outcome == "pass" else test_out
    print(compact(header, files, shown, summary, cfg["output"]["max_chars"]))
    return code


def cmd_reset(a, cfg):
    root = repo_root()
    check_branch(root, cfg)
    entries = [e for e in read_log(root) if e.get("task") == a.id]
    if not entries:
        raise Fail(4, f"no attempts of {a.id} in the log")
    last, base = entries[-1], entries[-1]["base"]
    if git(root, "rev-parse", "HEAD") != base:
        raise Fail(4, f"HEAD is not {a.id}'s base commit {base[:10]} (already committed?); not resetting")
    killed = last.get("event") == "started" and kill_worker(last)
    keep = next(e for e in entries if e.get("base") == base).get("untracked", [])
    restore_base(root, base, keep)
    append_log(root, {"event": "reset", "ts": dt.datetime.now().isoformat(timespec="seconds"), "task": a.id,
                      "attempt": last.get("attempt"), "base": base})
    print(f"{a.id}: working tree reset to {base[:10]}" + (f"; killed orphaned worker {last['pid']}" if killed else ""))


def cmd_backend(a, cfg):
    if a.action == "start":
        ensure_backend(cfg)
    elif a.action == "stop":
        pids = stop_backend(cfg)
        print(f"backend stopped (killed {pids})" if pids else "nothing to stop (Insource didn't start a running backend)")
        return
    print(f"backend: {backend_state(cfg)} at {cfg['backend']['url']}")


QUALIFY_SUFFIX = ("\n\nWork only inside the current folder. Run your tests before you finish. End your reply with a final "
                  "line that is exactly DONE, or BLOCKED: <short reason> if you could not complete the task.")


def cmd_qualify(a, cfg):
    """Each eval task: a fresh copy of its start folder, one isolated worker run, then its hidden tests (the worker
    never sees them). Tasks whose toolchain is missing are skipped. Verdict: suitable if >= 80% of the run tasks pass."""
    with open(os.path.join(EVAL, "tasks.json"), encoding="utf-8") as f:
        tasks = json.load(f)
    ids = [t.strip() for t in a.tasks.split(",") if t.strip()] or list(tasks)
    unknown = [t for t in ids if t not in tasks]
    if unknown:
        raise Fail(5, f"unknown task(s) {unknown}; known: {list(tasks)}")
    exe = worker_exe(cfg)
    # not under ~/.claude: Claude Code refuses writes there as a sensitive location
    run_dir = os.path.join(tempfile.gettempdir(), "insource-qualify", dt.datetime.now().strftime("%Y%m%d-%H%M%S"))
    home = os.path.join(run_dir, "_home")
    os.makedirs(home, exist_ok=True)

    def note(msg):  # progress to stderr and to a log file that survives if this process is killed
        say(msg)
        with open(os.path.join(run_dir, "qualify.log"), "a", encoding="utf-8") as f:
            f.write(f"{dt.datetime.now():%H:%M:%S} {msg}\n")

    note(f"work folder: {run_dir}")
    rows = []
    for tid in ids:
        t = tasks[tid]
        tool = t["hidden"].split()[0]
        if not shutil.which(tool):
            rows.append((tid, f"skipped ({tool} not found)", 0, None))
            continue
        work, src = os.path.join(run_dir, tid), os.path.join(EVAL, "tasks", tid)
        settings = os.path.join(run_dir, tid + ".settings.json")
        with open(settings, "w", encoding="utf-8") as f:
            json.dump(worker_settings(cfg, t["allow"]), f, indent=1)
        with open(os.path.join(run_dir, tid + ".prompt.md"), "w", encoding="utf-8", newline="\n") as f:
            f.write(t["prompt"] + QUALIFY_SUFFIX)
        for attempt in (1, 2):  # one retry after an infra error
            shutil.rmtree(work, ignore_errors=True)
            shutil.copytree(os.path.join(src, "start"), work)
            for g in (["init", "-q"], ["add", "-A"], ["-c", "user.name=qualify", "-c", "user.email=qualify@local",
                                                      "commit", "-qm", "start"]):
                git(work, *g)
            try:
                ensure_backend(cfg)
            except Fail as e:
                rows.append((tid, "infra", 0, str(e)))
                note(f"[{tid}] infra: {e}")
                break
            note(f"[{tid}] worker running (attempt {attempt}) ...")
            stuck = []
            _, out, err, secs, timed_out = run_logged(worker_cmd(cfg, exe, settings), work, worker_env(cfg, home),
                                                      a.timeout, os.path.join(run_dir, tid + ".worker"),
                                                      stdin_path=os.path.join(run_dir, tid + ".prompt.md"),
                                                      watchdog=stuck_killer(cfg["worker"]["command_timeout"], stuck))
            if stuck:
                note(f"[{tid}] killed stuck worker commands: {', '.join(stuck)}")
            data = parse_json(out)
            infra = not timed_out and (data is None or bool(data.get("is_error"))) and \
                bool(INFRA.search((data or {}).get("result") or out + err))
            if infra and attempt == 1:
                note(f"[{tid}] infra error, retrying in {cfg['worker']['infra_retry_wait']} s")
                time.sleep(cfg["worker"]["infra_retry_wait"])
                continue
            shutil.copytree(os.path.join(src, "hidden"), work, dirs_exist_ok=True)
            hrc, hout, herr, _, htimed = run_logged(t["hidden"], work, clean_env(), 600,
                                                    os.path.join(run_dir, tid + ".hidden"), shell=True)
            status = last_status((data or {}).get("result"))
            outcome = ("timeout" if timed_out else "infra" if infra else "pass" if hrc == 0 and not htimed
                       else "FAIL (claimed DONE)" if status == "DONE" else "fail")
            rows.append((tid, outcome, secs, None))
            note(f"[{tid}] {outcome} in {secs:.0f} s")
            break
    ran = [r for r in rows if not r[1].startswith(("skipped", "infra"))]
    passed = sum(r[1] == "pass" for r in ran)
    print(f"{'task':<18}{'result':<30}{'s':>6}")
    for tid, outcome, secs, note in rows:
        print(f"{tid:<18}{outcome:<30}{secs:>6.0f}" + (f"  {note}" if note else ""))
    ok = bool(ran) and passed >= 0.8 * len(ran)
    print(f"\nhidden tests passed: {passed}/{len(ran)} (skipped or infra: {len(rows) - len(ran)})")
    if ran:
        print(f"verdict: {'suitable' if ok else 'NOT suitable'} as an Insource worker (needs >= 80% of the run tasks)")
    else:
        print("no verdict: no task ran (see the reasons above)")
    print(f"details: {run_dir}")
    return 0 if ok else 1 if ran else 3


def cmd_status(a, cfg):
    root = repo_root()
    plan = os.path.join(root, ORCH, "plan.md")
    if os.path.exists(plan):
        with open(plan, encoding="utf-8") as f:
            boxes = [l.strip() for l in f if re.match(r"\s*[-*] \[[ xX!]\]", l)]
        done = sum(1 for l in boxes if l[3] in "xX")
        blocked = sum(1 for l in boxes if l[3] == "!")
        nxt = next((l for l in boxes if l[3] == " "), "(none)")
        print(f"plan: {done}/{len(boxes)} tasks done, {blocked} blocked; next: {nxt}")
    else:
        print(f"plan: no {ORCH}/plan.md")
    log = read_log(root)
    for e in log[-5:]:
        if e.get("event"):
            print(f"  {e.get('ts')} {e.get('task')}#{e.get('attempt')} {e['event']}")
        else:
            print(f"  {e.get('ts')} {e.get('task')}#{e.get('attempt')} {e.get('outcome')} "
                  f"{e.get('secs')} s, {e.get('turns')} turns" + (f", on_fail {e['on_fail']}" if e.get("on_fail") else "")
                  + (f", next: {e['next']}" if e.get("next") else ""))
    for rec in interrupted(log):
        print(f"INTERRUPTED: {rec.get('task')} attempt {rec.get('attempt')}; run `insource.py reset --id {rec.get('task')}`")
    print(f"backend: {backend_state(cfg)}")


def cmd_init(a, cfg):
    root = repo_root()
    created = ensure_skeleton(root)
    print(f"{ORCH}/ ready in {root}" + (f" (created {', '.join(created)})" if created else " (nothing new)"))


class Parser(argparse.ArgumentParser):
    def error(self, message):
        self.print_usage(sys.stderr)
        print(f"insource: {message}", file=sys.stderr)
        sys.exit(5)


def main(argv=None):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    ap = Parser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="command", required=True, parser_class=Parser)
    t = sub.add_parser("task", help="run one task on the worker, then the acceptance tests")
    t.add_argument("--id", required=True)
    t.add_argument("--spec", required=True, help="spec file, relative to the repo root")
    t.add_argument("--test", required=True, help="acceptance test command (exit 0 = pass)")
    t.add_argument("--suite", help="whole-suite command the worker may also run (not a gate)")
    t.add_argument("--retry", action="store_true", help="resume the last attempt's worker session")
    t.add_argument("--diagnosis", help="with --retry: 1-3 lines on what is wrong (not how to fix it)")
    t.add_argument("--on-fail", choices=["fix", "return"], help="this run's failure handling (default from config)")
    t.add_argument("--timeout", type=int, help="worker seconds, infra retry included (default from config)")
    t.add_argument("--test-timeout", type=int, help="acceptance test seconds, e.g. for a first cargo build (default from config)")
    t.set_defaults(func=cmd_task)
    r = sub.add_parser("reset", help="restore the working tree to a task's base commit")
    r.add_argument("--id", required=True)
    r.set_defaults(func=cmd_reset)
    b = sub.add_parser("backend", help="start, stop or check the local model server")
    b.add_argument("action", choices=["start", "stop", "status"])
    b.set_defaults(func=cmd_backend)
    q = sub.add_parser("qualify", help="run the eval tasks on the worker; hidden tests decide")
    q.add_argument("--tasks", default="", help="comma list of task ids (default: all)")
    q.add_argument("--timeout", type=int, default=1200, help="worker seconds per task")
    q.set_defaults(func=cmd_qualify)
    sub.add_parser("status", help="progress and backend state").set_defaults(func=cmd_status)
    sub.add_parser("init", help="create the .insource/ skeleton").set_defaults(func=cmd_init)
    a = ap.parse_args(argv)
    try:
        return a.func(a, load_config()) or 0
    except Fail as e:
        print(f"insource: {e}", file=sys.stderr)
        return e.code
    except KeyError as e:
        print(f"insource: config key missing: {e}", file=sys.stderr)
        return 5


if __name__ == "__main__":
    sys.exit(main())
