"""Observed sessions as the core will answer them (activity contract: GET sessions, GET sessions/<id>, GET
sessions/<id>/events, POST sessions, POST sessions/<id>/stop), for the tests and for screenshots of the Activity
view. Not part of the package: the page never loads this; a test or a screenshot script hands its answers to the
page in place of the core.

Sessions: one running (Claude Code: a file written, curl with its connection, a loop of 200 short programs, a
detached ``setsid nohup sleep 300``, a failing test run, a refused ``git push``), the same work ended, one lost
(the tracer stopped), one partly observed (Codex, programs sampled, stopped by you). These four are logs as A1 wrote
them (grants as lists of paths, ``detached``, no agent's account).

S6 (s6 contract): one macOS session (a closed box, programs sampled with the watcher's longest gap between two looks,
exit codes only for the agent's own program, the system services the box allowed) and one Windows session (no box:
programs counted by the job, connections through the recorder and direct ones, files in the watched folders).

A2 (activity contract, "A2 additions"): one observed session with the agent's account (``tool`` rows heading the
rows they caused, an unmatched call, rows outside the account), exec chains, AQT's hook runs, 27 connections to the
model's host, files by place with two that run later, and grants as rows from the mount list; one session started
outside AQT (only the agent's account). Plus the routes "Allow folder…" (projects/grants) and "Observe every
start" (settings/observe-every-start), and the Later item for the session that was not observed.

All of it is made up: no real session log, host name of a person or private path is in here."""

from __future__ import annotations

import copy
from datetime import datetime, timedelta

PROJECT = "/home/you/code/shop-api"
DOCS = "/home/you/code/docs-site"
GRANTS = {"write": [PROJECT, "~/.claude"], "read": ["/usr", "/etc", "/opt", "~/.local/share/claude"],
          "hidden": ["~/.ssh", "keyrings", "browser profiles"]}
NOTES_DIFF = ("--- /dev/null\n+++ b/notes.txt\n@@ -0,0 +1,3 @@\n+Release notes\n+- fix rounding in totals\n"
              "+- new export button\n")
APP_DIFF = ("--- a/src/app.py\n+++ b/src/app.py\n@@ -12,7 +12,8 @@ def total(items):\n"
            "     subtotal = sum(item.price * item.qty for item in items)\n"
            "-    return round(subtotal * 1.19, 1)\n"
            "+    tax = subtotal * Decimal(\"0.19\")\n"
            "+    return (subtotal + tax).quantize(Decimal(\"0.01\"))\n"
            " \n"
            " \n"
            " def export(rows):\n")


def iso(moment: datetime) -> str:
    return moment.isoformat(timespec="milliseconds")


class Log:
    """The events of one session, numbered from 1."""

    def __init__(self, start: datetime, project: str):
        self.start, self.project, self.events = start, project, []

    def at(self, seconds: float) -> datetime:
        return self.start + timedelta(seconds=seconds)

    def add(self, seconds: float, source: str, **fields) -> dict:
        event = {"seq": len(self.events) + 1, "t": iso(self.at(seconds)), "source": source, **fields}
        self.events.append(event)
        return event

    def program(self, seconds, pid, ppid, exe, argv, *, took=None, exit=0, cwd=None, detached=False, **fields):
        ended = None if took is None else iso(self.at(seconds + took))
        if "background" not in fields:          # A1 logs: detached; A2 rows: background instead
            fields["detached"] = detached
        return self.add(seconds, "program", pid=pid, ppid=ppid, exe=exe, argv=argv, cwd=cwd or self.project,
                        exit=None if took is None else exit, ended=ended, **fields)

    def bash(self, seconds, pid, command, *, took, exit=0):
        return self.program(seconds, pid, 3999, "/usr/bin/bash", ["bash", "-c", command], took=took, exit=exit)


def claude_work(start: datetime, *, running: bool, end: datetime | None) -> Log:
    """What the agent did: the same work for the running and the ended session."""
    log = Log(start, PROJECT)
    log.add(0, "session", what="started", detail="Claude Code 2.1.332 in shop-api")
    harness = log.program(0.4, 3999, 3990, "/usr/local/bin/claude", ["claude"])
    log.add(3.1, "connection", host="api.anthropic.com", port=443, proto="tcp", result="allowed", pid=3999,
            bytes_out=18233, bytes_in=402118)
    log.bash(21.0, 4001, "git status --short", took=0.06)
    log.program(21.01, 4002, 4001, "/usr/bin/git", ["git", "status", "--short"], took=0.04)
    log.add(40.2, "file", path="notes.txt", root=PROJECT, change="added", diff=NOTES_DIFF, size=61)
    log.bash(55.0, 4010, "curl -sS https://example.com -o /dev/null", took=0.52)
    log.program(55.01, 4011, 4010, "/usr/bin/curl", ["curl", "-sS", "https://example.com", "-o", "/dev/null"], took=0.488)
    log.add(55.09, "connection", host="example.com", port=443, proto="tcp", result="allowed", pid=4011,
            bytes_out=517, bytes_in=2048)
    log.bash(80.0, 4020, "for i in $(seq 200); do /bin/true; done", took=1.95)
    log.program(80.01, 4021, 4020, "/usr/bin/seq", ["seq", "200"], took=0.002)
    for i in range(200):
        log.program(80.02 + i * 0.0095, 4022 + i, 4020, "/bin/true", ["true"], took=0.003 + (i % 7) * 0.001)
    log.bash(120.0, 4300, "setsid nohup sleep 300 > /dev/null 2>&1 &", took=0.01)
    sleep = log.program(120.004, 4301, 4300, "/usr/bin/sleep", ["sleep", "300"], detached=True)
    log.bash(160.0, 4310, "python -m pytest -q", took=3.3, exit=1)
    log.program(160.02, 4311, 4310, "/usr/bin/python3", ["python", "-m", "pytest", "-q"], took=3.21, exit=1)
    log.add(250.5, "file", path="src/app.py", root=PROJECT, change="modified", diff=APP_DIFF, size=2310)
    log.bash(300.0, 4320, "git push", took=0.41, exit=128)
    log.program(300.01, 4321, 4320, "/usr/bin/git", ["git", "push"], took=0.39, exit=128)
    log.program(300.05, 4322, 4321, "/usr/bin/ssh", ["ssh", "git@github.com", "git-receive-pack 'shop/api.git'"], took=0.3, exit=255)
    log.add(300.08, "connection", host="github.com", port=22, proto="tcp", result="refused", pid=4322, bytes_out=0, bytes_in=0)
    if not running:
        done = iso(end)
        harness.update(exit=0, ended=done)
        sleep.update(ended=done, ended_by="box")
        log.add((end - start).total_seconds(), "session", what="ended", detail="Claude Code exited")
    return log


