"""Observed Claude Code and Codex sessions on macOS, using the egress Seatbelt launcher."""

from __future__ import annotations

import asyncio
import importlib.util
import os
import re
import secrets
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import tomllib
from contextlib import ExitStack
from functools import lru_cache
from pathlib import Path

from aqt_evidence import platform, seatbelt, state_dir

from .activity import ActivityProblem, SessionLog, control_address, control_listener, folder, system_env, words
from .activity_events import file_changes, interim_baseline, manifest, stamp
from .activity_grants import DEV_TOOLS, MACOS_PRIVATE_HOME, Mounts, project_grants, safe_grant
from .activity_hooks import codex_hook_args, serve_hooks, write_shim
from .activity_macos_process import PID_READ_SECONDS, POLL_SECONDS, PidCounter, Programs, session_members, watchdog
from .activity_reports import ToolReports

SERVICES: tuple[str, ...] = ()
SYSTEM_PATHS = ("/usr", "/bin", "/sbin", "/System/Library", "/Library/Apple/System/Library",
                "/private/etc/ssl", "/private/etc/localtime", "/private/var/db/timezone", "/private/var/select")


def check_tools() -> None:
    if importlib.util.find_spec("aqt_egress") is None or importlib.util.find_spec("mitmproxy") is None:
        raise ActivityProblem("activity_egress")


_seatbelt_problem = lru_cache(maxsize=1)(seatbelt.unavailable)


def box_status() -> dict:
    try:
        check_tools()
    except ActivityProblem as error:
        return {"available": False, "reason_code": error.code, "fix": "unsupported", **words(error.code)}
    if detail := _seatbelt_problem():
        return {"available": False, "reason_code": "probe_failed", "fix": "unsupported", "details": detail}
    return {"available": True, "reason_code": "available", "fix": "none"}


def launch_terminal(command: list[str], project: Path) -> subprocess.Popen:
    session = command[command.index("aqt_ui.activity_box") + 1]
    script = folder() / session / "Start.command"
    env = system_env()
    # Launch Services does not pass the application's environment to an open
    # Terminal. Carry AQT's configured locations over in the private script.
    carry = ("XDG_CONFIG_HOME", "XDG_STATE_HOME", "XDG_RUNTIME_DIR", "AQT_SINK", "AQT_EVIDENCE",
             "AQT_TRAIL_CONFIG", "AQT_QUARANTINE_CONFIG", "AQT_QUARANTINE_STATE", "AQT_CHANGE_CONFIG")
    assignments = [shlex.quote(f"{key}={env[key]}") for key in carry if key in env]
    script.write_text("#!/bin/sh\n" + ("export " + " ".join(assignments) + "\n" if assignments else "")
                      + "exec " + shlex.join(command) + "\n", encoding="utf-8")
    script.chmod(0o700)
    try:
        return subprocess.Popen(["/usr/bin/open", "-a", "Terminal", str(script)], cwd=project, env=env,
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                start_new_session=True)
    except BaseException:
        script.unlink(missing_ok=True)
        raise


def _hook_commands(mounts: Mounts, root: Path) -> Path:
    hook_bin = root / "bin"
    hook_bin.mkdir(mode=0o700)
    executable = Path(sys.executable)
    if getattr(sys, "frozen", False):
        mounts.add(executable.parent, executable.parent, "read", "aqt_parts")
        python = cli = [str(executable)]
        standalone = False
    else:
        for directory in (Path(sys.prefix), Path(sys.base_prefix), executable.parent):
            mounts.add(directory, directory, "read", "aqt_parts")
        sources = []
        for name in ("aqt_ui", "aqt_evidence", "aqt_cli", "aqt_trail", "aqt_quarantine", "aqt_change"):
            if spec := importlib.util.find_spec(name):
                source = Path(spec.origin).resolve().parent.parent
                mounts.add(source, source, "read", "aqt_parts")
                sources.append(str(source))
        python = ["/usr/bin/env", "PYTHONDONTWRITEBYTECODE=1", "PYTHONPATH=" + os.pathsep.join(sources),
                  str(executable)]
        standalone = importlib.util.find_spec("aqt_cli") is None
        cli = [*python, "-m", "aqt_cli.cli"]
    mounts.add(hook_bin, hook_bin, "read", "aqt_parts")
    shim = hook_bin / "hook-command"
    write_shim(shim, python, cli, standalone=standalone)
    for name in ("aqt", "aqt-toolkit", "aqt-trail", "aqt-quarantine", "aqt-change"):
        if not standalone or name.startswith(("aqt-trail", "aqt-quarantine", "aqt-change")):
            (hook_bin / name).symlink_to(shim.name)
    return hook_bin


