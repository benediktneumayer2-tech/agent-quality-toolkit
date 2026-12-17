"""A2 of the Activity view (static/activity.js and its part of app.js): the agent's account as a second lane that heads
the rows AQT saw for each step, observed rows outside the account kept and labelled, unmatched steps flagged, rows
folded (one process, AQT's hook runs, a host, a place) without losing any, files that run later pinned, the header of
what the box allowed from the core's grant rows, the corrected wording, the "Not observed" state with its Later item,
"Allow folder…" and "Observe every start" against the fixture's routes, and the same in WebKitGTK, the engine of the
Linux desktop app. The fixture (activity_fixture.py) is made up; no real session log is used."""

import json
import os
import re
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import pytest
from activity_fixture import ALLOWED, PROJECT, REFUSED, MockSessions, build, fake_data, needs
from test_activity_view import act, node

HERE = Path(__file__).resolve().parent
STATIC = HERE.parent / "src" / "aqt_ui" / "static"
NOW = datetime(2026, 11, 29, 14, 30, tzinfo=timezone.utc)
LANES, OUTSIDE = "s-lanes-ij90", "s-outside-mn34"


def fixture():
    sessions, events = build(NOW)
    return {s["id"]: s for s in sessions}, events


def lanes():
    sessions, events = fixture()
    return sessions[LANES], events[LANES]


def flat(units):
    """Every event of a list of units, nested ones too."""
    out = []
    for u in units:
        if u["type"] == "tool":
            if u["tool"]:
                out.append(u["tool"]["seq"])
            out += flat(u["caused"])
        elif u["type"] == "burst":
            out += [e["seq"] for e in u["events"]]
        elif u["type"] in ("hooks", "host", "place"):
            out += [e["seq"] for m in u["members"] for e in (m.get("chain") or [m["event"]])]
        else:
            out += [e["seq"] for e in (u.get("chain") or [u["event"]])]
    return out


def describe(u):
    e = u.get("event") or {}
    return " ".join((e.get("argv") or [])) or e.get("path") or e.get("host") or e.get("what") or ""


# -- the fixture keeps the A2 contract, with made-up data only ------------------------------------------------------
def test_the_fixture_has_the_a2_fields_and_nothing_private():
    sessions, events = fixture()
    s, log = sessions[LANES], events[LANES]
    assert [e["seq"] for e in log] == list(range(1, len(log) + 1))
    calls = {e["call_id"] for e in log if e["source"] == "tool"}
    assert all(e["tool_call"] in calls for e in log if e.get("tool_call"))
    assert {e["source"] for e in log} == {"session", "program", "connection", "file", "tool"}
    assert all(set(row) == {"mode", "code", "path", "by_user"} for row in s["grants"])
    assert {row["mode"] for row in s["grants"]} == {"write", "write_temp", "read", "network", "hidden"}
    for e in log:
        if e["source"] == "file":
            assert e["place"] in ("project", "worktree_git", "harness", "cache", "temp", "allowed")
            if e["place"] in ("worktree_git", "harness", "cache", "temp"):       # names and sizes only, as the core writes
                assert "diff" not in e and "content" not in e and e["content_stored"] is False
            if re.search(r"(^|/)\.env|\.pem$|\.key$|credentials", e["path"]):
                assert e.get("diff") is None
        if e["source"] == "program":
            assert "background" in e and "detached" not in e
    assert s["counts"]["tools"] == 14 and s["counts"]["unmatched"] == 1 and s["counts"]["runs_later"] == 2
    out = sessions[OUTSIDE]
    assert (out["observed"], out["origin"], out["grants"]) == ("none", "outside", None)
    assert {e["source"] for e in events[OUTSIDE]} == {"session", "tool"}
    text = json.dumps(fake_data(NOW))
    assert not re.search(r"[\w.+-]+@[A-Za-z][\w-]*\.[A-Za-z]{2,}", text.replace("git@github.com", ""))     # no e-mail address
    for path in re.findall(r'"(/[^"]*)"', text):
        if re.fullmatch(r"/[a-z]{1,8}", path):          # a Windows command switch (cmd /c, schtasks /create)
            continue
        assert path.startswith(("/home/you", "/tmp/", "/usr", "/etc", "/opt", "/run/aqt-activity", "/bin/", "/dev/null",
                                 "/Users/you/", "/private/var/folders/xy/")), path          # the last two: the macOS session


