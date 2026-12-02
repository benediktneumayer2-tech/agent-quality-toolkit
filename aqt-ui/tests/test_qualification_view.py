"""The qualification case in English and German, for a detector and for an AI reviewer, rendered by the real router in
Node: a waiting run that meets its protocol (Approve this run, Reject this run), one that does not (Reject only), one
the core cannot decide here (its reason, Copy for the agent, Check again), and no run yet (Copy for the agent with the
core's request for that kind, Check again). AQT's records of the run, the protocol's limits beside the measured
numbers, the report only under "Read the report"; nothing that decides has the focus, no command outside Details.
Records › Qualifications shows "run waiting" and opens the case."""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from test_case_frame import SHARED_UI_WORDS
from test_rare_pages_view import COMMAND, OVERVIEW, RESPONSES, SETUP

HERE = Path(__file__).resolve().parent
MODULE_ON = {"quality_module": True}       # these pages belong to the quality process, which is off by default
STATIC = HERE.parent / "src" / "aqt_ui" / "static"
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(not NODE, reason="node is not installed")
TIME = "2026-11-30T09:00:00Z"
HASH = "sha256:" + "1" * 64
SIGNERS = [{"id": "human:demo", "name": "Demo Example", "role": "quality-manager"}]
REPORT = "# Validation report\n\nConclusion: meets‮\n\nRun `aqt-validate qualify` yourself.\n"
CRITERIA = {"detector": [{"id": "C1", "metric": "tpr", "band": "warn", "op": ">=", "bound": "lower", "target_ppm": 500000, "status": "pass",
                          "observed": {"k": 45, "n": 50, "rate_ppm": 900000, "lower1_ppm": 812000, "upper1_ppm": 960000}},
                         {"id": "C2", "metric": "fpr", "band": "hold", "op": "<=", "bound": "upper", "target_ppm": 100000, "status": "pass",
                          "observed": {"k": 1, "n": 200, "rate_ppm": 5000, "lower1_ppm": 0, "upper1_ppm": 27000}}],
            "reviewer": [{"id": "R1", "metric": "detection_rate", "op": ">=", "bound": "lower", "target_ppm": 700000, "status": "pass",
                          "observed": {"k": 18, "n": 20, "rate_ppm": 900000, "lower1_ppm": 717000, "upper1_ppm": 980000}},
                         {"id": "R2", "metric": "kappa", "op": ">=", "bound": "point", "target_ppm": 600000, "status": "pass", "observed_ppm": 810000}]}
SUBJECT = {"detector": "web guard", "reviewer": "code reviewer"}


def run_fixture(kind, *, meets=True, problem=None):
    out = {"subject_id": SUBJECT[kind], "kind": kind, "run_id": "20261130T090000Z-abc123", "folder": "/state/aqt/validate/runs/20261130T090000Z-abc123",
           "run_record": "rec_run", "run_time": TIME, "started_by": {"kind": "agent", "id": "agent:claude-code:s-7"}, "report_record": "rec_report",
           "report_time": TIME, "report_sha256": HASH, "protocol": {"id": f"{kind}-protocol-2026-11", "sha256": "sha256:" + "2" * 64, "file": "protocol.toml"},
           "locked": {"id": f"{kind}-protocol-2026-11", "sha256": "sha256:" + "2" * 64}, "conclusion": "meets" if meets else "does-not-meet",
           "criteria": CRITERIA[kind] if meets else [{**CRITERIA[kind][0], "status": "fail"}], "deviations": [],
           "thresholds_sha256": "sha256:" + "3" * 64 if kind == "detector" else None, "validity_days": 90, "triggers": ["expired"],
           "problem": None, "can_reject": problem is None, "can_approve": problem is None and meets, "report": REPORT, "report_cut": False,
           "valid_until": "2027-02-28T09:00:00Z"}
    if problem:
        out.update(problem=f"the run used protocol x (222222222222), but the protocol locked for {SUBJECT[kind]} now is y (999999999999); "
                           "run the locked protocol again",
                   problem_code="validate.run.other_protocol",
                   problem_args={"protocol": "x", "sha": "222222222222", "subject": SUBJECT[kind], "locked": "y", "locked_sha": "999999999999"},
                   locked={"id": "y", "sha256": "sha256:" + "9" * 64})
    return out


