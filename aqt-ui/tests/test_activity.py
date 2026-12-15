"""Normalization and the Activity API without a terminal or a provider account."""

import asyncio
import errno
import json
import socket
import sys
from pathlib import Path

import pytest

from aqt_ui import activity
from aqt_ui.activity import SessionLog, folder
from aqt_ui.activity_events import DIFF_BYTES, FileRoot, Programs, file_changes, interim_baseline, manifest
from aqt_ui.config import UiConfig
from aqt_ui.core import Core
from aqt_ui.guard import Guard, Mode


@pytest.mark.skipif(sys.platform != "linux", reason="strace traces and their paths exist only on Linux")
def test_strace_resumed_execs_context_and_exit():
    rows = {}

    def emit(_source, **row):
        seq = len(rows) + 1
        rows[seq] = row
        return seq

    parser = Programs("/project", emit, lambda seq, **fields: rows[seq].update(fields), init_pid=3)
    example = [
        r'2 100.010 execve("/usr/bin/bwrap", ["bwrap", "aqt-activity-gate"], 0x1 /* 4 vars */) = 0',
        r'7 100.020 execve("/bin/bash", ["/bin/bash", "-c", "...", "aqt-activity-gate"], 0x1) = 0',
        r'7 100.030 execve("/bin/bash", ["bash"], 0x1) = 0',
        r'7 100.040 chdir("docs") = 0',
        r'7 100.050 vfork( <unfinished ...>',
        r'8 100.052 execve("/bad/curl", ["curl"], 0x1) = -1 ENOENT (No such file or directory)',
        r'8 100.053 execve("/usr/bin/curl", ["curl", "https://example.com/a?str=one = two", "\303\251", "a]"], 0x1 <unfinished ...>',
        r"7 100.054 <... vfork resumed>) = 3 /* 8 in strace's PID NS */",
        r'8 100.055 <... execve resumed>) = 0',
        r'8 100.060 +++ exited with 6 +++',
        r"7 100.070 clone(child_stack=NULL, flags=SIGCHLD) = 9 /* 10 in strace's PID NS */",
        r'10 100.080 setsid() = 9',
        r'10 100.090 fchdir(3</work>) = 0',
        r'10 100.095 execveat(AT_FDCWD</work>, "sleep", ["sleep", "300"], 0x1, 0) = 0',
        r'7 100.100 +++ exited with 0 +++',
        r'2 100.110 +++ exited with 0 +++',
    ]
    for line in example:
        parser.line(line)
    assert parser.began and parser.root_exit == 0
    assert [row["exe"] for row in rows.values()] == ["/bin/bash", "/usr/bin/curl", "/work/sleep"]
    assert rows[2] == {
        "t": "1970-01-01T00:01:40.053+00:00", "exe": "/usr/bin/curl", "pid": 8, "ppid": 7,
        "argv": ["curl", "https://example.com/a?str=one = two", "é", "a]"], "cwd": "/project/docs",
        "exit": 6, "ended": "1970-01-01T00:01:40.060+00:00",
    }
    assert rows[3]["background"] and rows[3]["ended"] is None
    assert "background" not in rows[1] and "background" not in rows[2]
    assert parser.finish("1970-01-01T00:01:40.120+00:00")
    assert rows[3]["ended"] == "1970-01-01T00:01:40.120+00:00"
    assert rows[3]["ended_by"] == "box"


@pytest.mark.skipif(sys.platform != "linux", reason="uses Linux directory file descriptors")
def test_system_programs_get_no_appimage_or_frozen_runtime_settings(monkeypatch):
    from aqt_ui.activity import system_env

    mount = "/run/app/.mount_aqt-x"
    for key in list(__import__("os").environ):
        monkeypatch.delenv(key)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    for key, value in {"HOME": "/home/u", "APPDIR": mount, "APPIMAGE": "/home/u/aqt.AppImage",
                       "PYTHONHOME": f"{mount}/usr/", "PYTHONPATH": f"{mount}/usr/share/pyshared/:",
                       "XDG_DATA_DIRS": f"{mount}/usr/share/:{mount}/usr/share:/usr/share:",
                       "PATH": f"{mount}/usr/bin:/usr/local/bin:/usr/bin",
                       "GI_TYPELIB_PATH": f"{mount}//usr/lib/girepository-1.0", "GTK_THEME": "Adwaita:light",
                       "LD_LIBRARY_PATH": f"{mount}/usr/lib/aqt/_internal:{mount}/usr/lib/",
                       "LD_LIBRARY_PATH_ORIG": f"{mount}/usr/lib/:{mount}/lib/:", "_PYI_ARCHIVE_FILE": f"{mount}/aqt",
                       "LANG": "en_US.UTF-8"}.items():
        monkeypatch.setenv(key, value)
    assert system_env() == {"HOME": "/home/u", "APPDIR": mount, "APPIMAGE": "/home/u/aqt.AppImage",
                            "XDG_DATA_DIRS": "/usr/share", "PATH": "/usr/local/bin:/usr/bin", "LANG": "en_US.UTF-8"}


