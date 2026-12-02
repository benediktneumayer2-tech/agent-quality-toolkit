"""Sample Seatbelt processes, and reap them even when the session launcher dies."""

from __future__ import annotations

import ctypes
import logging
import os
import select
import shutil
import signal
import socket
import subprocess
import sys
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from aqt_evidence import platform

from .activity_events import _aqt_hook, stamp

POLL_SECONDS = 0.10
PID_READ_SECONDS = 2
_PID_MAX_GAP = 5
_PID_LIMIT = 99_999
_PID_RESTART = 100
_PID_SELF_TEST_MAX = 5


def _pid_marker() -> int:
    command = "/usr/bin/true"
    pid = os.posix_spawn(command, [command], {})
    _, status = os.waitpid(pid, 0)
    if status != 0 or not 1 <= pid < _PID_LIMIT:
        raise OSError("Could not read the macOS PID counter")
    return pid


def _pid_steps(previous: int, current: int) -> int:
    # XNU restarts at 100 when its next candidate reaches 99999.
    if _PID_RESTART <= current < previous:
        return current - previous + _PID_LIMIT - _PID_RESTART
    return current - previous


class PidCounter:
    """Bound Mac-wide process starts by the allocator's advance between marker PIDs."""

    def __init__(self) -> None:
        self.total: int | None = None
        try:
            before = _pid_marker()
            test = _pid_marker()
            at = time.monotonic()
            after = _pid_marker()
        except OSError:
            return
        first, second = _pid_steps(before, test), _pid_steps(test, after)
        if first > 0 and second > 0 and first + second - 1 <= _PID_SELF_TEST_MAX:
            # Start the session interval at the trailing self-test marker.
            self._pid, self._at = after, at
            self.total = 0

    def read(self) -> None:
        if self.total is None:
            return
        at = time.monotonic()
        try:
            pid = _pid_marker()
        except OSError:
            self.total = None
            return
        steps = _pid_steps(self._pid, pid)
        if steps <= 0 or time.monotonic() - self._at > _PID_MAX_GAP:
            self.total = None
            return
        # Skipped, occupied PIDs only inflate the bound. Exclude this read's own start.
        self.total += steps - 1
        self._pid, self._at = pid, at


class ProcessMembership:
    def snapshot(self) -> dict[int, platform.ProcessInfo]:
        from aqt_egress.attribution import _user_pids

        return {pid: info for pid in _user_pids()
                if self.contains(pid) and (info := platform.process_info(pid)) is not None}

    def reap(self) -> None:
        while processes := self.snapshot():
            for pid, initial in processes.items():
                current = platform.process_info(pid)
                if current is None or initial.start_time != current.start_time or not self.contains(pid):
                    continue
                try:
                    os.kill(pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            time.sleep(0.01)

    def peer(self, connection) -> bool:
        credentials = platform.peer_credentials(connection)
        return (credentials.uid == os.getuid() and credentials.pid is not None
                and self.contains(credentials.pid))


class Members(ProcessMembership):
    mode = "sandbox"

    def __init__(self, writable: Path, read_only: Path):
        # Both markers are writable outside the box. Only the first is writable inside.
        lib = ctypes.CDLL("/usr/lib/libsandbox.1.dylib")
        self.check = lib.sandbox_check
        self.check.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int]
        self.path_filter = 1 | ctypes.c_int.in_dll(lib, "SANDBOX_CHECK_NO_REPORT").value
        self.paths = tuple(ctypes.c_char_p(os.fsencode(path)) for path in (writable, read_only))

    def self_test(self, launcher: int, harness: int) -> bool:
        return (all(self.check(launcher, b"file-write-data", self.path_filter, path) == 0 for path in self.paths)
                and self.contains(harness))

    def contains(self, pid: int) -> bool:
        allowed, denied = self.paths
        return (self.check(pid, b"file-write-data", self.path_filter, allowed) == 0
                and self.check(pid, b"file-write-data", self.path_filter, denied) == 1)


