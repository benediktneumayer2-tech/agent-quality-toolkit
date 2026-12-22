"""Render the overview's case routes in both languages using their normal API shapes."""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from aqt_ui.views.changes import REASONS

HERE = Path(__file__).resolve().parent
STATIC = HERE.parent / "src" / "aqt_ui" / "static"
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(not NODE, reason="node is not installed")

TIME = "2026-10-01T09:00:00Z"
HASH = "sha256:" + "1" * 64
SIGNERS = [{"id": "human:demo", "name": "Demo Example", "role": "quality-manager"}]
EVIDENCE = "Sample user-provided evidence"

# These terms have the same spelling in this UI's German and English. The other
# exclusions in the assertion are inputs to the app, such as an ID or command.
SHARED_UI_WORDS = {"ALCOA++", "Audit Trail", "CAPA", "Details", "Hash", "HTML", "ID", "Markdown",
                   "Plan", "Review", "Reviews", "Score", "Status", "Tool", "Version"}


@pytest.fixture(scope="module")
def app_module(tmp_path_factory):
    folder = tmp_path_factory.mktemp("case-render")
    (folder / "package.json").write_text('{"type":"module"}', encoding="utf-8")
    for source in STATIC.glob("*.js"):
        shutil.copyfile(source, folder / source.name)
    app = folder / "app.js"
    code = app.read_text(encoding="utf-8")
    # The production router is exercised without the startup's periodic refresh and desktop event handlers.
    assert code.rstrip().endswith("\nstart();")
    app.write_text(code.rstrip().removesuffix("start();") + "export { S, route };\n", encoding="utf-8")
    return app


CHOICES = {"root_categories": ["instructions", "missing-context", "tool", "model", "task-specification", "environment", "security",
                               "unclassified"],
           "factor_categories": ["method", "machine", "material", "measurement", "people", "environment"], "whys": {"min": 1, "max": 5},
           "kinds": ["corrective", "preventive"], "window": {"sessions": 20}}


def deviation_fixture(state="open", steps=("person", "open", "open", "open", "open"), **extra):
    """GET /api/capa/<dev> of a deviation: its five steps, AQT's records of the event, the core's choices."""
    names = ("investigation", "action", "approval", "effect", "closed")
    current = next((name for name, st in zip(names, steps) if st in ("person", "other", "evidence")), None)
    return {"deviation": {"dev_id": "DEV-0001", "title": EVIDENCE, "state": state, "severity": "minor", "category": "instructions",
                          "opened_at": TIME, "opened_by": "human:demo", "due": TIME, "basis": None},
            "event": {"rule": "refused", "title": "Refused attempt: approve by agent:fixture (agent_context)", "source_type": "signoff.refused",
                      "source_record": "rec_refusal", "session": None, "time": TIME, "candidate": "CAND-1", "opened_record": "rec_d",
                      "opened_by": "human:demo"},
            "steps": [{"id": name, "state": st, "current": name == current} for name, st in zip(names, steps)],
            "actions": [], "timeline": [{"time": TIME, "type": "capa.deviation", "action": "accepted", "id": "rec_d", "actor": "human:demo",
                                         "reason": None}],
            "links": [], "similar": [], "investigation": None, "investigation_status": None, "version": "rec_d",
            "can_close_without_action": False, "choices": CHOICES, "signers": SIGNERS, "project_root": "/project", **extra}


