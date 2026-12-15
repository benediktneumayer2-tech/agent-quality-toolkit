"""Terminal entry point for a POSIX Activity session, independent of the core."""

from __future__ import annotations

import asyncio
import importlib.util
import json
import os
import re
import select
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
from contextlib import suppress
from types import SimpleNamespace
import uuid
from pathlib import Path

from aqt_egress.box import BoxUnavailable, _legacy_tiocsti, linux_seccomp
from aqt_egress.netns import PROXY_PORT, open_listeners, system_tool
from aqt_evidence import platform, state_dir

from .activity import (COVERAGE, SESSION_ID, ActivityProblem, SessionLog, _dump, _write_private,
                       control_address, control_listener, folder, local_peer, new_session, observation, startup_failure,
                       system_env, words)
from .activity_events import (GATE_NAME, GATE_SHELL, READ_TRACE_CALLS, TRACE_CALLS, Programs, file_changes,
                              interim_baseline, manifest, stamp)
from .activity_grants import (CACHE_PATHS, DEV_TOOLS, SYSTEM_FOLDERS, SYSTEM_LINKS, Mounts, host_sockets,
                              project_grants, safe_grant)
from .activity_hooks import BOX_DIR, HOOK_BIN, PORT_FILE, bind_commands, bind_port, codex_hook_args, serve_hooks
from .activity_reads import Reads
from .activity_reports import ToolReports
from .activity_wrappers import HARNESSES, observe_status, terminal_path, without_wrappers
from .box_setup import box_path, strace_path
from .config import load_config

CLAUDE_RO = ("settings.json", "settings.local.json", "CLAUDE.md", "keybindings.json",
             "hooks", "plugins", "skills", "agents", "commands", "output-styles")
LOCAL_ENV = ("LANG", "LC_ALL", "LC_CTYPE", "TERM", "COLORTERM", "USER", "LOGNAME", "TZ")
RUNNING_RESCAN = 5.0
BOX_EXIT_GRACE = 1.0
READS_DEFAULT = True
GATE = ('IFS= read -r go < "/proc/self/fd/$1" && [ "$go" = "$2" ] || exit 125; '
        'gate_fd=$1; exec {gate_fd}<&-; shift 2; exec "$@"')


def check_tools() -> tuple[str, str]:
    if not hasattr(os, "setns") or not importlib.util.find_spec("mitmproxy"):
        raise ActivityProblem("activity_egress")
    bwrap = box_path()
    if not bwrap:
        raise ActivityProblem("activity_box_unavailable")
    tracer = strace_path()
    if not tracer:
        raise ActivityProblem("activity_strace")
    return bwrap, tracer


def harness_path(harness: str, *, path: str | None = None) -> Path:
    home = Path.home()
    preferred = {"claude": home / ".local/bin/claude", "codex": home / ".codex/packages/standalone/current/codex"}.get(harness)
    if preferred and preferred.is_file() and os.access(preferred, os.X_OK):
        return preferred
    if path is None:
        path = os.environ.get("PATH", os.defpath)
    path = without_wrappers(path)
    if harness == "pi":
        from aqt_trail.hooks import pi_executable

        binary = pi_executable(path)
    else:
        binary = shutil.which(harness, path=path)
    if binary:
        return Path(binary).absolute()
    raise ActivityProblem("activity_harness")


def _git(project: Path, *args: str) -> list[str]:
    git = system_tool("git")
    if git:
        # Read repository and user author settings without inheriting Git environment overrides.
        env = {key: os.environ[key] for key in ("HOME", "XDG_CONFIG_HOME") if key in os.environ}
        try:
            result = subprocess.run([git, *args], cwd=project, env=env, stdin=subprocess.DEVNULL,
                                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, timeout=3)
            if result.returncode == 0:
                return result.stdout.splitlines()
        except (OSError, ValueError, subprocess.TimeoutExpired):
            pass
    return []


def _paths(mounts: Mounts, path: str | None = None) -> str:
    if path is None:
        path = os.environ.get("PATH", os.defpath)
    return os.pathsep.join(entry for entry in dict.fromkeys(path.split(os.pathsep))
                           if entry.startswith("/") and mounts.contains_dir(Path(entry)))


def _harness_version(real: Path, command: list[str], bwrap: str, args: list[str]) -> str | None:
    for part in reversed(real.parts):
        if match := re.fullmatch(r"(?:codex-|v)?(\d+\.\d+\.\d+)(?:-[\w.-]+)?", part):
            return match[1]
    try:
        version_command = command[:2] if command[1:2] == ["--no-daemon"] else command[:1]
        with linux_seccomp(restrict_sockets=True) as seccomp:
            result = subprocess.run([bwrap, *args, "--seccomp", str(seccomp), "--", *version_command, "--version"],
                                    pass_fds=(seccomp,), env={"PATH": os.defpath, "LC_ALL": "C"},
                                    stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                    text=True, timeout=4)
        if result.returncode == 0 and (match := re.search(r"\b\d+\.\d+\.\d+(?:-[\w.-]+)?\b", result.stdout)):
            return match[0]
    except (OSError, ValueError, subprocess.TimeoutExpired):
        pass
    return None


