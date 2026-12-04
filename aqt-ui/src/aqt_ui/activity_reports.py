"""The agent's tool account and its links to independently observed rows."""

from __future__ import annotations

import os
import shlex
from dataclasses import dataclass
from pathlib import Path

from .activity_events import shell_command, stamp

WRITE_TOOLS = {"edit", "write", "multiedit", "notebookedit"}
FILE_TOOLS = WRITE_TOOLS | {"read"}


def _text(value, limit: int) -> str:
    if isinstance(value, str):
        return value[:limit].encode("utf-8", "replace").decode()
    return ""


@dataclass
class ToolCall:
    seq: int
    start: str | None
    end: str | None = None
    command: str | None = None
    paths: tuple[str, ...] = ()


class ToolReports:
    def __init__(self, log):
        self.log = log
        self.calls: dict[str, ToolCall] = {}
        self.sealed = False

    def hook(self, event: dict, *, received_at: str | None = None, refusal: str | None = None) -> None:
        from aqt_trail.hooks import patch_paths
        from aqt_trail.importers import excerpt

        if self.sealed:
            return
        name = event["hook_event_name"]
        call_id = _text(event.get("tool_use_id"), 200)
        tool = _text(event.get("tool_name"), 100)
        if not (call_id and tool and name in ("PreToolUse", "PostToolUse", "PostToolUseFailure")):
            return
        start = name == "PreToolUse"
        response = event.get("tool_response")
        error = name == "PostToolUseFailure" or isinstance(response, dict) and response.get("is_error") is True
        result = "refused" if refusal else None if start else "error" if error else "ok"
        args = event.get("tool_input")
        if not isinstance(args, dict):
            args = {}
        now = received_at or stamp()
        kind = tool.casefold()
        command = _text(args.get("command"), 16_384) if kind == "bash" else None
        cwd = _text(event.get("cwd"), 4096)
        path = None
        write_paths = ()
        if kind in FILE_TOOLS:
            file = _text(args.get("file_path") or args.get("notebook_path"), 4096)
            if file:
                path = os.path.normpath(os.path.join(cwd, file))
                if kind in WRITE_TOOLS:
                    write_paths = (path,)
        elif kind == "apply_patch" and event.get("harness") == "codex":
            write_paths = tuple(str(path) for path in patch_paths(args, cwd))
            path = next(iter(write_paths), None)
        # A report need not repeat edit text, file content, or the tool result.
        description = excerpt(_text(args.get("description"), 200), 160)
        summary = description or (Path(path).name if path else excerpt(command, 160)) or ""
        fields = {"tool": tool}
        if path:
            fields["path"] = path
        if not start or refusal:
            fields.update(ended=now, result=result)
        if refusal:
            command, write_paths = None, ()
        call = self.calls.get(call_id)
        if call is None:
            fields.setdefault("result", None)
            seq = self.log.emit("tool", t=now, call_id=call_id, summary=summary, **fields)
            call = self.calls[call_id] = ToolCall(seq, now if start else None, command=command, paths=write_paths)
        else:
            if summary:
                fields["summary"] = summary
            self.log.update(call.seq, **fields)
            call.command = command or call.command
            call.paths = write_paths or call.paths
        if not start or refusal:
            call.end = now

    def link(self) -> None:
        if not self.calls:
            return
        rows, _ = self.log.read()
        programs = sorted((row for row in rows.values() if row["source"] == "program"), key=lambda row: row["t"])
        files = sorted((row for row in rows.values() if row["source"] == "file" and not row.get("reverted")),
                       key=lambda row: row["t"])
        shells = [(row, _commands(row)) for row in programs if not row.get("aqt_hook")]
        claimed = set()
        matches = {}
        linked: dict[int, str] = {}
        for call_id, call in self.calls.items():
            if call.command:
                candidates = shells if call.start else reversed(shells)
                match = next((row for row, commands in candidates
                              if call.command in commands and row["seq"] not in claimed and
                              (call.start is None or row["t"] >= call.start) and
                              (call.end is None or row["t"] <= call.end)), None)
                if match:
                    claimed.add(match["seq"])
                    matches[match["seq"]] = call_id
            elif call.paths:
                for path in call.paths:
                    row = next((row for row in reversed(files)
                                if os.path.normpath(os.path.join(row["root"], row["path"])) == path
                                and (call.start is None or row["t"] >= call.start)), None)
                    if row:
                        linked[row["seq"]] = call_id

        # The matched shell is the origin. Exec replacements and descendants
        # reached while it was active share the same link.
        by_pid = {}
        for row in programs:
            call_id = matches.get(row["seq"]) or by_pid.get(row["pid"]) or by_pid.get(row.get("ppid"))
            if call_id and not row.get("aqt_hook"):
                linked[row["seq"]] = by_pid[row["pid"]] = call_id
        for row in rows.values():
            if row["source"] == "connection" and (call_id := by_pid.get(row.get("pid"))):
                linked[row["seq"]] = call_id

        for seq, call_id in linked.items():
            if rows[seq].get("tool_call") != call_id:
                self.log.update(seq, tool_call=call_id)
        for seq, row in rows.items():
            if row.get("tool_call") and seq not in linked:
                self.log.update(seq, tool_call=None)
        observed = set(linked.values())
        for call_id, call in self.calls.items():
            unmatched = bool(call.end and (call.command or call.paths) and call_id not in observed)
            if bool(rows[call.seq].get("unmatched")) != unmatched:
                self.log.update(call.seq, unmatched=unmatched)


def _commands(row: dict) -> set[str]:
    command = shell_command(row["exe"], row["argv"])
    if not command:
        return set()
    commands = {command}
    # Claude's Bash tool can source its shell snapshot and pass the requested
    # command as one quoted argument to eval.
    try:
        args = shlex.split(command)
    except ValueError:
        return commands
    commands.update(args[i + 1] for i, arg in enumerate(args[:-1]) if arg == "eval")
    return commands


def hook_report(record: dict) -> dict | None:
    """Small projection of the hook stream. Prompts, edits and tool outputs stay in the trail."""
    if record.get("type") != "trail.import":
        return None
    data = record.get("data") or {}
    source = data.get("source")
    source_format = source.get("format") if isinstance(source, dict) else None
    if source_format not in ("claude-code-hook", "codex-hook"):
        return None
    tool = data.get("tool")
    if not isinstance(tool, dict):
        tool = {}
    agent = (record.get("actor") or {}).get("agent") or {}
    return {"native_id": source.get("session"), "aqt_session": data.get("activity_session"), "cwd": _text(data.get("cwd"), 4096),
            "harness": "codex" if source_format == "codex-hook" else "claude", "observed": bool(data.get("reported_from")),
            "tool": _text(tool.get("name"), 100), "call_id": _text(tool.get("use_id"), 200),
            "version": agent.get("version"), "error": tool.get("is_error") is True}
