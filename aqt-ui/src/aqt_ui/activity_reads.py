"""Summarize Linux file opens against the mount descriptions in the session header."""

from __future__ import annotations

from dataclasses import dataclass, field
from posixpath import basename, dirname, join, normpath

from .activity import SessionLog, observation
from .activity_events import Open, ProgramRef, _runs_later, _secret_name, stamp
from .activity_grants import PRIVATE_HOME

_LISTED = {"project", "allowed_folder"}
_PINNED = _LISTED | {"worktree_git", "harness_state"}
_PER_PLACE = {"system", "dev_tools", "aqt_parts", "harness_program"}


@dataclass
class Summary:
    t: str
    count: int = 0
    directories: int = 0
    paths: set[str] = field(default_factory=set)


class Reads:
    def __init__(self, log: SessionLog, session: dict, home: str):
        self.log, self.session = log, session
        self.mounts = {row["path"]: row["code"] for row in session["grants"] if row["path"].startswith("/")}
        self.refused = {join(home, name) for names in PRIVATE_HOME.values() for name in names}
        self.first: dict[str, tuple[str, int]] = {}
        self.attempts: set[tuple[int, str]] = set()
        self.summaries: dict[tuple[str, ProgramRef | None], Summary] = {}

    @staticmethod
    def program_fields(program: ProgramRef) -> dict:
        return {"program": program.seq, "pid": program.pid, "exe": program.exe}

    def partial(self, **fields) -> None:
        coverage = self.session["coverage"]
        if coverage["reads"] == "all" or fields:
            coverage["reads"] = "sampled"
            self.session.update(observed=observation(coverage, self.session.get("late_sockets")), **fields)
            self.log.save(self.session)

    def mounted(self, t: str, program: ProgramRef, syscall: str) -> None:
        details = dict(t=stamp(float(t)), syscall=syscall, **self.program_fields(program))
        self.log.emit("session", what="own-mount", detail_code="own_mount",
                      detail_args={"program": program.exe, "call": syscall}, **details)
        if not self.session.get("own_mounts"):
            self.partial(own_mounts=details)

    def place(self, path: str) -> tuple[str | None, str]:
        root = path
        while root:
            if place := self.mounts.get(root):
                # Ordinary .git directories share the project mount. Linked worktrees have a separate mount.
                if place in _LISTED and ".git" in path[len(root) + 1:].split("/"):
                    place = "worktree_git"
                return root, place
            parent = dirname(root)
            if parent == root:
                break
            root = parent
        return None, "unknown"

    def opened(self, t: str, program: ProgramRef, cwd: str, opening: Open) -> None:
        if opening.refused:
            if opening.path is not None:
                path = normpath(join(cwd, opening.path))
                root = path
                while root != dirname(root):
                    if root in self.refused:
                        if ((key := (program.seq, path)) not in self.attempts
                                and self.place(path)[1] in ("box_home_tmp", "unknown")):
                            self.attempts.add(key)
                            self.log.emit("reads", what="refused", t=stamp(float(t)), path=path,
                                          **self.program_fields(program))
                        break
                    root = dirname(root)
            return
        if not opening.resolved:
            self.partial()
            if opening.path is None:
                return
            path = normpath(join(cwd, opening.path))
            root, place = None, "unknown"
        else:
            path = opening.path
            root, place = self.place(path)

        if root is not None:
            key = (place, None if place in _PER_PLACE else program)
            summary = self.summaries.get(key)
            if summary is None:
                summary = self.summaries[key] = Summary(t)
            if opening.directory:
                summary.directories += 1
                return
            if place in _LISTED:
                summary.paths.add(path)
            else:
                summary.count += 1
        if opening.directory:
            return

        rel = path[len(root):].lstrip("/") if root else path
        sensitive = place in _PINNED and _secret_name(basename(path))
        runs_later = place in _PINNED and _runs_later(rel or basename(path),
                                                    "harness" if place == "harness_state" else place)
        if not (place in _LISTED or place == "unknown" or sensitive or runs_later
                or place == "harness_state" and not program.harness):
            return
        previous = self.first.get(path)
        if previous is not None and previous[0] <= t:
            return
        fields = dict(t=stamp(float(t)), path=path, root=root, place=place, resolved=opening.resolved,
                      sensitive=sensitive, runs_later=runs_later, **self.program_fields(program))
        if previous is None:
            seq = self.log.emit("reads", what="opened", **fields)
        else:
            seq = previous[1]
            self.log.update(seq, **fields)
        self.first[path] = (t, seq)

    def finish(self) -> None:
        for (place, program), summary in self.summaries.items():
            fields = self.program_fields(program) if program is not None else {}
            if place in _LISTED and len(summary.paths) <= 20:
                fields["paths"] = sorted(summary.paths)
            self.log.emit("reads", what="summary", t=stamp(float(summary.t)), place=place,
                          count=summary.count + len(summary.paths), directories=summary.directories, **fields)