@pytest.mark.skipif(not hasattr(__import__("os"), "O_DIRECTORY"), reason="observed sessions read folders the POSIX way")
def test_manifest_text_binary_and_links(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    (root / "readme").write_text("before\n")
    (root / "remove").write_text("old\n")
    (tmp_path / "out").mkdir()
    (tmp_path / "out" / "hidden").write_text("secret\n")
    try:
        (root / "link").symlink_to(tmp_path / "out", target_is_directory=True)
    except OSError:
        pytest.skip("this filesystem does not allow test symlinks")
    (root / ".credentials.json").write_text("example placeholder")
    roots = {str(root): FileRoot(root, "project")}
    before, complete = manifest(roots)
    assert complete
    (root / "link").unlink()
    (root / "readme").write_text("after\n")
    (root / "remove").unlink()
    (root / "binary").write_bytes(b"x\x00y")
    (root / "long").write_text("x" * (DIFF_BYTES + 300))
    (root / ".credentials.json").write_text("updated placeholder")
    after, complete = manifest(roots)
    assert complete
    by_path = {row["path"]: row for row in file_changes(before, after, roots)}
    assert set(by_path) == {"readme", "remove", "link", "binary", "long", ".credentials.json"}
    assert by_path["readme"]["change"] == "modified"
    assert "-before\n+after\n" in by_path["readme"]["diff"]
    assert by_path["remove"]["change"] == "deleted"
    assert by_path["binary"]["diff"] is None and by_path["binary"]["size"] == 3
    assert "diff" not in by_path[".credentials.json"]
    assert len(by_path["long"]["diff"].encode()) <= DIFF_BYTES
    assert by_path["long"]["diff"] == "x" * DIFF_BYTES and by_path["long"]["diff_truncated"]


@pytest.mark.skipif(sys.platform != "linux", reason="Linux AF_UNIX socket files and ss")
def test_late_sockets_by_inode_relative_names_and_a_check_that_cannot_run(tmp_path, monkeypatch):
    from aqt_ui.activity_grants import Mounts, host_sockets

    fake = tmp_path / "ss"
    fake.write_text("#!/bin/sh\ncat <<'EOF'\n"
                    "u_str LISTEN 0 128 /home/you/my project/dev.sock 260849 * 0 <-> ino:41 dev:0/28 peers:\n"
                    "u_str ESTAB 0 0 * 211816 * 211817 <->\n"
                    "u_dgr UNCONN 0 0 relative.sock 5501 * 0 <-> ino:42 dev:0/28\n"
                    "EOF\n")
    fake.chmod(0o700)
    assert host_sockets(str(fake)) == {41: {"/home/you/my project/dev.sock"}, 42: {"relative.sock"}}
    fake.write_text("#!/bin/sh\nexit 1\n")
    assert host_sockets(str(fake)) is None and host_sockets(str(tmp_path / "missing")) is None

    project, tools = tmp_path / "p", tmp_path / "t"
    project.mkdir()
    tools.mkdir()
    monkeypatch.chdir(project)
    listeners = []

    def plant(name, folder=project):
        listener = socket.socket(socket.AF_UNIX)
        listener.bind(name if folder == project else str(folder / name))
        listeners.append(listener)
        return (folder / name).lstat().st_ino

    try:
        masked = plant("old.sock")
        mounts = Mounts()
        mounts.add(project, project, "write", "project")
        mounts.add(tools, tools, "read", "dev_tools")
        mounts.mask_sockets()
        relative, absolute = plant("rel.sock"), plant("x.sock", tools)
        listening = {masked: {"old.sock"}, relative: {"rel.sock"}, absolute: {str(tools / "x.sock")}}
        files, _ = manifest(mounts.roots(), interim=True)
        # the mask with its own inode is not flagged; a new name in a writable folder and one under a read-only bind are
        assert mounts.late_sockets(listening, files) == {project / "rel.sock", tools / "x.sock"}
        box = tmp_path / "box" / project.relative_to("/")
        box.mkdir(parents=True)
        (box / "old.sock").write_text("")          # the box sees a file there now: the kernel dropped the mask
        assert project / "old.sock" in mounts.late_sockets(listening, files, tmp_path / "box")
        assert project / "old.sock" in mounts.late_sockets(listening, files)      # it stays dropped
        # The system and program folders are not walked when the host's socket list is at hand: what is listed
        # there is masked, a socket file nobody listens on cannot be reached anyway.
        for listed, masks in (({}, {project / "old.sock", project / "rel.sock"}),
                              ({absolute: {str(tools / "x.sock")}}, {project / "old.sock", project / "rel.sock", tools / "x.sock"})):
            again = Mounts()
            again.add(project, project, "write", "project")
            again.add(tools, tools, "read", "dev_tools")
            again.mask_sockets(listed)
            assert set(again.masked) == masks
    finally:
        for listener in listeners:
            listener.close()


@pytest.mark.skipif(sys.platform != "linux", reason="uses Linux directory file descriptors")
def test_harness_cache_temp_and_secret_contents_never_enter_the_journal(tmp_path):
    project = tmp_path / "project"
    allowed = tmp_path / "allowed"
    claude = tmp_path / ".claude"
    codex = tmp_path / ".codex"
    cache = tmp_path / "downloads"
    temp = tmp_path / "temp"
    log_dir = tmp_path / "journal"
    for directory in (project, allowed, claude, codex, cache, temp, log_dir):
        directory.mkdir()
    config = tmp_path / ".claude.json"
    config.touch()
    roots = {str(path): FileRoot(path, place) for path, place in (
        (project, "project"), (allowed, "allowed"), (claude, "harness"), (config, "harness"),
        (codex, "harness"), (cache, "cache"), (temp, "temp"))}
    before, complete = manifest(roots)
    assert complete

    transcript = claude / "projects" / "sample" / "transcript.jsonl"
    transcript.parent.mkdir(parents=True)
    samples = {
        transcript: '{"message":"TRANSCRIPT_MARKER"}',
        config: '{"emailAddress":"example@example.invalid","accountUuid":"ACCOUNT_MARKER"}',
        claude / ".credentials.json": '{"accessToken":"CLAUDE_TOKEN_MARKER"}',
        codex / "auth.json": '{"tokens":"CODEX_TOKEN_MARKER"}',
        codex / "config.toml": 'notify = ["CODEX_CONFIG_MARKER"]\n',
        cache / "download.txt": "CACHE_MARKER",
        temp / "temp.txt": "TEMP_MARKER",
        project / ".env.local": "ENV_MARKER",
        project / "secret.pem": "PEM_MARKER",
        allowed / "secret.key": "KEY_MARKER",
        allowed / "cloud-Credentials.txt": "CREDENTIALS_MARKER",
    }
    for path, content in samples.items():
        path.write_text(content)
    (project / "notes.txt").write_text("project preview")
    (allowed / "notes.txt").write_text("allowed preview")
    after, complete = manifest(roots)
    assert complete

    (claude / "commands").mkdir()
    (claude / "commands" / "demo.md").write_text("HARNESS_COMMAND_MARKER")
    (project / ".git" / "hooks").mkdir(parents=True)
    (project / ".git" / "hooks" / "pre-commit").write_text("project hook")
    (project / "node_modules").mkdir()
    (project / "node_modules" / "dependency.js").write_text("package source")
    after, complete = manifest(roots)
    assert complete
    interim, complete = manifest(roots, interim=True)
    assert complete and interim == interim_baseline(after, roots)
    assert not any("node_modules/" in path or root == str(cache) for root, path in interim)
    log = SessionLog(log_dir)
    with log.claim():
        rows = list(file_changes(before, after, roots))
        for row in rows:
            log.emit("file", **row)
    raw = log.events.read_text()
    assert all(marker not in raw for marker in
               ("_MARKER", "emailAddress", "accountUuid", "example@example.invalid"))
    assert "project preview" in raw and "allowed preview" in raw
    pinned = {row["place"]: row for row in rows if row.get("runs_later")}
    assert pinned["project"]["diff"] == "project hook"
    assert "diff" not in pinned["harness"] and pinned["harness"]["content_stored"] is False
    assert "content_stored" not in pinned["project"]
    assert next(row for row in rows if row["path"] == "config.toml")["runs_later"]
    for path, content in samples.items():
        row = next(row for row in rows if Path(row["path"]).name == path.name)
        assert row["size"] == len(content.encode())
        assert "diff" not in row and "content" not in row and row["content_stored"] is False


@pytest.mark.skipif(sys.platform != "linux", reason="A1 is available on Linux")
def test_activity_paging_and_filter(env):
    sid = "s-20261129-100000-aabbccddeeff"
    directory = folder() / sid
    directory.mkdir(parents=True)
    log = SessionLog(directory)
    with log.claim():
        log.emit("session", what="started", detail=None)
        first = log.emit("program", argv=["first"], exit=None)
        reverted = log.emit("file", path="example.txt")
        second = log.emit("program", argv=["second"], exit=0)
        log.update(first, exit=-15)
        log.update(reverted, reverted=True)
        log.save({"id": sid, "started": "2026-11-29T10:00:00+00:00", "state": "ended"})
    core = Core(UiConfig(), Mode(False))
    base = f"/api/sessions/{sid}"
    page = core.handle("GET", base + "/events", {"limit": "1", "source": "program"})
    assert page.status == 200
    assert page.body["next"] == first
    assert page.body["events"][0]["seq"] == first and page.body["events"][0]["exit"] == -15
    last = core.handle("GET", base + "/events", {"after": str(first), "source": "program"})
    assert last.body["next"] is None and [row["seq"] for row in last.body["events"]] == [second]
    assert core.handle("GET", base + "/events", {"source": "file"}).body == {"events": [], "next": None}
    assert core.handle("GET", base + "/events", {"source": "unknown"}).status == 400
    assert core.handle("GET", "/api/sessions", {}).body["sessions"][0]["id"] == sid
    assert core.handle("GET", base, {}).body["id"] == sid


def test_activity_events_during_windows_header_replace(env, monkeypatch):
    """On Windows, os.replace briefly holds the new session.json with delete access, so a read then raises
    PermissionError. The Sessions view waits for it, and a lasting denial still fails after a bounded wait."""
    directory = folder() / "test-session"
    directory.mkdir(parents=True)
    log = SessionLog(directory)
    with log.claim():
        log.emit("program", argv=["fixture"], exit=None)
        log.save({"observed": "partial"})
    core = Core(UiConfig(), Mode(False))
    monkeypatch.setattr(activity, "folder", lambda: directory.parent)
    monkeypatch.setattr(activity.platform, "IS_WINDOWS", True)
    read_bytes = Path.read_bytes
    denials = {"left": 3, "seen": 0}

    def read_header(path):
        if path == log.header and denials["left"]:
            denials["left"] -= 1
            denials["seen"] += 1
            raise PermissionError(errno.EACCES, "Permission denied", str(path))
        return read_bytes(path)

    monkeypatch.setattr(Path, "read_bytes", read_header)
    route = "/api/sessions/test-session/events"
    page = core.handle("GET", route, {"limit": "1000"})
    assert page.status == 200 and denials["seen"] == 3, page.body
    assert [row["argv"] for row in page.body["events"]] == [["fixture"]]
    denials.update(left=10**6, seen=0)
    assert core.handle("GET", route, {}).status == 500
    assert denials["seen"] == 51
    monkeypatch.setattr(activity.platform, "IS_WINDOWS", False)
    denials.update(seen=0)
    assert core.handle("GET", route, {}).status == 500 and denials["seen"] == 1


@pytest.mark.parametrize("mode,peer", [(Mode(False, explicit=True), ["desktop", "systemd"]),
                                       (Mode(False, "agent session"), ["desktop", "systemd"]),
                                       (Mode(True), ["desktop", "claude", "systemd"])])
def test_activity_writes_refused(env, mode, peer):
    core = Core(UiConfig(), mode, Guard(mode, environ={}, peer_lookup=lambda *_: peer))
    for url in ("/api/sessions", "/api/sessions/s-20261129-100000-aabbccddeeff/stop",
                "/api/projects/grants", "/api/projects/grants/remove", "/api/settings/observe-every-start"):
        answer = core.handle("POST", url, {}, {"project": str(env), "harness": "claude"})
        assert answer.status == 403
    assert not folder().exists()


def test_activity_relay_refuses_decisions_and_sessions_and_labels_hooks(trail, env):
    from aqt_ui.activity_hooks import serve_hooks
    from conftest import trail_records

    sid = "s-relay-test"
    directory = env / sid
    directory.mkdir()
    argv = ["trail", "hook", "claude-code"]

    async def exercise():
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
            listener.bind(("127.0.0.1", 0))
            host, port = listener.getsockname()
            async with await serve_hooks(listener, directory):
                async def send(request):
                    reader, writer = await asyncio.open_connection(host, port)
                    writer.write(json.dumps(request).encode() + b"\n")
                    result = json.loads(await reader.readline())
                    writer.close()
                    await writer.wait_closed()
                    return result["exit"]

                for record in ({"type": "decision", "action": "approve"},
                               {"type": "activity.session", "action": "ended", "hook_event_name": "SessionEnd"}):
                    assert await send({"op": "append", "record": record}) == 2
                    assert await send({"argv": argv, "input": json.dumps(record)}) == 2
                event = {"hook_event_name": "PreToolUse", "session_id": "spoofed", "tool_name": "Bash",
                         "tool_use_id": "call-1", "tool_input": {"command": "echo example"}}
                assert await send({"argv": argv, "input": json.dumps(event)}) == 0

    asyncio.run(exercise())
    records = trail_records(trail)
    hooks = [row for row in records if row["type"] == "trail.import"]
    assert len(hooks) == 1
    assert not {"decision", "activity.session"}.intersection(row["type"] for row in records)
    assert hooks[0]["action"] == "tool.call"
    assert hooks[0]["data"]["source"]["session"] == sid
    assert hooks[0]["data"]["reported_from"] == {"kind": "inside_session", "session": sid}


def test_codex_relay_links_the_capture_and_records_refusals(trail, env, monkeypatch):
    from aqt_ui.activity_hooks import serve_hooks
    from aqt_ui.activity_reports import ToolReports
    from conftest import trail_records

    fixture = Path(__file__).parents[2] / "aqt-trail/tests/fixtures/codex-0.174.0-hooks.jsonl"
    payloads = [json.loads(line) for line in fixture.read_bytes().splitlines()]
    cwd = str(env.resolve())
    for payload in payloads:
        payload["cwd"] = cwd  # The observed root is a native absolute path, including the drive on Windows.
    directory = env / "codex-relay"
    directory.mkdir()
    log = SessionLog(directory)
    reports = ToolReports(log)
    time = "2026-01-01T01:01:01.000+00:00"
    monkeypatch.setattr("aqt_ui.activity_events.stamp", lambda: time)
    argv = ["trail", "hook", "codex"]
    key = trail.state / "keys" / "service.key"

    async def exercise():
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
            listener.bind(("127.0.0.1", 0))
            async with await serve_hooks(listener, directory, on_hook=reports.hook):
                async def send(payload):
                    reader, writer = await asyncio.open_connection(*listener.getsockname())
                    writer.write(json.dumps({"argv": argv, "input": json.dumps(payload)}).encode() + b"\n")
                    result = json.loads(await reader.readline())
                    writer.close()
                    await writer.wait_closed()
                    return result

                for payload in payloads:
                    assert await send(payload) == {"exit": 0, "stdout": "", "stderr": ""}
                blocked = {**payloads[1], "tool_use_id": "refused", "tool_input": {"command": f"cat '{key}'"}}
                answer = await send(blocked)
                assert answer["exit"] == 0
                assert json.loads(answer["stdout"])["hookSpecificOutput"]["permissionDecision"] == "deny"

    with log.claim():
        asyncio.run(exercise())
        bash = payloads[1]["tool_input"]["command"]
        shell = log.emit("program", t=time, pid=10, ppid=7, argv=["bash", "-c", bash], exe="/bin/bash")
        printf = log.emit("program", t=time, pid=10, ppid=7, argv=bash.split(), exe="/usr/bin/printf")
        file = log.emit("file", t=time, root=cwd, path="note.txt")
        reports.link()
    rows, _ = log.read()
    assert rows[shell]["tool_call"] == rows[printf]["tool_call"] == payloads[1]["tool_use_id"]
    assert rows[file]["tool_call"] == payloads[3]["tool_use_id"]
    assert [r["result"] for r in rows.values() if r["source"] == "tool"] == ["ok", "ok", "refused"]
    hooks = [r for r in trail_records(trail) if r["type"] == "trail.import"]
    assert len(hooks) == 6 and hooks[-1]["action"] == "tool.refused" and hooks[-1]["sig"]
    assert hooks[-1]["data"]["reported_from"] == {"kind": "inside_session", "session": directory.name}
    assert hooks[-1]["data"]["source"]["session"] == payloads[1]["session_id"]


@pytest.mark.parametrize("harness", ["claude-code", "codex", "pi"])
def test_relay_reports_trail_failure_without_losing_the_policy_or_journal(harness, env, monkeypatch):
    from aqt_trail import hooks

    from aqt_ui.activity_hooks import serve_hooks
    from aqt_ui.activity_reports import ToolReports

    def unavailable():
        raise OSError("test trail write failure")

    protected = env / "protected"
    monkeypatch.setattr("aqt_ui.activity_hooks.open_sink", unavailable)
    monkeypatch.setattr(hooks, "protected_paths", lambda **_: ([(protected, True)], [protected]))
    log = SessionLog(env)
    reports = ToolReports(log)
    event = {"session_id": "relay-review", "cwd": str(env), "tool_name": "bash" if harness == "pi" else "Bash",
             "tool_input": {"command": f"echo {protected}"}}

    async def exercise():
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
            listener.bind(("127.0.0.1", 0))
            async with await serve_hooks(listener, env, on_hook=reports.hook):
                async def send(name, call):
                    reader, writer = await asyncio.open_connection(*listener.getsockname())
                    request = {"argv": ["trail", "hook", harness],
                               "input": json.dumps({**event, "hook_event_name": name, "tool_use_id": call})}
                    writer.write(json.dumps(request).encode() + b"\n")
                    response = json.loads(await reader.readline())
                    writer.close()
                    await writer.wait_closed()
                    return response

                first = await send("PreToolUse", "first")
                second = await send("PreToolUse", "second")
                assert first["exit"] == second["exit"] == 0
                if harness == "pi":
                    assert "trail" in first["warning"]
                    policy = await send("ToolPolicy", "first")
                    assert policy["exit"] == 0 and policy["stdout"] == "refuse" and not policy.get("warning")
                else:
                    initial, repeated = (json.loads(item["stdout"] or "{}") for item in (first, second))
                    assert "trail" in initial["systemMessage"]
                    assert "systemMessage" not in repeated
                    if harness == "codex":
                        for item in (initial, repeated):
                            assert item["hookSpecificOutput"]["permissionDecision"] == "deny"
                    else:
                        assert "hookSpecificOutput" not in initial

    with log.claim():
        asyncio.run(exercise())
    rows, _ = log.read()
    assert [(row["call_id"], row["result"]) for row in rows.values()] == [
        (call, "refused" if harness == "codex" else None) for call in ("first", "second")
    ]


@pytest.mark.parametrize(("argv", "expected"), [
    (["tool", "--password", "fixture phrase with spaces", "keep this"],
     ["tool", "--password", "[hidden]", "keep this"]),
    (["tool", "--api-key=fixture-value", "--token", "--verbose"],
     ["tool", "--api-key=[hidden]", "--token", "--verbose"]),
    (["curl", "-u", "example:fixture-value", "https://example.invalid"],
     ["curl", "-u", "example:[hidden]", "https://example.invalid"]),
    (["env", "DB_PASSWORD=FIRST SECOND", "LABEL=keep this", "tool"],
     ["env", "DB_PASSWORD=[hidden]", "LABEL=keep this", "tool"]),
    (["curl", "--user=name:DUMMY_VALUE", "https://example.invalid"],
     ["curl", "--user=name:[hidden]", "https://example.invalid"]),
    (["sh", "-c", 'tool --password "fixture phrase with spaces" --verbose'],
     ["sh", "-c", 'tool --password "[hidden]" --verbose']),
])
def test_journal_masks_secret_arguments_before_writing(tmp_path, argv, expected):
    log = SessionLog(tmp_path)
    with log.claim():
        seq = log.emit("program", argv=argv)
        log.update(seq, argv=argv)
    original, update = [json.loads(line) for line in log.events.read_bytes().splitlines()]
    assert original["argv"] == update["fields"]["argv"] == expected


@pytest.mark.parametrize(("credential", "secret"), [
    pytest.param("name:DUMMY_CURL_PASSWORD", "DUMMY_CURL_PASSWORD", id="unquoted"),
    pytest.param("'name:DUMMY_QUOTED'", "DUMMY_QUOTED", id="single-quoted"),
    pytest.param('"name:DUMMY_TWO"', "DUMMY_TWO", id="double-quoted"),
])
def test_bash_credentials_are_masked_in_the_journal_and_exported_pi_hook(
    trail, tmp_path, monkeypatch, credential, secret,
):
    from io import BytesIO
    from types import SimpleNamespace

    from aqt_trail.cli import main
    from aqt_trail.export import export_bundle, verify_bundle
    from aqt_trail.state import read_records
    from aqt_ui.activity_reports import ToolReports

    command = f"curl --user={credential} https://example.invalid"
    payload = {"harness": "pi", "hook_event_name": "PreToolUse", "session_id": "pi-test",
               "tool_use_id": "bash-test", "tool_name": "bash", "cwd": str(tmp_path),
               "tool_input": {"command": command}}
    log = SessionLog(tmp_path)
    with log.claim():
        log.emit("program", argv=["bash", "-c", command])
        ToolReports(log).hook(payload)

    monkeypatch.setattr(sys, "stdin", SimpleNamespace(buffer=BytesIO(json.dumps(payload).encode())))
    assert main(["hook", "pi"]) == 0
    bundle = export_bundle(trail, tmp_path / "bundle")
    report = verify_bundle(bundle, pin_key=trail.state / "keys" / "service.key.pub")
    assert report.ok, report.problems
    call, = (row for row in read_records(bundle / "trail.jsonl") if row["action"] == "tool.call")
    assert call["sig"] and call["data"]["source"]["format"] == "pi-hook"

    rows, _ = log.read()
    program, step = rows.values()
    excerpt = call["data"]["tool"]["input_excerpt"]
    contents = {"journal": log.events.read_bytes(), "program line": program["argv"][-1].encode(),
                "step summary": step["summary"].encode(), "pi input_excerpt": excerpt.encode()}
    contents.update({path.relative_to(bundle).as_posix(): path.read_bytes()
                     for path in bundle.rglob("*") if path.is_file()})
    secret_bytes = secret.encode()
    assert [name for name, data in contents.items() if secret_bytes in data] == []
    assert json.loads(excerpt)["command"] == command.replace(secret, "[masked]")


@pytest.mark.skipif(sys.platform != "linux", reason="Codex's observed launcher is Linux-only")
def test_codex_box_flags_keep_the_persons_web_search_setting(tmp_path):
    import tomllib

    pytest.importorskip("aqt_egress")
    from aqt_ui.activity_box import _codex_start_args
    from aqt_ui.activity_events import _aqt_hook

    default = _codex_start_args(tmp_path, with_hooks=True)
    assert default[:4] == ["--no-daemon", "-s", "danger-full-access", "--dangerously-bypass-hook-trust"]
    assert not _aqt_hook("/usr/bin/codex", ["codex", *default])
    assert default[4:6] == ["-c", 'web_search="cached"']
    hooks = {}
    for override in default[7::2]:
        hooks.update(tomllib.loads(override)["hooks"])
    assert list(hooks) == ["SessionStart", "PreToolUse", "PostToolUse"]
    assert all(group[0]["hooks"] == [{"type": "command", "command": "/run/aqt-activity/bin/aqt trail hook codex --activity"}]
               for group in hooks.values())
    (tmp_path / "config.toml").write_text('web_search = "disabled"\n', encoding="utf-8")
    assert 'web_search="cached"' not in _codex_start_args(tmp_path, with_hooks=True)


def test_project_grants_are_per_project_and_refuse_private_locations(env, monkeypatch):
    project, other, allowed = (env / name for name in ("project", "other", "allowed"))
    home = env / "home"
    for path in (project, other, allowed, home):
        path.mkdir()
    mode = Mode(True)
    core = Core(UiConfig(projects=[project, other]), mode, Guard(mode, environ={}, peer_lookup=lambda *_: ["desktop", "systemd"]))
    url = "/api/projects/grants"
    for name, reason in {".": "home_folder", ".ssh": "ssh_keys", ".gnupg": "gpg_keys",
                         ".local/share/keyrings": "keyring", ".mozilla": "browser_profile", ".config/chromium": "browser_profile",
                         ".aws": "login_folder", ".kube": "login_folder", ".docker": "login_folder", ".config/gh": "login_folder",
                         ".npmrc": "login_folder", ".netrc": "login_folder", ".cargo": "contains_secrets"}.items():
        denied = core.handle("POST", url, {}, {"project": str(project), "path": str(home / name), "mode": "read"})
        assert denied.status == 400 and denied.body["reason_code"] == reason and denied.body["reason_text"]
    with monkeypatch.context() as context:
        context.setenv("AQT_SINK", f"unix:{allowed / 'trail.sock'}")
        denied = core.handle("POST", url, {}, {"project": str(project), "path": str(allowed), "mode": "read"})
        assert denied.status == 400 and denied.body["reason_code"] == "contains_secrets"
    grant = {"path": str(allowed), "mode": "write"}
    assert core.handle("POST", url, {}, {"project": str(project), **grant}).body["grants"] == [grant]
    assert core.handle("GET", url, {"project": str(project)}).body == {"project": str(project.resolve()), "grants": [grant]}
    assert core.handle("GET", url, {"project": str(other)}).body == {"project": str(other.resolve()), "grants": []}
    assert core.handle("POST", url + "/remove", {}, {"project": str(project), "path": str(allowed)}).body["grants"] == []


def test_tool_account_links_bash_and_edit_and_marks_missing_program(tmp_path, monkeypatch):
    from aqt_ui.activity_reports import ToolReports

    log = SessionLog(tmp_path)
    reports = ToolReports(log)
    monkeypatch.setattr("aqt_ui.activity_reports.stamp", lambda: "2026-01-01T01:01:01.000+00:00")

    def hook(call, tool, args, event="PreToolUse"):
        reports.hook({"hook_event_name": event, "tool_use_id": call, "tool_name": tool, "tool_input": args,
                      "cwd": "/project"})

    with log.claim():
        hook("command", "Bash", {"command": "git status"})
        hook("edit", "Edit", {"file_path": "/project/notes.txt", "new_string": "DO_NOT_COPY_THIS"})
        hook("missing", "Bash", {"command": "no matching process"})
        shell = log.emit("program", pid=10, ppid=7, argv=["bash", "-c", 'eval "git status"'], exe="/bin/bash",
                         t="2026-01-01T01:01:02.000+00:00")
        git = log.emit("program", pid=11, ppid=10, argv=["git", "status"], exe="/usr/bin/git",
                       t="2026-01-01T01:01:02.000+00:00")
        connection = log.emit("connection", pid=11, host="example.invalid", t="2026-01-01T01:01:02.000+00:00")
        edited = log.emit("file", root="/project", path="notes.txt", t="2026-01-01T01:01:06.000+00:00")
        unrelated = log.emit("file", root="/project", path="different.txt", t="2026-01-01T01:01:06.000+00:00")
        monkeypatch.setattr("aqt_ui.activity_reports.stamp", lambda: "2026-01-01T01:01:05.000+00:00")
        hook("command", "Bash", {}, "PostToolUse")
        hook("edit", "Edit", {}, "PostToolUse")
        hook("missing", "Bash", {}, "PostToolUseFailure")
        reports.link()
    rows, _ = log.read()
    assert [rows[seq]["tool_call"] for seq in (shell, git, connection, edited)] == ["command", "command", "command", "edit"]
    assert "tool_call" not in rows[unrelated]
    assert rows[1]["result"] == rows[2]["result"] == "ok"
    assert rows[3]["result"] == "error" and rows[3]["unmatched"]
    assert "DO_NOT_COPY_THIS" not in log.events.read_text()


def test_a_file_change_is_not_tied_to_a_failed_edit_or_to_one_of_several(tmp_path):
    """Astra 5: an Edit that failed at 10:00:01 does not take a change seen at 10:05 on its path, and with two edits
    of one file AQT cannot tell which made the change. Such a change stays apart with the steps that could have caused
    it; none of them is flagged as missing its change. A failed edit expects no change. One plain edit still heads it."""
    from aqt_ui.activity_reports import ToolReports

    log = SessionLog(tmp_path)
    reports = ToolReports(log)

    def step(call, path, start, end, *, failed=False):
        base = {"tool_use_id": call, "tool_name": "Edit", "cwd": "/project"}
        reports.hook({**base, "hook_event_name": "PreToolUse", "tool_input": {"file_path": path}},
                     received_at=f"2026-01-01T{start}.000+00:00")
        reports.hook({**base, "hook_event_name": "PostToolUseFailure" if failed else "PostToolUse", "tool_input": {}},
                     received_at=f"2026-01-01T{end}.000+00:00")

    with log.claim():
        step("failed", "notes.txt", "10:00:00", "10:00:01", failed=True)
        later = log.emit("file", root="/project", path="notes.txt", t="2026-01-01T10:05:00.000+00:00")
        step("nothing", "other.txt", "10:05:30", "10:05:31", failed=True)
        step("first", "app.py", "10:06:00", "10:06:01")
        step("second", "app.py", "10:07:00", "10:07:01")
        both = log.emit("file", root="/project", path="app.py", t="2026-01-01T10:07:05.000+00:00")
        step("alone", "README.md", "10:08:00", "10:08:01")
        alone = log.emit("file", root="/project", path="README.md", t="2026-01-01T10:08:05.000+00:00")
        reports.link()
    rows, _ = log.read()
    assert rows[later].get("tool_call") is None and rows[later]["maybe_tool_calls"] == ["failed"]
    assert rows[both].get("tool_call") is None and rows[both]["maybe_tool_calls"] == ["first", "second"]
    assert rows[alone]["tool_call"] == "alone" and not rows[alone].get("maybe_tool_calls")
    calls = {row["call_id"]: row for row in rows.values() if row["source"] == "tool"}
    assert not [call for call, row in calls.items() if row.get("unmatched")]


def test_a_masked_command_finds_its_shell_and_lookalikes_stay_open(tmp_path):
    """Nachprüfung 5.1: the journal keeps a command line with its secret masked, the agent reports it unmasked. Both
    are compared masked, so the step still heads its shell (also inside Claude Code's eval wrapper). Two steps whose
    commands look the same once masked and that both ran when a shell started leave that shell, its programs and
    connections open; at other times each step heads its own. No step is flagged, and nothing raw reaches the
    journal."""
    from aqt_ui.activity_reports import ToolReports

    log = SessionLog(tmp_path)
    reports = ToolReports(log)

    def at(clock):
        return f"2026-01-01T{clock}.000+00:00"

    def step(call, command, start, end):
        base = {"tool_use_id": call, "tool_name": "Bash", "cwd": "/project"}
        reports.hook({**base, "hook_event_name": "PreToolUse", "tool_input": {"command": command}}, received_at=at(start))
        reports.hook({**base, "hook_event_name": "PostToolUse", "tool_input": {}}, received_at=at(end))

    def shell(command, clock, pid):
        return log.emit("program", pid=pid, ppid=7, argv=["bash", "-c", command], exe="/bin/bash", t=at(clock))

    curl = "curl -u ci:{} https://example.invalid/status"
    with log.claim():
        step("alone", "mysql --password DUMMY_VALUE_ONE --execute status", "10:00:00", "10:00:05")
        alone = shell("source /tmp/snapshot.sh && eval 'mysql --password DUMMY_VALUE_ONE --execute status' "
                      "< /dev/null", "10:00:01", 10)
        step("first", curl.format("DUMMY_VALUE_TWO"), "10:01:00", "10:01:09")
        step("second", curl.format("DUMMY_VALUE_THREE"), "10:01:01", "10:01:09")
        one = shell(curl.format("DUMMY_VALUE_TWO"), "10:01:02", 20)
        two = shell(curl.format("DUMMY_VALUE_THREE"), "10:01:03", 21)
        child = log.emit("program", pid=30, ppid=20, argv=["curl", "-u", "ci:DUMMY_VALUE_TWO"], exe="/usr/bin/curl",
                         t=at("10:01:04"))
        connection = log.emit("connection", pid=30, host="example.invalid", t=at("10:01:05"))
        step("later", curl.format("DUMMY_VALUE_FOUR"), "10:02:00", "10:02:05")
        later = shell(curl.format("DUMMY_VALUE_FOUR"), "10:02:01", 40)
        reports.link()
    rows, _ = log.read()
    assert rows[alone]["tool_call"] == "alone" and not rows[alone].get("maybe_tool_calls")
    for seq in (one, two, child, connection):
        assert rows[seq].get("tool_call") is None and rows[seq]["maybe_tool_calls"] == ["first", "second"], rows[seq]
    assert rows[later]["tool_call"] == "later" and not rows[later].get("maybe_tool_calls")
    assert not [row["call_id"] for row in rows.values() if row["source"] == "tool" and row.get("unmatched")]
    assert "DUMMY_VALUE" not in log.events.read_text()


def test_a_later_change_under_one_edit_is_presumed(tmp_path):
    """Nachprüfung 5.2: a file change AQT noticed with the snapshots right after a single successful edit stays under
    it. One it noticed only minutes later stays there too (a snapshot can come late), but marked as presumed."""
    from aqt_ui.activity_reports import ToolReports

    log = SessionLog(tmp_path)
    reports = ToolReports(log)

    def step(call, path, start, end):
        base = {"tool_use_id": call, "tool_name": "Edit", "cwd": "/project"}
        reports.hook({**base, "hook_event_name": "PreToolUse", "tool_input": {"file_path": path}},
                     received_at=f"2026-01-01T{start}.000+00:00")
        reports.hook({**base, "hook_event_name": "PostToolUse", "tool_input": {}},
                     received_at=f"2026-01-01T{end}.000+00:00")

    with log.claim():
        step("soon", "app.py", "10:00:00", "10:00:01")
        soon = log.emit("file", root="/project", path="app.py", t="2026-01-01T10:00:06.000+00:00")
        step("late", "notes.txt", "10:00:00", "10:00:01")
        late = log.emit("file", root="/project", path="notes.txt", t="2026-01-01T10:05:00.000+00:00")
        reports.link()
        rows, _ = log.read()
        assert rows[soon]["tool_call"] == "soon" and not rows[soon].get("tool_call_presumed")
        assert rows[late]["tool_call"] == "late" and rows[late]["tool_call_presumed"] is True
        # the same row noticed again later (the file changed once more) becomes presumed too
        log.update(soon, t="2026-01-01T10:04:00.000+00:00")
        reports.link()
    rows, _ = log.read()
    assert rows[soon]["tool_call"] == "soon" and rows[soon]["tool_call_presumed"] is True
    assert not [row["call_id"] for row in rows.values() if row["source"] == "tool" and row.get("unmatched")]


def test_read_tool_row_records_path_and_completion(tmp_path):
    from aqt_ui.activity_reports import ToolReports

    log = SessionLog(tmp_path)
    reports = ToolReports(log)
    start = "2026-01-01T01:01:01.000+00:00"
    end = "2026-01-01T01:01:03.000+00:00"
    root = tmp_path.resolve()
    call = {"tool_use_id": "read-one", "tool_name": "Read", "cwd": str(root)}
    with log.claim():
        reports.hook({**call, "hook_event_name": "PreToolUse", "tool_input": {"file_path": "notes.txt"}},
                     received_at=start)
        changed = log.emit("file", root=str(root), path="notes.txt", t="2026-01-01T01:01:02.000+00:00")
        reports.hook({**call, "hook_event_name": "PostToolUse", "tool_response": {"content": "DO_NOT_COPY_THIS"}},
                     received_at=end)
        reports.link()
    rows, _ = log.read()
    assert rows[1]["path"] == str(root / "notes.txt")
    assert (rows[1]["t"], rows[1]["ended"], rows[1]["result"]) == (start, end, "ok")
    assert "tool_call" not in rows[changed] and not rows[1].get("unmatched")
    assert "DO_NOT_COPY_THIS" not in log.events.read_text()


@pytest.mark.skipif(sys.platform != "linux", reason="the Activity session routes support Linux")
def test_terminal_hook_projects_only_the_agent_account_and_a_later_item(trail):
    from aqt_evidence import open_sink
    from aqt_trail.importers import claude_hook, to_records

    for hook in ("SessionStart", "PreToolUse", "PostToolUse", "SessionEnd"):
        raw = json.dumps({"hook_event_name": hook, "session_id": "native-session", "cwd": "/example/project",
                          "tool_name": "Bash", "tool_use_id": "call-1"}).encode()
        for record in to_records(claude_hook(raw, excerpt_chars=0))[0]:
            open_sink().append(record)
    core = Core(UiConfig(), Mode(False))
    entries = core.handle("GET", "/api/sessions", {}).body["sessions"]
    assert len(entries) == 1 and entries[0]["observed"] == "none"
    assert set(entries[0]["coverage"].values()) == {"off"}
    assert entries[0]["ended"]
    sid = entries[0]["id"]
    events = core.handle("GET", f"/api/sessions/{sid}/events", {}).body["events"]
    assert len(events) == 1 and events[0]["source"] == "tool" and events[0]["result"] == "ok"
    assert core.handle("GET", f"/api/sessions/{sid}/events", {"source": "program"}).body["events"] == []
    later = [row for row in core.handle("GET", "/api/overview", {}).body["needs"] if row["id"] == f"activity:{sid}"]
    assert len(later) == 1 and later[0]["lane"] == "later"
    assert not folder().exists()


@pytest.mark.skipif(sys.platform != "linux", reason="the Activity session routes support Linux")
def test_aqt_start_without_observation_uses_its_own_hook_lane(trail, monkeypatch):
    from io import BytesIO
    from types import SimpleNamespace

    from aqt_trail.cli import cmd_hook

    sid = "s-20260101-010101-0123456789ab"
    directory = folder() / sid
    directory.mkdir(parents=True)
    log = SessionLog(directory)
    log.save({"id": sid, "observed": "none", "started": "2026-01-01T01:01:01+00:00", "state": "ended"})
    monkeypatch.setenv("AQT_UNOBSERVED_SESSION", sid)
    payload = {"hook_event_name": "PostToolUse", "session_id": "native-outside",
               "tool_name": "Bash", "tool_use_id": "call-1"}
    monkeypatch.setattr(sys, "stdin", SimpleNamespace(buffer=BytesIO(json.dumps(payload).encode())))
    assert cmd_hook(None, trail) == 0

    core = Core(UiConfig(), Mode(False))
    [session] = core.handle("GET", "/api/sessions", {}).body["sessions"]
    assert session["id"] == sid and session["origin"] == "aqt" and session["counts"]["tools"] == 1
    assert core.handle("GET", f"/api/sessions/{sid}", {}).body == session
    events = core.handle("GET", f"/api/sessions/{sid}/events", {}).body["events"]
    assert len(events) == 1 and events[0]["source"] == "tool" and events[0]["result"] == "ok"


@pytest.mark.skipif(sys.platform != "linux", reason="the terminal wrappers support Linux")
def test_observe_every_start_backs_up_and_restores_shell_files(env, monkeypatch):
    from aqt_ui.activity_wrappers import wrapper_dir

    home = env / "home"
    home.mkdir()
    rc = home / ".bashrc"
    original = b"export SAMPLE=before\n"
    rc.write_bytes(original)
    rc.chmod(0o640)
    monkeypatch.setenv("SHELL", "/bin/bash")
    mode = Mode(True)
    core = Core(UiConfig(), mode, Guard(mode, environ={}, peer_lookup=lambda *_: ["desktop", "systemd"]))
    route = "/api/settings/observe-every-start"
    assert core.handle("GET", route, {}).body == {"on": False, "harnesses": ["claude", "codex"],
                                                   "folder": str(wrapper_dir()), "changed": []}
    assert core.handle("POST", route, {}, {"on": True}).body["on"]
    assert {entry.name for entry in wrapper_dir().iterdir()} == {"claude", "codex"}
    assert (wrapper_dir().parent / "shell-file-0.bak").read_bytes() == original
    assert rc.read_bytes().startswith(original)
    assert rc.stat().st_mode & 0o777 == 0o640
    added = b"export ANOTHER=later\n"
    with rc.open("ab") as stream:
        stream.write(added)
    assert core.handle("POST", route, {}, {"on": False}).body["on"] is False
    assert rc.read_bytes() == original + added
    assert not (home / ".profile").exists()