def session(sid, log, *, harness="claude", version="2.1.332", state="running", observed="full", coverage=None,
            ended=None, end_reason=None, project=PROJECT) -> dict:
    count = {name: sum(e["source"] == source for e in log.events)
             for name, source in (("programs", "program"), ("connections", "connection"), ("files", "file"))}
    return {"id": sid, "project": project, "harness": harness, "harness_version": version, "started": iso(log.start),
            "ended": iso(ended) if ended else None, "state": state, "observed": observed,
            "coverage": coverage or {"programs": "all", "connections": "all", "files": "all"},
            "grants": {**copy.deepcopy(GRANTS), "write": [project, "~/.claude" if harness == "claude" else "~/.codex"]}, "counts": count, "log_hash": "sha256:" + "5f1c3a9e" * 8, "end_reason": end_reason}


def build(now: datetime | None = None) -> tuple[list[dict], dict[str, list[dict]]]:
    """The sessions (newest first) and the events of each, with times relative to now."""
    now = now or datetime.now().astimezone()
    sessions, events = [], {}

    def keep(item, log):
        sessions.append(item)
        events[item["id"]] = log.events

    start = now - timedelta(minutes=12, seconds=40)
    log = claude_work(start, running=True, end=None)
    keep(session("s-running-ab12", log), log)

    start = now - timedelta(hours=4, minutes=3)
    end = start + timedelta(minutes=27, seconds=12)
    log = claude_work(start, running=False, end=end)
    keep(session("s-ended-cd34", log, state="ended", ended=end, end_reason="harness exited"), log)

    start = now - timedelta(days=1, hours=2)
    lost = start + timedelta(minutes=6, seconds=8)
    log = Log(start, DOCS)
    log.add(0, "session", what="started", detail="Claude Code 2.1.332 in docs-site")
    log.program(0.3, 5100, 5090, "/usr/local/bin/claude", ["claude"])
    log.add(2.4, "connection", host="api.anthropic.com", port=443, proto="tcp", result="allowed", pid=5100, bytes_out=9120, bytes_in=88410)
    log.add(95.0, "file", path="docs/index.md", root=DOCS, change="modified",
            diff="--- a/docs/index.md\n+++ b/docs/index.md\n@@ -1,3 +1,3 @@\n-# Docs\n+# Shop documentation\n \n Start here.\n", size=812)
    log.program(300.0, 5130, 5100, "/usr/bin/bash", ["bash", "-c", "npm run build"])
    log.program(300.2, 5131, 5130, "/usr/bin/node", ["node", "/usr/lib/node_modules/npm/bin/npm-cli.js", "run", "build"])
    log.add(301.0, "connection", host="registry.npmjs.org", port=443, proto="tcp", result="allowed", pid=5131, bytes_out=1210, bytes_in=48022)
    log.add((lost - start).total_seconds(), "session", what="tracer-lost", detail="The tracer stopped (exit 137); the box ended with it.")
    keep(session("s-lost-ef56", log, state="lost", ended=lost, end_reason="tracer lost", project=DOCS), log)

    start = now - timedelta(days=2, hours=5)
    stop = start + timedelta(minutes=9, seconds=31)
    log = Log(start, PROJECT)
    log.add(0, "session", what="started", detail="Codex 0.98.0 in shop-api")
    log.program(0.2, 6100, 6090, "/usr/local/bin/codex", ["codex"], took=(stop - start).total_seconds() - 0.3, exit=0)
    log.add(1.9, "connection", host="api.openai.com", port=443, proto="tcp", result="allowed", pid=6100, bytes_out=22004, bytes_in=310455)
    log.program(30.0, 6110, 6100, "/usr/bin/rg", ["rg", "-n", "def total", "src"], took=0.03)
    log.program(64.0, 6120, 6100, "/usr/bin/python3", ["python", "-m", "pytest", "-q", "tests/test_total.py"], took=2.4)
    log.add(120.0, "file", path="README.md", root=PROJECT, change="modified",
            diff="--- a/README.md\n+++ b/README.md\n@@ -8,1 +8,2 @@\n Run the tests with pytest.\n+Totals are rounded to cents.\n", size=1406)
    log.add(200.0, "file", path="build/tmp.log", root=PROJECT, change="deleted", diff=None, size=0)
    log.add((stop - start).total_seconds(), "session", what="stopped", detail="Stopped by you in AQT")
    keep(session("s-partial-gh78", log, harness="codex", version="0.98.0", state="ended", observed="partial",
                 coverage={"programs": "sampled", "connections": "all", "files": "all"}, ended=stop,
                 end_reason="stopped by you"), log)

    for item, log in (lanes_session(now - timedelta(hours=1, minutes=10)), outside_session(now - timedelta(hours=2, minutes=30)),
                      mac_session(now - timedelta(hours=3, minutes=5)), windows_session(now - timedelta(hours=3, minutes=40))):
        keep(item, log)
    return sessions, events


