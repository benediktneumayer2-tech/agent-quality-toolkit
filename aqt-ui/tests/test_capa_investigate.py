"""A person records a deviation's investigation in the app: ``POST /api/capa/<dev>/investigate``. The record is the one
``aqt-capa investigate`` writes, under the signer whose key the passphrase unlocked (it carries no signature, as on the
command line); it is bound to the deviation's version as shown. Then the overdue case is gone and a noncritical
deviation can be closed without a corrective action. A wrong passphrase, a stale version, an input outside aqt-capa's
rules, a read-only app and an agent record no investigation."""

import json

import pytest
from conftest import PASSPHRASE, SIGNER, trail_records

from aqt_ui.guard import Mode

AGENT_PEER = ["curl", "bash", "claude", "systemd"]
INVESTIGATION = {"whys": ["The agent tried to release its own held input", "Nothing in its rules says it may not"],
                 "factors": [{"category": "method", "text": "No rule in AGENTS.md"}],
                 "root_cause": "AGENTS.md has no rule about quarantine decisions", "root_category": "instructions"}


@pytest.fixture
def overdue(trail, signer, env):
    """Two candidates from two refused attempts; every deviation is due at once, so an accepted one is overdue.
    aqt-capa's identity is the signer's (as a person who uses the command would set it up)."""
    from aqt_capa import Capa, load_config
    from aqt_evidence import AgentContext, actor, new_record, open_sink
    config = env / "config" / "aqt"
    config.mkdir(parents=True, exist_ok=True)
    (config / "capa.toml").write_text(f'[identity]\nid = "{SIGNER}"\nrole = "quality-manager"\ndisplay = "Quinn Test"\n\n'
                                      "[due_days]\ncritical = 0\nmajor = 0\nminor = 0\n")
    sink = open_sink()
    for attempted in ("release", "trust-source"):
        sink.append(new_record("quarantine.refused", actor("agent", "agent:test:worker-1"), "refused",
                               data={"attempted_action": attempted, "reason_code": "agent_context",
                                     "agent_markers": ["process:claude"]}))
    capa = Capa(load_config(), guard=lambda: AgentContext(False), context=lambda: AgentContext(False))
    capa.scan()
    return [c["candidate_id"] for c in capa.candidates()]


def body(**extra):
    return {"reason": "A real deviation", "passphrase": PASSPHRASE, "signer_id": SIGNER, **extra}


def accept(client, candidate):
    status, result, _ = client.post(f"/api/capa/candidates/{candidate}/accept", body())
    assert status == 200 and result["ok"], result
    return result["dev_id"]


def investigations(trail):
    return [r for r in trail_records(trail) if r["type"] == "capa.investigation"]


def comparable(record: dict, dev_id: str) -> dict:
    """A record without what differs between two writes: ids (the deviation's too), times, the trail's chain and
    observation."""
    out = {k: v for k, v in record.items() if k not in ("id", "time", "chain", "observed", "sig")}
    return json.loads(json.dumps(out).replace(dev_id, "DEV-x"))


