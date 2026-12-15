"""The guided setup routes through the normal core guard, with isolated state."""

import json
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from aqt_evidence import platform
from aqt_ui import box_setup
from aqt_ui.config import ui_config_path
from aqt_ui.core import QueueWatch
from aqt_ui.guard import Mode
from conftest import PASSPHRASE, SIGNER, trail_records
from test_core import core_for


def get(core, path):
    response = core.handle("GET", path, {})
    assert response.status == 200, response.body
    return response.body


def post(core, path, body=None):
    return core.handle("POST", path, {}, body)


def assert_connect_refused(path, excluded):
    core = core_for()
    preview = core.handle("GET", "/api/projects/preview", {"path": str(path)})
    connect = post(core, "/api/projects/connect", {"path": str(path), "items": ["ui.project", "claude.hooks"]})
    assert preview.status == connect.status == 400
    assert preview.body == connect.body
    assert preview.body["message"] == (f"This folder overlaps {excluded}, which AQT keeps outside the box. "
                                       "Choose your project folder, for example the one you open in your editor.")
    assert preview.body["message_de"] == (f"Der gewählte Ordner überschneidet sich mit {excluded}. "
                                          "AQT hält diesen Pfad außerhalb der Box. Wähle deinen Projektordner, "
                                          "zum Beispiel den Ordner, den du im Editor öffnest.")
    assert not ui_config_path().exists()
    assert not (path / ".claude" / "settings.json").exists()


@pytest.mark.parametrize(("folder", "excluded"), [
    (".claude/file-history/project", "~/.claude"), (".codex/projects/demo", "~/.codex"),
    (".pi/agent/sessions/demo", "~/.pi"), (".", "~"), (".local/share/claude/demo", "~/.local/share/claude"),
    (".ssh/demo", "~/.ssh"),
])
def test_connect_refuses_private_home_folders(env, folder, excluded):
    path = Path.home() / folder
    path.mkdir(parents=True)
    assert_connect_refused(path, excluded)


@pytest.mark.parametrize("agent", [".claude", ".codex", ".pi"])
def test_connect_refuses_a_symlink_and_a_parent_of_relocated_agent_data(env, agent):
    home = Path.home()
    home.mkdir()
    agent_data = env / "relocated" / "history"
    project = agent_data / "demo"
    project.mkdir(parents=True)
    alias = env / "link"
    try:
        (home / agent).symlink_to(agent_data, target_is_directory=True)
        alias.symlink_to(home / agent / "demo", target_is_directory=True)
    except OSError as error:
        pytest.skip(f"Directory symlinks are unavailable: {error}")
    assert_connect_refused(alias, f"~/{agent}")
    assert_connect_refused(agent_data.parent, f"~/{agent}")


