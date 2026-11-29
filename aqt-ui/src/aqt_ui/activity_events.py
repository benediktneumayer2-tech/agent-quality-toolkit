"""Normalize independently observed program executions and changes to mounted files."""

from __future__ import annotations

import ast
import codecs
import hashlib
import os
import re
import signal
import stat
from dataclasses import dataclass
from datetime import UTC, datetime
from difflib import unified_diff
from pathlib import Path

GATE_NAME = "aqt-activity-gate"
TRACE_CALLS = "execve,execveat,clone,clone3,fork,vfork,chdir,fchdir,setsid"
_LINE = re.compile(r"^(\d+)\s+(\d+\.\d+)\s+(.*)$")
_RETURN = re.compile(r"\)\s+= (\d+)(?: /\* (\d+) in strace's PID NS \*/)?$")
_STRING = r'"(?:\\.|[^"\\])*"'
_ARGUMENT = re.compile(_STRING)
_EXEC = re.compile(r"\b(execve|execveat)\((.*)")
_GONE = re.compile(r"\+\+\+ (?:exited with (\d+)|killed by (SIG\w+)(?: \(core dumped\))?) \+\+\+")


def stamp(seconds: float | None = None) -> str:
    moment = datetime.now(UTC) if seconds is None else datetime.fromtimestamp(seconds, UTC)
    return moment.isoformat(timespec="milliseconds")


def _string(token: str) -> str:
    # strace prints C strings in ASCII with octal escapes for bytes outside ASCII.
    try:
        return ast.literal_eval("b" + token).decode("utf-8", "replace")
    except (SyntaxError, ValueError):
        return token[1:-1]


def _exec_arguments(call: str, args: str, cwd: str) -> tuple[str, list[str]] | None:
    path = _ARGUMENT.search(args)
    if not path:
        return None
    argv_start = args.find("[", path.end())
    if argv_start < 0:
        return None
    # Skip the strings before searching for the closing bracket (an arg can contain one).
    argv = []
    at = argv_start + 1
    while match := _ARGUMENT.match(args, at):
        argv.append(_string(match[0]))
        at = match.end()
        if args[at:at + 2] != ", ":
            break
        at += 2
    name = _string(path[0])
    base = cwd
    if call == "execveat":
        # With -y, strace spells directory or executable descriptors as 3</path>.
        fd = re.search(r"<(/[^>]*)>", args[:path.start()])
        if fd:
            base = fd[1]
    return os.path.normpath(os.path.join(base, name)), argv


@dataclass
class Process:
    parent: int | None
    group: int
    cwd: list[str]                  # shared when the kernel shares CLONE_FS
    detached: bool = False


