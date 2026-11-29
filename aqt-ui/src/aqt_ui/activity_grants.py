"""The box mounts, the grants they expose, and the person's per-project choices."""

from __future__ import annotations

import json
import os
import stat
from dataclasses import dataclass
from pathlib import Path

from aqt_evidence import platform, state_dir

from .activity import ActivityProblem
from .activity_events import FileRoot
from .config import replace_text

SYSTEM_FOLDERS = ("/usr", "/etc", "/opt")
SYSTEM_LINKS = ("/bin", "/sbin", "/lib", "/lib32", "/lib64", "/libx32")
DEV_TOOLS = (".local/bin", ".local/share/uv", ".cargo/bin", ".rustup", ".nvm")
CACHE_PATHS = {".cache": "xdg", ".npm": "npm", ".cargo/registry": "cargo-registry", ".cargo/git": "cargo-git"}
PRIVATE_HOME = (
    ".ssh", ".gnupg", ".config", ".local/share/keyrings", ".local/share/kwalletd",
    ".mozilla", ".pki", ".var/app/org.mozilla.firefox", ".var/app/org.chromium.Chromium",
    "snap/firefox", "snap/chromium", ".aws", ".kube", ".docker", ".npmrc", ".netrc",
    ".gitconfig", ".git-credentials", ".cargo/credentials", ".cargo/credentials.toml",
    ".claude", ".claude.json", ".codex", ".local/share/claude", *CACHE_PATHS,
)
WRITABLE_PLACES = {
    "project": "project", "worktree_git": "worktree_git", "harness_state": "harness",
    "aqt_cache": "cache", "box_home_tmp": "temp", "allowed_folder": "allowed",
}


def connected_project(value, connected) -> Path:
    if isinstance(value, str):
        try:
            selected = Path(value).expanduser().resolve()
            if selected in {p.resolve() for p in connected} and selected.is_dir():
                return selected
        except (ValueError, OSError, RuntimeError):
            pass
    raise ActivityProblem("activity_project", 400)


def _overlaps(a: Path, b: Path) -> bool:
    return a.is_relative_to(b) or b.is_relative_to(a)


def safe_grant(path: Path, home: Path, *, harness: str | None = None) -> None:
    from aqt_trail.config import load_config

    private = [home / name for name in PRIVATE_HOME
               if name != harness]
    trail = load_config()
    protected = [*(Path(p) for p in (*SYSTEM_FOLDERS, *SYSTEM_LINKS, "/dev", "/proc", "/sys", "/run")),
                 state_dir(), platform.config_dir(), trail.state.absolute(), trail.socket_path.absolute(), *private]
    sink, _, location = os.environ.get("AQT_SINK", "").partition(":")
    if location and sink in ("file", "unix"):
        protected.append(Path(location).expanduser().absolute())
    for name in ("AQT_QUARANTINE_STATE", "AQT_QUARANTINE_CONFIG", "AQT_SIGNERS"):
        if location := os.environ.get(name):
            protected.append(Path(location).expanduser().absolute())
    if path in home.parents or path == home or path == Path("/tmp"):
        raise ActivityProblem("activity_grants", 400)
    for item in protected:
        if _overlaps(path, item) or _overlaps(path, item.resolve()):
            raise ActivityProblem("activity_grants", 400)


def _grants_file() -> Path:
    return state_dir() / "activity-grants.json"


def _load() -> dict:
    try:
        return json.loads(_grants_file().read_bytes())
    except FileNotFoundError:
        return {}


def project_grants(project: Path) -> list[dict]:
    return _load().get(str(project), [])


def set_grant(project: Path, value, mode, *, remove: bool = False) -> dict:
    if not isinstance(value, str) or (not remove and mode not in ("read", "write")):
        raise ActivityProblem("activity_grant_input", 400)
    try:
        candidate = Path(value).expanduser()
        home = Path.home().resolve()
        if not candidate.is_absolute():
            raise ActivityProblem("activity_grant_input", 400)
        path = candidate.resolve()
        if not remove:
            safe_grant(candidate, home)
            safe_grant(path, home)
            if path == project or not path.is_dir():
                raise ActivityProblem("activity_grant_input", 400)
    except (OSError, ValueError, RuntimeError):
        raise ActivityProblem("activity_grant_input", 400) from None

    file = _grants_file()
    platform.ensure_private_dir(file.parent)
    fd = platform.open_nofollow(file.with_suffix(".lock"), os.O_RDWR | os.O_CREAT)
    try:
        platform.lock(fd)
        all_grants = _load()
        grants = [row for row in all_grants.get(str(project), []) if row["path"] not in (str(candidate), str(path))]
        if not remove:
            grants.append({"path": str(path), "mode": mode})
        all_grants[str(project)] = grants
        replace_text(file, json.dumps(all_grants, indent=2) + "\n")
    finally:
        os.close(fd)
    return {"ok": True, "grants": grants}