class TreeMembers(ProcessMembership):
    mode = "tree"

    def __init__(self, root: int, started: int, session: str):
        self.root, self.started, self.session = root, started, session
        self.known = {root: started}

    def contains(self, pid: int) -> bool:
        while (info := platform.process_info(pid)) is not None:
            if info.uid != os.getuid() or info.start_time is None or info.start_time < self.started:
                break
            if self.known.get(pid) == info.start_time:
                return True
            if info.ppid <= 1:
                # Only check environments of recent processes already reparented to launchd.
                return (platform.process_environ(pid) or {}).get("AQT_AGENT_SESSION") == self.session
            pid = info.ppid
        return False

    def snapshot(self) -> dict[int, platform.ProcessInfo]:
        processes = super().snapshot()
        self.known = {info.pid: info.start_time for info in processes.values()}
        self.known[self.root] = self.started
        return processes


def session_members(markers: tuple[Path, Path], root: platform.ProcessInfo, session: str) -> ProcessMembership:
    try:
        members = Members(*markers)
        if members.self_test(os.getpid(), root.pid):
            return members
    except (OSError, AttributeError, ValueError):
        pass
    return TreeMembers(root.pid, root.start_time, session)


def working_directory(pid: int) -> str | None:
    from aqt_egress.attribution import _proc

    # PROC_PIDVNODEPATHINFO returns two vnode_info_path records. The first is cwd.
    size, offset = 2352, 152
    buffer = ctypes.create_string_buffer(size)
    if _proc().proc_pidinfo(pid, 9, 0, buffer, size) != size:
        return None
    return os.fsdecode(buffer.raw[offset:].split(b"\0", 1)[0]) or None


@dataclass
class Program:
    started: int | None
    seq: int
    executable: str
    argv: list[str]
    background: bool


