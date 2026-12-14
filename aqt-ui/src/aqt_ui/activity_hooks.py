"""Allow the box's AQT hooks to use the launcher-side recorder and quarantine."""

from __future__ import annotations

import asyncio
import importlib.util
import json
import os
import shlex
import socket
import sys
import sysconfig
from pathlib import Path

from aqt_evidence import open_sink, platform
from aqt_evidence.sink import SinkError

BOX_DIR = Path("/run/aqt-activity")
PORT_FILE = BOX_DIR / "hook-port"
HOOK_BIN = BOX_DIR / "bin"
MAX_REQUEST = 16 * 1024 * 1024
UNAVAILABLE = "AQT could not run the hook. AQT konnte den Hook nicht ausführen."


def codex_hook_args(launcher: list[str]) -> list[str]:
    from aqt_trail.importers import CODEX_HOOK_EVENTS

    # Command-line hooks are present even when the project folder is untrusted.
    command = json.dumps(shlex.join([*launcher, "hook", "codex", "--activity"]), ensure_ascii=False)
    args = []
    for event in CODEX_HOOK_EVENTS:
        args += ["-c", f"hooks.{event}=[{{hooks=[{{type=\"command\", command={command}}}]}}]"]
    return args


def bind_commands(mounts, directory: Path) -> Path | None:
    try:
        from aqt_cli.checks import NAMES, bundled_hook_launcher
    except ImportError:  # standalone aqt-ui, without the toolkit CLI
        return None
    from aqt_trail.config import load_config

    def bind(source: Path, target: Path) -> None:
        mounts.add(source.resolve(), target, "read", "aqt_parts")

    # The CLI, including the change hook, runs inside the box. Bind its
    # runtime read-only even when the connected project contains its sources.
    if getattr(sys, "frozen", False):
        runtime = BOX_DIR / "runtime"
        bind(Path(sys.executable).parent, runtime)
        python = [str(runtime / "aqt")]
        cli = python
    else:
        prefix = Path(sys.base_prefix)
        if not prefix.is_relative_to("/usr"):
            bind(prefix, prefix)
        packages = BOX_DIR / "packages"
        dependencies = BOX_DIR / "dependencies"
        bind(Path(sysconfig.get_path("purelib")), dependencies)
        for name in ("aqt_cli", "aqt_evidence", "aqt_trail", "aqt_change", "aqt_ui"):
            if spec := importlib.util.find_spec(name):
                bind(Path(spec.origin).parent, packages / name)
        python = ["env", f"PYTHONPATH={packages}:{dependencies}", "PYTHONDONTWRITEBYTECODE=1",
                  str(Path(sys.executable).resolve())]
        cli = [*python, "-m", "aqt_cli.cli"]

    env = []
    trail = load_config()
    if trail.trail_path.is_file():
        view = BOX_DIR / "trail"
        bind(trail.trail_path, view / "trail.jsonl")
        for key in (trail.state / "keys").glob("*.pub"):
            bind(key, view / "keys" / key.name)
        env.append(f"AQT_EVIDENCE={view / 'trail.jsonl'}")
    change_config = Path(os.environ.get("AQT_CHANGE_CONFIG") or platform.config_dir() / "change.toml")
    if change_config.is_file():
        target = BOX_DIR / "change.toml"
        bind(change_config, target)
        env.append(f"AQT_CHANGE_CONFIG={target}")

    port = bind_port(mounts, directory)
    shim = directory / "hook-command"
    write_shim(shim, python, cli, env)
    for name in (*NAMES, "aqt-trail", "aqt-quarantine", "aqt-change"):
        bind(shim, HOOK_BIN / name)
    if stable := bundled_hook_launcher():
        # Existing project hooks can use an absolute launcher (including an
        # AppImage symlink). Cover the link target without modifying ~/.local/bin.
        bind(shim, stable.resolve())
    return port


def bind_port(mounts, directory: Path) -> Path:
    port = directory / "hook-port"
    port.touch(mode=0o600)
    mounts.add(port.resolve(), PORT_FILE, "read", "aqt_parts")
    return port


def write_shim(shim: Path, python: list[str], cli: list[str], env=(), *, standalone: bool = False) -> None:
    fallback = ('tool="$1"; shift; exec ' + shlex.join(python) + ' -m "aqt_${tool}.cli" "$@"\n'
                if standalone else f'exec {shlex.join(["env", *env, *cli])} "$@"\n')
    # Only the Codex hook installed by the box reports here. A trusted folder's
    # copy of the hook may also run, so skip it to avoid recording twice.
    shim.write_text(
        '#!/bin/sh\ncase "${0##*/}" in\n'
        '  aqt-trail) set -- trail "$@" ;;\n'
        '  aqt-quarantine) set -- quarantine "$@" ;;\n'
        '  aqt-change) set -- change "$@" ;;\n'
        'esac\ncase "$*" in\n'
        '  "trail hook codex") exit 0 ;;\n'
        '  "trail hook codex --activity")\n'
        f'    exec {shlex.join([*python, "-m", "aqt_ui.activity_hooks"])} trail hook codex ;;\n'
        '  "trail hook claude-code"|"quarantine hook claude-code"|quarantine\\ released\\ *)\n'
        f'    exec {shlex.join([*python, "-m", "aqt_ui.activity_hooks"])} "$@" ;;\n'
        'esac\n'
        + fallback, encoding="utf-8")
    shim.chmod(0o700)


