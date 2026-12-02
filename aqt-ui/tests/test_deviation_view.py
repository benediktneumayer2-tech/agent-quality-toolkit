"""Records › Deviations › one deviation, rendered by the real router in Node, in English and German: the case anatomy
with the five steps as a meter (Investigation · Action · Approval · Effect · Closed; a skipped step reads "not needed"),
AQT's own records of the event, and one next-step block per state. Nothing that decides has the focus, no command
shows outside Details, Enter in a one-line field decides nothing, and the text typed into the investigation's form
survives the periodic look at the queue, a new rendering and a move to another page and back."""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from test_case_frame import SHARED_UI_WORDS, deviation_fixture
from test_rare_pages_view import COMMAND, OVERVIEW, RESPONSES, SETUP

HERE = Path(__file__).resolve().parent
MODULE_ON = {"quality_module": True}       # these pages belong to the quality process, which is off by default
STATIC = HERE.parent / "src" / "aqt_ui" / "static"
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(not NODE, reason="node is not installed")
PAGE = "/log/deviations/DEV-0001"
INVESTIGATION = {"whys": ["The agent released its own input", "No rule forbids it"], "factors": [{"category": "method", "text": "No rule"}],
                 "root_cause": "AGENTS.md has no rule about it", "root_category": "instructions"}
ACTION = {"action_id": "CAPA-0001-1", "kind": "corrective", "description": "Add the rule", "path": "AGENTS.md", "before_sha256": None,
          "after_sha256": None, "criterion": {}, "verify": "not-implemented", "last_evaluation": None, "implemented_record": None,
          "implemented_hash": None, "implementer": None}


# state: (the deviation's state, its steps, its actions, extra fields, the legend of block 4, its keys in English and German).
# One state per row of the next-step table (plan section 2a), and the investigation before them.
H1, H2 = "sha256:" + "1" * 64, "sha256:" + "2" * 64
PLANNED = {**ACTION, "state": "planned", "before_sha256": H1, "current_sha256": H2, "approval": {"approved": False, "status": "not-implemented"}}
IMPLEMENTED = {**ACTION, "state": "implemented", "before_sha256": H1, "after_sha256": H2, "current_sha256": H2, "verify": "ok",
               "implemented_hash": "sha256:" + "3" * 64, "implemented_record": "rec_impl", "implementer": "agent:claude-code:s-1",
               "approval": {"approved": False, "status": "awaiting-approval"}}
APPROVED = {**IMPLEMENTED, "approval": {"approved": True, "status": "signed-verified", "record": "rec_sig"}}
COPY = ("Copy for the agent", "Für den Agenten kopieren")
DID = ("I did it myself: record", "Ich habe es selbst gemacht: erfassen")
CANCEL = ("Cancel this action", "Diese Maßnahme stornieren")
STATES = {
    "investigation": ("open", ("person", "open", "open", "open", "open"), [], {}, "options",
                      ["Record the investigation", "Copy for the agent"], ["Untersuchung erfassen", "Für den Agenten kopieren"]),
    "action": ("investigated", ("done", "person", "open", "open", "open"), [], {"can_close_without_action": True}, "options",
               ["Plan a corrective action", "Copy for the agent", "Close without a corrective action"],
               ["Korrekturmaßnahme planen", "Für den Agenten kopieren", "Ohne Korrekturmaßnahme abschließen"]),
    "action-critical": ("investigated", ("done", "person", "open", "open", "open"), [], {"can_close_without_action": False}, "options",
                        ["Plan a corrective action", "Copy for the agent"], ["Korrekturmaßnahme planen", "Für den Agenten kopieren"]),
    "planned": ("actions", ("done", "evidence", "open", "open", "open"), [PLANNED], {}, "options",
                [COPY[0], DID[0], CANCEL[0], "Check again"], [COPY[1], DID[1], CANCEL[1], "Erneut prüfen"]),
    "approval": ("actions", ("done", "done", "person", "open", "open"), [IMPLEMENTED], {}, "options",
                 ["Approve corrective action CAPA-0001-1"], ["Korrekturmaßnahme CAPA-0001-1 genehmigen"]),
    "approval-own": ("actions", ("done", "done", "other", "open", "open"), [{**IMPLEMENTED, "implementer": "human:demo"}], {}, "options",
                     [CANCEL[0], COPY[0]], [CANCEL[1], COPY[1]]),
    "effect": ("actions", ("done", "done", "done", "evidence", "open"),
               [{**APPROVED, "effect": {"result": "pending", "reasons": ["0/20 agent sessions observed"],
                                        "reason_codes": [{"code": "capa.effectiveness.sessions", "args": {"n": 0, "needed": 20}}]}}], {}, "todo",
               ["Check again"], ["Erneut prüfen"]),
    "effective": ("actions", ("done", "done", "done", "done", "person"),
                  [{**APPROVED, "effect": {"result": "effective", "reasons": ["no recurrence in a complete window"],
                                           "reason_codes": [{"code": "capa.effectiveness.effective", "args": {}}]}}], {}, "options",
                  ["Close the deviation"], ["Abweichung abschließen"]),
    "not-effective": ("actions", ("done", "done", "done", "person", "open"),
                      [{**APPROVED, "effect": {"result": "not-effective", "reasons": ["1 recurrence(s): DEV-0002"],
                                               "reason_codes": [{"code": "capa.effectiveness.recurrences", "args": {"n": 1, "devs": "DEV-0002"}}]}}],
                      {}, "options", ["Plan a further action", "Copy for the agent"], ["Weitere Maßnahme planen", "Für den Agenten kopieren"]),
    "changed": ("actions", ("done", "person", "open", "open", "open"), [{**APPROVED, "verify": "changed-since-approval", "current_sha256": "sha256:" + "4" * 64}],
                {}, "options", [COPY[0], DID[0], CANCEL[0]], [COPY[1], DID[1], CANCEL[1]]),
    "closed": ("closed", ("done", "skipped", "skipped", "skipped", "done"), [], {}, "todo", ["Back to the deviations"], ["Zurück zu den Abweichungen"]),
}
LEGENDS = {"en": ["Why it matters", "Where it stands", "Evidence"], "de": ["Warum es wichtig ist", "Wo sie steht", "Nachweise"]}
OPTIONS = {"options": ("Your options", "Deine Optionen"), "todo": ("What to do", "Was zu tun ist")}