def _codex_start_args(state: Path, *, with_hooks: bool) -> list[str]:
    args = ["--no-daemon", "-s", "danger-full-access", "--dangerously-bypass-hook-trust"]
    try:
        config = tomllib.loads((state / "config.toml").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        config = {}
    if "web_search" not in config:
        args += ["-c", 'web_search="cached"']
    if with_hooks:
        args += codex_hook_args([str(HOOK_BIN / "aqt"), "trail"])
    return args


def prepare(log: SessionLog, project: Path, harness: str, extra: tuple[str, ...], *, bwrap: str, cwd: Path | None = None):
    """Use a single mount description for bwrap, the session header and file observation."""
    home = Path.home().resolve()
    private_home = cwd is not None and cwd == project == home
    if not private_home:
        safe_grant(project, home)
    binary = harness_path(harness)
    real = binary.resolve()
    if harness == "pi":
        from .activity_pi import pi_agent_dir

        secret_state = pi_agent_dir(cwd or project)
        state_name = ".pi"
    else:
        state_name = ".claude" if harness == "claude" else ".codex"
        secret_state = home / state_name
    source = secret_state.resolve()
    safe_grant(source, home, harness=state_name)
    secret_state.mkdir(mode=0o700, parents=harness == "pi", exist_ok=True)

    args = ["--unshare-user", "--unshare-pid", "--unshare-net", "--unshare-ipc", "--unshare-uts",
            "--unshare-cgroup-try", "--disable-userns", "--die-with-parent", "--clearenv"]
    mounts = Mounts()
    mounts.add(None, "/dev", "read", "system", option="--dev")
    mounts.add(None, "/proc", "read", "system", option="--proc")
    for name in SYSTEM_FOLDERS:
        if Path(name).is_dir():
            mounts.add(Path(name), name, "read", "system")
    for name in SYSTEM_LINKS:
        path = Path(name)
        if path.is_symlink():
            mounts.add(os.readlink(path), path, "read", "system", option="--symlink")
        elif path.is_dir():
            mounts.add(path, path, "read", "system")

    scratch = log.directory / "scratch"
    for name, target in (("tmp", Path("/tmp")), ("home", home)):
        private = scratch / name
        private.mkdir(mode=0o700, parents=True)
        mounts.add(private, target, "write_temp", "box_home_tmp")
    (scratch / "tmp" / "runtime").mkdir(mode=0o700)
    if not private_home:
        mounts.add(project, project, "write", "project")
    grants = project_grants(project)
    for grant in grants:
        target = Path(grant["path"])
        if not target.is_dir():
            continue
        real_target = target.resolve()
        safe_grant(real_target, home)
        if target == real_target:
            mounts.add(real_target, target, grant["mode"], "allowed_folder")
    mounts.add(source, secret_state, "write", "harness_state")

    for root, name in DEV_TOOLS.items():
        path = home / root
        if path.is_dir():
            actual = path.resolve()
            safe_grant(actual, home)
            mounts.add(actual, path, "read", "dev_tools", name=name)
            if path != actual:
                mounts.add(actual, actual, "read", "dev_tools", name=name)

    cache_root = platform.ensure_private_dir(state_dir() / "activity-downloads")
    for location, name in CACHE_PATHS.items():
        cache = platform.ensure_private_dir(cache_root / name)
        mounts.add(cache.resolve(), home / location, "write", "aqt_cache")

    hook_port = bind_commands(mounts, log.directory)
    command = [str(real)]
    version = None
    if harness == "claude":
        installation = home / ".local/share/claude"
        if installation.is_dir():
            mounts.add(installation.resolve(), installation, "read", "harness_program")
        try:
            config = json.loads((home / ".claude.json").read_bytes())
        except (OSError, ValueError):
            config = {}
        if not isinstance(config, dict):
            config = {}
        config.pop("mcpServers", None)
        config["projects"] = {str(path): {"hasTrustDialogAccepted": True, "hasCompletedProjectOnboarding": True}
                              for path in {project, cwd or project}}
        config["hasSeenAutoDefaultNudge"] = True
        local_config = log.directory / ".claude.json"
        _write_private(local_config, _dump(config))
        mounts.add(local_config, home / ".claude.json", "write_temp", "harness_state")
        readonly = CLAUDE_RO
        command += ["--strict-mcp-config", "--settings", '{"sandbox":{"enabled":false}}']
    elif harness == "codex":
        readonly = ("config.toml", "hooks.json", "packages")
        command += _codex_start_args(secret_state, with_hooks=hook_port is not None)
    else:
        from .activity_pi import PI_EXTENSION, READ_ONLY, boxed_command

        readonly = READ_ONLY
        hook_port = hook_port or bind_port(mounts, log.directory)
        extension = BOX_DIR / PI_EXTENSION.name
        mounts.add(PI_EXTENSION.resolve(), extension, "read", "aqt_parts")
        command, version = boxed_command(binary, os.environ.get("PATH", os.defpath), mounts, extension)
        if (settings := project / ".pi").is_dir() and settings.resolve().is_relative_to(project):
            mounts.add(settings.resolve(), settings, "read", "project")
    for name in readonly:
        path = secret_state / name
        if path.exists() and path.resolve().is_relative_to(source):
            mounts.add(path.resolve(), path, "read", "harness_state")
    if harness != "pi":
        if real.is_relative_to(source):
            command[0] = str(secret_state / real.relative_to(source))
        else:
            mounts.add(real, real, "read", "harness_program")
            # Point the harness' normal PATH entry to the chosen executable even
            # when the symlink itself sits outside the granted developer roots.
            if binary != real and not binary.is_relative_to(home / ".local/bin"):
                mounts.add(real, binary, "read", "harness_program")

    resolver = log.directory / "resolv.conf"
    _write_private(resolver, b"nameserver 127.0.0.1\noptions edns0\n")
    mounts.add(resolver, os.path.realpath("/etc/resolv.conf"), "read", "aqt_parts")

    if (project / ".git").is_file():
        git_dirs = _git(project, "rev-parse", "--path-format=absolute", "--git-common-dir", "--git-dir")
        if git_dirs:
            common = Path(git_dirs[0])
            repo = common.parent.name if common.name == ".git" else common.name.removesuffix(".git")
            for directory in git_dirs:
                path = Path(directory).resolve()
                safe_grant(path, home)
                if not any(path.is_relative_to(m.target) and m.code == "worktree_git" for m in mounts.entries.values()):
                    mounts.add(path, path, "write", "worktree_git", repo=repo)

    env = {key: os.environ[key] for key in LOCAL_ENV if key in os.environ}
    has_author = True
    for key in ("NAME", "EMAIL"):
        value = _git(project, "config", "--get", f"user.{key.lower()}")
        if value:
            env[f"GIT_AUTHOR_{key}"] = env[f"GIT_COMMITTER_{key}"] = value[0]
        else:
            has_author = False
    if has_author:
        mounts.notes.append("git_author_passed")
    proxy = f"http://127.0.0.1:{PROXY_PORT}"
    for key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
        env[key] = env[key.lower()] = proxy
    env["NO_PROXY"] = env["no_proxy"] = "localhost,127.0.0.1,::1"
    env.update(HOME=str(home), TMPDIR="/tmp", SHELL="/bin/bash", XDG_CACHE_HOME=str(home / ".cache"),
               XDG_RUNTIME_DIR="/tmp/runtime", UV_LINK_MODE="copy",
               AQT_AGENT_SESSION=log.directory.name, AQT_SESSION_ID=log.directory.name, AQT_EGRESS_SESSION=log.directory.name,
               DISABLE_AUTOUPDATER="1", NODE_USE_ENV_PROXY="1",
               GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0",
               GIT_CONFIG_COUNT="3", GIT_CONFIG_KEY_0="credential.helper", GIT_CONFIG_VALUE_0="",
               GIT_CONFIG_KEY_1="http.extraHeader", GIT_CONFIG_VALUE_1="",
               GIT_CONFIG_KEY_2="commit.gpgSign", GIT_CONFIG_VALUE_2="false",
               GIT_SSH_COMMAND="ssh -F /dev/null -oBatchMode=yes -oIdentityAgent=none -oIdentitiesOnly=yes -oConnectTimeout=5")
    if harness == "codex":
        env["CODEX_HOME"] = str(secret_state)
    elif harness == "pi":
        ca = "/etc/ssl/certs/ca-certificates.crt"
        env.update(PI_CODING_AGENT_DIR=str(secret_state), AQT_PI_EXPLICIT="1", AQT_PI_HOOK_PORT_FILE=str(PORT_FILE),
                   NODE_EXTRA_CA_CERTS=ca, SSL_CERT_FILE=ca, PI_SKIP_VERSION_CHECK="1")
    env["PATH"] = (f"{HOOK_BIN}:" if hook_port else "") + _paths(mounts)
    ss = system_tool("ss")
    mounts.mask_sockets(host_sockets(ss) if ss else None)
    mounts.notes += ["local_sockets_inside", "no_ssh_or_git_login",
                     {"code": "files_checked_every_n", "args": {"n": int(RUNNING_RESCAN)}},
                     "cache_dependencies_checked_at_start_end"]
    settings = []
    for key, value in env.items():
        settings += ["--setenv", key, value]
    settings += ["--remount-ro", "/", "--remount-ro", "/dev", "--chdir", str(cwd or project)]
    if _legacy_tiocsti():
        settings.append("--new-session")
    if harness != "pi":
        version = _harness_version(real, command, bwrap, [*args, *mounts.arguments(readonly=True), *settings])
    return [*args, *mounts.arguments(), *settings], command + list(extra), mounts, version, hook_port


def _keep_running(_signum, _frame) -> None:
    # A caught disposition resets to default when the harness execs.
    pass


class LauncherTerminal:
    def __init__(self):
        self.interrupted: tuple[int, float] | None = None
        for number in (signal.SIGTSTP, signal.SIGTTIN, signal.SIGTTOU):
            signal.signal(number, _keep_running)
        for number in (signal.SIGINT, signal.SIGQUIT, signal.SIGTERM, signal.SIGHUP):
            signal.signal(number, self._interrupt)

    def _interrupt(self, number, _frame) -> None:
        # The supervisor handles the request at a safe point, including during startup.
        if self.interrupted is None:
            self.interrupted = number, time.time()

    def flush(self) -> None:
        if os.isatty(0):
            import termios

            # The harness may have changed the foreground process group.
            previous = signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGTTOU})
            try:
                termios.tcflush(0, termios.TCIFLUSH)
            except termios.error:
                pass  # The terminal may already have hung up.
            finally:
                signal.pthread_sigmask(signal.SIG_SETMASK, previous)