def listing(kind, waiting=None, state="expired"):
    words = "reviewer" if kind == "reviewer" else "detector"
    what = "the qualification of the AI reviewer" if kind == "reviewer" else "the validation of the detector"
    prompt = (f"Please run {what} {{subject}} again under its locked protocol {{protocol}}: aqt-validate {words} run "
              "with that protocol file and the test split, into AQT's runs folder (no --out). Tell me its conclusion when it is done. "
              "Do not qualify it and run no aqt-validate qualify: I decide in AQT.")
    row = {"subject_id": SUBJECT[kind], "kind": kind, "state": "waiting" if waiting and state == "waiting" else state, "decision": "approve",
           "conclusion": "meets", "valid_until": TIME, "days_left": -1, "approver": "human:demo", "approver_name": "Demo Example",
           "record": "rec_q", "time": TIME, "triggers": [], "waiting": waiting["run_id"] if waiting else None, "same_thresholds": None,
           "prompt": prompt.format(subject=SUBJECT[kind], protocol=f"{kind}-protocol-2026-11"), "prompt_code": f"ui.validate.rerun_{words}",
           "prompt_args": {"subject": SUBJECT[kind], "protocol": f"{kind}-protocol-2026-11"}}
    return {"installed": True, "qualifications": [row], "waiting": [waiting] if waiting else [], "signers": SIGNERS,
            "thresholds": {"version": "t1", "calibrated": True, "sha256": "sha256:" + "3" * 64, "path": "/usr/lib/aqt/thresholds.json"}}


# variant: (waiting run or None, the legend of block 4, its keys in English and German)
VARIANTS = {
    "meets": (dict(), "options", ["Approve this run", "Reject this run"], ["Diesen Lauf genehmigen", "Diesen Lauf ablehnen"]),
    "does-not-meet": (dict(meets=False), "options", ["Reject this run"], ["Diesen Lauf ablehnen"]),
    "not-decidable": (dict(problem=True), "todo", ["Copy for the agent", "Check again"], ["Für den Agenten kopieren", "Erneut prüfen"]),
    "no-run": (None, "todo", ["Copy for the agent", "Check again"], ["Für den Agenten kopieren", "Erneut prüfen"]),
}


@pytest.fixture(scope="module")
def app_module(tmp_path_factory):
    folder = tmp_path_factory.mktemp("qualification-render")
    (folder / "package.json").write_text('{"type":"module"}', encoding="utf-8")
    for source in STATIC.glob("*.js"):
        shutil.copyfile(source, folder / source.name)
    app = folder / "app.js"
    code = app.read_text(encoding="utf-8")
    app.write_text(code.rstrip().removesuffix("start();") + "export { S, route };\n", encoding="utf-8")
    return app


def fixture(kind, variant):
    spec, *_ = VARIANTS[variant]
    waiting = run_fixture(kind, **spec) if spec is not None else None
    key = "qualification_waiting" if waiting else "qualification_expired"
    item = {"id": f"qualification:{SUBJECT[kind]}", "key": key, "lane": "later", "state": "waiting:x" if waiting else "expired",
            "args": {"subject": SUBJECT[kind], "kind": kind}}
    return item, {"/api/qualifications": listing(kind, waiting, "waiting" if waiting else "expired")}