def fixture_for(key, lane, state):
    status = {"state": "intact", "records": 4, "writer": {"running": True, "spooled": 0},
              "check": {"checked_at": TIME}, "review_profile": {"name": "profile-01"}}
    overview = {"status": status, "needs": [], "setup": {"needed": state == "first_run"},
                "alcoa": [], "refusals": [], "checked_at": TIME}
    item = {"key": key, "lane": lane, "state": state, "args": {}}
    responses = {}
    setup = {"checks": []}

    if key.startswith("case_"):
        warned = "warned" in key
        tool = "FixtureTool" if key.endswith("_tool") else "WebFetch"
        domain = None if tool == "FixtureTool" else "example.invalid"
        item["id"] = "quarantine:Q123456"
        item["args"]["source"] = domain or tool
        responses["/api/quarantine/Q123456"] = {
            "case_id": "Q123456", "state": "warned" if warned else "held", "band": "warn" if warned else "hold",
            "domain": domain, "tool": tool, "content_sha256": HASH, "opened": TIME, "opened_record": "rec_demo",
            "score_ppm": 890000 if lane == "now" else 500000, "reached_model": warned,
            "detectors": [{"id": "heuristics", "version": "builtin", "score_ppm": 890000}],
            "thresholds": {"version": "threshold-01", "calibrated": False}, "decisions": [], "refusals": [],
            "evidence": [{"label": "override", "detector": "heuristics", "excerpt": EVIDENCE,
                          "reason": "tries to override the agent's instructions"}],
            "content": {"complete": True, "windows": [{"pieces": [{"text": EVIDENCE}]}]},
            "content_verified": True, "can_release": True, "can_declare": True, "signers": SIGNERS,
        }
    elif key.startswith("action_"):
        action_status = state.partition(":")[0]
        item.update(id="action:act_demo", args={"action": "act_demo"})
        responses["/api/changes/actions/act_demo"] = {
            "id": "act_demo", "status": action_status, "version": 1, "action_sha256": HASH, "spec_ok": True,
            "spec": {"description": EVIDENCE, "spec": {"argv": ["true"]}}, "signers": SIGNERS,
            "preparer": {"id": "agent:fixture"}, "approvals": [], "updated_at": TIME,
        }
    elif key == "git_program":
        item.update(id="git:0", args={"project_name": "sample", "keys": "filter.x.clean"})
    elif key in {"plan_approval", "release", "finish_unbound", "gate", "plan_error"}:
        route = {"plan_approval": "plan", "release": "release", "finish_unbound": "release"}.get(key, "gate")
        decision = "MANUAL_VERIFY_REQUIRED" if state in ("manual_verify_required", "manual_attest", "settings_changed",
                                                         "attest_and_settings") else \
            "GO" if route == "release" else "NO-GO"
        item.update(id=f"{route}:0:sample", args={"plan": "sample", "decision": decision})
        reason = {"plan_approval": "approval_unsigned"}.get(
            key, "waiver_present" if decision == "MANUAL_VERIFY_REQUIRED" else "receipt_missing")
        # gate reasons that no record clears (anti_gaming_warning is NO-GO with warnings_block)
        reason = {"settings_changed": "project_settings_changed", "weakened_test": "anti_gaming_warning"}.get(state, reason)
        plan = {"plan_id": "sample", "path": "plans/sample.md", "decision": decision, "receipts": [],
                "reasons": [{"code": reason, "text": REASONS[reason], "item": "V01"}]}
        if state == "weakened_test":
            plan["reasons"][0].update(item=None, detail="skip_marker: tests/test_total.py")
        if key == "plan_approval":
            plan["approval"] = {"record": "rec_plan", "sha256": HASH, "state": "unsigned"}
        if route == "release":
            plan.update(finish="rec_done", head="1" * 40, finish_record={"time": TIME, "by": "agent:fixture"},
                        release={"state": "unreleased", "sha256": HASH})
        if key == "finish_unbound":
            plan.update(finish_problem=EVIDENCE, release={"state": "unbound"})
        if key == "plan_error":
            plan["error"] = EVIDENCE
        if state in ("manual_attest", "attest_and_settings"):   # a manual check the agent confirmed itself: a person confirms it here
            plan.update(basis=HASH, reasons=[{"code": "manual_item_agent_attested", "text": REASONS["manual_item_agent_attested"],
                                              "item": "V02"}],
                        receipts=[{"item": "V02", "text": EVIDENCE, "state": "ok", "manual": True, "attested_by": "agent",
                                   "attest_reason": EVIDENCE, "commands": []}])
        if state == "attest_and_settings":
            plan["reasons"].append({"code": "project_settings_changed", "text": REASONS["project_settings_changed"]})
        responses["/api/change/0/sample"] = {"project": 0, "root": "/project", "plan": plan,
                                             "installed": {"aqt-signoff": True}, "signers": SIGNERS}
    elif key.startswith("capa_"):
        item["id"] = "capa:" + key.removeprefix("capa_")
        responses["/api/capa"] = {
            "signers": SIGNERS,
            "candidates": [{"candidate_id": "CAND-1", "rule": "refused", "source_type": "signoff.refused",
                            "source_ref": "rec_refusal", "severity": "minor", "time": TIME,
                            "title": "Refused attempt: approve by agent:fixture (agent_context)"}],
            "deviations": [{"dev_id": "DEV-0001", "due": TIME, "overdue": True, "title": EVIDENCE}],
        }
        responses["/api/capa/DEV-0001"] = deviation_fixture()
    elif key.startswith("qualification_"):
        subject = "sample-detector"
        item.update(id=f"qualification:{subject}", args={"subject": subject})
        responses["/api/qualifications"] = {"qualifications": [
            {"subject_id": subject, "state": state, "kind": "detector", "valid_until": TIME,
             "approver": "human:demo", "approver_name": "Demo Example", "decision": "approved",
             "record": "rec_qualification", "triggers": ["configuration-changed"] if state == "triggered" else []}
        ]}
    else:
        item["id"] = f"trail:{key}"
        if key.startswith("trail_"):
            status["state"] = key.removeprefix("trail_")
        if key == "trail_broken":
            status["check"].update(first_bad_seq=3, reason=EVIDENCE)
        if key == "trail_changed":
            status.update(changed="records covered by the check were modified", changed_args={},
                          changed_code="ui.trail.records_modified")
        if key == "trail_problems":
            status["check"]["problems"] = [EVIDENCE]
        if key == "writer_down":
            status["writer"]["running"] = False
        if key == "writer_down" and state == "identity":
            message = "The writer serves trail log-other. This trail is log-here."
            status["writer"].update(problem=message, identities={"local": "log-here", "writer": "log-other"})
            item["args"].update(problem=message, local="log-here", writer="log-other")
            setup["checks"].append({"id": "writer", "can_apply": False, "result": "fail"})
        if key == "spooled":
            unreadable = 1 if state == "mixed" else 0
            status["writer"].update(spooled=2 + unreadable, spool={"spooled": 2 + unreadable, "waiting": 2,
                                                                  "unreadable": unreadable, "refused": 0})
            setup["checks"].append({"id": "spool", "can_apply": True, "result": "warn"})
        if key == "alcoa_fail":
            item["id"] = "trail:alcoa:alcoa:attributable"
            overview["alcoa"] = [{"id": "alcoa:attributable", "attribute": "attributable", "status": "fail",
                                  "detail": "1 record(s) claim a human but came from an agent harness",
                                  "detail_code": "trail.alcoa.agent", "detail_args": {"n": 1}}]
        if key == "refusals":
            overview["refusals"] = [{"time": TIME, "actor": {"id": "agent:fixture"},
                                     "reason_code": "agent-context", "type": "quarantine.refused"}]
        if key == "unanchored":
            status["time_stamps"] = True
        if key == "test_mode":
            status["test_mode"] = True
        if key == "review_params":
            status["review_profile"]["differs_from_builtin"] = {"work_start": {"value": "08:00", "builtin": "07:00"}}
    overview["needs"].append(item)
    module = key.startswith(("capa_", "qualification_")) or key in ("review_due", "review_params")      # the quality process, off by default
    return {"item": item, "overview": overview, "setup": setup, "responses": responses, "readOnly": state == "read_only",
            "features": {"quality_module": module}}


