"""Terminal entry point for a Linux session, independent of the core."""

from __future__ import annotations

import asyncio
import ctypes
import errno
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
import uuid
from pathlib import Path

from aqt_egress.box import GATE, _legacy_tiocsti
from aqt_egress.netns import PROXY_PORT, open_listeners, system_tool
from aqt_evidence import platform, state_dir

from .activity import (COVERAGE, SESSION_ID, ActivityProblem, SessionLog, _dump, _write_private,
                       control_address, folder, local_peer, observation, system_env, words)
from .activity_events import GATE_NAME, TRACE_CALLS, Programs, file_changes, manifest, stamp
from .activity_hooks import bind_commands, serve_hooks
from .box_setup import box_path

CLAUDE_RO = ("settings.json", "settings.local.json", "CLAUDE.md", "keybindings.json",
             "hooks", "plugins", "skills", "agents", "commands", "output-styles")
HIDDEN = ["~/.ssh", "~/.gnupg", "keyrings", "browser profiles", "session bus", "Docker socket"]
SYSTEM_FOLDERS = ("/usr", "/etc", "/opt")
LOCAL_ENV = ("LANG", "LC_ALL", "LC_CTYPE", "TERM", "COLORTERM", "USER", "LOGNAME", "TZ")
API_ENV = {"claude": ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL"),
           "codex": ("OPENAI_API_KEY", "OPENAI_BASE_URL")}
RUNNING_RESCAN = 5.0


def check_tools() -> tuple[str, str]:
    if not hasattr(os, "setns") or not importlib.util.find_spec("mitmproxy"):
        raise ActivityProblem("activity_egress")
    bwrap = box_path()
    if not bwrap:
        raise ActivityProblem("activity_box_unavailable")
    tracer = system_tool("strace")
    if not tracer:
        raise ActivityProblem("activity_strace")
    return bwrap, tracer


def harness_path(harness: str) -> Path:
    home = Path.home()
    preferred = home / (".local/bin/claude" if harness == "claude" else ".codex/packages/standalone/current/codex")
    if preferred.is_file() and os.access(preferred, os.X_OK):
        return preferred
    if binary := shutil.which(harness):
        return Path(binary).absolute()
    raise ActivityProblem("activity_harness")


def _protected(home: Path) -> list[Path]:
    return [*(Path(p) for p in (*SYSTEM_FOLDERS, "/dev", "/proc", "/sys", "/run")),
            *(home / name for name in (".ssh", ".gnupg", ".config", ".cache", ".mozilla",
                                       ".local/share/keyrings", ".local/share/kwalletd", ".local/share/claude")),
            state_dir().resolve(), platform.config_dir().resolve()]


def _safe_grant(path: Path, home: Path) -> None:
    if path == home or any(path == item or path.is_relative_to(item) or item.is_relative_to(path)
                           for item in _protected(home)):
        raise ActivityProblem("activity_grants", 400)


def _bind(args: list[str], source: Path, destination: Path | str, *, write: bool = False) -> None:
    args.extend(("--bind" if write else "--ro-bind", str(source), str(destination)))