@pytest.fixture(scope="module")
def app_module(tmp_path_factory):
    folder = tmp_path_factory.mktemp("deviation-render")
    (folder / "package.json").write_text('{"type":"module"}', encoding="utf-8")
    for source in STATIC.glob("*.js"):
        shutil.copyfile(source, folder / source.name)
    app = folder / "app.js"
    code = app.read_text(encoding="utf-8")
    assert code.rstrip().endswith("\nstart();")
    app.write_text(code.rstrip().removesuffix("start();") + "export { S, route, refresh };\n", encoding="utf-8")
    return app


def shown(state):
    dev_state, steps, actions, extra, *_ = STATES[state]
    investigated = dev_state != "open"
    return deviation_fixture(dev_state, steps, actions=actions, investigation=INVESTIGATION if investigated else None,
                             investigation_status="recorded" if investigated else None, **extra)


def case_render(app_module, state):
    fixture = {"features": MODULE_ON, "item": None, "overview": {**OVERVIEW, "needs": []}, "setup": {"checks": []}, "path": PAGE,
               "responses": {"/api/capa/DEV-0001": shown(state)}}
    proc = subprocess.run([NODE, str(HERE / "render_case.mjs"), str(app_module)], input=json.dumps(fixture), text=True, encoding="utf-8",
                          capture_output=True, timeout=15, check=True)
    return json.loads(proc.stdout)


def page_render(app_module, lang="en", steps=None, state="investigation"):
    request = {"features": MODULE_ON, "path": PAGE, "responses": {**RESPONSES, "/api/capa/DEV-0001": shown(state)}, "overview": OVERVIEW, "setup": SETUP,
               "sessions": [], "lang": lang, "steps": steps or []}
    proc = subprocess.run([NODE, str(HERE / "render_page.mjs"), str(app_module)], input=json.dumps(request), text=True, encoding="utf-8",
                          capture_output=True, timeout=20)
    assert proc.returncode == 0, proc.stderr
    page = json.loads(proc.stdout)
    assert not page["error"], page["error"]
    return page


