"""The pages rendered by the real router in Node: Sessions and the Log at the first level, Projects, Settings and Help
behind More. A link to one record selects it whatever list it is in (inventory problems 5 and 6), every setting says
what it does, and a walk through the pages shows no command, path or config name outside Details, in English and German.
0.4: a fresh home (the quality process off) shows no item, page or word of it anywhere, and switching it on brings them
back; old links to its parts say that it is switched off, with the switch. The new switches and pads (test mode, change
checks, Remove AQT, Replace my key) follow the pad rule: their legends, the focus on a field and never on the key that
decides, Enter decides nothing, and no command outside Details."""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
STATIC = HERE.parent / "src" / "aqt_ui" / "static"
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(not NODE, reason="node is not installed")

TIME = "2026-10-01T09:00:00Z"
HASH = "sha256:" + "1" * 64
SIGNERS = [{"id": "human:demo", "name": "Demo Example", "role": "quality-manager"}]
COMMAND = re.compile(r"(^|\s)(aqt|aqt-[a-z]+|git|systemctl|pip|pipx|sudo|ssh-add)\s+(?!command\b|commands\b|repository\b)[a-z-]"
                     r"|~/|/home/|/usr/|\.toml\b|\.json\b|\bCLAUDE\.md\b|(^|\s)--[a-z]")
STATUS = {"state": "intact", "records": 40, "head_seq": 39, "writer": {"running": True, "spooled": 0}, "check": {"checked_at": TIME},
          "review_profile": {"name": "default", "params": {}, "differs_from_builtin": {}}, "last_review": None, "last_anchor": None,
          "path": "/home/demo/.local/state/aqt/trail/trail.jsonl", "log_id": "trail_demo", "test_mode": False}
OVERVIEW = {"status": STATUS, "needs": [], "setup": {"needed": False}, "alcoa": [], "refusals": [], "tools": [], "checked_at": TIME,
            "project_count": 1}
PROJECT = {"index": 0, "root": "/home/demo/code/shop", "git": True, "checks": [
    {"id": "project", "result": "ok", "explanation": "git repository /home/demo/code/shop"},
    {"id": "claude.hooks", "result": "ok", "explanation": "all hooks are set in .claude/settings.json"},
    {"id": "instructions", "result": "warn", "explanation": "CLAUDE.md has no AQT section", "can_apply": True},
    {"id": "ui.project", "result": "ok", "explanation": "aqt-ui shows this repository's changes (~/.config/aqt/ui.toml)"}]}
PLAN = {"plan_id": "s01", "path": "plans/s01.md", "decision": "NO-GO", "reasons": [{"code": "not_finished", "text": "The change was not finished yet"}],
        "approval": {"state": "signed", "record": "rec_plan", "sha256": HASH}, "receipts": [], "finish": None}
QUARANTINE_CASE = {"case_id": "W2", "state": "warned", "band": "warn", "domain": "example.invalid", "tool": "WebFetch", "ref": "https://example.invalid/x",
                   "content": None, "content_error": "not shown", "content_sha256": HASH, "content_verified": True, "can_release": False, "can_declare": False,
                   "evidence": [], "detectors": [], "thresholds": {"version": "t1", "calibrated": False}, "decisions": [], "refusals": [],
                   "journal_problems": [], "signers": SIGNERS, "opened": TIME, "opened_record": "rec_w2", "score_ppm": 500000, "reached_model": True,
                   "session": None, "unseen_pages": []}
HELD = {"case_id": "H1", "state": "held", "band": "hold", "domain": "example.invalid", "tool": "WebFetch", "score_ppm": 900000, "opened": TIME,
        "session": None, "refused": 0}
WARNED = {**HELD, "case_id": "W2", "state": "warned", "band": "warn", "score_ppm": 500000}


def quarantine(cases):
    return {"cases": cases, "counts": {"held": 1, "warned": 1}, "sources": [], "signers": SIGNERS, "outbox": 1, "journal_problem_count": 0}


CAPA = {"counts": {"candidates": 1, "open": 1}, "signers": SIGNERS, "effectiveness": [],
        "candidates": [{"candidate_id": "C1", "rule": "refused", "title": "Refused attempt", "severity": "minor", "time": TIME,
                        "source_type": "record", "source_ref": "rec_x", "session": None}],
        "deviations": [{"dev_id": "DEV-0001", "title": "Sample investigation", "state": "open", "severity": "minor", "overdue": True, "due": TIME}]}
DEVIATION = {"deviation": {"dev_id": "DEV-0001", "title": "Sample investigation", "state": "open", "severity": "minor", "category": "x",
                           "opened_at": TIME, "due": TIME}, "actions": [], "timeline": [], "signers": SIGNERS, "investigation": None, "version": "rec_d"}