CASES = [
    ("case_held", "now", "held", "options"),
    ("case_held_tool", "now", "held", "options"),
    ("case_warned", "later", "warned", "options"),
    ("case_warned", "now", "warned_high", "options"),
    ("case_warned_tool", "later", "warned", "options"),
    ("case_warned_tool", "now", "warned_high", "options"),
    ("action_prepared", "now", "prepared:1", "options"),
    ("action_prepared", "now", "expired:1", "options"),
    ("action_unknown", "now", "unknown:1", "options"),
    ("plan_approval", "now", "approval:rec_plan", "options"),
    ("release", "now", "release:rec_done", "options"),
    ("gate", "now", "manual_verify_required", "todo"),
    ("gate", "now", "manual_attest", "options"),
    ("gate", "status", "no_go", "todo"),
    ("gate", "now", "settings_changed", "todo"),
    ("gate", "status", "weakened_test", "todo"),
    ("gate", "now", "attest_and_settings", "options"),
    ("finish_unbound", "now", "unbound:rec_done", "todo"),
    ("trail_broken", "now", "broken:3", "todo"),
    ("trail_changed", "now", "changed:records_modified", "todo"),
    ("trail_problems", "now", "problems:42", "todo"),
    ("trail_missing", "now", "missing", "todo"),
    ("trail_missing", "status", "first_run", "todo"),
    ("writer_down", "now", "paused", "todo"),
    ("writer_down", "status", "waiting", "todo"),
    ("writer_down", "now", "identity", "todo"),
    ("capa_candidates", "later", "pending", "options"),
    ("capa_overdue", "later", "overdue", "options"),
    ("qualification_expiring", "later", "expiring", "todo"),
    ("qualification_expired", "later", "expired", "todo"),
    ("qualification_triggered", "later", "triggered", "todo"),
    ("plan_error", "later", "error", "todo"),
    ("git_program", "now", "git_program:42", "todo"),
    ("review_due", "later", "due", "options"),
    ("review_params", "later", "changed:42", "options"),
    ("unanchored", "later", "stale", "todo"),
    ("test_mode", "later", "enabled", "todo"),
    ("refusals", "later", "refused:rec_refusal", "todo"),
    ("alcoa_fail", "later", "failed", "todo"),
    ("spooled", "later", "backlog", "todo"),
    ("spooled", "status", "waiting", "todo"),
    ("spooled", "status", "mixed", "todo"),
    ("case_held", "now", "read_only", "read_only"),
]