# -- the two lanes ----------------------------------------------------------------------------------------------------
@node
def test_each_step_heads_the_rows_aqt_saw_for_it():
    s, log = lanes()
    got = act("m.laneRows(input[0], input[1])", [log, s])
    assert got["lane"] is True
    units = got["units"]
    tools = [u for u in units if u["type"] == "tool"]
    assert len(tools) == 14 and all(u["tool"]["source"] == "tool" for u in tools)
    git = next(u for u in tools if u["tool"]["summary"] == "git status --short")
    assert [describe(c) for c in git["caused"]] == ["git status --short"]                     # a Bash call heads its program
    assert [e["argv"][0] for e in git["caused"][0]["chain"]] == ["bash", "git"]            # bash became git: one process
    edit = next(u for u in tools if u["tool"]["tool"] == "Edit" and u["tool"]["summary"] == "src/app.py")
    assert [describe(c) for c in edit["caused"]] == ["src/app.py"]                           # an Edit heads its file row
    curl = next(u for u in tools if u["tool"]["summary"].startswith("curl"))
    assert [c["type"] for c in curl["caused"]] == ["event", "event"] and describe(curl["caused"][1]) == "example.com"
    # every event is in exactly one row: nothing is dropped by the lanes or the folding
    seqs = flat(units)
    assert sorted(seqs) == [e["seq"] for e in log]


@node
def test_rows_without_a_step_stay_visible_and_are_labelled():
    s, log = lanes()
    units = act("m.laneRows(input[0], input[1]).units", [log, s])
    top = [u for u in units if u["type"] != "tool"]
    unlinked = {describe(u) or u.get("host") or u.get("place") for u in top if u["unlinked"]}
    assert {"README.md", ".env.local", "api.anthropic.com", "harness", "temp", "statsig.anthropic.com"} <= unlinked
    assert any("files-server.js" in d for d in unlinked)                                      # the agent's own MCP server
    quiet = [u for u in top if not u["unlinked"]]
    assert {u["type"] for u in quiet} == {"event", "hooks"}
    assert {describe(u) for u in quiet if u["type"] == "event"} == {"started", "ended", "claude"}
    own = next(u for u in top if describe(u) == "claude")
    assert own["own"] is True
    # an A1 log has no account: nothing is labelled, and the lane is off
    sessions, events = fixture()
    a1 = act("m.laneRows(input[0], input[1])", [events["s-ended-cd34"], sessions["s-ended-cd34"]])
    assert a1["lane"] is False and not any(u.get("unlinked") for u in a1["units"])


@node
def test_a_step_without_the_effect_it_needs_is_flagged():
    s, log = lanes()
    units = act("m.laneRows(input[0], input[1]).units", [log, s])
    by = {u["tool"]["summary"]: u for u in units if u["type"] == "tool"}
    pytest_run = by["python -m pytest -q"]
    assert pytest_run["unmatched"] and pytest_run["caused"] == []
    words = act("input.map(([u, s]) => m.toolWords(u, s))", [[pytest_run, s], [by["src/app.py"], s],
                                                             [by["src/app.py"], {**s, "observed": "none"}]])
    assert words[0]["saw"] == {"tone": "warn", "words": ["AQT saw no program for this command."]}
    assert words[0]["result"] == {"word": "done", "tone": "ok"} and words[0]["name"] == "Bash"
    reading = next(u for u in units if u["type"] == "tool" and u["tool"]["tool"] == "Read")
    assert act("m.toolWords(input[0], input[1]).saw", [reading, s]) == {"tone": "quiet", "words": ["Reading leaves no row: AQT does not record what the agent reads."]}
    sampled = {**s, "observed": "partial", "coverage": {"programs": "sampled", "connections": "all", "files": "all"}}
    assert act("m.toolWords(input[0], input[1]).saw.words", [pytest_run, sampled])[1] == \
        "This source was only sampled in this session, so the row can be missing."
    # a session AQT did not observe never flags a step: there was nothing to compare with
    assert act("m.toolWords(input[0], input[1]).saw", [pytest_run, {**s, "observed": "none"}]) is None
    assert act("m.toolName(input)", "mcp__github__create_issue") == "github: create_issue"