def _codex_command(binary: Path, path: str, state: Path, mounts: Mounts) -> list[str]:
    command = [str(binary)]
    if binary.parts[-4:] == ("@openai", "codex", "bin", "codex.js"):
        if not (node := shutil.which("node", path=path)):
            raise ActivityProblem("activity_harness")
        node_path = Path(node).absolute()
        package = binary.parent.parent
        # npm can hoist the native macOS package next to @openai/codex.
        native_packages = [package.with_name(name) for name in ("codex-darwin-arm64", "codex-darwin-x64")]
        for root in (node_path, package, *(part for part in native_packages if part.is_dir())):
            mounts.add(root, root, "read", "harness_program")
        command.insert(0, str(node_path.resolve()))
    command += ["--no-daemon", "-c", 'cli_auth_credentials_store="file"',
                "--sandbox", "danger-full-access", "--ask-for-approval", "on-request", "--dangerously-bypass-hook-trust"]
    try:
        with (state / "config.toml").open("rb") as handle:
            config = tomllib.load(handle)
    except (OSError, ValueError):
        config = {}
    if "web_search" not in config:
        command += ["-c", 'web_search="cached"']
    return command


def prepare(log: SessionLog, project: Path, harness: str, temp: Path, hook: Path, read_only_marker: Path,
            port: int) -> tuple:
    import certifi

    from aqt_egress.box import CA_VARIABLES, MACOS_CODEX_READ_ONLY, SeatbeltAccess
    from .activity_box import CLAUDE_RO, LOCAL_ENV, RUNNING_RESCAN, _git, _paths, harness_path
    from .activity_pi import PI_EXTENSION, READ_ONLY, boxed_command, pi_agent_dir

    home = Path.home().resolve()
    safe_grant(project, home)
    shell_path = system_env().get("PATH", os.defpath)
    if harness in ("codex", "pi"):
        shell_path = os.pathsep.join((shell_path, "/opt/homebrew/bin", "/usr/local/bin"))
    command_path = harness_path(harness, path=shell_path)
    binary = command_path.resolve()
    state_name = {"codex": ".codex", "claude": ".claude", "pi": ".pi"}[harness]
    harness_state = pi_agent_dir(project) if harness == "pi" else (home / state_name).resolve()
    safe_grant(harness_state, home, harness=state_name)
    harness_state.mkdir(mode=0o700, parents=harness == "pi", exist_ok=True)
    cache = platform.ensure_private_dir(state_dir() / "activity-downloads").resolve()

    mounts = Mounts()
    mounts.add(project, project, "write", "project")
    for grant in project_grants(project):
        path = Path(grant["path"])
        if path.is_dir() and path.resolve() == path:
            safe_grant(path, home)
            mounts.add(path, path, grant["mode"], "allowed_folder")
    if (project / ".git").is_file():
        for name in _git(project, "rev-parse", "--path-format=absolute", "--git-common-dir", "--git-dir"):
            path = Path(name).resolve()
            safe_grant(path, home)
            mounts.add(path, path, "write", "worktree_git")

    for name in SYSTEM_PATHS:
        path = Path(name)
        if path.exists():
            mounts.add(path, path, "read", "system")
    for path, name in [(home / item, name) for item, name in DEV_TOOLS.items()] + [(Path("/opt/homebrew"), "Homebrew")]:
        if path.is_dir():
            if name != "Homebrew":
                safe_grant(path.resolve(), home)
            mounts.add(path, path, "read", "dev_tools", name=name)
    version = next((part for part in reversed(binary.parts) if re.fullmatch(r"\d+\.\d+\.\d+(?:-[\w.-]+)?", part)), None)
    pi_read_only = []
    if harness == "codex":
        state_code = "harness_state"
        settings = [harness_state / part for part in MACOS_CODEX_READ_ONLY]
        settings.extend(sorted(harness_state.glob("*.config.toml")))
        command = _codex_command(binary, shell_path, harness_state, mounts)
    elif harness == "pi":
        state_code = "harness_state"
        settings = [harness_state / part for part in READ_ONLY]
        extra_settings = project / ".pi"
        pi_read_only = [*settings, extra_settings]
        if extra_settings.is_dir() and extra_settings.resolve().is_relative_to(project):
            mounts.add(extra_settings, extra_settings, "read", "project")
        extension = PI_EXTENSION.resolve()
        mounts.add(extension, extension, "read", "aqt_parts")
        command, version = boxed_command(command_path, shell_path, mounts, extension)
    else:
        state_code = "harness_state_mac"
        settings = [harness_state / part for part in CLAUDE_RO]
        command = [str(binary), "--strict-mcp-config", "--settings", '{"sandbox":{"enabled":false}}']
    mounts.add(harness_state, harness_state, "write", state_code)
    for path in settings:
        if path.exists() and path.resolve().is_relative_to(harness_state):
            mounts.add(path, path, "read", state_code)
    for path in (command_path, binary):
        mounts.add(path, path, "read", "harness_program")
    mounts.add(cache, cache, "write", "aqt_cache")
    mounts.add(temp, temp, "write_temp", "box_home_tmp")
    mounts.add(read_only_marker, read_only_marker, "read", "aqt_parts")
    hook_bin = _hook_commands(mounts, temp.parent)
    if harness == "codex":
        command += codex_hook_args([str(hook_bin / "aqt-trail")])
    # Use the recorder's public CA bundle for TLS passthrough. It works without
    # a keychain service and stays current when the recorder is updated.
    bundle = temp.parent / "ca-bundle.pem"
    shutil.copyfile(certifi.where(), bundle)
    mounts.add(bundle, bundle, "read", "aqt_parts")

    read_only = [Path(mount.source) for mount in mounts.entries.values() if mount.mode == "read"]
    writable = [Path(mount.source) for mount in mounts.entries.values() if mount.mode.startswith("write")]
    hidden = [home / name for names in MACOS_PRIVATE_HOME.values() for name in names]
    hidden += [home / ".ssh", home / ".gnupg", Path("/Library/Keychains"), log.directory]
    terminal = Path(os.ttyname(0)) if os.isatty(0) else None
    access = SeatbeltAccess(read_only, writable, [*read_only, *pi_read_only], hidden, temp, hook, SERVICES, terminal,
                            codex_home=harness_state if harness == "codex" else None)

    env = {key: os.environ[key] for key in LOCAL_ENV if key in os.environ}
    proxy = f"http://127.0.0.1:{port}"
    for key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
        env[key] = env[key.lower()] = proxy
    path = _paths(mounts, shell_path)
    env.update(HOME=str(home), TMPDIR=str(temp), SHELL="/bin/bash", PATH=str(hook_bin) + os.pathsep + path,
               XDG_CACHE_HOME=str(cache / "xdg"), npm_config_cache=str(cache / "npm"), UV_CACHE_DIR=str(cache / "uv"),
               CARGO_HOME=str(cache / "cargo"), UV_LINK_MODE="copy",
               AQT_ACTIVITY_HOOK_SOCKET=str(hook), AQT_AGENT_SESSION=log.directory.name,
               AQT_SESSION_ID=log.directory.name, AQT_EGRESS_SESSION=log.directory.name,
               DISABLE_AUTOUPDATER="1", NODE_USE_ENV_PROXY="1", GIT_CONFIG_GLOBAL="/dev/null",
               GIT_CONFIG_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0", GIT_CONFIG_COUNT="2",
               GIT_CONFIG_KEY_0="credential.helper", GIT_CONFIG_VALUE_0="",
               GIT_CONFIG_KEY_1="commit.gpgSign", GIT_CONFIG_VALUE_1="false")
    env.update(dict.fromkeys(CA_VARIABLES, str(bundle)))
    if harness == "codex":
        env["CODEX_HOME"] = str(harness_state)
    elif harness == "pi":
        env.update(PI_CODING_AGENT_DIR=str(harness_state), AQT_PI_EXPLICIT="1", PI_SKIP_VERSION_CHECK="1",
                   NODE_EXTRA_CA_CERTS=str(bundle))
    else:
        # Claude Code otherwise tries to create its own folder in the shared /tmp.
        env["CLAUDE_CODE_TMPDIR"] = str(temp)

    mounts.notes.extend(["local_sockets_inside", "no_ssh_or_git_login",
                         {"code": "macos_lan_same_port",
                          "text": "The box can reach another program listening on one of this Mac's IPv4 network "
                                  "addresses at the same port number as AQT's recorder."},
                         {"code": "files_checked_every_n", "args": {"n": int(RUNNING_RESCAN)}},
                         "cache_dependencies_checked_at_start_end"])
    return command, access, env, mounts, version


