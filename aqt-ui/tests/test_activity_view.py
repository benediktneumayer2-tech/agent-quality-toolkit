"""The Activity view of observed sessions (static/activity.js, the sessions part of static/state.js): the header never
claims more than AQT observed, "Not shown" is always there, a session's state and its rows read right, a loop of
short programs folds into one row that keeps every run, every word has German, and the page shell is served for
/activity and /activity/<id>. The fixture (activity_fixture.py) answers the session routes of the activity contract."""

import json
import re
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import pytest
from activity_fixture import MockSessions, build

STATIC = Path(__file__).resolve().parents[1] / "src" / "aqt_ui" / "static"
NOW = datetime(2026, 11, 29, 14, 30, tzinfo=timezone.utc)
FORBIDDEN = ("compliant", "validated", "certified", "tamper-proof", "tamperproof", "everything on the computer",
             "konform", "validiert", "zertifiziert", "manipulationssicher", "alles auf dem rechner")
node = pytest.mark.skipif(not shutil.which("node"), reason="node is not installed")


def run(module: str, script: str, value=None):
    source = (f'import * as m from {json.dumps((STATIC / module).as_uri())};\nconst input = {json.dumps(value)};\n'
              f'console.log(JSON.stringify({script}));')
    # The script goes in on stdin: a fixture inline would pass Windows' command-line length limit.
    done = subprocess.run(["node", "--input-type=module"], input=source, capture_output=True, text=True,
                          encoding="utf-8", timeout=30)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def act(script: str, value=None):
    return run("activity.js", script, value)


A1_LOGS = ("s-running-ab12", "s-ended-cd34", "s-lost-ef56", "s-partial-gh78")     # logs as A1 wrote them


def fixture():
    sessions, events = build(NOW)
    return {s["id"]: s for s in sessions}, events


# -- the fixture keeps the contract ----------------------------------------------------------------------------------
def test_the_fixture_has_the_sessions_the_view_must_show():
    sessions, events = fixture()
    sessions = {sid: sessions[sid] for sid in A1_LOGS}
    assert {s["state"] for s in sessions.values()} == {"running", "ended", "lost"}
    assert {s["observed"] for s in sessions.values()} == {"full", "partial"}
    for sid, item in sessions.items():
        log = events[sid]
        assert [e["seq"] for e in log] == list(range(1, len(log) + 1))
        assert item["counts"] == {name: sum(e["source"] == src for e in log)
                                  for name, src in (("programs", "program"), ("connections", "connection"), ("files", "file"))}
        for e in log:
            assert e["source"] in ("program", "connection", "file", "session") and e["t"]
    running = events["s-running-ab12"]
    assert sum(e["source"] == "program" and e["exe"] == "/bin/true" for e in running) == 200
    sleep = next(e for e in running if e.get("argv") == ["sleep", "300"])
    assert sleep["detached"] and sleep["ended"] is None
    ended_sleep = next(e for e in events["s-ended-cd34"] if e.get("argv") == ["sleep", "300"])
    assert ended_sleep["ended"] == sessions["s-ended-cd34"]["ended"]          # the box ended the detached job
    assert any(e["source"] == "connection" and e["host"] == "example.com" and e["port"] == 443 for e in running)
    assert sum(e["source"] == "file" and bool(e["diff"]) for e in running) == 2


def test_the_mock_pages_events_by_seq_and_source_like_the_contract():
    mock = MockSessions(NOW)
    status, body = mock.handle("GET", "/api/sessions/s-running-ab12/events", {"after": "0", "limit": "100"})
    assert status == 200 and len(body["events"]) == 100 and body["next"] == 100
    status, body = mock.handle("GET", "/api/sessions/s-running-ab12/events", {"after": "100", "limit": "1000"})
    assert body["next"] is None and body["events"][0]["seq"] == 101
    _, body = mock.handle("GET", "/api/sessions/s-running-ab12/events", {"source": "connection"})
    assert [e["host"] for e in body["events"]] == ["api.anthropic.com", "example.com", "github.com"]
    assert mock.handle("POST", "/api/sessions", {}, {"project": "/p", "harness": "vim"})[0] == 400
    mock.decisions = False
    assert mock.handle("POST", "/api/sessions/s-running-ab12/stop", {}, {})[0] == 403


