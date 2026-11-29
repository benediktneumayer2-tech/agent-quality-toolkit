"""Opt in to observing Claude Code and Codex started from a terminal."""

from __future__ import annotations

import json
import os
import shlex
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

from aqt_evidence import platform, state_dir

from .activity import ActivityProblem
from .config import replace_text

HARNESSES = ("claude", "codex")
BEGIN = b"# >>> AQT observe every start >>>"
END = b"# <<< AQT observe every start <<<"


def wrapper_dir() -> Path:
    return state_dir().resolve() / "observe-every-start" / "bin"


def _manifest() -> Path:
    return wrapper_dir().parent / "shell-files.json"


def _shell() -> str:
    return Path(os.environ.get("SHELL") or "/bin/bash").name


def observe_status() -> dict:
    try:
        changed = [step["path"] for step in json.loads(_manifest().read_bytes())["files"]]
    except FileNotFoundError:
        changed = []
    return {"on": bool(changed), "harnesses": list(HARNESSES), "folder": str(wrapper_dir()), "changed": changed}


def launcher() -> list[str]:
    image = os.environ.get("APPIMAGE") if getattr(sys, "frozen", False) else None
    command = [image, "--cli"] if image else [sys.executable]
    return [*command, "-m", "aqt_ui.activity_box"]


def _rc_files() -> list[Path]:
    home = Path.home()
    if _shell() == "bash":
        login = next((home / name for name in (".bash_profile", ".bash_login", ".profile")
                      if (home / name).is_file()), home / ".profile")
        files = (home / ".bashrc", login)
    elif _shell() == "zsh":
        dot = Path(os.environ.get("ZDOTDIR") or home)
        files = (dot / ".zprofile", dot / ".zshrc")
    else:
        config_home = Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config")
        files = (config_home / "fish" / "config.fish",)
    return list(dict.fromkeys(p.resolve() for p in files))


def _block() -> bytes:
    path = shlex.quote(str(wrapper_dir()))
    if _shell() == "fish":
        command = f'if test "$PATH[1]" != {path}\n    set -gx PATH {path} $PATH\nend'
    else:
        command = f'case "$PATH" in\n    {path}:*) ;;\n    *) export PATH={path}:"$PATH" ;;\nesac'
    return b"\n" + BEGIN + b"\n" + command.encode() + b"\n" + END + b"\n"


def _replace(path: Path, content: bytes, mode: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        temp = Path(handle.name)
        try:
            handle.write(content)
            os.fchmod(handle.fileno(), mode)
            handle.close()
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def _restore(manifest: Path) -> None:
    plan = json.loads(manifest.read_bytes())
    block = plan["block"].encode()
    pending = []
    for step in plan["files"]:
        path = Path(step["path"])
        if not path.is_file():
            continue
        content = path.read_bytes()
        if block not in content:
            if BEGIN in content or END in content:
                raise ActivityProblem("activity_observe_edited", 409)
            continue
        backup = Path(step["backup"]).read_bytes()
        remaining = backup if content == backup + block else content.replace(block, b"", 1)
        current_mode = stat.S_IMODE(path.stat().st_mode)
        pending.append((path, remaining, current_mode, step["existed"]))
    for path, remaining, mode, existed in pending:
        if remaining or existed:
            _replace(path, remaining, mode)
        else:
            path.unlink()
    manifest.unlink()


def _enable(manifest: Path) -> None:
    block = _block()
    plan = []
    for index, path in enumerate(_rc_files()):
        existed = path.is_file()
        content = path.read_bytes() if existed else b""
        if BEGIN in content or END in content:
            raise ActivityProblem("activity_observe_edited", 409)
        mode = stat.S_IMODE(path.stat().st_mode) if existed else 0o600
        backup = manifest.parent / f"shell-file-{index}.bak"
        _replace(backup, content, 0o600)
        plan.append((path, existed, content, mode, backup))
    bin_dir = platform.ensure_private_dir(wrapper_dir())
    for harness in HARNESSES:
        command = shlex.join([*launcher(), "--wrapped", harness])
        _replace(bin_dir / harness, f'#!/bin/sh\nexec {command} "$@"\n'.encode(), 0o700)
    info = {"block": block.decode(),
            "files": [dict(path=str(path), existed=existed, backup=str(backup)) for path, existed, _, _, backup in plan]}
    replace_text(manifest, json.dumps(info) + "\n")
    try:
        for path, _, content, mode, _ in plan:
            _replace(path, content + block, mode)
    except OSError:
        _restore(manifest)
        raise


def set_observe(body: dict) -> dict:
    on = body.get("on")
    if not isinstance(on, bool):
        raise ActivityProblem("activity_observe_input", 400)
    if on and (not platform.IS_LINUX or _shell() not in ("bash", "zsh", "fish")):
        raise ActivityProblem("activity_observe_shell", 501)
    manifest = _manifest()
    platform.ensure_private_dir(manifest.parent)
    fd = platform.open_nofollow(manifest.with_suffix(".lock"), os.O_RDWR | os.O_CREAT)
    try:
        platform.lock(fd)
        if on and not manifest.is_file():
            _enable(manifest)
        if not on and manifest.is_file():
            _restore(manifest)
        status = observe_status()
    except OSError:
        raise ActivityProblem("activity_observe_write") from None
    finally:
        os.close(fd)
    return {"ok": True, "on": status["on"], "folder": status["folder"], "changed": status["changed"]}


def without_wrappers(path: str) -> str:
    entries = [entry for entry in path.split(os.pathsep) if entry != str(wrapper_dir())]
    return os.pathsep.join(entries)


def terminal_path() -> str:
    inherited = os.environ.get("PATH", os.defpath)
    shell = os.environ.get("SHELL")
    if shell and Path(shell).name in ("bash", "zsh", "fish"):
        from .activity import system_env

        try:
            result = subprocess.run(
                [shell, "-ic", 'printf "\\036%s\\037" "$PATH"'], env=system_env(),
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, timeout=4)
            if b"\x1e" in result.stdout and b"\x1f" in result.stdout:
                return without_wrappers(os.fsdecode(result.stdout.rsplit(b"\x1e", 1)[1].split(b"\x1f", 1)[0]))
        except (OSError, subprocess.TimeoutExpired):
            pass
    return without_wrappers(inherited)
