"""S6 acceptance through the core and the real macOS box, with Terminal replaced by a subprocess."""

import io
import json
import os
import shlex
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

from aqt_evidence import platform, read_jsonl

from test_box_macos import trail

pytestmark = pytest.mark.skipif(not platform.IS_MACOS, reason="this acceptance runs the real macOS Seatbelt box")

HARNESS = r"""
import errno
import json
import os
import socket
import subprocess
import time
from pathlib import Path

test = json.loads(Path("fixture.json").read_text())
tmp = Path(os.environ["TMPDIR"])
assert Path.home() == Path(test["home"])
assert tmp.is_dir() and tmp != Path(test["shared_tmp"])
for name in ("PYTHONHOME", "PYTHONPATH", "_PYI_APPLICATION_HOME_DIR", "GTK_THEME",
             "GI_TYPELIB_PATH", "DYLD_LIBRARY_PATH"):
    assert name not in os.environ, name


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


refuse(lambda: (Path.home() / "outside-grant").write_text("outside"))
refuse(lambda: (Path.home() / ".ssh" / "test-key").read_text())
refuse(lambda: connect(socket.AF_INET, ("192.0.2.1", 443)))
refuse(lambda: connect(socket.AF_INET, ("127.0.0.1", test["outside_port"])))
recorder_port = int(os.environ["HTTPS_PROXY"].rsplit(":", 1)[1])
refuse(lambda: connect(socket.AF_INET6, ("::1", recorder_port)))
refuse(lambda: connect(socket.AF_UNIX, test["outside_socket"]))
refuse(lambda: os.kill(os.getppid(), 0))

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
if not Path("crash").exists():
    subprocess.run(["/usr/bin/curl", "--fail", "--silent", "--show-error", "--limit-rate", "160", "--max-time", "25",
                    "--output", "example.html", "https://example.com/"], check=True)

# The grandchild lives in a new POSIX session with an empty environment.
if (child := os.fork()) == 0:
    os.setsid()
    if os.fork() == 0:
        Path("detached.pid").write_text(str(os.getpid()))
        os.execve("/bin/sleep", ["sleep", "300"], {})
    os._exit(0)
os.waitpid(child, 0)
subprocess.run(["/bin/sleep", "2"], check=True)
for _ in range(200):
    subprocess.run(["/usr/bin/true"], check=True)
Path("ready.json").write_text(json.dumps({"temp": str(tmp), "pid": os.getpid()}))
while not Path("finish").is_file():
    time.sleep(0.02)
raise SystemExit(7)
"""


