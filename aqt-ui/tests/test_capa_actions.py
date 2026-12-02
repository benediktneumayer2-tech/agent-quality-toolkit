"""A deviation's corrective action in the app, from its plan to the closure, with the records of ``aqt-capa action``:
plan (``POST /api/capa/<dev>/actions``), the change recorded by the agent with its own command or by a person who made
it ("I did it myself", ``POST /api/capa/actions/<id>/implement``, bound to the file's content shown), cancel with a
reason (``.../cancel``), approval by another person (an aqt-signoff signature) and close. Every decision about the
deviation is bound to its version, which also moves with an approval's signature."""

import json
from datetime import timedelta

import pytest
from conftest import PASSPHRASE, SIGNER, trail_records

from aqt_ui.guard import Mode

RULES = "# Agent rules\n"
FIXED = "# Agent rules\n- Never decide a quarantine case yourself.\n"


@pytest.fixture
def investigated(trail, signer, env):
    """A deviation with its investigation recorded; aqt-capa's identity is the signer's and its project root holds the
    agents' AGENTS.md. Returns (client factory, dev id, project root)."""
    from aqt_evidence import actor, new_record, open_sink
    root = env / "agents"
    root.mkdir()
    (root / "AGENTS.md").write_text(RULES)
    config = env / "config" / "aqt"
    config.mkdir(parents=True, exist_ok=True)
    (config / "capa.toml").write_text(f'[identity]\nid = "{SIGNER}"\nrole = "quality-manager"\ndisplay = "Quinn Test"\n\n'
                                      f"[project]\nroot = '{root}'\n")          # literal: Windows paths
    sink = open_sink()
    for attempted in ("release", "trust-source"):
        sink.append(new_record("quarantine.refused", actor("agent", "agent:test:worker-1"), "refused",
                               data={"attempted_action": attempted, "reason_code": "agent_context",
                                     "agent_markers": ["process:claude"]}))
    capa = person()
    capa.scan()
    devs = [capa.accept(c["candidate_id"], reason="A real one")["data"]["dev_id"] for c in capa.candidates()]
    for dev in devs:
        capa.investigate(dev, whys=["No rule"], factors=[], root_cause="AGENTS.md has no rule", root_category="instructions")
    return devs, root


def person():
    from aqt_capa import Capa, load_config
    from aqt_evidence import AgentContext
    return Capa(load_config(), guard=lambda: AgentContext(False), context=lambda: AgentContext(False))


def agent():
    """aqt-capa as the agent runs it: its own command, in its session (the agent check names it)."""
    from aqt_capa import Capa, load_config
    from aqt_evidence import AgentContext
    return Capa(load_config(), guard=lambda: AgentContext(False),
                context=lambda: AgentContext(True, "claude-code", ["env:CLAUDECODE"], []))


def body(**extra):
    return {"passphrase": PASSPHRASE, "signer_id": SIGNER, **extra}


def shown(client, dev):
    status, data, _ = client.get(f"/api/capa/{dev}")
    assert status == 200, data
    return data


def states(data):
    return [s["state"] for s in data["steps"]]


def comparable(record: dict, *ids: str) -> dict:
    text = json.dumps({k: v for k, v in record.items() if k not in ("id", "time", "chain", "observed", "sig")})
    for n, ref in enumerate(ids):
        text = text.replace(ref, f"ID-{n}")
    return json.loads(text)


def plan(client, dev, version, **extra):
    request = {**body(version=version, kind="corrective", target="AGENTS.md", description="Forbid deciding quarantine cases"),
               **extra}
    return client.post(f"/api/capa/{dev}/actions", request)


