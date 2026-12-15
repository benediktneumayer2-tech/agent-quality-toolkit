"""The desktop app's setup routes in the core (aqt-ui ``Core.handle``): onboarding, Settings and Projects run
aqt-cli's own checks and steps. Here because they need aqt-cli and aqt-ui together; every test has its own
HOME and XDG folders and a fake ``systemctl --user`` (conftest.env)."""

import json
import os
import shlex
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest
from aqt_evidence import platform
from aqt_signoff.settings import load_settings
from aqt_trail.config import load_config
from aqt_trail.state import init_state, open_writer

from aqt_cli import checks, cli, project
from aqt_ui.config import UiConfig
from aqt_ui.core import Core
from aqt_ui.guard import Guard, Mode
from conftest import LINUX_SYSTEMD, PASSPHRASE

APP = ["aqt-desktop", "gnome-shell", "systemd"]          # the process that started the core: the app
AGENT = ["bash", "claude", "gnome-terminal-server", "systemd"]


def core_for(mode=None, parent=APP):
    mode = mode or Mode(True)
    lines: list[str] = []
    core = Core(UiConfig(), mode, Guard(mode, environ={}, peer_lookup=lambda _c, _s: parent), log=lines.append)
    core.log_lines = lines
    return core


def get(core, route, **query):
    response = core.handle("GET", route, {k: str(v) for k, v in query.items()})
    return response.status, response.body


def post(core, path, body):
    response = core.handle("POST", path, {}, dict(body))
    return response.status, response.body


def enrol_body(**kw):
    return {"name": "Alice Example", "role": "quality-manager", "signer_id": "human:alice-example",
            "passphrase": PASSPHRASE, **kw}


def test_project_init_refuses_the_same_protected_folder_as_connect(capsys):
    from aqt_cli.cli import main

    home = Path.home()
    status, answer = post(core_for(), "/api/projects/connect", {"path": str(home), "items": ["claude.hooks"]})
    assert status == 400 and not answer["ok"]
    assert main(["project", "init", str(home), "--yes"]) == 2
    assert answer["message"] in capsys.readouterr().err
    assert not (home / ".claude").exists()
    assert not project.ui_config_path().exists()


@pytest.mark.parametrize("item,relative", [("claude.hooks", ".claude/settings.json"),
                                           ("codex.hooks", ".codex/hooks.json"),
                                           ("pi.extension", ".pi")])
def test_project_connect_and_init_refuse_external_links(tmp_path, monkeypatch, capsys, item, relative):
    from aqt_cli.cli import main

    root = (tmp_path / "project").resolve()
    link = root / relative
    link.parent.mkdir(parents=True)
    outside = tmp_path / "outside"
    if item == "pi.extension":
        outside.mkdir()
        monkeypatch.setenv("PI_CODING_AGENT_DIR", ".pi/agent")
        monkeypatch.setattr("aqt_trail.hooks.pi_executable", lambda: "pi")
    else:
        outside.write_text("{}\n", encoding="utf-8")
    try:
        link.symlink_to(outside, target_is_directory=outside.is_dir())
    except OSError:
        pytest.skip("creating a symlink is unavailable")

    status, answer = post(core_for(), "/api/projects/connect", {"path": str(root), "items": [item]})
    assert status == 200 and not answer["ok"], answer
    refusal = answer["errors"][item]
    assert "links outside the project folder" in refusal
    assert main(["project", "init", str(root), "--yes"]) == 1
    assert refusal in capsys.readouterr().out
    if outside.is_dir():
        assert not list(outside.iterdir())
    else:
        assert outside.read_text(encoding="utf-8") == "{}\n"


def set_up_machine(core, systemd, start_writer):
    systemd.available = True
    systemd.on_start = start_writer
    for step in ("trail.init", "service", "writer"):
        status, body = post(core, "/api/setup/apply", {"check": step})
        assert status == 200 and body["ok"], (step, body)


@LINUX_SYSTEMD
def test_recorder_reuses_the_socket_before_touching_the_service_manager(systemd, start_writer):
    init_state(load_config())
    start_writer()
    systemd.available = True
    status, answer = post(core_for(), "/api/setup/apply", {"check": "writer"})
    assert status == 200 and answer["ok"] and not answer["hosted"] and not answer["applied"]
    assert systemd.calls == []


@LINUX_SYSTEMD
def test_recorder_still_installs_and_starts_with_systemd(systemd, start_writer):
    systemd.available = True
    systemd.on_start = start_writer
    status, answer = post(core_for(), "/api/setup/apply", {"check": "writer"})
    assert status == 200 and answer["ok"] and answer["applied"] and not answer["hosted"]
    assert checks.unit_path().is_file() and ("enable", "--now", "aqt-trail") in systemd.calls