def test_core_observes_and_reaps_macos_sessions(env, trail, monkeypatch):
    ui_src = Path(__file__).resolve().parents[2] / "aqt-ui" / "src"
    monkeypatch.syspath_prepend(str(ui_src))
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
    (home / ".ssh" / "test-key").write_text("synthetic\n")
    harness = home / ".local" / "bin" / "claude"
    harness.parent.mkdir(parents=True)
    (project / "stand-in.py").write_text(HARNESS, encoding="utf-8")
    harness.write_text("#!/bin/sh\nexec " + shlex.join([sys.executable, "-S", str(project / "stand-in.py")]) + "\n")
    harness.chmod(0o700)

    expected = {"platform": "macos", "contained": True, "services": [],
                "coverage": {"programs": "sampled", "connections": "all", "files": "all"}}
    mode = Mode(True)
    guard = Guard(mode, environ={}, peer_lookup=lambda *_: ["desktop", "launchd"])
    core = Core(UiConfig(projects=[project]), mode, guard)
    children = []
    output = env / "terminal.txt"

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
        with output.open("wb") as stream:
            launcher = subprocess.Popen(command, cwd=project, env=environ, start_new_session=True,
                                        stdin=subprocess.DEVNULL, stdout=stream, stderr=stream)
        children.append(launcher)
        return launcher

    monkeypatch.setattr(activity, "launch_terminal", headless)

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
            "shared_tmp": os.environ.get("TMPDIR", "/tmp"),
        }))
        body = {"project": str(project), "harness": "claude"}
        try:
            assert box_status()["available"], box_status()
            assert api("GET", "sessions") == {"sessions": []}
            api("GET", "settings/observe-every-start", status=501)
            api("POST", "sessions", body={**body, "harness": "codex"}, status=501)
            sid = api("POST", "sessions", body=body)["id"]
            route = f"sessions/{sid}"
            info = until(ready, launcher=children[-1])
            members = own_processes(route, info)
            detached = int((project / "detached.pid").read_text())
            pids = members.snapshot()
            assert {detached, info["pid"]} <= pids.keys()
            assert platform.process_environ(detached) == {}

            rows = programs(route)
            fetches = [row for row in rows if row["exe"] == "/usr/bin/curl" and "https://example.com/" in row["argv"]]
            assert any(row["cwd"] == str(project) for row in fetches)
            assert len({(row["pid"], tuple(row["argv"])) for row in fetches}) == len(fetches)
            assert any(row["exe"] == "/bin/sleep" and row["argv"][-1:] == ["2"] for row in rows)
            job = next(row for row in rows if row["pid"] == detached and row["exe"] == "/bin/sleep"
                       and row["ended"] is None)
            assert job["detached"] and not job["exit_known"]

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
            [harness_grant] = [row for row in session["grants"] if row["path"] == str(home / ".claude")]
            assert harness_grant["code"] == "harness_state_mac" and harness_grant["mode"] == "write"
            rows = programs(route)
            assert any(row["harness"] and row["exit_known"] and row["exit"] == 7 for row in rows)
            assert all(not row["exit_known"] and row["exit"] is None for row in rows if not row["harness"])
            [job] = [row for row in rows if row["seq"] == job["seq"]]
            assert job["ended"] and job["ended_by"] == "box"
            files = api("GET", route + "/events", query={"source": "file"})["events"]
            [note] = [row for row in files if row["path"] == "notes.txt"]
            assert note["change"] == "added" and note["diff"] == "observed file\n"
            connections = api("GET", route + "/events", query={"source": "connection"})["events"]
            assert any((row["host"], row["port"], row["via"], row["result"]) == ("example.com", 443, "recorder", "allowed")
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
            if out := os.environ.get("S6_MAC_EVIDENCE"):
                paths = [(project, "<project>"), (home, "<home>"), (Path(info["temp"]).parent, "<session-runtime>"),
                         (env, "<test>"), (Path(sys.prefix), "<python>"), (Path(sys.base_prefix), "<base-python>"),
                         (ui_src.parents[2], "<checkout>")]
                redacted = log.events.read_text(encoding="utf-8")
                for path, replacement in sorted(paths, key=lambda pair: -len(str(pair[0]))):
                    redacted = redacted.replace(str(path), replacement).replace(str(path.resolve()), replacement)
                Path(out).write_text(redacted, encoding="utf-8")

            for name in ("finish", "ready.json", "detached.pid"):
                (project / name).unlink()
            (project / "crash").touch()
            crashed_sid = api("POST", "sessions", body=body)["id"]
            route = "sessions/" + crashed_sid
            info = until(ready, launcher=children[-1])
            members = own_processes(route, info)
            pids = members.snapshot()
            assert {info["pid"], int((project / "detached.pid").read_text())} <= pids.keys()
            start = time.monotonic()
            children[-1].kill()
            children[-1].wait(1)
            assert_reaped(members, pids, start)
            # The cleanup process still owns the journal lock while it removes scratch files.
            crashed_log = activity.SessionLog(activity.folder() / crashed_sid)
            until(lambda: not crashed_log.launcher_alive(), timeout=5)
            core.activity.recover()
            assert api("GET", route)["state"] == "lost"
        finally:
            for child in children:
                if child.poll() is None:
                    child.kill()
                    child.wait(10)
