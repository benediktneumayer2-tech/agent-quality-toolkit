"""One independent Windows Activity launcher, with observation around a Job Object."""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import threading
import time

from aqt_evidence import SinkError, pipes, platform

from .activity import (LAUNCHED_ID, ActivityProblem, SessionLog, _dump, _write_private, folder, new_session,
                       startup_failure, system_env)
from .activity_events import FileRoot, _aqt_hook, file_changes, interim_baseline, stamp
from .activity_grants import project_grants, safe_grant
from .activity_hooks import MAX_REQUEST, hook_input, record_hook
from .activity_reports import ToolReports
from .activity_win32 import Job, checked, set_dll_directory, tcp_connections
from .activity_winfiles import manifest

REFRESH = .2
RESCAN = 5
READY = "launcher.json"
STOP = "stop.request"


def start(project: Path, *, observe: bool, harness: str = "claude") -> str:
    session, directory = new_session()
    command = [sys.executable, "-m", "aqt_ui.activity_windows", session, str(project), harness]
    env = dict(os.environ)
    if getattr(sys, "frozen", False):
        env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    if not observe:
        command.append("--unobserved")
    try:
        with (directory / "launcher.log").open("wb") as diagnostics:
            process = subprocess.Popen(command, cwd=project, env=env, creationflags=subprocess.CREATE_NO_WINDOW,
                                       stdin=subprocess.DEVNULL, stdout=diagnostics, stderr=subprocess.STDOUT)
    except OSError as error:
        raise ActivityProblem("activity_terminal") from error
    ready = directory / READY
    try:
        deadline = time.monotonic() + 90
        while not ready.is_file() and process.poll() is None and time.monotonic() < deadline:
            time.sleep(.05)
        try:
            result = json.loads(ready.read_bytes())
        except (OSError, ValueError) as error:
            raise ActivityProblem("activity_start") from error
        if not result.get("ready"):
            raise ActivityProblem(result.get("code") or "activity_start", path=result.get("path"))
    except BaseException:
        if process.poll() is None:
            process.kill()
        process.wait()
        raise
    threading.Thread(target=process.wait, daemon=True, name="aqt-windows-launcher").start()
    return session


def stop(log: SessionLog) -> None:
    try:
        _write_private(log.directory / STOP, b"")
    except OSError as error:
        if log.view()["state"] == "running":
            raise ActivityProblem("activity_stop_unreachable", 409) from error


def _reply(directory: Path, **fields) -> None:
    temp = directory / "launcher.tmp"
    _write_private(temp, _dump(fields))
    os.replace(temp, directory / READY)


def _command(env: dict, harness: str = "claude") -> tuple[list[str], str | None]:
    if harness == "pi":
        from .activity_pi import PI_EXTENSION, pi_executable, runtime

        path = env.get("PATH", os.defpath)
        if not (pi := pi_executable(path)):
            raise ActivityProblem("activity_harness")
        command, _, _ = runtime(Path(pi), path)
        if Path(command[0]).suffix.lower() not in (".cmd", ".bat"):
            return [*command, "-e", str(PI_EXTENSION)], None
        cmd = str(Path(env["SYSTEMROOT"]) / "System32" / "cmd.exe")
        env.update(AQT_PI_SHIM=command[0], AQT_PI_EXTENSION=str(PI_EXTENSION))
        return [cmd], f'{subprocess.list2cmdline([cmd])} /d /v:off /s /c ""%AQT_PI_SHIM%" -e "%AQT_PI_EXTENSION%""'
    preferred = Path.home() / ".local" / "bin" / "claude.exe"
    binary = preferred if preferred.is_file() else None
    if binary is None:
        for directory in env.get("PATH", "").split(os.pathsep):
            path = Path(directory.strip('"'))
            if path.is_absolute() and (found := shutil.which(str(path / "claude"))):
                binary = Path(found)
                break
    if binary is None:
        raise ActivityProblem("activity_harness")
    if binary.suffix.lower() not in (".cmd", ".bat"):
        return [str(binary)], None
    cmd = str(Path(env["SYSTEMROOT"]) / "System32" / "cmd.exe")
    # npm installs a batch shim. cmd.exe has its own quoting rules, separate from the C runtime's argv rules.
    env["AQT_CLAUDE_COMMAND"] = str(binary)
    return [cmd], f'{subprocess.list2cmdline([cmd])} /d /v:off /s /c ""%AQT_CLAUDE_COMMAND%""'