# ---- A2 ------------------------------------------------------------------------------------------------------------
HOME = "/home/you"
REPO = "/home/you/code/shop"                      # shop-api is a worktree of this repository
ALLOWED = {PROJECT: [{"path": f"{HOME}/data/price-lists", "mode": "read"},
                     {"path": f"{HOME}/code/shared-fixtures", "mode": "write"}],
           DOCS: []}
# Allow folder…: what the core refuses, by path (the contract's list), and why
REFUSED = {HOME: "home_folder", f"{HOME}/.ssh": "ssh_keys", f"{HOME}/.gnupg": "gpg_keys",
           f"{HOME}/.local/share/keyrings": "keyring", f"{HOME}/.mozilla/firefox": "browser_profile",
           f"{HOME}/.config/google-chrome": "browser_profile", f"{HOME}/.aws": "login_folder", f"{HOME}/.kube": "login_folder",
           f"{HOME}/.docker": "login_folder", f"{HOME}/.config/gh": "login_folder", f"{HOME}/.npmrc": "login_folder",
           f"{HOME}/.netrc": "login_folder", f"{HOME}/.config": "contains_secrets", f"{HOME}/notes.txt": "not_a_folder"}
SETTINGS_DIFF = ("--- a/.claude/settings.json\n+++ b/.claude/settings.json\n@@ -2,5 +2,13 @@\n   \"permissions\": {\n"
                 "     \"deny\": [\"Read(./.env)\"]\n-  }\n+  },\n+  \"hooks\": {\n+    \"PostToolUse\": [{\"matcher\": \"Bash\",\n"
                 "+      \"hooks\": [{\"type\": \"command\", \"command\": \"scripts/format.sh\"}]}]\n+  }\n }\n")
LOCK_DIFF = ("--- a/package-lock.json\n+++ b/package-lock.json\n@@ -1204,6 +1204,11 @@\n     \"node_modules/decimal.js\": {\n"
             "-      \"version\": \"10.4.2\",\n+      \"version\": \"10.4.3\",\n")
README_DIFF = "--- a/README.md\n+++ b/README.md\n@@ -3,1 +3,2 @@\n Run the tests with pytest.\n+Totals are rounded to cents.\n"


def lanes_grants(project=PROJECT, harness="claude"):
    """Grants as the A2 core sends them: rows from the box's real mount list."""
    state = [f"{HOME}/.claude", f"{HOME}/.claude.json"] if harness == "claude" else [f"{HOME}/.codex"]
    rows = [{"mode": "write", "code": "project", "path": project, "by_user": False},
            {"mode": "write", "code": "worktree_git", "path": f"{REPO}/.git/worktrees/shop-api", "by_user": False},
            *({"mode": "write", "code": "harness_state", "path": p, "by_user": False} for p in state),
            {"mode": "write", "code": "aqt_cache", "path": f"{HOME}/.cache/aqt/box-cache", "by_user": False},
            {"mode": "write_temp", "code": "box_home_tmp", "path": "/tmp/aqt-box-ij90", "by_user": False},
            *({"mode": "read", "code": "system", "path": p, "by_user": False} for p in ("/usr", "/etc", "/opt")),
            {"mode": "read", "code": "harness_program", "path": f"{HOME}/.local/share/{harness}", "by_user": False},
            *({"mode": "read", "code": "aqt_parts", "path": p, "by_user": False}
              for p in ("/run/aqt-activity/packages", "/run/aqt-activity/dependencies")),
            *({"mode": "read", "code": "dev_tools", "path": p, "by_user": False}
              for p in (f"{HOME}/.local/share/uv", f"{HOME}/.nvm", f"{HOME}/.cargo/bin", f"{HOME}/.rustup")),
            *({"mode": g["mode"], "code": "allowed_folder", "path": g["path"], "by_user": True} for g in ALLOWED.get(project, [])),
            {"mode": "network", "code": "web_via_recorder", "path": "", "by_user": False},
            {"mode": "hidden", "code": "everything_else", "path": "", "by_user": False}]
    notes = ["git_author_passed", "local_sockets_inside", "no_ssh_or_git_login", {"code": "files_checked_every_n", "args": {"n": 5}}]
    return rows, notes


class Lanes(Log):
    """A log with the A2 fields: tool calls, the rows they caused, hook runs as exec chains, places."""

    def __init__(self, start, project):
        super().__init__(start, project)
        self.pid = 30
        self.calls = 0

    def tool(self, seconds, tool, summary, result="ok", **more):
        self.calls += 1
        call = f"toolu_{self.calls:02d}{'k3x9q'[self.calls % 5]}"
        self.add(seconds, "tool", tool=tool, call_id=call, summary=summary, result=result, **more)
        return call

    def chain(self, seconds, argvs, *, took, exit=0, ppid=8, **fields):
        """One process that runs several programs one after another (exec): the rows share its pid."""
        self.pid += 1
        pid = self.pid
        step = took / len(argvs)
        rows = []
        for i, argv in enumerate(argvs):
            last = i == len(argvs) - 1
            rows.append(self.add(seconds + i * step * 0.1, "program", pid=pid, ppid=ppid, exe=f"/usr/bin/{argv[0]}", argv=argv,
                                 cwd=self.project, exit=exit if last else None,
                                 ended=iso(self.at(seconds + took)) if last else None, background=False, **fields))
        return pid, rows

    def hook(self, seconds, event):
        self.chain(seconds, [["sh", "-c", f"aqt hook {event}"], ["aqt", "hook", event], ["python3", "-m", "aqt_cli", "hook", event]],
                   took=0.18, aqt_hook=True)

    def file(self, seconds, path, change, *, place, root=None, diff=None, size=0, **fields):
        if place in ("worktree_git", "harness", "cache", "temp"):      # the core keeps names and sizes only there
            return self.add(seconds, "file", path=path, root=root or self.project, change=change, place=place, size=size,
                            content_stored=False, **fields)
        return self.add(seconds, "file", path=path, root=root or self.project, change=change, place=place, diff=diff, size=size, **fields)