@node
def test_a_change_no_single_step_explains_stays_apart():
    """Astra 5: the core names the steps that could have caused a change it did not tie to one (a failed edit, or
    several edits of the file). The change keeps its place, marked as not tied to one step, not as outside the agent's
    account; the step heads nothing and says that its file's change is shown apart."""
    s, log = lanes()
    edit = next(e for e in log if e["source"] == "tool" and e["tool"] == "Edit" and e["summary"] == "src/app.py")
    changed = next(e for e in log if e["source"] == "file" and e.get("tool_call") == edit["call_id"])
    log = [{**e, "result": "error"} if e is edit else {**e, "tool_call": None, "maybe_tool_calls": [edit["call_id"]]}
           if e is changed else e for e in log]
    units = act("m.laneRows(input[0], input[1]).units", [log, s])
    step = next(u for u in units if u["type"] == "tool" and u["call_id"] == edit["call_id"])
    apart = next(u for u in units if u["type"] == "event" and u["event"]["seq"] == changed["seq"])
    assert step["caused"] == [] and apart["unsure"] and not apart["unlinked"]
    assert sorted(flat(units)) == [e["seq"] for e in log]
    assert act("m.toolWords(input[0], input[1]).saw", [step, s]) == {"tone": "quiet", "words": [
        "AQT saw something this step may have caused. It is shown apart because it cannot be tied to this step alone."]}


@node
def test_a_shell_that_lookalike_steps_could_have_run_stays_open():
    """Nachprüfung 5.1: two steps whose commands look the same once masked both could have run a shell. The shell, its
    programs and its connections stay in place as not tied to one step (never as outside the agent's account), also
    when its connections fold into one host; both steps say that what they may have caused is shown apart."""
    s, log = lanes()
    bash = next(e for e in log if e["source"] == "tool" and e["summary"] == "npm install decimal.js@10.4.3")
    other = next(e for e in log if e["source"] == "tool" and e["tool"] == "Bash" and e is not bash)
    rows = [e for e in log if e.get("tool_call") == bash["call_id"]]
    both = [bash["call_id"], other["call_id"]]
    log = [{**e, "tool_call": None, "maybe_tool_calls": both} if e in rows else
           {**e, "tool_call": None} if e.get("tool_call") == other["call_id"] else e for e in log]
    units = act("m.laneRows(input[0], input[1]).units", [log, s])
    steps = [u for u in units if u["type"] == "tool" and u["call_id"] in both]
    assert [u["caused"] for u in steps] == [[], []] and all(u["apart"] for u in steps)
    seqs = {e["seq"] for e in rows}
    kept = [u for u in units if u["type"] != "tool" and set(flat([u])) & seqs]
    assert kept and all(u["unsure"] and not u["unlinked"] for u in kept), [(u["type"], u["unsure"]) for u in kept]
    assert any(u["type"] == "host" for u in kept)
    assert sorted(flat(units)) == sorted(e["seq"] for e in log)


@node
def test_a_change_noticed_late_under_its_step_says_it_is_presumed():
    """Nachprüfung 5.2: a change the core keeps under a single edit but noticed only well after it (tool_call_presumed)
    stays under the step, which says that this link is presumed. A change noticed right after says nothing extra."""
    s, log = lanes()
    edit = next(e for e in log if e["source"] == "tool" and e["tool"] == "Edit" and e["summary"] == "src/app.py")
    changed = next(e for e in log if e["source"] == "file" and e.get("tool_call") == edit["call_id"])
    late = [{**e, "tool_call_presumed": True} if e is changed else e for e in log]
    for events, note in ((log, None), (late, "Presumed: AQT noticed this change only some time after the step. It may also "
                                               "come from something else.")):
        units = act("m.laneRows(input[0], input[1]).units", [events, s])
        step = next(u for u in units if u["type"] == "tool" and u["call_id"] == edit["call_id"])
        assert [u["event"]["seq"] for u in step["caused"]] == [changed["seq"]]
        assert act("m.toolWords(input[0], input[1]).note", [step, s]) == note