@pytest.mark.parametrize(("key", "lane", "state", "options"), CASES,
                         ids=[f"{key}-{state}" for key, _, state, _ in CASES])
def test_case_frame(app_module, key, lane, state, options):
    fixture = fixture_for(key, lane, state)
    proc = subprocess.run([NODE, str(HERE / "render_case.mjs"), str(app_module)],
                          input=json.dumps(fixture), text=True, encoding="utf-8",
                          capture_output=True, timeout=15, check=True)
    cases = json.loads(proc.stdout)
    option_labels = {"options": ("Your options", "Deine Optionen"), "todo": ("What to do", "Was zu tun ist"),
                     "read_only": ("Read-only", "Nur lesen")}
    for lang, legends in (("en", ["Why it matters", "Evidence"]), ("de", ["Warum es wichtig ist", "Nachweise"])):
        rendered = cases[lang]
        assert not rendered["error"] and not rendered["unexpected"], rendered
        sentence, *sections = rendered["heads"]
        assert sentence.endswith(".")
        assert sections == [*legends, option_labels[options][lang == "de"]]
        assert rendered["evidence"]
        assert rendered["focused"] == ["case-sentence"]
        assert rendered["autofocus"] == []
        assert bool(rendered["choices"]) == (options != "read_only")
        assert "[object Object]" not in rendered["words"]
    if state in ("settings_changed", "weakened_test", "attest_and_settings"):    # no record clears it: undo the edit
        undo = {"settings_changed": "The change edits the project settings. No record clears that: the way out is to undo the edit.",
                "attest_and_settings": "The change edits the project settings. No record clears that: the way out is to undo the edit.",
                "weakened_test": "The change weakens a test or check. No record clears that: the way out is to undo the edit."}[state]
        en, de = cases["en"], cases["de"]
        assert any(word.startswith(undo) for word in en["words"]), en["words"]
        assert any(word.startswith("Kein Eintrag hebt") or "Kein Eintrag hebt das auf" in word for word in de["words"])
        # block 4 offers the request to undo it, and Check again only after it (never alone)
        expected = ["Copy for the agent"] if state == "attest_and_settings" else ["Copy for the agent", "Check again"]
        assert en["choices"][-len(expected):] == expected, en["choices"]
        assert de["choices"][-len(expected):] == [{"Copy for the agent": "Für den Agenten kopieren", "Check again": "Erneut prüfen"}[x] for x in expected]
        prompt = next(word for word in en["words"] if word.startswith("Please undo these edits in the change sample (plans/sample.md)."))
        assert ("(.aqt/change.toml)" in prompt) == (state != "weakened_test") and "Please bring the change sample" in prompt
        if state == "weakened_test":
            assert "Undo the weakened test or check (skip_marker: tests/test_total.py)." in prompt
        assert not any("accept" in choice.lower() for choice in en["choices"])
    if key == "writer_down":                # a writer for another trail is named, never "does not run" with a restart
        en, de = cases["en"], cases["de"]
        other = state == "identity"
        assert ("The writer serves trail log-other. This trail is log-here." in en["words"]) is other, en["words"]
        assert ("Der Schreibdienst gehört zu Trail log-other. Dieser Trail ist log-here." in de["words"]) is other
        assert ("Recording is paused: the background service (writer) does not run." in en["words"]) is not other
        assert ("Try again" in en["choices"]) is not other and ("Start the writer in a terminal:" in en["words"]) is not other
    if key == "spooled":                    # only lines that can be filed wait; unreadable ones are named as such
        en = cases["en"]
        assert "2 records wait to be filed in the log." in en["words"], en["words"]
        assert ("Waiting 2 · Unreadable 1 · Refused 0" in en["words"]) is (state == "mixed")
    if key == "capa_overdue":               # one overdue deviation at a time: record its investigation here, or ask for a draft
        assert cases["en"]["choices"][:2] == ["Record the investigation", "Copy for the agent"], cases["en"]["choices"]
        assert cases["de"]["choices"][:2] == ["Untersuchung erfassen", "Für den Agenten kopieren"], cases["de"]["choices"]
    if state == "manual_attest":            # one manual check at a time: confirm it, or ask for changes; no "confirm all"
        assert cases["en"]["choices"][:2] == ["I checked it: confirm", "It does not hold: ask for changes"], cases["en"]["choices"]
        assert cases["de"]["choices"][:2] == ["Ich habe es geprüft: bestätigen", "Es stimmt nicht: Änderungen erbitten"]
        assert not any("all" in choice.lower() for choice in cases["en"]["choices"])

    def words(lang):
        return {word.strip() for word in cases[lang]["words"] if word and re.search(r"[a-zA-Z]{2}", word)}

    # Compare the emitted copy, including hidden Details and accessible labels. IDs, file
    # paths, timestamps, and untrusted text come from the fixture.
    data = {EVIDENCE, "Q123456", "example.invalid", "FixtureTool", "WebFetch", "act_demo", "agent:fixture",
            "plans/sample.md", "sample", "profile-01 ·", "rec_plan", "rec_done", "CAND-1", "DEV-0001", "V01", "V02", "filter.x.clean",
            "Demo Example human:demo", "human:demo",
            "alcoa:attributable", "signoff.refused: rec_refusal", "refused", "GO", "NO-GO", "· skip_marker: tests/test_total.py"}
    unchanged = words("en") & words("de")
    unchanged = {word for word in unchanged if not re.fullmatch(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2} [\w+:-]+", word)}
    assert not unchanged - data - SHARED_UI_WORDS, sorted(unchanged - data - SHARED_UI_WORDS)