# -- the header: honest wording ------------------------------------------------------------------------------------
@node
def test_full_only_when_the_core_says_full_and_every_source_is_complete():
    sessions, _ = fixture()
    full = act("m.observedWords(input)", sessions["s-running-ab12"])
    assert (full["level"], full["stamp"], full["title"]) == ("full", "Fully observed", "Observed by AQT, not reported by the agent.")
    assert [(x["id"], x["word"], x["count"]) for x in full["lamps"]] == [("programs", "all", 214), ("connections", "all", 3), ("files", "all", 2)]
    assert full["limits"] == [] and full["network"] and full["filesNote"]
    claims = [dict(sessions["s-running-ab12"], coverage={"programs": "all", "connections": "sampled", "files": "all"}),
              dict(sessions["s-running-ab12"], coverage={"programs": "all", "connections": "all"}),          # files unstated
              dict(sessions["s-running-ab12"], coverage={"programs": "every", "connections": "all", "files": "all"}),
              dict(sessions["s-running-ab12"], observed=None)]
    for session in claims:
        words = act("m.observedWords(input)", session)
        assert words["level"] == "partial" and words["title"] == "Partly observed by AQT, not reported by the agent."
    unstated = act("m.observedWords(input)", claims[1])
    assert [x["coverage"] for x in unstated["lamps"]] == ["all", "all", "off"] and unstated["limits"] == ["File changes were not recorded."]
    assert unstated["filesNote"] is None


@node
def test_partly_observed_names_what_each_incomplete_source_misses():
    sessions, _ = fixture()
    words = act("m.observedWords(input)", sessions["s-partial-gh78"])
    assert words["stamp"] == "Partly observed"
    assert [(x["id"], x["coverage"], x["tone"]) for x in words["lamps"]] == [("programs", "sampled", "warn"), ("connections", "all", "finished"), ("files", "all", "finished")]
    assert words["limits"] == ["Programs are sampled: very short ones can be missing."]


@node
def test_an_outside_socket_makes_the_session_partly_observed_and_a_check_that_did_not_run_says_so():
    full = {"observed": "full", "coverage": {"programs": "all", "connections": "all", "files": "all"}}
    late = {**full, "late_sockets": [{"path": "/home/you/shop/dev.sock", "since": "2026-11-29T14:20:00+01:00"}]}
    words = act("input.map(m.observedWords)", [full, late, {**full, "late_socket_check": "off"}])
    assert [w["level"] for w in words] == ["full", "partial", "full"]
    assert words[0]["lateSockets"] == [] and not words[0]["socketCheckOff"]
    assert words[1]["lateSockets"] == late["late_sockets"] and words[1]["stamp"] == "Partly observed"
    assert words[2]["socketCheckOff"]
    row = act("m.sessionEventWords(input)", {"what": "late-socket", "detail_code": "late_socket",
                                             "detail_args": {"path": "/home/you/shop/dev.sock"}})
    assert row == {"tone": "warn", "words": "A program outside the box opened a local socket",
                   "detail": "/home/you/shop/dev.sock", "translated": False}
    # runs-later rows whose content AQT does not keep (the harness folder, worktree Git data); project files keep a diff
    stored = act("input.map((e) => m.contentStored(e, {project: '/home/you/shop'}))", [
        {"place": "harness", "path": "settings.json", "content_stored": False},
        {"place": "worktree_git", "path": "hooks/pre-commit"},
        {"place": "project", "path": ".mcp.json", "diff": "{}\n"},
        {"place": "project", "path": ".env"}])
    assert stored == [False, False, True, False]


@node
def test_not_observed_is_the_agents_own_account_and_not_shown_is_always_there():
    words = act("[null, {observed: 'none'}, {observed: 'full', coverage: {programs: 'all', connections: 'all', files: 'all'}}].map(m.observedWords)")
    assert words[0]["level"] == words[1]["level"] == "none"
    assert words[1]["title"] == "Not observed. Started outside AQT. This is the agent's own account."
    assert words[1]["lamps"] == [] and words[1]["byAqt"] is None and words[1]["network"] is None
    for w in words:
        assert w["notShown"] == ("Not shown: what it read, what happens on other computers and services, "
                                 "the content of encrypted connections, what the files it changed do when you or your tools run them, "
                                 "during or after the session.")