def _watched(project: Path, env: dict, harness: str = "claude") -> dict[str, FileRoot]:
    home = Path.home().resolve()
    safe_grant(project, home)
    roots = {str(project): FileRoot(project, "project")}
    claude = Path(env.get("CLAUDE_CONFIG_DIR") or home / ".claude").expanduser()
    if not claude.is_absolute():
        claude = project / claude
    paths = (Path(env["PI_CODING_AGENT_DIR"]),) if harness == "pi" else (claude, home / ".claude.json")
    for path in paths:
        real = path.resolve()
        safe_grant(real, home, harness=".pi" if harness == "pi" else path.name if real == path else None)
        roots.setdefault(str(real), FileRoot(real, "harness"))
    for grant in project_grants(project):
        path = Path(grant["path"])
        if path.is_dir() and path.resolve() == path:
            safe_grant(path, home)
            roots.setdefault(str(path), FileRoot(path, "allowed"))
    return roots


def _hook_client(conn, job: Job, session: str) -> tuple[dict, str | None] | None:
    conn.settimeout(2)
    peer = platform.peer_credentials(conn)
    if peer.pid is None or not job.contains(peer.pid):
        return None
    line = bytearray()
    while len(line) < MAX_REQUEST and (chunk := conn.recv(min(65536, MAX_REQUEST - len(line)))):
        line.extend(chunk)
    if not line.endswith(b"\n"):
        return None
    data = json.loads(line)
    if not isinstance(data, dict):
        return None
    if data.keys() == {"input"}:
        event = hook_input({"argv": ["trail", "hook", "claude-code"], **data}, session)
    elif data.keys() == {"argv", "input"} and data["argv"] == ["trail", "hook", "pi"]:
        event = hook_input(data, session, "pi")
    else:
        return None
    return event, record_hook(event, session)


def _hook_reply(conn, ok: bool, stdout: str) -> None:
    try:
        conn.sendall(_dump({"ok": ok, "exit": 0 if ok else 1, "stdout": stdout}))
    except OSError:
        pass
    finally:
        conn.close()


async def _hooks(pipe, job: Job, log: SessionLog, reports: ToolReports, done: asyncio.Event) -> None:
    from aqt_trail.hooks import pi_hook_output

    while not done.is_set():
        conn = await asyncio.to_thread(pipe.accept, REFRESH)
        if conn is None:
            continue
        accepted, stdout = False, ""
        try:
            received_at = stamp()
            if result := await asyncio.to_thread(_hook_client, conn, job, log.directory.name):
                event, refusal = result
                reports.hook(event, received_at=received_at, refusal=refusal)
                accepted = True
                if event["harness"] == "pi":
                    stdout = pi_hook_output(event, refusal)
        except (OSError, SinkError, ValueError, TypeError):
            pass
        finally:
            await asyncio.to_thread(_hook_reply, conn, accepted, stdout)