def test_recorder_is_hosted_restarted_and_stopped_without_a_service_manager():
    core = core_for()
    config = load_config()
    try:
        core.trail.verify_now(wait=True)  # the desktop starts before any trail exists
        status, answer = post(core, "/api/setup/apply", {"check": "writer"})
        assert status == 200 and answer["ok"] and answer["hosted"]
        deadline = time.monotonic() + 5
        while True:
            overview = get(core, "/api/overview")[1]
            assert overview["status"]["state"] in ("unverified", "intact")
            if not overview["status"]["verifying"]:
                assert overview["status"]["state"] == "intact"
                break
            assert time.monotonic() < deadline
            time.sleep(0.05)
        first = core.recorder._child
        assert first is not None and checks._writer_head(config)
        first.kill()  # this test owns the child
        first.wait(timeout=5)
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline and not checks._writer_head(config, timeout=0.2):
            time.sleep(0.05)
        assert core.recorder._child is not first and checks._writer_head(config)
    finally:
        core.recorder.close()
    assert not checks._writer_head(config)
    last = json.loads(config.trail_path.read_text().splitlines()[-1])
    assert last["action"] == "service.stop"


def test_recorder_reports_the_lock_when_its_socket_is_unreachable():
    config = load_config()
    init_state(config)
    writer = open_writer(config)  # owns the lock without listening on this socket
    try:
        status, answer = post(core_for(), "/api/setup/apply", {"check": "writer"})
        assert status == 200 and not answer["ok"] and answer["reason_code"] == "recorder_locked"
        assert answer["socket"] == str(config.socket_path) and answer["error"] == str(config.state / "trail.lock")
    finally:
        writer.close()


def test_setup_stops_when_the_socket_serves_another_trail(start_writer, monkeypatch):
    other = load_config()
    init_state(other, log_id="trail_other")
    start_writer()
    local = load_config(state=other.state.with_name("local"))
    init_state(local, log_id="trail_local")
    monkeypatch.setenv("AQT_TRAIL_STATE", str(local.state))
    monkeypatch.setenv("AQT_SINK", f"unix:{other.socket_path}")
    said = []
    ctx = checks.Context(yes=True, say=said.append)
    result = checks.check_trail_init(ctx)
    assert result.result == "fail" and not result.can_apply
    assert "trail_other" in result.explanation and "trail_local" in result.explanation
    monkeypatch.setattr(cli, "apply_steps", lambda *a: pytest.fail("setup must stop before applying steps"))
    assert cli.setup(ctx) == 1
    core = core_for()
    try:
        reply = core.recorder.ensure()
        assert not reply["ok"] and all(ident in reply["details"]["error"] for ident in ("trail_local", "trail_other"))
        status = core.trail.writer()
        assert not status["running"] and status["identities"] == {"local": "trail_local", "writer": "trail_other"}
        assert not (local.state / "trail.lock").exists()
    finally:
        core.recorder.close()


def test_recorder_setup_explains_missing_identity_and_preserves_log():
    config = load_config()
    init_state(config)
    writer = open_writer(config)
    try:
        writer.write_internal("trail.event", "before")
    finally:
        writer.close()
    original = config.trail_path.read_bytes()
    config.meta_path.unlink()
    core = core_for()
    try:
        _, answer = post(core, "/api/setup/apply", {"check": "writer"})
        assert not answer["ok"] and "missing" in answer["details"]["error"]
        assert str(config.meta_path) in answer["details"]["error"]
        assert config.trail_path.read_bytes() == original and not config.meta_path.exists()
    finally:
        core.recorder.close()


def test_setup_and_desktop_refuse_foreign_writer_when_metadata_is_missing(start_writer, monkeypatch):
    other = load_config()
    init_state(other, log_id="trail_other")
    start_writer()
    local = load_config(state=other.state.with_name("local"))
    init_state(local, log_id="trail_local")
    with open_writer(local) as writer:
        writer.write_internal("trail.event", "local-history")
    original = local.trail_path.read_bytes()
    local.meta_path.unlink()
    monkeypatch.setenv("AQT_TRAIL_STATE", str(local.state))
    monkeypatch.setenv("AQT_SINK", f"unix:{other.socket_path}")

    ctx = checks.Context(yes=True, say=lambda _message: None)
    result = checks.check_trail_init(ctx)
    status = core_for().trail.writer()
    assert result.result == "fail" and not result.can_apply
    assert "missing" in result.explanation and str(local.meta_path) in result.explanation
    assert not status["running"] and str(local.meta_path) in status["problem"]
    monkeypatch.setattr(cli, "apply_steps", lambda *args: pytest.fail("setup must stop before applying steps"))
    assert cli.setup(ctx) == 1
    assert local.trail_path.read_bytes() == original and not local.meta_path.exists()