@pytest.mark.parametrize("kind", ["detector", "reviewer"])
@pytest.mark.parametrize("variant", sorted(VARIANTS))
def test_the_qualification_case(app_module, kind, variant):
    item, responses = fixture(kind, variant)
    request = {"features": MODULE_ON, "item": item, "overview": {**OVERVIEW, "needs": [item]}, "setup": {"checks": []}, "responses": responses}
    proc = subprocess.run([NODE, str(HERE / "render_case.mjs"), str(app_module)], input=json.dumps(request), text=True, encoding="utf-8",
                          capture_output=True, timeout=15, check=True)
    cases = json.loads(proc.stdout)
    _, options, keys_en, keys_de = VARIANTS[variant]
    legend = {"options": ("Your options", "Deine Optionen"), "todo": ("What to do", "Was zu tun ist")}[options]
    for lang, keys, legends in (("en", keys_en, ["Why it matters", "Evidence"]), ("de", keys_de, ["Warum es wichtig ist", "Nachweise"])):
        rendered = cases[lang]
        assert not rendered["error"] and not rendered["unexpected"], rendered
        sentence, *sections = rendered["heads"]
        assert sentence.endswith(".") and sections == [*legends, legend[lang == "de"]], rendered["heads"]
        assert rendered["focused"] == ["case-sentence"] and rendered["autofocus"] == []
        assert [c for c in rendered["choices"] if c in keys] == keys, rendered["choices"]
        assert not any(("Approve" in c or "genehmigen" in c) for c in rendered["choices"]) or variant == "meets"
        assert "[object Object]" not in rendered["words"]
    en = cases["en"]["words"]
    if variant != "no-run":
        assert "<U+202E>" in "".join(en)                                       # the report as data, hidden characters shown
        assert any("limit ≥ 50 %" in w or "limit ≥ 70 %" in w for w in en), en    # the protocol's limit beside the measured value
    if variant == "not-decidable":
        assert any(w.startswith("the run used protocol x") for w in en)
        assert any(w.startswith("der Lauf nutzte das Protokoll x") for w in cases["de"]["words"])
    prompt = next((w for w in en if w.startswith("Please run the")), "")
    assert f"aqt-validate {kind} run" in prompt and "qualify" in prompt, prompt       # the request for this kind (Details)

    def words(lang):
        return {w.strip() for w in cases[lang]["words"] if w and re.search(r"[a-zA-Z]{2}", w)}
    data = {SUBJECT[kind], "agent:claude-code:s-7", "rec_q", "rec_run", "rec_report", "human:demo", "Demo Example human:demo", "x", "y",
            "C1 · tpr · warn", "C2 · fpr · hold", "R1 · detection_rate", "R2 · kappa", "C1 · tpr · warn", f"{kind}-protocol-2026-11 · 222222222222",
            "20261130T090000Z-abc123", "/state/aqt/validate/runs/20261130T090000Z-abc123", "y · 999999999999", "333333333333",
            "(y)"}
    unchanged = {w for w in words("en") & words("de") if not re.fullmatch(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2} [\w+:-]+", w)}
    assert not {w for w in unchanged - data - SHARED_UI_WORDS if "Validation report" not in w and not re.match(r"[\w-]+-2026-11 · ", w)}, \
        sorted(unchanged - data - SHARED_UI_WORDS)


@pytest.mark.parametrize("kind", ["detector", "reviewer"])
def test_no_command_outside_details_and_the_report_only_when_asked(app_module, kind):
    for variant in VARIANTS:
        item, responses = fixture(kind, variant)
        for lang in ("en", "de"):
            request = {"features": MODULE_ON, "path": f"/case/{item['id']}", "responses": {**RESPONSES, **responses}, "overview": {**OVERVIEW, "needs": [item]},
                       "setup": SETUP, "sessions": [], "lang": lang}
            proc = subprocess.run([NODE, str(HERE / "render_page.mjs"), str(app_module)], input=json.dumps(request), text=True,
                                  encoding="utf-8", capture_output=True, timeout=20)
            assert proc.returncode == 0, proc.stderr
            page = json.loads(proc.stdout)
            assert not page["error"] and not page["unexpected"], page
            assert not [w for w in page["words"] if COMMAND.search(w)], (variant, lang, [w for w in page["words"] if COMMAND.search(w)])
            assert not any("Validation report" in w for w in page["words"])     # the report stays closed until asked for


def test_records_show_a_waiting_run_and_open_its_case(app_module):
    _, responses = fixture("detector", "meets")
    request = {"features": MODULE_ON, "path": "/log/qualifications?item=web%20guard", "responses": {**RESPONSES, **responses}, "overview": OVERVIEW,
               "setup": SETUP, "sessions": [], "lang": "en"}
    proc = subprocess.run([NODE, str(HERE / "render_page.mjs"), str(app_module)], input=json.dumps(request), text=True, encoding="utf-8",
                          capture_output=True, timeout=20)
    page = json.loads(proc.stdout)
    assert page["selected"] == ["web guard"] and "run waiting" in page["words"]
    assert "Open the case" in page["sheet"]
