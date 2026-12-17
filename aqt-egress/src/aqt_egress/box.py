"""The box: bubblewrap with its own network namespace, whose only way out is the proxy.

``bwrap`` gets new user, network, PID and IPC namespaces, ``--disable-userns`` (no nested user
namespaces, so no ``unshare`` inside), ``--die-with-parent``, ``--info-fd`` (the launcher learns
the box's first process) and a start gate (the command starts only after the launcher has set
up the box's network and opened the listeners in it, see ``netns``).

Files stay as they are: ``/`` is bound read-write, so the user's home and the agents'
configuration work unchanged. Exceptions:

- fresh ``/proc``, a minimal ``/dev``, an empty ``/run`` (it holds the host's service sockets:
  the system and session D-Bus, systemd, systemd-resolved, docker, libvirt, the user's runtime
  folder), with the AQT runtime folder (the trail writer's socket) put back read-only;
- ``/etc/resolv.conf`` names the box resolver; the system CA bundle includes the session CA;
- ``/run/aqt-egress``: the CA certificate and the combined bundle (read-only);
- hidden (empty): the egress state (CA key, body store, fingerprint key), the quarantine state,
  the X11 and tmux socket folders in ``/tmp``;
- read-only: the AQT configuration and state folders (the spool folder stays writable, so
  records of agent hooks still reach the trail when its writer is down);
- with ``private_tmp``: a fresh, empty ``/tmp`` (the project, the home folder and the AQT folders are
  put back where they live under ``/tmp``), which also closes the Unix sockets of other programs there.

The empty ``/run`` has side effects: keyrings reached over the session D-Bus (``gh``, git's libsecret
credential helper, secret-service clients) and aqt-sensei's bridge sockets are not available in the box.

On macOS the box is a Seatbelt profile (``sandbox-exec``, see ``seatbelt_profile()``) instead. The proxy
listens on a free port of the host's loopback, and the box may connect only to that port: no other TCP or
UDP, no name lookups (the system resolver's socket is closed; the proxy resolves the names it is asked
for). The same folders are hidden or read-only (as refusals, not empty folders), the system's service
sockets are closed instead of ``/run`` (``/private/var/run``, launchd's per-user sockets in ``/private/tmp``,
tmux, Docker, the user's socket folder except the trail writer's), and the box cannot signal or inspect
the proxy. What Seatbelt cannot do is listed in ``MACOS_LIMITS`` and in ``docs/box.md``.
"""

from __future__ import annotations

import ctypes
import errno
import hashlib
import json
import os
import platform
import signal
import socket
import subprocess
import sys
import tempfile
import tomllib
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

from aqt_evidence import platform as aqt_platform
from aqt_evidence import seatbelt, spool_file, state_dir

from .netns import PROXY_PORT, system_tool
from .settings import config_home, egress_state

BOX_DIR = "/run/aqt-egress"
SYSTEM_BUNDLES = ("/etc/ssl/certs/ca-certificates.crt", "/etc/pki/tls/certs/ca-bundle.crt", "/etc/ssl/cert.pem")
CA_VARIABLES = ("SSL_CERT_FILE", "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE", "GIT_SSL_CAINFO", "PIP_CERT")
# The start gate, the box's first command: it starts the real command only on the exact token from the
# launcher. The end of the pipe (a launcher killed before release) is not a start: the gate exits.
GATE = ('IFS= read -r go < "/proc/self/fd/$1" && [ "$go" = "$2" ] || exit 125; '
        '[ "$1" -le 9 ] && eval "exec $1<&-"; shift 2; exec "$@"')        # the pipe is not left to the command


MACOS_LIMITS = ("macOS (Seatbelt) box, unlike Linux: a direct connection is refused instead of recorded; the box "
                "reaches no server on loopback (not even its own) except configured local endpoints through the "
                "proxy; programs that check certificates only through the macOS keychain (Go, Swift) do not trust "
                "the session CA; a process outside the box can reach the proxy's port (its requests are recorded "
                "without a process chain); a launcher killed with SIGKILL leaves the command running, without "
                "network; no --private-tmp")