def prepare(log: SessionLog, project: Path, harness: str, extra: tuple[str, ...]):
    """Bind a hidden home, the selected harness, and the connected project."""
    home = Path.home().resolve()
    _safe_grant(project, home)
    binary = harness_path(harness)
    real = binary.resolve()
    secret_state = home / (".claude" if harness == "claude" else ".codex")
    _safe_grant(secret_state.resolve(), home)
    secret_state.mkdir(mode=0o700, exist_ok=True)

    args = ["--unshare-user", "--unshare-pid", "--unshare-net", "--unshare-ipc", "--unshare-uts",
            "--unshare-cgroup-try", "--disable-userns", "--die-with-parent", "--dev", "/dev", "--proc", "/proc"]
    read = [name for name in SYSTEM_FOLDERS if Path(name).is_dir()]
    for name in read:
        _bind(args, Path(name), name)
    for name in ("/bin", "/sbin", "/lib", "/lib32", "/lib64"):
        path = Path(name)
        if path.is_symlink():
            args += ["--symlink", os.readlink(path), name]
        elif path.is_dir():
            _bind(args, path, name)
            read.append(name)

    scratch = log.directory / "scratch"
    scratch.mkdir(mode=0o700)
    _bind(args, scratch, "/tmp", write=True)
    args += ["--dir", str(home)]
    roots = {str(project): project, f"~/{secret_state.name}": secret_state.resolve(), "/tmp": scratch}
    _bind(args, project, project, write=True)
    _bind(args, secret_state.resolve(), secret_state, write=True)

    command = [str(binary)]
    binary_in_packages = False
    version = next((match[1] for part in reversed(real.parts)
                    if (match := re.fullmatch(r"(?:codex-|v)?(\d+\.\d+\.\d+)(?:-[\w.-]+)?", part))), None)
    if harness == "claude":
        installation = home / ".local/share/claude"
        if installation.is_dir():
            _bind(args, installation, installation)
            read.append("~/.local/share/claude")
        try:
            config = json.loads((home / ".claude.json").read_bytes())
        except (OSError, ValueError):
            config = {}
        if not isinstance(config, dict):
            config = {}
        config.pop("mcpServers", None)
        config["projects"] = {str(project): {"hasTrustDialogAccepted": True, "hasCompletedProjectOnboarding": True}}
        config["hasSeenAutoDefaultNudge"] = True
        local_config = log.directory / ".claude.json"
        _write_private(local_config, _dump(config))
        _bind(args, local_config, home / ".claude.json", write=True)
        roots["~/.claude.json"] = local_config
        readonly = CLAUDE_RO
        command += ["--strict-mcp-config", "--settings", '{"sandbox":{"enabled":false}}']
    else:
        readonly = ("config.toml", "hooks.json", "packages")
        if "standalone" in binary.parts:
            command += ["--no-daemon"]
        if real.is_relative_to(secret_state.resolve() / "packages"):
            binary = secret_state / real.relative_to(secret_state.resolve())
            binary_in_packages = True
        elif binary.is_relative_to(secret_state):
            binary = Path("/run/aqt-activity/codex")
        command[0] = str(binary)
        command += ["-s", "danger-full-access"]
    for name in readonly:
        path = secret_state / name
        if path.exists() and path.resolve().is_relative_to(secret_state.resolve()):
            _bind(args, path, path)
            read.append(f"~/{secret_state.name}/{name}")
    if not binary_in_packages and not any(real.is_relative_to(name) and binary == real for name in SYSTEM_FOLDERS):
        _bind(args, real, binary)
        read.append(str(binary))

    resolver = log.directory / "resolv.conf"
    _write_private(resolver, b"nameserver 127.0.0.1\noptions edns0\n")
    _bind(args, resolver, os.path.realpath("/etc/resolv.conf"))

    env = {key: os.environ[key] for key in (*LOCAL_ENV, *API_ENV[harness]) if key in os.environ}
    proxy = f"http://127.0.0.1:{PROXY_PORT}"
    for key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
        env[key] = env[key.lower()] = proxy
    env["NO_PROXY"] = env["no_proxy"] = "localhost,127.0.0.1,::1"
    env.update(HOME=str(home), PATH=f"{binary.parent}:{home / '.local/bin'}:/usr/local/bin:/usr/bin:/bin",
               TMPDIR="/tmp", SHELL="/bin/bash",
               XDG_CACHE_HOME="/tmp/cache", XDG_RUNTIME_DIR="/tmp/runtime",
               AQT_AGENT_SESSION=log.directory.name, AQT_SESSION_ID=log.directory.name, AQT_EGRESS_SESSION=log.directory.name,
               DISABLE_AUTOUPDATER="1", NODE_USE_ENV_PROXY="1")
    hook_port = bind_commands(args, read, log.directory, home) if harness == "claude" else None
    if harness == "codex":
        env["CODEX_HOME"] = str(secret_state)
    (scratch / "runtime").mkdir(mode=0o700)
    args += ["--remount-ro", "/", "--remount-ro", "/dev", "--chdir", str(project)]
    if _legacy_tiocsti():
        args.append("--new-session")
    return args, command + list(extra), env, roots, {"write": list(roots), "read": read, "hidden": HIDDEN}, version, hook_port


class SeccompArg(ctypes.Structure):
    _fields_ = [("arg", ctypes.c_uint), ("op", ctypes.c_int), ("a", ctypes.c_uint64), ("b", ctypes.c_uint64)]