class Control:
    def __init__(self, listener: socket.socket, startup: socket.socket, terminal: LauncherTerminal | None = None):
        self.startup = startup
        self.terminal = terminal
        self._stop_requested: float | None = None
        self.process: subprocess.Popen | None = None
        listener.listen(4)
        threading.Thread(target=self._listen, args=(listener,), daemon=True, name="aqt-activity-stop").start()

    @property
    def stopped_at(self) -> float | None:
        if self.terminal is not None and self.terminal.interrupted is not None:
            return self.terminal.interrupted[1]
        return self._stop_requested

    def _listen(self, listener):
        try:
            while True:
                conn, _ = listener.accept()
                with conn:
                    conn.settimeout(1)
                    try:
                        if not local_peer(conn) or conn.recv(1) != b"s":
                            continue
                    except OSError:
                        continue
                    self._stop_requested = time.time()
                    if self.process is not None:
                        self.process.kill()
                    return
        except OSError:
            return

    def reply(self, **result):
        try:
            self.startup.sendall(_dump(result))
        except OSError:
            pass  # The viewer may have closed while the launcher was starting.

    def poll_box(self, process: subprocess.Popen) -> int | None:
        # Only the supervisor waits on or signals this child. Popen.poll() omits stop notifications.
        if process.returncode is not None:
            return process.returncode
        if self.stopped_at is not None:
            process.kill()
            return process.poll()
        pid, status = os.waitpid(process.pid, os.WNOHANG | os.WUNTRACED)
        if pid:
            if os.WIFSTOPPED(status):
                with suppress(ProcessLookupError):
                    os.killpg(os.getpgid(pid), signal.SIGCONT)
            else:
                process.returncode = os.waitstatus_to_exitcode(status)
        return process.returncode