def home_text() -> str:
    """Every readable text file under the test HOME and XDG folders."""
    out = []
    for base in {Path(os.environ["HOME"]).parent}:
        for path in base.rglob("*"):
            if path.is_file():
                try:
                    out.append(path.read_text(encoding="utf-8"))
                except (UnicodeDecodeError, OSError):
                    pass
    return "\n".join(out)


def test_a_fresh_machine_needs_setup_and_the_status_is_aqt_status():
    core = core_for()
    status, body = get(core, "/api/setup")
    assert status == 200 and body["needed"] is True and body["trail"] is False and body["signer"] is False
    assert [row["id"] for row in body["checks"]] == [check.id for check in checks.CHECKS]
    rows = {row["id"]: row for row in body["checks"]}
    assert rows["trail.init"]["result"] == "fail" and rows["trail.init"]["can_apply"] is True
    assert rows["signer"]["can_apply"] is False and rows["signer"]["personal"] is True   # the onboarding enrols
    # the fake systemd is not available; Windows always has the Task Scheduler for the writer's logon task
    assert body["passphrase_min"] == 12 and body["service"] is (True if platform.IS_WINDOWS else None)
    assert get(core, "/api/overview")[1]["setup"] == {"needed": True, "trail": False, "signer": False, "signers": []}


def test_the_signer_id_is_derived_from_the_name_and_checked_live():
    core = core_for()
    assert get(core, "/api/setup/signer-id", name="Jürgen Müller-Lüdenscheidt")[1]["id"] == \
        "human:juergen-mueller-luedenscheidt"
    found = get(core, "/api/setup/signer-id", name="Bene Test")[1]
    assert found == {**found, "id": "human:bene-test", "valid": True, "taken": False}
    custom = get(core, "/api/setup/signer-id", name="Bene Test", id="Bene Test")[1]
    assert custom["valid"] is False and custom["suggestion"] == "human:bene-test"
    assert get(core, "/api/setup/signer-id", id="bene.t")[1] == {**custom, "id": "human:bene.t", "valid": True,
                                                                 "suggestion": None}


@LINUX_SYSTEMD
def test_onboarding_sets_up_trail_writer_and_signer_and_never_keeps_the_passphrase(systemd, start_writer):
    core = core_for()
    set_up_machine(core, systemd, start_writer)
    assert ("enable", "--now", "aqt-trail") in systemd.calls and checks.unit_path().exists()
    status, body = post(core, "/api/setup/enrol", enrol_body())
    assert status == 200 and body["ok"] and body["signer_id"] == "human:alice-example" and body["counts"] is True
    trail = [json.loads(line) for line in load_config().trail_path.read_text().splitlines()]
    assert any(r["type"] == "signoff.key.enrolled" and r["id"] == body["record_id"] for r in trail)
    assert 'signer = "human:alice-example"' in load_settings().config_path.read_text()      # aqt setup's next step
    for step in ("trail.config",):
        assert post(core, "/api/setup/apply", {"check": step})[1]["ok"]
    status, body = get(core, "/api/setup")
    assert body["needed"] is False and body["signers"] == ["human:alice-example"]
    rows = {row["id"]: row for row in body["checks"]}
    assert all(rows[name]["result"] == "ok" for name in ("trail.init", "service", "writer", "signer", "signoff.config",
                                                         "trail.config")), rows
    assert get(core, "/api/setup/signer-id", id="alice-example")[1]["taken"] is True
    # the setup wrote trail.toml with this computer's time zone: kept on record, so a fresh install is in order
    kept = [r for r in json.loads("[" + ",".join(load_config().trail_path.read_text().splitlines()) + "]")
            if r["type"] == "ui.review_params.kept"]
    assert kept and kept[-1]["after"] == {"timezone": "Europe/Vienna"} and kept[-1]["actor"]["id"] == "human:alice-example"
    assert get(core, "/api/overview")[1]["needs"] == []
    assert PASSPHRASE not in json.dumps(body) and PASSPHRASE not in "\n".join(core.log_lines)
    assert PASSPHRASE not in home_text()
    assert any("aqt-ui decision /api/setup/enrol from pid" in line and "recorded" in line for line in core.log_lines)


@LINUX_SYSTEMD
def test_a_short_passphrase_or_a_bad_id_creates_nothing(systemd, start_writer):
    core = core_for()
    set_up_machine(core, systemd, start_writer)
    status, body = post(core, "/api/setup/enrol", enrol_body(passphrase="short"))
    assert status == 400 and "at least 12 characters" in body["message"] and "short" not in body["message"][-6:]
    status, body = post(core, "/api/setup/enrol", enrol_body(signer_id="Alice Example"))
    assert status == 400 and "human:alice-example" in body["message"]
    assert not load_settings().registry_path.exists() or "alice" not in load_settings().registry_path.read_text()