def test_record_the_investigation_in_the_app_as_the_command_does(overdue, ui_factory, trail, monkeypatch):
    first, second = overdue
    client = ui_factory(quality_module=True)
    client.login()
    dev = accept(client, first)
    status, shown, _ = client.get(f"/api/capa/{dev}")
    assert status == 200 and shown["deviation"]["state"] == "open" and shown["investigation_status"] is None
    assert [s["state"] for s in shown["steps"]] == ["person", "open", "open", "open", "open"]
    assert shown["steps"][0]["current"] and shown["choices"]["whys"] == {"min": 1, "max": 5}
    assert "instructions" in shown["choices"]["root_categories"] and "method" in shown["choices"]["factor_categories"]
    event = shown["event"]                      # AQT's own records of what happened
    assert event["rule"] == "refused" and event["source_record"].startswith("rec_") and event["candidate"] == first
    _, overview, _ = client.get("/api/overview")
    assert any(n["key"] == "capa_overdue" for n in overview["needs"])

    status, result, raw = client.post(f"/api/capa/{dev}/investigate", body(version=shown["version"], **INVESTIGATION, reason=""))
    assert status == 200 and result["ok"] and result["record_type"] == "capa.investigation", result
    assert result["action"] == "recorded" and result["message_code"] == "ui.capa.investigation_recorded"
    assert PASSPHRASE.encode() not in raw
    mine = next(r for r in investigations(trail) if r["id"] == result["record_id"])
    assert mine["actor"] == {"kind": "human", "id": SIGNER, "role": "quality-manager", "display": "Quinn Test"}
    assert "signature" not in mine["data"] and "reason" not in mine

    # the same record as `aqt-capa investigate` by this person on the other deviation, except ids and times
    from aqt_capa import cli
    from aqt_evidence import AgentContext
    other = accept(client, second)
    monkeypatch.setattr("aqt_capa.capa.default_guard", lambda: AgentContext(False))        # the person at a terminal
    argv = ["investigate", other, "--root-cause", INVESTIGATION["root_cause"], "--root-category", "instructions",
            "--factor", "method:No rule in AGENTS.md"] + [x for why in INVESTIGATION["whys"] for x in ("--why", why)]
    assert cli.main(argv) == 0
    command = next(r for r in investigations(trail) if r["data"]["dev_id"] == other)
    assert comparable(mine, dev) == comparable(command, other)

    shown = client.get(f"/api/capa/{dev}")[1]
    assert shown["deviation"]["state"] == "investigated" and shown["investigation_status"] == "recorded"
    assert shown["investigation"]["root_cause"] == INVESTIGATION["root_cause"]
    assert [s["state"] for s in shown["steps"]] == ["done", "person", "open", "open", "open"]
    assert shown["can_close_without_action"] is True
    _, overview, _ = client.get("/api/overview")
    assert not any(n["key"] == "capa_overdue" for n in overview["needs"])           # both are investigated now

    # a noncritical deviation without an action can now be closed with a justification
    status, result, _ = client.post(f"/api/capa/{dev}/close", body(version=shown["version"], no_action=True,
                                                                  reason="A one-off; the rule exists elsewhere"))
    assert status == 200 and result["record_type"] == "capa.closure", result
    closed = client.get(f"/api/capa/{dev}")[1]
    assert [s["state"] for s in closed["steps"]] == ["done", "skipped", "skipped", "skipped", "done"]
    assert not any(s["current"] for s in closed["steps"])


def test_a_wrong_passphrase_a_stale_version_a_wrong_input_read_only_and_an_agent_record_nothing(overdue, ui_factory, trail):
    client = ui_factory(quality_module=True)
    client.login()
    dev = accept(client, overdue[0])
    shown = client.get(f"/api/capa/{dev}")[1]
    path = f"/api/capa/{dev}/investigate"
    request = body(version=shown["version"], **INVESTIGATION)

    status, result, raw = client.post(path, {**request, "passphrase": "wrong-pass-123"})
    assert status == 403 and result["reason_code"] == "auth_failed" and b"wrong-pass-123" not in raw
    assert trail_records(trail)[-1]["type"] == "signoff.auth.failed"
    status, result, _ = client.post(path, {**request, "version": "rec_old"})
    assert status == 409 and result["message_code"] == "ui.capa.deviation_changed", result
    for change, field in (({"root_category": "weather"}, "root_category"), ({"whys": []}, "whys"),
                          ({"root_cause": " "}, "root_cause"), ({"factors": [{"category": "luck", "text": "x"}]}, "factors")):
        status, result, _ = client.post(path, {**request, **change})
        assert status == 400 and result["field"] == field and result["message_code"].startswith("capa.error."), result
    for refusing in (ui_factory(quality_module=True, mode=Mode(False, "started with --read-only", explicit=True)), ui_factory(quality_module=True, peer=AGENT_PEER)):
        refusing.login()
        assert refusing.post(path, request)[0] == 403
    refusal = [r for r in trail_records(trail) if r["type"] == "capa.refused"][-1]
    assert refusal["data"]["attempted_action"] == "investigation.record" and "process:claude" in refusal["data"]["agent_markers"]
    assert investigations(trail) == []
    assert client.get(f"/api/capa/{dev}")[1]["deviation"]["state"] == "open"

    # another record about the deviation since it was shown (an agent's draft): the version moved on
    from aqt_capa import Capa, load_config
    from aqt_evidence import AgentContext
    Capa(load_config(), guard=lambda: AgentContext(False), context=lambda: AgentContext(True, "test", ["env:TEST"], [])).investigate(
        dev, whys=["a draft"], factors=[], root_cause="draft", root_category="tool", draft=True)
    assert client.post(path, request)[0] == 409
    shown = client.get(f"/api/capa/{dev}")[1]
    assert shown["investigation_status"] == "draft" and shown["investigation"] is None     # a draft is not the investigation
    assert client.post(path, body(version=shown["version"], **INVESTIGATION))[0] == 200


