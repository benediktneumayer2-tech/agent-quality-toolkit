"""The pi executable, installation and profile used by Activity launchers."""

from __future__ import annotations

import json
import os
import re
import shutil
import sys
from pathlib import Path

from aqt_trail.hooks import PI_EXTENSION, pi_agent_dir, pi_executable

from .activity import ActivityProblem

READ_ONLY = ("extensions", "settings.json", "trust.json", "models.json", "mcp.json")
PACKAGES = ("@earendil-works/pi-coding-agent", "@mariozechner/pi-coding-agent")


def runtime(binary: Path, path: str) -> tuple[list[str], list[Path], str | None]:
    """Resolve npm's JS entry, including installations with hoisted dependencies."""
    real = binary.resolve()
    packages = [parent for parent in real.parents if parent.name == "pi-coding-agent"]
    # The Windows npm shim is next to node_modules. The managed installer
    # keeps each release's packages next to its versioned metadata.
    roots = [binary.parent.parent if binary.parent.name == ".bin" else binary.parent / "node_modules"]
    managed = None
    if not packages:
        install = real.parent.parent / "install"
        try:
            version = (install / "current-version").read_text(encoding="utf-8").strip()
        except OSError:
            version = ""
        if re.fullmatch(r"[0-9][0-9A-Za-z._+-]*", version):
            roots.insert(0, install / "releases" / version / "node_modules")
            if os.name == "nt":
                home = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
                managed = home / "pi-node" / "current" / "node.exe"
            else:
                home = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
                managed = home / "pi-node" / "current" / "bin" / "node"
        packages = [root / name for root in roots for name in PACKAGES]
    for package in packages:
        try:
            data = json.loads((package / "package.json").read_bytes())
            entry = (package / data["bin"]["pi"]).resolve()
            if not entry.is_relative_to(package.resolve()) or not entry.is_file():
                continue
        except (OSError, ValueError, KeyError, TypeError):
            continue
        adjacent_node = binary.with_name("node.exe")
        node = next((str(candidate) for candidate in (managed, adjacent_node) if candidate and candidate.is_file()), None)
        if node is None:
            folders = [Path(folder.strip('"')) for folder in path.split(os.pathsep)]
            node = next((found for folder in folders if folder.is_absolute()
                         and (found := shutil.which(str(folder / "node")))), None)
        if node is None:
            raise ActivityProblem("activity_pi_node")
        node = Path(node).resolve()
        dependencies = next((p for p in package.resolve().parents if p.name == "node_modules"), package.resolve())
        return [str(node), str(entry)], [node, dependencies], data.get("version")
    # A native or standalone launcher can supply its own runtime.
    return [str(real)], [real], None


def boxed_command(binary: Path, path: str, mounts, extension: Path) -> tuple[list[str], str | None]:
    command, paths, version = runtime(binary, path)
    for item in paths:
        mounts.add(item, item, "read", "harness_program")
    return [*command, "-e", str(extension)], version


def unobserved_env() -> dict[str, str]:
    if getattr(sys, "frozen", False):
        command = [sys.executable]
    else:
        command = [sys.executable, "-m", "aqt_cli.cli"]
    return {"AQT_PI_EXPLICIT": "1", "AQT_PI_COMMAND": json.dumps(command)}


def git_bash(env: dict, project: Path) -> bool:
    try:
        settings = json.loads((pi_agent_dir(project, env) / "settings.json").read_bytes())
        if isinstance(settings, dict) and (shell := settings.get("shellPath")) and Path(shell).is_file():
            return True
    except (OSError, TypeError, ValueError):
        pass
    if any((Path(env[key]) / "Git" / "bin" / "bash.exe").is_file()
           for key in ("PROGRAMFILES", "PROGRAMFILES(X86)") if env.get(key)):
        return True
    path = env.get("PATH", os.defpath)
    if git := shutil.which("git", path=path):
        if any((folder / "bin" / "bash.exe").is_file() for folder in Path(git).parents[:3]):
            return True
    return shutil.which("bash.exe", path=path) is not None
