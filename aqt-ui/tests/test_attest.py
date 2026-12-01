"""A person confirms a manual check in the app ("I checked it: confirm"): the gate case with MANUAL_VERIFY_REQUIRED and
the Checks step of the change page. The record is the one ``aqt-change attest`` writes, under the signer whose key the
passphrase unlocked; it is bound to the plan version shown and the item. An agent's own confirmation of a manual
check leaves the gate MANUAL; the person's clears that reason. A wrong passphrase, a changed plan, a read-only app and
an agent are refused, and nothing is recorded for them."""

import shlex
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import PASSPHRASE, SIGNER, trail_records

from aqt_ui.config import UiConfig
from aqt_ui.guard import Mode

P = "plans/s01.md"
CHECK = "import sys\nprint('1 passed in 0.01s')\nsys.exit(0)\n"
PLAN = f"""---
tracker:
  schema: 1
  kind: sprint
  id: s01
  implementation: demo
  status: planned
aqt:
  paths:
    - src/**
    - tests/**
---

# Demo change

## Outcome

Add a login page.

## Tasks

- [x] [T01] Build the page

## Verification

- [ ] [V01] Unit check passes `$ {shlex.quote(sys.executable)} tests/check.py`
- [ ] [V02] The login page looks right on a phone​

## Completion
"""
AGENT_TEXT = "Looked at it, fine‮"


def git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, text=True)


def as_agent(monkeypatch, agent: bool) -> None:
    from aqt_evidence import AgentContext
    context = AgentContext(True, "claude-code", ["env:TEST"], []) if agent else AgentContext(False)
    monkeypatch.setattr("aqt_change.actors.agent_context", lambda: context)


@pytest.fixture
def attested(trail, signer, env, monkeypatch):
    """A finished change whose manual check V02 an agent confirmed itself: the gate is MANUAL_VERIFY_REQUIRED."""
    from aqt_change import plans, receipts
    from aqt_change.finish import finish
    from aqt_change.ledger import Ledger
    root = env / "project"
    for sub in ("src", "tests", "plans"):
        (root / sub).mkdir(parents=True)
    (root / "src" / "login.py").write_text("PAGE = 'login'\n")
    (root / "tests" / "check.py").write_text(CHECK)
    (root / P).write_text(PLAN)
    (root / ".gitignore").write_text("__pycache__/\n")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(env / "gitconfig"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    git(root, "init", "-q", "-b", "main")
    git(root, "config", "user.email", "dev@example.invalid")
    git(root, "config", "user.name", "Example Dev")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "initial")
    monkeypatch.chdir(root)
    as_agent(monkeypatch, True)
    ledger = Ledger.open(root)
    plans.begin(ledger, P)
    receipts.run(ledger, [], plan_path=P, all_items=True, echo=False)
    receipts.attest(ledger, P, "V02", [], AGENT_TEXT)
    finish(ledger, P, key="s01-finish", summary="login page done")
    as_agent(monkeypatch, False)
    monkeypatch.chdir(env)
    return root


def change_of(client):
    status, data, _ = client.get("/api/change/0/s01?fresh=1")
    assert status == 200, data
    return data


def body(plan, **extra):
    return {"item": "V02", "basis": plan["basis"], "reason": "Checked on my phone", "passphrase": PASSPHRASE,
            "signer_id": SIGNER, **extra}


def receipts_in(trail):
    return [r for r in trail_records(trail) if r["type"] == "change.receipt" and r["action"] == "attest"]


def comparable(record: dict) -> dict:
    """A record without what differs between two writes: ids, times, the trail's chain and observation."""
    out = {k: v for k, v in record.items() if k not in ("id", "time", "chain", "observed", "sig", "tz")}
    out["data"] = {k: v for k, v in record["data"].items() if k != "started"}
    return out