class BoxUnavailable(RuntimeError):
    pass


class _SeccompArg(ctypes.Structure):
    _fields_ = [("arg", ctypes.c_uint), ("op", ctypes.c_int), ("a", ctypes.c_uint64), ("b", ctypes.c_uint64)]


@contextmanager
def linux_seccomp(*, restrict_sockets: bool = False) -> Iterator[int]:
    """Export the Linux box's seccomp program for bwrap to install."""
    import termios

    try:
        lib = ctypes.CDLL("libseccomp.so.2")
        lib.seccomp_init.argtypes = [ctypes.c_uint32]
        lib.seccomp_init.restype = ctypes.c_void_p
        lib.seccomp_release.argtypes = [ctypes.c_void_p]
        lib.seccomp_release.restype = None
        lib.seccomp_arch_native.argtypes = []
        lib.seccomp_arch_native.restype = ctypes.c_uint32
        lib.seccomp_syscall_resolve_name.argtypes = [ctypes.c_char_p]
        lib.seccomp_rule_add_array.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int,
                                             ctypes.c_uint, ctypes.POINTER(_SeccompArg)]
        lib.seccomp_export_bpf.argtypes = [ctypes.c_void_p, ctypes.c_int]
    except (OSError, AttributeError) as error:
        raise BoxUnavailable("the Linux box needs libseccomp.so.2") from error

    # libseccomp enables only the native ABI and rejects the others,
    # including i386/x32 on x86_64 and AArch32 on aarch64.
    ctx = lib.seccomp_init(0x7fff0000)    # SCMP_ACT_ALLOW
    if not ctx:
        raise BoxUnavailable("could not initialize the Linux seccomp filter")
    try:
        ioctl = lib.seccomp_syscall_resolve_name(b"ioctl")
        if ioctl < 0:
            raise BoxUnavailable("libseccomp does not know the native ioctl syscall")
        # Kernels before 5.4 also accepted the untagged x32 ioctl number.
        ioctl_numbers = (ioctl, 514) if lib.seccomp_arch_native() == 0xc000003e else (ioctl,)  # SCMP_ARCH_X86_64
        # ioctl's request is an unsigned int, so match its low 32 bits (SCMP_CMP_MASKED_EQ).
        rules = [(number, _SeccompArg(1, 7, 0xffffffff, request), errno.EPERM)
                 for number in ioctl_numbers for request in (termios.TIOCSTI, termios.TIOCLINUX)]
        # io_uring operations do not pass through the individual open or socket syscalls.
        for name in (b"io_uring_setup", b"io_uring_enter", b"io_uring_register"):
            number = lib.seccomp_syscall_resolve_name(name)
            if number < 0:
                raise BoxUnavailable("libseccomp does not know the native io_uring syscalls")
            rules.append((number, None, errno.ENOSYS))
        if restrict_sockets:
            # The network namespace does not isolate AF_VSOCK.
            if (number := lib.seccomp_syscall_resolve_name(b"socket")) >= 0:
                rules.append((number, _SeccompArg(0, 4, getattr(socket, "AF_VSOCK", 40), 0), errno.EPERM))
        for number, arg, error in rules:
            if lib.seccomp_rule_add_array(ctx, 0x00050000 | error, number, int(arg is not None),  # SCMP_ACT_ERRNO
                                          ctypes.byref(arg) if arg is not None else None) != 0:
                raise BoxUnavailable("could not add a rule to the Linux seccomp filter")
        with tempfile.TemporaryFile() as filter_file:
            fd = filter_file.fileno()
            if lib.seccomp_export_bpf(ctx, fd) != 0:
                raise BoxUnavailable("could not export the Linux seccomp filter")
            filter_file.seek(0)
            yield fd
    finally:
        lib.seccomp_release(ctx)