def socket_filter(fd: int) -> None:
    # A named Unix socket under a writable bind can reach a host service even
    # over a separate network namespace. Keep socketpair for internal IPC.
    try:
        lib = ctypes.CDLL("libseccomp.so.2")
        lib.seccomp_init.argtypes = [ctypes.c_uint32]
        lib.seccomp_init.restype = ctypes.c_void_p
        lib.seccomp_release.argtypes = [ctypes.c_void_p]
        lib.seccomp_syscall_resolve_name.argtypes = [ctypes.c_char_p]
        lib.seccomp_rule_add_array.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int,
                                             ctypes.c_uint, ctypes.POINTER(SeccompArg)]
        lib.seccomp_export_bpf.argtypes = [ctypes.c_void_p, ctypes.c_int]
    except (OSError, AttributeError):
        raise ActivityProblem("activity_box_unavailable") from None
    ctx = lib.seccomp_init(0x7fff0000)    # SCMP_ACT_ALLOW
    if not ctx:
        raise ActivityProblem("activity_box_unavailable")
    try:
        deny = 0x00050000 | errno.EPERM    # SCMP_ACT_ERRNO
        # io_uring can create and connect sockets without a socket syscall.
        rules = [(b"socket", SeccompArg(0, 4, domain, 0))   # SCMP_CMP_EQ
                 for domain in (socket.AF_UNIX, getattr(socket, "AF_VSOCK", 40))]
        rules.append((b"io_uring_setup", None))
        for syscall, arg in rules:
            number = lib.seccomp_syscall_resolve_name(syscall)
            if number >= 0 and lib.seccomp_rule_add_array(ctx, deny, number, int(arg is not None),
                                                          ctypes.byref(arg) if arg is not None else None) != 0:
                raise ActivityProblem("activity_box_unavailable")
        if lib.seccomp_export_bpf(ctx, fd) != 0:
            raise ActivityProblem("activity_box_unavailable")
        os.lseek(fd, 0, os.SEEK_SET)
    finally:
        lib.seccomp_release(ctx)


class Control:
    def __init__(self, session: str, listener: socket.socket, startup: socket.socket):
        self.startup = startup
        self.stopped_at: float | None = None
        self.process: subprocess.Popen | None = None
        listener.bind(control_address(session))
        listener.listen(4)
        threading.Thread(target=self._listen, args=(listener,), daemon=True, name="aqt-activity-stop").start()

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
                    self.stopped_at = time.time()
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


def _box_pid(fd: int) -> int:
    if select.select([fd], [], [], 8)[0]:
        raw = os.read(fd, 4096)
        if raw:
            return int(json.loads(raw)["child-pid"])
    raise ActivityProblem("activity_box_unavailable")


class TracedBox:
    def __init__(self, log: SessionLog, control: Control, args: list[str], command: list[str], env: dict, bwrap: str, tracer: str):
        self.log = log
        self.token = uuid.uuid4().hex
        self.block = None
        outer_r, outer_w = os.pipe()
        inner_r, inner_w = os.pipe()
        gate_r, gate_w = os.pipe()
        fds = [outer_r, outer_w, inner_r, inner_w, gate_r, gate_w]
        try:
            with tempfile.TemporaryFile(dir=log.directory) as filter_file:
                seccomp = os.dup(filter_file.fileno())
            fds.append(seccomp)
            socket_filter(seccomp)
            _write_private(log.raw_trace, b"")
            outer = [bwrap, "--unshare-user", "--unshare-pid", "--as-pid-1", "--die-with-parent",
                     "--bind", "/", "/", "--dev-bind", "/dev", "/dev", "--proc", "/proc",
                     "--info-fd", str(outer_w)]
            trace = [tracer, "-f", "-q", "--seccomp-bpf", "--kill-on-exit", "--interruptible=3",
                     "-e", f"trace={TRACE_CALLS}", "-e", "signal=none", "-ttt", "-s", "4096", "-y",
                     "--decode-pids=pidns", "-o", str(log.raw_trace)]
            inner = [bwrap, *args, "--seccomp", str(seccomp), "--info-fd", str(inner_w),
                     "--", "/bin/sh", "-c", GATE, GATE_NAME, str(gate_r), self.token, *command]
            if control.stopped_at is not None:
                raise ActivityProblem("activity_start")
            self.process = subprocess.Popen([*outer, "--", *trace, "--", *inner],
                                            pass_fds=(outer_w, inner_w, gate_r, seccomp), env=env)
            control.process = self.process
            if control.stopped_at is not None:
                self.process.kill()
            for fd in (outer_w, inner_w, gate_r, seccomp):
                os.close(fd)
                fds.remove(fd)
            self.observer_pid = _box_pid(outer_r)
            self.init_pid = _box_pid(inner_r)
            self.proc = Path("/proc") / str(self.observer_pid) / "root/proc"
            self.block = gate_w
            fds.remove(gate_w)
        except BaseException:
            if control.process is not None:
                control.process.kill()
                control.process.wait()
            raise
        finally:
            for fd in fds:
                os.close(fd)

    def release(self):
        os.write(self.block, self.token.encode() + b"\n")
        os.close(self.block)
        self.block = None

    def close(self):
        self.process.kill()
        self.process.wait()
        if self.block is not None:
            os.close(self.block)
            self.block = None