def test_a_persons_confirmation_clears_what_an_agents_left_and_is_the_commands_record(attested, ui_factory, trail, env, monkeypatch):
    client = ui_factory(config=UiConfig(projects=[attested]))
    client.login()
    plan = change_of(client)["plan"]
    assert plan["decision"] == "MANUAL_VERIFY_REQUIRED"
    assert {"code": "manual_item_agent_attested", "item": "V02"}.items() <= next(
        r for r in plan["reasons"] if r["code"] == "manual_item_agent_attested").items()
    v02 = next(r for r in plan["receipts"] if r["item"] == "V02")
    assert v02["manual"] and v02["attested_by"] == "agent" and v02["attest_reason"] == AGENT_TEXT     # data, as written
    steps = {s["id"]: s["state"] for s in change_of(client)["steps"]}
    assert steps["checks"] == "person"
    agents = len(receipts_in(trail))
    status, result, raw = client.post("/api/change/0/s01/attest", body(plan))
    assert status == 200 and result["ok"] and result["record_type"] == "change.receipt", result
    assert PASSPHRASE.encode() not in raw
    after = change_of(client)["plan"]
    assert not any(r["code"] == "manual_item_agent_attested" for r in after["reasons"]), after["reasons"]
    assert next(r for r in after["receipts"] if r["item"] == "V02")["attested_by"] == "human"
    mine = next(r for r in receipts_in(trail) if r["id"] == result["record_id"])
    assert mine["actor"] == {"kind": "human", "id": SIGNER} and mine["meaning"] == "verified" and "signature" not in mine["data"]
    # the same record as `aqt-change attest` by this person, except ids and times
    from aqt_change import receipts
    from aqt_change.ledger import Ledger
    monkeypatch.chdir(attested)
    monkeypatch.setenv("AQT_ACTOR", SIGNER)
    as_agent(monkeypatch, False)
    cli = receipts.attest(Ledger.open(attested), P, "V02", [], "Checked on my phone")
    cli = next(r for r in receipts_in(trail) if r["id"] == cli["id"])
    assert comparable(mine) == comparable(cli)
    assert len(receipts_in(trail)) == agents + 2


def test_a_wrong_passphrase_a_changed_plan_read_only_and_an_agent_record_nothing(attested, ui_factory, trail):
    client = ui_factory(config=UiConfig(projects=[attested]))
    client.login()
    plan = change_of(client)["plan"]
    before = len(receipts_in(trail))
    status, result, raw = client.post("/api/change/0/s01/attest", body(plan, passphrase="wrong-pass-123"))
    assert status == 403 and result["reason_code"] == "auth_failed" and b"wrong-pass-123" not in raw
    assert client.post("/api/change/0/s01/attest", body(plan, basis="sha256:" + "0" * 64))[0] == 409
    assert client.post("/api/change/0/s01/attest", body(plan, reason="  "))[0] == 400
    assert client.post("/api/change/0/s01/attest", body(plan, item="V01"))[0] == 400            # a check with a command
    for refusing in (ui_factory(config=UiConfig(projects=[attested]), mode=Mode(False, "started with --read-only", explicit=True)),
                     ui_factory(config=UiConfig(projects=[attested]), peer=["python3", "claude", "systemd"])):
        refusing.login()
        assert refusing.post("/api/change/0/s01/attest", body(plan))[0] == 403
    assert len(receipts_in(trail)) == before
    assert any(r["type"] == "signoff.refused" for r in trail_records(trail))                  # the agent's attempt
    (attested / P).write_text((attested / P).read_text().replace("looks right on a phone", "looks right on a tablet"))
    assert client.post("/api/change/0/s01/attest", body(plan))[0] == 409                        # the plan changed
    assert len(receipts_in(trail)) == before


# -- the same in WebKitGTK, the engine of the Linux desktop app (attest_webkit.py runs under the system Python) ----------
@pytest.mark.parametrize("lang", ["en", "de"])
def test_confirm_a_manual_check_in_webkit(env, lang):
    import os
    import shutil
    here = Path(__file__).resolve().parent
    python = Path("/usr/bin/python3")
    if not all(shutil.which(tool) for tool in ("xvfb-run", "xauth", "dbus-run-session")) or not python.is_file():
        pytest.skip("WebKitGTK test needs system Python, Xvfb and D-Bus")
    probe = subprocess.run([str(python), "-c", "import gi; gi.require_version('WebKit2', '4.1')"], capture_output=True)
    if probe.returncode:
        pytest.skip("WebKitGTK introspection bindings are missing")
    runner = ["xvfb-run", "-a", "-s", "-screen 0 1024x768x24 -nolisten tcp", "dbus-run-session", "--"]
    result = subprocess.run([*runner, str(python), str(here / "attest_webkit.py"), lang],
                            env=dict(os.environ, GDK_BACKEND="x11", LC_ALL="C", WEBKIT_DISABLE_DMABUF_RENDERER="1", LIBGL_ALWAYS_SOFTWARE="1"),
                            capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stdout + result.stderr