def test_read_only_and_agent_cores_refuse_every_setup_change(tmp_path, systemd, start_writer):
    repo = tmp_path / "repo"
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    for core in (core_for(Mode(False, "started with --read-only", explicit=True)), core_for(parent=AGENT)):
        for path, body in (("/api/setup/apply", {"check": "command"}), ("/api/setup/apply", {"check": "trail.init"}),
                           ("/api/setup/apply", {"check": "writer"}),
                           ("/api/setup/enrol", enrol_body()),
                           ("/api/projects/connect", {"path": str(repo), "items": ["instructions", "ui.project"]})):
            status, answer = post(core, path, body)
            assert status == 403 and answer["ok"] is False, (path, answer)
            assert PASSPHRASE not in json.dumps(answer)
    agent = core_for(parent=AGENT)
    assert post(agent, "/api/setup/apply", {"check": "trail.init"})[1]["reason_code"] == "agent_context"
    assert not load_config().meta_path.exists() and not load_settings().registry_path.exists()
    assert sorted(p.name for p in repo.iterdir()) == [".git"]
    assert not (Path(os.environ["XDG_CONFIG_HOME"]) / "aqt" / "ui.toml").exists()
    assert post(core_for(), "/api/setup/apply", {"check": "signer"})[0] == 400        # personal: only through enrol


def test_project_preview_writes_nothing_and_connect_applies_only_the_chosen_items(tmp_path):
    repo = tmp_path / "repo"
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    (repo / "CLAUDE.md").write_text("# My project\n")
    core = core_for()
    status, preview = get(core, "/api/projects/preview", path=str(repo))
    assert status == 200 and preview["root"] == str(repo.resolve()) and preview["git"] is True
    items = {item["id"]: item for item in preview["items"]}
    assert set(items) == {"claude.hooks", "claude.deny", "codex.hooks", "pi.extension", "instructions", "change.settings",
                          "ui.project", "git.hook"}
    assert items["claude.hooks"]["can_apply"] and "SessionStart: aqt trail hook claude-code" in items["claude.hooks"]["preview"]
    assert items["instructions"]["backup"] is True and "<!-- aqt:begin -->" in items["instructions"]["preview"]
    assert items["claude.hooks"]["file"] == ".claude/settings.json" and items["claude.hooks"]["backup"] is False
    assert sorted(p.name for p in repo.iterdir()) == [".git", "CLAUDE.md"]               # nothing written yet

    status, done = post(core, "/api/projects/connect",
                        {"path": str(repo), "items": ["claude.hooks", "instructions", "ui.project"]})
    assert status == 200 and done["ok"], done
    settings = json.loads((repo / ".claude" / "settings.json").read_text())
    assert settings["hooks"] and not settings.get("permissions", {}).get("deny")      # deny rules left out
    assert "<!-- aqt:begin -->" in (repo / "CLAUDE.md").read_text()
    assert not (repo / ".aqt" / "change.toml").exists()
    assert not (repo / project.CODEX_HOOKS).exists()
    assert any("backup:" in line for line in done["said"])                          # CLAUDE.md was backed up
    rows = {row["id"]: row for row in done["checks"]}
    assert rows["claude.hooks"]["result"] == "ok" and rows["claude.deny"]["result"] == "warn"

    assert get(core, "/api/overview")[1]["project_count"] == 1
    status, listed = get(core, "/api/projects")
    assert status == 200 and [p["root"] for p in listed["projects"]] == [str(repo.resolve())]
    assert core.config.projects and core.changes is not None                       # the core read ui.toml again
    assert listed["can_disconnect"] is True                                      # Projects › Disconnect


def test_connect_and_remove_codex_hooks(tmp_path, start_writer, monkeypatch):
    init_state(load_config())
    start_writer()
    core = core_for()
    assert post(core, "/api/setup/enrol", enrol_body())[1]["ok"]
    repo = tmp_path / "project"
    path = repo / project.CODEX_HOOKS
    path.parent.mkdir(parents=True)
    original = {"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [
        {"type": "command", "command": "echo user hook"}]}]}, "$schema": "example.schema.json"}
    original_text = json.dumps(original)
    path.write_text(original_text, encoding="utf-8")
    launcher = tmp_path / "stable bin" / "aqt"
    monkeypatch.setattr(project, "bundled_hook_launcher", lambda: launcher)
    _, preview = get(core, "/api/projects/preview", path=str(repo))
    item = next(item for item in preview["items"] if item["id"] == "codex.hooks")
    assert item["backup"] and item["file"] == project.CODEX_HOOKS
    assert "PreToolUse:" in item["preview"] and path.read_text() == original_text
    selection = {"path": str(repo), "items": ["codex.hooks", "ui.project"]}
    status, done = post(core, "/api/projects/connect", selection)
    assert status == 200 and done["ok"] and "codex.hooks" in done["done"] and done["backups"] == 1
    assert any(p.read_text() == original_text for p in project.backup_dir(repo).glob("hooks.json.*"))
    merged = path.read_bytes()
    hooks = json.loads(merged)["hooks"]
    assert hooks["PreToolUse"][0] == original["hooks"]["PreToolUse"][0]
    for event in ("SessionStart", "PreToolUse", "PostToolUse"):
        handler = hooks[event][-1]["hooks"][0]
        assert shlex.split(handler["command"]) == [str(launcher), "trail", "hook", "codex"]
        assert "onFailure" not in handler

    # A launcher change must not rewrite a definition the person may have trusted.
    monkeypatch.setattr(project, "bundled_hook_launcher", lambda: launcher.with_name("aqt-toolkit"))
    assert post(core, "/api/projects/connect", selection)[1]["backups"] == 0
    assert path.read_bytes() == merged
    status, removed = post(core, "/api/projects/remove",
                           {"project": str(repo), "reason": "Finished", "passphrase": PASSPHRASE})
    assert status == 200 and removed["ok"] and removed["unlisted"], removed
    assert json.loads(path.read_bytes()) == original
    assert any(p.read_bytes() == merged for p in project.backup_dir(repo).glob("hooks.json.*"))


