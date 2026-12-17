"""macOS: Claude Code's sign-in for AQT's box. A token from `claude setup-token` is kept in the Keychain under AQT's own
item and reaches only the boxed Claude Code's environment: never a command line, a file, a log, a record or an answer.
`security` is faked here; no test touches a real Keychain."""

import json
import os
import shlex
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from aqt_ui import activity, claude_login
from aqt_ui.activity import SessionLog, folder
from aqt_ui.activity_events import stamp
from aqt_ui.config import UiConfig
from aqt_ui.core import Core
from aqt_ui.guard import Guard, Mode

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the box sign-in is for macOS (POSIX accounts)")
TOKEN = "sk-ant-oat01-" + "Zx8_kQ-" * 14 + "AA"


class FakeSecurity:
    """/usr/bin/security with one in-memory keychain: the commands AQT sends, and what each got on stdin."""

    def __init__(self, *, locked=False):
        self.items: dict[tuple[str, str], str] = {}
        self.calls: list[tuple[list[str], str | None]] = []
        self.locked = locked

    def __call__(self, argv, *, input=None, capture_output=True, text=True, timeout=None, env=None):
        assert argv[0] == claude_login.SECURITY and capture_output and text
        self.calls.append((list(argv), input))
        args = argv[1:]
        if args == ["-i"]:
            [line] = input.splitlines()
            args = shlex.split(line)
        def done(code, out=""):
            return subprocess.CompletedProcess(argv, code, out, "")
        if self.locked:
            return done(36)                                   # errSecInteractionNotAllowed
        command, rest = args[0], args[1:]
        options, words = {}, iter(rest)
        for word in words:
            options[word] = True if word in ("-U", "-w") else next(words)
        key = options.get("-a"), options.get("-s")
        if command == "add-generic-password":
            assert "-U" in rest and "-w" not in rest
            self.items[key] = bytes.fromhex(options["-X"]).decode()
            return done(0)
        if command == "find-generic-password":
            if key not in self.items:
                return done(44)
            attributes = (f'keychain: "login.keychain-db"\nclass: "genp"\nattributes:\n    "mdat"<timedate>='
                          f'0x32303236313230353038303432365A00  "20261205080426Z\\000"\n    "svce"<blob>="{key[1]}"\n')
            return done(0, self.items[key] + "\n" if "-w" in rest else attributes)
        if command == "delete-generic-password":
            return done(0 if self.items.pop(key, None) is not None else 44)
        raise AssertionError(args)


def fake_subprocess(run):
    return SimpleNamespace(run=run, CompletedProcess=subprocess.CompletedProcess,
                           TimeoutExpired=subprocess.TimeoutExpired, DEVNULL=subprocess.DEVNULL)


@pytest.fixture
def keychain(monkeypatch):
    """The fake security, for claude_login only, which acts as on a Mac."""
    fake = FakeSecurity()
    monkeypatch.setattr(claude_login, "subprocess", fake_subprocess(fake))
    monkeypatch.setattr(claude_login, "_macos", lambda: None)
    return fake


def human_core(mode=None):
    mode = mode or Mode(True)
    return Core(UiConfig(), mode, Guard(mode, environ={}, peer_lookup=lambda *_: ["desktop", "launchd"]))


def test_the_token_goes_to_the_keychain_on_stdin_and_never_on_a_command_line(env, keychain):
    assert claude_login.status() == {"saved": False, "saved_at": None, "command": "claude setup-token"}
    assert claude_login.read() is None
    assert claude_login.save(f"  {TOKEN[:30]}\n {TOKEN[30:70]}\r\n{TOKEN[70:]}\n") == {"ok": True, "saved": True}
    account = claude_login._account()
    assert keychain.items == {(account, "Agent Quality Toolkit - Claude Code in the box"): TOKEN}
    for argv, stdin in keychain.calls:
        assert TOKEN not in " ".join(argv)
        assert stdin is None or TOKEN not in stdin                   # hex-encoded, as Claude Code does it
    [(argv, stdin)] = [call for call in keychain.calls if call[1]]
    assert argv[1:] == ["-i"] and stdin.startswith(f'add-generic-password -U -a "{account}" -s "')
    assert TOKEN.encode().hex() in stdin
    assert claude_login.status() == {"saved": True, "saved_at": "2026-12-05T08:04:26Z", "command": "claude setup-token"}
    assert claude_login.read() == TOKEN
    status_calls = [argv for argv, _ in keychain.calls if argv[1] == "find-generic-password" and "-w" not in argv]
    assert status_calls                                                 # the status never asks for the token
    assert claude_login.save(TOKEN[:-2] + "BB")["saved"] and claude_login.read() == TOKEN[:-2] + "BB"
    assert claude_login.remove() == {"ok": True, "saved": False}
    assert claude_login.read() is None and claude_login.remove()["saved"] is False     # absent twice is fine


