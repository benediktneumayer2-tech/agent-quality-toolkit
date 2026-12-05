"""Compare project hook reports with the headers of local Codex session files."""

from __future__ import annotations

import json
import os
import stat
from datetime import datetime
from pathlib import Path

from aqt_evidence import platform

from .trail import TrailIndex, parse_time

MAX_HEADER = 1024 * 1024


def _session_header(path: Path, since: float) -> tuple[str, str, datetime] | None:
    """Return id, cwd and start time from the first line. Leave the transcript alone."""
    try:
        fd = platform.open_nofollow(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0))
        with os.fdopen(fd, "rb") as handle:
            info = os.fstat(handle.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not platform.owned_by_user(info):
                return None
            if info.st_mtime < since:
                return None
            line = handle.readline(MAX_HEADER)
        if not line.endswith(b"\n"):
            return None
        header = json.loads(line)
    except (OSError, ValueError, RecursionError):
        return None
    if not isinstance(header, dict) or header.get("type") != "session_meta":
        return None
    payload = header.get("payload")
    if not isinstance(payload, dict):
        return None
    session_id, cwd = payload.get("id"), payload.get("cwd")
    started = parse_time(header.get("timestamp"))
    if started and isinstance(session_id, str) and session_id and isinstance(cwd, str):
        return session_id, cwd, started
    return None


def _connected_folder(cwd: str, installed: dict[Path, float]) -> Path | None:
    path = Path(cwd)
    if not path.is_absolute():
        return None
    try:
        path = path.resolve()
    except (OSError, RuntimeError, ValueError):
        return None
    return next((folder for folder in (path, *path.parents) if folder in installed), None)


def reporting(installed: dict[Path, float], index: TrailIndex) -> dict[Path, dict]:
    """Report a project's first self-started SessionStart and its latest session without a hook."""
    if not installed:
        return {}
    index.refresh()
    with index.lock:
        reported_ids = index.codex_reported.copy()
        hooks = index.hooks.copy()
    states = {folder: {"state": "waiting"} for folder in installed}
    for row in hooks:
        hook = row["_hook"]
        if hook["harness"] == "codex" and hook["native_id"] and not hook["aqt_session"] and row["action"] == "session.start":
            folder = _connected_folder(hook["cwd"], installed)
            started = parse_time(row["time"])
            if folder and started and started.timestamp() >= installed[folder]:
                states[folder]["state"] = "reported"

    since = min(installed.values())
    latest = {}
    for root, _, names in os.walk(Path.home() / ".codex" / "sessions"):
        for name in names:
            if not name.startswith("rollout-") or not name.endswith(".jsonl"):
                continue
            if header := _session_header(Path(root) / name, since):
                session_id, cwd, started = header
                if session_id.lower() in reported_ids or started.timestamp() <= since:
                    continue
                folder = _connected_folder(cwd, installed)
                if folder and started.timestamp() > installed[folder] and (folder not in latest or started > latest[folder]):
                    latest[folder] = started
    for folder, started in latest.items():
        states[folder]["unreported_at"] = started.isoformat()
    return states
