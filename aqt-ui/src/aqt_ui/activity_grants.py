"""The box mounts, the grants they expose, and the person's per-project choices."""

from __future__ import annotations

import json
import os
import re
import stat
import subprocess
from dataclasses import dataclass
from pathlib import Path

from aqt_evidence import platform, state_dir

from .activity import ActivityProblem
from .activity_events import FileRoot
from .config import replace_text

SYSTEM_FOLDERS = ("/usr", "/etc", "/opt")
SYSTEM_LINKS = ("/bin", "/sbin", "/lib", "/lib32", "/lib64", "/libx32")
DEV_TOOLS = {".local/bin": "your own programs", ".local/share/uv": "uv", ".cargo/bin": "Rust", ".rustup": "Rust",
             ".nvm": "Node (nvm)"}
CACHE_PATHS = {".cache": "xdg", ".npm": "npm", ".cargo/registry": "cargo-registry", ".cargo/git": "cargo-git"}
PRIVATE_HOME = {
    "ssh_keys": (".ssh",),
    "gpg_keys": (".gnupg",),
    "keyring": (".local/share/keyrings", ".local/share/kwalletd"),
    "browser_profile": (".mozilla", ".pki", ".config/chromium", ".config/google-chrome", ".var/app/org.mozilla.firefox",
                        ".var/app/org.chromium.Chromium", "snap/firefox", "snap/chromium"),
    "login_folder": (".aws", ".kube", ".docker", ".config/gh", ".npmrc", ".netrc", ".git-credentials",
                     ".cargo/credentials", ".cargo/credentials.toml"),
    "contains_secrets": (".config", ".gitconfig", ".claude", ".claude.json", ".codex", ".pi", ".local/share/claude", *CACHE_PATHS),
}
MACOS_PRIVATE_HOME = {
    "keyring": ("Library/Keychains",),
    "browser_profile": ("Library/Safari", "Library/Application Support/Google/Chrome",
                        "Library/Application Support/Firefox", "Library/Application Support/Chromium"),
}
# ss -Hxae: netid, state, queues, the socket's path, its number, the peer, then "ino:" (the inode of the
# socket file) for sockets bound to a path. Paths may contain spaces.
SS_LINE = re.compile(r"^\S+\s+\S+\s+\d+\s+\d+\s+(.+?)\s+\d+\s+\S+\s+\d+\s.*?\bino:(\d+)\b")
# read-only system and program folders: sockets there are masked from the host's socket list, not by a walk
LISTED_ONLY = ("system", "dev_tools", "harness_program")
WRITABLE_PLACES = {
    "project": "project", "worktree_git": "worktree_git", "harness_state": "harness", "harness_state_mac": "harness",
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


def _path_key(path: Path) -> Path:
    return Path(str(path).casefold()) if platform.IS_MACOS or platform.IS_WINDOWS else path


def _grant_refusal(path: Path, home: Path, *, harness: str | None = None) -> tuple[str, Path] | None:
    from aqt_trail.config import load_config

    path = _path_key(path)
    if _path_key(home).is_relative_to(path):
        return "home_folder", home
    contained = None
    for reason, names in (*PRIVATE_HOME.items(), *(MACOS_PRIVATE_HOME.items() if platform.IS_MACOS else ())):
        for name in names:
            if name == harness:
                continue
            item = home / name
            for target in (item, item.resolve()):
                target = _path_key(target)
                if path.is_relative_to(target):
                    return reason, item
                if contained is None and target.is_relative_to(path):
                    contained = item
    if contained is not None or path == Path("/tmp"):
        return "contains_secrets", contained or path
    trail = load_config()
    protected = [*(Path(p) for p in (*SYSTEM_FOLDERS, *SYSTEM_LINKS, "/dev", "/proc", "/sys", "/run")),
                 state_dir(), platform.config_dir(), trail.state.absolute()]
    # A Windows pipe is outside the filesystem. Resolving it can open an instance on the live writer.
    if not platform.is_pipe(trail.socket_path):
        protected.append(trail.socket_path.absolute())
    if platform.IS_MACOS:
        if path == Path("/private/tmp"):
            return "contains_secrets", path
        protected += [Path(name) for name in ("/System", "/Library/Keychains", "/private/etc", "/private/var/run")]
    sink, _, location = os.environ.get("AQT_SINK", "").partition(":")
    if location and sink in ("file", "unix") and not platform.is_pipe(location):
        protected.append(Path(location).expanduser().absolute())
    for name in ("AQT_QUARANTINE_STATE", "AQT_QUARANTINE_CONFIG", "AQT_SIGNERS"):
        if location := os.environ.get(name):
            protected.append(Path(location).expanduser().absolute())
    for item in protected:
        if _overlaps(path, _path_key(item)) or _overlaps(path, _path_key(item.resolve())):
            return "contains_secrets", item
    return None


def safe_grant(path: Path, home: Path, *, harness: str | None = None, connecting: bool = False) -> None:
    real = path.resolve()
    refused = _grant_refusal(real, home, harness=harness)
    if refused is None and real != path:
        refused = _grant_refusal(path, home, harness=harness)
    if refused:
        _, item = refused
        label = str(item)
        for base in (home, Path.home()):
            if _path_key(item).is_relative_to(_path_key(base)):
                label = "/".join(("~", *item.parts[len(base.parts):]))
                break
        raise ActivityProblem("activity_project_overlap" if connecting else "activity_grants", 400, path=label)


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
            if refused := _grant_refusal(candidate, home) or _grant_refusal(path, home):
                reason, _ = refused
                raise ActivityProblem(reason, 400)
            try:
                info = path.stat()
            except FileNotFoundError:
                raise ActivityProblem("not_found", 400) from None
            except NotADirectoryError:
                raise ActivityProblem("not_a_folder", 400) from None
            if not stat.S_ISDIR(info.st_mode):
                raise ActivityProblem("not_a_folder", 400)
            if path.is_relative_to(project):
                raise ActivityProblem("inside_project", 400)
    except (OSError, ValueError, RuntimeError):
        raise ActivityProblem("activity_grant_input", 400) from None

    file = _grants_file()
    platform.ensure_private_dir(file.parent)
    fd = platform.open_nofollow(file.with_suffix(".lock"), os.O_RDWR | os.O_CREAT)
    try:
        platform.lock(fd)
        all_grants = _load()
        current = all_grants.get(str(project), [])
        grants = [row for row in current if row["path"] not in (str(candidate), str(path))]
        if remove:
            if len(grants) == len(current):
                raise ActivityProblem("not_allowed", 404)
            result = {"ok": True, "grants": grants}
        else:
            if len(grants) != len(current):
                raise ActivityProblem("already_allowed", 400)
            grant = {"path": str(path), "mode": mode}
            grants.append(grant)
            result = {"ok": True, "grant": grant, "grants": grants}
        all_grants[str(project)] = grants
        replace_text(file, json.dumps(all_grants, indent=2) + "\n")
    finally:
        os.close(fd)
    return result


@dataclass(frozen=True)
class Mount:
    source: Path | str | None
    target: Path
    mode: str
    code: str
    option: str
    by_user: bool = False
    name: str | None = None
    repo: str | None = None


class Mounts:
    def __init__(self):
        self.entries: dict[Path, Mount] = {}
        self.notes: list[str | dict] = []
        self.masked: dict[Path, tuple[Path, int | None]] = {}     # box path -> host path, inode at the start
        self.dropped: set[Path] = set()                           # masks the kernel removed during the session

    def add(self, source: Path | str | None, target: Path | str, mode: str, code: str, *, option=None,
            name: str | None = None, repo: str | None = None) -> None:
        dest = Path(target)
        self.entries[dest] = Mount(source, dest, mode, code,
                                   option or ("--bind" if mode.startswith("write") else "--ro-bind"),
                                   code == "allowed_folder", name=name, repo=repo)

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
        rows = []
        for mount in self.entries.values():
            if mount.code == "socket_masked":
                continue
            row = dict(mode=mount.mode, code=mount.code, path=str(mount.target), by_user=mount.by_user)
            if mount.name:
                row["name"] = mount.name
            if mount.repo:
                row["repo"] = mount.repo
            rows.append(row)
        return rows + [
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

    def mask_sockets(self, listening: dict[int, set[str]] | None = None) -> None:
        # Symlinks are resolved by the box itself. Scan their targets only in
        # mounts that expose the target, and skip files masked by another bind.
        # A mask holds only until the outside program replaces its socket file;
        # the inode recorded here lets late_sockets() tell a replaced one apart.
        # Only a socket with a listener can be reached. The system and program
        # folders can hold millions of files, so there the host's socket list
        # (listening, from ss) names what to mask; without it they are walked too.
        sockets = {}
        for mount in self.entries.values():
            if not isinstance(mount.source, Path):
                continue
            if mount.source.is_dir():
                if listening is not None and mount.code in LISTED_ONLY:
                    continue
                try:
                    for path in _socket_paths(mount.source, self.covered(mount.target)):
                        sockets[mount.target / path] = mount.source / path
                except OSError:
                    raise ActivityProblem("activity_socket_scan") from None
            elif mount.source.is_socket():
                sockets[mount.target] = mount.source
        for host in _listed(listening or {}):
            if (target := self.exposed(host)) is not None:
                sockets[target] = host
        for target in sorted(sockets):
            self.add(Path("/dev/null"), target, "read", "socket_masked")
            self.masked[target] = (sockets[target], _inode(sockets[target]))
            self.notes.append({"code": "socket_masked", "args": {"path": str(target)}})

    def exposed(self, host: Path) -> Path | None:
        """Where the box sees a host path through a bind that no later mount covers."""
        for mount in self.entries.values():
            if (mount.code == "socket_masked" or mount.option not in ("--bind", "--ro-bind")
                    or not isinstance(mount.source, Path) or not host.is_relative_to(mount.source)):
                continue
            target = mount.target / host.relative_to(mount.source)
            if max((m for m in self.entries.values() if target.is_relative_to(m.target)),
                   key=lambda m: len(m.target.parts)) is mount:
                return target
        return None

    def late_sockets(self, listening: dict[int, set[str]], files: dict, box_root: Path | None = None) -> set[Path]:
        """Box paths of host sockets the box can reach now: replaced masks, sockets in the writable
        folders (however the outside program named them), and absolute names under any bind."""
        found = set()
        for target, (host, inode) in self.masked.items():
            # Replacing the socket file drops the mask. File systems can hand the new file the old inode
            # number, so look at the path inside the box while it runs; afterwards compare the inode.
            try:
                seen = os.lstat(box_root / target.relative_to("/")).st_mode if box_root else None
            except OSError:
                seen = None
            if seen is not None and not stat.S_ISCHR(seen):
                self.dropped.add(target)
            now = _inode(host)
            if now in listening and (target in self.dropped or seen is None and now != inode):
                found.add(target)
        found.update(Path(label) / rel for (label, rel), item in files.items()
                     if stat.S_ISSOCK(item.mode) and item.inode in listening)
        found.update(target for host in _listed(listening) if (target := self.exposed(host)) is not None)
        return found


def _listed(listening: dict[int, set[str]]):
    """Host paths of listed sockets with an absolute name whose file is still that socket."""
    for inode, names in listening.items():
        for name in names:
            if name.startswith("/") and not name.startswith("/proc/"):
                path = Path(name)
                host = Path(os.path.realpath(path.parent)) / path.name
                if _inode(host) == inode:
                    yield host


def _inode(path: Path) -> int | None:
    try:
        info = path.lstat()
    except OSError:
        return None
    return info.st_ino if stat.S_ISSOCK(info.st_mode) else None


def host_sockets(ss: str) -> dict[int, set[str]] | None:
    """The host's AF_UNIX sockets bound to a path, by the inode of their file. The box has its own
    network namespace, so its sockets are not in this list. None: the check could not run."""
    try:
        result = subprocess.run([ss, "-Hxae"], env={"PATH": os.defpath, "LC_ALL": "C"}, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0:
        return None
    found: dict[int, set[str]] = {}
    for line in result.stdout.decode("utf-8", "surrogateescape").splitlines():
        if match := SS_LINE.match(line):
            found.setdefault(int(match[2]), set()).add(match[1])
    return found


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