@pytest.mark.parametrize("token, code", [
    ("", "claude_login_input"), ("sk-ant-oat01-short", "claude_login_input"), ("token " + TOKEN, "claude_login_input"),
    ("sk-ant-" + "x" * 40, "claude_login_input"), ("sk-ant-oatXY-" + "x" * 40, "claude_login_input"),
    ("sk-ant-oat01-" + "x" * 401, "claude_login_input"), (TOKEN + "!", "claude_login_input"),
    (None, "claude_login_input"), (42, "claude_login_input"), ("sk-ant-api03-" + "x" * 90, "claude_login_api_key"),
])
def test_only_a_sign_in_token_is_saved(env, keychain, token, code):
    with pytest.raises(activity.ActivityProblem) as error:
        claude_login.save(token)
    assert error.value.code == code and error.value.status == 400
    assert not keychain.calls
    if code == "claude_login_api_key":
        assert "This is an API key." in str(error.value) and "sk-ant-oat" in str(error.value)


def test_oat02_tokens_are_saved_too(env, keychain):
    assert claude_login.save(TOKEN.replace("oat01", "oat02"))["saved"]
    assert claude_login.read().startswith("sk-ant-oat02-")


def test_a_locked_keychain_says_so(env, keychain):
    keychain.locked = True
    for call in (claude_login.status, claude_login.read, claude_login.remove, lambda: claude_login.save(TOKEN)):
        with pytest.raises(activity.ActivityProblem) as error:
            call()
        assert error.value.code == "claude_login_keychain"
    assert "Unlock it in Keychain Access" in str(error.value)


def test_the_api_saves_replaces_and_removes_without_echoing_the_token(env, keychain):
    lines = []
    core = Core(UiConfig(), Mode(True), Guard(Mode(True), environ={}, peer_lookup=lambda *_: ["desktop", "launchd"]),
                log=lines.append)
    route = "/api/settings/claude-login"
    assert core.handle("GET", route, {}).body == {"saved": False, "saved_at": None, "command": "claude setup-token"}
    answer = core.handle("POST", route, {}, {"token": TOKEN})
    assert answer.status == 200 and answer.body == {"ok": True, "saved": True}
    assert core.handle("GET", route, {}).body["saved"] is True
    refused = core.handle("POST", route, {}, {"token": TOKEN + "!"})
    assert refused.status == 400 and refused.body["reason_code"] == "claude_login_input"
    assert core.handle("POST", route + "/remove", {}, {}).body == {"ok": True, "saved": False}
    assert core.handle("GET", route, {}).body["saved"] is False
    assert core.handle("POST", route + "/other", {}, {}).status == 404
    for text in [*lines, json.dumps(answer.body), json.dumps(refused.body)]:
        assert TOKEN not in text


def test_an_unexpected_error_logs_no_token(env, keychain, monkeypatch):
    lines = []
    core = Core(UiConfig(), Mode(True), Guard(Mode(True), environ={}, peer_lookup=lambda *_: ["desktop", "launchd"]),
                log=lines.append)

    def broken(token):
        raise RuntimeError(f"failed with {token}")
    monkeypatch.setattr(claude_login, "save", broken)
    answer = core.handle("POST", "/api/settings/claude-login", {}, {"token": TOKEN})
    assert answer.status == 500 and TOKEN not in json.dumps(answer.body)
    assert any("RuntimeError" in line for line in lines) and not any(TOKEN in line for line in lines)


@pytest.mark.parametrize("mode,peer", [(Mode(False, explicit=True), ["desktop", "launchd"]),
                                       (Mode(False, "agent session"), ["desktop", "launchd"]),
                                       (Mode(True), ["desktop", "claude", "launchd"])])
def test_read_only_and_agents_cannot_change_it(env, keychain, mode, peer):
    core = Core(UiConfig(), mode, Guard(mode, environ={}, peer_lookup=lambda *_: peer))
    for tail in ("", "/remove", "/terminal"):
        assert core.handle("POST", "/api/settings/claude-login" + tail, {}, {"token": TOKEN}).status == 403
    assert not keychain.items and not [argv for argv, _ in keychain.calls if argv[1] != "find-generic-password"]


def test_other_systems_have_no_box_sign_in(env, monkeypatch):
    monkeypatch.setattr(claude_login, "platform", SimpleNamespace(IS_MACOS=False))
    monkeypatch.setattr(claude_login, "subprocess", fake_subprocess(lambda *a, **k: pytest.fail("no security call")))
    core = human_core()
    assert core.handle("GET", "/api/settings/claude-login", {}).status == 501
    assert core.handle("POST", "/api/settings/claude-login", {}, {"token": TOKEN}).status == 501


