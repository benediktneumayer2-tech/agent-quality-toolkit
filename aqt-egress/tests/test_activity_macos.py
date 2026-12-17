"""S6 acceptance through the core and the real macOS box, with Terminal replaced by a subprocess."""

import io
import json
import os
import shlex
import socket
import subprocess
import sys
import time
import tomllib
from pathlib import Path

import pytest

from aqt_evidence import platform, read_jsonl

from test_box_macos import EXTERNAL_NETWORK, trail

MACOS = pytest.mark.skipif(not platform.IS_MACOS, reason="this acceptance runs the real macOS Seatbelt box")
# the box sign-in a person saved with `claude setup-token`; the Keychain is faked in the launcher
TOKEN = "sk-ant-oat01-" + "acceptance" * 8


@pytest.fixture
def ui_src(monkeypatch):
    source = Path(__file__).resolve().parents[2] / "aqt-ui" / "src"
    monkeypatch.syspath_prepend(str(source))
    return source


@pytest.mark.skipif(platform.IS_WINDOWS, reason="POSIX launcher paths and permissions")
@pytest.mark.parametrize("npm, web_search", [(False, None), (True, "disabled")])
def test_prepare_codex_in_the_macos_box(env, monkeypatch, ui_src, npm, web_search):
    from aqt_egress import box
    from aqt_ui.activity import SessionLog
    from aqt_ui.activity_macos import prepare

    env = env.resolve()
    home = Path.home().resolve()
    state = home / ".codex"
    project = env / "project"
    bin_dir = env / "bin"
    temp = env / "with spaces" / "tmp"
    for path in (state, project, bin_dir, temp):
        path.mkdir(parents=True)
    if web_search:
        (state / "config.toml").write_text(f'web_search = "{web_search}"\n')
    (state / "work.config.toml").touch()
    (state / "skills").mkdir()
    marker = temp / "read-only"
    marker.touch()
    launcher = bin_dir / "codex"
    if npm:
        package = env / "lib" / "node_modules" / "@openai" / "codex"
        binary = package / "bin" / "codex.js"
        binary.parent.mkdir(parents=True)
        binary.touch(mode=0o700)
        launcher.symlink_to(binary)
        native_package = package.with_name("codex-darwin-arm64")
        native_package.mkdir()
        node = env / "lib" / "node"
        node.touch(mode=0o700)
        (bin_dir / "node").symlink_to(node)
        prefix = [str(node), str(binary)]
    else:
        launcher.touch(mode=0o700)
        prefix = [str(launcher)]
    monkeypatch.setenv("PATH", os.pathsep.join((str(bin_dir), os.defpath)))
    monkeypatch.setenv("CODEX_HOME", str(env / "ignored-codex-home"))

    command, access, launch_env, mounts, _ = prepare(SessionLog(env / "log"), project, "codex", temp,
                                                    temp.parent / "hook.sock", marker, 40123)
    flags = ["--no-daemon", "-c", 'cli_auth_credentials_store="file"',
             "--sandbox", "danger-full-access", "--ask-for-approval", "on-request", "--dangerously-bypass-hook-trust"]
    expected = prefix + flags + ([] if web_search else ["-c", 'web_search="cached"'])
    assert command[:len(expected)] == expected
    overrides = command[len(expected):]
    assert overrides[::2] == ["-c", "-c", "-c"]
    hooks = {}
    for override in overrides[1::2]:
        hooks.update(tomllib.loads(override)["hooks"])
    assert list(hooks) == ["SessionStart", "PreToolUse", "PostToolUse"]
    hook_bin = temp.parent / "bin"
    for [group] in hooks.values():
        [handler] = group["hooks"]
        assert handler["type"] == "command"
        assert shlex.split(handler["command"]) == [str(hook_bin / "aqt-trail"), "hook", "codex", "--activity"]
    assert (hook_bin / "aqt-trail").is_file() and hook_bin in access.read_only
    assert launch_env["PATH"].split(os.pathsep)[0] == str(hook_bin)
    assert launch_env["AQT_ACTIVITY_HOOK_SOCKET"] == str(temp.parent / "hook.sock")
    assert launch_env["CODEX_HOME"] == str(state)
    assert launch_env["TMPDIR"] == str(temp)
    assert launch_env["SSL_CERT_FILE"] == str(temp.parent / "ca-bundle.pem")
    assert launch_env["HTTPS_PROXY"] == "http://127.0.0.1:40123"
    assert "CLAUDE_CODE_TMPDIR" not in launch_env
    assert state in access.writable and state / "config.toml" not in access.read_only
    assert {state / "skills", state / "work.config.toml"} <= set(access.read_only)
    assert access.services == () and home / "Library" / "Keychains" in access.hidden
    assert {"mode": "write", "code": "harness_state", "path": str(state), "by_user": False} in mounts.grants()
    profile = "\n".join(box._seatbelt_grants(access, 40123))
    assert f'(subpath "{state / "hooks.json"}")' in profile and '[.]config[.]toml$' in profile
    assert f'(subpath "{state / "config.toml"}")' not in profile
    if npm:
        for root in (node, package, native_package):
            assert f'(subpath "{root}")' in profile
        assert {package, native_package, bin_dir / "node"} <= set(access.read_only)