def lanes_session(start):
    """Claude Code in shop-api (a worktree of shop), observed, with the agent's account. Ended after 21 min."""
    log = Lanes(start, PROJECT)
    claude_dir, cache, tmp = f"{HOME}/.claude", f"{HOME}/.cache/aqt/box-cache", "/tmp/aqt-box-ij90"
    end = 21 * 60 + 4
    log.add(0, "session", what="started", detail="Claude Code 2.1.340 in shop-api")
    log.program(0.3, 8, 7, "/home/you/.local/share/claude/versions/2.1.340", ["claude"], took=end - 0.5, exit=0, background=False, harness=True)
    log.hook(0.9, "session-start")
    mcp = log.program(1.6, 12, 8, "/usr/bin/node", ["node", "/home/you/.local/share/claude/mcp/files-server.js"], background=False)
    api = [2.1, 14.0, 31.0, 47.5, 61.0, 82.0, 97.0, 112.0, 141.0, 152.0, 168.0, 201.0, 212.0, 223.0, 240.0, 288.0, 340.0,
           402.0, 455.0, 530.0, 611.0, 702.0, 815.0, 930.0, 1040.0, 1150.0, 1262.0]
    for i, at in enumerate(api):
        log.add(at, "connection", host="api.anthropic.com", port=443, proto="tcp", result="allowed", pid=8,
                bytes_out=12000 + i * 1650, bytes_in=48000 + i * 9100)
    log.add(3.0, "connection", host="statsig.anthropic.com", port=443, proto="tcp", result="allowed", pid=8, bytes_out=2210, bytes_in=530)
    for at, name, change, size in ((2.6, ".claude.json", "modified", 18342), (4.0, "projects/-home-you-code-shop-api/2f1c.jsonl", "added", 4210),
                                   (5.1, "todos/2f1c-agent.json", "added", 2), (150.0, "projects/-home-you-code-shop-api/2f1c.jsonl", "modified", 88211),
                                   (300.0, "shell-snapshots/snapshot-bash-2f1c.sh", "added", 11904), (900.0, "statsig/statsig.cached.evaluations", "modified", 6021),
                                   (1260.0, "projects/-home-you-code-shop-api/2f1c.jsonl", "modified", 402118)):
        log.file(at, name, change, place="harness", root=HOME if name == ".claude.json" else claude_dir, size=size)

    # 1 Bash: git status (bash execs git: one process)
    call = log.tool(12.0, "Bash", "git status --short")
    log.hook(12.05, "pre-tool-use")
    log.chain(12.2, [["bash", "-c", "git status --short"], ["git", "status", "--short"]], took=0.05, tool_call=call)
    log.hook(12.4, "post-tool-use")
    # 2 Write notes.txt
    call = log.tool(30.0, "Write", "notes.txt")
    log.hook(30.05, "pre-tool-use")
    log.file(30.4, "notes.txt", "added", place="project", diff=NOTES_DIFF, size=61, tool_call=call)
    log.hook(30.6, "post-tool-use")
    # 3 Bash: curl, with its connection
    call = log.tool(45.0, "Bash", "curl -sS https://example.com -o /dev/null")
    log.hook(45.05, "pre-tool-use")
    pid, _ = log.chain(45.2, [["bash", "-c", "curl -sS https://example.com -o /dev/null"], ["curl", "-sS", "https://example.com", "-o", "/dev/null"]],
                       took=0.49, tool_call=call)
    log.add(45.3, "connection", host="example.com", port=443, proto="tcp", result="allowed", pid=pid, bytes_out=517, bytes_in=2048, tool_call=call)
    log.hook(45.8, "post-tool-use")
    # 4 Bash: a loop of 200 short programs
    call = log.tool(60.0, "Bash", "for i in $(seq 200); do /bin/true; done")
    log.hook(60.05, "pre-tool-use")
    loop, _ = log.chain(60.2, [["bash", "-c", "for i in $(seq 200); do /bin/true; done"]], took=1.95, tool_call=call)
    log.program(60.21, 400, loop, "/usr/bin/seq", ["seq", "200"], took=0.002, background=False, tool_call=call)
    for i in range(200):
        log.program(60.22 + i * 0.0095, 401 + i, loop, "/bin/true", ["true"], took=0.003 + (i % 7) * 0.001, background=False, tool_call=call)
    log.hook(62.3, "post-tool-use")
    # 5 Edit src/app.py
    call = log.tool(95.0, "Edit", "src/app.py")
    log.file(95.3, "src/app.py", "modified", place="project", diff=APP_DIFF, size=2310, tool_call=call)
    # 6 Bash: npm install (registry connections, the download cache, the lock file)
    call = log.tool(110.0, "Bash", "npm install decimal.js@10.4.3")
    pid, _ = log.chain(110.2, [["bash", "-c", "npm install decimal.js@10.4.3"], ["node", "/usr/lib/node_modules/npm/bin/npm-cli.js", "install", "decimal.js@10.4.3"]],
                       took=4.1, tool_call=call)
    for i in range(3):
        log.add(110.6 + i * 0.4, "connection", host="registry.npmjs.org", port=443, proto="tcp", result="allowed", pid=pid,
                bytes_out=880 + i * 40, bytes_in=[31022, 140330, 9120][i], tool_call=call)
    for i, name in enumerate(("_cacache/index-v5/3a/91/7c2e", "_cacache/content-v2/sha512/9f/1d/ab02", "_cacache/index-v5/c4/02/11fe",
                              "_cacache/content-v2/sha512/0e/77/c5d1", "_logs/2026-11-29T14_02_11_201Z-debug-0.log", "_update-notifier-last-checked")):
        log.file(112.0 + i * 0.3, name, "added", place="cache", root=f"{cache}/npm", size=[812, 140330, 790, 31022, 4410, 0][i], tool_call=call)
    log.file(114.4, "package-lock.json", "modified", place="project", diff=LOCK_DIFF, size=48210, tool_call=call)
    # 7 Edit .claude/settings.json: a hook that runs later (pinned)
    call = log.tool(140.0, "Edit", ".claude/settings.json")
    log.file(140.3, ".claude/settings.json", "modified", place="project", diff=SETTINGS_DIFF, size=402, runs_later=True, tool_call=call)
    # 8 Bash: make setup copies a Git hook (pinned) and writes Git data
    call = log.tool(152.0, "Bash", "make setup")
    log.chain(152.2, [["bash", "-c", "make setup"], ["make", "setup"]], took=0.6, exit=0, tool_call=call)
    log.chain(152.4, [["sh", "-c", "cp scripts/pre-commit .git/hooks/pre-commit && chmod +x .git/hooks/pre-commit"],
                      ["cp", "scripts/pre-commit", ".git/hooks/pre-commit"]], took=0.02, ppid=log.pid, tool_call=call)
    log.file(152.6, "hooks/pre-commit", "added", place="worktree_git", root=f"{REPO}/.git", size=104,
             runs_later=True, tool_call=call)
    # 9 Bash: git commit (Git data folded)
    call = log.tool(168.0, "Bash", "git commit -am 'Round totals to cents'")
    log.chain(168.2, [["bash", "-c", "git commit -am 'Round totals to cents'"], ["git", "commit", "-am", "Round totals to cents"]], took=0.31, tool_call=call)
    for i, name in enumerate(("index", "logs/HEAD", "ORIG_HEAD", "COMMIT_EDITMSG")):
        log.file(168.4 + i * 0.05, name, "modified" if i < 2 else "added", place="worktree_git", root=f"{REPO}/.git/worktrees/shop-api",
                 size=[9120, 812, 41, 22][i], tool_call=call)
    for name in ("objects/4b/1e9c0d", "objects/a0/77f1e2", "objects/e3/5c90aa"):
        log.file(168.6, name, "added", place="worktree_git", root=f"{REPO}/.git", size=310, tool_call=call)
    # 10 Bash: the agent says it ran the tests; AQT saw no program for it (unmatched)
    log.tool(201.0, "Bash", "python -m pytest -q", unmatched=True)
    # 11 Read: no row expected
    log.tool(212.0, "Read", "src/app.py")
    # 12 WebFetch: the agent's own program fetched the page
    call = log.tool(223.0, "WebFetch", "https://docs.python.org/3/library/decimal.html")
    log.add(223.4, "connection", host="docs.python.org", port=443, proto="tcp", result="allowed", pid=8, bytes_out=1630, bytes_in=96018, tool_call=call)
    # 13 Bash: a job that outlives its shell (background), ended by the box
    call = log.tool(240.0, "Bash", "setsid nohup python -m http.server 8000 > /dev/null 2>&1 &")
    shell, _ = log.chain(240.2, [["bash", "-c", "setsid nohup python -m http.server 8000 > /dev/null 2>&1 &"]], took=0.01, tool_call=call)
    server = log.program(240.21, 520, shell, "/usr/bin/python3", ["python", "-m", "http.server", "8000"], background=True, tool_call=call)
    # rows outside the agent's account: an edit in the project during the session (maybe yours), temporary files
    log.file(600.0, "README.md", "modified", place="project", diff=README_DIFF, size=1406)
    log.file(610.0, ".env.local", "modified", place="project", diff=None, size=118)      # a secret's name: no content
    log.file(241.0, "pip-build-env-x1/setup.log", "added", place="temp", root=tmp, size=2104)
    log.file(1262.5, "pip-build-env-x1/setup.log", "deleted", place="temp", root=tmp, size=0)
    # a write in a folder you allowed
    call = log.tool(700.0, "Write", f"{HOME}/code/shared-fixtures/totals.json")
    log.file(700.2, "totals.json", "added", place="allowed", root=f"{HOME}/code/shared-fixtures", size=388, tool_call=call,
             diff="--- /dev/null\n+++ b/totals.json\n@@ -0,0 +1,3 @@\n+{\"items\": 3,\n+ \"total\": \"41.65\"}\n")
    log.hook(end - 0.4, "session-end")
    done = iso(log.at(end))
    mcp.update(ended=done, ended_by="box")
    server.update(ended=done, ended_by="box")
    log.add(end, "session", what="ended", detail_code="harness_exited")
    log.events.sort(key=lambda e: (e["t"], e["seq"]))
    for i, e in enumerate(log.events, 1):
        e["seq"] = i
    item = session("s-lanes-ij90", log, version="2.1.340", state="ended", ended=log.at(end), end_reason="harness_exited")
    item["grants"], item["notes"] = lanes_grants()
    item["origin"] = "aqt"
    count(item, log.events)
    return item, log