class Programs:
    def __init__(self, log, members: ProcessMembership, root: platform.ProcessInfo, gate: str, counter: PidCounter):
        self.log, self.members, self.root, self.gate = log, members, root.pid, gate
        self.counter = counter
        self.queue = select.kqueue()
        self.watched: dict[int, int | None] = {}
        self.active: dict[int, Program] = {}
        self.seen: set[tuple[int, int]] = set()
        self.harness = None
        self.terminal_session = root.session
        self.last_look: tuple[float, float] | None = None
        self.looks = 0
        self.max_gap_s = 0.0
        self._watch(root.pid, root.start_time)

    def _watch(self, pid: int, started: int | None) -> None:
        if pid in self.watched and self.watched[pid] == started:
            return
        try:
            self.queue.control([select.kevent(pid, filter=select.KQ_FILTER_PROC, flags=select.KQ_EV_ADD,
                                              fflags=select.KQ_NOTE_FORK | select.KQ_NOTE_EXEC | select.KQ_NOTE_EXIT)], 0, 0)
        except ProcessLookupError:
            return
        self.watched[pid] = started

    def sample(self, timeout: float = 0) -> None:
        notes = self.queue.control(None, 256, timeout)
        execs = {event.ident for event in notes if event.fflags & select.KQ_NOTE_EXEC}
        start = time.monotonic()
        running = self.members.snapshot()
        now = stamp()
        for pid in self.watched.keys() - running.keys():
            del self.watched[pid]
        for pid, program in list(self.active.items()):
            info = running.get(pid)
            if info is None or info.start_time != program.started:
                self.log.update(program.seq, ended=now)
                del self.active[pid]
        for pid, info in running.items():
            self._watch(pid, info.start_time)
            harness = pid == self.root
            detached = not harness and info.session not in (None, self.terminal_session)
            background = not harness and info.ppid not in running
            previous = self.active.get(pid)
            if previous:
                if background and not previous.background:
                    self.log.update(previous.seq, background=True)
                    previous.background = True
                if pid not in execs:
                    continue
            if harness and self.harness is not None:
                continue
            exe, argv = platform.process_exe(pid), platform.process_cmdline(pid)
            if not exe or not argv or (harness and self.gate in argv[3:4]):
                continue
            if previous:
                # The exec notification can arrive after this image was sampled.
                if (exe, argv) == (previous.executable, previous.argv):
                    continue
                self.log.update(previous.seq, ended=now)
            seq = self.log.emit("program", t=now, pid=pid, ppid=info.ppid, exe=exe, argv=argv,
                                cwd=working_directory(pid), harness=harness, exit=None, exit_known=False,
                                ended=None, detached=detached, background=background,
                                **({"aqt_hook": True} if _aqt_hook(exe, argv) else {}))
            self.active[pid] = Program(info.start_time, seq, exe, argv, background)
            if info.start_time is not None:
                self.seen.add((pid, info.start_time))
            if harness:
                self.harness = seq
        # Include reading the executable and arguments in the look. Membership
        # alone would not ensure a process was still alive when we obtained its row.
        end = time.monotonic()
        if self.last_look is not None:
            self.max_gap_s = max(self.max_gap_s, end - self.last_look[0])
        self.last_look = start, end
        self.looks += 1

    def measurement(self, *, final: bool = False) -> dict:
        sample = {"looks": self.looks, "max_gap_s": self.max_gap_s, "counter": "pid", "seen": len(self.seen)}
        # A partial interval is never a total, even if a crashed launcher leaves this header behind.
        if final or self.counter.total is None:
            sample["total"] = self.counter.total
        return sample

    def finish(self, ended: str, result: int | None) -> None:
        total, seen = self.counter.total, len(self.seen)
        if total is not None and total < seen:
            logging.getLogger(__name__).warning("macOS PID counter measured %d starts but AQT saw %d processes", total, seen)
        for pid, program in self.active.items():
            if pid != self.root:
                self.log.update(program.seq, ended=ended, ended_by="box")
        if self.harness is not None:
            self.log.update(self.harness, ended=ended, exit=result, exit_known=result is not None)

    def close(self) -> None:
        self.queue.close()


@contextmanager
def watchdog(members: ProcessMembership, markers: tuple[Path, Path], root: platform.ProcessInfo, session: str,
             lock_fd: int, runtime: Path, control: str, env: dict):
    # The box gets neither end. EOF means the launcher exited, even with SIGKILL.
    # Duplicating the launcher lock keeps the core from recovering the log before
    # the last sandbox member is gone.
    parent, child = socket.socketpair()
    with parent, child:
        membership = [str(path) for path in markers] if members.mode == "sandbox" else [
            str(root.pid), str(root.start_time), session]
        command = [sys.executable, "-m", "aqt_ui.activity_macos_process",
                   str(child.fileno()), str(lock_fd), str(runtime), control, members.mode, *membership]
        watcher = subprocess.Popen(command, env=env, pass_fds=(child.fileno(), lock_fd),
                                   start_new_session=True, stdin=subprocess.DEVNULL,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        child.close()
        try:
            parent.settimeout(8)
            if parent.recv(1) != b"1":
                raise OSError("the Seatbelt cleanup process could not start")
            yield watcher
        finally:
            parent.close()
            watcher.wait()


def main() -> None:
    fd, lock_fd, runtime, control, mode, *membership = sys.argv[1:]
    try:
        with socket.socket(fileno=int(fd)) as parent:
            if mode == "sandbox":
                members = Members(*map(Path, membership))
            else:
                root, started, session = membership
                members = TreeMembers(int(root), int(started), session)
            parent.sendall(b"1")
            parent.recv(1)
        members.reap()
    finally:
        Path(control).unlink(missing_ok=True)
        shutil.rmtree(runtime, ignore_errors=True)
        os.close(int(lock_fd))


if __name__ == "__main__":
    main()