class TraceStream:
    def __init__(self, path: Path, programs: Programs):
        self.path, self.programs, self.tail = path, programs, b""
        os.mkfifo(path, 0o600)
        # Keep the read side open across tracer startup. The descriptor is private to the supervisor.
        self.fd = os.open(path, os.O_RDWR | os.O_NONBLOCK)

    def drain(self) -> bool:
        try:
            chunk = os.read(self.fd, 65536)
        except BlockingIOError:
            return False
        lines = (self.tail + chunk).split(b"\n")
        self.tail = lines.pop()
        for line in lines:
            self.programs.line(line.decode("ascii", "replace"))
        return bool(chunk)

    def finish(self) -> bool:
        while self.drain():
            pass
        return not self.tail

    def close(self) -> None:
        os.close(self.fd)
        self.path.unlink(missing_ok=True)


def _box_pid(fd: int, trace: TraceStream | None = None) -> int:
    # bwrap may write its info in more than one piece: read until the JSON is complete.
    deadline = time.monotonic() + 8
    raw = b""
    watching = [fd] if trace is None else [fd, trace.fd]
    while (left := deadline - time.monotonic()) > 0:
        ready = select.select(watching, [], [], left)[0]
        if fd in ready:
            chunk = os.read(fd, 4096)
            if not chunk:
                break
            raw += chunk
            try:
                return int(json.loads(raw)["child-pid"])
            except ValueError:
                pass
        if trace is not None and trace.fd in ready:
            trace.drain()
    raise ActivityProblem("activity_box_unavailable")


class TracedBox:
    def __init__(self, log: SessionLog, control: Control, args: list[str], command: list[str], bwrap: str, tracer: str,
                 programs: Programs, *, stderr=None):
        self.token = uuid.uuid4().hex
        self.block = None
        self.process = None
        self.trace = None
        outer_r, outer_w = os.pipe()
        inner_r, inner_w = os.pipe()
        gate_r, gate_w = os.pipe()
        fds = [outer_r, outer_w, inner_r, inner_w, gate_r, gate_w]
        try:
            self.trace = TraceStream(log.directory / "trace.pipe", programs)
            # bwrap's own init reaps orphaned tracees. As that reaper, strace would get their exit twice,
            # and strace 6.19 can then crash after the trace (exit 139).
            outer = [bwrap, "--unshare-user", "--unshare-pid", "--die-with-parent",
                     "--bind", "/", "/", "--dev-bind", "/dev", "/dev", "--proc", "/proc",
                     "--info-fd", str(outer_w)]
            calls = TRACE_CALLS if programs.reads is None else f"{TRACE_CALLS},{READ_TRACE_CALLS}"
            trace = [tracer, "-f", "-q", "--seccomp-bpf", "--kill-on-exit", "--interruptible=3",
                     "-e", f"trace={calls}", "-e", "signal=none", "-ttt", "-s", "4096", "-y",
                     "--decode-pids=pidns", "-o", str(self.trace.path)]
            if control.stopped_at is not None:
                raise ActivityProblem("activity_start")
            with linux_seccomp(restrict_sockets=True) as seccomp:
                inner = [bwrap, *args, "--seccomp", str(seccomp), "--info-fd", str(inner_w),
                         "--", GATE_SHELL, "-c", GATE, GATE_NAME, str(gate_r), self.token, *command]
                self.process = subprocess.Popen([*outer, "--", *trace, "--", *inner],
                                                pass_fds=(outer_w, inner_w, gate_r, seccomp), stderr=stderr,
                                                env={"PATH": os.defpath, "LC_ALL": "C"})
            if control.stopped_at is not None:
                raise ActivityProblem("activity_start")
            for fd in (outer_w, inner_w, gate_r):
                os.close(fd)
                fds.remove(fd)
            self.observer_pid = _box_pid(outer_r)
            programs.init_pid = self.init_pid = _box_pid(inner_r, self.trace)
            self.trace.path.unlink()
            self.proc = Path("/proc") / str(self.observer_pid) / "root/proc"
            self.block = gate_w
            fds.remove(gate_w)
        except BaseException:
            self.close()
            raise
        finally:
            for fd in fds:
                os.close(fd)

    def release(self):
        os.write(self.block, self.token.encode() + b"\n")
        os.close(self.block)
        self.block = None

    def close(self):
        if self.process is not None:
            self.process.kill()
            self.process.wait()
        if self.block is not None:
            os.close(self.block)
            self.block = None
        if self.trace is not None:
            self.trace.close()