def bwrap_path() -> str | None:
    """bwrap from a root-owned system folder only (``netns.system_tool``), never from PATH."""
    return system_tool("bwrap")


def tool_facts() -> dict:
    """Path and SHA-256 of the programs that build the box, for the session record."""
    facts = {}
    names = ("sandbox-exec",) if aqt_platform.IS_MACOS else ("bwrap", "nft", "ip")
    for name in names:
        path = seatbelt.SANDBOX_EXEC if name == "sandbox-exec" else system_tool(name)
        if path:
            facts[name] = {"path": path, "sha256": "sha256:" + hashlib.sha256(Path(path).read_bytes()).hexdigest()}
    return facts


def installation() -> list[str]:
    """The folders aqt-egress runs from (its interpreter, packages and sources), read-only in the box:
    otherwise the box could change the code of the next session's launcher or helper."""
    import aqt_egress
    import aqt_evidence
    import mitmproxy
    folders = {Path(sys.prefix).resolve(), Path(sys.base_prefix).resolve()}
    folders |= {Path(module.__file__).resolve().parent for module in (aqt_egress, aqt_evidence, mitmproxy)}
    ordered = sorted(folders, key=lambda path: len(path.parts))
    kept = [path for index, path in enumerate(ordered) if not any(path.is_relative_to(other) for other in ordered[:index])]
    return [str(path) for path in kept if path != Path("/")]


def unsupported() -> str | None:
    """None on Linux and on macOS with Seatbelt, else why the box cannot run on this system."""
    if aqt_platform.IS_LINUX:
        return None
    if aqt_platform.IS_MACOS:
        reason = seatbelt.unavailable()
        return aqt_platform.not_available("the egress box", reason) if reason else None
    return aqt_platform.not_available("the egress box", "it needs Linux network namespaces (bubblewrap), and the "
                                      "system has no equivalent that works without administrator rights")


def available() -> tuple[bool, str]:
    """Can a box start here? (Linux, bubblewrap present, user and network namespaces allowed)."""
    if unsupported():
        return False, unsupported()
    if aqt_platform.IS_MACOS:
        return True, "Seatbelt (sandbox-exec) works; " + MACOS_LIMITS
    bwrap = bwrap_path()
    if not bwrap:
        return False, "bubblewrap (bwrap) is not installed"
    try:
        with linux_seccomp() as seccomp:
            done = subprocess.run([bwrap, "--ro-bind", "/", "/", "--unshare-user", "--unshare-net", "--unshare-pid",
                                   "--disable-userns", "--die-with-parent", "--seccomp", str(seccomp), "--", "true"],
                                  pass_fds=(seccomp,), capture_output=True, text=True, timeout=20)
    except BoxUnavailable as error:
        return False, str(error)
    except (OSError, subprocess.TimeoutExpired) as error:
        return False, f"bwrap could not run: {error}"
    if done.returncode != 0:
        return False, f"bwrap cannot create the box here: {done.stderr.strip() or done.returncode}"
    return True, "bubblewrap with user and network namespaces works"


def box_version() -> str | None:
    """The sandbox's version for the session record: bwrap's, or the macOS release for Seatbelt."""
    if aqt_platform.IS_MACOS:
        return f"sandbox-exec, macOS {platform.mac_ver()[0]}"
    return bwrap_version()


def bwrap_version() -> str | None:
    bwrap = bwrap_path()
    try:
        return subprocess.run([bwrap, "--version"], capture_output=True, text=True, timeout=10).stdout.strip() \
            if bwrap else None
    except (OSError, subprocess.TimeoutExpired):
        return None


def system_bundle() -> Path | None:
    return next((Path(path) for path in SYSTEM_BUNDLES if Path(path).is_file()), None)


