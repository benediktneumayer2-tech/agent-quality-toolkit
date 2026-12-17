"""Record live tool hooks and refuse calls that name AQT's files."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import shutil
from pathlib import Path

from aqt_evidence import new_id, platform

from .config import load_config
from .importers import hook_session, to_records

CODEX_HOOK = "aqt trail hook codex"
PI_EXTENSION = Path(__file__).with_name("aqt-pi.js")
PI_EXTENSION_MARKER = "// AQT's pi extension.\n"
REFUSED = "refused: named AQT's files"
REFUSAL_REASON = "AQT refused this tool call because it named AQT's files."
TRAIL_REPORT_FAILED = "AQT could not write the hook report to the trail."
RELAY_REPORT_FAILED = "AQT could not reach the tool hook relay."
PATCH_PATH_PREFIXES = ("*** Add File: ", "*** Update File: ", "*** Delete File: ", "*** Move to: ")


def protected_paths(*, quarantine: bool, trail: bool, sensei: bool):
    """The Claude deny rules' read paths (including scope) and edit directories."""
    state = platform.state_dir()
    reads = []
    edits = [state, platform.config_dir()]
    if quarantine:
        from aqt_quarantine.config import load_config as load_quarantine
        try:
            directory = load_quarantine().state_dir
        except Exception:  # noqa: BLE001 - a broken config is reported by the quarantine check
            directory = state / "quarantine"
        reads.append((directory, True))
        edits.append(directory)
    if trail:
        directory = load_config().state
        reads.append((directory / "keys", True))
        edits.append(directory)
    if sensei:
        from aqt_sensei.config import Paths
        reads.append((Paths.default().token_file, False))
    folders = []
    for path in edits:
        path = Path(os.path.abspath(path))
        if not any(path.is_relative_to(folder) for folder in folders):
            folders.append(path)
    return reads, folders


def patch_paths(tool_input, cwd: str) -> tuple[Path, ...]:
    patch = tool_input.get("command") if isinstance(tool_input, dict) else None
    if not isinstance(patch, str):
        return ()
    return tuple(dict.fromkeys(
        Path(os.path.abspath(Path(cwd) / line[len(prefix):]))
        for line in patch.splitlines() for prefix in PATCH_PATH_PREFIXES
        if line.startswith(prefix) and len(line) > len(prefix)
    ))


def codex_refusal(payload: dict) -> str | None:
    if payload["hook_event_name"] != "PreToolUse":
        return None
    reads, edits = protected_paths(
        quarantine=importlib.util.find_spec("aqt_quarantine") is not None, trail=True,
        sensei=importlib.util.find_spec("aqt_sensei") is not None,
    )
    protected = [(Path(os.path.abspath(path)), tree) for path, tree in reads] + [(path, True) for path in edits]
    tool_input = payload.get("tool_input")
    if payload.get("tool_name") == "apply_patch":
        paths = patch_paths(tool_input, payload.get("cwd") or "")
        if any(path == target or (tree and path.is_relative_to(target))
               for path in paths for target, tree in protected):
            return REFUSED
        return None

    # Bash supplies command text. For other local tools, check their argument values.
    command = tool_input.get("command") if payload.get("tool_name") == "Bash" and isinstance(tool_input, dict) else None
    text = command if isinstance(command, str) else json.dumps(tool_input, ensure_ascii=False)
    home = Path.home()
    for target, _ in protected:
        if str(target) in text:
            return REFUSED
        if target.is_relative_to(home):
            relative = target.relative_to(home).as_posix()
            if any(f"{prefix}/{relative}" in text for prefix in ("~", "$HOME", "${HOME}")):
                return REFUSED
    return None


def pi_agent_dir(cwd: Path, env=os.environ) -> Path:
    return (cwd / Path(env.get("PI_CODING_AGENT_DIR") or Path.home() / ".pi" / "agent").expanduser()).resolve()


def pi_executable(path: str | None = None) -> str | None:
    home = Path.home()
    path = os.environ.get("PATH", os.defpath) if path is None else path
    folders = [Path(folder.strip('"')) for folder in path.split(os.pathsep)]
    folders.extend((home / ".local/bin", home / ".npm-global/bin", home / ".pi/agent/bin"))
    if platform.IS_WINDOWS and (appdata := os.environ.get("APPDATA")):
        folders.append(Path(appdata) / "npm")
    return next((found for folder in folders if folder.is_absolute() and (found := shutil.which(str(folder / "pi")))), None)