HARNESS = r"""
import errno
import json
import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

test = json.loads(Path("fixture.json").read_text())
tmp = Path(os.environ["TMPDIR"])
assert Path.home() == Path(test["home"])
assert tmp.is_dir() and tmp != Path(test["shared_tmp"])
assert os.environ.get("CLAUDE_CODE_TMPDIR") == str(tmp)  # else Claude Code tries /tmp/claude-<uid>
assert os.environ.get("CLAUDE_CODE_OAUTH_TOKEN") == test["token"]  # the box sign-in, read outside the box
for name, value in os.environ.items():
    assert name not in ("PYTHONHOME", "PYTHONPATH", "GTK_THEME", "GI_TYPELIB_PATH"), name
    assert not name.startswith(("_PYI_", "DYLD_")), name
    assert ".app/Contents/" not in value, name


def refuse(action):
    try:
        action()
    except PermissionError as error:
        assert error.errno in (errno.EPERM, errno.EACCES)
    else:
        raise AssertionError("the box allowed an outside operation")


def connect(family, address):
    with socket.socket(family) as sock:
        sock.settimeout(1)
        sock.connect(address)


def refuse_direct(family, kind, address):
    with socket.socket(family, kind) as sock:
        sock.settimeout(1)
        start = time.monotonic()
        try:
            sock.connect(address)
        except OSError as error:
            assert (error.errno, error.strerror) == (errno.EPERM, os.strerror(errno.EPERM)), error
            assert time.monotonic() - start < 0.5
        else:
            raise AssertionError("the box allowed a direct connection")


refuse(lambda: (Path.home() / "outside-grant").write_text("outside"))
refuse(lambda: (Path.home() / ".ssh" / "known_hosts").read_text())
# Seatbelt decides by path, so a hard link from a writable folder is the classic way around a hidden file:
# creating the link or reading through it must fail.
link = Path.cwd() / "hidden-link"
try:
    os.link(Path.home() / ".ssh" / "known_hosts", link)
except PermissionError as error:
    assert error.errno in (errno.EPERM, errno.EACCES)
else:
    try:
        refuse(lambda: link.read_text())
    finally:
        link.unlink()
refuse(lambda: connect(socket.AF_INET, ("127.0.0.1", test["outside_port"])))
recorder_port = int(os.environ["HTTPS_PROXY"].rsplit(":", 1)[1])
proxies = {name: os.environ.pop(name) for name in list(os.environ) if name.lower().endswith("_proxy")}
try:
    refuse_direct(socket.AF_INET, socket.SOCK_STREAM, ("1.1.1.1", 443))
    refuse_direct(socket.AF_INET, socket.SOCK_STREAM, ("1.1.1.1", recorder_port))
    refuse_direct(socket.AF_INET, socket.SOCK_DGRAM, ("1.1.1.1", 53))
    refuse_direct(socket.AF_INET, socket.SOCK_DGRAM, ("127.0.0.1", recorder_port))
    refuse_direct(socket.AF_INET6, socket.SOCK_STREAM, ("::1", recorder_port))
finally:
    os.environ.update(proxies)
refuse(lambda: connect(socket.AF_UNIX, test["outside_socket"]))
refuse(lambda: os.kill(os.getppid(), signal.SIGSTOP))

for command in (["/usr/bin/open", "-a", "Calculator"],
                ["/usr/bin/osascript", "-e", "return 1"],
                ["/bin/launchctl", "submit", "-l", "org.aqt.s6." + os.environ["AQT_SESSION_ID"], "--", "/usr/bin/true"],
                ["/usr/bin/security", "find-generic-password", "-s", "test", str(tmp / "test.keychain-db")]):
    refuse(lambda: subprocess.run(command, capture_output=True, timeout=4))

# Path aliases must keep the same boundary. A socket created in the session works.
alias = tmp / "alias.sock"
alias.symlink_to(test["outside_socket"])
refuse(lambda: connect(socket.AF_UNIX, str(alias)))
alias.unlink()
with socket.socket(socket.AF_UNIX) as server:
    inside = str(tmp / "inside.sock")
    server.bind(inside)
    server.listen(1)
    connect(socket.AF_UNIX, inside)
Path(inside).unlink()

Path("notes.txt").write_text("observed file\n")
hook = {"hook_event_name": "PostToolUse", "session_id": "stand-in", "cwd": os.getcwd(),
        "tool_name": "Bash", "tool_use_id": "scripted-tool", "tool_input": {"command": "echo probe"}}
subprocess.run(["aqt-trail", "hook", "claude-code"], input=json.dumps(hook), text=True, check=True, timeout=20)
crash = Path("crash").exists()
fallback = Path("fallback").exists()
if not crash:
    subprocess.run(["/usr/bin/curl", "--fail", "--silent", "--show-error", "--limit-rate", "160", "--max-time", "25",
                    "--cacert", "fixture-ca.pem", "--output", "example.html", test["fetch_url"]], check=True)
    # a program with the sign-in on its command line: the session log writes [hidden]
    subprocess.run(["/bin/sh", "-c", "/bin/sleep 1; /usr/bin/true", "sh", os.environ["CLAUDE_CODE_OAUTH_TOKEN"]], check=True)

# The usual detached job clears its environment. In tree mode it keeps the session marker.
if (child := os.fork()) == 0:
    os.setsid()
    if os.fork() == 0:
        Path("detached.pid").write_text(str(os.getpid()))
        if fallback:
            # Use the stand-in interpreter so macOS exposes the test process's environment.
            os.execve(sys.executable, [sys.executable, "-S", "-c", "import time; time.sleep(45)"],
                      {"AQT_AGENT_SESSION": os.environ["AQT_AGENT_SESSION"]})
        os.execve("/bin/sleep", ["sleep", "300"], {})
    os._exit(0)
os.waitpid(child, 0)
if fallback:
    attached = subprocess.Popen(["/bin/sleep", "300"], env={})
    Path("attached.pid").write_text(str(attached.pid))
if not crash:
    subprocess.run(["/bin/sleep", "2"], check=True)
    for _ in range(200):
        subprocess.run(["/usr/bin/true"], check=True)
Path("ready.tmp").write_text(json.dumps({"temp": str(tmp), "pid": os.getpid()}))
Path("ready.tmp").rename("ready.json")
if not crash:
    while not (duration := Path("duration.txt")).is_file():
        time.sleep(0.02)
    for _ in range(50):
        subprocess.run(["/bin/sleep", duration.read_text()], check=True)
    Path("sample-complete").touch()
while not Path("finish").is_file():
    time.sleep(0.02)
raise SystemExit(7)
"""