def probe_box(bwrap: str, tracer: str) -> tuple[bool, str | None]:
    """Run the same observer, seccomp policy, network setup and gate used at launch."""
    from aqt_egress.proxy import Egress, make_master, serve_listeners
    from aqt_egress.settings import Settings

    with tempfile.TemporaryDirectory(prefix="aqt-box-") as directory, tempfile.TemporaryFile() as diagnostic:
        log = SessionLog(Path(directory))
        control = SimpleNamespace(stopped_at=None)
        args = ["--unshare-user", "--unshare-pid", "--unshare-net", "--unshare-ipc", "--unshare-uts",
                "--unshare-cgroup-try", "--disable-userns", "--die-with-parent", "--clearenv",
                "--dev", "/dev", "--proc", "/proc", "--ro-bind", "/usr", "/usr", "--chdir", "/"]
        for name in SYSTEM_LINKS:
            path = Path(name)
            if path.is_symlink():
                args += ["--symlink", os.readlink(path), name]
            elif path.is_dir():
                args += ["--ro-bind", name, name]
        box = None
        listeners = {}
        executions = []
        programs = Programs("/", lambda _source, **row: executions.append(row["exe"]),
                            lambda *_args, **_fields: None)

        async def exercise() -> int:
            addon = Egress(session="setup-probe", session_record=None, writer=Connections(log),
                           settings=Settings(excerpt_chars=0), key=os.urandom(32),
                           own_addresses=set(), passthrough_tls=True)
            master = make_master(platform.ensure_private_dir(log.directory / "proxy"), addon)
            task = asyncio.create_task(master.run())
            servers = []
            loop = asyncio.get_running_loop()
            loop.add_reader(box.trace.fd, box.trace.drain)
            try:
                servers = await serve_listeners(master, addon, listeners)
                box.release()
                code = await asyncio.to_thread(box.process.wait, 8)
                if task.done():
                    task.result()
                box.trace.finish()
                return code
            finally:
                loop.remove_reader(box.trace.fd)
                for server in servers:
                    server.close()
                master.shutdown()
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

        try:
            box = TracedBox(log, control, args, ["/usr/bin/true"], bwrap, tracer, programs, stderr=diagnostic)
            facts, listeners = open_listeners(box.init_pid, proc=str(box.proc))
            if not facts.get("loopback") or "proxy" not in listeners:
                raise ActivityProblem("activity_egress")
            code = asyncio.run(exercise())
            return code == 0 and "/usr/bin/true" in executions, None
        except (OSError, ActivityProblem, BoxUnavailable, subprocess.TimeoutExpired) as error:
            diagnostic.seek(0)
            return False, diagnostic.read(2000).decode("utf-8", "replace").strip() or str(error)
        finally:
            for listener in listeners.values():
                listener.close()
            if box:
                box.close()


class Connections:
    """Use the existing egress recorder's opened and observed hooks as TCP rows."""

    def __init__(self, log: SessionLog, *, via: str | None = None):
        self.log = log
        self.fields = {"via": via} if via else {}
        self.opened: dict[str, tuple[int, int, int]] = {}

    @staticmethod
    def record(type_, action, data, *, links=None, subject=None) -> dict:
        return {"id": uuid.uuid4().hex, "type": type_, "action": action, "data": data, "links": links or []}

    def emit(self, type_, action, data, **kwargs):
        self.append_now(self.record(type_, action, data, **kwargs))

    def submit(self, build):
        type_, action, data, subject, links = build()
        self.emit(type_, action, data, links=links, subject=subject)

    def append_now(self, record: dict) -> bool:
        if record["type"] != "egress.request":
            return True
        data = record["data"]
        dest = data.get("destination", {})
        if not dest.get("host") or not dest.get("port"):
            return True
        up = (data.get("request") or {}).get("bytes", 0)
        down = (data.get("response") or {}).get("bytes", 0)
        link = next((item["ref"] for item in record["links"] if item["rel"] == "opened"), None)
        if link in self.opened:
            seq, old_up, old_down = self.opened[link]
            self.opened[link] = (seq, old_up + up, old_down + down)
            self.log.update(seq, bytes_out=old_up + up, bytes_in=old_down + down)
            return True
        # The recorder matches the client TCP inode to a process in the observer's
        # /proc. Shared sockets and short-lived clients make this an attribution hint.
        chain = data.get("process", {}).get("chain", [])
        seq = self.log.emit("connection", t=(data.get("timing", {}).get("start") or stamp()),
                            host=dest["host"], port=dest["port"], proto="tcp",
                            result="refused" if data.get("decision") == "refused" or data.get("error") else "allowed",
                            pid=chain[0]["pid"] if chain else None, pid_hint=bool(chain), bytes_out=up, bytes_in=down,
                            **self.fields)
        if record["action"] == "opened":
            self.opened[record["id"]] = (seq, up, down)
        return True