def pi_refusal(payload: dict) -> str | None:
    tool, args = payload.get("tool_name"), payload.get("tool_input")
    if tool not in ("read", "edit", "write", "bash") or not isinstance(args, dict):
        return None
    reads, edits = protected_paths(
        quarantine=importlib.util.find_spec("aqt_quarantine") is not None, trail=True,
        sensei=importlib.util.find_spec("aqt_sensei") is not None,
    )
    targets = reads if tool == "read" else [(path, True) for path in edits]
    cwd = Path(payload.get("cwd") or "").resolve()
    if tool == "bash":
        command = args.get("command")
        if not isinstance(command, str):
            return None
        text = os.path.normcase(command).replace("\\", "/")
        for path, _ in [*reads, *targets]:
            path = path.absolute()
            names = [path.as_posix()]
            if path.is_relative_to(Path.home()):
                relative = path.relative_to(Path.home()).as_posix()
                names.extend(f"{prefix}/{relative}" for prefix in ("~", "$HOME", "${HOME}", "%USERPROFILE%"))
            if path.is_relative_to(cwd):
                names.append(path.relative_to(cwd).as_posix())
            if any(os.path.normcase(name).replace("\\", "/") in text for name in names):
                return REFUSED
        return None
    path = args.get("path")
    if not isinstance(path, str) or not path:
        return None
    # pi accepts an @ prefix and expands ~ before resolving against its cwd.
    raw = Path(os.path.abspath(cwd / Path(path.removeprefix("@")).expanduser()))
    paths = (raw, raw.resolve())
    for path, tree in targets:
        for target in (path.absolute(), path.resolve()):
            if any(value == target or (tree and value.is_relative_to(target)) for value in paths):
                return REFUSED
    return None


def hook_records(payload: dict, raw: bytes, *, excerpt_chars: int, activity_session: str | None = None,
                 observed_session: str | None = None) -> tuple[list[dict], str | None]:
    refusal = codex_refusal(payload) if payload["harness"] == "codex" else None
    if payload["harness"] == "pi":
        if payload["hook_event_name"] == "ToolPolicy":
            return [], pi_refusal(payload)
        if payload["hook_event_name"] == "PostToolUse" and payload.get("refused") is True:
            refusal = REFUSED
    session = hook_session(payload, raw, excerpt_chars=0 if refusal else excerpt_chars, refusal=refusal)
    records, _ = to_records(session)
    for record in records:
        record["id"] = new_id()
        if observed_session:
            record["data"]["reported_from"] = {"kind": "inside_session", "session": observed_session}
        if activity_session:
            record["data"]["activity_session"] = activity_session
    return records, refusal


def hook_warning(payload: dict, message: str, *, session: str | None = None) -> str:
    """Claim the first recording warning across separate hook invocations."""
    harness = payload["harness"]
    session = session or payload.get("session_id")
    if not message or harness == "pi" or not isinstance(session, str) or not session:
        return message  # The pi extension has its own in-process session state.
    key = hashlib.sha256(f"{harness}\0{session}".encode("utf-8", "surrogatepass")).hexdigest()
    runtime = platform.runtime_base()
    for base in (runtime, platform.state_dir()):
        if base is None:
            continue
        try:
            directory = platform.ensure_private_dir(base / "aqt-hook-warnings")
            os.close(platform.open_nofollow(directory / key, os.O_WRONLY | os.O_CREAT | os.O_EXCL))
        except FileExistsError:
            return ""
        except OSError:
            continue
        return message
    return message


def hook_reply(payload: dict, refusal: str | None, warning: str = "") -> dict:
    """Encode the policy and any recording warning in the harness's normal reply."""
    result = {"exit": 0, "stdout": "", "stderr": ""}
    if payload["harness"] == "pi":
        if refusal and payload["hook_event_name"] == "ToolPolicy":
            result["stdout"] = "refuse"
        if warning:
            result["warning"] = warning
        return result
    if warning and payload["harness"] == "claude-code" and payload["hook_event_name"] == "SessionEnd":
        # Claude discards SessionEnd JSON. Exit 2 displays stderr and cannot block shutdown.
        return {"exit": 2, "stdout": "", "stderr": warning + "\n"}
    output = {"systemMessage": warning} if warning else {}
    if refusal and payload["harness"] == "codex":
        output["hookSpecificOutput"] = {
            "hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": REFUSAL_REASON,
        }
    if output:
        result["stdout"] = json.dumps(output)
    return result