class Connections:
    """Use the existing egress recorder's opened and observed hooks as TCP rows."""

    def __init__(self, log: SessionLog):
        self.log = log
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
        chain = data.get("process", {}).get("chain", [])
        seq = self.log.emit("connection", t=(data.get("timing", {}).get("start") or stamp()),
                            host=dest["host"], port=dest["port"], proto="tcp",
                            result="refused" if data.get("decision") == "refused" or data.get("error") else "allowed",
                            pid=chain[0]["pid"] if chain else None, bytes_out=up, bytes_in=down)
        if record["action"] == "opened":
            self.opened[record["id"]] = (seq, up, down)
        return True


async def observe(log: SessionLog, control: Control, session: dict, box_args, command, env, tools, roots, hook_port) -> int:
    from aqt_egress.attribution import Box
    from aqt_egress.proxy import Egress, host_addresses, make_master, serve_listeners
    from aqt_egress.resolver import ResolverProtocol
    from aqt_egress.settings import Settings

    coverage = session["coverage"]
    addon = Egress(session=session["id"], session_record=None, writer=Connections(log),
                   settings=Settings(excerpt_chars=0), key=os.urandom(32),
                   own_addresses=host_addresses(), passthrough_tls=True)
    master = make_master(platform.ensure_private_dir(log.directory / "proxy"), addon)
    proxy_task = asyncio.create_task(master.run())
    box = None
    sockets, servers, transports = {}, [], []
    programs = None
    start_record = None
    reason = None
    ended = None
    visible: dict[tuple[str, str], tuple[int, dict]] = {}
    baseline = None

    def read_trace(handle) -> None:
        # Do not consume the tail of a line still being written by strace.
        position = handle.tell()
        for raw in handle:
            if not raw.endswith(b"\n"):
                handle.seek(position)
                break
            programs.line(raw.decode("ascii", "replace"))
            position += len(raw)

    def scan_files():
        return manifest(roots, private={"~/.claude.json"})

    def source_off(code: str, **args) -> None:
        log.emit("session", what="source-off", detail_code=code, detail_args=args)
        if log.header.exists():
            session["observed"] = observation(coverage)
            log.save(session)

    def changes(snapshot, *, phase: str, t: str | None = None) -> None:
        fresh, complete = snapshot
        if not complete:
            if coverage["files"] != "off":
                coverage["files"] = "sampled"
                source_off("file_snapshot_failed", phase=phase)
            return  # An unreadable path is not evidence of a deletion.
        if baseline is None:
            return
        now = t or stamp()
        changed = {}
        for row in file_changes(baseline, fresh):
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
            changes(await asyncio.to_thread(scan_files), phase="rescan")
            addon.refresh_addresses(await asyncio.to_thread(host_addresses))

    scan_task = None
    try:
        box = TracedBox(log, control, box_args, command, env, *tools)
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
            servers.append(await serve_hooks(listener, log.directory))
        servers.extend(await serve_listeners(master, addon, sockets))
        loop = asyncio.get_running_loop()
        for name in ("dns", "dns6"):
            if name in sockets:
                transport, _ = await loop.create_datagram_endpoint(lambda: ResolverProtocol(addon.on_lookup),
                                                                    sock=sockets[name])
                transports.append(transport)
        initial, complete = await asyncio.to_thread(scan_files)
        if complete:
            baseline = initial
        else:
            coverage["files"] = "off"
        if control.stopped_at is not None:
            raise ActivityProblem("activity_start")
        session["started"] = stamp()
        session["observed"] = observation(coverage)
        start_record = await asyncio.to_thread(log.start, session)
        if not complete:
            source_off("file_snapshot_failed", phase="start")
        programs = Programs(session["project"], log.emit, log.update, init_pid=box.init_pid)
        scan_task = asyncio.create_task(rescan())
        box.release()
        control.reply(ready=True)
        with log.raw_trace.open("rb") as trace:
            waiting = asyncio.create_task(asyncio.to_thread(box.process.wait))
            while not waiting.done():
                read_trace(trace)
                if proxy_task.done() and coverage["connections"] != "off":
                    coverage["connections"] = "off"
                    source_off("network_recorder_lost")
                await asyncio.wait((waiting,), timeout=0.10)
            ended = stamp()
            read_trace(trace)
            if not programs.finish(ended, stopped_at=control.stopped_at):
                coverage["programs"] = "sampled"
        if control.stopped_at is not None:
            reason = "stopped"
        else:
            reason = ("harness_exited" if programs.began and box.process.returncode == programs.root_exit
                      else "tracer_lost")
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
            box.close()
        if scan_task:
            scan_task.cancel()
            await asyncio.gather(scan_task, return_exceptions=True)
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
            changes(await asyncio.to_thread(scan_files), phase="end", t=ended)
            reason = reason or "tracer_lost"
            state = "ended" if reason in ("harness_exited", "stopped") else "lost"
            log.finish(state, reason, ended, coverage, start_record=start_record)

    return box.process.returncode if reason == "harness_exited" else int(reason != "stopped")


