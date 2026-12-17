"""The agent's tool account and its links to independently observed rows."""

from __future__ import annotations

import os
import shlex
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path

from .activity_events import shell_command, stamp

WRITE_TOOLS = {"edit", "write", "multiedit", "notebookedit"}
FILE_TOOLS = WRITE_TOOLS | {"read"}
SEEN_SOON = timedelta(seconds=10)   # the next file snapshot after a step (one every 5 s) and the time to take it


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
    failed: bool = False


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
        reported = _text(args.get("command"), 16_384) if kind == "bash" else None
        command = _masked(reported) if reported else None      # kept only as the journal keeps command lines
        cwd = _text(event.get("cwd"), 4096)
        path = None
        write_paths = ()
        if kind in FILE_TOOLS:
            pi = event.get("harness") == "pi"
            file = _text(args.get("path") if pi else args.get("file_path") or args.get("notebook_path"), 4096)
            if file:
                if pi:
                    file = os.path.expanduser(file.removeprefix("@"))
                path = os.path.normpath(os.path.join(cwd, file))
                if kind in WRITE_TOOLS:
                    write_paths = (path,)
        elif kind == "apply_patch" and event.get("harness") == "codex":
            write_paths = tuple(str(path) for path in patch_paths(args, cwd))
            path = next(iter(write_paths), None)
        # A report need not repeat edit text, file content, or the tool result.
        description = excerpt(_text(args.get("description"), 200), 160)
        summary = description or (Path(path).name if path else excerpt(reported, 160)) or ""
        fields = {"tool": tool}
        if parent := _text(event.get("parent_tool_call_id"), 200):
            fields["parent_call_id"] = parent
        if event.get("tool_origin") == "user":
            fields["tool_origin"] = "user"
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
            call.failed = result == "error"
        else:
            if summary:
                fields["summary"] = summary
            self.log.update(call.seq, **fields)
            call.command = None if refusal else command or call.command
            call.paths = () if refusal else write_paths or call.paths
            call.failed = call.failed or result == "error"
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
        commands_of = {row["seq"]: commands for row, commands in shells}
        claimed = set()
        matches: dict[int, str | tuple[str, ...]] = {}
        linked: dict[int, str] = {}
        apart: dict[int, list[str]] = {}         # row -> the steps that could have caused it, when not one alone
        presumed = set()                          # file rows under their step that its time alone cannot show
        causes: dict[int, list[str]] = {}       # file row -> the write steps on its path that began before it was seen
        for call_id, call in self.calls.items():
            if call.command:
                candidates = shells if call.start else reversed(shells)
                match = next((row for row, commands in candidates
                              if call.command in commands and row["seq"] not in claimed and _ran_then(call, row)), None)
                if match:
                    claimed.add(match["seq"])
                    matches[match["seq"]] = call_id
            elif call.paths:
                for path in call.paths:
                    row = next((row for row in reversed(files)
                                if os.path.normpath(os.path.join(row["root"], row["path"])) == path
                                and (call.start is None or row["t"] >= call.start)), None)
                    if row:
                        causes.setdefault(row["seq"], []).append(call_id)
        # Masking can make different commands look the same: a shell that another such step could also have run
        # then stays open, with all of them.
        for seq in matches:
            could = tuple(call_id for call_id, call in self.calls.items()
                          if call.command and call.command in commands_of[seq] and _ran_then(call, rows[seq]))
            if len(could) > 1:
                matches[seq] = could
        # A file row goes under a step only when that step alone could have made the change and did not fail;
        # otherwise it stays apart and names the steps that could have. Time cannot rule a step out: the next file
        # snapshot can come late. So a change noticed well after its step is shown under it as presumed.
        for seq, calls in causes.items():
            if len(calls) == 1 and not self.calls[calls[0]].failed:
                linked[seq] = calls[0]
                if not _seen_soon(self.calls[calls[0]], rows[seq]["t"]):
                    presumed.add(seq)
            else:
                apart[seq] = calls

        # The matched shell is the origin. Exec replacements and descendants
        # reached while it was active share the same link, or stay open with it.
        by_pid = {}
        for row in programs:
            origin = matches.get(row["seq"]) or by_pid.get(row["pid"]) or by_pid.get(row.get("ppid"))
            if origin and not row.get("aqt_hook"):
                by_pid[row["pid"]] = origin
                _place(row["seq"], origin, linked, apart)
        for row in rows.values():
            if row["source"] == "connection" and (origin := by_pid.get(row.get("pid"))):
                _place(row["seq"], origin, linked, apart)

        for seq, call_id in linked.items():
            if rows[seq].get("tool_call") != call_id:
                self.log.update(seq, tool_call=call_id)
        for seq, row in rows.items():
            if row.get("tool_call") and seq not in linked:
                self.log.update(seq, tool_call=None)
            if row.get("maybe_tool_calls") != apart.get(seq):
                self.log.update(seq, maybe_tool_calls=apart.get(seq))
            if row.get("tool_call_presumed") != (True if seq in presumed else None):
                self.log.update(seq, tool_call_presumed=True if seq in presumed else None)
        observed = set(linked.values()).union(*apart.values())
        for call_id, call in self.calls.items():
            # a failed edit expects no change; a failed command still runs its programs
            expects = call.command or call.paths and not call.failed
            unmatched = bool(call.end and expects and call_id not in observed)
            if bool(rows[call.seq].get("unmatched")) != unmatched:
                self.log.update(call.seq, unmatched=unmatched)