class Observation:
    def __init__(self, log: SessionLog, session: dict, job: Job, roots: dict[str, FileRoot]):
        self.log, self.session, self.job, self.roots = log, session, job, roots
        self.programs: dict[int, tuple[int, dict]] = {}
        self.connections: set[tuple] = set()
        self.files: dict[tuple[str, str], tuple[int, dict]] = {}
        self.baseline: dict | None = None
        self.running_baseline: dict | None = None
        self.reports = ToolReports(log)
        self.terminating: set[int] = set()

    def refresh(self, root_pid: int, proxy: tuple[str, int] | None) -> int:
        rows, active = self.job.snapshot()
        total, running = self.job.accounting()
        ended = {row["pid"]: row["ended_at"] for row in rows if row["exit"] is not None}
        for index, row in enumerate(rows):
            pid = row["pid"]
            when = row["started_at"]
            end = row["ended_at"]
            fields = {key: row[key] for key in ("pid", "ppid", "exe", "argv", "exit")}
            fields["ended"] = stamp(end) if row["exit"] is not None else None
            previous = self.programs.get(index)
            parent_end = ended.get(row["ppid"])
            if (previous and previous[1].get("background")) or (parent_end and (end is None or end > parent_end)):
                fields.update(background=True, detached=True)
            if pid in self.terminating and row["exit"] is not None and (not previous or previous[1]["exit"] is None):
                fields["ended_by"] = "job"
            elif previous and previous[1].get("ended_by"):
                fields["ended_by"] = previous[1]["ended_by"]
            if previous is None:
                fields.update(cwd=self.session["project"] if pid == root_pid else None, harness=pid == root_pid,
                              aqt_hook=_aqt_hook(row["exe"], row["argv"]))
                seq = self.log.emit("program", t=stamp(when), **fields)
            else:
                seq, old = previous
                fields = {**old, **fields}
                if fields != old:
                    self.log.update(seq, **{key: value for key, value in fields.items() if old.get(key) != value})
            self.programs[index] = (seq, fields)
        coverage = "all" if len(rows) == total else "sampled"
        if (self.session["counts"]["process_total"], self.session["coverage"]["programs"]) != (total, coverage):
            self.session["counts"]["process_total"] = total
            self.session["coverage"]["programs"] = coverage
            self.log.save(self.session)
        for row in tcp_connections(active):
            pid, _, _, host, port = row
            if row not in self.connections and (host, port) != proxy and self.job.contains(pid):
                self.connections.add(row)
                self.log.emit("connection", host=host, port=port, proto="tcp", result="allowed", pid=pid,
                              via="direct")
        # A member can exit after the handle snapshot but before the accounting query reports zero.
        return max(running, len(active))

    def file_source_failed(self, phase: str) -> None:
        state = "off" if phase == "start" else "sampled"
        if self.session["coverage"]["files"] != state:
            self.session["coverage"]["files"] = state
            self.log.emit("session", what="source-off", detail_code="file_snapshot_failed", detail_args={"phase": phase})
            self.log.save(self.session)

    async def scan(self, phase: str) -> None:
        interim = phase == "rescan"
        baseline = self.running_baseline if interim else self.baseline
        if baseline is None:
            return
        fresh, complete = await asyncio.to_thread(manifest, self.roots, interim=interim)
        if not complete:
            self.file_source_failed(phase)
            return
        changed = {}
        for row in file_changes(baseline, fresh, self.roots):
            key = row["root"], row["path"]
            if key in self.files:
                seq, previous = self.files[key]
                if row != previous:
                    self.log.update(seq, **row)
            else:
                seq = self.log.emit("file", **row)
            changed[key] = (seq, row)
        for key in self.files.keys() - changed.keys():
            self.log.update(self.files[key][0], reverted=True)
        self.files = changed
        self.reports.link()

    async def rescans(self) -> None:
        while True:
            await asyncio.sleep(RESCAN)
            await self.scan("rescan")