@node
def test_the_words_never_claim_more_than_was_observed():
    words = act("Object.values(m.WORDS)")
    i18n = (STATIC / "i18n.js").read_text(encoding="utf-8")
    start = i18n.index("export const DE")
    german = dict(re.findall(r'"((?:[^"\\]|\\.)*)":\s*"((?:[^"\\]|\\.)*)"', i18n[start:i18n.index("\n};", start)]))
    shown = " ".join(words + [german.get(w, "") for w in words]).lower()
    app = (STATIC / "app.js").read_text(encoding="utf-8")
    section = app[app.index("// ---- Activity:"):app.index("// ---- Help:")].lower()
    for word in FORBIDDEN:
        assert word not in shown and word not in section, word


@node
def test_every_word_of_the_view_has_german():
    words = act("Object.values(m.WORDS)")
    i18n = (STATIC / "i18n.js").read_text(encoding="utf-8")
    start = i18n.index("export const DE")
    keys = set(re.findall(r'"((?:[^"\\]|\\.)*)":\s', i18n[start:i18n.index("\n};", start)]))
    assert not set(words) - keys, sorted(set(words) - keys)
    app = (STATIC / "app.js").read_text(encoding="utf-8")
    for name in ("LEVEL_WORDS", "SOURCE_NAME", "BACK_WORDS"):               # words passed to t() through tables
        table = app[app.index(f"const {name} = {{"):app.index("};", app.index(f"const {name} = {{"))]
        assert not set(re.findall(r':\s*"([^"]+)"', table)) - keys, name


# -- the state of the session -----------------------------------------------------------------------------------------
@node
def test_running_ended_and_lost_say_when_how_long_and_why():
    sessions, _ = fixture()
    now = NOW.timestamp() * 1000
    running = act(f"m.stateWords(input, {now})", sessions["s-running-ab12"])
    assert (running["state"], running["tone"], running["words"]) == ("running", "working", "Running since {time}")
    assert running["duration"] == (12 * 60 + 40) * 1000 and running["reason"] is None
    ended = act(f"m.stateWords(input, {now})", sessions["s-ended-cd34"])
    assert (ended["words"], ended["reason"]["words"], ended["duration"]) == ("Ended {time}", "The agent exited.", (27 * 60 + 12) * 1000)
    lost = act(f"m.stateWords(input, {now})", sessions["s-lost-ef56"])
    assert (lost["tone"], lost["words"], lost["note"]) == ("blocked", "Observation lost at {time}", "Nothing after this moment was observed.")
    assert lost["time"] == sessions["s-lost-ef56"]["ended"] and lost["reason"]["words"] == "AQT's tracer stopped."
    assert act("m.observedWords(input).until", sessions["s-lost-ef56"]) == sessions["s-lost-ef56"]["ended"]
    odd = act("m.stateWords({state: 'ended', end_reason: 'disk full'})")
    assert odd["reason"] == {"words": None, "raw": "disk full"}                # an unknown reason is shown as it came


@node
def test_durations_read_short():
    got = act("[450, 2440, 12400, 184000, 4330000, null].map(m.durationWords)")
    assert got == [["{n} ms", {"n": 450}], ["{n} s", {"n": 2.4}], ["{n} s", {"n": 12}], ["{m} min {s} s", {"m": 3, "s": 4}],
                   ["{h} h {m} min", {"h": 1, "m": 12}], None]