RESPONSES = {
    "/api/trail/records?offset=0&limit=100": {"total": 1, "offset": 0, "limit": 100, "more": False, "types": ["trail.event"], "rows": [
        {"id": "rec_1", "time": TIME, "type": "trail.event", "action": "service.start", "actor": {"id": "service:aqt-trail"}, "chain": {"seq": 0},
         "observed": {"via": "socket"}, "subject": None, "attribution": None, "signed": False}]},
    "/api/quarantine?state=held": quarantine([HELD]),
    "/api/quarantine?state=all": quarantine([HELD, WARNED]),
    "/api/quarantine?state=warned": quarantine([WARNED]),
    "/api/quarantine/W2": QUARANTINE_CASE,
    "/api/capa": CAPA,
    "/api/capa/DEV-0001": DEVIATION,
    "/api/changes": {"installed": {"aqt-signoff": True, "aqt-change": True}, "signers": SIGNERS, "projects": [{"project": 0, "root": PROJECT["root"], "plans": [PLAN]}],
                     "actions": [{"id": "act_1", "status": "approved", "spec": {"description": "Rotate the key"}, "preparer": {"id": "agent:x"}, "action_sha256": HASH}]},
    "/api/changes/actions/act_1": {"id": "act_1", "status": "approved", "version": 1, "spec": {"description": "Rotate the key"}, "spec_ok": True,
                                   "preparer": {"id": "agent:x"}, "action_sha256": HASH, "approvals": [], "signers": SIGNERS, "updated_at": TIME},
    "/api/qualifications": {"installed": True, "qualifications": [], "thresholds": {"version": "t1", "calibrated": False, "sha256": HASH,
                                                                                     "path": "/usr/lib/aqt/thresholds.json"}},
    "/api/projects": {"projects": [PROJECT], "config": "/home/demo/.config/aqt/ui.toml", "can_disconnect": True},
    "/api/projects/grants?project=%2Fhome%2Fdemo%2Fcode%2Fshop": {"project": PROJECT["root"], "grants": []},
    "/api/signatures": {"path": "/home/demo/.config/aqt/signers.json", "signers": [{**SIGNERS[0], "active_key": "ed25519:abc", "keys": []}]},
    "/api/settings/timestamp": {"url": None},
    "/api/settings/observe-every-start": {"on": False, "folder": "/home/demo/.local/share/aqt/wrappers", "changed": []},
    "/api/sessions/s-1/check": {"id": "s-1", "state": "match"},
    # 0.4 routes of the reshape contract, mocked here until the core has them
    "/api/settings/quality-module": {"ok": True, "on": True, "record_id": "rec_qm"},
    "/api/settings/test-mode": {"ok": True, "changed": True, "record_id": "rec_tm"},
    "/api/projects/change-checks": {"ok": True, "record_id": "rec_cc"},
    "/api/projects/remove": {"ok": True, "record_id": "rec_rm", "unlisted": True},
    "/api/projects/disconnect": {"ok": True, "removed": [PROJECT["root"]]},
    "/api/signers/replace-key": {"ok": True, "record_id": "rec_key"},
    "/api/projects/preview?path=%2Fhome%2Fdemo%2Fcode%2Fnew": {"root": "/home/demo/code/new", "git": True, "connected": False,
                                                              "backup_dir": "/home/demo/.local/state/aqt/backups", "items": [
        {"id": item, "result": "warn", "can_apply": True} for item in ("ui.project", "claude.hooks", "claude.deny", "instructions",
                                                                       "change.settings", "git.hook")]},
}
SESSIONS = [{"id": "s-1", "project": PROJECT["root"], "harness": "claude", "started": TIME, "ended": TIME, "state": "ended", "observed": "full",
             "coverage": {"programs": "all", "connections": "all", "files": "all"}, "counts": {"programs": 3, "connections": 1, "files": 1}}]
SETUP = {"checks": [{"id": "service", "result": "warn", "explanation": "no user service ~/.config/systemd/user/aqt-trail.service",
                     "fix": "aqt setup --service", "can_apply": True}], "service": True, "command": {"on_path": "/home/demo/.local/bin/aqt"}}


@pytest.fixture(scope="module")
def app_module(tmp_path_factory):
    folder = tmp_path_factory.mktemp("page-render")
    (folder / "package.json").write_text('{"type":"module"}', encoding="utf-8")
    for source in STATIC.glob("*.js"):
        shutil.copyfile(source, folder / source.name)
    app = folder / "app.js"
    code = app.read_text(encoding="utf-8")
    assert code.rstrip().endswith("\nstart();")
    app.write_text(code.rstrip().removesuffix("start();") + "export { S, route, refresh };\n", encoding="utf-8")
    return app


def render(app_module, path, lang="en", **extra):
    request = {"path": path, "responses": RESPONSES, "overview": OVERVIEW, "setup": SETUP, "sessions": SESSIONS, "lang": lang, **extra}
    proc = subprocess.run([NODE, str(HERE / "render_page.mjs"), str(app_module)], input=json.dumps(request), text=True,
                          encoding="utf-8", capture_output=True, timeout=20)
    assert proc.returncode == 0, proc.stderr
    page = json.loads(proc.stdout)
    assert not page["error"], page["error"]
    return page


MODULE_ON = {"quality_module": True}


@pytest.mark.parametrize(("lang", "counts", "review"), [
    ("en", "Waiting 0 · Unreadable 2 · Refused 1", "Review saved lines"),
    ("de", "Wartend 0 · Unlesbar 2 · Abgewiesen 1", "Gesicherte Zeilen prüfen"),
])
def test_settings_shows_archived_spool_without_a_send_action(app_module, lang, counts, review):
    spool = {"spooled": 0, "waiting": 0, "unreadable": 2, "refused": 1, "refused_path": "/tmp/spool.refused.jsonl"}
    overview = {**OVERVIEW, "status": {**STATUS, "writer": {**STATUS["writer"], "spool": spool}}}
    page = render(app_module, "/settings", lang, overview=overview)
    assert counts in page["words"] and review in page["words"]
    assert "File them now" not in page["words"] and "Jetzt übernehmen" not in page["words"]


def test_recording_settings_lists_all_refusal_archives(app_module):
    paths = ["/tmp/shared/spool.refused.jsonl", "/tmp/egress/spool.refused.jsonl"]
    spool = {"spooled": 0, "waiting": 0, "unreadable": 1, "refused": 1, "refused_archives": [
        {"path": paths[0], "refused": 1, "unreadable": 0},
        {"path": paths[1], "refused": 0, "unreadable": 1},
    ]}
    overview = {**OVERVIEW, "status": {**STATUS, "writer": {**STATUS["writer"], "spool": spool}}}
    page = render(app_module, "/settings", overview=overview)
    assert "Waiting 0 · Unreadable 1 · Refused 1" in page["words"]
    assert all(path in page["text"] for path in paths)


def test_settings_shows_an_unknown_spool_count(app_module):
    spool = {"spooled": None, "waiting": None, "unreadable": None, "refused": None, "error": "could not read spool"}
    overview = {**OVERVIEW, "status": {**STATUS, "writer": {**STATUS["writer"], "spooled": None, "spool": spool}}}
    page = render(app_module, "/settings", "de", overview=overview)
    assert "Status des Zwischenspeichers unbekannt" in page["words"]
    assert "Wartend Unbekannt · Unlesbar Unbekannt · Abgewiesen Unbekannt" in page["words"]
    assert "Jetzt übernehmen" not in page["words"]


