"""A person approves or rejects a qualification run in the app: ``GET /api/qualifications`` lists the test runs that
wait for a decision (found by aqt-validate in the evidence, their folders in AQT's runs folder), and ``POST
/api/qualifications/decide`` records the ``validate.qualification`` that ``aqt-validate qualify`` records, under the
signer whose key the passphrase unlocked, bound to the report shown. A run that does not meet its protocol is only
rejected; a run of a protocol that is no longer the locked one is not decided here. Real detector runs (aqt-validate's
own synthetic test project), a real trail writer."""

import importlib.util
import json
from datetime import datetime
from pathlib import Path

import pytest
from conftest import PASSPHRASE, SIGNER, trail_records

from aqt_ui.config import UiConfig
from aqt_ui.guard import Mode

ROOT = Path(__file__).resolve().parents[2]
AGENT = {"kind": "agent", "id": "agent:claude-code:s-7", "agent": {"harness": "claude-code", "session": "s-7"}}
NOT_MET = """
[[criteria]]
id = "C1"
metric = "tpr"
band = "warn"
op = ">="
target = 0.999
"""


def validate_fixtures():
    """aqt-validate's synthetic detector project (benign and attack items, a stub detector)."""
    spec = importlib.util.spec_from_file_location("aqt_validate_test_fixtures", ROOT / "aqt-validate" / "tests" / "conftest.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def run(trail, signer, env):
    """make(name, subject, criteria=None): a protocol for the subject, locked by the person, and a test run by an agent
    (as `aqt-validate detector run`), its folder in AQT's runs folder. Returns the run's folder."""
    from aqt_evidence import actor, open_sink
    from aqt_validate import evidence
    from aqt_validate.config import load_config, records, validate_state_dir
    from aqt_validate.detector import run_detector
    from aqt_validate.protocol import load_protocol
    fixtures = validate_fixtures()

    def make(name, subject, *, criteria=None, lock=True):
        path = fixtures.detector_project(env / name, **({"criteria": criteria} if criteria else {}))
        path.write_text(path.read_text().replace('id = "test-detectors"', f'id = "{name}"')
                        .replace('subject = "test detectors"', f'subject = "{subject}"'))
        protocol = load_protocol(path)
        sink = open_sink()
        if lock:
            evidence.emit(sink, evidence.RUN, actor("human", SIGNER), "protocol-locked", reason="criteria agreed",
                          data={"kind": "detector", "protocol": protocol.ref, "subject_id": protocol.subject})
        config = load_config()
        result = run_detector(protocol, split="test", state_dir=validate_state_dir(config), sink=sink, records=records(config),
                              actor=AGENT)
        return result.run_dir
    return make


def body(**extra):
    return {"reason": "Criteria met; report read", "passphrase": PASSPHRASE, "signer_id": SIGNER, **extra}


def listing(client):
    status, data, _ = client.get("/api/qualifications")
    assert status == 200, data
    return data


def waiting_for(data, subject):
    return next(w for w in data["waiting"] if w["subject_id"] == subject)


def decide(client, run, decision="approve", **extra):
    return client.post("/api/qualifications/decide", body(run=run["run_id"], decision=decision,
                                                          report_sha256=run["report_sha256"], **extra))


def qualifications_in(trail):
    return [r for r in trail_records(trail) if r["type"] == "validate.qualification"]


def needs(client):
    return {n["id"]: n["key"] for n in client.get("/api/overview")[1]["needs"] if n["view"] == "qualifications"}


def test_a_waiting_run_is_approved_as_the_command_does_and_another_rejected(run, ui_factory, trail, monkeypatch):
    folder_a = run("guard-a", "web guard A")
    run("guard-b", "web guard B")
    client = ui_factory(config=UiConfig(quality_module=True, qualification_warn_days=7))         # 30 days of validity are not "expiring"
    client.login()
    data = listing(client)
    a, b = waiting_for(data, "web guard A"), waiting_for(data, "web guard B")
    assert a["run_id"] == folder_a.name and a["can_approve"] and a["can_reject"] and a["conclusion"] == "meets"
    assert a["started_by"]["id"] == AGENT["id"] and a["protocol"]["id"] == "guard-a" and a["locked"]["sha256"] == a["protocol"]["sha256"]
    assert a["criteria"] and a["report"].startswith("#") and a["report_sha256"].startswith("sha256:")
    rows = {r["subject_id"]: r for r in data["qualifications"]}
    assert rows["web guard A"]["state"] == "waiting" and rows["web guard A"]["waiting"] == a["run_id"]
    assert rows["web guard A"]["prompt_code"] == "ui.validate.rerun_detector"
    assert needs(client) == {"qualification:web guard A": "qualification_waiting", "qualification:web guard B": "qualification_waiting"}

    status, result, raw = decide(client, a)
    assert status == 200 and result["record_type"] == "validate.qualification" and PASSPHRASE.encode() not in raw, result
    mine = next(r for r in qualifications_in(trail) if r["id"] == result["record_id"])
    assert mine["actor"] == {"kind": "human", "id": SIGNER} and mine["meaning"] == "approved" and "signature" not in mine["data"]
    days = (datetime.fromisoformat(mine["data"]["valid_until"].replace("Z", "+00:00"))
            - datetime.fromisoformat(mine["data"]["valid_from"].replace("Z", "+00:00"))).days
    assert days == 30                                                           # the protocol's validity
    # the same record as `aqt-validate qualify --approve` by this person on the same run, except ids and times
    from aqt_validate import cli
    monkeypatch.setattr("aqt_validate.decisions.require_human", lambda **kw: None)      # the person at a terminal
    monkeypatch.setenv("AQT_ACTOR", SIGNER)
    assert cli.main(["qualify", str(folder_a), "--approve", "--reason", "Criteria met; report read"]) == 0
    command = qualifications_in(trail)[-1]
    drop = ("id", "time", "chain", "observed", "sig")
    same = lambda r: {**{k: v for k, v in r.items() if k not in drop},                          # noqa: E731
                      "data": {k: v for k, v in r["data"].items() if k not in ("valid_from", "valid_until")}}
    assert same(mine) == same(command)

    data = listing(client)
    rows = {r["subject_id"]: r for r in data["qualifications"]}
    assert rows["web guard A"]["state"] == "valid" and not rows["web guard A"]["waiting"]
    assert [w["subject_id"] for w in data["waiting"]] == ["web guard B"]
    assert "qualification:web guard A" not in needs(client)                    # the case left its lane

    status, result, _ = decide(client, waiting_for(data, "web guard B"), "reject", reason="Not the thresholds we use")
    assert status == 200 and qualifications_in(trail)[-1]["action"] == "reject", result
    rows = {r["subject_id"]: r for r in listing(client)["qualifications"]}
    assert rows["web guard B"]["state"] == "rejected" and needs(client) == {}


def test_a_changed_run_a_newer_run_a_run_that_does_not_meet_and_another_locked_protocol(run, ui_factory, trail):
    folder = run("guard-a", "web guard A")
    client = ui_factory(quality_module=True)
    client.login()
    shown = waiting_for(listing(client), "web guard A")
    report = folder / "report.md"
    original = report.read_bytes()
    report.write_bytes(original + b"\n<!-- edited after it was shown -->\n")
    assert decide(client, shown)[0] == 409                                     # the report shown is not the run's now
    report.write_bytes(original)
    run("guard-a2", "web guard A")                                             # a newer run of the same subject
    assert decide(client, shown)[0] == 409
    assert qualifications_in(trail) == []

    run("strict", "web guard C", criteria=NOT_MET)                             # does not meet its protocol
    strict = waiting_for(listing(client), "web guard C")
    assert strict["conclusion"] != "meets" and not strict["can_approve"] and strict["can_reject"]
    status, result, _ = decide(client, strict)
    assert status == 400 and result["message_code"] == "ui.validate.only_reject", result
    assert decide(client, strict, "reject", reason="Does not meet C1")[0] == 200

    # another protocol locked for the subject since the run: no decision, the core's reason
    from aqt_evidence import actor, open_sink
    from aqt_validate import evidence
    evidence.emit(open_sink(), evidence.RUN, actor("human", SIGNER), "protocol-locked", reason="new criteria",
                  data={"kind": "detector", "subject_id": "web guard A", "protocol": {"id": "guard-a3", "sha256": "sha256:" + "9" * 64}})
    newest = waiting_for(listing(client), "web guard A")
    assert not newest["can_approve"] and not newest["can_reject"] and newest["problem_code"] == "validate.run.other_protocol"
    for decision in ("approve", "reject"):
        status, result, _ = decide(client, newest, decision)
        assert status == 400 and result["message_code"] == "validate.run.other_protocol", result
    assert [r["action"] for r in qualifications_in(trail)] == ["reject"]


def test_a_wrong_passphrase_read_only_and_an_agent_record_no_decision(run, ui_factory, trail):
    run("guard-a", "web guard A")
    client = ui_factory(quality_module=True)
    client.login()
    shown = waiting_for(listing(client), "web guard A")
    status, result, raw = decide(client, shown, passphrase="wrong-pass-123")
    assert status == 403 and result["reason_code"] == "auth_failed" and b"wrong-pass-123" not in raw
    assert decide(client, shown, reason=" ")[0] == 400
    for refusing in (ui_factory(quality_module=True, mode=Mode(False, "started with --read-only", explicit=True)),
                     ui_factory(quality_module=True, peer=["curl", "bash", "claude", "systemd"])):
        refusing.login()
        assert decide(refusing, shown)[0] == 403
    refused = [r for r in trail_records(trail) if r["type"] == "validate.refused"]
    assert refused and refused[-1]["data"]["attempted_action"] == "qualify" and "process:claude" in refused[-1]["data"]["agent_markers"]
    assert qualifications_in(trail) == []
    assert json.dumps(listing(client)["waiting"][0]["run_id"]) == json.dumps(shown["run_id"])


# -- the same decision in WebKitGTK, the engine of the Linux desktop app (qualify_webkit.py runs under the system Python) --
@pytest.mark.parametrize("lang", ["en", "de"])
def test_approve_a_qualification_run_in_webkit(env, lang):
    import os
    import shutil
    import subprocess
    here = Path(__file__).resolve().parent
    python = Path("/usr/bin/python3")
    if not all(shutil.which(tool) for tool in ("xvfb-run", "xauth", "dbus-run-session")) or not python.is_file():
        pytest.skip("WebKitGTK test needs system Python, Xvfb and D-Bus")
    probe = subprocess.run([str(python), "-c", "import gi; gi.require_version('WebKit2', '4.1')"], capture_output=True)
    if probe.returncode:
        pytest.skip("WebKitGTK introspection bindings are missing")
    runner = ["xvfb-run", "-a", "-s", "-screen 0 1024x768x24 -nolisten tcp", "dbus-run-session", "--"]
    result = subprocess.run([*runner, str(python), str(here / "qualify_webkit.py"), lang],
                            env=dict(os.environ, GDK_BACKEND="x11", LC_ALL="C", WEBKIT_DISABLE_DMABUF_RENDERER="1", LIBGL_ALWAYS_SOFTWARE="1"),
                            capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stdout + result.stderr