# -- the rows ------------------------------------------------------------------------------------------------------------
@node
def test_a_loop_of_200_programs_is_one_row_that_keeps_every_run():
    sessions, events = fixture()
    rows = act("m.groupRows(input)", events["s-running-ab12"])
    bursts = [r for r in rows if r["type"] == "burst"]
    assert len(bursts) == 1
    burst = bursts[0]
    assert burst["count"] == 200 and len(burst["events"]) == 200 and burst["same"] and burst["command"] == "true"
    assert burst["exe"] == "/bin/true" and burst["failed"] == 0 and burst["running"] == 0
    assert act("m.burstOutcome(input)", burst) == {"tone": "finished", "word": "all exit 0", "vars": {}}
    assert act("m.burstWords(input)", burst) == ["{n} runs of the same command", {"n": 200}]
    shown = sum(r["count"] if r["type"] == "burst" else 1 for r in rows)
    assert shown == len(events["s-running-ab12"])                                # nothing hidden: every event is in a row


@node
def test_short_runs_detached_jobs_and_other_parents_stay_single_rows():
    def program(seq, ppid=10, exe="/bin/true", argv=("true",), **more):
        return {"seq": seq, "source": "program", "pid": 100 + seq, "ppid": ppid, "exe": exe, "argv": list(argv), "exit": 0,
                "ended": "2026-11-29T14:00:01Z", "t": "2026-11-29T14:00:00Z", "detached": False, **more}
    three = [program(i) for i in range(1, 4)]
    assert [r["type"] for r in act("m.groupRows(input)", three)] == ["event"] * 3
    mixed = [program(i, argv=("echo", str(i)), exe="/bin/echo") for i in range(1, 6)] + [program(6, ppid=11, exe="/bin/echo")]
    rows = act("m.groupRows(input)", mixed)
    assert [r["type"] for r in rows] == ["burst", "event"] and not rows[0]["same"] and rows[0]["command"] == "echo"
    detached = [program(i, detached=True) for i in range(1, 6)]
    assert [r["type"] for r in act("m.groupRows(input)", detached)] == ["event"] * 5
    failing = [program(i, exit=1 if i == 2 else 0) for i in range(1, 6)]
    assert act("m.burstOutcome(m.groupRows(input)[0])", failing) == {"tone": "warn", "word": "{n} not exit 0", "vars": {"n": 1}}


@node
def test_a_program_says_how_it_ended():
    sessions, events = fixture()
    running = sessions["s-running-ab12"]
    by_argv = {tuple(e.get("argv") or ()): e for e in events["s-running-ab12"]}
    now = NOW.timestamp() * 1000
    out = act(f"input.map(([e, s]) => m.programOutcome(e, s, {now}))", [
        [by_argv[("curl", "-sS", "https://example.com", "-o", "/dev/null")], running],
        [by_argv[("python", "-m", "pytest", "-q")], running],
        [by_argv[("sleep", "300")], running],
        [by_argv[("claude",)], running],
        [next(e for e in events["s-ended-cd34"] if e.get("argv") == ["sleep", "300"]), sessions["s-ended-cd34"]],
        [next(e for e in events["s-lost-ef56"] if e.get("argv") == ["bash", "-c", "npm run build"]), sessions["s-lost-ef56"]],
        [{"exit": -9, "ended": "2026-11-29T14:00:01Z", "t": "2026-11-29T14:00:00Z"}, running],
    ])
    assert [(o["tone"], o["word"], o["vars"]) for o in out] == [
        ("finished", "exit {n}", {"n": 0}), ("warn", "exit {n}", {"n": 1}), ("working", "running", {}), ("working", "running", {}),
        ("finished", "ended", {}), ("later", "no end seen", {}), ("warn", "signal {n}", {"n": 9})]
    assert out[0]["duration"] == 488 and out[2]["note"] == "In the background." and out[4]["note"] == "In the background; ended with the session."


@node
def test_connections_files_and_session_events_read_at_a_glance():
    sessions, events = fixture()
    log = events["s-running-ab12"]
    refused = next(e for e in log if e["source"] == "connection" and e["result"] == "refused")
    assert act("m.connectionOutcome(input)", refused) == {"tone": "blocked", "word": "refused"}
    assert act("m.programOf(input[0], input[1])", [log, refused["pid"]]) == "ssh"
    files = [e for e in log if e["source"] == "file"]
    assert [act("m.fileOutcome(input)", f)["word"] for f in files] == ["added", "modified"]
    kinds = act("m.diffLines(input).map(x => x.kind)", files[1]["diff"])
    assert kinds[:3] == ["head", "head", "hunk"] and kinds.count("del") == 1 and kinds.count("add") == 2
    lost = act("m.sessionEventWords(input)", events["s-lost-ef56"][-1])
    assert lost["tone"] == "blocked" and lost["words"] == "Observation lost"
    assert act("m.commandText(input)", {"argv": ["ssh", "git@github.com", "git-receive-pack 'shop/api.git'"]}) == \
        "ssh git@github.com 'git-receive-pack '\\''shop/api.git'\\'''"