@dataclass(frozen=True)
class Mount:
    source: Path | str | None
    target: Path
    mode: str
    code: str
    option: str
    by_user: bool = False


class Mounts:
    def __init__(self):
        self.entries: dict[Path, Mount] = {}
        self.notes: list[dict] = []

    def add(self, source: Path | str | None, target: Path | str, mode: str, code: str, *, option=None) -> None:
        dest = Path(target)
        self.entries[dest] = Mount(source, dest, mode, code,
                                   option or ("--bind" if mode.startswith("write") else "--ro-bind"),
                                   code == "allowed_folder")

    def mount_order(self) -> list[Mount]:
        return sorted(self.entries.values(), key=lambda mount: len(mount.target.parts))

    def arguments(self, *, readonly: bool = False) -> list[str]:
        args = []
        for mount in self.mount_order():
            if readonly and mount.code == "box_home_tmp":
                args += ["--tmpfs", str(mount.target)]
                continue
            args.append("--ro-bind" if readonly and mount.mode.startswith("write") else mount.option)
            if mount.source is not None:
                args.append(str(mount.source))
            args.append(str(mount.target))
        return args

    def grants(self) -> list[dict]:
        return [dict(mode=mount.mode, code=mount.code, path=str(mount.target), by_user=mount.by_user)
                for mount in self.entries.values() if mount.code != "socket_masked"] + [
                    {"mode": "network", "code": "web_via_recorder", "path": "", "by_user": False},
                    {"mode": "hidden", "code": "everything_else", "path": "", "by_user": False},
                ]

    def roots(self) -> dict[str, FileRoot]:
        return {str(m.target): FileRoot(m.source, WRITABLE_PLACES[m.code], self.covered(m.target))
                for m in self.entries.values() if m.mode.startswith("write") and isinstance(m.source, Path)}

    def covered(self, parent: Path) -> frozenset[str]:
        return frozenset(str(target.relative_to(parent)) for target in self.entries
                         if target != parent and target.is_relative_to(parent))

    def contains_dir(self, path: Path, seen: frozenset[Path] = frozenset()) -> bool:
        if path in seen:
            return False
        for mount in reversed(self.mount_order()):
            if not path.is_relative_to(mount.target):
                continue
            relative = path.relative_to(mount.target)
            if mount.option == "--symlink":
                target = Path(os.path.normpath(mount.target.parent / mount.source / relative))
                return self.contains_dir(target, seen | {path})
            if not isinstance(mount.source, Path):
                return False
            try:
                candidate = mount.source / relative
                real = candidate.resolve(strict=True)
                if not real.is_dir():
                    return False
                return real.is_relative_to(mount.source) or self.contains_dir(real, seen | {path})
            except (OSError, RuntimeError, ValueError):
                return False
        return False

    def mask_sockets(self) -> None:
        # Symlinks are resolved by the box itself. Scan their targets only in
        # mounts that expose the target, and skip files masked by another bind.
        sockets = set()
        for mount in self.entries.values():
            if not isinstance(mount.source, Path):
                continue
            if mount.source.is_dir():
                try:
                    sockets.update(mount.target / path for path in _socket_paths(
                        mount.source, self.covered(mount.target)))
                except OSError:
                    raise ActivityProblem("activity_socket_scan") from None
            elif mount.source.is_socket():
                sockets.add(mount.target)
        for target in sorted(sockets):
            self.add(Path("/dev/null"), target, "read", "socket_masked")
            self.notes.append({"code": "socket_masked", "args": {"path": str(target)}})


def _socket_paths(source: Path, covered: frozenset[str], prefix: str = ""):
    with os.scandir(source) as entries:
        for entry in entries:
            rel = prefix + entry.name
            if rel in covered or entry.is_symlink():
                continue
            try:
                if entry.is_dir(follow_symlinks=False):
                    yield from _socket_paths(Path(entry.path), covered, rel + "/")
                elif not entry.is_file(follow_symlinks=False) and stat.S_ISSOCK(
                        entry.stat(follow_symlinks=False).st_mode):
                    yield rel
            except (FileNotFoundError, PermissionError):
                continue