@pytest.mark.parametrize(("lang", "count", "note"), [
    ("en", "Held back 1", "Confirm which trail these records belong to before filing them."),
    ("de", "Zurückgehalten 1", "Vor der Übernahme prüfen, zu welchem Audit Trail diese Einträge gehören."),
])
@pytest.mark.parametrize(("desktop", "command"), [
    (False, "aqt-trail drain --adopt PATH"),
    (True, 'aqt trail drain --adopt "PATH"'),
])
def test_recording_settings_shows_held_spool_and_recovery(app_module, lang, count, note, desktop, command):
    path = f"/home/demo/.local/state/aqt/spool/spool.{HASH.removeprefix('sha256:')}.jsonl"
    spool = {"spooled": 0, "waiting": 0, "unreadable": 0, "refused": 0, "held_back": [{"path": path, "records": 1}]}
    overview = {**OVERVIEW, "status": {**STATUS, "writer": {**STATUS["writer"], "spool": spool}}}
    page = render(app_module, "/settings", lang, overview=overview, desktop=desktop, steps=[{"press": "recording"}])
    assert count in page["words"] and note in page["words"]
    assert path in page["text"]
    assert page["copied"] == [command]
    assert command in page["text"]
    assert "File them now" not in page["words"] and "Jetzt übernehmen" not in page["words"]


def test_setup_resumed_at_the_summary_checks_observation(app_module):
    responses = {**RESPONSES, "/api/setup/state": {"step": "tray", "resume": True},
                 "/api/setup/box": {"available": False, "reason_code": "strace_missing", "fix": "admin_prompt"},
                 "/api/settings/autostart": {"available": False}}
    page = render(app_module, "/welcome", platform="linux", projects=[PROJECT["root"]], responses=responses)
    assert "This computer cannot observe yet." in page["words"]
    assert "Observation" in page["words"] and "Observed" not in page["words"]
    assert "AQT watches from outside: programs, connections, file changes." not in page["words"]
    assert "/api/setup/box" in page["requested"]


NEW = "/home/demo/code/new"
BOX = {"linux": {"available": True, "reason_code": "available", "fix": "none"},
       "macos": {"available": True, "reason_code": "available", "fix": "none"},
       "windows": {"available": False, "reason_code": "unsupported", "fix": "unsupported"},
       "no box": {"available": False, "reason_code": "probe_failed", "fix": "unsupported"}}
NO_STEPS = "AQT's hooks for Claude Code's steps are missing in {project}, so it reports no steps there."
NO_PAGES = "AQT's page check for Claude Code is missing in {project}, so pages it fetches there are not checked."
UNCHECKED = "AQT has not checked its hooks for Claude Code in {project}."
ADD_HOOKS = "You can check and add them under More › Projects."
RESTART = "Already running Claude Code in this folder? Close it: a new start loads AQT's hooks."
STILL_REPORTS = "Its hooks still report each step. Such sessions show as “Not observed”."
HOOKS = {"aqt-trail": [("SessionStart", None), ("UserPromptSubmit", None), ("PreToolUse", "*"), ("PostToolUse", "*"), ("Stop", None),
                       ("SessionEnd", None)],
         "aqt-quarantine": [("UserPromptSubmit", None), ("PostToolUse", "WebFetch|WebSearch|mcp__.*")]}


def hooks_check(*tools, data=True):
    """The claude.hooks check of a folder where the hooks of these tools are missing (as aqt project status reports it)."""
    if not tools:
        return {"id": "claude.hooks", "result": "ok"}
    missing = [{"tool": tool, "event": event, "matcher": matcher, "command": f"{tool} hook claude-code"}
               for tool in tools for event, matcher in HOOKS[tool]]
    return {"id": "claude.hooks", "result": "fail", **({"data": {"target": ".claude/settings.json", "missing": missing}} if data else {})}
JOURNAL = ("AQT keeps a journal of each observed session on this computer, with program arguments and, depending on the file, "
           "its changes. It is not in the log export, and excerpt_chars = 0 limits excerpts in the log only, not this journal.")


def first_start(app_module, platform, *, hooks=True, box=None, steps=(), lang="en", check=None):
    """The first run's start screen right after Connect, with AQT's Claude Code hooks ticked or unticked there (or the
    claude.hooks check given)."""
    check = check or (hooks_check() if hooks else hooks_check("aqt-trail", "aqt-quarantine"))
    connect = {"ok": True, "root": NEW, "errors": {}, "done": ["ui.project", "instructions"] + (["claude.hooks"] if hooks else []),
               "checks": [check, {"id": "ui.project", "result": "ok"}]}
    responses = {**RESPONSES, "/api/setup/state": {"step": "project", "done": ["cover", "recorder", "you"], "resume": True},
                 "/api/projects/connect": connect, "/api/setup/box": BOX[box or platform],
                 "/api/sessions": {"sessions": [], "id": "s-first-0001"}}
    return render(app_module, "/welcome", lang, platform=platform, responses=responses, sessions=[], steps=[
        {"set": "project-path", "value": NEW}, {"click": "Show what AQT adds"}, *([] if hooks else [{"uncheck": "pi-claude.hooks"}]),
        {"click": "Connect this folder"}, *steps])


@pytest.mark.parametrize("platform", ["linux", "macos", "windows"])
def test_the_first_start_explains_this_platform_and_starts_observed(app_module, platform):
    """Astra 5: the first start uses the words Sessions uses for this platform: the Linux box (every program, bubblewrap,
    strace) only on Linux, and Windows starts observed without a box, as Sessions does, not unobserved."""
    page = first_start(app_module, platform)
    words, linux = page["words"], platform == "linux"
    assert "Start Claude Code in new, observed." in words
    assert ("Records every program, connection and file change of the session. You find them under Sessions." in words) is linux
    assert ("bubblewrap" in page["text"]) is linux and ("strace" in page["text"]) is linux
    if platform == "macos":
        assert ("Opens a terminal with the agent in new. It runs in a closed box; AQT records from outside which connections it "
                "opens and which files change, and the programs it sees running.") in words
        assert "What an observed session may use" in words and "the macOS keychain, where Claude Code normally keeps its login" in " ".join(words)
    if platform == "windows":
        assert ("Opens a terminal with the agent in new. On Windows it does not run in a closed box; AQT records the programs it "
                "starts, its connections and the file changes in the watched folders.") in words
        assert "What AQT watches" in words and "Not contained" in words
        assert "This computer cannot run the closed box that AQT watches agents in." not in words
        started = first_start(app_module, platform, steps=[{"click": "Start Claude Code"}])
        assert started["bodies"][-1] == {"project": NEW, "harness": "claude"}         # observed, as from Sessions