CODEX = """
import json
import os
import subprocess
import sys
import tomllib
from pathlib import Path

flags = [
    "--no-daemon", "-c", 'cli_auth_credentials_store="file"',
    "--sandbox", "danger-full-access", "--ask-for-approval", "on-request",
    "--dangerously-bypass-hook-trust", "-c", 'web_search="cached"',
]
assert sys.argv[1:1 + len(flags)] == flags
hooks = {}
for override in sys.argv[len(flags) + 2::2]:
    hooks.update(tomllib.loads(override)["hooks"])

def report(event, **fields):
    payload = {"hook_event_name": event, "session_id": "codex-stand-in", "cwd": os.getcwd(), **fields}
    subprocess.run(["/bin/sh", "-c", hooks[event][0]["hooks"][0]["command"]],
                   input=json.dumps(payload), text=True, check=True, timeout=10)

report("SessionStart")
command = "/bin/sleep 1; /usr/bin/true"
tool = {"tool_name": "Bash", "tool_use_id": "codex-tool", "tool_input": {"command": command}}
report("PreToolUse", **tool)
subprocess.run(["/bin/sh", "-c", command], check=True)
report("PostToolUse", **tool)

state = Path(os.environ["CODEX_HOME"])
assert state == Path.home() / ".codex"
assert (state / "hooks.json").read_text() == "{}"
for name in ("hooks.json", "new.config.toml", "skills/example.md", "rules", "plugins", "AGENTS.md"):
    try:
        (state / name).write_text("protected")
    except PermissionError:
        pass
    else:
        raise AssertionError(f"{name} must be read-only")
for name in ("sessions", "log"):
    (state / name).mkdir()
    (state / name / "example").touch()
(state / "state.sqlite").touch()
for name, text in (("auth.json", "{}"), ("config.toml", "# folder trusted")):
    pending = state / "pending"
    pending.write_text(text)
    pending.replace(state / name)
(Path(os.environ["TMPDIR"]) / "work").touch()
Path("codex-edit.txt").write_text("observed Codex file")
"""