def write_public(folder: Path, ca_cert: bytes) -> dict[str, Path]:
    """The files the box sees in ``/run/aqt-egress``: CA certificate, combined bundle, resolv.conf."""
    folder.mkdir(parents=True, exist_ok=True)
    files = {"ca": folder / "ca.pem", "bundle": folder / "bundle.pem", "resolv": folder / "resolv.conf"}
    files["ca"].write_bytes(ca_cert)
    system = system_bundle()
    files["bundle"].write_bytes((system.read_bytes().rstrip(b"\n") + b"\n" if system else b"") + ca_cert)
    files["resolv"].write_text("# aqt-egress: every name is answered by the box resolver\n"
                               "nameserver 127.0.0.1\noptions edns0 trust-ad\n")
    for path in files.values():
        os.chmod(path, 0o644)
    return files


def box_environment(base: dict, session: str, *, port: int = PROXY_PORT, public: dict[str, Path] | None = None) -> dict:
    """The boxed command's environment. ``public`` (macOS): the CA files where they are, since Seatbelt cannot
    show them at ``/run/aqt-egress``."""
    proxy = f"http://127.0.0.1:{port}"
    env = dict(base)
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
        env[name] = env[name.lower()] = proxy
    if public is None:
        # the box's own loopback is not outbound: local servers inside the box stay reachable directly
        env["NO_PROXY"] = env["no_proxy"] = "localhost,127.0.0.1,::1"
    else:
        # macOS: loopback is the host's, closed to the box; local endpoints are reached through the proxy
        for name in ("NO_PROXY", "no_proxy"):
            env.pop(name, None)
    bundle, ca = (str(public["bundle"]), str(public["ca"])) if public else (f"{BOX_DIR}/bundle.pem", f"{BOX_DIR}/ca.pem")
    for name in CA_VARIABLES:
        env[name] = bundle
    env["NODE_EXTRA_CA_CERTS"] = ca
    env["NODE_USE_ENV_PROXY"] = "1"
    env["AQT_EGRESS_SESSION"] = session
    env["AQT_AGENT_SESSION"] = session        # AQT human checks see an agent; hook records name this session
    for name in [key for key in env if key.startswith("AQT_EGRESS_TEST")]:
        del env[name]
    return env


def _quarantine_state() -> Path:
    if os.environ.get("AQT_QUARANTINE_STATE"):
        return Path(os.environ["AQT_QUARANTINE_STATE"]).expanduser()
    config = Path(os.environ.get("AQT_QUARANTINE_CONFIG") or config_home() / "quarantine.toml").expanduser()
    try:
        with open(config, "rb") as handle:
            value = tomllib.load(handle).get("paths", {}).get("state_dir")
        if value:
            return Path(value).expanduser()
    except (OSError, tomllib.TOMLDecodeError):
        pass
    return state_dir() / "quarantine"


def _legacy_tiocsti() -> bool:
    try:
        return Path("/proc/sys/dev/tty/legacy_tiocsti").read_text().strip() != "0"
    except OSError:
        return True      # older kernels do not expose the switch


def _under_tmp(path: Path) -> bool:
    return path.resolve().is_relative_to("/tmp") and path.resolve() != Path("/tmp")


def shared_tmp_sockets() -> tuple[Path, ...]:
    """Socket folders in the shared ``/tmp`` that the Linux box covers with an empty folder: the X server, tmux and
    Codex's background server, whose socket runs commands outside any box. Codex's folder is made (0700) when it
    is missing, so it is covered even when Codex starts its server later."""
    uid = os.getuid()
    codex = Path(f"/tmp/codex-daemon-{uid}")
    try:
        codex.mkdir(mode=0o700, exist_ok=True)
    except OSError:
        pass
    return Path("/tmp/.X11-unix"), Path(f"/tmp/tmux-{uid}"), codex