# -- folding and pinning -------------------------------------------------------------------------------------------------
@node
def test_rows_fold_by_process_hook_runs_host_and_place():
    s, log = lanes()
    units = act("m.laneRows(input[0], input[1]).units", [log, s])
    hooks = [u for u in units if u["type"] == "hooks"]
    assert len(hooks) == 1 and hooks[0]["count"] == 10 and hooks[0]["programs"] == 30 and hooks[0]["failed"] == 0
    assert act("m.groupOutcome(input)", hooks[0]) == {"tone": "finished", "word": "all exit 0", "vars": {}}
    api = next(u for u in units if u.get("host") == "api.anthropic.com")
    assert api["count"] == 27 and api["refused"] == 0 and api["programs"] == ["claude"]
    assert api["bytes_out"] == sum(e["bytes_out"] for e in log if e.get("host") == "api.anthropic.com")
    single = next(u for u in units if u["type"] == "event" and u["event"].get("host") == "statsig.anthropic.com")
    assert single["unlinked"]                                                                    # one connection stays a row
    by = {u["tool"]["summary"]: u for u in units if u["type"] == "tool"}
    npm = by["npm install decimal.js@10.4.3"]["caused"]
    assert [u["type"] for u in npm] == ["event", "host", "place", "event"]
    assert npm[1]["count"] == 3 and npm[2]["place"] == "cache" and npm[2]["count"] == 6 and describe(npm[3]) == "package-lock.json"
    assert npm[1]["programs"] == ["node"]                       # the program the process ran when it connected, not bash
    setup = by["make setup"]["caused"]
    assert [describe(u) for u in setup] == ["make setup", "cp scripts/pre-commit .git/hooks/pre-commit", "hooks/pre-commit"]
    assert setup[2]["type"] == "event" and setup[2]["event"]["runs_later"]                 # what runs later never folds
    commit = by["git commit -am 'Round totals to cents'"]["caused"]
    assert commit[1]["type"] == "place" and commit[1]["place"] == "worktree_git" and commit[1]["count"] == 7
    loop = by["for i in $(seq 200); do /bin/true; done"]["caused"]
    assert [u["type"] for u in loop] == ["event", "event", "burst"] and loop[2]["count"] == 200
    # a background job is never part of a burst and says so
    server = by["setsid nohup python -m http.server 8000 > /dev/null 2>&1 &"]["caused"][1]["event"]
    assert act("m.programOutcome(input[0], input[1]).note", [server, s]) == "In the background; ended with the session."
    assert act("[{detached: true}, {detached: true, background: false}, {background: true}].map(m.isBackground)") == [True, False, True]


@node
def test_files_that_run_later_are_pinned_with_their_change():
    s, log = lanes()
    pins = act("m.pinnedFiles(input)", log)
    assert [p["path"] for p in pins] == [".claude/settings.json", "hooks/pre-commit"] and pins[0]["diff"]
    # Git data keeps its rule: names and sizes only. The pinned row says so instead of showing an empty change.
    assert "diff" not in pins[1] and act("input.map((e) => m.contentStored(e))", pins) == [True, False]
    assert act("input.map(m.runsLaterWhy)", pins + [{"path": ".mcp.json"}, {"path": ".git/config"}]) == [
        "{agent} follows this file in later sessions.", "Git runs this file at commits, pushes and similar steps.",
        "{agent} starts the programs listed in this file.", "Git follows this file in every command."]
    assert act("['.env', '.env.local', 'id.pem', 'tls.key', 'aws-credentials.json', 'notes.txt'].map(m.secretName)") == [True] * 5 + [False]


# -- the header: what the box allowed, and the corrected wording -----------------------------------------------------------
@node
def test_the_box_header_names_the_grants_and_keeps_paths_for_details():
    s, _ = lanes()
    lines = act("m.grantLines(input)", s)
    assert [x["id"] for x in lines] == ["write", "write_kept", "write_temp", "read", "network", "hidden"]
    by = {x["id"]: x for x in lines}
    assert [i["code"] for i in by["write"]["items"]] == ["project", "worktree_git", "harness_state", "allowed_folder"]
    assert by["write"]["items"][1]["vars"]["repo"] == "shop"
    assert by["write"]["items"][2]["paths"] == ["/home/you/.claude", "/home/you/.claude.json"]      # one name, two mounts
    read = by["read"]["items"]
    assert [i["code"] for i in read] == ["system", "harness_program", "aqt_parts", "dev_tools", "allowed_folder"]
    assert read[3]["tools"] == ["uv", "Node (nvm)", "Rust"] and len(read[0]["paths"]) == 3
    assert read[4]["byUser"] and read[4]["vars"]["folder"] == "price-lists"
    assert by["network"]["items"][0]["words"].startswith("web connections (HTTP, HTTPS) through AQT's recorder.")
    notes = act("m.grantNotes(input)", s)
    assert [n["code"] for n in notes] == ["git_author_passed", "local_sockets_inside", "no_ssh_or_git_login", "files_checked_every_n"]
    words = act("m.observedWords(input)", s)
    assert words["filesChecked"]["vars"] == {"n": 5}
    assert words["filesChecked"]["words"] == "Files are checked every {n} seconds; a file created and removed between two checks is not shown."
    assert "every connection that left the box" in words["what"]
    assert words["notShown"].endswith("what the files it changed do when you or your tools run them, during or after the session.")
    # a log before A2: the paths as they came
    sessions, _ = fixture()
    old = act("m.grantLines(input)", sessions["s-ended-cd34"])
    assert [x["id"] for x in old] == ["write", "read", "hidden"] and old[0]["items"][0] == {
        "code": None, "words": None, "vars": {}, "text": PROJECT, "paths": [], "raw": True}


