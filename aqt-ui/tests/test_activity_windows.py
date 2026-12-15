"""Exercise the Windows Activity path through two real core processes and a scripted agent."""
from contextlib import contextmanager, ExitStack
import json
import os
from pathlib import Path
from queue import Queue
import re
import socket
import subprocess
import sys
import threading
import time
import uuid
from xml.sax.saxutils import escape

import pytest

from aqt_evidence import platform
from aqt_ui.activity import folder, system_env
from aqt_ui.activity_grants import set_grant
from aqt_ui.config import config_home
from conftest import trail_records

pytestmark = pytest.mark.skipif(sys.platform != "win32" or sys.version_info < (3, 12),
                               reason="requires the Windows Job Object and the egress runtime")
HARNESS = Path(__file__).with_name("activity_windows_harness.py")


def wait_for(check, seconds=20):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if result := check():
            return result
        time.sleep(.1)
    raise AssertionError(f"Timed out waiting for {check.__name__}")


@contextmanager
def core(log: Path):
    code = "from aqt_ui.core import main; raise SystemExit(main(['--stdio']))"
    messages = Queue()
    with log.open("wb") as diagnostics, subprocess.Popen(
        [sys.executable, "-c", code], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=diagnostics,
        env=dict(os.environ, AQT_CORE_QUEUE_SECONDS="0"),
    ) as process:
        def read():
            for line in process.stdout:
                messages.put(json.loads(line))
            messages.put(None)

        threading.Thread(target=read, daemon=True).start()
        ready = messages.get(timeout=20)
        assert ready is not None, log.read_text(encoding="utf-8", errors="replace")
        assert ready["event"] == "ready" and ready["body"]["mode"]["decisions"], ready

        def call(method, path, body=None, *, status=200):
            process.stdin.write(json.dumps({"id": "1", "method": method, "path": path, "body": body}).encode() + b"\n")
            process.stdin.flush()
            answer = messages.get(timeout=100)
            if not answer or answer.get("status") != status:
                launchers = [p.read_text(encoding="utf-8", errors="replace")[-4000:]
                             for p in folder().glob("*/launcher.log")]
                raise AssertionError((method, path, answer, log.read_text(encoding="utf-8", errors="replace")[-4000:],
                                      launchers))
            return answer["body"]

        try:
            yield call
        finally:
            process.stdin.close()
            try:
                assert process.wait(15) == 0
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(10)
                raise


@contextmanager
def scheduled_test_task(root: Path):
    command = str(Path(os.environ["SystemRoot"]) / "System32" / "schtasks.exe")
    name = f"AQT-S6-test-{uuid.uuid4().hex}"
    path = root / "task.xml"
    args = subprocess.list2cmdline([str(HARNESS), "--outside-job", str(root / "outside-job.pid")])
    # On-demand only, with the current user's interactive token and ordinary rights.
    path.write_text(f'''<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <Principals><Principal id="User"><UserId>{escape(platform.user_id())}</UserId>
  <LogonType>InteractiveToken</LogonType><RunLevel>LeastPrivilege</RunLevel>
  </Principal></Principals>
  <Settings><DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries><ExecutionTimeLimit>PT1M</ExecutionTimeLimit></Settings>
  <Actions Context="User"><Exec><Command>{escape(sys.executable)}</Command><Arguments>{escape(args)}</Arguments></Exec></Actions>
</Task>''', encoding="utf-16")
    result = subprocess.run([command, "/create", "/tn", name, "/xml", str(path)], capture_output=True, timeout=15)
    assert result.returncode == 0, (result.stdout, result.stderr)
    try:
        yield name
    finally:
        subprocess.run([command, "/end", "/tn", name], capture_output=True, timeout=15)
        result = subprocess.run([command, "/delete", "/tn", name, "/f"], capture_output=True, timeout=15)
        assert result.returncode == 0, (result.stdout, result.stderr)


def event_rows(call, base):
    return call("GET", f"{base}/events?limit=1000")["events"]


def program(rows, name):
    return [row for row in rows if row["source"] == "program" and Path(row["exe"]).name.lower() == name]


def export_log(log: Path, root: Path, project: Path):
    dest = os.environ.get("S6_WINDOWS_SESSION_ARTIFACT")
    if not dest:
        return
    replacements = ((str(project), "<project>"), (str(root), "<test-root>"), (str(HARNESS), "<scripted-harness>"),
                    (sys.executable, "<python.exe>"), (sys._base_executable, "<python.exe>"),
                    (os.environ["SystemRoot"], "<windows>"))

    def redact(value):
        if isinstance(value, str):
            for path, replacement in replacements:
                value = re.sub(re.escape(path), replacement, value, flags=re.IGNORECASE)
            assert not re.search(r"(?<!\w)[A-Z]:[\\/]|\\\\[^\\]", value, re.IGNORECASE), value
        elif isinstance(value, dict):
            value = {key: redact(item) for key, item in value.items()}
        elif isinstance(value, list):
            value = [redact(item) for item in value]
        return value

    rows = (redact(json.loads(line)) for line in log.read_bytes().splitlines())
    Path(dest).write_bytes(b"".join(json.dumps(row).encode() + b"\n" for row in rows))