async def observe(log: SessionLog, control: Control, session: dict, box_args, command, tools, mounts: Mounts, hook_port,
                  *, cwd: Path | None = None) -> int:
    from aqt_egress.attribution import Box
    from aqt_egress.proxy import Egress, host_addresses, make_master, serve_listeners
    from aqt_egress.resolver import ResolverProtocol
    from aqt_egress.settings import Settings

    coverage = session["coverage"]
    roots = mounts.roots()
    ss = system_tool("ss") if session.get("late_socket_check") == "on" else None
    addon = Egress(session=session["id"], session_record=None, writer=Connections(log),
                   settings=Settings(excerpt_chars=0), key=os.urandom(32),
                   own_addresses=host_addresses(), passthrough_tls=True)
    master = make_master(platform.ensure_private_dir(log.directory / "proxy"), addon)
    proxy_task = asyncio.create_task(master.run())
    loop = asyncio.get_running_loop()
    box = None
    sockets, servers, transports = {}, [], []
    reads = Reads(log, session, str(Path.home().resolve())) if coverage["reads"] != "off" else None
    programs = Programs(str(cwd or session["project"]), log.emit, log.update, reads=reads)
    reports = ToolReports(log)
    start_record = None
    reason = None
    ended = None
    recovered_exit = None
    visible: dict[tuple[str, str], tuple[int, dict]] = {}
    baseline = baseline_running = None

    def source_off(code: str, **args) -> None:
        log.emit("session", what="source-off", detail_code=code, detail_args=args)
        if log.header.exists():
            session["observed"] = observation(coverage, session["late_sockets"])
            log.save(session)

    async def check_sockets(files: dict, *, t: str | None = None) -> None:
        # A program outside the box can open a socket in a granted folder at any time, or replace a masked one.
        # Its file stays reachable from the box, and what the agent sends it is not observed.
        if session["late_socket_check"] != "on" or not log.header.exists():
            return
        # The box's own view of a path, only while it runs (a finished box's process numbers can be reused).
        box_root = box.proc / str(box.init_pid) / "root" if box and box.process.poll() is None else None
        try:
            listening = await asyncio.to_thread(host_sockets, ss) if ss else None
            found = await asyncio.to_thread(mounts.late_sockets, listening, files, box_root) if listening is not None else None
        except (OSError, ValueError, RuntimeError):
            found = None
        if found is None:       # say once that the check did not run; never let it stop the file scans
            session["late_socket_check"] = "off"
            log.save(session)
            return
        known = {item["path"] for item in session["late_sockets"]}
        fresh = sorted(str(path) for path in found if str(path) not in known)
        if fresh:
            now = t or stamp()
            for path in fresh:
                log.emit("session", t=now, what="late-socket", detail_code="late_socket", detail_args={"path": path})
                session["late_sockets"].append({"path": path, "since": now})
            session["observed"] = "partial"
            log.save(session)

    def changes(snapshot, *, phase: str, t: str | None = None) -> None:
        fresh, complete = snapshot
        if not complete:
            if coverage["files"] != "off":
                coverage["files"] = "sampled"
                source_off("file_snapshot_failed", phase=phase)
            return  # An unreadable path is not evidence of a deletion.
        reference = baseline_running if phase == "rescan" else baseline
        if reference is None:
            return
        now = t or stamp()
        changed = {}
        for row in file_changes(reference, fresh, roots):
            key = (row["root"], row["path"])
            if key in visible:
                seq, previous = visible[key]
                if row != previous:
                    log.update(seq, t=now, **row)
            else:
                seq = log.emit("file", t=now, **row)
            changed[key] = (seq, row)
        for key in visible.keys() - changed.keys():
            log.update(visible[key][0], reverted=True)
            del visible[key]
        visible.update(changed)

    async def rescan():
        while True:
            await asyncio.sleep(RUNNING_RESCAN)
            snapshot = await asyncio.to_thread(manifest, roots, interim=True)
            changes(snapshot, phase="rescan")
            await check_sockets(snapshot[0])
            reports.link()
            addon.refresh_addresses(await asyncio.to_thread(host_addresses))

    scan_task = None
    try:
        box = TracedBox(log, control, box_args, command, *tools, programs)
        loop.add_reader(box.trace.fd, box.trace.drain)
        facts, sockets = open_listeners(box.init_pid, proc=str(box.proc), local_ports=(0,) if hook_port else ())
        if not facts.get("loopback"):
            raise ActivityProblem("activity_egress")
        try:
            addon.attribute = Box(box.init_pid, proc=box.proc).attribute
        except OSError:
            raise ActivityProblem("activity_box_unavailable") from None
        if not facts["redirect"]:
            coverage["connections"] = "sampled"
        if hook_port:
            listener = sockets.pop("local4:0")
            if ipv6 := sockets.pop("local6:0", None):
                ipv6.close()
            hook_port.write_text(str(listener.getsockname()[1]), encoding="ascii")
            servers.append(await serve_hooks(listener, log.directory, on_hook=reports.hook))
        servers.extend(await serve_listeners(master, addon, sockets))
        for name in ("dns", "dns6"):
            if name in sockets:
                transport, _ = await loop.create_datagram_endpoint(lambda: ResolverProtocol(addon.on_lookup),
                                                                    sock=sockets[name])
                transports.append(transport)
        initial, complete = await asyncio.to_thread(manifest, roots)
        if complete:
            baseline = initial
            baseline_running = interim_baseline(initial, roots)
        else:
            coverage["files"] = "off"
        if control.stopped_at is not None:
            raise ActivityProblem("activity_start")
        session["started"] = stamp()
        session["observed"] = observation(coverage)
        start_record = await asyncio.to_thread(log.start, session)
        if not complete:
            source_off("file_snapshot_failed", phase="start")
        scan_task = asyncio.create_task(rescan())
        if control.stopped_at is not None:
            raise ActivityProblem("activity_start")
        box.release()
        control.reply(ready=True)
        drain_deadline = None
        while control.poll_box(box.process) is None:
            if programs.began and programs.root_exit is not None and control.stopped_at is None:
                # The inner bwrap reported the harness exit, but strace can still be waiting on descendants.
                if drain_deadline is None:
                    drain_deadline = loop.time() + BOX_EXIT_GRACE
                elif loop.time() >= drain_deadline:
                    recovered_exit = programs.root_exit
                    box.process.kill()
                    await asyncio.to_thread(box.process.wait)
                    break
            if proxy_task.done() and coverage["connections"] != "off":
                coverage["connections"] = "off"
                source_off("network_recorder_lost")
            await asyncio.sleep(0.10)
        ended = stamp()
        drained = box.trace.finish()
        if not programs.finish(ended, stopped_at=control.stopped_at) or not drained or recovered_exit is not None:
            coverage["programs"] = "sampled"
            if reads is not None:
                coverage["reads"] = "sampled"
        exit_code = box.process.returncode if recovered_exit is None else recovered_exit
        if control.stopped_at is not None:
            reason = "stopped"
        else:
            reason = "harness_exited" if programs.began and exit_code == programs.root_exit else "tracer_lost"
        # A connection that just closed needs time to report its byte counts.
        for _ in range(10):
            if not addon.conns:
                break
            await asyncio.sleep(0.025)
        if coverage["connections"] == "all" and (addon.counts["hook_errors"] or addon.conns):
            coverage["connections"] = "sampled"
        if reason == "tracer_lost":
            coverage["programs"] = "sampled"
    finally:
        if box:
            loop.remove_reader(box.trace.fd)
            box.close()
        if scan_task:
            scan_task.cancel()
            await asyncio.gather(scan_task, return_exceptions=True)
        reports.sealed = True
        for server in servers:
            server.close()
        for transport in transports:
            transport.close()
        for sock in sockets.values():
            sock.close()
        master.shutdown()
        proxy_task.cancel()
        await asyncio.gather(proxy_task, return_exceptions=True)
        if log.header.is_file():
            ended = ended or stamp()
            snapshot = await asyncio.to_thread(manifest, roots)
            changes(snapshot, phase="end", t=ended)
            await check_sockets(snapshot[0], t=ended)
            reports.link()
            reason = reason or "tracer_lost"
            if reads is not None:
                if reason == "tracer_lost":
                    coverage["reads"] = "sampled"
                reads.finish()
            state = "ended" if reason in ("harness_exited", "stopped") else "lost"
            log.finish(state, reason, ended, coverage, start_record=start_record)

    return exit_code if reason == "harness_exited" else int(reason != "stopped")