class Programs:
    """Follow successful execs through fork, cwd changes, replacement, and exit.

    PIDs are those of the observer namespace, also used for connection attribution.
    The gate identifies the first process inside the agent box. Setup commands
    preceding it, other applications, and unsuccessful PATH lookups stay out.
    """

    def __init__(self, project: str, emit, update, *, init_pid: int):
        self.project, self.emit, self.update = project, emit, update
        self.init_pid = init_pid
        self.root_pid: int | None = None
        self.root_exit: int | None = None
        self.harness_pid: int | None = None
        self.harness_ended: float | None = None
        self.detached_kills: list[tuple[int, float]] = []
        self.inflight: dict[int, tuple[str, str]] = {}
        self.processes: dict[int, Process] = {}
        self.pending: dict[int, list[tuple[str, str]]] = {}
        self.active: dict[int, int] = {}
        self.began = False

    def line(self, raw: str) -> None:
        match = _LINE.match(raw.rstrip("\n"))
        if not match:
            return
        pid, t, call = int(match[1]), match[2], match[3]
        if self.root_pid is None:
            self.root_pid = pid
        if call.endswith("<unfinished ...>"):
            self.inflight[pid] = (t, call.removesuffix("<unfinished ...>"))
            return
        if call.startswith("<... "):
            previous = self.inflight.pop(pid, None)
            if not previous or " resumed>" not in call:
                return
            t, prefix = previous
            call = prefix + call.split(" resumed>", 1)[1]
        self._handle(pid, t, call)

    def _handle(self, pid: int, t: str, call: str) -> None:
        exit_match = _GONE.fullmatch(call)
        if exit_match and pid == self.root_pid:
            self.root_exit = self._exit(exit_match)
        if not self.began:
            if not call.startswith('execve("/bin/sh",') or not _RETURN.search(call):
                return
            execution = _exec_arguments("execve", call[len("execve("):], self.project)
            if execution is None or execution[1][3:4] != [GATE_NAME]:
                return
            self.began = True
            self.harness_pid = pid
            self.processes[pid] = Process(self.init_pid, pid, [self.project])
            return
        if pid in (self.root_pid, self.init_pid):
            return
        proc = self.processes.get(pid)
        if proc is None:
            # vfork (and occasionally clone) returns after the first child line.
            self.pending.setdefault(pid, []).append((t, call))
            return
        if exit_match:
            code = self._exit(exit_match)
            if pid == self.harness_pid:
                self.harness_ended = float(t)
            if proc.detached and code == -signal.SIGKILL and pid in self.active:
                self.detached_kills.append((self.active[pid], float(t)))
            self._end(pid, t, code)
            self.processes.pop(pid, None)
            return
        result = _RETURN.search(call)
        if not result:
            return
        if call.startswith(("clone(", "clone3(", "vfork(", "fork(")):
            child = int(result[2] or result[1])
            if child:
                thread = "CLONE_THREAD" in call
                parent = proc.parent if thread or "CLONE_PARENT" in call else proc.group
                self.processes[child] = Process(parent, proc.group if thread else child,
                                                proc.cwd if "CLONE_FS" in call else proc.cwd.copy(), proc.detached)
                for child_t, child_call in self.pending.pop(child, ()):
                    self._handle(child, child_t, child_call)
            return
        if call.startswith("chdir("):
            dest = _ARGUMENT.search(call)
            if dest:
                proc.cwd[0] = os.path.normpath(os.path.join(proc.cwd[0], _string(dest[0])))
            return
        if call.startswith("fchdir("):
            dest = re.search(r"<(/[^>]*)>", call)
            if dest:
                proc.cwd[0] = dest[1]
            return
        if call.startswith("setsid("):
            proc.detached = True
            if pid in self.active:
                self.update(self.active[pid], detached=True)
            return
        match = _EXEC.match(call)
        if match and (execution := _exec_arguments(match[1], match[2], proc.cwd[0])):
            exe, argv = execution
            self._end(pid, t, None)
            self.active[pid] = self.emit("program", t=stamp(float(t)), pid=pid, ppid=proc.parent, exe=exe,
                                         argv=argv, cwd=proc.cwd[0], exit=None, ended=None, detached=proc.detached)

    @staticmethod
    def _exit(match) -> int | None:
        if match[1] is not None:
            return int(match[1])
        signum = getattr(signal, match[2], None)
        return -int(signum) if signum is not None else None

    def _end(self, pid: int, t: str, code: int | None) -> None:
        seq = self.active.pop(pid, None)
        if seq is not None:
            self.update(seq, exit=code, ended=stamp(float(t)))

    def finish(self, ended: str, *, stopped_at: float | None = None) -> bool:
        # Salvage successful execs whose fork line did not make it out before the tracer died.
        complete = not self.pending and not self.inflight
        for pid, pending in list(self.pending.items()):
            self.processes[pid] = Process(None, pid, [self.project])
            for t, call in pending:
                self._handle(pid, t, call)
        for seq, when in self.detached_kills:
            if ((stopped_at is not None and when >= stopped_at)
                    or (self.harness_ended is not None and when >= self.harness_ended)):
                self.update(seq, ended_by="box")
        for pid, seq in self.active.items():
            fields = {"ended_by": "box"} if self.processes[pid].detached else {}
            self.update(seq, ended=ended, **fields)
        self.active.clear()
        return complete


PREVIEW_BYTES = 64 * 1024
DIFF_BYTES = 8192


@dataclass(frozen=True)
class File:
    digest: str
    size: int
    text: str | None
    mode: int