def test_codex_reporting_waits_for_a_self_started_session(tmp_path, start_writer):
    from aqt_evidence import open_sink
    from aqt_trail.hooks import hook_records

    init_state(load_config())
    start_writer()
    core = core_for()
    repo = tmp_path / "project"
    repo.mkdir()
    selection = {"path": str(repo), "items": ["ui.project"]}

    def reporting():
        status, body = get(core, "/api/projects")
        assert status == 200, body
        return body["projects"][0]["codex_reporting"]

    assert post(core, "/api/projects/connect", selection)[1]["ok"]
    assert reporting() == {"state": "not_recorded"}
    assert post(core, "/api/projects/connect", {**selection, "items": ["codex.hooks"]})[1]["ok"]
    assert reporting() == {"state": "waiting"}

    def report(session_id, event, *, observed=False):
        payload = {"harness": "codex", "session_id": session_id, "cwd": str(repo), "hook_event_name": event}
        records, _ = hook_records(payload, json.dumps(payload).encode(), excerpt_chars=0,
                                  observed_session="act_test" if observed else None)
        for record in records:
            open_sink().append(record)

    report("observed", "SessionStart", observed=True)
    report("native", "PreToolUse")
    assert reporting() == {"state": "waiting"}
    report("native", "SessionStart")
    assert reporting() == {"state": "reported"}
    sessions = get(core, "/api/sessions")[1]["sessions"]
    assert [(s["harness"], s["origin"]) for s in sessions] == [("codex", "outside")]


@pytest.fixture
def codex_rollout_file():
    sessions = Path.home() / ".codex" / "sessions" / "2026" / "12" / "04"
    sessions.mkdir(parents=True)

    def make(session_id, folder, started):
        file = sessions / f"rollout-{session_id}.jsonl"
        timestamp = datetime.fromtimestamp(started, timezone.utc).isoformat()
        header = {"type": "session_meta", "timestamp": timestamp, "payload": {"id": session_id, "cwd": str(folder)}}
        file.write_bytes(json.dumps(header).encode() + b"\ntranscript body must not be parsed: \xff\n")
        return timestamp
    return make


def test_codex_reporting_cross_checks_only_sessions_started_after_hook_install(
        tmp_path, start_writer, codex_rollout_file, monkeypatch):
    from aqt_evidence import open_sink
    from aqt_trail.hooks import hook_records

    init_state(load_config())
    start_writer()
    core = core_for()
    repo = tmp_path / "project"
    repo.mkdir()
    for folder in (repo, tmp_path / "other"):
        folder.mkdir(exist_ok=True)
        items = ["ui.project", "codex.hooks"] if folder == repo else ["ui.project"]
        assert post(core, "/api/projects/connect", {"path": str(folder), "items": items})[1]["ok"]
    hooks = repo / project.CODEX_HOOKS
    installed = hooks.stat().st_mtime
    codex_rollout_file("old", repo, installed - 60)  # the file itself changed after installation
    reported_at = codex_rollout_file("seen", repo, installed + 60)
    missed_at = codex_rollout_file("missed", repo, installed + 120)
    codex_rollout_file("other", tmp_path / "other", installed + 180)
    codex_rollout_file("unconnected", tmp_path / "project-neighbor", installed + 180)
    os.utime(hooks, (installed + 180, installed + 180))  # later edits must not move the installation date

    auth = Path.home() / ".codex" / "auth.json"
    auth.write_text('{"private": "fixture"}', encoding="utf-8")
    safe_open = platform.open_nofollow

    def guard_open(path, *args, **kwargs):
        assert Path(path) != auth
        return safe_open(path, *args, **kwargs)

    monkeypatch.setattr(platform, "open_nofollow", guard_open)

    def reporting():
        status, body = get(core, "/api/projects")
        assert status == 200, body
        assert "transcript body" not in json.dumps(body)
        return [entry["codex_reporting"] for entry in body["projects"]]

    assert reporting() == [{"state": "waiting", "unreported_at": missed_at}, {"state": "not_recorded"}]

    for session_id, remaining in (("MISSED", reported_at), ("seen", None)):
        payload = {"harness": "codex", "session_id": session_id, "cwd": str(repo), "hook_event_name": "PostToolUse"}
        records, _ = hook_records(payload, json.dumps(payload).encode(), excerpt_chars=0, observed_session="act_test")
        open_sink().append(records[0])
        expected = {"state": "waiting", **({"unreported_at": remaining} if remaining else {})}
        assert reporting() == [expected, {"state": "not_recorded"}]


