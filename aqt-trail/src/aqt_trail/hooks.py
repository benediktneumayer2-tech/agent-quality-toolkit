"""Record live tool hooks and refuse Codex calls that name AQT's files."""

from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path

from aqt_evidence import new_id, platform

from .config import load_config
from .importers import hook_session, to_records

CODEX_HOOK = "aqt trail hook codex"
REFUSED = "refused: named AQT's files"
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


def hook_records(payload: dict, raw: bytes, *, excerpt_chars: int, activity_session: str | None = None,
                 observed_session: str | None = None) -> tuple[list[dict], str | None]:
    refusal = codex_refusal(payload) if payload["harness"] == "codex" else None
    session = hook_session(payload, raw, excerpt_chars=0 if refusal else excerpt_chars, refusal=refusal)
    records, _ = to_records(session)
    for record in records:
        record["id"] = new_id()
        if observed_session:
            record["data"]["reported_from"] = {"kind": "inside_session", "session": observed_session}
        if activity_session:
            record["data"]["activity_session"] = activity_session
    return records, refusal


def codex_deny() -> str:
    return json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse", "permissionDecision": "deny",
        "permissionDecisionReason": "AQT refused and recorded this tool call because it named AQT's files.",
    }})
