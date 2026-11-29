"""Normalization and the Activity API without a terminal or a provider account."""

import sys
from pathlib import Path

import pytest

from aqt_ui.activity import SessionLog, folder
from aqt_ui.activity_events import DIFF_BYTES, Programs, file_changes, manifest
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
        r'7 100.020 execve("/bin/sh", ["/bin/sh", "-c", "...", "aqt-activity-gate"], 0x1) = 0',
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
        "detached": False, "exit": 6, "ended": "1970-01-01T00:01:40.060+00:00",
    }
    assert rows[3]["detached"] and rows[3]["ended"] is None
    assert parser.finish("1970-01-01T00:01:40.120+00:00")
    assert rows[3]["ended"] == "1970-01-01T00:01:40.120+00:00"
    assert rows[3]["ended_by"] == "box"


@pytest.mark.skipif(sys.platform != "linux", reason="uses Linux directory file descriptors")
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
    roots = {str(root): root}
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
    by_path = {row["path"]: row for row in file_changes(before, after)}
    assert set(by_path) == {"readme", "remove", "link", "binary", "long", ".credentials.json"}
    assert by_path["readme"]["change"] == "modified"
    assert "-before\n+after\n" in by_path["readme"]["diff"]
    assert by_path["remove"]["change"] == "deleted"
    assert by_path["binary"]["diff"] is None and by_path["binary"]["size"] == 3
    assert by_path[".credentials.json"]["diff"] is None
    assert len(by_path["long"]["diff"].encode()) <= DIFF_BYTES
    assert by_path["long"]["diff"] == "x" * DIFF_BYTES and by_path["long"]["diff_truncated"]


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


@pytest.mark.parametrize("mode,peer", [(Mode(False, explicit=True), ["desktop", "systemd"]),
                                       (Mode(False, "agent session"), ["desktop", "systemd"]),
                                       (Mode(True), ["desktop", "claude", "systemd"])])
def test_activity_writes_refused(env, mode, peer):
    core = Core(UiConfig(), mode, Guard(mode, environ={}, peer_lookup=lambda *_: peer))
    for url in ("/api/sessions", "/api/sessions/s-20261129-100000-aabbccddeeff/stop"):
        answer = core.handle("POST", url, {}, {"project": str(env), "harness": "claude"})
        assert answer.status == 403
    assert not folder().exists()
