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

from aqt_evidence import platform

BOX_DIR = Path("/run/aqt-activity")
PORT_FILE = BOX_DIR / "hook-port"
MAX_REQUEST = 16 * 1024 * 1024
UNAVAILABLE = "AQT could not run the hook. AQT konnte den Hook nicht ausführen."


def bind_commands(args: list[str], read: list[str], directory: Path, home: Path) -> Path | None:
    try:
        from aqt_cli.checks import NAMES, bundled_hook_launcher
    except ImportError:  # standalone aqt-ui, without the toolkit CLI
        return None
    from aqt_trail.config import load_config

    def bind(source: Path, target: Path) -> None:
        args.extend(("--ro-bind", str(source), str(target)))

    # The CLI, including the change hook, runs inside the box. Bind its
    # runtime read-only even when the connected project contains its sources.
    if getattr(sys, "frozen", False):
        runtime = BOX_DIR / "runtime"
        bind(Path(sys.executable).parent, runtime)
        read.append(str(runtime))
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
        read.append(str(view))
    change_config = Path(os.environ.get("AQT_CHANGE_CONFIG") or platform.config_dir() / "change.toml")
    if change_config.is_file():
        target = BOX_DIR / "change.toml"
        bind(change_config, target)
        env.append(f"AQT_CHANGE_CONFIG={target}")
        read.append(str(target))

    port = directory / "hook-port"
    port.touch(mode=0o600)
    bind(port, PORT_FILE)
    shim = directory / "hook-command"
    shim.write_text(
        '#!/bin/sh\ncase "$*" in\n'
        '  "trail hook claude-code"|"quarantine hook claude-code"|quarantine\\ released\\ *)\n'
        f'    exec {shlex.join([*python, "-m", "aqt_ui.activity_hooks"])} "$@" ;;\n'
        'esac\n'
        f'exec {shlex.join(["env", *env, *cli])} "$@"\n', encoding="utf-8")
    shim.chmod(0o700)
    targets = [home / ".local/bin" / name for name in NAMES]
    stable = bundled_hook_launcher()
    if stable and stable not in targets:
        # Both .deb launchers link to the same executable under /usr.
        targets.append(stable.resolve())
    for target in targets:
        bind(shim, target)
        read.append(str(target))
    return port


async def serve_hooks(listener: socket.socket, directory: Path) -> asyncio.Server:
    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        result = {"exit": 2, "stdout": "", "stderr": UNAVAILABLE}
        try:
            request = json.loads(await asyncio.wait_for(reader.readline(), 5))
            argv = request["argv"]
            if argv in (["trail", "hook", "claude-code"], ["quarantine", "hook", "claude-code"]):
                event = json.loads(request["input"])
                event["session_id"] = directory.name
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
            module = "aqt_quarantine.cli" if argv[0] == "quarantine" else "aqt_trail.cli"
            process = await asyncio.create_subprocess_exec(
                sys.executable, "-m", module, *argv[1:], cwd=directory,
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
        except (OSError, AttributeError, KeyError, TypeError, ValueError):
            pass
        finally:
            try:
                writer.write(json.dumps(result).encode() + b"\n")
                await writer.drain()
            except OSError:
                pass
            finally:
                writer.close()

    return await asyncio.start_server(handle, sock=listener, limit=MAX_REQUEST)


def main() -> int:
    try:
        argv = sys.argv[1:]
        data = sys.stdin.buffer.read(MAX_REQUEST).decode("utf-8") if argv[1:2] == ["hook"] else ""
        request = json.dumps({"argv": argv, "input": data}, ensure_ascii=False).encode()
        if len(request) >= MAX_REQUEST:
            raise ValueError("hook input is too large")
        with socket.create_connection(("127.0.0.1", int(PORT_FILE.read_text())), timeout=25) as sock:
            sock.sendall(request + b"\n")
            with sock.makefile("rb") as reply:
                result = json.loads(reply.readline(MAX_REQUEST))
        print(result["stdout"], end="")
        print(result["stderr"], end="", file=sys.stderr)
        return result["exit"]
    except (OSError, ValueError, KeyError):
        print(UNAVAILABLE, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
