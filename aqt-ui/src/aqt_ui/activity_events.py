"""Normalize independently observed program executions and changes to mounted files."""

from __future__ import annotations

import ast
import codecs
import hashlib
import os
import re
import signal
import stat
from dataclasses import dataclass, field
from datetime import UTC, datetime
from difflib import unified_diff
from pathlib import Path

_SHELLS = {"bash", "dash", "sh", "zsh", "fish", "ash", "ksh"}
_HOOK = re.compile(r"(?:^|[ /])aqt(?:(?:-toolkit)? (?:trail|quarantine|change)|-(?:trail|quarantine|change)) "
                   r"(?:hook (?:claude-code|commit-msg)|check-commit|released)\b")


def shell_command(exe: str, argv: list[str]) -> str | None:
    program = Path(exe).name
    if (program.lower().removesuffix(".exe") if os.name == "nt" else program) in _SHELLS:
        for index, arg in enumerate(argv[1:-1], 1):
            if arg.startswith("-") and not arg.startswith("--") and "c" in arg[1:]:
                return argv[index + 1]
    return None


def _aqt_hook(exe: str, argv: list[str]) -> bool:
    if exe.startswith("/run/aqt-activity/bin/"):
        return bool(_HOOK.search(" ".join([exe, *argv[1:]])))
    if "-m" in argv and "aqt_ui.activity_hooks" in argv:
        return True
    return bool(_HOOK.search(shell_command(exe, argv) or " ".join(argv)))


GATE_NAME = "aqt-activity-gate"
TRACE_CALLS = "execve,execveat,clone,clone3,fork,vfork,chdir,fchdir,set_robust_list"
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
    hook: bool = False
    chain: list[int] = field(default_factory=list)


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
        self.harness_marked = False
        self.harness_ended: float | None = None
        self.kills: list[tuple[int, float]] = []
        self.inflight: dict[int, tuple[str, str]] = {}
        self.processes: dict[int, Process] = {}
        self.pending: dict[int, list[tuple[str, str]]] = {}
        self.active: dict[int, int] = {}
        self.children: dict[int, set[int]] = {}
        self.exits: dict[int, float] = {}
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
            if code == -signal.SIGKILL and pid in self.active:
                self.kills.append((self.active[pid], float(t)))
            self.exits[pid] = float(t)
            self._end(pid, t, code)
            for child in self.children.pop(pid, ()):
                if child in self.active:
                    self.update(self.active[child], background=True)
            self.children.get(proc.parent, set()).discard(pid)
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
                                                proc.cwd if "CLONE_FS" in call else proc.cwd.copy(),
                                                proc.hook)
                if parent is not None and not thread:
                    self.children.setdefault(parent, set()).add(child)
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
        match = _EXEC.match(call)
        if match and (execution := _exec_arguments(match[1], match[2], proc.cwd[0])):
            exe, argv = execution
            self._end(pid, t, None)
            tags = {}
            if pid == self.harness_pid and not self.harness_marked:
                tags["harness"] = self.harness_marked = True
            if proc.parent in self.exits and self.exits[proc.parent] <= float(t):
                tags["background"] = True
            if not proc.hook and _aqt_hook(exe, argv):
                proc.hook = True
                for seq in proc.chain:
                    self.update(seq, aqt_hook=True)
                proc.chain.clear()
            if proc.hook:
                tags["aqt_hook"] = True
            seq = self.emit("program", t=stamp(float(t)), pid=pid, ppid=proc.parent, exe=exe,
                            argv=argv, cwd=proc.cwd[0], exit=None, ended=None, **tags)
            self.active[pid] = seq
            if not proc.hook:
                proc.chain.append(seq)

    @staticmethod
    def _exit(match) -> int | None:
        if match[1] is not None:
            return int(match[1])
        signum = getattr(signal, match[2], None)
        return -int(signum) if signum is not None else None

    def _end(self, pid: int, t: str, code: int | None) -> None:
        seq = self.active.pop(pid, None)
        if seq is not None:
            parent_end = self.exits.get(self.processes[pid].parent)
            fields = {"background": True} if parent_end is not None and parent_end < float(t) else {}
            self.update(seq, exit=code, ended=stamp(float(t)), **fields)

    def finish(self, ended: str, *, stopped_at: float | None = None) -> bool:
        # Salvage successful execs whose fork line did not make it out before the tracer died.
        complete = not self.pending and not self.inflight
        for pid, pending in list(self.pending.items()):
            self.processes[pid] = Process(None, pid, [self.project])
            for t, call in pending:
                self._handle(pid, t, call)
        for seq, when in self.kills:
            if ((stopped_at is not None and when >= stopped_at)
                    or (self.harness_ended is not None and when >= self.harness_ended)):
                self.update(seq, ended_by="box")
        for pid, seq in self.active.items():
            proc = self.processes[pid]
            fields = {"ended_by": "box"} if proc.parent in self.exits else {}
            self.update(seq, ended=ended, **fields)
        self.active.clear()
        return complete