def bwrap_argv(command: list[str], *, project: Path, public: dict[str, Path], info_fd: int, seccomp_fd: int,
               block_fd: int, token: str = "go", private_tmp: bool = False) -> tuple[list[str], dict]:
    """The bwrap command line and the facts about it (for the session record)."""
    if unsupported():
        raise BoxUnavailable(unsupported())
    bwrap = bwrap_path()
    if not bwrap:
        raise BoxUnavailable("bubblewrap (bwrap) is not installed in a system folder (/usr/bin, /bin)")
    argv = [bwrap, "--die-with-parent", "--unshare-user", "--unshare-net", "--unshare-pid", "--unshare-ipc",
            "--disable-userns", "--bind", "/", "/", "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/run"]
    hidden, read_only = [], []
    if Path("/sys/fs/cgroup").is_dir():          # the user's cgroups hold the proxy too: no freezing or killing it
        argv += ["--ro-bind", "/sys/fs/cgroup", "/sys/fs/cgroup"]
        read_only.append("/sys/fs/cgroup")
    if private_tmp:
        argv += ["--tmpfs", "/tmp"]
        for folder in (project, Path.home(), config_home().parent, state_dir().parent):
            if folder.is_dir() and _under_tmp(folder):
                argv += ["--bind", str(folder.resolve()), str(folder.resolve())]
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    if runtime and (Path(runtime) / "aqt").is_dir():
        argv += ["--ro-bind", str(Path(runtime) / "aqt"), str(Path(runtime) / "aqt")]
        read_only.append(str(Path(runtime) / "aqt"))
    resolv = Path(os.path.realpath("/etc/resolv.conf"))
    argv += ["--ro-bind", str(public["resolv"]), str(resolv)]
    bundle = system_bundle()
    if bundle:
        argv += ["--ro-bind", str(public["bundle"]), os.path.realpath(bundle)]
    argv += ["--ro-bind", str(public["ca"].parent), BOX_DIR]
    for folder in (config_home(), state_dir()):
        if folder.is_dir():
            argv += ["--ro-bind", str(folder), str(folder)]
            read_only.append(str(folder))
    for folder in installation():
        argv += ["--ro-bind", folder, folder]
        read_only.append(folder)
    spool = spool_file().parent
    if spool.is_relative_to(state_dir()) and state_dir().is_dir():
        spool.mkdir(parents=True, exist_ok=True)
        os.chmod(spool, 0o700)
        argv += ["--bind", str(spool), str(spool)]
    sockets = () if private_tmp else shared_tmp_sockets()
    for folder in (egress_state(), _quarantine_state(), *sockets):
        if folder.is_dir():
            argv += ["--tmpfs", str(folder)]
            hidden.append(str(folder))
    new_session = _legacy_tiocsti()
    if new_session:
        argv.append("--new-session")
    argv += ["--chdir", str(project), "--info-fd", str(info_fd), "--seccomp", str(seccomp_fd),
             "--", "/bin/sh", "-c", GATE, "aqt-egress-gate", str(block_fd), token, *command]
    facts = {"bwrap": bwrap_version(), "tools": tool_facts(), "kernel": platform.release(), "hidden": hidden,
             "read_only": read_only,
             "run": "empty tmpfs", "tmp": "private" if private_tmp else "shared", "new_session": new_session}
    return argv, facts


# -- macOS: Seatbelt ------------------------------------------------------------------------------

def closed_sockets() -> tuple[list[str], list[str]]:
    """(folders, regexes) of Unix sockets the macOS box may not connect to: the system's services, launchd's
    per-user sockets (ssh-agent, the X server), tmux, Codex's background server, Docker and the user's socket
    folder. The trail writer's
    folder there stays open (see ``open_sockets``)."""
    uid = os.getuid()
    folders = ["/private/var/run", f"/private/tmp/tmux-{uid}", f"/private/tmp/codex-daemon-{uid}",
               str(Path.home() / ".docker")]
    if os.environ.get("TMUX_TMPDIR"):
        folders.append(os.environ["TMUX_TMPDIR"])
    runtime = aqt_platform.runtime_base()
    if runtime:
        folders.append(str(runtime))
    return [seatbelt.real(folder) for folder in folders], [r"^/private/tmp/com\.apple\.launchd\."]