@node
def test_a_session_aqt_did_not_observe_is_only_the_agents_account():
    sessions, events = fixture()
    out = sessions[OUTSIDE]
    words = act("m.observedWords(input)", out)
    assert (words["level"], words["stamp"], words["lamps"], words["byAqt"]) == ("none", "Not observed", [], None)
    assert words["title"] == "Not observed. Started outside AQT. This is the agent's own account."
    assert words["what"].startswith("AQT saw no programs, connections or file changes of this session.")
    assert act("m.observedWords(input).title", {**out, "origin": "aqt"}) == \
        "Not observed. Started by AQT without its box. This is the agent's own account."
    got = act("m.laneRows(input[0], input[1])", [events[OUTSIDE], out])
    assert [u["type"] for u in got["units"]] == ["event"] + ["tool"] * 6 + ["event"]
    assert not any(u.get("unlinked") for u in got["units"]) and all(u["caused"] == [] for u in got["units"] if u["type"] == "tool")
    assert act("m.sessionEventWords(input).detail", events[OUTSIDE][0]) == "Started outside AQT; known only from the agent's hook records."
    assert act("m.grantLines(input)", out) == []
    # the Overview's Later item opens the session
    item = needs(list(sessions.values()))
    assert [(i["key"], i["lane"], i["id"]) for i in item] == [("session_unobserved", "later", f"activity:{OUTSIDE}")]
    app = (STATIC / "app.js").read_text()
    assert 'item.key === "session_unobserved"' in app and "session_unobserved: \"Session not observed\"" in app
    assert "session_unobserved:" in (STATIC / "i18n.js").read_text()
    # Stop is offered only for what AQT started
    assert 'state.state === "running" && (observedLevel(s) !== "none" || startedByAqt(s)) ? stopPart(s)' in app


@node
def test_every_new_word_has_german_and_refusals_have_words():
    words = act("Object.values(m.WORDS)")
    i18n = (STATIC / "i18n.js").read_text(encoding="utf-8")
    start = i18n.index("export const DE")
    german = dict(re.findall(r'"((?:[^"\\]|\\.)*)":\s*"((?:[^"\\]|\\.)*)"', i18n[start:i18n.index("\n};", start)]))
    assert not set(words) - set(german), sorted(set(words) - set(german))
    app = (STATIC / "app.js").read_text(encoding="utf-8")
    section = app[app.index("// ---- Activity:"):app.index("// ---- Help:")]
    used = set(re.findall(r'\bt\(\s*"((?:[^"\\]|\\.)*)"', section))
    used |= {w for pair in re.findall(r'tn\([^,]+,\s*"((?:[^"\\]|\\.)*)",\s*"((?:[^"\\]|\\.)*)"', section) for w in pair}
    for table in ("MODE_WORDS",):
        body = section[section.index(f"const {table} = {{"):section.index("};", section.index(f"const {table} = {{"))]
        used |= set(re.findall(r':\s*"([^"]+)"', body))
    assert not used - set(german), sorted(used - set(german))
    codes = set(REFUSED.values()) | {"inside_project", "already_allowed", "not_found"}
    got = act("input.map(m.grantRefusalWords)", sorted(codes) + ["no_such_code", None])
    assert all(got[:-2]) and got[-2:] == [None, None]
    assert "SSH keys" in act("m.grantRefusalWords('ssh_keys')")