async def run(log: SessionLog, project: Path, *, observed: bool, harness: str = "claude") -> None:
    env = system_env()
    command, command_line = _command(env, harness) if harness == "pi" else _command(env)
    if harness == "pi":
        from .activity_pi import git_bash, pi_agent_dir, unobserved_env

        if not git_bash(env, project):
            raise ActivityProblem("activity_pi_git_bash")
        env.update(PI_CODING_AGENT_DIR=str(pi_agent_dir(project, env)), AQT_PI_EXPLICIT="1", PI_SKIP_VERSION_CHECK="1")
        if not observed:
            env.update(unobserved_env())
    with log.claim() as claimed, Job() as job:
        if not claimed or log.header.exists():
            raise ActivityProblem("activity_start")
        roots = _watched(project, env, harness) if observed else {}
        session = {"id": log.directory.name, "project": str(project), "harness": harness, "harness_version": None,
                   "platform": "windows", "contained": False, "started": None, "ended": None, "state": "running",
                   "observed": "partial" if observed else "none", "end_reason": None, "log_hash": None,
                   "coverage": dict(programs="all", connections="limited", files="limited") if observed
                   else dict(programs="off", connections="off", files="off"), "grants": [], "notes": [],
                   "counts": {"process_total": 0},
                   "watched": [{"path": path, "label": root.place} for path, root in roots.items()]}
        observer = Observation(log, session, job, roots) if observed else None
        env.update(AQT_AGENT_SESSION=session["id"], AQT_SESSION_ID=session["id"])
        addr = listener = proxy_task = scan_task = hook_task = pipe = master = None
        servers = []
        hooks_done = asyncio.Event()
        root_pid = start_record = None
        reason = "tracer_lost"
        try:
            if observer:
                try:
                    from aqt_egress.attribution import unattributed
                    from aqt_egress.proxy import Egress, host_addresses, make_master, serve_listeners
                    from aqt_egress.settings import Settings
                    from .activity_box import Connections
                except ImportError as error:
                    raise ActivityProblem("activity_egress") from error
                listener = socket.socket()
                listener.bind(("127.0.0.1", 0))
                addr = listener.getsockname()

                def attribute(_kind, peer, remote):
                    for pid, local, port, host, target in tcp_connections():
                        if (local, port) == peer and (host, target) == remote and job.contains(pid):
                            return {"chain": [{"pid": pid}], "chain_status": "sampled"}
                    return unattributed("the client process was not sampled")

                addon = Egress(session=session["id"], session_record=None, writer=Connections(log, via="recorder"),
                               settings=Settings(excerpt_chars=0), key=os.urandom(32), attribute=attribute,
                               own_addresses=host_addresses(), passthrough_tls=True)
                master = make_master(platform.ensure_private_dir(log.directory / "proxy"), addon)
                proxy_task = asyncio.create_task(master.run())
                servers = await serve_listeners(master, addon, {"proxy": listener})
                proxy = f"http://127.0.0.1:{addr[1]}"
                env.update(HTTP_PROXY=proxy, HTTPS_PROXY=proxy, ALL_PROXY=proxy, NO_PROXY="localhost,127.0.0.1,::1",
                           NODE_USE_ENV_PROXY="1", AQT_EGRESS_SESSION=session["id"])
                if harness == "pi":
                    import certifi

                    env["NODE_EXTRA_CA_CERTS"] = Path(certifi.where()).as_posix()
                pipe = pipes.PipeListener(f"{platform.PIPE_PREFIX}aqt-activity-{session['id']}")
                env["AQT_ACTIVITY_HOOK_PIPE"] = pipe.name
                hook_task = asyncio.create_task(_hooks(pipe, job, log, observer.reports, hooks_done))
                initial, complete = await asyncio.to_thread(manifest, roots)
                if complete:
                    observer.baseline, observer.running_baseline = initial, interim_baseline(initial, roots)
            else:
                env["AQT_UNOBSERVED_SESSION"] = session["id"]
            session["started"] = stamp()
            start_record = await asyncio.to_thread(log.start, session)
            if observer and observer.baseline is None:
                observer.file_source_failed("start")
            bundle = getattr(sys, "_MEIPASS", None)
            if bundle is not None:
                checked(set_dll_directory(None))
            try:
                root_pid = job.start(command, project, env, flags=subprocess.CREATE_NEW_CONSOLE,
                                     command_line=command_line)
            finally:
                if bundle is not None:
                    checked(set_dll_directory(str(bundle)))
            if observer:
                observer.refresh(root_pid, addr)
                scan_task = asyncio.create_task(observer.rescans())
            _reply(log.directory, ready=True, pid=os.getpid())
            stop_path = log.directory / STOP
            while job.running(root_pid) and not stop_path.is_file():
                await asyncio.sleep(REFRESH)
                if observer:
                    observer.refresh(root_pid, addr)
                    if proxy_task.done() and session["coverage"]["connections"] == "limited":
                        session["coverage"]["connections"] = "sampled"
                        log.emit("session", what="source-off", detail_code="network_recorder_lost", detail_args={})
                        log.save(session)
            reason = "stopped" if stop_path.is_file() else "harness_exited"
        finally:
            if root_pid is not None:
                if observer:
                    observer.terminating = job.snapshot()[1]
                if job.accounting()[1]:
                    job.terminate()
                # The completion-port reader may still be catching up with a short-lived child.
                if observer:
                    until = time.monotonic() + .6
                    while True:
                        running = observer.refresh(root_pid, addr)
                        if (not running and session["coverage"]["programs"] == "all") or time.monotonic() >= until:
                            break
                        await asyncio.sleep(.025)
            hooks_done.set()
            if hook_task:
                await asyncio.gather(hook_task, return_exceptions=True)
            if pipe:
                pipe.close()
            if scan_task:
                scan_task.cancel()
                await asyncio.gather(scan_task, return_exceptions=True)
            if master:
                # Let already closed proxy connections publish their final rows first.
                for _ in range(10):
                    if not addon.conns:
                        break
                    await asyncio.sleep(.025)
                for server in servers:
                    server.close()
                    await server.wait_closed()
                master.shutdown()
                proxy_task.cancel()
                await asyncio.gather(proxy_task, return_exceptions=True)
            if listener:
                listener.close()
            if log.header.is_file():
                if observer:
                    await observer.scan("end")
                log.finish("lost" if reason == "tracer_lost" else "ended", reason, stamp(), session["coverage"],
                           start_record=start_record)
            log.clear_runtime()


def main() -> int:
    args = sys.argv[1:]
    if len(args) < 2 or not LAUNCHED_ID.fullmatch(args[0]):
        return 2
    options = args[2:]
    harness = options.pop(0) if options and options[0] in ("claude", "pi") else "claude"
    if options not in ([], ["--unobserved"]):
        return 2
    log = SessionLog(folder() / args[0])
    try:
        asyncio.run(run(log, Path(args[1]).resolve(), observed=not options, harness=harness))
        return 0
    except Exception as error:
        if not (log.directory / READY).is_file():
            _reply(log.directory, ready=False, **startup_failure(error))
        raise


if __name__ == "__main__":
    sys.exit(main())