def open_sockets() -> list[str]:
    runtime = aqt_platform.runtime_base()
    return [seatbelt.real(runtime / "aqt")] if runtime else []


@dataclass(frozen=True)
class SeatbeltAccess:
    """Explicit grants for an Activity session. The standalone recorder keeps its broader profile."""

    readable: list[Path]
    writable: list[Path]
    read_only: list[Path]
    hidden: list[Path]
    temp: Path
    hook_socket: Path
    services: tuple[str, ...] = ()
    terminal: Path | None = None
    codex_home: Path | None = None


_DESKTOP_TOOLS = ("/usr/bin/open", "/usr/bin/osascript", "/bin/launchctl", "/usr/bin/security")
# Codex must save new folder trust in config.toml. Activity pins changes to that file.
MACOS_CODEX_READ_ONLY = ("hooks.json", "rules", "skills", "plugins", "AGENTS.md")


def _seatbelt_grants(access: SeatbeltAccess, port: int) -> list[str]:
    real = seatbelt.real
    readable = [real(path) for path in [*access.readable, *access.writable]]
    writable = [real(path) for path in access.writable]
    read_only = [real(path) for path in access.read_only]
    read_only += [os.path.join(real(path.parent), path.name) for path in access.read_only if path.is_symlink()]
    codex_home = real(access.codex_home) if access.codex_home is not None else None
    if codex_home:
        # Protect these names even when the file or directory has yet to be created.
        read_only += [os.path.join(codex_home, name) for name in MACOS_CODEX_READ_ONLY]
    hidden = [real(path) for path in access.hidden]
    temp, hook = real(access.temp), real(access.hook_socket)
    links = [os.path.join(real(path.parent), path.name)
             for path in [*access.readable, *access.writable] if path.is_symlink()]
    devices = ["/dev/null", "/dev/zero", "/dev/random", "/dev/urandom", "/dev/tty"]
    if access.terminal:
        devices.append(str(access.terminal))
    lines = seatbelt.base_rules(access.services, minimal=True)
    lines += seatbelt.rule("allow", "file-read* file-map-executable", "subpath", readable)
    lines += seatbelt.rule("allow", "file-read*", "literal", ["/", *links])
    lines += seatbelt.rule("allow", "file-read-metadata", "literal",
                           ["/dev", *(parent for path in [*readable, *links, hook] for parent in seatbelt.ancestors(path))])
    lines += seatbelt.rule("allow", "file-read* file-write* file-ioctl", "literal", devices)
    lines += ['(allow file-read* (subpath "/dev/fd"))']
    lines += seatbelt.rule("allow", "file-write*", "subpath", writable)
    lines += seatbelt.rule("deny", "file-write*", "subpath", read_only)
    if codex_home:
        lines += [f'(deny file-write* (require-all (subpath {seatbelt.quote(codex_home)})'
                  ' (regex #"/[^/]*[.]config[.]toml$")))']
    lines += seatbelt.rule("deny", "file-read* file-write* file-map-executable", "subpath", hidden)
    lines += seatbelt.move_guard([*read_only, *hidden, *writable])
    lines += seatbelt.rule("deny", "process-exec", "literal", _DESKTOP_TOOLS)
    # Seatbelt's localhost includes the host's network addresses. Limit the grant to the recorder's IPv4 family.
    lines += [f'(allow network-outbound (require-all (remote tcp "localhost:{int(port)}") (socket-domain AF_INET)))',
              "(allow system-socket (socket-domain AF_UNIX))",
              f"(allow network-bind (local unix-socket (subpath {seatbelt.quote(temp)})))",
              f"(allow network-outbound (remote unix-socket (subpath {seatbelt.quote(temp)})))",
              f"(allow network-outbound (remote unix-socket (path-literal {seatbelt.quote(hook)})))"]
    daemon = seatbelt.quote(f"/private/tmp/codex-daemon-{os.getuid()}")
    lines += [f"(deny file-read* file-write* (literal {daemon}) (subpath {daemon}))",
              f"(deny network-outbound (remote unix-socket (subpath {daemon})))"]
    return lines