def test_terminal_runs_setup_token_outside_the_box(env, keychain, monkeypatch):
    opened = []

    def fake_open(argv, **kwargs):
        opened.append(argv)
        return subprocess.CompletedProcess(argv, 0)
    monkeypatch.setattr(claude_login.subprocess, "run", fake_open)
    assert human_core().handle("POST", "/api/settings/claude-login/terminal", {}, {}).body == {"ok": True}
    [[program, flag, app, script]] = opened
    assert (program, flag, app) == ("/usr/bin/open", "-a", "Terminal")
    text = Path(script).read_text()
    assert text.startswith("#!/bin/sh\nrm -f -- \"$0\"\n") and "\nclaude setup-token\n" in text
    assert Path(script).stat().st_mode & 0o777 == 0o700
    monkeypatch.setattr(claude_login.subprocess, "run", lambda argv, **kwargs: subprocess.CompletedProcess(argv, 1))
    answer = human_core().handle("POST", "/api/settings/claude-login/terminal", {}, {})
    assert answer.status == 503 and answer.body["reason_code"] == "activity_terminal" and not Path(script).exists()


@pytest.mark.skipif(sys.platform == "win32", reason="the macOS launcher's POSIX paths")
def test_a_faked_mac_start_gives_the_token_to_the_box_only(env, trail, keychain, monkeypatch):
    """The core writes Start.command, the launcher reads the token outside the box and adds it to the box's
    environment (prepare's environment stands in: it never holds the token, and the recorder it needs is not part of
    aqt-ui's tests); a program line and a file change that hold the token are logged as [hidden]. Afterwards no file of
    the session, no Start.command and no trail record holds it. The real start runs in aqt-egress's macOS test."""
    from aqt_ui import activity_macos
    from aqt_ui.activity_grants import Mounts
    from conftest import trail_records

    claude_login.save(TOKEN)
    project = env.resolve() / "project"
    project.mkdir()
    session, directory = activity.new_session()

    # the core: Start.command for Terminal (Launch Services is faked)
    started = []
    with monkeypatch.context() as patch:
        patch.setattr(activity_macos.subprocess, "Popen", lambda argv, **kwargs: started.append(argv))
        activity_macos.launch_terminal([sys.executable, "-m", "aqt_ui.activity_box", session, str(project), "claude"],
                                       project)
    [[_, _, _, script]] = started
    start_command = Path(script).read_text()

    # the launcher, outside the box
    log = SessionLog(directory)
    command, version = ["/Users/you/.local/bin/claude", "--strict-mcp-config"], "2.1.337"
    box_env = {"HOME": str(Path.home()), "PATH": "/usr/bin:/bin", "AQT_SESSION_ID": session}
    mounts = Mounts()
    mounts.add(project, project, "write", "project")
    with log.claim() as claimed:
        assert claimed
        activity_macos.claude_sign_in(log, box_env, mounts)
        assert box_env["CLAUDE_CODE_OAUTH_TOKEN"] == TOKEN and TOKEN not in " ".join(command)
        assert "CLAUDE_CODE_OAUTH_TOKEN" not in os.environ             # only the box's spawn gets it
        assert "claude_box_login" in mounts.notes
        coverage = {"programs": "sampled", "connections": "all", "files": "all"}
        start = log.start({"id": session, "project": str(project), "harness": "claude", "harness_version": version,
                           "platform": "macos", "contained": True, "services": [], "membership": "sandbox",
                           "started": stamp(), "ended": None, "state": "running", "observed": "partial",
                           "coverage": coverage, "grants": mounts.grants(), "notes": mounts.notes,
                           "counts": dict.fromkeys(coverage, 0), "end_reason": None})
        program = log.emit("program", pid=4242, exe="/usr/bin/curl",
                           argv=["curl", "-H", f"Authorization: Bearer {TOKEN}", "https://example.com/"])
        log.emit("file", path="notes.txt", change="added", diff=f"token={TOKEN}\n")
        log.update(program, exit=0, note=f"ran with {TOKEN}")
        log.finish("ended", "harness_exited", stamp(), coverage, start_record=start)
    log.clear_runtime()

    rows, _ = log.read()
    shown = Core(UiConfig(), Mode(False)).handle("GET", f"/api/sessions/{session}", {}).body
    assert rows[program]["argv"][2] == "Authorization: Bearer [hidden]" and rows[program]["note"] == "ran with [hidden]"
    assert "claude_box_login" in shown["notes"]
    texts = {"Start.command": start_command, "trail": json.dumps(trail_records(trail))}
    texts.update({str(path): path.read_text(errors="replace") for path in folder().rglob("*") if path.is_file()})
    assert len(texts) > 4 and any("[hidden]" in text for text in texts.values())
    for name, text in texts.items():
        assert TOKEN not in text, name
        assert TOKEN.encode().hex() not in text, name