@pytest.mark.parametrize("state", sorted(STATES))
def test_the_deviation_page_has_the_case_anatomy_and_one_next_step(app_module, state):
    cases = case_render(app_module, state)
    *_, options, keys_en, keys_de = STATES[state]
    for lang, keys in (("en", keys_en), ("de", keys_de)):
        rendered = cases[lang]
        assert not rendered["error"] and not rendered["unexpected"], rendered
        sentence, *sections = rendered["heads"]
        assert sentence.endswith(".")
        legends = LEGENDS[lang] if state != "closed" else LEGENDS[lang][1:]       # a closed deviation: nothing why
        assert sections == [*legends, OPTIONS[options][lang == "de"]], sections
        assert rendered["focused"] == ["case-sentence"] and rendered["autofocus"] == []
        assert [c for c in rendered["choices"] if c in keys] == keys, rendered["choices"]     # in this order (a form's keys between)
        if state == "approval-own":                    # the only person implemented it: no approval, the sentence says why
            assert not any("Approve" in c or "genehmigen" in c for c in rendered["choices"])
            assert any(w.startswith(("Only the person who implemented", "Nur die Person, die")) for w in rendered["words"]), rendered["words"]
            assert any(w.startswith(("The way out: cancel this action", "Der Ausweg: Storniere")) for w in rendered["words"])
            assert ("Waits for another person" if lang == "en" else "Wartet auf einen anderen Menschen") in rendered["words"]
        assert "[object Object]" not in rendered["words"]

    def words(lang):
        return {word.strip() for word in cases[lang]["words"] if word and re.search(r"[a-zA-Z]{2}", word)}
    data = {"DEV-0001", "CAPA-0001-1", "AGENTS.md", "Add the rule", "human:demo", "refused", "signoff.refused: rec_refusal", "rec_d",
            "Sample user-provided evidence", "Refused attempt: approve by agent:fixture (agent_context)", *INVESTIGATION["whys"],
            INVESTIGATION["root_cause"], "AGENTS.md has no rule about it", "No rule", "DEV-0002", "agent:claude-code:s-1"}
    unchanged = {w for w in words("en") & words("de") if not re.fullmatch(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2} [\w+:-]+", w)}
    # the timeline under Details is the records' own words (type, action, actor)
    assert not {w for w in unchanged - data - SHARED_UI_WORDS if not w.startswith(("CAPA-0001-1 ·", "capa.deviation ", "sha256:"))}, \
        sorted(unchanged - data - SHARED_UI_WORDS)


@pytest.mark.parametrize("state", sorted(STATES))
def test_no_command_outside_details(app_module, state):
    for lang in ("en", "de"):
        page = page_render(app_module, lang, state=state)
        assert not [word for word in page["words"] if COMMAND.search(word)], (state, lang)
        assert not page["unexpected"], page["unexpected"]


def test_a_skipped_step_reads_not_needed(app_module):
    assert {"not needed": 3} == {w: page_render(app_module, state="closed")["words"].count(w) for w in ("not needed",)}
    assert page_render(app_module, "de", state="closed")["words"].count("nicht nötig") == 3


def test_the_form_starts_empty_enter_decides_nothing_and_typed_text_survives_a_poll(app_module):
    steps = [{"read": "inv-whys-"}, {"click": "Record the investigation"},
             {"set": "inv-whys-", "value": "The agent released its own input\nNo rule forbids it"},
             {"set": "inv-root_cause-", "value": "AGENTS.md has no rule about it"}, {"set": "inv-root_category-", "value": "instructions"},
             {"key": "Enter", "on": "inv-root_cause-"}, {"key": "Enter", "on": "inv-whys-"},
             {"poll": True}, {"route": True},
             {"read": "inv-whys-"}, {"read": "inv-root_cause-"}, {"read": "inv-root_category-"},
             {"go": "/"}, {"go": PAGE}, {"read": "inv-whys-"}, {"read": "inv-root_cause-"}]
    page = page_render(app_module, steps=steps)
    first, *after = page["reads"]
    assert first == {"value": "", "hidden": True}                              # empty, and closed until asked for
    assert page["prevented"] == [True, False]                                  # Enter: nothing in a line, a new line in the box
    assert not page["posted"] and page["dialogs"] == 0                         # Enter decided nothing
    assert [x["value"] for x in after] == ["The agent released its own input\nNo rule forbids it", "AGENTS.md has no rule about it",
                                           "instructions", "The agent released its own input\nNo rule forbids it",
                                           "AGENTS.md has no rule about it"]
    assert not any(x["hidden"] for x in after)                                 # the form stays open with its text


def test_the_form_takes_its_lists_from_the_core(app_module):
    """The page holds no list of its own: a category the core adds is offered, in the core's word."""
    fixture = shown("investigation")
    fixture["choices"] = {**fixture["choices"], "root_categories": [*fixture["choices"]["root_categories"], "new-kind"],
                          "whys": {"min": 2, "max": 4}}
    request = {"features": MODULE_ON, "path": PAGE, "responses": {**RESPONSES, "/api/capa/DEV-0001": fixture}, "overview": OVERVIEW, "setup": SETUP, "sessions": [],
               "lang": "en", "steps": [{"click": "Record the investigation"}, {"options": "inv-root_category-"}]}
    proc = subprocess.run([NODE, str(HERE / "render_page.mjs"), str(app_module)], input=json.dumps(request), text=True, encoding="utf-8",
                          capture_output=True, timeout=20)
    page = json.loads(proc.stdout)
    assert page["reads"][0]["options"] == ["", *fixture["choices"]["root_categories"]]      # nothing chosen in advance
    assert any("2 to 4" in w for w in page["words"]), page["words"]


def test_the_overdue_case_offers_the_form_and_shows_no_command_outside_details(app_module):
    item = {"id": "capa:overdue", "key": "capa_overdue", "lane": "later", "state": "overdue", "view": "capa", "args": {"n": 1},
            "title": "1 deviation overdue", "severity": "medium"}
    capa = {**RESPONSES["/api/capa"], "deviations": [{"dev_id": "DEV-0001", "title": "Sample investigation", "state": "open", "severity": "minor",
                                                      "overdue": True, "due": "2026-10-01T09:00:00Z"}]}
    for lang, keys in (("en", ["Record the investigation", "Copy for the agent"]), ("de", ["Untersuchung erfassen", "Für den Agenten kopieren"])):
        request = {"features": MODULE_ON, "path": "/case/capa:overdue", "responses": {**RESPONSES, "/api/capa": capa, "/api/capa/DEV-0001": shown("investigation")},
                   "overview": {**OVERVIEW, "needs": [item]}, "setup": SETUP, "sessions": [], "lang": lang,
                   "steps": [{"click": keys[0]}, {"set": "inv-whys-", "value": "One why"}, {"poll": True}, {"route": True}, {"read": "inv-whys-"}]}
        proc = subprocess.run([NODE, str(HERE / "render_page.mjs"), str(app_module)], input=json.dumps(request), text=True, encoding="utf-8",
                              capture_output=True, timeout=20)
        assert proc.returncode == 0, proc.stderr
        page = json.loads(proc.stdout)
        assert not page["error"] and not page["unexpected"], page
        assert all(key in page["words"] for key in keys), page["words"]
        assert not [word for word in page["words"] if COMMAND.search(word)], lang
        assert page["reads"] == [{"value": "One why", "hidden": False}]


def test_the_plan_form_starts_empty_takes_the_core_lists_and_keeps_typed_text(app_module):
    steps = [{"read": "plan-target-"}, {"click": "Plan a corrective action"}, {"options": "plan-kind-"},
             {"set": "plan-target-", "value": "AGENTS.md"}, {"set": "plan-description-", "value": "Forbid it"},
             {"key": "Enter", "on": "plan-target-"}, {"poll": True}, {"route": True},
             {"read": "plan-target-"}, {"read": "plan-description-"}]
    page = page_render(app_module, steps=steps, state="action")
    first, kinds, *after = page["reads"]
    assert first == {"value": "", "hidden": True} and kinds["options"] == ["", "corrective", "preventive"]
    assert page["prevented"] == [True] and not page["posted"] and page["dialogs"] == 0
    assert [x["value"] for x in after] == ["AGENTS.md", "Forbid it"] and not any(x["hidden"] for x in after)
    assert any("Empty: 20 agent sessions." in w for w in page["words"])      # the core's default window
    assert "Choose…" not in page["words"]                                    # the file dialog is the desktop app's


def test_i_did_it_myself_waits_for_a_changed_file(app_module):
    fixture = shown("planned")
    fixture["actions"] = [{**PLANNED, "current_sha256": H1}]                 # unchanged since the plan
    request = {"features": MODULE_ON, "path": PAGE, "responses": {**RESPONSES, "/api/capa/DEV-0001": fixture}, "overview": OVERVIEW, "setup": SETUP, "sessions": [],
               "lang": "en"}
    proc = subprocess.run([NODE, str(HERE / "render_page.mjs"), str(app_module)], input=json.dumps(request), text=True, encoding="utf-8",
                          capture_output=True, timeout=20)
    page = json.loads(proc.stdout)
    assert "The file is unchanged. Change it first, or let the agent do it." in page["words"]
    assert "You are recorded as the one who implemented it. Another person must approve it." in page["words"]