def hook_input(request: dict, session: str, harness: str = "claude-code") -> dict:
    from aqt_trail.importers import HOOK_ACTIONS, PI_HOOK_EVENTS, hook_payload

    event = hook_payload(request["input"], harness)
    allowed = PI_HOOK_EVENTS if harness == "pi" else (*HOOK_ACTIONS, "PostToolUseFailure")
    if {"op", "record", "type", "action", "actor", "chain"} & event.keys() \
            or event["hook_event_name"] not in allowed:
        raise ValueError("unexpected hook payload")
    if request["argv"][0] == "quarantine" and event["hook_event_name"] not in ("UserPromptSubmit", "PostToolUse"):
        raise ValueError("unknown quarantine hook")
    if harness == "claude-code":
        event["session_id"] = session
    return event


def record_hook(event: dict, session: str) -> tuple[str | None, str]:
    from aqt_trail.hooks import TRAIL_REPORT_FAILED, hook_records

    records, refusal = hook_records(event, json.dumps(event).encode(), excerpt_chars=0, observed_session=session)
    try:
        if records:
            sink = open_sink()
            for record in records:
                sink.append(record)
    except Exception:  # noqa: BLE001 - the hook still needs to return its policy decision
        return refusal, TRAIL_REPORT_FAILED
    return refusal, ""


async def report_hook(event: dict, session: str, *, on_hook=None) -> dict:
    from aqt_trail.hooks import hook_reply, hook_warning
    from .activity_events import stamp

    received_at = stamp()
    refusal, warning = await asyncio.to_thread(record_hook, event, session)
    if on_hook is not None and event["hook_event_name"] != "ToolPolicy":
        try:
            on_hook(event, received_at=received_at, refusal=refusal)
        except Exception:  # noqa: BLE001 - the session journal is also independent of the policy
            journal_warning = "AQT could not write the hook report to the session journal."
            warning = f"{warning} {journal_warning}" if warning else journal_warning
    return hook_reply(event, refusal, hook_warning(event, warning, session=session))


async def serve_hooks(listener: socket.socket, directory: Path, *, on_hook=None, allow_peer=None) -> asyncio.Server:
    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        result = {"exit": 2, "stdout": "", "stderr": UNAVAILABLE}
        try:
            if allow_peer is not None and not allow_peer(writer.get_extra_info("socket")):
                return
            request = json.loads(await asyncio.wait_for(reader.readline(), 5))
            if not isinstance(request, dict) or request.keys() != {"argv", "input"}:
                raise ValueError("expected a hook request")
            argv = request["argv"]
            if argv in (["trail", "hook", "claude-code"], ["trail", "hook", "codex"], ["trail", "hook", "pi"]):
                if argv[2] in ("codex", "pi"):
                    result["exit"] = 1  # Exit 2 would deny the tool on invalid input.
                event = hook_input(request, directory.name, argv[2])
                result = await report_hook(event, directory.name, on_hook=on_hook)
                return
            if argv == ["quarantine", "hook", "claude-code"]:
                event = hook_input(request, directory.name)
                data = json.dumps(event).encode()
            elif isinstance(argv, list) and argv[:2] == ["quarantine", "released"] and len(argv) == 3:
                from aqt_quarantine.store import CASE_RE
                if not isinstance(argv[2], str) or not CASE_RE.fullmatch(argv[2]):
                    raise ValueError("invalid case")
                data = b""
            else:
                raise ValueError("unknown hook")
            # Only these adapters run outside. The box has no access to the
            # recorder socket, signing keys, or unreleased page files.
            process = await asyncio.create_subprocess_exec(
                sys.executable, "-m", "aqt_quarantine.cli", *argv[1:], cwd=directory,
                env=dict(os.environ, AQT_AGENT_SESSION=directory.name, AQT_SESSION_ID=directory.name),
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
            try:
                stdout, stderr = await asyncio.wait_for(process.communicate(data), 20)
                result = {"exit": process.returncode, "stdout": stdout.decode("utf-8", "replace"),
                          "stderr": stderr.decode("utf-8", "replace")}
            finally:
                if process.returncode is None:
                    process.kill()
                    await process.wait()
        except (OSError, SinkError, AttributeError, KeyError, TypeError, ValueError):
            pass
        finally:
            try:
                writer.write(json.dumps(result).encode() + b"\n")
                await writer.drain()
            except OSError:
                pass
            finally:
                writer.close()
                await writer.wait_closed()

    server = asyncio.start_unix_server if platform.IS_MACOS and listener.family == socket.AF_UNIX else asyncio.start_server
    return await server(handle, sock=listener, limit=MAX_REQUEST)


def main() -> int:
    argv = sys.argv[1:]
    failure = 1 if argv == ["trail", "hook", "codex"] else 2
    try:
        data = sys.stdin.buffer.read(MAX_REQUEST).decode("utf-8") if argv[1:2] == ["hook"] else ""
        request = json.dumps({"argv": argv, "input": data}, ensure_ascii=False).encode()
        if len(request) >= MAX_REQUEST:
            raise ValueError("hook input is too large")
        with connect_relay() as sock:
            sock.sendall(request + b"\n")
            with sock.makefile("rb") as reply:
                result = json.loads(reply.readline(MAX_REQUEST))
        print(result["stdout"], end="")
        print(result["stderr"], end="", file=sys.stderr)
        return 1 if failure == 1 and result["exit"] else result["exit"]
    except (OSError, ValueError, KeyError):
        print(UNAVAILABLE, file=sys.stderr)
        return failure


def connect_relay() -> socket.socket:
    if hook_socket := os.environ.get("AQT_ACTIVITY_HOOK_SOCKET"):
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            sock.settimeout(25)
            sock.connect(hook_socket)
            return sock
        except BaseException:
            sock.close()
            raise
    return socket.create_connection(("127.0.0.1", int(PORT_FILE.read_text())), timeout=25)


if __name__ == "__main__":
    sys.exit(main())