def test_windows_session_restart_and_job_cleanup(trail, env, monkeypatch):
    from aqt_ui.activity_win32 import (PROCESS_QUERY_LIMITED_INFORMATION, SYNCHRONIZE, checked, close_handle,
                                       open_process, stop_process, wait_handle)
    from aqt_ui.activity_windows import READY

    project, home, allowed, bin_dir = (env / name for name in ("test project", "home", "watched sibling", "test bin"))
    for path in (project, home / ".claude", allowed, bin_dir, config_home()):
        path.mkdir(parents=True, exist_ok=True)
    (project / "edited.txt").write_bytes(b"old content\n")
    (home / ".claude" / "settings.json").write_text('{"fixture": "initial"}', encoding="utf-8")
    diagnostics = env / "harness-output.log"
    (bin_dir / "claude.cmd").write_text(f'@echo off\n"{sys.executable}" "{HARNESS}" > "{diagnostics}" 2>&1\n',
                                        encoding="utf-8")
    (config_home() / "ui.toml").write_text(f"[changes]\nprojects = ['{project}']\n", encoding="utf-8")
    set_grant(project, str(allowed), "read")
    monkeypatch.setenv("PATH", str(bin_dir) + os.pathsep + os.environ["PATH"])

    with scheduled_test_task(env) as task, socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        listener.settimeout(85)
        port = listener.getsockname()[1]
        monkeypatch.setenv("S6_TASK_NAME", task)
        monkeypatch.setenv("S6_DIRECT_PORT", str(port))
        with core(env / "first-core.log") as call:
            status = call("GET", "/api/setup/box")
            assert not status["available"]
            assert call("GET", "/api/settings/observe-every-start", status=501)["reason_code"] == "activity_observe_shell"
            assert call("POST", "/api/sessions", {"project": str(project), "harness": "codex"},
                        status=501)["reason_code"] == "activity_codex_linux"
            sid = call("POST", "/api/sessions", {"project": str(project), "harness": "claude"})["id"]
            base = f"/api/sessions/{sid}"
            assert call("GET", base)["state"] == "running"
        try:
            with core(env / "restarted-core.log") as call:
                assert call("GET", base)["state"] == "running"
                conn, _ = listener.accept()
                with conn:
                    assert conn.recv(6) == b"direct"
                    time.sleep(2)
                wait_for((project / "exercise.done").is_file, 30)
                child = int((project / "child.pid").read_text())
                outside = int((env / "outside-job.pid").read_text())

                def reached():
                    session = call("GET", base)
                    rows = event_rows(call, base)
                    return (session, rows) if len([row for row in program(rows, "cmd.exe") if row["exit"] == 17]) == 200 else None

                session, rows = wait_for(reached)
                assert session["state"] == "running"
                assert any(row["pid"] == child and row["ended"] is None and row["background"]
                           for row in program(rows, "python.exe")), rows
                (project / "finish-session").touch()

                def ended():
                    latest = call("GET", base)
                    return latest if latest["state"] != "running" else None

                session = wait_for(ended)
                assert session["state"] == "ended" and session["end_reason"] == "harness_exited", session
                assert session["platform"] == "windows" and session["contained"] is False
                assert session["coverage"] == {"programs": "all", "connections": "limited", "files": "limited"}, session
                assert {Path(row["path"]) for row in session["watched"]} == {
                    project, home / ".claude", home / ".claude.json", allowed,
                }
                assert call("GET", "/api/sessions")["sessions"][0]["id"] == sid
                rows = event_rows(call, base)
                programs = [row for row in rows if row["source"] == "program"]
                assert len(programs) == session["counts"]["process_total"] == session["counts"]["programs"]
                commands = [row for row in program(rows, "cmd.exe") if row["exit"] == 17]
                assert len(commands) == 200 and all(row["argv"][-1] == "exit 17" for row in commands)
                breakaway = json.loads((project / "breakaway.json").read_bytes())
                assert breakaway.get("denied") or any(row["pid"] == breakaway["pid"] and row["exit"] == 19 for row in programs)
                assert [row for row in programs if row["exit"] is None] == []
                assert any(row["pid"] == child and row["exit"] == 1 and row["ended_by"] == "job" for row in programs)
                assert any("https://example.com" in row["argv"] and row["exit"] == 0 for row in program(rows, "curl.exe"))
                requests = [row for row in rows if row["source"] == "connection"]
                assert any((row["host"], row["port"], row["via"], row["result"]) == ("example.com", 443, "recorder", "allowed")
                           for row in requests), requests
                assert any((row["host"], row["port"], row["via"]) == ("127.0.0.1", port, "direct") for row in requests)
                files = {row["path"]: row for row in rows if row["source"] == "file"}
                assert "-old content\n+new content\n" in files["edited.txt"]["diff"]
                assert files["changed.txt"]["diff"] == "added outside the project\n"
                assert files["settings.json"]["content_stored"] is False and "diff" not in files["settings.json"]
                assert (env / "unwatched.txt").is_file() and "unwatched.txt" not in files
                assert any("/run" in row["argv"] for row in program(rows, "schtasks.exe"))
                assert not any(row["pid"] == outside and "--outside-job" in row["argv"] for row in programs)
                assert any(row.get("call_id") == "s6-fixture-call" for row in rows)
                records = trail_records(trail)
                assert any(row["type"] == "trail.import" and row["data"].get("reported_from") ==
                           {"kind": "inside_session", "session": sid} for row in records)
                check = wait_for(lambda: (result if (result := call("GET", base + "/check"))["state"] == "match" else None))
                assert check["recorded_hash"] == session["log_hash"]
                start, end = [row for row in rows if row["source"] == "session"]
                for row in (start, end):
                    assert row["platform"] == "windows" and row["contained"] is False and row["watched"] == session["watched"]
                assert end["counts"]["process_total"] == len(programs)
                export_log(folder() / sid / "events.jsonl", env, project)
        except (AssertionError, OSError) as error:
            for path in (diagnostics, folder() / sid / "launcher.log"):
                if path.is_file():
                    error.add_note(path.read_text(encoding="utf-8", errors="replace")[-4000:])
            raise
        finally:
            (project / "finish-session").touch()

        (project / "finish-session").unlink()
        (project / "child.pid").unlink()
        (project / "kill-launcher-test").touch()
        with core(env / "kill-core.log") as call, ExitStack() as handles:
            sid = call("POST", "/api/sessions", {"project": str(project), "harness": "claude"})["id"]
            base = f"/api/sessions/{sid}"
            directory = folder() / sid
            try:
                launcher_pid = json.loads((directory / READY).read_bytes())["pid"]
                launcher = checked(open_process(1 | SYNCHRONIZE, False, launcher_pid))  # PROCESS_TERMINATE
                handles.callback(close_handle, launcher)
                wait_for((project / "child.pid").is_file)
                child = int((project / "child.pid").read_text())

                def live_programs():
                    session = call("GET", base)
                    rows = [row for row in event_rows(call, base) if row["source"] == "program" and row["ended"] is None]
                    if session["coverage"]["programs"] == "all" and len(rows) >= 3 and any(row["pid"] == child for row in rows):
                        return rows

                pids = [row["pid"] for row in wait_for(live_programs)]
                children = [checked(open_process(PROCESS_QUERY_LIMITED_INFORMATION | SYNCHRONIZE, False, pid)) for pid in pids]
                for handle in children:
                    handles.callback(close_handle, handle)
                deadline = time.monotonic() + 1
                checked(stop_process(launcher, 123))
                assert all(wait_handle(handle, max(0, int((deadline - time.monotonic()) * 1000))) == 0 for handle in children)
                assert call("GET", base)["state"] == "lost"
            finally:
                (project / "finish-session").touch()