def claude_sign_in(log: SessionLog, env: dict, mounts: Mounts) -> None:
    """The box sign-in saved in the Keychain, read here, outside the box, right before the start: it goes into the
    boxed Claude Code's environment only (in memory), and the session log writes [hidden] wherever it would appear."""
    from .claude_login import VARIABLE, read

    try:
        token = read()
    except ActivityProblem as error:
        problem = words(error.code)
        print(problem["message"], problem["message_de"], sep="\n", file=sys.stderr, flush=True)
        return
    if token:
        log.hide(token)
        env[VARIABLE] = token
        mounts.notes.append("claude_box_login")


class Files:
    def __init__(self, log: SessionLog, roots: dict, coverage: dict):
        self.log, self.roots, self.coverage = log, roots, coverage
        self.before = self.running = None
        self.visible = {}

    async def scan(self, phase: str, *, t: str | None = None) -> None:
        fresh, complete = await asyncio.to_thread(manifest, self.roots, interim=phase == "rescan")
        if phase == "start" and complete:
            self.before, self.running = fresh, interim_baseline(fresh, self.roots)
            return
        if not complete:
            level = "off" if phase == "start" else "sampled"
            if self.coverage["files"] == "all":
                self.coverage["files"] = level
                if phase != "start":
                    self.failed(phase)
            return
        earlier = self.running if phase == "rescan" else self.before
        if earlier is None:
            return
        changed = {}
        for row in file_changes(earlier, fresh, self.roots):
            key = row["root"], row["path"]
            if key in self.visible:
                seq, old = self.visible[key]
                if old != row:
                    self.log.update(seq, t=t or stamp(), **row)
            else:
                seq = self.log.emit("file", t=t or stamp(), **row)
            changed[key] = seq, row
        for key in self.visible.keys() - changed.keys():
            self.log.update(self.visible[key][0], reverted=True)
        self.visible = changed

    def failed(self, phase: str) -> None:
        self.log.emit("session", what="source-off", detail_code="file_snapshot_failed", detail_args={"phase": phase})