def test_the_first_run_shows_whether_claude_codes_hooks_are_in_the_folder(app_module):
    """Astra 5: hooks unticked at Connect are not shown as reporting, on the start screen or in the summary."""
    assert RESTART in first_start(app_module, "linux")["words"]
    for box in ("linux", "no box"):
        words = first_start(app_module, "linux", hooks=False, box=box)["words"]
        assert " ".join([NO_STEPS, NO_PAGES, ADD_HOOKS]).format(project="new") in words and RESTART not in words
        assert STILL_REPORTS not in words
    responses = {**RESPONSES, "/api/setup/state": {"step": "tray", "resume": True}, "/api/setup/box": BOX["linux"],
                 "/api/settings/autostart": {"available": False}}
    summary = render(app_module, "/welcome", platform="linux", projects=[PROJECT["root"]], responses=responses)["words"]
    assert "Claude Code in shop, however you start it." in summary
    without = {**PROJECT, "checks": [hooks_check("aqt-trail", "aqt-quarantine") if c["id"] == "claude.hooks" else c
                                     for c in PROJECT["checks"]]}
    responses["/api/projects"] = {**RESPONSES["/api/projects"], "projects": [without]}
    summary = render(app_module, "/welcome", platform="linux", projects=[PROJECT["root"]], responses=responses)["words"]
    assert "Claude Code in shop, however you start it." not in summary and "Not Claude Code yet." in summary
    assert not [word for word in summary if word.startswith("AQT checks pages that Claude Code fetches")]
    assert " ".join([NO_STEPS, NO_PAGES, ADD_HOOKS]).format(project="shop") in " ".join(summary)
    german = render(app_module, "/welcome", "de", platform="linux", projects=[PROJECT["root"]], responses=responses)["words"]
    assert "In shop fehlen die Hooks von AQT für die Schritte von Claude Code, daher meldet es dort keine Schritte." in " ".join(german), german


def test_the_first_run_names_the_missing_hooks_by_tool_and_an_unknown_state_as_not_checked(app_module):
    """Nachprüfung 5.3: only the page check missing still reports steps (and says that pages go unchecked there); a hook
    check that did not run or could not say which hooks are missing is shown as not checked, not as set up."""
    pages = first_start(app_module, "linux", box="no box", check=hooks_check("aqt-quarantine"))["words"]
    assert RESTART in " ".join(pages) and STILL_REPORTS in pages
    assert " ".join([NO_PAGES, ADD_HOOKS]).format(project="new") in " ".join(pages)
    assert not [word for word in pages if NO_STEPS.format(project="new") in word]
    unknown = first_start(app_module, "linux", box="no box", check=hooks_check("aqt-trail", data=False))["words"]
    assert " ".join([UNCHECKED, ADD_HOOKS]).format(project="new") in unknown
    assert RESTART not in " ".join(unknown) and STILL_REPORTS not in unknown

    responses = {**RESPONSES, "/api/setup/state": {"step": "tray", "resume": True}, "/api/setup/box": BOX["linux"],
                 "/api/settings/autostart": {"available": False}}

    def summary(*projects, lang="en"):
        responses["/api/projects"] = {**RESPONSES["/api/projects"], "projects": list(projects)}
        return " ".join(render(app_module, "/welcome", lang, platform="linux", projects=[p["root"] for p in projects],
                               responses=responses)["words"])

    def folder(name, check):
        return {**PROJECT, "root": f"/home/demo/code/{name}",
                "checks": [check if c["id"] == "claude.hooks" else c for c in PROJECT["checks"]]}

    words = summary(folder("shop", hooks_check("aqt-quarantine")))
    assert "Claude Code in shop, however you start it." in words
    assert "AQT checks pages that Claude Code fetches" not in words
    assert " ".join([NO_PAGES, ADD_HOOKS]).format(project="shop") in words
    words = summary(folder("shop", hooks_check()), folder("blog", hooks_check("aqt-trail", data=False)),
                    {**folder("docs", None), "checks": []})
    assert "Claude Code in shop, however you start it." in words and "AQT checks pages that Claude Code fetches" in words
    assert " ".join([UNCHECKED, ADD_HOOKS]).format(project="blog, docs") in words
    words = summary(folder("blog", hooks_check("aqt-trail", data=False)))
    assert "Claude Code not checked yet." in words and "Claude Code in blog, however you start it." not in words
    german = summary(folder("blog", hooks_check("aqt-trail", data=False)), lang="de")
    assert ("AQT hat seine Hooks für Claude Code in blog nicht geprüft. Unter Mehr › Projekte kannst du sie prüfen und "
            "ergänzen.") in german, german


def test_before_the_first_observed_start_the_page_says_what_the_journal_keeps(app_module):
    """Astra 6: the start screen of the first run, and the start keys until a session was observed, say that each observed
    session keeps a local journal outside the log export, and what excerpt_chars = 0 does not limit."""
    assert JOURNAL in first_start(app_module, "linux")["words"]
    assert JOURNAL in first_start(app_module, "windows")["words"]
    assert JOURNAL not in first_start(app_module, "linux", box="no box")["words"]          # nothing observed there
    connected = [PROJECT["root"]]
    assert JOURNAL in render(app_module, "/sessions", sessions=[], projects=connected)["words"]
    assert JOURNAL not in render(app_module, "/sessions", projects=connected)["words"]       # a session was observed already
    german = render(app_module, "/sessions", "de", sessions=[], projects=connected)["words"]
    assert any(word.startswith("AQT führt zu jeder beobachteten Sitzung ein Journal") for word in german), german