def test_windows_system_environment_uses_external_paths(env, monkeypatch):
    root = env / "installed runtime" / "_internal"
    external = env / "user tools"
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(root), raising=False)
    monkeypatch.setenv("_PYI_APPLICATION_HOME_DIR", str(root))
    monkeypatch.setenv("_MEIPASS2", str(root))
    monkeypatch.setenv("PYINSTALLER_RESET_ENVIRONMENT", "1")
    monkeypatch.setenv("PATH", os.pathsep.join((f'"{root / "bin"}"', str(external))))
    monkeypatch.setenv("PYTHONHOME", str(root))
    monkeypatch.setenv("FOO", str(external))
    cleaned = system_env()
    assert cleaned["PATH"] == cleaned["FOO"] == str(external)
    assert not {"_PYI_APPLICATION_HOME_DIR", "_MEIPASS2", "PYINSTALLER_RESET_ENVIRONMENT", "PYTHONHOME"} & cleaned.keys()


def test_windows_session_header_read_waits_for_a_replace(tmp_path):
    """os.replace (MoveFileExW) holds the new session.json with delete access until it closes its handle.
    Python's reads do not share delete access, so a read then fails; metadata() waits for the handle."""
    from aqt_ui.activity import SessionLog
    from aqt_ui.activity_winfiles import _INVALID_HANDLE, _OPEN_EXISTING, _open, close_handle

    log = SessionLog(tmp_path)
    log.save({"id": "fixture", "state": "running"})
    handle = _open(str(log.header), 0x10000, 7, None, _OPEN_EXISTING, 0, None)  # DELETE, shared like MoveFileExW
    assert handle != _INVALID_HANDLE
    closer = threading.Timer(.1, close_handle, (handle,))
    try:
        with pytest.raises(PermissionError):
            log.header.read_bytes()
    finally:
        closer.start()
    assert log.metadata()["state"] == "running"
    closer.join()