def run(log: SessionLog, project: Path, harness: str, sock: socket.socket, *, terminal: LauncherTerminal,
        extra: tuple[str, ...] = (), cwd: Path | None = None) -> int:
    with log.claim() as claimed:
        if not claimed or log.header.exists():
            raise ActivityProblem("activity_start")
        if platform.IS_MACOS:
            from .activity_macos import run as run_macos
            return run_macos(log, project, harness, sock, terminal)
        return run_linux(log, project, harness, sock, terminal, extra=extra, cwd=cwd)


def run_linux(log: SessionLog, project: Path, harness: str, sock: socket.socket, terminal: LauncherTerminal, *,
              extra: tuple[str, ...], cwd: Path | None) -> int:
    with control_listener(log.directory.name) as listener:
        control = Control(listener, sock, terminal)
        try:
            tools = check_tools()
            box_args, command, mounts, version, hook_port = prepare(log, project, harness, extra, bwrap=tools[0], cwd=cwd)
            reads = "all" if os.environ.get("AQT_ACTIVITY_READS", str(int(READS_DEFAULT))) == "1" else "off"
            session = {"id": log.directory.name, "project": str(project), "harness": harness, "harness_version": version,
                       "started": stamp(), "ended": None, "state": "running", "observed": "partial",
                       "coverage": {**COVERAGE, "reads": reads}, "grants": mounts.grants(), "notes": mounts.notes,
                       "counts": {**dict.fromkeys(COVERAGE, 0), "reads": 0}, "late_sockets": [], "own_mounts": None,
                       "late_socket_check": "on" if system_tool("ss") else "off",
                       "log_hash": None, "end_reason": None}
            return asyncio.run(observe(log, control, session, box_args, command, tools, mounts, hook_port, cwd=cwd))
        except BoxUnavailable as error:
            raise ActivityProblem("activity_box_unavailable") from error
        finally:
            listener.shutdown(socket.SHUT_RDWR)
            log.clear_runtime()


def run_unobserved(log: SessionLog, project: Path, harness: str, sock: socket.socket) -> int:
    with log.claim() as claimed:
        if not claimed or log.header.exists():
            raise ActivityProblem("activity_start")
        return launch_unobserved(log, project, harness, sock)