def _regular(fd: int, name: str, preview: bool) -> File | None:
    # A path may be swapped while an agent is writing. Avoid following links
    # out of the granted roots, and don't let a substituted pipe block a scan.
    f = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
    with os.fdopen(f, "rb") as handle:
        mode = os.fstat(f).st_mode
        if not stat.S_ISREG(mode):
            return None
        digest = hashlib.sha256()
        head = bytearray()
        size = 0
        for block in iter(lambda: handle.read(128 * 1024), b""):
            digest.update(block)
            if preview and len(head) < PREVIEW_BYTES:
                head.extend(block[:PREVIEW_BYTES - len(head)])
            size += len(block)
        text = None
        if preview and b"\x00" not in head:
            try:
                text = codecs.getincrementaldecoder("utf-8")().decode(head, final=size <= len(head))
            except UnicodeError:
                pass
        return File(digest.hexdigest(), size, text, mode)


def manifest(roots: dict[str, Path], *, private: set[str] = frozenset()) -> tuple[dict, bool]:
    """Hashes of regular files and link targets. Read text prefixes for diffs."""
    files = {}
    complete = True

    def scan(fd: int, label: str, prefix: str = "") -> None:
        nonlocal complete
        with os.scandir(fd) as entries:
            for entry in entries:
                rel = prefix + entry.name
                try:
                    info = entry.stat(follow_symlinks=False)
                    if stat.S_ISDIR(info.st_mode):
                        child = os.open(entry.name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
                        try:
                            scan(child, label, rel + "/")
                        finally:
                            os.close(child)
                    elif stat.S_ISLNK(info.st_mode):
                        target = os.fsencode(os.readlink(entry.name, dir_fd=fd))
                        files[label, rel] = File(hashlib.sha256(target).hexdigest(), len(target), None, info.st_mode)
                    elif stat.S_ISREG(info.st_mode):
                        preview = label not in private and entry.name not in (".credentials.json", "auth.json")
                        item = _regular(fd, entry.name, preview)
                        if item is not None:
                            files[label, rel] = item
                        else:
                            complete = False
                    else:
                        files[label, rel] = File("", 0, None, info.st_mode)
                except FileNotFoundError:
                    continue            # gone while listing
                except OSError:
                    complete = False

    for label, path in roots.items():
        try:
            if path.is_file():
                directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
                try:
                    item = _regular(directory, path.name, label not in private)
                    if item:
                        files[label, Path(label).name] = item
                finally:
                    os.close(directory)
                continue
            directory = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                scan(directory, label)
            finally:
                os.close(directory)
        except OSError:
            complete = False
    return files, complete


def _diff(name: str, old: File | None, new: File | None) -> tuple[str | None, bool]:
    if any(item is not None and item.text is None for item in (old, new)):
        return None, False
    if old is None:
        result = new.text
    else:
        after = new.text if new else ""
        lines = unified_diff(old.text.splitlines(keepends=True), after.splitlines(keepends=True),
                             fromfile=f"a/{name}", tofile=f"b/{name}" if new else "/dev/null")
        result = "".join(line if line.endswith("\n") else line + "\n\\ No newline at end of file\n"
                         for line in lines) or None
    raw = (result or "").encode("utf-8")
    clipped = len(raw) > DIFF_BYTES or any(item and item.size > PREVIEW_BYTES for item in (old, new))
    if result is not None and clipped:
        result = raw[:DIFF_BYTES].decode("utf-8", "ignore")
    return result, clipped


def file_changes(before: dict, after: dict):
    for root, path in sorted(before.keys() | after.keys()):
        old, new = before.get((root, path)), after.get((root, path))
        if old and new and (old.mode, old.digest) == (new.mode, new.digest):
            continue
        # Unix filenames need not be valid UTF-8. The hashes still cover the underlying bytes.
        display = os.fsencode(path).decode("utf-8", "replace")
        diff, clipped = _diff(display, old, new)
        yield {"root": root, "path": display, "change": "deleted" if new is None else "added" if old is None else "modified",
               "diff": diff, "diff_truncated": clipped, "size": (new or old).size}