PREVIEW_BYTES = 64 * 1024
DIFF_BYTES = 8192
DEPENDENCY_DIRS = {".venv", "node_modules", "__pycache__", ".tox", ".nox", ".cache"}


@dataclass(frozen=True)
class FileRoot:
    source: Path
    place: str
    covered: frozenset[str] = frozenset()


@dataclass(frozen=True)
class File:
    fingerprint: str | tuple[int, int]
    size: int
    text: str | None
    mode: int
    private: bool = False
    inode: int = 0          # kept for sockets: the late-socket check matches them to the host's socket list


def _secret_name(name: str) -> bool:
    name = name.casefold()
    return (name.startswith(".env") or name.endswith((".pem", ".key"))
            or "credentials" in name or name == "auth.json")


def _regular(fd: int, name: str) -> File | None:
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
            if len(head) < PREVIEW_BYTES:
                head.extend(block[:PREVIEW_BYTES - len(head)])
            size += len(block)
        text = None
        if b"\x00" not in head:
            try:
                text = codecs.getincrementaldecoder("utf-8")().decode(head, final=size <= len(head))
            except UnicodeError:
                pass
        return File(digest.hexdigest(), size, text, mode)


def manifest(roots: dict[str, FileRoot], *, interim: bool = False) -> tuple[dict, bool]:
    """Record metadata everywhere and read content only in previewable locations."""
    files = {}
    complete = True

    def record(fd: int, name: str, info: os.stat_result, label: str, rel: str, private: bool) -> None:
        nonlocal complete
        if private or not stat.S_ISREG(info.st_mode):
            item = File((info.st_mtime_ns, info.st_ctime_ns), info.st_size, None, info.st_mode, private,
                        info.st_ino if stat.S_ISSOCK(info.st_mode) else 0)
        else:
            item = _regular(fd, name)
        if item is None:
            complete = False
        else:
            files[label, rel] = item

    def scan(fd: int, label: str, private: bool, covered: frozenset[str], prefix: str = "") -> None:
        nonlocal complete
        with os.scandir(fd) as entries:
            for entry in entries:
                rel = prefix + entry.name
                if rel in covered:
                    continue
                secret = private or _secret_name(entry.name)
                try:
                    info = entry.stat(follow_symlinks=False)
                    if stat.S_ISDIR(info.st_mode):
                        if interim and entry.name in DEPENDENCY_DIRS:
                            continue
                        child = os.open(entry.name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
                        try:
                            scan(child, label, secret, covered, rel + "/")
                        finally:
                            os.close(child)
                    else:
                        record(fd, entry.name, info, label, rel, secret)
                except FileNotFoundError:
                    continue            # gone while listing
                except OSError:
                    complete = False

    for label, root in roots.items():
        if interim and root.place == "cache":
            continue
        path = root.source
        private = root.place not in ("project", "allowed") or _secret_name(Path(label).name)
        try:
            info = path.lstat()
            if not stat.S_ISDIR(info.st_mode):
                directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
                try:
                    record(directory, path.name, info, label, Path(label).name, private)
                finally:
                    os.close(directory)
                continue
            directory = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                scan(directory, label, private, root.covered)
            finally:
                os.close(directory)
        except OSError:
            complete = False
    return files, complete


def interim_baseline(files: dict, roots: dict[str, FileRoot]) -> dict:
    return {key: value for key, value in files.items() if roots[key[0]].place != "cache"
            and not DEPENDENCY_DIRS.intersection(key[1].split("/")[:-1])}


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


def _runs_later(path: str, place: str) -> bool:
    parts = Path(path).parts
    if not parts:
        return False
    top = parts[0]
    if place == "harness" and (top in ("CLAUDE.md", "hooks", "commands", "agents")
                               or top.startswith("settings") and top.endswith(".json")):
        return True
    if place == "worktree_git" and (top in ("hooks", "config") or path.endswith("/config.worktree")):
        return True
    if parts[-1] == ".mcp.json":
        return True
    for index, part in enumerate(parts[:-1]):
        inner = parts[index + 1]
        if part == ".git" and inner in ("config", "hooks"):
            return True
        if part == ".claude" and inner.startswith("settings") and inner.endswith(".json"):
            return True
    return False


def file_changes(before: dict, after: dict, roots: dict[str, FileRoot]):
    for root, path in sorted(before.keys() | after.keys()):
        old, new = before.get((root, path)), after.get((root, path))
        if old and new and (old.mode, old.size, old.fingerprint) == (new.mode, new.size, new.fingerprint):
            continue
        # Unix filenames need not be valid UTF-8. The snapshot uses the underlying bytes.
        display = os.fsencode(path).decode("utf-8", "replace")
        row = {"root": root, "path": display, "place": roots[root].place,
               "change": "deleted" if new is None else "added" if old is None else "modified",
               "size": (new or old).size}
        if _runs_later(path, row["place"]):
            row["runs_later"] = True
        if (new or old).private:
            row["content_stored"] = False     # names and sizes only: such files can hold keys
        else:
            diff, clipped = _diff(display, old, new)
            row.update(diff=diff, diff_truncated=clipped)
        yield row