def _claude_stand_in(project, program):
    harness = Path.home().resolve() / ".local" / "bin" / "claude"
    harness.parent.mkdir(parents=True)
    (project / "stand-in.py").write_text(program, encoding="utf-8")
    harness.write_text("#!/bin/sh\nexec " + shlex.join([sys.executable, "-S", str(project / "stand-in.py")]) + "\n")
    harness.chmod(0o700)
    return harness


@pytest.fixture
def activity_terminal(env, monkeypatch, ui_src):
    from aqt_ui import activity

    children = []
    output = env / "terminal.txt"
    test_hosts = {}

    def headless(command, project):
        poison = ("PYTHONHOME", "PYTHONPATH", "_PYI_APPLICATION_HOME_DIR",
                  "GTK_THEME", "GI_TYPELIB_PATH", "DYLD_LIBRARY_PATH")
        with monkeypatch.context() as bundle:
            bundle.setattr(sys, "frozen", True, raising=False)
            for name in poison:
                bundle.setenv(name, "/test/Bundle.app/Contents/Resources")
            environ = activity.system_env()
            assert not set(poison).intersection(environ)
        environ["PYTHONPATH"] = str(ui_src)
        environ["GTK_THEME"] = "mock-bundle-theme"
        # The launcher reads the box sign-in from a faked Keychain (the token comes in its environment, not argv).
        environ["AQT_TEST_BOX_TOKEN"] = TOKEN
        patches = ("import os; from aqt_ui import claude_login; token = os.environ.pop('AQT_TEST_BOX_TOKEN'); "
                   "claude_login.read = lambda: token; ")
        if test_hosts:
            patches += ("from functools import partial; from aqt_egress import proxy; "
                        f"proxy.Egress = partial(proxy.Egress, test_hosts={test_hosts!r}); ")
        if (project / "fallback").exists():
            patches += ("from aqt_ui import activity_macos_process as mac; "
                        "mac.Members.self_test = lambda *_: False; mac._pid_marker = lambda: 41234; ")
        command = [command[0], "-c", "import runpy, sys; " + patches
                   + "sys.argv = sys.argv[1:]; runpy.run_module(sys.argv[0], run_name='__main__')", *command[2:]]
        with output.open("wb") as stream:
            launcher = subprocess.Popen(command, cwd=project, env=environ, start_new_session=True,
                                        stdin=subprocess.DEVNULL, stdout=stream, stderr=stream)
        children.append(launcher)
        return launcher

    monkeypatch.setattr(activity, "launch_terminal", headless)
    try:
        yield children, output, test_hosts
    finally:
        for child in children:
            if child.poll() is None:
                child.kill()
                child.wait(10)