def test_observe_every_start_says_what_the_journal_keeps(app_module):
    """Astra 6, deferred in the first round: Settings › Observe every start, which observes every later start, says what
    each observed session's journal keeps, in both languages."""
    responses = {**RESPONSES, "/api/settings/observe-every-start": {"on": False, "folder": "/x", "changed": []}}
    page = render(app_module, "/settings", platform="linux", responses=responses)
    assert "Observe every start" in [row["label"] for row in page["settings"]]
    assert JOURNAL in page["words"]
    german = render(app_module, "/settings", "de", platform="linux", responses=responses)["words"]
    assert any(word.startswith("AQT führt zu jeder beobachteten Sitzung ein Journal") for word in german), german


def test_trail_session_records_use_a_label_that_fits_unobserved_sessions(app_module):
    route = "/api/trail/records?offset=0&limit=100"
    data = RESPONSES[route]
    session = {**data["rows"][0], "type": "activity.session", "action": "started",
               "subject": {"kind": "activity.session", "ref": "s-1"}}
    responses = {**RESPONSES, route: {**data, "types": ["activity.session"], "rows": [session]}}
    page = render(app_module, "/log/trail", responses=responses)
    assert "Agent session" in page["words"]
    assert "Observed session" not in page["words"]


def test_the_log_says_what_its_last_check_covered(app_module):
    """Astra 5: beside "Log intact", how far the chain was checked, the records since, whether people's signatures were
    checked and how far an external time stamp reaches. An older core without these fields gets the chain only."""
    check = {"checked_at": TIME, "ok": True, "head_seq": 482, "signatures": 3, "signatures_unchecked": 3,
             "register": "unreadable", "register_error": "Expecting value: line 1 column 1 (char 0)", "covered_seq": 450}
    status = {**STATUS, "records": 486, "head_seq": 485, "check": check, "appended_since_check": 3}

    def words(lang="en", **changes):
        return render(app_module, "/log", lang, overview={**OVERVIEW, "status": {**status, **changes}})["words"]

    assert "Log intact" in words()
    assert ("Chain checked to #482 · 3 newer not yet verified · signatures of people not checked: signer register "
            "unreadable · externally time-stamped to #450") in words()
    assert ("Kette bis #482 geprüft · 3 neuere noch nicht geprüft · Unterschriften von Personen nicht geprüft: Register "
            "der Unterzeichnenden nicht lesbar · extern zeitgestempelt bis #450") in words("de")
    missing = {**check, "register": "none", "covered_seq": None}
    assert ("Chain checked to #482 · signatures of people not checked: no signer register · no verified external time "
            "stamp") in words(check=missing, appended_since_check=0)
    some = {**check, "register": "read", "signatures_unchecked": 1}
    assert "Chain checked to #482 · 1 signature of a person not checked · externally time-stamped to #450" in \
        words(check=some, appended_since_check=0)
    assert "Chain checked to #482" in words(check={"checked_at": TIME, "ok": True, "head_seq": 482}, appended_since_check=0)


def test_a_link_to_a_held_page_selects_it_whatever_its_state(app_module):
    for path in ("/log/held?item=W2", "/records/held?item=W2"):      # the address of 0.4, and of 0.3's Records
        page = render(app_module, path)
        assert page["selected"] == ["W2"]                            # warned, not in the default list of held pages
        assert page["location"].startswith("/log/held") and "state=warned" in page["location"] and "/api/quarantine/W2" in page["requested"]
        assert "Open the case" in page["sheet"]                     # a case that still waits for a decision


def test_a_link_to_a_deviation_opens_its_part_and_selects_it(app_module):
    page = render(app_module, "/log/deviations?item=DEV-0001", features=MODULE_ON)
    assert page["selected"] == ["DEV-0001"] and "/api/capa/DEV-0001" in page["requested"]
    assert "Sample investigation" in page["sheet"]
    for old in ("/evidence/capa?item=DEV-0001", "/records/deviations?item=DEV-0001"):      # the addresses of 0.3
        assert render(app_module, old, features=MODULE_ON)["selected"] == ["DEV-0001"]


def test_every_setting_says_what_it_does(app_module):
    for lang in ("en", "de"):
        settings = render(app_module, "/settings", lang)["settings"]
        assert len(settings) >= 6
        assert all(row["label"] and len(row["effect"].split()) >= 4 for row in settings), settings


@pytest.mark.parametrize("module", [False, True], ids=["module-off", "module-on"])
@pytest.mark.parametrize("path", ["/", "/sessions", "/log", "/log/trail", "/log/held", "/log/actions", "/log/deviations",
                                  "/log/qualifications", "/log/signatures", "/projects", "/projects/0",
                                  "/settings", "/help", "/change/0/s01"])
def test_no_command_path_or_config_name_outside_details(app_module, path, module):
    responses = {**RESPONSES, "/api/change/0/s01": {"root": PROJECT["root"], "project": 0, "signers": SIGNERS, "installed": {"aqt-signoff": True},
                                                    "release_policy": {"min_signatures": 1, "roles": [], "distinct_from_author": False},
                                                    "steps": [{"id": step, "state": "done" if step == "plan" else "evidence", "current": step == "checks", "codes": []}
                                                              for step in ("plan", "checks", "review", "gate", "release")],
                                                    "plan": {**PLAN, "evaluated_at": TIME, "receipts": [], "review_records": [], "release": {}}}}
    for lang in ("en", "de"):
        page = render(app_module, path, lang, responses=responses, features={"quality_module": module})
        found = [word for word in page["words"] if COMMAND.search(word)]
        assert not found, (path, lang, found)
        assert not page["unexpected"], page["unexpected"]