def test_connect_and_remove_pi_extension_for_two_folders(tmp_path, start_writer, monkeypatch):
    from aqt_trail.hooks import PI_EXTENSION

    profile = tmp_path / "pi profile"
    monkeypatch.setenv("PI_CODING_AGENT_DIR", str(profile))
    which = shutil.which
    monkeypatch.setattr(shutil, "which", lambda name, *args, **kw: name if Path(name).name == "pi" else which(name, *args, **kw))
    init_state(load_config())
    start_writer()
    core = core_for()
    assert post(core, "/api/setup/enrol", enrol_body())[1]["ok"]
    roots = [(tmp_path / name).resolve() for name in ("pi-first", "pi-second")]
    extension = profile / "extensions" / "aqt" / "index.js"
    registration = extension.with_name("projects.json")
    sibling = extension.parent / "notes.txt"
    sibling.parent.mkdir(parents=True)
    sibling.write_text("keep this")

    for root in roots:
        root.mkdir()
        _, preview = get(core, "/api/projects/preview", path=str(root))
        item = next(item for item in preview["items"] if item["id"] == "pi.extension")
        assert item["can_apply"] and item["file"].endswith("index.js")
        chosen = {"path": str(root), "items": ["pi.extension", "ui.project"]}
        status, done = post(core, "/api/projects/connect", chosen)
        assert status == 200 and done["ok"] and "pi.extension" in done["done"], done
        assert extension.read_text(encoding="utf-8") == PI_EXTENSION.read_text(encoding="utf-8")
        assert not (root / ".pi").exists()
        assert post(core, "/api/projects/connect", chosen)[1]["backups"] == 0
    assert set(json.loads(registration.read_text())["projects"]) == set(map(str, roots))

    def remove(root):
        status, done = post(core, "/api/projects/remove",
                            {"project": str(root), "reason": "Finished", "passphrase": PASSPHRASE})
        assert status == 200 and done["ok"] and done["unlisted"], done

    remove(roots[0])
    assert extension.is_file()
    assert set(json.loads(registration.read_text())["projects"]) == {str(roots[1])}
    remove(roots[1])
    assert not extension.exists() and not registration.exists()
    assert sibling.read_text() == "keep this"


def test_installed_pi_extension_reports_only_in_its_connected_folder(tmp_path, monkeypatch):
    from aqt_trail.client import locked_spool
    from aqt_ui.config import remove_project

    node = shutil.which("node")
    if node is None or int(subprocess.check_output([node, "-p", "process.versions.node.split('.')[0]"], text=True)) < 22:
        pytest.skip("pi extension test needs Node.js 22 or later")
    profile = tmp_path / "pi"
    monkeypatch.setenv("PI_CODING_AGENT_DIR", str(profile))
    which = shutil.which
    monkeypatch.setattr(shutil, "which", lambda name, *args, **kw: name if Path(name).name == "pi" else which(name, *args, **kw))
    root = tmp_path / "connected"
    nested = root / "subdirectory"
    nested.mkdir(parents=True)
    unconnected = tmp_path / "unconnected"
    unconnected.mkdir()
    core = core_for()
    assert post(core, "/api/projects/connect", {"path": str(root), "items": ["pi.extension", "ui.project"]})[1]["ok"]
    extension = profile / "extensions" / "aqt" / "index.js"
    script = """
import { pathToFileURL } from "node:url";
const { default: register } = await import(pathToFileURL(process.argv[1]));
const handlers = new Map();
register({ on(name, run) { handlers.set(name, run); } });
await handlers.get("user_bash")({ command: "echo hello", cwd: process.cwd() },
    { cwd: process.cwd(), sessionManager: { getSessionId: () => "pi-session" } });
"""
    for folder in (nested, unconnected):
        subprocess.run([node, "--input-type=module", "-e", script, str(extension)],
                       cwd=folder, capture_output=True, check=True, timeout=12)
    remove_project(project.ui_config_path(), root)
    subprocess.run([node, "--input-type=module", "-e", script, str(extension)],
                   cwd=nested, capture_output=True, check=True, timeout=12)
    with locked_spool() as (records, _):
        [record] = records
    assert record["data"]["cwd"] == str(nested.resolve())
    assert record["data"]["source"]["format"] == "pi-hook" and record["data"]["tool"]["origin"] == "user"


