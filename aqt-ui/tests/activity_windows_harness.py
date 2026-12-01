"""Stand-in for Claude Code for the native Windows Activity acceptance test."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time

project = Path.cwd()
python = sys.executable
cmd = str(Path(os.environ["SystemRoot"]) / "System32" / "cmd.exe")
if sys.argv[1:] == ["--long-child"]:
    time.sleep(300)
    raise SystemExit(0)
if sys.argv[1:] == ["--spawn-child"]:
    child = subprocess.Popen([python, __file__, "--long-child"], creationflags=subprocess.DETACHED_PROCESS)
    (project / "child.pid").write_text(str(child.pid))
    raise SystemExit(0)
if sys.argv[1:2] == ["--outside-job"]:
    Path(sys.argv[2]).write_text(str(os.getpid()))
    raise SystemExit(0)

subprocess.run([python, __file__, "--spawn-child"], check=True)
if not (project / "kill-launcher-test").exists():
    saved = (project / "edited.txt").stat()
    (project / "edited.txt").write_bytes(b"new content\n")
    os.utime(project / "edited.txt", ns=(saved.st_atime_ns, saved.st_mtime_ns))
    (project.parent / "watched sibling" / "changed.txt").write_bytes(b"added outside the project\n")
    (project.parent / "unwatched.txt").write_bytes(b"unwatched\n")
    (Path.home() / ".claude" / "settings.json").write_text('{"fixture": "updated"}', encoding="utf-8")

    hook = {"hook_event_name": "PreToolUse", "session_id": "stub-native-id", "tool_name": "Bash",
            "tool_use_id": "s6-fixture-call", "tool_input": {"command": "echo test"}}
    subprocess.run([python, "-m", "aqt_trail.cli", "hook", "claude-code"], input=json.dumps(hook).encode(), check=True)
    curl = str(Path(cmd).with_name("curl.exe"))
    subprocess.run([curl, "-fsS", "--retry", "2", "--max-time", "20", "https://example.com", "-o", os.devnull],
                   check=True, timeout=70)
    with socket.create_connection(("127.0.0.1", int(os.environ["S6_DIRECT_PORT"])), timeout=5) as conn:
        conn.sendall(b"direct")
        time.sleep(2)

    for _ in range(200):
        result = subprocess.run([cmd, "/d", "/c", "exit 17"], timeout=10)
        assert result.returncode == 17

    try:
        breakaway = subprocess.Popen([cmd, "/d", "/c", "exit 19"], creationflags=0x01000000)
    except PermissionError as error:
        assert error.winerror == 5
        (project / "breakaway.json").write_text(json.dumps({"denied": True}))
    else:
        assert breakaway.wait(10) == 19
        (project / "breakaway.json").write_text(json.dumps({"pid": breakaway.pid}))

    schtasks = str(Path(cmd).with_name("schtasks.exe"))
    subprocess.run([schtasks, "/run", "/tn", os.environ["S6_TASK_NAME"]], check=True, timeout=10)
    outside_pid = project.parent / "outside-job.pid"
    until = time.monotonic() + 15
    while not outside_pid.is_file() and time.monotonic() < until:
        time.sleep(.1)
    assert outside_pid.is_file()
    (project / "exercise.done").touch()

until = time.monotonic() + 90
while not (project / "finish-session").is_file() and time.monotonic() < until:
    time.sleep(.05)