# -- the same flow in WebKitGTK, the engine of the Linux desktop app (capa_webkit.py runs under the system Python) -------
@pytest.mark.parametrize("lang", ["en", "de"])
def test_accept_investigate_and_close_without_an_action_in_webkit(env, lang):
    import os
    import shutil
    import subprocess
    from pathlib import Path
    here = Path(__file__).resolve().parent
    python = Path("/usr/bin/python3")
    if not all(shutil.which(tool) for tool in ("xvfb-run", "xauth", "dbus-run-session")) or not python.is_file():
        pytest.skip("WebKitGTK test needs system Python, Xvfb and D-Bus")
    probe = subprocess.run([str(python), "-c", "import gi; gi.require_version('WebKit2', '4.1')"], capture_output=True)
    if probe.returncode:
        pytest.skip("WebKitGTK introspection bindings are missing")
    runner = ["xvfb-run", "-a", "-s", "-screen 0 1024x768x24 -nolisten tcp", "dbus-run-session", "--"]
    result = subprocess.run([*runner, str(python), str(here / "capa_webkit.py"), lang],
                            env=dict(os.environ, GDK_BACKEND="x11", LC_ALL="C", WEBKIT_DISABLE_DMABUF_RENDERER="1", LIBGL_ALWAYS_SOFTWARE="1"),
                            capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize(("dev_state", "action", "expected"), [
    ("open", None, ["person", "open", "open", "open", "open"]),
    ("investigated", None, ["done", "person", "open", "open", "open"]),
    ("actions", {"state": "planned"}, ["done", "evidence", "open", "open", "open"]),
    ("actions", {"state": "implemented"}, ["done", "done", "person", "open", "open"]),
    ("actions", {"state": "implemented", "implementer": "human:qm"}, ["done", "done", "person", "open", "open"]),
    ("actions", {"state": "implemented", "approved": True, "result": "pending"}, ["done", "done", "done", "evidence", "open"]),
    ("actions", {"state": "implemented", "approved": True, "result": "not-effective"}, ["done", "done", "done", "person", "open"]),
    ("actions", {"state": "approved", "approved": True, "result": "effective"}, ["done", "done", "done", "done", "person"]),
    ("closed", {"state": "approved", "approved": True, "result": "effective"}, ["done"] * 5),
    ("closed", {"state": "cancelled"}, ["done", "skipped", "skipped", "skipped", "done"]),
])
def test_the_five_steps_of_a_deviation(dev_state, action, expected):
    from aqt_ui.views.capa import steps
    actions = [] if action is None else [{"state": action["state"], "approval": {"approved": action.get("approved", False)},
                                          "effect": {"result": action.get("result")},
                                          "implementer": action.get("implementer", "agent:claude-code:s-1")}]
    got = steps({"deviation": {"state": dev_state}, "actions": actions})
    assert [s["state"] for s in got] == expected
    current = [s["id"] for s in got if s["current"]]
    waiting = [s["id"] for s in got if s["state"] in ("person", "other", "evidence")]
    assert current == waiting[:1]                       # the first step that waits is the current one