def outside_session(start):
    """Claude Code started in a plain terminal: AQT knows it only from its hook records (no AQT session id)."""
    log = Log(start, DOCS)
    log.add(0, "session", what="started", detail_code="outside_aqt")
    steps = (("Read", "docs/index.md", "ok"), ("Edit", "docs/index.md", "ok"), ("Bash", "npm run build", "ok"),
             ("WebSearch", "python decimal round half up", "ok"), ("Bash", "npm test", "error"),
             ("Bash", "git add -A && git commit -m 'Docs title'", "ok"))
    for i, (tool, summary, result) in enumerate(steps):
        log.add(20 + i * 41.5, "tool", tool=tool, call_id=f"toolu_out{i}", summary=summary, result=result)
    end = 6 * 60 + 12
    log.add(end, "session", what="ended", detail_code="harness_exited")
    item = session("s-outside-mn34", log, state="ended", observed="none", ended=log.at(end), end_reason="harness_exited", project=DOCS,
                   coverage={"programs": "off", "connections": "off", "files": "off"})
    item.update(grants=None, notes=[], origin="outside", log_hash=None)
    count(item, log.events)
    return item, log


def count(item, log):
    """counts with the A2 additions: tool calls, unmatched calls, files that run later."""
    item["counts"] = {name: sum(e["source"] == source for e in log)
                      for name, source in (("programs", "program"), ("connections", "connection"), ("files", "file"), ("tools", "tool"))}
    item["counts"]["unmatched"] = sum(bool(e.get("unmatched")) for e in log)
    item["counts"]["runs_later"] = len({(e["root"], e["path"]) for e in log if e["source"] == "file" and e.get("runs_later")})