@node
def test_a_shells_children_sit_under_it():
    _, events = fixture()
    log = events["s-running-ab12"]
    depth = dict(act("[...m.depths(input)]", log))
    by_argv = {tuple(e.get("argv") or ()): e["seq"] for e in log if e["source"] == "program"}
    assert depth[by_argv[("claude",)]] == 0 and depth[by_argv[("bash", "-c", "git status --short")]] == 0
    assert depth[by_argv[("git", "status", "--short")]] == 1 and depth[by_argv[("sleep", "300")]] == 1
    assert depth[by_argv[("ssh", "git@github.com", "git-receive-pack 'shop/api.git'")]] == 2


@node
def test_pages_and_live_polls_merge_by_seq():
    merged = act("m.mergeEvents([{seq: 1}, {seq: 3}], [{seq: 3, x: 1}, {seq: 2}, {seq: 4}])")
    assert [e["seq"] for e in merged] == [1, 2, 3, 4] and merged[2] == {"seq": 3, "x": 1}
    assert act("m.lastSeq(input)", merged) == 4
    assert act("['s-running-ab12', 'a', '..', '.x', 'a/b', 'a%2Fb', ''].map(x => m.SESSION_ID.test(x))") == [True, True, False, False, False, False, False]


# -- the desk state: running sessions are rows under In progress --------------------------------------------------------
@node
def test_the_desk_lists_running_sessions_and_knows_when_the_core_cannot_observe():
    sessions, _ = fixture()
    view = {"status": {"state": "intact", "writer": {"running": True}}, "setup": {"needed": False}, "needs": []}
    d = run("state.js", "m.deskState(input)", {"overview": view, "sessions": list(sessions.values())})
    assert [s["id"] for s in d["sessions"]] == ["s-running-ab12"] and d["observe"] is True
    assert (d["kind"], d["readout"]) == ("quiet", "Quiet")                    # a session that runs needs nobody
    older = run("state.js", "m.deskState(input)", {"overview": view, "sessions": None})
    assert older["sessions"] == [] and older["observe"] is False
    assert run("state.js", "m.deskState(input)", {"overview": None, "sessions": []})["observe"] is True


# -- the page ----------------------------------------------------------------------------------------------------------------
def test_the_page_shell_is_served_for_activity_and_its_sessions(env, ui_factory):
    client = ui_factory()
    for page in ("/activity", "/activity/s-20261129-141502-ab12", "/activity/s.1_x"):
        status, raw, _ = client.get(page, key=False)
        assert status == 200 and b'<script type="module" src="/static/app.js">' in raw, page
    for page in ("/activity/", "/activity/.hidden", "/activity/a/b", "/activity/a%2Fb", "/activity/" + "x" * 101):
        assert client.get(page, key=False)[0] == 404, page
    status, body, _ = client.get("/static/activity.js", key=False)
    assert status == 200 and b"export const WORDS" in body and b"innerHTML" not in body


def test_the_view_puts_data_into_the_page_as_text_only():
    app = (STATIC / "app.js").read_text(encoding="utf-8")
    section = app[app.index("// ---- Activity:"):app.index("// ---- Help:")]
    assert "innerHTML" not in section and "insertAdjacentHTML" not in section
    assert not re.search(r"\.textContent = (?!vis\()", section)
    assert 'href="/static/activity.css"' in (STATIC / "index.html").read_text(encoding="utf-8")
    assert "activity.js" not in (STATIC / "index.html").read_text(encoding="utf-8")   # loaded by app.js as a module
    assert "activity_fixture" not in app and "MockSessions" not in app                 # the fixture never ships