@MACOS
def test_core_observes_and_reaps_macos_sessions(env, trail, monkeypatch, ui_src, upstream, activity_terminal):
    from aqt_ui import activity
    from aqt_ui.activity_macos_process import Members
    from aqt_ui.box_setup import box_status
    from aqt_ui.config import UiConfig
    from aqt_ui.core import Core, serve
    from aqt_ui.guard import Guard, Mode

    env = env.resolve()
    project = env / "project"
    project.mkdir()
    home = Path.home().resolve()
    (home / ".ssh").mkdir()
    (home / ".ssh" / "known_hosts").write_text("synthetic\n")
    harness = _claude_stand_in(project, HARNESS)
    (project / "fixture-ca.pem").write_bytes(Path(upstream.ca).read_bytes())
    fetch_url = "https://upstream.test/stream"
    children, output, test_hosts = activity_terminal
    test_hosts["upstream.test"] = f"127.0.0.1:{upstream.https_port}"

    expected = {"platform": "macos", "contained": True, "services": [],
                "coverage": {"programs": "sampled", "connections": "all", "files": "all"}}
    mode = Mode(True)
    guard = Guard(mode, environ={}, peer_lookup=lambda *_: ["desktop", "launchd"])
    core = Core(UiConfig(projects=[project]), mode, guard)

    def api(method, path, *, query=None, body=None, status=200):
        answer = core.handle(method, "/api/" + path, query or {}, body)
        assert answer.status == status, (path, answer.status, answer.body,
                                         output.read_text(errors="replace") if output.is_file() else "")
        return answer.body

    def until(check, timeout=30, *, launcher=None):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if result := check():
                return result
            if launcher is not None and launcher.poll() is not None:
                break
            time.sleep(0.01)
        pytest.fail("the session did not reach its expected state\n" + output.read_text(errors="replace")[-3000:])

    def ready():
        path = project / "ready.json"
        if path.is_file() and path.stat().st_size:
            return json.loads(path.read_text())

    def programs(route):
        return api("GET", route + "/events", query={"source": "program", "limit": "1000"})["events"]

    def own_processes(route, info):
        temp = Path(info["temp"])
        denied = next(Path(grant["path"]) for grant in api("GET", route)["grants"]
                      if grant["mode"] == "read" and Path(grant["path"]).parent == temp)
        allowed = next(path for path in temp.iterdir() if path != denied)
        return Members(allowed, denied)

    def assert_reaped(members, pids, started):
        deadline = started + 1
        while time.monotonic() < deadline:
            if not members.snapshot() and all(platform.process_info(pid) is None for pid in pids):
                return
            time.sleep(0.01)
        pytest.fail("Seatbelt session processes remained one second after the launcher was killed")

    with socket.socket(socket.AF_INET) as tcp, socket.socket(socket.AF_UNIX) as unix:
        tcp.bind(("127.0.0.1", 0))
        tcp.listen(1)
        unix.bind(str(Path(os.environ["XDG_RUNTIME_DIR"]).resolve() / "outside.sock"))
        unix.listen(1)
        (project / "fixture.json").write_text(json.dumps({
            "home": str(home), "outside_port": tcp.getsockname()[1], "outside_socket": unix.getsockname(),
            "shared_tmp": os.environ.get("TMPDIR", "/tmp"), "token": TOKEN, "fetch_url": fetch_url,
        }))
        body = {"project": str(project), "harness": "claude"}
        try:
            assert box_status()["available"], box_status()
            assert api("GET", "sessions") == {"sessions": [], "codex_file_login_missing": True}
            api("GET", "settings/observe-every-start", status=501)
            api("POST", "sessions", body={**body, "harness": "codex", "observe": False}, status=501)
            sid = api("POST", "sessions", body=body)["id"]
            route = f"sessions/{sid}"
            info = until(ready, launcher=children[-1])
            assert (project / "example.html").read_bytes() == b"data: one\n\ndata: two\n\ndata: three\n\n"
            running = api("GET", route)
            [lan_note] = [note for note in running["notes"]
                          if isinstance(note, dict) and note["code"] == "macos_lan_same_port"]
            assert lan_note["text"]
            sample = running["programs_sample"]
            assert running["membership"] == "sandbox"
            assert sample["looks"] >= 2 and sample["max_gap_s"] > 0
            assert sample["counter"] == "pid" and "total" not in sample
            duration = f'{sample["max_gap_s"] + 0.2:.6f}'
            duration_path = project / "duration.txt"
            duration_path.with_suffix(".tmp").write_text(duration)
            duration_path.with_suffix(".tmp").rename(duration_path)
            members = own_processes(route, info)
            detached = int((project / "detached.pid").read_text())
            pids = members.snapshot()
            assert {detached, info["pid"]} <= pids.keys()
            assert platform.process_environ(detached) == {}

            rows = programs(route)
            fetches = [row for row in rows if row["exe"] == "/usr/bin/curl" and fetch_url in row["argv"]]
            assert any(row["cwd"] == str(project) for row in fetches)
            assert len({(row["pid"], tuple(row["argv"])) for row in fetches}) == len(fetches)
            assert any(row["exe"] == "/bin/sleep" and row["argv"][-1:] == ["2"] for row in rows)
            job = next(row for row in rows if row["pid"] == detached and row["exe"] == "/bin/sleep"
                       and row["ended"] is None)
            assert job["detached"] and not job["exit_known"]
            until((project / "sample-complete").is_file, timeout=50 * float(duration) + 15, launcher=children[-1])
            rows = programs(route)
            assert len({row["pid"] for row in rows
                        if row["exe"] == "/bin/sleep" and row["argv"][-1:] == [duration]}) == 50
            shorts = len({row["pid"] for row in rows if row["exe"] == "/usr/bin/true"})

            assert serve(core, io.BytesIO(), io.BytesIO()) == 0
            core.recorder.close()
            core = Core(UiConfig(projects=[project]), mode, guard)
            core.activity.recover()
            assert api("GET", route)["state"] == "running"
            assert api("GET", "sessions")["sessions"][0]["id"] == sid
            (project / "finish").touch()
            assert children[-1].wait(15) == 7, output.read_text(errors="replace")
            assert not members.snapshot() and platform.process_info(detached) is None
            session = api("GET", route)
            assert session["state"] == "ended" and session["observed"] == "partial"
            assert {key: session[key] for key in expected} == expected
            assert "claude_box_login" in session["notes"]
            assert lan_note in session["notes"]
            final_sample = session["programs_sample"]
            assert final_sample["looks"] > sample["looks"]
            assert final_sample["max_gap_s"] >= sample["max_gap_s"]
            assert final_sample["counter"] == "pid" and final_sample["total"] >= 250
            print(f"macOS sample: {final_sample}, 50/50 at {duration}s, {shorts}/200 short programs")
            [harness_grant] = [row for row in session["grants"] if row["path"] == str(home / ".claude")]
            assert harness_grant["code"] == "harness_state_mac" and harness_grant["mode"] == "write"
            rows = programs(route)
            assert final_sample["seen"] == len({row["pid"] for row in rows}) <= final_sample["total"]
            assert any(row["argv"][-1:] == ["[hidden]"] for row in rows)
            leaks = [path for path in [*activity.folder().rglob("*"), Path(trail)]
                     if path.is_file() and TOKEN.encode() in path.read_bytes()]
            assert not leaks, leaks
            assert any(row["harness"] and row["exit_known"] and row["exit"] == 7 for row in rows)
            assert all(not row["exit_known"] and row["exit"] is None for row in rows if not row["harness"])
            [job] = [row for row in rows if row["seq"] == job["seq"]]
            assert job["ended"] and job["ended_by"] == "box"
            files = api("GET", route + "/events", query={"source": "file"})["events"]
            [note] = [row for row in files if row["path"] == "notes.txt"]
            assert note["change"] == "added" and note["diff"] == "observed file\n"
            connections = api("GET", route + "/events", query={"source": "connection"})["events"]
            assert any((row["host"], row["port"], row["via"], row["result"]) ==
                       ("upstream.test", 443, "recorder", "allowed")
                       for row in connections)
            records = list(read_jsonl(trail))
            assert any(row["data"].get("reported_from") == {"kind": "inside_session", "session": sid} for row in records)
            assert api("GET", route + "/check")["state"] == "match"
            log = activity.SessionLog(activity.folder() / sid)
            journal, digest = log.read()
            assert session["log_hash"] == digest
            anchors = [row for row in records if row["type"] == "activity.session"
                       and row["subject"].get("ref") == sid]
            assert [row["action"] for row in anchors] == ["started", "ended"]
            assert anchors[-1]["subject"]["sha256"] == digest
            for row in (journal[1], journal[max(journal)], *(anchor["data"] for anchor in anchors)):
                assert {key: row[key] for key in expected} == expected
                assert row["membership"] == "sandbox"
            assert journal[max(journal)]["programs_sample"] == final_sample
            assert anchors[-1]["data"]["programs_sample"] == {
                **final_sample, "max_gap_s": str(final_sample["max_gap_s"]),
            }
            if out := os.environ.get("S6_MAC_EVIDENCE"):
                paths = [(project, "<project>"), (home, "<home>"), (Path(info["temp"]).parent, "<session-runtime>"),
                         (env, "<test>"), (Path(sys.prefix), "<python>"), (Path(sys.base_prefix), "<base-python>"),
                         (ui_src.parents[2], "<checkout>")]
                lines = []
                for line in log.events.read_text(encoding="utf-8").splitlines():
                    row = json.loads(line)
                    fields = row.get("fields", row)
                    if "host" in fields:
                        fields["host"] = "<test-host>"
                    if fields.get("path") == "example.html" and fields.get("diff"):
                        fields["diff"] = "<downloaded example>"
                    lines.append(json.dumps(row, separators=(",", ":")).replace("upstream.test", "<test-host>"))
                redacted = "\n".join(lines) + "\n"
                for path, replacement in sorted(paths, key=lambda pair: -len(str(pair[0]))):
                    redacted = redacted.replace(str(path), replacement).replace(str(path.resolve()), replacement)
                Path(out).write_text(redacted, encoding="utf-8")

            codex = harness.with_name("codex")
            (project / "codex.py").write_text(CODEX, encoding="utf-8")
            codex.write_text("#!/bin/sh\nexec " + shlex.join([sys.executable, "-S", str(project / "codex.py")]) + ' "$@"\n')
            codex.chmod(0o700)
            monkeypatch.setenv("PATH", str(codex.parent) + os.pathsep + os.environ["PATH"])
            monkeypatch.delenv("SHELL", raising=False)
            state = home / ".codex"
            (state / "skills").mkdir(parents=True)
            (state / "hooks.json").write_text("{}")
            (state / "config.toml").touch()
            codex_sid = api("POST", "sessions", body={**body, "harness": "codex"})["id"]
            codex_route = "sessions/" + codex_sid
            assert children[-1].wait(15) == 0, output.read_text(errors="replace")
            session = api("GET", codex_route)
            assert session["harness"] == "codex" and session["contained"] and session["state"] == "ended"
            assert not api("GET", "sessions")["codex_file_login_missing"]
            assert not any(Path(g["path"]).exists() for g in session["grants"] if g["code"] == "box_home_tmp")
            files = api("GET", codex_route + "/events", query={"source": "file"})["events"]
            [config] = [row for row in files if row["place"] == "harness" and row["path"] == "config.toml"]
            assert config["runs_later"] and config["content_stored"] is False
            assert any(row["path"] == "codex-edit.txt" and row["change"] == "added" for row in files)
            [tool] = api("GET", codex_route + "/events", query={"source": "tool"})["events"]
            assert tool["call_id"] == "codex-tool" and tool["result"] == "ok"
            assert any(row.get("tool_call") == "codex-tool" for row in programs(codex_route))

            (project / "crash").touch()
            for membership in ("sandbox", "tree"):
                for name in ("finish", "ready.json", "detached.pid"):
                    (project / name).unlink(missing_ok=True)
                if membership == "tree":
                    (project / "fallback").touch()
                crashed_sid = api("POST", "sessions", body=body)["id"]
                route = "sessions/" + crashed_sid
                info = until(ready, launcher=children[-1])
                running = api("GET", route)
                assert running["membership"] == membership
                if membership == "tree":
                    sample = running["programs_sample"]
                    assert sample["counter"] == "pid" and sample["total"] is None
                members = own_processes(route, info)
                expected_pids = {info["pid"], int((project / "detached.pid").read_text())}
                if membership == "tree":
                    expected_pids.add(int((project / "attached.pid").read_text()))
                until(lambda: expected_pids <= {row["pid"] for row in programs(route)}, launcher=children[-1])
                pids = members.snapshot()
                assert expected_pids <= pids.keys()
                start = time.monotonic()
                children[-1].kill()
                children[-1].wait(1)
                assert_reaped(members, pids, start)
                # The cleanup process still owns the journal lock while it removes scratch files.
                crashed_log = activity.SessionLog(activity.folder() / crashed_sid)
                until(lambda: not crashed_log.launcher_alive(), timeout=5)
                core.activity.recover()
                assert api("GET", route)["state"] == "lost"
                journal, _ = crashed_log.read()
                finish = journal[max(journal)]
                assert finish["membership"] == membership and finish["programs_sample"]["looks"] >= 2
                if membership == "tree":
                    assert finish["programs_sample"]["total"] is None
        finally:
            core.recorder.close()