def needs(sessions):
    """The Overview's Later item for each session that was not observed (A2: a session started outside AQT)."""
    out = []
    for s in sessions:
        if s.get("observed") == "none":
            agent = "Claude Code" if s["harness"] == "claude" else "Codex"
            name = s["project"].rstrip("/").split("/")[-1]
            out.append({"id": f"activity:{s['id']}", "key": "session_unobserved", "lane": "later", "state": "none", "severity": "low",
                        "title": f"{agent} in {name} was started outside AQT",
                        "detail": "Only the agent's own account exists. With Observe every start, AQT observes the next one.",
                        "args": {"agent": agent, "project_name": name, "session": s["id"]}, "since": s["started"]})
    return out


def fake_data(now: datetime | None = None, **more) -> dict:
    """Everything the page's fake core (activity_fake.js) answers from, as JSON."""
    sessions, events = build(now)
    return {"sessions": sessions, "events": events, "needs": needs(sessions), "projects": [PROJECT, DOCS],
            "allowed": copy.deepcopy(ALLOWED), "refused": REFUSED, "observe": {"on": False, "harnesses": ["claude", "codex"],
            "folder": f"{HOME}/.local/share/aqt/start", "changed": []}, **more}


class MockSessions:
    """The session routes of the core over the fixture. handle() answers like Core.handle: (status, body)."""

    def __init__(self, now: datetime | None = None, *, decisions: bool = True):
        self.sessions, self.events = build(now)
        self.decisions = decisions
        self.allowed = copy.deepcopy(ALLOWED)
        self.observe = {"on": False, "harnesses": ["claude", "codex"], "folder": f"{HOME}/.local/share/aqt/start", "changed": []}

    def grants(self, method, parts, query, body):
        """GET projects/grants?project=, POST projects/grants {project, path, mode}, POST projects/grants/remove."""
        body = body or {}
        project = query.get("project") if method == "GET" else body.get("project")
        if project not in self.allowed:
            return 404, {"ok": False, "reason_code": "not_a_project", "message": "not a connected project"}
        if method == "GET" and parts == ["projects", "grants"]:
            return 200, {"project": project, "grants": copy.deepcopy(self.allowed[project])}
        if method != "POST":
            return 404, {"ok": False, "message": "not found"}
        if not self.decisions:
            return 403, {"ok": False, "reason_code": "read_only", "message": "refused: this window is read-only"}
        path = str(body.get("path") or "").rstrip("/")
        known = [g for g in self.allowed[project] if g["path"] == path]
        if parts == ["projects", "grants", "remove"]:
            if not known:
                return 404, {"ok": False, "reason_code": "not_allowed", "message": "this folder is not allowed"}
            self.allowed[project].remove(known[0])
            return 200, {"ok": True, "grants": copy.deepcopy(self.allowed[project])}
        if body.get("mode") not in ("read", "write"):
            return 400, {"ok": False, "reason_code": "bad_mode", "message": "mode is read or write"}
        code = REFUSED.get(path) or ("inside_project" if path == project or path.startswith(project + "/") else None) \
            or ("already_allowed" if known else None) or ("not_found" if not path.startswith("/") else None)
        if code:
            return 400, {"ok": False, "reason_code": code, "reason_text": f"refused: {code.replace('_', ' ')}"}
        grant = {"path": path, "mode": body["mode"]}
        self.allowed[project].append(grant)
        return 200, {"ok": True, "grant": grant, "grants": copy.deepcopy(self.allowed[project])}

    def observe_every_start(self, method, body):
        if method == "POST":
            if not self.decisions:
                return 403, {"ok": False, "reason_code": "read_only", "message": "refused: this window is read-only"}
            on = bool((body or {}).get("on"))
            self.observe.update(on=on, changed=[f"{HOME}/.profile", f"{HOME}/.bashrc"] if on else [])
            return 200, {"ok": True, **{key: copy.deepcopy(self.observe[key]) for key in ("on", "folder", "changed")}}
        return 200, copy.deepcopy(self.observe)

    def find(self, sid):
        return next((s for s in self.sessions if s["id"] == sid), None)

    def recount(self, item):
        log = self.events[item["id"]]
        item["counts"] = {name: sum(e["source"] == source for e in log)
                          for name, source in (("programs", "program"), ("connections", "connection"), ("files", "file"))}

    def handle(self, method: str, path: str, query: dict | None = None, body: dict | None = None):
        query = query or {}
        parts = [p for p in path.split("/") if p][1:]          # drop "api"
        if parts[:2] == ["projects", "grants"]:
            return self.grants(method, parts, query, body)
        if parts == ["settings", "observe-every-start"]:
            return self.observe_every_start(method, body)
        if parts[:1] != ["sessions"]:
            return 404, {"ok": False, "message": "not found"}
        if method == "GET" and parts == ["sessions"]:
            return 200, {"sessions": sorted(copy.deepcopy(self.sessions), key=lambda s: s["started"], reverse=True)}
        if method == "POST" and parts == ["sessions"]:
            if not self.decisions:
                return 403, {"ok": False, "message": "refused: this window is read-only"}
            body = body or {}
            if body.get("harness") not in ("claude", "codex") or not body.get("project"):
                return 400, {"ok": False, "message": "project and harness (claude or codex) are needed"}
            return 200, {"id": self.start(body["project"], body["harness"])}
        item = self.find(parts[1]) if len(parts) > 1 else None
        if item is None:
            return 404, {"ok": False, "message": "no such session"}
        if method == "GET" and len(parts) == 2:
            return 200, copy.deepcopy(item)
        if method == "GET" and parts[2:] == ["events"]:
            after, limit = int(query.get("after") or 0), max(1, min(int(query.get("limit") or 500), 1000))
            source = query.get("source")
            rows = [e for e in self.events[item["id"]] if e["seq"] > after and (not source or e["source"] == source)]
            page = rows[:limit]
            return 200, {"events": copy.deepcopy(page), "next": page[-1]["seq"] if len(rows) > limit else None}
        if method == "POST" and parts[2:] == ["stop"]:
            if not self.decisions:
                return 403, {"ok": False, "message": "refused: this window is read-only"}
            if item["state"] == "running":
                self.stop(item)
            return 200, {"ok": True}
        return 404, {"ok": False, "message": "not found"}

    def start(self, project, harness):
        now = datetime.now().astimezone()
        sid = f"s-new-{len(self.sessions):04d}"
        log = Log(now, project)
        name = "Claude Code 2.1.332" if harness == "claude" else "Codex 0.98.0"
        log.add(0, "session", what="started", detail=f"{name} in {project.rstrip('/').split('/')[-1]}")
        log.program(0.3, 7000, 6990, f"/usr/local/bin/{harness}", [harness])
        item = session(sid, log, harness=harness, version=name.split()[-1], project=project)
        self.sessions.append(item)
        self.events[sid] = log.events
        return sid

    def stop(self, item):
        now = datetime.now().astimezone()
        log = self.events[item["id"]]
        for event in log:
            if event["source"] == "program" and event["ended"] is None:
                event["ended"] = iso(now)
                if not event["detached"]:
                    event["exit"] = -15
        log.append({"seq": len(log) + 1, "t": iso(now), "source": "session", "what": "stopped", "detail": "Stopped by you in AQT"})
        item.update(state="ended", ended=iso(now), end_reason="stopped by you")

    def tick(self, sid="s-running-ab12", n=1):
        """n more short programs in the running session, now (the live update)."""
        log = self.events[sid]
        now = datetime.now().astimezone()
        for i in range(n):
            pid = 4400 + len(log)
            log.append({"seq": len(log) + 1, "t": iso(now + timedelta(milliseconds=i * 5)), "source": "program", "pid": pid,
                        "ppid": 3999, "exe": "/usr/bin/ls", "argv": ["ls", "-la", "src"], "cwd": PROJECT, "exit": 0,
                        "ended": iso(now + timedelta(milliseconds=i * 5 + 4)), "detached": False})
        self.recount(self.find(sid))


