"""Observed sessions as the core will answer them (activity contract: GET sessions, GET sessions/<id>, GET
sessions/<id>/events, POST sessions, POST sessions/<id>/stop), for the tests and for screenshots of the Activity
view. Not part of the package: the page never loads this; a test or a screenshot script hands its answers to the
page in place of the core.

Sessions: one running (Claude Code: a file written, curl with its connection, a loop of 200 short programs, a
detached ``setsid nohup sleep 300``, a failing test run, a refused ``git push``), the same work ended, one lost
(the tracer stopped), one partly observed (Codex, programs sampled, stopped by you)."""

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

    def program(self, seconds, pid, ppid, exe, argv, *, took=None, exit=0, cwd=None, detached=False):
        ended = None if took is None else iso(self.at(seconds + took))
        return self.add(seconds, "program", pid=pid, ppid=ppid, exe=exe, argv=argv, cwd=cwd or self.project,
                        exit=None if took is None else exit, ended=ended, detached=detached)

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
        sleep.update(ended=done)                       # the detached job: ended by the box at the session's end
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
    return sessions, events


class MockSessions:
    """The session routes of the core over the fixture. handle() answers like Core.handle: (status, body)."""

    def __init__(self, now: datetime | None = None, *, decisions: bool = True):
        self.sessions, self.events = build(now)
        self.decisions = decisions

    def find(self, sid):
        return next((s for s in self.sessions if s["id"] == sid), None)

    def recount(self, item):
        log = self.events[item["id"]]
        item["counts"] = {name: sum(e["source"] == source for e in log)
                          for name, source in (("programs", "program"), ("connections", "connection"), ("files", "file"))}

    def handle(self, method: str, path: str, query: dict | None = None, body: dict | None = None):
        query = query or {}
        parts = [p for p in path.split("/") if p][1:]          # drop "api"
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