def test_guided_setup_resumes_each_step_with_no_service_manager(tmp_path):
    route = "/api/setup/state"
    steps = ["cover", "recorder", "you", "project", "try", "tray"]

    def expect(core, step, case_id=None):
        done = steps if step == "done" else steps[:steps.index(step)]
        expected = {"step": step, "done": done, "resume": step not in ("cover", "done")}
        if case_id:
            expected["practice_case"] = case_id
        assert get(core, route) == (200, expected)

    first = core_for()
    expect(first, "cover")
    assert post(first, route, {"step": "tray"})[0] == 409
    assert post(first, route, {"done": "cover"})[0] == 200
    expect(core_for(), "recorder")
    assert post(first, route, {"step": "recorder"})[0] == 409

    try:
        assert post(first, "/api/setup/apply", {"check": "trail.init"})[1]["ok"]
        expect(core_for(), "recorder")
        assert post(first, "/api/setup/apply", {"check": "writer"})[1]["hosted"]
        assert post(first, route, {"step": "recorder"})[0] == 200
    finally:
        first.recorder.close()
    second = core_for()
    try:
        expect(second, "you")
        second.recorder.resume()
        assert second.recorder.hosted
        assert post(second, "/api/setup/enrol", enrol_body())[1]["ok"]
        expect(core_for(), "project")
        project = tmp_path / "project"
        project.mkdir()
        assert post(second, "/api/projects/connect", {"path": str(project), "items": ["ui.project"]})[1]["ok"]
        expect(core_for(), "try")
        assert post(second, route, {"step": "try"})[0] == 409
        case_id = post(second, "/api/setup/practice", {})[1]["case_id"]
        expect(core_for(), "try", case_id)
        assert post(second, route, {"step": "try", "skip": True})[0] == 409
        case = f"/api/quarantine/{case_id}"
        shown = get(second, case)[1]
        status, result = post(second, f"{case}/release", {"reason": "Guided practice", "passphrase": PASSPHRASE,
                                                         "content_sha256": shown["content_sha256"]})
        assert status == 200 and result["ok"], result
        expect(core_for(), "tray")
        assert post(second, route, {"step": "tray"})[0] == 200
        expect(core_for(), "done")
        assert post(second, route, {"step": "tray"})[1]["resume"] is False
    finally:
        second.recorder.close()


def test_git_init_only_initializes_a_connected_folder_and_offers_change_checks(tmp_path):
    project_path = tmp_path / "project"
    project_path.mkdir()
    other = tmp_path / "other"
    other.mkdir()
    core = core_for()
    route = "/api/projects/git-init"
    assert post(core, route, {"project": str(other)})[0] == 400
    assert not (other / ".git").exists()
    assert post(core, "/api/projects/connect", {"path": str(project_path), "items": ["ui.project"]})[1]["ok"]
    before = get(core, "/api/projects")[1]["projects"][0]
    rows = {row["id"]: row for row in before["checks"]}
    assert rows["project"]["details"]["fix"] == "git init" and "fix" not in rows["project"]
    assert rows["project"]["explanation_code"] == "ui.project.choose_git_init"
    assert not before["git"] and rows["change.settings"]["result"] == "skip"
    get(core, "/api/changes")                                 # prime the cache before the write

    assert post(core, route, {"project": str(project_path)}) == (200, {"ok": True})
    after = get(core, "/api/projects")[1]["projects"][0]
    rows = {row["id"]: row for row in after["checks"]}
    assert after["git"] and not after["change_checks"] and rows["change.settings"]["result"] == "skip"
    preview = get(core, "/api/projects/preview", path=str(project_path))[1]
    assert next(row for row in preview["items"] if row["id"] == "change.settings")["can_apply"]
    assert not get(core, "/api/changes")[1]["projects"]
    config = project_path / ".git" / "config"
    before = (config.read_bytes(), config.stat().st_mtime_ns)
    assert post(core, route, {"project": str(project_path)}) == (200, {"ok": True})
    assert (config.read_bytes(), config.stat().st_mtime_ns) == before