def test_plan_agent_implements_person_approves_window_passes_close(investigated, ui_factory, trail, monkeypatch):
    (dev, other), root = investigated
    client = ui_factory(quality_module=True)
    client.login()
    data = shown(client, dev)
    assert states(data) == ["done", "person", "open", "open", "open"]
    assert data["choices"]["kinds"] == ["corrective", "preventive"] and data["choices"]["window"] == {"sessions": 20}
    assert data["project_root"] == str(root)

    status, result, raw = plan(client, dev, data["version"], window_days=1)
    assert status == 200 and result["record_type"] == "capa.action" and PASSPHRASE.encode() not in raw, result
    action = result["action_id"]
    mine = next(r for r in trail_records(trail) if r["id"] == result["record_id"])
    assert mine["action"] == "planned" and mine["actor"]["id"] == SIGNER and "reason" not in mine
    # the same record as `aqt-capa action plan` by this person, except ids and times
    from aqt_capa import cli
    from aqt_evidence import AgentContext
    monkeypatch.setattr("aqt_capa.capa.default_guard", lambda: AgentContext(False))
    monkeypatch.setattr("aqt_capa.capa.detect_agent_context", lambda: AgentContext(False))
    assert cli.main(["action", "plan", other, "--kind", "corrective", "--target", "AGENTS.md", "--description",
                     "Forbid deciding quarantine cases", "--window-days", "1"]) == 0
    command = next(r for r in trail_records(trail) if r["type"] == "capa.action" and r["data"]["dev_id"] == other)
    assert comparable(mine, dev, action) == comparable(command, other, command["data"]["action_id"])

    data = shown(client, dev)
    assert states(data) == ["done", "evidence", "open", "open", "open"]
    planned = data["actions"][0]
    assert planned["state"] == "planned" and planned["current_sha256"] == planned["before_sha256"]

    (root / "AGENTS.md").write_text(FIXED)                                       # the agent makes the change ...
    recorded = agent().implement(action)                                          # ... and records it itself
    assert recorded["actor"]["kind"] == "agent" and recorded["actor"]["id"].startswith("agent:claude-code")
    data = shown(client, dev)
    assert states(data) == ["done", "done", "person", "open", "open"]
    implemented = data["actions"][0]
    assert implemented["implementer"].startswith("agent:") and implemented["approval"]["status"] == "awaiting-approval"

    before = data["version"]
    status, result, _ = client.post(f"/api/capa/actions/{action}/approve",
                                    body(reason="The rule is clear", expected_hash=implemented["implemented_hash"]))
    assert status == 200 and result["record_type"] == "signoff.signature", result
    data = shown(client, dev)
    assert data["version"] != before                                              # the signature moves the version
    assert states(data) == ["done", "done", "done", "evidence", "open"]
    assert client.post(f"/api/capa/{dev}/close", body(reason="Effective", version=before))[0] == 409
    status, result, _ = client.post(f"/api/capa/{dev}/close", body(reason="Too early", version=data["version"]))
    assert status == 400 and "pending" in result["message"]                     # the window has not passed

    from aqt_capa import util
    later = util.now() + timedelta(days=2)
    monkeypatch.setattr("aqt_capa.capa.utc_now", lambda: later)                  # the core's clock, two days on
    data = shown(client, dev)
    assert data["actions"][0]["effect"]["result"] == "effective"
    assert states(data) == ["done", "done", "done", "done", "person"]
    status, result, _ = client.post(f"/api/capa/{dev}/close", body(reason="No recurrence in the window", version=data["version"]))
    assert status == 200 and result["record_type"] == "capa.closure", result
    assert states(shown(client, dev)) == ["done"] * 5


def test_cancel_a_changed_file_refuses_approval_and_not_effective_leads_to_a_further_plan(investigated, ui_factory, trail):
    (dev, other), root = investigated
    client = ui_factory(quality_module=True)
    client.login()
    status, result, _ = plan(client, dev, shown(client, dev)["version"])
    first = result["action_id"]
    version = shown(client, dev)["version"]
    path = f"/api/capa/actions/{first}/cancel"
    assert client.post(path, body(reason=" ", version=version))[0] == 400
    assert client.post(path, body(reason="Wrong file", version="rec_old"))[0] == 409
    status, result, _ = client.post(path, body(reason="Wrong file", version=version))
    assert status == 200 and next(r for r in trail_records(trail) if r["id"] == result["record_id"])["action"] == "cancelled"
    data = shown(client, dev)
    assert data["actions"][0]["state"] == "cancelled" and states(data) == ["done", "person", "open", "open", "open"]

    second = plan(client, dev, data["version"])[1]["action_id"]
    (root / "AGENTS.md").write_text(FIXED)
    agent().implement(second)
    (root / "AGENTS.md").write_text(FIXED + "- and something unreviewed\n")     # changed after the implementation
    data = shown(client, dev)
    assert data["actions"][-1]["verify"] == "changed-since-approval"
    assert states(data) == ["done", "person", "open", "open", "open"]             # record the implementation again
    status, result, _ = client.post(f"/api/capa/actions/{second}/approve",
                                    body(reason="ok", expected_hash=data["actions"][-1]["implemented_hash"]))
    assert status == 400 and result["message_code"] == "ui.capa.target_changed", result
    agent().implement(second)                                                    # the agent records the new content
    data = shown(client, dev)
    status, _, _ = client.post(f"/api/capa/actions/{second}/approve",
                               body(reason="ok", expected_hash=data["actions"][-1]["implemented_hash"]))
    assert status == 200
    assert client.post(f"/api/capa/actions/{second}/approve",
                       body(reason="again", expected_hash=data["actions"][-1]["implemented_hash"]))[0] == 409

    # a recurrence after the approval: not effective, and a further plan is the next step
    person().new_deviation(title="It happened again", description=None, severity="minor", category=data["deviation"]["category"])
    data = shown(client, dev)
    assert data["actions"][-1]["effect"]["result"] == "not-effective" and states(data) == ["done", "done", "done", "person", "open"]
    status, result, _ = plan(client, dev, data["version"], description="Also block the release command")
    assert status == 200 and result["action_id"].endswith("-3")
    assert states(shown(client, dev)) == ["done", "evidence", "open", "open", "open"]