async def observe(log, project, harness, control, markers, root, proxy_listener, hook_listener, cleanup) -> int:
    from aqt_egress.attribution import MacBox
    from aqt_egress.box import SEATBELT_GATE, BoxProcess
    from aqt_egress.proxy import Egress, host_addresses, make_master, serve_listeners
    from aqt_egress.settings import Settings
    from .activity_box import RUNNING_RESCAN, Connections

    port = proxy_listener.getsockname()[1]
    command, access, env, mounts, version = prepare(
        log, project, harness, root / "tmp", Path(hook_listener.getsockname()), markers[1], port)
    if harness == "claude":
        claude_sign_in(log, env, mounts)
    coverage = {"programs": "sampled", "connections": "all", "files": "all"}
    files = Files(log, mounts.roots(), coverage)
    reports = ToolReports(log)
    addon = Egress(session=log.directory.name, session_record=None, writer=Connections(log, via="recorder"),
                   settings=Settings(excerpt_chars=0), key=os.urandom(32),
                   own_addresses=await asyncio.to_thread(host_addresses), passthrough_tls=True)
    master = make_master(platform.ensure_private_dir(log.directory / "proxy"), addon)
    proxy_task = asyncio.create_task(master.run())
    box = members = programs = start_record = scan_task = counter_task = None
    servers = []
    reason = "tracer_lost"
    result = None

    async def rescan():
        while True:
            await asyncio.sleep(RUNNING_RESCAN)
            level = coverage["files"]
            await files.scan("rescan")
            if coverage["files"] != level:
                log.save({**log.metadata(), "coverage": coverage})
            reports.link()
            addon.refresh_addresses(await asyncio.to_thread(host_addresses))

    async def read_counter():
        while counter.total is not None:
            await asyncio.sleep(PID_READ_SECONDS)
            counter.read()

    try:
        if control.stopped_at is not None:
            raise ActivityProblem("activity_start")
        counter = PidCounter()
        counter_task = asyncio.create_task(read_counter())
        box = BoxProcess(command, project=project, public={}, env=env, port=port,
                         profile_path=log.directory / "box.sb", seatbelt_access=access)
        deadline = time.monotonic() + 4
        while True:
            argv = platform.process_cmdline(box.init_pid) or []
            if argv[3:4] == [SEATBELT_GATE]:
                root_info = platform.process_info(box.init_pid)
                if root_info is not None and root_info.start_time is not None:
                    break
            if box.process.poll() is not None or time.monotonic() >= deadline:
                raise ActivityProblem("activity_box_unavailable")
            await asyncio.sleep(0.01)
        # sandbox-exec has exec'd the waiting shell, so the profile is active
        # even when the private membership API can no longer identify it.
        members = session_members(markers, root_info, log.directory.name)
        guard = cleanup.enter_context(watchdog(members, markers, root_info, log.directory.name, log.launcher_fd,
                                               root, control_address(log.directory.name), system_env()))
        programs = Programs(log, members, root_info, SEATBELT_GATE, counter)
        addon.attribute = MacBox(box.init_pid).attribute
        servers.extend(await serve_listeners(master, addon, {"proxy": proxy_listener}))
        servers.append(await serve_hooks(hook_listener, log.directory, on_hook=reports.hook, allow_peer=members.peer))
        await files.scan("start")
        if control.stopped_at is not None:
            raise ActivityProblem("activity_start")
        start_record = await asyncio.to_thread(log.start, {
            "id": log.directory.name, "project": str(project), "harness": harness, "harness_version": version,
            "platform": "macos", "contained": True, "services": list(access.services),
            "membership": members.mode, "programs_sample": programs.measurement(),
            "started": stamp(), "ended": None, "state": "running", "observed": "partial",
            "coverage": coverage, "grants": mounts.grants(), "notes": mounts.notes,
            "counts": dict.fromkeys(coverage, 0), "end_reason": None,
        })
        if coverage["files"] == "off":
            files.failed("start")
        # Include the time from release through the first running sample in the measured gap.
        programs.sample()
        if control.stopped_at is not None:
            raise ActivityProblem("activity_start")
        box.release()
        control.reply(ready=True)
        scan_task = asyncio.create_task(rescan())
        while control.poll_box(box.process) is None:
            if guard.poll() is not None:
                break
            if proxy_task.done():
                coverage["connections"] = "off"
                log.emit("session", what="source-off", detail_code="network_recorder_lost", detail_args={})
                break
            await asyncio.to_thread(programs.sample, POLL_SECONDS)
            log.save({**log.metadata(), "programs_sample": programs.measurement()})
        result = box.process.poll()
        if result is not None:
            reason = "stopped" if control.stopped_at is not None else "harness_exited"
            programs.sample()
    finally:
        if box:
            box.kill()
        if members:
            await asyncio.to_thread(members.reap)
        ended = stamp()
        if counter_task:
            counter_task.cancel()
            await asyncio.gather(counter_task, return_exceptions=True)
        if programs:
            counter.read()
            programs.finish(ended, result)
            programs.close()
        if scan_task:
            scan_task.cancel()
            await asyncio.gather(scan_task, return_exceptions=True)
        reports.sealed = True
        for server in servers:
            server.close()
        for _ in range(10):
            if not addon.conns:
                break
            await asyncio.sleep(0.025)
        if coverage["connections"] == "all" and (addon.counts["hook_errors"] or addon.conns):
            coverage["connections"] = "sampled"
        master.shutdown()
        proxy_task.cancel()
        await asyncio.gather(proxy_task, return_exceptions=True)
        if log.header.is_file():
            await files.scan("end", t=ended)
            reports.link()
            log.save({**log.metadata(), "programs_sample": programs.measurement(final=True)})
            log.finish("lost" if reason == "tracer_lost" else "ended", reason, ended, coverage,
                       start_record=start_record)
    return result if reason == "harness_exited" else int(reason != "stopped")


def run(log: SessionLog, project: Path, harness: str, startup: socket.socket, terminal) -> int:
    from aqt_egress.run import host_listener
    from .activity_box import Control

    check_tools()
    with tempfile.TemporaryDirectory(prefix="aqta-", dir="/private/tmp") as runtime, \
            control_listener(log.directory.name) as listener, socket.socket(socket.AF_UNIX) as hook:
        root = Path(runtime)
        temp = root / "tmp"
        temp.mkdir(mode=0o700)
        markers = temp / secrets.token_hex(8), temp / secrets.token_hex(8)
        for marker in markers:
            marker.touch(mode=0o600)
        hook.bind(str(root / "hook.sock"))
        hook.listen()
        control = Control(listener, startup, terminal)
        _, sockets = host_listener()
        with sockets["proxy"] as proxy, ExitStack() as cleanup:
            try:
                return asyncio.run(observe(log, project, harness, control, markers, root, proxy, hook, cleanup))
            finally:
                log.clear_runtime()
                (log.directory / "Start.command").unlink(missing_ok=True)