@LINUX_SYSTEMD
def test_appimage_setup_records_from_the_saved_hook_without_path(tmp_path, monkeypatch, start_writer):
    core = core_for()
    assert post(core, "/api/setup/apply", {"check": "trail.init"})[1]["ok"]
    start_writer()

    # Stand in for the AppImage's CLI entry point, using the real toolkit and writer.
    image = tmp_path / "AQT.AppImage"
    image.write_text(f'#!/bin/sh\nexec {shlex.quote(sys.executable)} -m aqt_cli.cli "$@"\n')
    image.chmod(0o755)
    monkeypatch.setenv("APPIMAGE", str(image))
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    monkeypatch.setenv("HOME", str(tmp_path / "home with spaces"))
    assert post(core, "/api/setup/apply", {"check": "command"})[1]["ok"]
    command_check = next(row for row in get(core, "/api/setup")[1]["checks"] if row["id"] == "command")
    assert command_check["result"] == "ok" and Path(command_check["data"]["path"]).is_absolute()

    repo = tmp_path / "project"
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    status, done = post(core, "/api/projects/connect",
                        {"path": str(repo), "items": ["claude.hooks", "ui.project", "git.hook"]})
    assert status == 200 and done["ok"], done
    assert {"claude.hooks", "ui.project", "git.hook"} <= set(done["done"])
    settings = json.loads((repo / ".claude/settings.json").read_text())
    command = settings["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
    assert shlex.split(command) == [command_check["data"]["path"], "trail", "hook", "claude-code"]
    payload = {"hook_event_name": "PreToolUse", "session_id": "setup-test", "tool_name": "Read",
               "tool_input": {"file_path": "example.txt"}, "cwd": str(repo)}
    subprocess.run(command, shell=True, cwd=repo, input=json.dumps(payload), text=True, check=True)
    records = [json.loads(line) for line in load_config().trail_path.read_text().splitlines()]
    assert any(row["action"] == "tool.call" and row["data"]["source"]["session"] == "setup-test" for row in records)


@LINUX_SYSTEMD
def test_connecting_from_an_appimage_installs_the_launcher_before_the_hooks(tmp_path, monkeypatch):
    image = tmp_path / "AQT.AppImage"
    image.touch(mode=0o755)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setenv("APPIMAGE", str(image))
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    repo = tmp_path / "project"
    repo.mkdir()
    status, done = post(core_for(), "/api/projects/connect", {"path": str(repo), "items": ["claude.hooks", "claude.deny"]})
    assert status == 200 and done["ok"], done
    launcher = checks.bundled_hook_launcher()
    assert launcher == Path.home() / ".local/bin/aqt"
    settings = json.loads((repo / ".claude/settings.json").read_text())
    assert all(shlex.split(handler["command"])[0] == str(launcher)
               for groups in settings["hooks"].values() for group in groups for handler in group["hooks"])
    ctx = project.ProjectContext(root=repo, change_checks=False)
    assert project.check_hooks(ctx).result == checks.OK


@LINUX_SYSTEMD
def test_launcher_install_failure_is_coded_and_leaves_existing_commands_alone(tmp_path, monkeypatch):
    image = tmp_path / "AQT.AppImage"
    image.touch(mode=0o755)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setenv("APPIMAGE", str(image))
    bin_dir = Path.home() / ".local/bin"
    bin_dir.mkdir(parents=True)
    for name in checks.NAMES:
        (bin_dir / name).write_text("other program")
    status, answer = post(core_for(), "/api/setup/apply", {"check": "command"})
    assert status == 200 and not answer["ok"]
    assert answer["error_code"] == "cli.check.command.names_taken"
    assert answer["error_args"] == {"folder": str(bin_dir)}
    assert all((bin_dir / name).read_text() == "other program" for name in checks.NAMES)


@LINUX_SYSTEMD
def test_reconnecting_updates_existing_project_hooks_in_place(tmp_path, monkeypatch):
    repo = tmp_path / "project"
    repo.mkdir()
    core = core_for()
    selection = {"path": str(repo), "items": ["claude.hooks"]}
    assert post(core, "/api/projects/connect", selection)[1]["ok"]  # the old, PATH-based hooks
    path = repo / ".claude/settings.json"
    before = json.loads(path.read_text())
    image = tmp_path / "AQT.AppImage"
    image.touch(mode=0o755)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setenv("APPIMAGE", str(image))
    assert post(core, "/api/setup/apply", {"check": "command"})[1]["ok"]
    assert post(core, "/api/projects/connect", selection)[1]["backups"] == 1
    after = json.loads(path.read_text())
    assert {event: len(groups) for event, groups in before["hooks"].items()} == \
        {event: len(groups) for event, groups in after["hooks"].items()}
    assert all(shlex.split(handler["command"])[0] == str(checks.bundled_hook_launcher())
               for groups in after["hooks"].values() for group in groups for handler in group["hooks"])
    assert project.check_hooks(project.ProjectContext(root=repo, change_checks=False)).result == checks.OK


@pytest.mark.parametrize("path", ["", "relative/dir", "/does/not/exist"])
def test_a_project_folder_must_be_a_full_path_to_a_folder(path):
    status, body = get(core_for(), "/api/projects/preview", path=path)
    assert status == 400 and body["ok"] is False