def test_a_change_with_a_reason_no_record_clears_asks_to_undo_the_edit(app_module):
    """A weakened test (or an edit of the project settings): no record clears it, so block 4 says the way out is undoing
    the edit and offers the request for the agent before Check again; nothing offers to accept it."""
    plan = {**PLAN, "decision": "MANUAL_VERIFY_REQUIRED", "evaluated_at": TIME, "receipts": [], "review_records": [], "release": {},
            "reasons": [{"code": "anti_gaming_warning", "text": "A test or check was weakened in this change", "detail": "skip_marker: tests/test_total.py"}]}
    steps = [{"id": step, "state": "done" if step in ("plan", "checks", "review") else "person" if step == "gate" else "open",
              "current": step == "gate", "codes": ["anti_gaming_warning"] if step == "gate" else []} for step in ("plan", "checks", "review", "gate", "release")]
    responses = {**RESPONSES, "/api/change/0/s01": {"root": PROJECT["root"], "project": 0, "signers": SIGNERS, "installed": {"aqt-signoff": True},
                                                    "release_policy": {"min_signatures": 1, "roles": [], "distinct_from_author": False},
                                                    "steps": steps, "plan": plan}}
    for lang, said, keys in (("en", "The change weakens a test or check. No record clears that: the way out is to undo the edit.",
                              ["Copy for the agent", "Check again"]),
                             ("de", "Die Änderung schwächt einen Test oder eine Prüfung ab. Kein Eintrag hebt das auf: Der Ausweg ist, die Bearbeitung rückgängig zu machen.",
                              ["Für den Agenten kopieren", "Erneut prüfen"])):
        words = render(app_module, "/change/0/s01", lang, responses=responses)["words"]
        at = words.index(said)
        copy = words.index(keys[0], at)
        assert words.index(keys[1], copy) > copy
        assert not [word for word in words if COMMAND.search(word)]
        assert not any("accept" in word.lower() or "akzept" in word.lower() for word in words)


# -- 0.4: the quality process is optional and off; one switch brings it back ---------------------------------------------
MODULE_WORDS = {"en": re.compile(r"deviation|\bCAPA\b|qualif|ALCOA|corrective action", re.I),
                "de": re.compile(r"Abweichung|\bCAPA\b|Qualifi|ALCOA|Korrekturma", re.I)}
NEEDS = [  # one case of each kind of the quality process, and some of the default desk
    {"key": "capa_candidates", "id": "capa:candidates", "lane": "later", "state": "pending", "title": "1 CAPA candidate to accept or dismiss",
     "detail": "aqt-capa found new candidates in the evidence", "args": {"n": 1}},
    {"key": "capa_overdue", "id": "capa:overdue", "lane": "later", "state": "overdue", "title": "1 deviation overdue",
     "detail": "Investigation not recorded by the due date", "args": {"n": 1}},
    {"key": "qualification_expired", "id": "qualification:web", "lane": "later", "state": "expired", "title": "Qualification of web expired",
     "detail": "detector, valid until 2026-09-01", "args": {"subject": "web", "kind": "detector", "until": "2026-09-01"}},
    {"key": "review_due", "id": "trail:review_due", "lane": "later", "state": "due", "title": "Audit-trail review due",
     "detail": "No signed audit-trail review for 30 days", "args": {"days": 30}},
    {"key": "review_params", "id": "trail:review_params", "lane": "later", "state": "changed", "title": "Review parameters differ", "detail": "", "args": {}},
    {"key": "case_held", "id": "quarantine:H1", "lane": "now", "state": "held", "title": "A web page from example.invalid was held back",
     "detail": "suspicion: high (case H1)", "args": {"source": "example.invalid", "suspicion": "high", "case": "H1"}},
    {"key": "alcoa_fail", "id": "trail:alcoa:alcoa:attributable", "lane": "later", "state": "failed", "title": "ALCOA++ attributable failed",
     "detail": "1 record(s) claim a human but came from an agent harness", "args": {"attribute": "attributable"}},
    {"key": "refusals", "id": "trail:refusals", "lane": "later", "state": "refused", "title": "1 refused decision attempt in the last 24 h",
     "detail": "An agent or another process tried to decide: agent:x", "args": {"n": 1, "tools": "agent:x"}},
]
DESK = {**OVERVIEW, "needs": NEEDS, "refusals": [{"time": TIME, "actor": {"id": "agent:x"}, "reason_code": "agent-context", "type": "quarantine.refused"}],
        "alcoa": [{"id": "alcoa:attributable", "attribute": "attributable", "status": "fail", "detail": "1 record(s) claim a human"}]}
DEFAULT_PAGES = ["/", "/sessions", "/log", "/log/trail", "/log/held", "/log/actions", "/log/signatures", "/projects", "/projects/0",
                 "/settings", "/help", "/case/quarantine:W2", "/case/trail:refusals", "/case/trail:alcoa:alcoa:attributable", "/case/trail:test_mode"]
MODULE_PAGES = ["/log/deviations", "/log/qualifications", "/log/deviations/DEV-0001", "/case/capa:candidates", "/case/capa:overdue",
                "/case/qualification:web", "/case/trail:review_due", "/case/trail:review_params", "/records/deviations", "/capa", "/qualifications"]


def fresh(app_module, path, lang, **extra):
    return render(app_module, path, lang, overview=DESK, skip=["quality-module"], steps=[{"poll": True}], **extra)


@pytest.mark.parametrize("path", DEFAULT_PAGES)
def test_a_fresh_home_shows_no_item_page_or_word_of_the_quality_process(app_module, path):
    for lang in ("en", "de"):
        page = fresh(app_module, path, lang)
        words = [*page["words"], *page["nav"], page["title"]]
        found = [word for word in words if MODULE_WORDS[lang].search(word)]
        assert not found, (path, lang, found)
        assert not [url for url in page["requested"] if url.startswith(("/api/capa", "/api/qualifications"))], page["requested"]
        assert not page["unexpected"], page["unexpected"]
    nav = fresh(app_module, path, "en")["nav"]
    assert [word for word in nav if word in ("Overview", "Sessions", "Log", "Projects", "Settings", "Help")] == \
        ["Overview", "Sessions", "Log", "Projects", "Settings", "Help"], nav