@MACOS
@EXTERNAL_NETWORK
def test_macos_activity_external_https_integration(env, trail, activity_terminal):
    from aqt_ui.config import UiConfig
    from aqt_ui.core import Core
    from aqt_ui.guard import Guard, Mode

    project = env.resolve() / "project"
    project.mkdir()
    _claude_stand_in(project, """\
import subprocess

subprocess.run(["/usr/bin/curl", "--fail", "--silent", "--show-error", "--max-time", "25",
                "--output", "example.html", "https://example.com/"], check=True)
""")
    mode = Mode(True)
    core = Core(UiConfig(projects=[project]), mode, Guard(mode, environ={}, peer_lookup=lambda *_: ["desktop", "launchd"]))
    children, output, _ = activity_terminal
    try:
        start = core.handle("POST", "/api/sessions", {}, {"project": str(project), "harness": "claude"})
        assert start.status == 200, start.body
        assert children[-1].wait(40) == 0, output.read_text(errors="replace")
        assert (project / "example.html").stat().st_size > 0
        reply = core.handle("GET", f"/api/sessions/{start.body['id']}/events", {"source": "connection"}, None)
        assert reply.status == 200, reply.body
        assert any((row["host"], row["port"], row["via"], row["result"]) == ("example.com", 443, "recorder", "allowed")
                   for row in reply.body["events"])
    finally:
        core.recorder.close()
