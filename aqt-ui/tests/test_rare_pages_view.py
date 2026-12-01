"""The rare pages behind More (Projects, Records, Settings, Help) rendered by the real router in Node: a link to one
record selects it whatever list it is in (inventory problems 5 and 6), every setting says what it does, and a walk
through the pages shows no command, path or config name outside Details, in English and German."""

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
    app.write_text(code.rstrip().removesuffix("start();") + "export { S, route };\n", encoding="utf-8")
    return app


def render(app_module, path, lang="en", **extra):
    request = {"path": path, "responses": RESPONSES, "overview": OVERVIEW, "setup": SETUP, "sessions": SESSIONS, "lang": lang, **extra}
    proc = subprocess.run([NODE, str(HERE / "render_page.mjs"), str(app_module)], input=json.dumps(request), text=True,
                          encoding="utf-8", capture_output=True, timeout=20)
    assert proc.returncode == 0, proc.stderr
    page = json.loads(proc.stdout)
    assert not page["error"], page["error"]
    return page


def test_a_link_to_a_held_page_selects_it_whatever_its_state(app_module):
    page = render(app_module, "/records/held?item=W2")
    assert page["selected"] == ["W2"]                                # warned, not in the default list of held pages
    assert "state=warned" in page["location"] and "/api/quarantine/W2" in page["requested"]
    assert "Open the case" in page["sheet"]                         # a case that still waits for a decision


def test_a_link_to_a_deviation_opens_its_part_and_selects_it(app_module):
    page = render(app_module, "/records/deviations?item=DEV-0001")
    assert page["selected"] == ["DEV-0001"] and "/api/capa/DEV-0001" in page["requested"]
    assert "Sample investigation" in page["sheet"]
    assert render(app_module, "/evidence/capa?item=DEV-0001")["selected"] == ["DEV-0001"]     # the address of 0.3


def test_every_setting_says_what_it_does(app_module):
    for lang in ("en", "de"):
        settings = render(app_module, "/settings", lang)["settings"]
        assert len(settings) >= 6
        assert all(row["label"] and len(row["effect"].split()) >= 4 for row in settings), settings


@pytest.mark.parametrize("path", ["/records", "/records/trail", "/records/held", "/records/actions", "/records/deviations",
                                  "/records/qualifications", "/records/signatures", "/records/sessions", "/projects", "/projects/0",
                                  "/settings", "/help", "/change/0/s01"])
def test_no_command_path_or_config_name_outside_details(app_module, path):
    responses = {**RESPONSES, "/api/change/0/s01": {"root": PROJECT["root"], "project": 0, "signers": SIGNERS, "installed": {"aqt-signoff": True},
                                                    "release_policy": {"min_signatures": 1, "roles": [], "distinct_from_author": False},
                                                    "steps": [{"id": step, "state": "done" if step == "plan" else "evidence", "current": step == "checks", "codes": []}
                                                              for step in ("plan", "checks", "review", "gate", "release")],
                                                    "plan": {**PLAN, "evaluated_at": TIME, "receipts": [], "review_records": [], "release": {}}}}
    for lang in ("en", "de"):
        page = render(app_module, path, lang, responses=responses)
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