# -- the routes: Allow folder… and Observe every start ---------------------------------------------------------------------
def test_allow_folder_lists_adds_refuses_and_removes():
    mock = MockSessions(NOW)
    status, body = mock.handle("GET", "/api/projects/grants", {"project": PROJECT})
    assert status == 200 and body["grants"] == ALLOWED[PROJECT]
    for path, code in (("/home/you", "home_folder"), ("/home/you/.ssh", "ssh_keys"), ("/home/you/.config", "contains_secrets"),
                       (f"{PROJECT}/src", "inside_project"), ("/home/you/data/price-lists", "already_allowed")):
        status, body = mock.handle("POST", "/api/projects/grants", {}, {"project": PROJECT, "path": path, "mode": "read"})
        assert (status, body["reason_code"]) == (400, code), path
    assert mock.handle("POST", "/api/projects/grants", {}, {"project": PROJECT, "path": "/home/you/x", "mode": "all"})[0] == 400
    status, body = mock.handle("POST", "/api/projects/grants", {}, {"project": PROJECT, "path": "/home/you/data/invoices/", "mode": "write"})
    assert status == 200 and body["grant"] == {"path": "/home/you/data/invoices", "mode": "write"}
    status, body = mock.handle("POST", "/api/projects/grants/remove", {}, {"project": PROJECT, "path": "/home/you/data/invoices"})
    assert status == 200 and [g["path"] for g in body["grants"]] == [g["path"] for g in ALLOWED[PROJECT]]
    mock.decisions = False
    assert mock.handle("POST", "/api/projects/grants", {}, {"project": PROJECT, "path": "/home/you/y", "mode": "read"})[0] == 403


def test_observe_every_start_switches_and_says_what_it_changed():
    mock = MockSessions(NOW)
    assert mock.handle("GET", "/api/settings/observe-every-start")[1]["on"] is False
    status, body = mock.handle("POST", "/api/settings/observe-every-start", {}, {"on": True})
    assert status == 200 and body["on"] and body["changed"] and body["folder"]
    assert mock.handle("GET", "/api/settings/observe-every-start")[1]["harnesses"] == ["claude", "codex"]
    assert mock.handle("POST", "/api/settings/observe-every-start", {}, {"on": False})[1]["changed"] == []


def test_the_page_parts_put_data_in_as_text_only():
    app = (STATIC / "app.js").read_text(encoding="utf-8")
    section = app[app.index("// ---- Activity:"):app.index("// ---- Help:")]
    assert "innerHTML" not in section and "insertAdjacentHTML" not in section
    assert not re.search(r"\.textContent = (?!vis\()", section)
    assert 'APP.invoke("pick_folder")' in section                       # Allow folder… uses the app's folder dialog
    for icon_name in ("message-2", "pinned", "folder-plus", "link-off"):
        assert f'id="i-{icon_name}"' in (STATIC / "icons.svg").read_text()
    assert "activity_fake" not in app and "ACT_DATA" not in app            # the fake core never ships


# -- the same in WebKitGTK, the engine of the Linux desktop app (activity_webkit.py runs under the system Python) -----
def test_a2_screens_in_webkit(env):
    python = Path("/usr/bin/python3")
    if not all(shutil.which(tool) for tool in ("xvfb-run", "xauth", "dbus-run-session")) or not python.is_file():
        pytest.skip("WebKitGTK test needs system Python, Xvfb and D-Bus")
    probe = subprocess.run([str(python), "-c", "import gi; gi.require_version('WebKit2', '4.1')"], capture_output=True)
    if probe.returncode:
        pytest.skip("WebKitGTK introspection bindings are missing")
    data = env / "act-data.json"
    data.write_text(json.dumps(fake_data()), encoding="utf-8")
    runner = ["xvfb-run", "-a", "-s", "-screen 0 1024x768x24 -nolisten tcp", "dbus-run-session", "--"]
    result = subprocess.run([*runner, str(python), str(HERE / "activity_webkit.py"), str(data)],
                            env=dict(os.environ, GDK_BACKEND="x11", LC_ALL="C", WEBKIT_DISABLE_DMABUF_RENDERER="1", LIBGL_ALWAYS_SOFTWARE="1"),
                            capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stdout + result.stderr
