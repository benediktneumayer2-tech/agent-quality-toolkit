"""Sample Seatbelt processes, and reap them even when the session launcher dies."""

from __future__ import annotations

import ctypes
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


class Members:
    def __init__(self, writable: Path, read_only: Path):
        # The paths are siblings with random names. An unconfined process can write
        # both. Another sandbox generally permits both or neither. Our profile
        # permits one and denies the other, including after fork, exec or reparenting.
        lib = ctypes.CDLL("/usr/lib/libsandbox.1.dylib")
        self.check = lib.sandbox_check
        self.check.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int]
        self.path_filter = 1 | ctypes.c_int.in_dll(lib, "SANDBOX_CHECK_NO_REPORT").value
        self.writable, self.read_only = writable, read_only
        self.paths = tuple(ctypes.c_char_p(os.fsencode(path)) for path in (writable, read_only))

    def contains(self, pid: int) -> bool:
        allowed, denied = self.paths
        return (self.check(pid, b"file-write-data", self.path_filter, allowed) == 0
                and self.check(pid, b"file-write-data", self.path_filter, denied) == 1)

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
    def __init__(self, log, members: Members, root: int, gate: str):
        self.log, self.members, self.root, self.gate = log, members, root, gate
        self.queue = select.kqueue()
        self.watched: dict[int, int | None] = {}
        self.active: dict[int, Program] = {}
        self.harness = None
        self.terminal_session = os.getsid(root)
        self._watch(root, platform.process_info(root).start_time)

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
            if harness:
                self.harness = seq

    def finish(self, ended: str, result: int | None) -> None:
        for pid, program in self.active.items():
            if pid != self.root:
                self.log.update(program.seq, ended=ended, ended_by="box")
        if self.harness is not None:
            self.log.update(self.harness, ended=ended, exit=result, exit_known=result is not None)

    def close(self) -> None:
        self.queue.close()


@contextmanager
def watchdog(members: Members, lock_fd: int, runtime: Path, control: str, env: dict):
    # The box gets neither end. EOF means the launcher exited, even with SIGKILL.
    # Duplicating the launcher lock keeps the core from recovering the log before
    # the last sandbox member is gone.
    parent, child = socket.socketpair()
    with parent, child:
        command = [sys.executable, "-m", "aqt_ui.activity_macos_process",
                   str(child.fileno()), str(lock_fd), str(members.writable), str(members.read_only),
                   str(runtime), control]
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
    fd, lock_fd, writable, read_only, runtime, control = sys.argv[1:]
    try:
        members = Members(Path(writable), Path(read_only))
        with socket.socket(fileno=int(fd)) as parent:
            parent.sendall(b"1")
            parent.recv(1)
        members.reap()
    finally:
        Path(control).unlink(missing_ok=True)
        shutil.rmtree(runtime, ignore_errors=True)
        os.close(int(lock_fd))


if __name__ == "__main__":
    main()