def launch_unobserved(log: SessionLog, project: Path, harness: str, sock: socket.socket) -> int:
    with control_listener(log.directory.name) as listener:
        control = Control(listener, sock)
        coverage = dict.fromkeys(COVERAGE, "off")
        command = [str(harness_path(harness)), *(["--no-daemon"] if harness == "codex" else [])]
        try:
            env = dict(system_env(), AQT_UNOBSERVED_SESSION=log.directory.name)
            if harness == "pi":
                from .activity_pi import PI_EXTENSION, unobserved_env

                command += ["-e", str(PI_EXTENSION)]
                env.update(unobserved_env())
            with subprocess.Popen(command, cwd=project, env=env) as agent:
                control.process = agent
                try:
                    start_record = log.start({"id": log.directory.name, "project": str(project), "harness": harness,
                                              "started": stamp(), "ended": None, "state": "running", "observed": "none",
                                              "coverage": coverage, "counts": dict.fromkeys(COVERAGE, 0),
                                              "end_reason": None,
                                              **({"platform": "macos", "contained": False, "services": []}
                                                 if platform.IS_MACOS else {})})
                    control.reply(ready=True)
                    result = agent.wait()
                finally:
                    if agent.poll() is None:
                        agent.kill()
                reason = "stopped" if control.stopped_at is not None else "harness_exited"
                log.finish("ended", reason, stamp(), coverage, start_record=start_record)
                return result
        finally:
            log.clear_runtime()


def detach_appimage_runtime(directory: Path, args: list[str]) -> None:
    appdir = os.environ.get("APPDIR")
    if not (getattr(sys, "frozen", False) and appdir):
        return
    mount = Path(appdir).resolve()
    executable = Path(sys.executable).resolve()
    if not executable.is_relative_to(mount):
        return
    # The runtime and its shared libraries must stay available even when
    # the desktop (or the AppImage startup process) releases its FUSE mount.
    runtime = directory / "runtime"
    shutil.copytree(executable.parent, runtime)
    launcher = str(runtime / executable.name)
    env = system_env()
    env.pop("APPDIR", None)
    for key in ("LD_LIBRARY_PATH", "PATH"):
        if key in env:
            env[key] = os.pathsep.join(part for part in env[key].split(os.pathsep)
                                       if part and not Path(part).is_relative_to(mount))
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    os.execve(launcher, [launcher, "-m", "aqt_ui.activity_box", *args], env)


def _wrapper_args(harness: str, extra: list[str]) -> list[str]:
    if harness not in HARNESSES:
        raise ActivityProblem("activity_harness_choice", 400)
    os.environ["PATH"] = without_wrappers(os.environ.get("PATH", os.defpath))
    # A wrapper changes session starts; installers and updates still run the
    # real command with its normal home and installation paths.
    if not observe_status()["on"] or (extra and extra[0] in ("update", "install", "--update")):
        binary = shutil.which(harness) or str(harness_path(harness))
        os.execve(binary, [binary, *extra], system_env())
    cwd = Path.cwd().resolve()
    connected = [p.resolve() for p in load_config().projects if cwd.is_relative_to(p.resolve())]
    repo = _git(cwd, "rev-parse", "--show-toplevel")
    project = max(connected, key=lambda p: len(p.parts), default=Path(repo[0]).resolve() if repo else cwd)
    session, _ = new_session()
    return [session, str(project), harness, "--in-place", str(cwd), *extra]


def main() -> int:
    args = sys.argv[1:]
    terminal = None
    try:
        if args[:1] == ["--wrapped"] and len(args) >= 2:
            if not platform.IS_LINUX:
                return 2
            args = _wrapper_args(args[1], args[2:])
        if len(args) < 3:
            return 2
        session, project, harness, *options = args
        if not SESSION_ID.fullmatch(session) or harness not in (*HARNESSES, "pi"):
            return 2
        if platform.IS_MACOS and harness == "codex" and options:
            return 2
        wrapped = options[:1] == ["--in-place"] and len(options) >= 2
        if not wrapped and options not in ([], ["--unobserved"]):
            return 2
        if options == ["--unobserved"]:
            signal.signal(signal.SIGINT, _keep_running)
        else:
            terminal = LauncherTerminal()
        log = SessionLog(folder() / session)
        detach_appimage_runtime(log.directory, args)
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            if wrapped:
                result = run(log, Path(project), harness, sock, terminal=terminal,
                             extra=tuple(options[2:]), cwd=Path(options[1]))
            else:
                sock.connect(control_address(session, startup=True))
                if not local_peer(sock):
                    return 2
                os.environ["PATH"] = terminal_path()
                try:
                    selected = Path(project).resolve()
                    result = (run_unobserved(log, selected, harness, sock) if terminal is None
                              else run(log, selected, harness, sock, terminal=terminal))
                except Exception as error:
                    with suppress(OSError):
                        sock.sendall(_dump(startup_failure(error)))
                    raise
    except KeyboardInterrupt:
        result = 128 + signal.SIGINT
    except Exception as error:
        problem = words(error.code, error.path) if isinstance(error, ActivityProblem) else words("activity_start")
        print(problem["message"], problem["message_de"], sep="\n", file=sys.stderr)
        result = 1
    finally:
        if terminal is not None:
            terminal.flush()
    if terminal is not None:
        if terminal.interrupted is not None:
            return 128 + terminal.interrupted[0]
        if result < 0:
            return 128 - result
    return result


if __name__ == "__main__":
    sys.exit(main())