def test_the_overview_leaves_the_quality_process_out_and_the_log_names_its_parts_only_when_on(app_module):
    off = fresh(app_module, "/", "en")["words"]
    assert "Held page ·" in off and "example.invalid" in off
    assert not any(word.startswith(("Possible deviations", "Investigation overdue", "Qualification", "Log review due", "Review settings")) for word in off)
    on = fresh(app_module, "/", "en", features=MODULE_ON)["words"]
    assert any("Possible deviations" in word for word in on) and any("Log review due" in word for word in on)
    log_off, log_on = (render(app_module, "/log", features={"quality_module": module})["words"] for module in (False, True))
    assert "Deviations" not in log_off and "Qualifications" not in log_off and "Download the deviation trends" not in log_off
    assert "Deviations" in log_on and "Qualifications" in log_on and "Download the deviation trends" in log_on
    assert ("Regular log review" in render(app_module, "/settings", features=MODULE_ON)["words"]
            and "Regular log review" not in render(app_module, "/settings")["words"])
    assert "CAPA" in render(app_module, "/help", features=MODULE_ON)["words"]
    assert "Values of the log review" not in render(app_module, "/settings", features=MODULE_ON)["words"]      # the review-values form is gone


@pytest.mark.parametrize("path", MODULE_PAGES)
def test_a_part_of_the_quality_process_says_it_is_switched_off_and_offers_the_switch(app_module, path):
    for lang, said in (("en", "This part is switched off."), ("de", "Dieser Teil ist ausgeschaltet.")):
        page = render(app_module, path, lang, overview=DESK)
        assert said in page["words"], page["words"]
        assert [row["label"] for row in page["settings"]] == [{"en": "Quality process (deviations, corrective actions, qualification)",
                                                               "de": "Qualitätsprozess (Abweichungen, Korrekturmaßnahmen, Qualifizierung)"}[lang]]
        assert not [url for url in page["requested"] if url.startswith(("/api/capa", "/api/qualifications"))]
        assert not [word for word in page["words"] if COMMAND.search(word)]
    # the switch is a plain setting: no pad, no passphrase; once on, the page shows what it switched on
    page = render(app_module, "/log/deviations", overview=DESK,
                  steps=[{"press": "quality-module", "waitForRequest": "/api/capa"}])
    assert page["posted"] == ["/api/settings/quality-module"] and page["bodies"] == [{"on": True}] and page["dialogs"] == 0
    assert "/api/capa" in page["requested"] and "This part is switched off." not in page["words"]


def test_with_the_quality_process_on_its_pages_open_as_before(app_module):
    for path in ("/log/deviations", "/case/capa:candidates"):
        page = render(app_module, path, overview=DESK, features=MODULE_ON)
        assert "This part is switched off." not in page["words"] and "/api/capa" in page["requested"], path


# -- 0.4: the new switches and pads ------------------------------------------------------------------------------------
PASS = "a passphrase of mine"
PROJECT_OFF = {**PROJECT, "change_checks": False}
TEST_MODE_ON = {**OVERVIEW, "status": {**STATUS, "test_mode": True}}
SWITCHES = {   # a plain switch: one request, no pad
    "quality-module-on": ("/settings", {}, "quality-module", "/api/settings/quality-module", {"on": True}),
    "test-mode-off": ("/settings", {"overview": TEST_MODE_ON}, "test-mode", "/api/settings/test-mode", {"on": False}),
    "change-checks-on": ("/projects/0", {"responses": {**RESPONSES, "/api/projects": {**RESPONSES["/api/projects"], "projects": [PROJECT_OFF]}}},
                         "change-checks", "/api/projects/change-checks", {"project": PROJECT["root"], "on": True}),
}


@pytest.mark.parametrize("name", sorted(SWITCHES))
def test_a_plain_switch_changes_at_once_without_a_pad(app_module, name):
    path, extra, switch, route, body = SWITCHES[name]
    page = render(app_module, path, steps=[{"press": switch}], **extra)
    assert page["dialogs"] == 0 and page["posted"] == [route] and page["bodies"] == [body], page


# The pads: [how it opens, its title, its legends, the key that decides, the fields to fill, the request it sends]
PADS = {
    "test-mode-on": ("/settings", {}, {"press": "test-mode"}, "Switch test mode on", ["You confirm", "Passphrase", "What exactly is recorded?"],
                     "Switch it on", {"ss-pass": PASS}, "/api/settings/test-mode", {"on": True, "passphrase": PASS}),
    "change-checks-off": ("/projects/0", {}, {"press": "change-checks"}, "Switch change checks off",
                          ["You confirm", "Reason", "Passphrase", "What exactly is recorded?"], "Switch them off",
                          {"ss-reason": "Only trying it out", "ss-pass": PASS}, "/api/projects/change-checks",
                          {"project": PROJECT["root"], "on": False, "passphrase": PASS, "reason": "Only trying it out"}),
    "remove-aqt": ("/projects/0", {}, {"click": "Remove AQT from this folder…"}, "Remove AQT from shop",
                   ["You confirm", "To remove", "Stays", "Reason", "Passphrase", "What exactly is recorded?"], "Remove AQT",
                   {"ss-reason": "The project moved", "ss-pass": PASS}, "/api/projects/remove",
                   {"project": PROJECT["root"], "reason": "The project moved", "passphrase": PASS}),
    "replace-key": ("/settings", {}, {"click": "Replace my key…"}, "Replace my key",
                    ["You confirm", "Current passphrase", "New passphrase", "Type it again", "What exactly is recorded?"], "Replace my key",
                    {"ss-pass": PASS, "ss-new1": "a new passphrase of mine", "ss-new2": "a new passphrase of mine"}, "/api/signers/replace-key",
                    {"passphrase": PASS, "new_passphrase": "a new passphrase of mine"}),
}