def test_the_only_person_can_approve_their_implementation(investigated, ui_factory, trail, env):
    (dev, _), root = investigated
    client = ui_factory(quality_module=True)
    client.login()
    action = plan(client, dev, shown(client, dev)["version"])[1]["action_id"]
    data = shown(client, dev)
    path = f"/api/capa/actions/{action}/implement"
    unchanged = data["actions"][0]["current_sha256"]
    done = {"reason": "I added the rule myself"}
    assert client.post(path, body(expected_sha256=unchanged, version=data["version"], reason=""))[0] == 400
    status, result, _ = client.post(path, body(expected_sha256=unchanged, version=data["version"], **done))
    assert status == 400                                                          # nothing changed since the plan
    (root / "AGENTS.md").write_text(FIXED)
    data = shown(client, dev)
    content = data["actions"][0]["current_sha256"]
    assert content != unchanged
    assert client.post(path, body(expected_sha256=unchanged, version=data["version"], **done))[0] == 409   # not shown
    (root / "AGENTS.md").write_text(FIXED + "- edited meanwhile\n")
    assert client.post(path, body(expected_sha256=content, version=data["version"], **done))[0] == 409     # changed
    (root / "AGENTS.md").write_text(FIXED)
    status, result, raw = client.post(path, body(expected_sha256=content, version=data["version"], **done))
    assert status == 200 and PASSPHRASE.encode() not in raw, result
    record = next(r for r in trail_records(trail) if r["id"] == result["record_id"])
    assert record["action"] == "implemented" and record["actor"]["id"] == SIGNER and record["reason"] == done["reason"]
    assert record["data"]["target"]["after_sha256"] == content
    data = shown(client, dev)
    implemented = data["actions"][0]
    assert implemented["implementer"] == SIGNER and [s["id"] for s in data["signers"]] == [SIGNER]   # the only person
    assert states(data) == ["done", "done", "person", "open", "open"]
    path = f"/api/capa/actions/{action}/approve"
    approval = body(reason="Checked the rule", expected_hash=implemented["implemented_hash"])
    config = env / "config/aqt/capa.toml"
    original = config.read_text()
    config.write_text(original + "\n[approval]\nallow_self_approval = false\n")
    assert states(shown(client, dev)) == ["done", "done", "other", "open", "open"]
    status, result, _ = client.post(path, approval)
    assert status == 400 and result["message_code"] == "ui.capa.own_implementation", result
    assert not [r for r in trail_records(trail) if r["type"] == "signoff.signature"]
    config.write_text(original)
    status, result, _ = client.post(path, approval)
    assert status == 200 and result["record_type"] == "signoff.signature", result
    assert shown(client, dev)["actions"][0]["approval"]["by"] == SIGNER


def test_plan_errors_name_their_field_and_refusals_record_nothing(investigated, ui_factory, trail):
    (dev, _), _root = investigated
    client = ui_factory(quality_module=True)
    client.login()
    version = shown(client, dev)["version"]
    for change, field in (({"kind": "repair"}, "kind"), ({"target": "../outside.md"}, "target"), ({"description": ""}, "description"),
                          ({"window_days": -2}, "window_days"), ({"window_sessions": "x"}, "window_sessions")):
        status, result, _ = plan(client, dev, version, **change)
        assert status == 400 and result["field"] == field, (change, result)
    status, result, raw = plan(client, dev, version, passphrase="wrong-pass-123")
    assert status == 403 and result["reason_code"] == "auth_failed" and b"wrong-pass-123" not in raw
    assert plan(client, dev, "rec_old")[0] == 409
    for refusing in (ui_factory(quality_module=True, mode=Mode(False, "started with --read-only", explicit=True)),
                     ui_factory(quality_module=True, peer=["curl", "bash", "claude", "systemd"])):
        refusing.login()
        assert plan(refusing, dev, version)[0] == 403
    assert [r["data"]["attempted_action"] for r in trail_records(trail) if r["type"] == "capa.refused"][-1] == "action.plan"
    assert not [r for r in trail_records(trail) if r["type"] == "capa.action"]