def _masked(command: str) -> str:
    """A command line as the session journal keeps it (SessionLog masks a shell's ``-c`` argument with
    aqt_trail's rules), so a reported command and a journal row are compared the same way. Masking a masked line
    changes nothing."""
    from aqt_trail.importers import mask_argv

    from .activity import HIDDEN

    return mask_argv(["sh", "-c", command], replacement=HIDDEN.decode())[2]


@lru_cache(maxsize=8192)
def _journal_masked(line: str) -> str:
    """``_masked`` for lines read from the journal (already masked, so nothing raw is cached): link() runs every
    few seconds over all of them."""
    return _masked(line)


def _ran_then(call: ToolCall, row: dict) -> bool:
    return (call.start is None or row["t"] >= call.start) and (call.end is None or row["t"] <= call.end)


def _seen_soon(call: ToolCall, t: str) -> bool:
    """Whether the snapshots right after the step noticed the change: all that a file snapshot can show."""
    last = call.end or call.start
    if call.start is None or last is None:
        return False
    try:
        return datetime.fromisoformat(t) <= datetime.fromisoformat(last) + SEEN_SOON
    except (TypeError, ValueError):
        return False


def _place(seq: int, origin, linked: dict, apart: dict) -> None:
    if isinstance(origin, tuple):
        apart[seq] = list(origin)
    else:
        linked[seq] = origin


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
        args = []
    commands.update(args[i + 1] for i, arg in enumerate(args[:-1]) if arg == "eval")
    return {_journal_masked(command) for command in commands}


def hook_report(record: dict) -> dict | None:
    """Small projection of the hook stream. Prompts, edits and tool outputs stay in the trail."""
    if record.get("type") != "trail.import":
        return None
    data = record.get("data") or {}
    source = data.get("source")
    if not isinstance(source, dict):
        return None
    harnesses = {"claude-code-hook": "claude", "codex-hook": "codex", "pi-hook": "pi"}
    harness = harnesses.get(_text(source.get("format"), 32))
    if harness is None:
        return None
    tool = data.get("tool")
    if not isinstance(tool, dict):
        tool = {}
    agent = (record.get("actor") or {}).get("agent") or {}
    return {"native_id": source.get("session"), "aqt_session": data.get("activity_session"), "cwd": _text(data.get("cwd"), 4096),
            "harness": harness, "observed": bool(data.get("reported_from")),
            "tool_origin": tool.get("origin"), "parent_call_id": tool.get("parent_call_id"),
            "summary": _text(tool.get("input_excerpt"), 160) if tool.get("origin") == "user" else "",
            "tool": _text(tool.get("name"), 100), "call_id": _text(tool.get("use_id"), 200),
            "version": agent.get("version"), "error": tool.get("is_error") is True}