@pytest.mark.parametrize("system", ["macos", "windows"])
def test_connect_ignores_path_case_and_uses_platform_aqt_folders(env, monkeypatch, system):
    monkeypatch.setattr(platform, "IS_MACOS", system == "macos")
    monkeypatch.setattr(platform, "IS_WINDOWS", system == "windows")
    monkeypatch.setattr(platform, "IS_LINUX", False)
    monkeypatch.setattr(platform, "user_id", lambda: "test-user")
    monkeypatch.delenv("XDG_CONFIG_HOME")
    monkeypatch.delenv("XDG_STATE_HOME")
    home = Path.home()
    monkeypatch.setenv("APPDATA", str(home / "AppData" / "Roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(home / "AppData" / "Local"))
    mixed_case = home / ".CLAUDE" / "demo"
    mixed_case.mkdir(parents=True)
    assert_connect_refused(mixed_case, "~/.claude")
    for protected in (platform.config_dir(), platform.state_dir()):
        relative = protected.relative_to(home)
        path = home / relative.as_posix().swapcase() / "demo"
        path.mkdir(parents=True)
        assert_connect_refused(path, "~/" + relative.as_posix())


def test_connect_refuses_an_ancestor_of_aqt_state_but_accepts_a_project(env):
    ancestor = platform.state_dir().parent
    ancestor.mkdir()
    assert_connect_refused(ancestor, str(platform.state_dir()))
    pytest.importorskip("aqt_cli", reason="connecting a project needs the aqt command package")
    project = Path.home() / ".claude-project"
    project.mkdir(parents=True)
    core = core_for()
    assert core.handle("GET", "/api/projects/preview", {"path": str(project)}).status == 200
    connected = post(core, "/api/projects/connect", {"path": str(project), "items": ["ui.project"]})
    assert connected.status == 200 and connected.body["ok"]


def test_connect_checks_the_git_root_of_the_selected_folder(env):
    pytest.importorskip("aqt_cli", reason="finding the Git root needs the aqt command package")
    home = Path.home()
    project = home / "demo"
    project.mkdir(parents=True)
    subprocess.run(["git", "-C", str(home), "init", "-q"], check=True)
    assert_connect_refused(project, "~")


def test_existing_connection_still_lists_and_observed_start_names_the_overlap(env, monkeypatch):
    def no_launch(*args, **kwargs):
        pytest.fail("The overlapping project reached the launcher")

    monkeypatch.setattr("aqt_ui.activity.launch_terminal", no_launch)
    if platform.IS_WINDOWS:
        monkeypatch.setattr("aqt_ui.activity_windows.start", no_launch)
    project = (Path.home() / ".claude" / "file-history" / "demo").resolve()
    project.mkdir(parents=True)
    config = ui_config_path()
    config.parent.mkdir(parents=True)
    original = f"# existing connection\n[changes]\nprojects = [{json.dumps(str(project), ensure_ascii=False)}]\n"
    config.write_text(original, encoding="utf-8")
    core = core_for()
    start = post(core, "/api/sessions", {"project": str(project), "harness": "claude"})
    assert start.status == 400 and start.body["reason_code"] == "activity_grants"
    assert start.body["message_args"] == {"path": "~/.claude"}
    assert "~/.claude" in start.body["message"] and "~/.claude" in start.body["message_de"]
    assert config.read_text(encoding="utf-8") == original
    pytest.importorskip("aqt_cli", reason="the project list needs the aqt command package")
    assert [row["root"] for row in get(core, "/api/projects")["projects"]] == [str(project)]


@pytest.mark.parametrize("option", ["release", "threat"])
def test_practice_is_a_real_hold_and_signed_decision_without_a_capa_candidate(trail, held_case, option):
    core = core_for()
    core.config.quality_module = True
    notices = {lang: QueueWatch(core, lang=lang) for lang in ("en", "de")}
    for notice in notices.values():
        notice.poll()
    with ThreadPoolExecutor(2) as pool:
        opened = list(pool.map(lambda _: post(core, "/api/setup/practice"), range(2)))
    assert [response.status for response in opened] == [200, 200]
    case_id = opened[0].body["case_id"]
    assert case_id != held_case and opened[1].body == {"case_id": case_id}
    case_path = f"/api/quarantine/{case_id}"
    shown = get(core, case_path)
    assert get(core, f"/api/quarantine/quarantine%3A{case_id}")["practice"]
    overview_item = next(item for item in get(core, "/api/overview")["needs"] if item["id"] == f"quarantine:{case_id}")
    assert overview_item["practice"] and overview_item["lane"] == "now"
    assert shown["practice"] and shown["state"] == "held" and shown["reason_code"] == "practice"
    assert shown["can_release"] and shown["can_declare"]
    assert [notices[lang].poll()["new"][0]["title"] for lang in ("en", "de")] == ["Practice case", "Übungsfall"]
    assert [c["rule"] for c in get(core, "/api/capa")["candidates"]] == ["quarantine-held"]

    decision = post(core, f"{case_path}/{option}", {"signer_id": SIGNER, "passphrase": PASSPHRASE,
                                                   "reason": "Guided practice", "content_sha256": shown["content_sha256"]})
    assert decision.status == 200 and decision.body["message_code"] == "ui.quarantine.practice_signed"
    records = trail_records(trail)
    practice_records = [row for row in records if row.get("data", {}).get("case_id") == case_id]
    opening, signed = practice_records
    assert opening["type"] == "quarantine.held" and opening["data"]["practice"] is True
    assert signed["data"]["practice"] is signed["data"]["decision"]["practice"] is True
    assert signed["data"]["signature"]["statement"]["subject"]["kind"] == "quarantine-decision"
    assert get(core, case_path)["decisions"][0]["status"] == "valid"
    assert [c["rule"] for c in get(core, "/api/capa")["candidates"]] == ["quarantine-held"]


def test_timestamp_setting_keeps_other_settings_and_reaches_the_running_writer(trail, monkeypatch):
    from aqt_trail import tsa

    core = core_for()
    path = trail.source
    path.parent.mkdir(parents=True, exist_ok=True)
    original = '# keep this note\n[anchor]\n# and this one\ntimeout_s = 3\n\n[review]\ntimezone = "UTC"\n'
    path.write_text(original, encoding="utf-8")
    route = "/api/settings/timestamp"
    assert get(core, route) == {"url": None}
    for bad in ({}, {"url": "http://tsa.example.invalid"}, {"url": "https://"}, {"url": True}):
        refused = post(core, route, bad)
        assert refused.status == 400 and refused.body["message_code"] == "ui.timestamp.https"
    assert path.read_text(encoding="utf-8") == original
    url = "https://tsa.example.invalid/rfc3161"
    assert post(core, route, {"url": url}).body == get(core_for(), route) == {"url": url}
    assert all(line in path.read_text(encoding="utf-8") for line in original.splitlines() if line)
    request_timestamp = tsa.request_timestamp
    called = []

    def offline(endpoint, digest, **kwargs):
        called.append((endpoint, kwargs["timeout"]))
        return request_timestamp("test:", digest, **kwargs)

    monkeypatch.setattr(tsa, "request_timestamp", offline)
    result = post(core, "/api/trail/anchor")
    assert result.status == 200 and result.body["ok"], result.body
    assert called == [(url, 3)]
    assert post(core, route, {"url": None}).body == get(core, route) == {"url": None}
    assert "tsa_url" not in path.read_text(encoding="utf-8")
    assert post(core, "/api/trail/anchor").body["message"] == "Open Settings to choose a time-stamp service."


def test_timestamp_checkpoint_refuses_the_wrong_trail(trail, monkeypatch):
    from aqt_trail import tsa
    from aqt_trail.config import load_config
    from aqt_trail.state import init_state

    local = load_config(state=trail.state.with_name("local"))
    init_state(local, log_id="trail_local")
    monkeypatch.setenv("AQT_TRAIL_STATE", str(local.state))
    core = core_for()
    assert post(core, "/api/settings/timestamp", {"url": "https://tsa.example.invalid/rfc3161"}).status == 200
    before = trail.trail_path.read_bytes()
    calls = []

    def timestamp(*args, **kwargs):
        calls.append(args)
        raise ValueError("test TSA unavailable")

    monkeypatch.setattr(tsa, "request_timestamp", timestamp)
    answer = post(core, "/api/trail/anchor").body
    assert not calls and not answer["ok"] and answer["reason_code"] == "writer_identity", answer
    assert "trail_local" in answer["details"] and "trail_ui_test" in answer["details"]
    assert trail.trail_path.read_bytes() == before and not trail.checkpoints_path.exists()


def test_autostart_is_owned_by_the_desktop_and_the_core_checks_the_toggle(env):
    core = core_for()
    route = "/api/settings/autostart"
    assert get(core, route) == {"on": False, "available": False}
    assert post(core, route, {"on": True}).status == 501
    for on in (True, False):
        answer = post(core, route + "/authorize", {"on": on})
        assert answer.status == 200 and answer.body == {"on": on}
    assert post(core, route + "/authorize", {"on": "true"}).status == 400


def test_verify_again_is_a_read_only_check(trail):
    core = core_for(Mode(False, explicit=True))
    response = post(core, "/api/trail/verify")
    assert response.status == 202 and response.body == {"ok": True, "started": True}
    core.trail.verify_now(wait=True)


@pytest.mark.skipif(not platform.IS_LINUX, reason="the repair plan is for Ubuntu")
def test_box_probe_and_explicit_admin_fix_are_wired_without_running_pkexec(env, monkeypatch):
    core = core_for()
    helper = None
    monkeypatch.setattr(box_setup, "helper_path", lambda: helper)
    monkeypatch.setattr(box_setup, "_root_executable", lambda path: path in (box_setup.SYSTEM_BWRAP, box_setup.PKEXEC))
    monkeypatch.setattr(box_setup, "strace_path", lambda: "/usr/bin/strace")
    monkeypatch.setattr(box_setup, "_probe", lambda path: (True, None))
    assert get(core, "/api/setup/box") == {"available": True, "reason_code": "available", "fix": "none"}

    monkeypatch.setenv("AQT_FORCE_BOX_FIX", "1")
    status = get(core, "/api/setup/box")
    assert (status["available"], status["reason_code"], status["fix"]) == (False, "apparmor_userns", "admin_prompt")
    invoked = []
    exit_code = 126

    def pretend(argv, **kwargs):
        invoked.append(argv)
        assert kwargs["stdin"] == subprocess.DEVNULL
        return subprocess.CompletedProcess(argv, exit_code, stdout="", stderr="")

    run = subprocess.run
    monkeypatch.setattr(box_setup.subprocess, "run", pretend)
    fix = "/api/setup/box/fix"
    assert post(core, fix, {"allow": "true"}).body == {"ok": False, "reason_code": "permission_required"}
    rehearsal = post(core, fix, {"allow": True, "dry_run": True})
    assert rehearsal.status == 200 and rehearsal.body["reason_code"] == "dry_run" and not invoked
    plan = rehearsal.body["details"]
    assert plan["files"] == status["files"]
    helper_file, profile = plan["files"]
    assert helper_file == {"path": "/usr/local/libexec/aqt/bwrap", "source": "/usr/bin/bwrap",
                           "owner": "root:root", "mode": "0755"}
    assert profile == {"path": "/etc/apparmor.d/aqt-bwrap", "owner": "root:root", "mode": "0644",
                       "text": ("abi <abi/4.0>,\ninclude <tunables/global>\n\n"
                                "profile aqt-bwrap /usr/local/libexec/aqt/bwrap flags=(unconfined) {\n"
                                "  userns,\n}\n")}
    assert plan["command"][:4] == ["/usr/bin/pkexec", "--disable-internal-agent", "/bin/sh", "-c"]
    script = plan["command"][4]
    assert profile["text"] in script and '/usr/sbin/apparmor_parser -r "$profile_tmp"' in script
    run(["/bin/sh", "-n"], input=script, text=True, check=True)
    assert post(core, fix, {"allow": True}).body == {"ok": False, "reason_code": "declined"}
    assert invoked == [plan["command"]]
    assert get(core, "/api/setup/box")["fix"] == "admin_prompt"

    def installed(argv, **kwargs):
        nonlocal helper, exit_code
        exit_code = 0
        helper = helper_file["path"]
        return pretend(argv, **kwargs)

    monkeypatch.setattr(box_setup.subprocess, "run", installed)
    assert post(core, fix, {"allow": True}).body == {"ok": True, "reason_code": "available"}
    assert box_setup.box_path() == helper
    assert get(core, "/api/setup/box")["available"]


@pytest.fixture
def ubuntu_box(env, monkeypatch):
    restriction = env / "apparmor_restrict_unprivileged_userns"
    restriction.write_text("0\n")
    monkeypatch.setattr(box_setup.platform, "IS_LINUX", True)
    monkeypatch.setattr(box_setup, "USERNS_RESTRICTION", restriction)
    monkeypatch.setattr(box_setup.os_platform, "freedesktop_os_release", lambda: {"ID": "ubuntu"})
    tools = {box_setup.SYSTEM_BWRAP, box_setup.PKEXEC, box_setup.PARSER, box_setup.APT_GET, box_setup.DPKG}
    monkeypatch.setattr(box_setup, "_root_executable", tools.__contains__)
    monkeypatch.setattr(box_setup, "_probe", lambda path: (True, None))
    return tools, restriction


@pytest.mark.parametrize("apt,restricted,tracer,reason,fix", [
    pytest.param(True, False, False, "strace_missing", "admin_prompt", id="ubuntu"),
    pytest.param(True, True, False, "strace_missing", "admin_prompt", id="ubuntu-apparmor"),
    pytest.param(False, False, False, "strace_missing", "unsupported", id="non-apt"),
    pytest.param(True, False, True, "available", "none", id="ready"),
])
def test_box_status_and_install_plan(ubuntu_box, monkeypatch, apt, restricted, tracer, reason, fix):
    tools, restriction = ubuntu_box
    restriction.write_text(f"{int(restricted)}\n")
    if not apt:
        tools.difference_update((box_setup.APT_GET, box_setup.DPKG))
        monkeypatch.setattr(box_setup.os_platform, "freedesktop_os_release", lambda: {"ID": "fedora"})
    if tracer:
        tools.add(box_setup.SYSTEM_STRACE)

    status = box_setup.box_status()
    assert (status["available"], status["reason_code"], status["fix"]) == (tracer, reason, fix)
    plan = box_setup.install_plan()
    script = plan["command"][-1]
    packages = [{"package": "strace"}] if apt and not tracer else []
    assert [item for item in plan["files"] if "package" in item] == packages
    assert (f"{box_setup.APT_GET} install -y --no-install-recommends strace" in script) == bool(packages)
    assert [item["path"] for item in plan["files"] if "path" in item] == (
        [str(box_setup.HELPER), str(box_setup.PROFILE)] if restricted else [])
    assert (box_setup.PROFILE_TEXT in script) == restricted
    if fix == "admin_prompt":
        assert status["files"] == plan["files"]
    if not tracer:
        assert "strace" in status["message"] and "strace" in status["message_de"]


def test_strace_fix_dry_run_failure_and_success(ubuntu_box, monkeypatch):
    tools, _ = ubuntu_box
    core = core_for()
    fix = "/api/setup/box/fix"
    invoked = []
    error = "E: Could not resolve the package server"

    def pretend(argv, **kwargs):
        invoked.append(argv)
        if len(invoked) == 1:
            return subprocess.CompletedProcess(argv, 1, "", error)
        tools.add(box_setup.SYSTEM_STRACE)
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(box_setup.subprocess, "run", pretend)
    response = post(core, fix, {"dry_run": True})
    assert response.status == 200 and response.body["reason_code"] == "dry_run" and not invoked
    plan = response.body["details"]
    assert plan["files"] == [{"package": "strace"}]
    assert f"{box_setup.APT_GET} install -y --no-install-recommends strace" in plan["command"][-1]
    assert post(core, fix, {"allow": True}).body == {"ok": False, "reason_code": "fix_failed", "details": error}
    assert post(core, fix, {"allow": True}).body == {"ok": True, "reason_code": "available"}
    assert invoked == [plan["command"]] * 2


@pytest.mark.skipif(not platform.IS_LINUX, reason="exercises the Linux install script with a fake apt-get")
@pytest.mark.parametrize("mirror,commands,success", [
    ("stale", ["install", "update", "install"], True),
    ("offline", ["install"], False),
    ("stale-offline", ["install", "update"], False),
])
def test_strace_install_only_refreshes_stale_lists(env, ubuntu_box, monkeypatch, mirror, commands, success):
    tools, _ = ubuntu_box
    apt = env / "apt-get"
    apt.write_text("""#!/bin/sh
printf '%s\\n' "$1" >> "$CALLS"
if [ "$1" = update ] && [ "$MIRROR" = stale ]; then
  touch "$UPDATED"
elif [ "$1" = update ] || [ "$MIRROR" = offline ]; then
  echo 'E: Could not resolve the package server' >&2
  exit 100
elif [ ! -e "$UPDATED" ]; then
  echo 'E: Unable to locate package strace' >&2
  exit 100
else
  echo 'Setting up strace'
fi
""")
    apt.chmod(0o755)
    tools.add(apt)
    monkeypatch.setattr(box_setup, "APT_GET", apt)
    calls = env / "calls"
    monkeypatch.setenv("CALLS", str(calls))
    monkeypatch.setenv("UPDATED", str(env / "updated"))
    monkeypatch.setenv("MIRROR", mirror)

    script = box_setup.install_plan()["command"][-1]
    result = subprocess.run(["/bin/sh", "-c", script], capture_output=True, text=True)
    assert calls.read_text().splitlines() == commands
    if success:
        assert result.returncode == 0 and result.stdout.strip() == "Setting up strace"
    else:
        assert result.returncode != 0 and result.stderr.strip() == "E: Could not resolve the package server"


@pytest.mark.parametrize("core_args", [{"mode": Mode(False, explicit=True)},
                                      {"parent": ["aqt-desktop", "claude", "systemd"]}])
def test_read_only_and_agent_refuse_every_guided_write(env, core_args, monkeypatch):
    core = core_for(**core_args)

    def forbidden(_body):
        pytest.fail("setup tried to elevate in read-only mode")

    monkeypatch.setattr(box_setup, "fix_box", forbidden)
    writes = {
        "/api/setup/practice": {},
        "/api/setup/state": {"step": "cover"},
        "/api/projects/git-init": {"project": str(env)},
        "/api/settings/timestamp": {"url": "https://tsa.example.invalid"},
        "/api/settings/autostart": {"on": True},
        "/api/settings/autostart/authorize": {"on": True},
        "/api/setup/box/fix": {"allow": True},
    }
    for path, body in writes.items():
        response = post(core, path, body)
        assert response.status == 403 and response.body["message_code"].startswith("ui.setup."), path
    assert not (env / ".git").exists() and not (env / "config").exists() and not (env / "state").exists()