@pytest.mark.parametrize("name", sorted(PADS))
def test_a_pad_has_its_legends_no_focus_on_its_key_and_enter_decides_nothing(app_module, name):
    path, extra, opening, title, legends, key, fields, route, body = PADS[name]
    first = next(iter(fields))
    steps = [opening, {"key": "Enter", "on": "ss-pass"}, {"key": "Enter", "onText": key}]
    page = render(app_module, path, steps=steps, **extra)
    assert page["dialogs"] == 1 and not page["posted"], page["posted"]          # opening it, and Enter in it, decide nothing
    pad = page["pads"][0]
    assert pad["title"] == title and pad["legends"] == legends, pad
    assert pad["focused"].startswith(first) and pad["focused"] != key           # a field to type into, never the key that decides
    assert page["prevented"] == [True, True]
    assert key in pad["keys"] and "Cancel" in pad["keys"]
    assert not [word for word in pad["words"] if COMMAND.search(word)], pad["words"]
    if name == "remove-aqt":                 # what goes and what stays, in plain words; the files under the pad's Details
        assert "The folder .aqt with the change history, and everything else" in pad["words"]
        assert "AQT's hooks and rules in the agent's settings" in pad["words"]
    filled = render(app_module, path, steps=[opening, *({"set": k, "value": v} for k, v in fields.items()), {"click": key}], **extra)
    assert filled["posted"][0] == route and filled["bodies"][0] == body, (filled["posted"], filled["bodies"])
    assert filled["dialogs"] == 0
    german_keys = {"Replace my key…": "Meinen Schlüssel ersetzen …", "Remove AQT from this folder…": "AQT aus diesem Ordner entfernen …"}
    for lang in ("de",):                     # the pad speaks German too
        german = render(app_module, path, lang, steps=[{"click": german_keys[opening["click"]]} if "click" in opening else opening], **extra)["pads"][0]
        assert german["legends"][0] == "Du bestätigst" and german["legends"][-1] == "Was genau wird aufgezeichnet?", german


def test_replace_my_key_sends_nothing_while_the_new_passphrase_differs_or_is_short(app_module):
    for new1, new2 in (("a new passphrase of mine", "a new passphrase of yours"), ("short", "short")):
        page = render(app_module, "/settings", steps=[{"click": "Replace my key…"}, {"set": "ss-pass", "value": PASS},
                                                     {"set": "ss-new1", "value": new1}, {"set": "ss-new2", "value": new2},
                                                     {"click": "Replace my key"}])
        assert not page["posted"] and page["dialogs"] == 1, page["posted"]


def test_the_role_sits_under_details_and_add_a_person_stays_a_command(app_module):
    for lang in ("en", "de"):
        words = render(app_module, "/settings", lang)["words"]
        assert not [word for word in words if word in ("Quality manager", "Qualitätssicherung")], words
        assert "Demo Example" in words
    page = render(app_module, "/settings", steps=[{"click": "Replace my key…"}])
    assert not [word for word in page["pads"][0]["words"] if "Quality manager" in word]


def test_connect_offers_change_checks_unticked(app_module):
    page = render(app_module, "/projects", steps=[{"click": "Connect a project…"}, {"set": "project-path", "value": "/home/demo/code/new"},
                                                  {"click": "Show what AQT adds"}, {"checked": "pi-change.settings"}, {"checked": "pi-claude.hooks"},
                                                  {"checked": "pi-git.hook"}])
    assert [read["checked"] for read in page["reads"]] == [False, True, False], page["reads"]
    assert "Change checks" in page["words"] and "(plan approval, release signing)" in page["words"]


def test_unlisted_project_with_pending_removal_can_be_retried(app_module):
    decision = {"id": "rec_pending", "actor": {"id": "human:original", "display": "Original Person"},
                "reason": "Move the project"}
    responses = {**RESPONSES, "/api/projects": {**RESPONSES["/api/projects"], "projects": [],
                 "pending_removals": [{"root": PROJECT["root"], "steps": ["record"], "decision": decision}]}}
    for lang, title, step in [("en", "Removal pending for shop", "Write the removal record"),
                              ("de", "Entfernen von shop steht noch aus", "Entfernung protokollieren")]:
        words = render(app_module, "/projects", lang, responses=responses)["words"]
        assert title in words and step in words
    page = render(app_module, "/projects", responses=responses, steps=[{"click": "Finish removing AQT…"}])
    [pad] = page["pads"]
    assert pad["title"] == "Remove AQT from shop"
    assert decision["actor"]["display"] in pad["words"] and decision["reason"] in pad["words"]
    assert "Reason" not in pad["legends"] and pad["focused"].startswith("ss-pass")
    submitted = render(app_module, "/projects", responses=responses, steps=[{"click": "Finish removing AQT…"},
                       {"set": "ss-pass", "value": PASS}, {"click": "Finish removal"}])
    assert submitted["posted"] == ["/api/projects/remove"]
    assert submitted["bodies"] == [{"project": PROJECT["root"], "decision_id": decision["id"], "passphrase": PASS}]


def test_removal_without_cleanup_confirmation_never_disconnects(app_module):
    responses = {**RESPONSES, "/api/projects/remove": {"ok": True, "record_id": "rec_rm"}}
    page = render(app_module, "/projects/0", responses=responses, steps=[{"click": "Remove AQT from this folder…"},
                  {"set": "ss-reason", "value": "Finished"}, {"set": "ss-pass", "value": PASS}, {"click": "Remove AQT"}])
    assert page["posted"] == ["/api/projects/remove"] and page["location"] == "/projects/0"


def test_without_change_checks_a_project_shows_no_changes_and_its_items(app_module):
    responses = {**RESPONSES, "/api/projects": {**RESPONSES["/api/projects"], "projects": [PROJECT_OFF]}}
    words = render(app_module, "/projects/0", responses=responses)["words"]
    assert "Change checks (plan approval, release signing)" in words and "s01" not in words and "Changes" not in words
    assert "s01" in render(app_module, "/projects/0")["words"]           # an older core without the field: change checks stay on


def test_a_running_session_has_its_stop_key(app_module):
    """Check 4 of the reshaping plan: a running session AQT started or observes can be stopped from its page
    (POST /api/sessions/<id>/stop, the existing route); the key asks once more before it stops."""
    running = {**SESSIONS[0], "id": "s-run", "state": "running", "ended": None, "origin": "aqt"}
    responses = {**RESPONSES, "/api/sessions/s-run": running, "/api/sessions/s-run/events?after=0&limit=500": {"events": [], "next": None}}
    for lang, key in (("en", "Stop this session"), ("de", "Diese Sitzung stoppen")):
        page = render(app_module, "/activity/s-run", lang, responses=responses, sessions=[running])
        assert key in page["words"], page["words"]
    page = render(app_module, "/activity/s-run", responses={**responses, "/api/sessions/s-run/stop": {"ok": True}}, sessions=[running],
                  steps=[{"click": "Stop this session"}, {"click": "Stop now"}])
    assert page["posted"] == ["/api/sessions/s-run/stop"], page["posted"]