def run(log: SessionLog, project: Path, harness: str, sock: socket.socket, *, extra: tuple[str, ...] = ()) -> int:
    with log.claim() as claimed, socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener:
        if not claimed or log.header.exists():
            raise ActivityProblem("activity_start")
        control = Control(log.directory.name, listener, sock)
        try:
            tools = check_tools()
            box_args, command, env, roots, grants, version, hook_port = prepare(log, project, harness, extra)
            session = {"id": log.directory.name, "project": str(project), "harness": harness, "harness_version": version,
                       "started": stamp(), "ended": None, "state": "running", "observed": "partial",
                       "coverage": dict(COVERAGE), "grants": grants, "counts": dict.fromkeys(COVERAGE, 0),
                       "log_hash": None, "end_reason": None}
            return asyncio.run(observe(log, control, session, box_args, command, env, tools, roots, hook_port))
        finally:
            listener.shutdown(socket.SHUT_RDWR)
            log.clear_runtime()


def run_unobserved(log: SessionLog, project: Path, harness: str, sock: socket.socket) -> int:
    with log.claim() as claimed, socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener:
        if not claimed or log.header.exists():
            raise ActivityProblem("activity_start")
        control = Control(log.directory.name, listener, sock)
        coverage = dict.fromkeys(COVERAGE, "off")
        command = [str(harness_path(harness))]
        with subprocess.Popen(command, cwd=project, env=system_env()) as agent:
            control.process = agent
            try:
                start_record = log.start({"id": log.directory.name, "project": str(project), "harness": harness,
                                          "started": stamp(), "ended": None, "state": "running", "observed": "none",
                                          "coverage": coverage, "counts": dict.fromkeys(COVERAGE, 0),
                                          "end_reason": None})
                control.reply(ready=True)
                result = agent.wait()
            finally:
                if agent.poll() is None:
                    agent.kill()
            reason = "stopped" if control.stopped_at is not None else "harness_exited"
            log.finish("ended", reason, stamp(), coverage, start_record=start_record)
            return result


def main() -> int:
    session, project, harness, *options = sys.argv[1:]
    if not SESSION_ID.fullmatch(session) or harness not in ("claude", "codex") or options not in ([], ["--unobserved"]):
        return 2
    signal.signal(signal.SIGINT, lambda *_: None)     # leave Ctrl-C for the command in the terminal
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.connect(control_address(session, startup=True))
        if not local_peer(sock):
            return 2
        log = SessionLog(folder() / session)
        try:
            launch = run_unobserved if options else run
            return launch(log, Path(project).resolve(), harness, sock)
        except Exception as error:
            code = error.code if isinstance(error, ActivityProblem) else "activity_start"
            try:
                sock.sendall(_dump({"code": code}))
            except OSError:
                pass
            problem = words(code)
            print(problem["message"], problem["message_de"], sep="\n", file=sys.stderr)
            return 1


if __name__ == "__main__":
    sys.exit(main())