def test_the_launcher_starts_without_a_token_when_the_keychain_has_none_or_fails(env, keychain, capsys):
    from aqt_ui import activity_macos

    class Notes:
        notes = []
    log = SessionLog(env / "log")
    box_env = {}
    activity_macos.claude_sign_in(log, box_env, Notes)
    assert box_env == {} and Notes.notes == []
    keychain.locked = True
    activity_macos.claude_sign_in(log, box_env, Notes)
    assert box_env == {} and Notes.notes == []
    words = capsys.readouterr().err
    assert "AQT could not use your Keychain." in words and "Schlüsselbund" in words


# -- tokens are masked wherever AQT writes records, on every platform --------------------------------------------------
REFRESH = "sk-ant-ort01-" + "Rf3_x-" * 12


def test_records_never_hold_a_claude_code_token():
    from aqt_evidence import actor, hide_secrets, new_record

    data = {"command": f"curl -H 'Authorization: Bearer {TOKEN}' https://api.example/", "args": ["--token", REFRESH],
            "output": f"accessToken={TOKEN}\nrefreshToken={REFRESH}\n", REFRESH: "a key", "nested": [{"x": (TOKEN, 1)}],
            "other": "sk-ant-api03-not-a-sign-in-token stays"}
    record = new_record("trail.event", actor("agent", "agent:test"), "tool.call", data=data, reason=f"saw {TOKEN}")
    text = json.dumps(record)
    assert TOKEN not in text and REFRESH not in text and "sk-ant-o" not in text
    assert record["data"]["command"] == "curl -H 'Authorization: Bearer [hidden]' https://api.example/"
    assert record["data"]["args"] == ["--token", "[hidden]"] and record["data"]["[hidden]"] == "a key"
    assert record["reason"] == "saw [hidden]" and "sk-ant-api03-not-a-sign-in-token" in text
    assert hide_secrets("no token here") == "no token here"


def test_hook_records_of_an_agent_that_prints_its_token_hold_no_token(env, trail):
    """aqt-trail's hook (self-started sessions, with excerpts) and the observed session's hook relay (its records go
    through record_hook): the command, the tool's arguments and its output."""
    from aqt_trail.hooks import hook_records
    from aqt_ui.activity_hooks import record_hook
    from conftest import trail_records

    payload = {"hook_event_name": "PostToolUse", "harness": "claude-code", "session_id": "s1", "cwd": str(env),
               "tool_name": "Bash", "tool_use_id": "toolu_1",
               "tool_input": {"command": f"echo {TOKEN}; curl -H 'x-token: {REFRESH}' https://example.com/"},
               "tool_response": {"stdout": f"{TOKEN}\n", "stderr": "", "interrupted": False}}
    records, _ = hook_records(payload, json.dumps(payload).encode(), excerpt_chars=4000)
    assert records and "echo [" in json.dumps(records)        # the excerpt keeps the command, without the token
    record_hook(payload, "s-relay")
    stored = json.dumps(trail_records(trail))
    assert "s-relay" in stored
    for text in (json.dumps(records), stored, trail.trail_path.read_text()):
        assert TOKEN not in text and REFRESH not in text


def test_the_session_log_masks_tokens_it_was_not_told_about(env):
    log = SessionLog(env / "s-pattern")
    (env / "s-pattern").mkdir()
    with log.claim():
        log.emit("program", argv=["sh", "-c", f"cat ~/.claude/.credentials.json # {REFRESH}"])
        log.save({"id": "s-pattern", "note": TOKEN})
    for name in ("events.jsonl", "session.json"):
        text = (env / "s-pattern" / name).read_text()
        assert "[hidden]" in text and TOKEN not in text and REFRESH not in text


def test_the_mac_program_sampler_reads_argv_only(monkeypatch):
    """KERN_PROCARGS2 holds argv and then the environment; what AQT records of a program is its argv."""
    import struct

    from aqt_evidence import platform

    argv = [b"/bin/sh", b"-c", b"sleep 1"]
    environ = [b"HOME=/Users/you", f"CLAUDE_CODE_OAUTH_TOKEN={TOKEN}".encode()]
    raw = struct.pack("=i", len(argv)) + b"/bin/sh\0\0\0" + b"\0".join(argv + environ) + b"\0\0"
    monkeypatch.setattr(platform, "IS_LINUX", False)
    monkeypatch.setattr(platform, "IS_MACOS", True)
    monkeypatch.setattr(platform, "_sysctl", lambda mib: raw)
    assert platform.process_cmdline(4242) == ["/bin/sh", "-c", "sleep 1"]