def seatbelt_profile(*, port: int, hidden: list[str], read_only: list[str], writable: list[str],
                     readable: list[str], closed: tuple[list[str], list[str]], opened: list[str],
                     access: SeatbeltAccess | None = None) -> str:
    """The macOS box: files as they are, except ``hidden`` (no access), ``read_only`` (with ``writable`` and
    ``readable`` put back inside); TCP only to the proxy on ``localhost:port``; Unix sockets except ``closed``
    (``opened`` put back)."""
    if access is not None:
        return "\n".join(_seatbelt_grants(access, port)) + "\n"
    real = seatbelt.real
    hidden, read_only = [real(path) for path in hidden], [real(path) for path in read_only]
    lines = seatbelt.base_rules(seatbelt.MACH_SERVICES + seatbelt.KEYCHAIN_SERVICES)
    lines += ["(allow file-read* file-write* file-ioctl)"]
    lines += seatbelt.rule("deny", "file-write*", "subpath", read_only)
    lines += seatbelt.rule("deny", "file-read* file-write*", "subpath", hidden)
    lines += seatbelt.rule("allow", "file-read* file-write*", "subpath", [real(path) for path in writable])
    lines += seatbelt.rule("allow", "file-read*", "subpath", [real(path) for path in readable])
    lines += seatbelt.move_guard(hidden + read_only)
    lines += [f'(allow network-outbound (remote ip "localhost:{int(port)}"))',
              "(allow system-socket (socket-domain AF_UNIX))", "(allow network-bind (local unix-socket))",
              "(allow network-outbound (remote unix-socket))"]
    folders, patterns = closed
    lines += [f"(deny network-outbound (remote unix-socket (subpath {seatbelt.quote(path)})))" for path in folders]
    lines += [f'(deny network-outbound (remote unix-socket (regex #"{pattern}")))' for pattern in patterns]
    lines += [f"(allow network-outbound (remote unix-socket (subpath {seatbelt.quote(path)})))" for path in opened]
    return "\n".join(lines) + "\n"


def seatbelt_argv(command: list[str], *, port: int, public: dict[str, Path], profile_path: Path, block_fd: int,
                  token: str = "go", private_tmp: bool = False,
                  access: SeatbeltAccess | None = None) -> tuple[list[str], dict]:
    """The ``sandbox-exec`` command line and the facts about it (for the session record)."""
    if private_tmp:
        raise BoxUnavailable("--private-tmp is not available on macOS: Seatbelt cannot give the box its own /tmp")
    hidden, read_only, writable, readable, closed, opened = [], [], [], [], ([], []), []
    if access is None:
        hidden = [str(folder) for folder in (egress_state(), _quarantine_state())]
        read_only = [str(folder) for folder in (config_home(), state_dir())] + installation()
        spool = spool_file().parent
        writable = [str(spool)] if spool.is_relative_to(state_dir()) else []
        if writable:
            spool.mkdir(parents=True, exist_ok=True)
            os.chmod(spool, 0o700)
        readable = [str(public["ca"].parent)]
        closed, opened = closed_sockets(), open_sockets()
    text = seatbelt_profile(port=port, hidden=hidden, read_only=read_only, writable=writable,
                            readable=readable, closed=closed, opened=opened, access=access)
    seatbelt.write_profile(profile_path, text)
    argv = [seatbelt.SANDBOX_EXEC, "-f", str(profile_path), "/bin/sh", "-c", GATE.replace("/proc/self/fd/", "/dev/fd/"),
            SEATBELT_GATE, str(block_fd), token, *command]
    facts = {"sandbox": "seatbelt", "version": box_version(), "tools": tool_facts(), "kernel": platform.release(),
             "profile_sha256": "sha256:" + hashlib.sha256(text.encode()).hexdigest(), "hidden": hidden,
             "read_only": read_only, "sockets_closed": closed[0] + closed[1], "network": f"localhost:{port} only",
             "tmp": "shared", "new_session": access is None, "limits": MACOS_LIMITS}
    if access is not None:
        facts.update(hidden=list(map(str, access.hidden)), read_only=list(map(str, access.read_only)),
                     tmp=str(access.temp), services=list(access.services), limits="processes share the host process list")
    return argv, facts