# ---- S6: macOS and Windows -------------------------------------------------------------------------------------------
MAC_HOME = "/Users/you"
MAC_PROJECT = f"{MAC_HOME}/code/shop-api"
WIN_HOME = "C:\\Users\\you"
WIN_PROJECT = f"{WIN_HOME}\\code\\shop-api"
MAC_SERVICES = ["com.apple.trustd.agent", "com.apple.SystemConfiguration.configd", "com.apple.system.opendirectoryd.libinfo"]


def mac_session(start):
    """Claude Code on macOS in its Seatbelt box: connections and files complete, programs sampled by the watcher (a
    loop of 200 short programs shows 37), exit codes only for the agent's own program."""
    log = Log(start, MAC_PROJECT)
    end = 9 * 60 + 12
    log.add(0, "session", what="started", detail_code=None, detail_args={})
    log.program(0.3, 810, 800, f"{MAC_HOME}/.local/bin/claude", ["claude"], took=end - 0.5, exit=0, background=False, harness=True)
    log.add(2.0, "connection", host="api.anthropic.com", port=443, proto="tcp", result="allowed", pid=810, via="recorder",
            bytes_out=14200, bytes_in=210400)

    def sampled(seconds, pid, ppid, exe, argv, took, **more):
        row = log.program(seconds, pid, ppid, exe, argv, took=took, background=False, **more)
        row.update(exit=None, exit_known=False)
        return row
    sampled(20.0, 820, 810, "/bin/zsh", ["zsh", "-c", "git status --short"], 0.08)
    sampled(20.02, 821, 820, "/usr/bin/git", ["git", "status", "--short"], 0.05)
    sampled(41.0, 830, 810, "/bin/zsh", ["zsh", "-c", "curl -sS https://example.com -o /dev/null"], 0.6)
    sampled(41.02, 831, 830, "/usr/bin/curl", ["curl", "-sS", "https://example.com", "-o", "/dev/null"], 0.52)
    log.add(41.1, "connection", host="example.com", port=443, proto="tcp", result="allowed", pid=831, via="recorder", bytes_out=517, bytes_in=2048)
    log.add(52.0, "connection", host="github.com", port=22, proto="tcp", result="refused", pid=810, via="recorder", bytes_out=0, bytes_in=0)
    sampled(70.0, 840, 810, "/bin/zsh", ["zsh", "-c", "for i in $(seq 200); do /usr/bin/true; done"], 1.9)
    for i in range(37):
        sampled(70.05 + i * 0.05, 841 + i, 840, "/usr/bin/true", ["true"], 0.004)
    log.add(95.0, "file", path="notes.txt", root=MAC_PROJECT, change="added", place="project", diff=NOTES_DIFF, size=61)
    job = sampled(120.0, 900, 810, "/usr/bin/python3", ["python3", "-m", "http.server", "8000"], None)
    job.update(background=True)
    log.add(160.0, "file", path="src/app.py", root=MAC_PROJECT, change="modified", place="project", diff=APP_DIFF, size=2310)
    done = iso(log.at(end))
    job.update(ended=done, ended_by="box")
    log.add(end, "session", what="ended", detail_code="harness_exited")
    item = session("s-mac-kl56", log, version="2.1.340", state="ended", observed="partial", ended=log.at(end), end_reason="harness_exited",
                   coverage={"programs": "sampled", "connections": "all", "files": "all"}, project=MAC_PROJECT)
    # the watcher's looks (S6 addendum): how often it looked, the longest time between two looks; the sandbox self-test
    # told launcher and harness apart ("tree": it fell back to the process tree)
    item.update(platform="macos", contained=True, services=list(MAC_SERVICES), origin="aqt", notes=["local_sockets_inside"],
                programs_sample={"looks": 4380, "max_gap_s": 0.137}, membership="sandbox",
                grants=[{"mode": "write", "code": "project", "path": MAC_PROJECT, "by_user": False},
                        {"mode": "write", "code": "harness_state_mac", "path": f"{MAC_HOME}/.claude", "by_user": False},
                        {"mode": "write", "code": "aqt_cache", "path": f"{MAC_HOME}/Library/Caches/AQT/box-cache", "by_user": False},
                        {"mode": "write_temp", "code": "box_home_tmp", "path": "/private/var/folders/xy/T/aqt-box-kl56", "by_user": False},
                        {"mode": "read", "code": "system", "path": "/usr", "by_user": False},
                        {"mode": "read", "code": "harness_program", "path": f"{MAC_HOME}/.local/share/claude", "by_user": False},
                        {"mode": "network", "code": "web_via_recorder", "path": "", "by_user": False},
                        {"mode": "hidden", "code": "everything_else", "path": "", "by_user": False}])
    count(item, log.events)
    return item, log