SEATBELT_GATE = "aqt-egress-gate"


class BoxProcess:
    """A started box (bwrap, or sandbox-exec on macOS) whose command waits until ``release()``.
    ``port`` and ``profile_path`` are for macOS: the proxy's port on the host's loopback, where the profile is
    written."""

    def __init__(self, command: list[str], *, project: Path, public: dict[str, Path], env: dict,
                 private_tmp: bool = False, port: int | None = None, profile_path: Path | None = None,
                 seatbelt_access: SeatbeltAccess | None = None):
        if aqt_platform.IS_MACOS:
            self._start_seatbelt(command, project=project, public=public, env=env, private_tmp=private_tmp,
                                 port=port, profile_path=profile_path, access=seatbelt_access)
            return
        if reason := unsupported():
            raise BoxUnavailable(reason)
        info_r, info_w = os.pipe()
        block_r, block_w = os.pipe()
        self._token = os.urandom(16).hex()
        try:
            with linux_seccomp() as seccomp:
                argv, self.facts = bwrap_argv(command, project=project, public=public, info_fd=info_w,
                                              seccomp_fd=seccomp, block_fd=block_r, token=self._token,
                                              private_tmp=private_tmp)
                self.process = subprocess.Popen(argv, pass_fds=(info_w, block_r, seccomp), env=env)
        except BaseException:
            for fd in (info_r, info_w, block_r, block_w):
                os.close(fd)
            raise
        os.close(info_w)
        os.close(block_r)
        self._block = block_w
        self.info = self._read_info(info_r)
        self.init_pid: int = self.info["child-pid"]

    def _start_seatbelt(self, command, *, project, public, env, private_tmp, port, profile_path, access) -> None:
        """sandbox-exec execs the start gate, which execs the command: the process started is the box's root."""
        block_r, block_w = os.pipe()
        self._token = os.urandom(16).hex()
        try:
            argv, self.facts = seatbelt_argv(command, port=port, public=public, profile_path=profile_path,
                                             block_fd=block_r, token=self._token, private_tmp=private_tmp, access=access)
            # Standalone commands keep the terminal descriptors for I/O in their own session.
            self.process = subprocess.Popen(argv, pass_fds=(block_r,), env=env, cwd=project,
                                            start_new_session=self.facts["new_session"])
        except BaseException:
            os.close(block_r)
            os.close(block_w)
            raise
        os.close(block_r)
        self._block = block_w
        self.init_pid = self.process.pid
        self.info = {"child-pid": self.init_pid}

    def _read_info(self, fd: int) -> dict:
        data = b""
        try:
            while True:
                chunk = os.read(fd, 4096)
                if not chunk:
                    break
                data += chunk
                try:
                    return json.loads(data)
                except ValueError:
                    continue
        finally:
            os.close(fd)
        self.process.wait()
        raise BoxUnavailable(f"bwrap did not start the box (exit {self.process.returncode})")

    def release(self) -> None:
        """Let the command start."""
        os.write(self._block, self._token.encode() + b"\n")
        os.close(self._block)
        self._block = None

    def kill(self) -> None:
        # The box's first process outlives the outer bwrap until the command starts (its parent-death
        # signal is set only then); the gate would exit on the pipe's end anyway, but kill it by its pid
        # first, then bwrap, and only then close the pipe. (macOS: the first process is the one started.)
        init_pid = getattr(self, "init_pid", None)
        if init_pid and init_pid != self.process.pid:
            try:
                os.kill(init_pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        if self.process.poll() is None:
            self.process.kill()
        self.process.wait()
        if self._block is not None:
            os.close(self._block)
            self._block = None