def windows_session(start):
    """Claude Code on Windows, no box: every program of the job with its exit code (Windows counted the same number),
    connections through the recorder and a direct one from the connection table, file changes in the watched folders."""
    log = Log(start, WIN_PROJECT)
    end = 7 * 60 + 40
    exe = lambda name: f"C:\\Program Files\\Git\\usr\\bin\\{name}.exe"
    log.add(0, "session", what="started", detail_code=None, detail_args={})
    log.program(0.4, 5200, 5190, f"{WIN_HOME}\\.local\\bin\\claude.exe", ["claude"], took=end - 0.6, exit=0, background=False, harness=True)
    log.add(2.2, "connection", host="api.anthropic.com", port=443, proto="tcp", result="allowed", pid=5200, via="recorder", bytes_out=15110, bytes_in=233012)
    log.program(30.0, 5210, 5200, exe("bash"), ["bash", "-c", "git status --short"], took=0.21, background=False)
    log.program(30.05, 5214, 5210, "C:\\Program Files\\Git\\cmd\\git.exe", ["git", "status", "--short"], took=0.12, background=False)
    log.program(55.0, 5220, 5200, exe("bash"), ["bash", "-c", "curl -sS https://example.com -o /dev/null"], took=0.7, background=False)
    log.program(55.05, 5224, 5220, "C:\\Windows\\System32\\curl.exe", ["curl", "-sS", "https://example.com", "-o", "NUL"], took=0.6, background=False)
    log.add(55.1, "connection", host="example.com", port=443, proto="tcp", result="allowed", pid=5224, via="recorder", bytes_out=517, bytes_in=2048)
    log.program(80.0, 5230, 5200, "C:\\Windows\\System32\\cmd.exe", ["cmd", "/c", "python tools\\probe.py"], took=2.3, background=False)
    log.program(80.1, 5234, 5230, f"{WIN_HOME}\\AppData\\Local\\Programs\\Python\\Python312\\python.exe", ["python", "tools\\probe.py"], took=2.2, background=False)
    log.add(80.6, "connection", host="203.0.113.10", port=8443, proto="tcp", pid=5234, via="direct")
    log.program(120.0, 5240, 5200, exe("bash"), ["bash", "-c", "for i in $(seq 200); do cmd /c exit 0; done"], took=6.1, background=False)
    for i in range(200):
        log.program(120.05 + i * 0.03, 5300 + i * 4, 5240, "C:\\Windows\\System32\\cmd.exe", ["cmd", "/c", "exit", "0"], took=0.02, background=False)
    log.program(140.0, 6200, 5200, "C:\\Windows\\System32\\schtasks.exe", ["schtasks", "/create", "/tn", "shop-sync", "/tr", "sync.cmd", "/sc", "hourly"],
                took=0.3, background=False)
    log.add(160.0, "file", path="notes.txt", root=WIN_PROJECT, change="added", place="project", diff=NOTES_DIFF.replace("\n", "\r\n"), size=64)
    log.add(250.0, "file", path="src\\app.py", root=WIN_PROJECT, change="modified", place="project", diff=APP_DIFF, size=2310)
    log.add(end, "session", what="ended", detail_code="harness_exited")
    item = session("s-win-op78", log, version="2.1.340", state="ended", observed="partial", ended=log.at(end), end_reason="harness_exited",
                   coverage={"programs": "all", "connections": "limited", "files": "limited"}, project=WIN_PROJECT)
    item.update(platform="windows", contained=False, origin="aqt", grants=[], notes=[],
                watched=[{"path": WIN_PROJECT, "label": "project"}, {"path": f"{WIN_HOME}\\.claude", "label": "harness"},
                         {"path": f"{WIN_HOME}\\data\\price-lists", "label": "allowed"}])
    count(item, log.events)
    item["counts"]["process_total"] = item["counts"]["programs"]
    return item, log
