"""Observed-session API, launcher supervision, and the local activity journal."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from aqt_evidence import (SECRET_TOKEN, JsonlSink, SinkError, actor, new_record, open_sink, platform, read_jsonl,
                          record_content_hash, state_dir)
from aqt_trail.importers import mask_argv

from .activity_events import stamp
from .views import ViewProblem

SOURCES = ("program", "connection", "file", "reads", "session", "tool")
COVERAGE = {"programs": "all", "connections": "all", "files": "all"}
LAUNCHED_ID = re.compile(r"s-\d{8}-\d{6}-[0-9a-f]{12}")
SESSION_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}")
LEGACY_REASONS = {"harness exited": "harness_exited", "stopped by you": "stopped", "AQT quit": "aqt_quit",
                  "tracer lost": "tracer_lost", "launcher lost": "tracer_lost", "network recorder lost": "tracer_lost"}
ACTOR = actor("service", "service:aqt-activity")
HIDDEN = b"[hidden]"
SECRET_BYTES = re.compile(SECRET_TOKEN.pattern.encode())

MESSAGES = {
    "activity_linux": ("Observed sessions need Linux.", "Beobachtete Sitzungen erfordern Linux."),
    "activity_codex_linux": ("Start observed Codex sessions on Linux or macOS.",
                             "Starte beobachtete Codex-Sitzungen unter Linux oder macOS."),
    "activity_egress": ("AQT’s network recorder is unavailable.", "Die Netzwerkaufzeichnung von AQT ist nicht verfügbar."),
    "activity_strace": ("Program tracing needs strace with --kill-on-exit.",
                        "Die Programmaufzeichnung benötigt strace mit --kill-on-exit."),
    "activity_box_unavailable": ("Open setup to make the box available for observed sessions.",
                                 "Öffne die Einrichtung, um die Box für beobachtete Sitzungen einzurichten."),
    "activity_terminal": ("AQT could not start a system terminal.", "AQT konnte kein Systemterminal starten."),
    "activity_harness": ("AQT could not find the selected agent.", "AQT konnte den ausgewählten Agenten nicht finden."),
    "activity_project": ("Choose a connected project folder.", "Wähle einen verbundenen Projektordner."),
    "activity_grants": ("A folder this session needs overlaps {path}, which AQT keeps outside the box.",
                        ("Ein Ordner, den diese Sitzung benötigt, überschneidet sich mit {path}. "
                         "AQT hält diesen Pfad außerhalb der Box.")),
    "activity_project_overlap": (
        ("This folder overlaps {path}, which AQT keeps outside the box. "
         "Choose your project folder, for example the one you open in your editor."),
        ("Der gewählte Ordner überschneidet sich mit {path}. AQT hält diesen Pfad außerhalb der Box. "
         "Wähle deinen Projektordner, zum Beispiel den Ordner, den du im Editor öffnest."),
    ),
    "activity_grant_input": ("Choose an existing folder and how the agent may use it.",
                             "Wähle einen vorhandenen Ordner und wie der Agent ihn nutzen darf."),
    "home_folder": ("Choose a folder inside your home folder.", "Wähle einen Ordner innerhalb deines Home-Ordners."),
    "ssh_keys": ("This folder holds SSH keys.", "Dieser Ordner enthält SSH-Schlüssel."),
    "gpg_keys": ("This folder holds GnuPG keys.", "Dieser Ordner enthält GnuPG-Schlüssel."),
    "keyring": ("This folder holds a password store.", "Dieser Ordner enthält einen Passwortspeicher."),
    "browser_profile": ("This folder holds a browser profile.", "Dieser Ordner enthält ein Browserprofil."),
    "login_folder": ("This path holds service or registry logins.", "Dieser Pfad enthält Anmeldedaten für Dienste oder Paketquellen."),
    "contains_secrets": ("This folder overlaps private or system files.", "Dieser Ordner überschneidet sich mit privaten Dateien oder Systemdateien."),
    "not_found": ("This folder does not exist.", "Diesen Ordner gibt es nicht."),
    "not_a_folder": ("Choose a folder.", "Wähle einen Ordner."),
    "inside_project": ("The agent can already write inside the project.", "Der Agent kann bereits in den Projektordner schreiben."),
    "already_allowed": ("This folder is already allowed.", "Dieser Ordner ist bereits freigegeben."),
    "not_allowed": ("This folder is no longer allowed.", "Dieser Ordner ist nicht mehr freigegeben."),
    "activity_socket_scan": ("AQT could not check a folder for local sockets.",
                             "AQT konnte einen Ordner nicht auf lokale Sockets prüfen."),
    "activity_harness_choice": ("Choose Claude Code, Codex or pi.", "Wähle Claude Code, Codex oder pi."),
    "activity_pi_node": ("Install Node.js to start pi.", "Installiere Node.js, um pi zu starten."),
    "activity_pi_git_bash": ("Install Git for Windows to give pi Git Bash.", "Installiere Git für Windows, damit pi Git Bash nutzen kann."),
    "activity_harness_macos": ("Choose Start Codex, observed on macOS.", "Wähle Codex beobachtet starten unter macOS."),
    "activity_read_only": ("Observed sessions cannot be changed in read-only mode.",
                           "Im schreibgeschützten Modus können beobachtete Sitzungen nicht geändert werden."),
    "activity_events_query": ("Check the event cursor, page size, and source filter.",
                              "Prüfe Position, Seitengröße und Quellenfilter der Ereignisliste."),
    "activity_missing": ("The observed session was not found.", "Die beobachtete Sitzung wurde nicht gefunden."),
    "activity_observe_input": ("Choose whether to observe terminal starts.",
                               "Wähle, ob Starts im Terminal beobachtet werden."),
    "activity_observe_shell": ("Observing terminal starts needs Bash, Zsh or Fish on Linux.",
                               "Die Beobachtung von Terminalstarts benötigt Bash, Zsh oder Fish unter Linux."),
    "activity_observe_edited": ("The AQT block in a shell startup file has changed. Check the file and its backup.",
                                "Der AQT-Block in einer Shell-Startdatei wurde geändert. Prüfe die Datei und ihre Sicherung."),
    "activity_observe_write": ("AQT could not update the shell startup files.",
                               "AQT konnte die Shell-Startdateien nicht aktualisieren."),
    "activity_stop_unreachable": ("AQT could not reach the session launcher.",
                                  "AQT konnte den Sitzungsstarter nicht erreichen."),
    "activity_stop_outside": ("Stop this session in the terminal where it was started.",
                              "Beende diese Sitzung in dem Terminal, in dem sie gestartet wurde."),
    "activity_start": ("AQT could not start the observed session.", "AQT konnte die beobachtete Sitzung nicht starten."),
    "activity_seen": ("Only a lost or unobserved session can be marked as seen.",
                      "Nur eine verlorene oder nicht beobachtete Sitzung kann als gesehen markiert werden."),
    "claude_login_macos": ("Claude Code needs its own sign-in for the box on macOS only.",
                           "Claude Code braucht nur unter macOS eine eigene Anmeldung für die Box."),
    "claude_login_input": ("Paste the whole token that claude setup-token showed. It starts with sk-ant-oat.",
                           "Füge das ganze Token ein, das claude setup-token angezeigt hat. Es beginnt mit sk-ant-oat."),
    "claude_login_api_key": ("This is an API key. Paste the sign-in token that claude setup-token showed. It starts "
                             "with sk-ant-oat.",
                             "Das ist ein API-Schlüssel. Füge das Anmelde-Token ein, das claude setup-token angezeigt "
                             "hat. Es beginnt mit sk-ant-oat."),
    "claude_login_keychain": ("AQT could not use your Keychain. Unlock it in Keychain Access, then try again.",
                              "AQT konnte deinen Schlüsselbund nicht verwenden. Entsperre ihn in der "
                              "Schlüsselbundverwaltung und versuche es dann erneut."),
}

COUNT_KEYS = (*COVERAGE, "tools", "unmatched", "runs_later")


def words(code: str, path: str | None = None) -> dict:
    en, de = MESSAGES[code]
    return {"message": en.format(path=path or "a protected location"), "message_code": code,
            "message_args": {"path": path} if path is not None else {},
            "message_de": de.format(path=path or "einem geschützten Pfad")}


class ActivityProblem(ViewProblem):
    def __init__(self, code: str, status: int = 503, *, path: str | None = None):
        self.code, self.status, self.path = code, status, path
        super().__init__(words(code, path)["message"])


def startup_failure(error: Exception) -> dict:
    if isinstance(error, ActivityProblem):
        return {"code": error.code, "path": error.path}
    return {"code": "activity_start"}


def folder() -> Path:
    return state_dir().resolve() / "activity"


def new_session() -> tuple[str, Path]:
    session = f"s-{datetime.now(UTC):%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:12]}"
    directory = platform.ensure_private_dir(folder()) / session
    directory.mkdir(mode=0o700)
    return session, directory


def _dump(value: dict) -> bytes:
    return json.dumps(value, ensure_ascii=True, separators=(",", ":")).encode() + b"\n"


def _write_private(path: Path, data: bytes) -> None:
    with os.fdopen(platform.open_nofollow(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC), "wb") as handle:
        handle.write(data)


def _read_replaced(path: Path) -> bytes:
    # On Windows, os.replace keeps the new file open with delete access for a moment. A read opened
    # without delete sharing (all of Python's) then fails with a sharing violation, a PermissionError.
    # Wait about half a second for that handle; a lasting denial is raised.
    for _ in range(50):
        try:
            return path.read_bytes()
        except PermissionError:
            if not platform.IS_WINDOWS:
                raise
            time.sleep(.01)
    return path.read_bytes()


def _observation_fields(session: dict) -> dict:
    fields = {}
    if "platform" in session or "reads" in session.get("coverage", {}):
        fields = {key: session[key] for key in ("platform", "contained", "coverage", "watched", "services",
                                                "programs_sample", "membership", "own_mounts") if key in session}
    if "process_total" in session.get("counts", {}):
        fields["counts"] = {"process_total": session["counts"]["process_total"]}
    return fields


def _end_in_file(path: Path, record: dict) -> bool:
    # Recovery may follow a crash after the append. Only the socket writer deduplicates IDs.
    try:
        for existing in read_jsonl(path):
            if isinstance(existing, dict) and existing.get("id") == record["id"]:
                if existing != record:
                    raise SinkError("The session end record ID is already in use.")
                return True
    except FileNotFoundError:
        pass
    return False


def _accepted_spooled_end(session: dict, index) -> dict | None:
    if index is None or not (record := session.get("_pending_end_record")):
        return None
    try:
        stored = index.find(record["id"])
        if stored is not None and record_content_hash(stored) == record_content_hash(record):
            return stored
    except (OSError, ValueError):
        pass
    return None


class SessionLog:
    """One private JSONL journal. Updates preserve an event's original sequence."""

    def __init__(self, directory: Path):
        self.directory = directory
        self.header = directory / "session.json"
        self.events = directory / "events.jsonl"
        self.lock = threading.Lock()
        self.seq = 0
        self.launcher_fd: int | None = None
        self._journal_fd: int | None = None
        self._hidden: tuple[bytes, ...] = ()

    @contextmanager
    def claim(self, *, create: bool = True):
        # macOS passes the lock to the process that cleans up after an interrupted launcher.
        fd = platform.open_nofollow(self.directory / "launcher.lock", os.O_CREAT | os.O_RDWR if create else os.O_RDONLY)
        try:
            try:
                platform.lock(fd, blocking=False)
            except BlockingIOError:
                yield False
            else:
                if create:
                    self._journal_fd = platform.open_nofollow(self.events, os.O_WRONLY | os.O_CREAT | os.O_APPEND)
                    self.launcher_fd = fd
                try:
                    yield True
                finally:
                    if self._journal_fd is not None:
                        os.close(self._journal_fd)
                        self._journal_fd = None
                        self.launcher_fd = None
        finally:
            os.close(fd)

    def read(self, *, sync: bool = False) -> tuple[dict[int, dict], str]:
        if sync and self._journal_fd is not None:
            os.fsync(self._journal_fd)
        try:
            with self.events.open("rb") as handle:
                raw = handle.read()
        except FileNotFoundError:
            raw = b""
        # A GET can arrive during the final write of a line. Ignore that tail.
        rows = {}
        for line in raw[:raw.rfind(b"\n") + 1].splitlines():
            item = json.loads(line)
            if "seq" in item:
                rows[item["seq"]] = item
            elif item["update"] in rows:
                rows[item["update"]].update(item["fields"])
        return rows, "sha256:" + hashlib.sha256(raw).hexdigest()

    def hide(self, secret: str) -> None:
        """Never write ``secret`` (the box sign-in): a command line or file change holding it is written with HIDDEN."""
        self._hidden = (*self._hidden, secret.encode())

    def _private(self, data: bytes) -> bytes:
        """The line as written: the known secret and every Claude Code OAuth token (on any platform) as HIDDEN."""
        for secret in self._hidden:
            data = data.replace(secret, HIDDEN)
        return SECRET_BYTES.sub(HIDDEN, data) if b"sk-ant-o" in data else data

    def _append(self, row: dict) -> None:
        if self._journal_fd is None:
            raise RuntimeError("the activity journal requires an active lock")
        fields = row["fields"] if "update" in row else row
        if argv := fields.get("argv"):
            fields["argv"] = mask_argv(argv, replacement=HIDDEN.decode())
        remaining = memoryview(self._private(_dump(row)))
        while remaining:
            remaining = remaining[os.write(self._journal_fd, remaining):]

    def emit(self, source: str, **row) -> int:
        with self.lock:
            self.seq += 1
            row.setdefault("t", stamp())
            self._append({"seq": self.seq, "source": source, **row})
            return self.seq

    def update(self, seq: int, **fields) -> None:
        with self.lock:
            self._append({"update": seq, "fields": fields})

    def metadata(self) -> dict:
        session = json.loads(_read_replaced(self.header))
        if session.get("end_reason") in LEGACY_REASONS:
            session["end_reason"] = LEGACY_REASONS[session["end_reason"]]
        return session

    def save(self, session: dict) -> None:
        temp = self.header.with_suffix(".tmp")
        _write_private(temp, self._private(_dump(session)))
        if platform.IS_WINDOWS:
            # The CRT may briefly deny delete sharing while a concurrent reader reads the header.
            for _ in range(10):
                try:
                    os.replace(temp, self.header)
                    return
                except PermissionError:
                    time.sleep(.01)
        os.replace(temp, self.header)

    @staticmethod
    def counts(rows) -> dict:
        counts = dict.fromkeys(COUNT_KEYS, 0)
        tools = {}
        pins = set()
        for seq, row in rows.items():
            if row.get("reverted"):
                continue
            source = row["source"]
            if source == "tool":
                call = row.get("call_id") or seq
                tools[call] = row.get("unmatched", tools.get(call, False))
            elif source == "reads" and row.get("what") == "opened" and row.get("place") != "unknown":
                counts["reads"] = counts.get("reads", 0) + 1
            elif source + "s" in COVERAGE:
                counts[source + "s"] += 1
                if source == "file" and row.get("runs_later"):
                    pins.add((row.get("root"), row["path"]))
        counts.update(tools=len(tools), unmatched=sum(bool(flag) for flag in tools.values()), runs_later=len(pins))
        return counts

    def start(self, session: dict) -> str:
        self.emit("session", t=session["started"], what="started", detail_code=None, detail_args={},
                  **_observation_fields(session))
        _, digest = self.read(sync=True)
        session["log_hash"] = digest
        self.save(session)
        return self.anchor("started", session)

    def finish(self, state: str, reason: str, ended: str, coverage: dict, *, start_record: str | None = None) -> None:
        session = self.metadata()
        if session["state"] != "running":
            return
        what = ("tracer-lost" if state == "lost" else "stopped" if reason == "stopped" else "ended")
        session["coverage"] = coverage
        self.emit("session", t=ended, what=what, detail_code=reason, detail_args={}, **_observation_fields(session))
        rows, digest = self.read(sync=True)
        counts = {**session.get("counts", {}), **self.counts(rows)}
        observed = "none" if session.get("observed") == "none" else observation(coverage, session.get("late_sockets"))
        session.update(state=state, ended=ended, end_reason=reason, coverage=coverage,
                       observed=observed, counts=counts, log_hash=digest, end_proof="pending")
        session["_pending_end_record"] = self._anchor_record("ended", session, start_record=start_record)
        self.save(session)
        # Send the saved content, including any redaction done by save().
        self._deliver_end(self.metadata())

    def _deliver_end(self, session: dict, *, retry: bool = False) -> None:
        if record := session.get("_pending_end_record"):
            try:
                sink = open_sink()
                if not (retry and isinstance(sink, JsonlSink) and _end_in_file(sink.path, record)):
                    sink.append(record)
                if getattr(sink, "last_spooled", False):
                    session["end_proof"] = "spooled"
                else:
                    del session["_pending_end_record"]
                    session["end_proof"] = "not_recorded" if isinstance(sink, JsonlSink) else "delivered"
                self.save(session)
            except (OSError, SinkError):
                # Recovery can resend the saved record if the sink fails to acknowledge it.
                pass

    def clear_runtime(self) -> None:
        # Session scratch and the copied profile can contain credentials.
        # Keep the journal and the mount descriptions after the box exits.
        for name in ("trace.raw", "trace.pipe", ".claude.json", "resolv.conf", "hook-command", "hook-port"):
            (self.directory / name).unlink(missing_ok=True)
        for name in ("proxy", "scratch", "runtime"):
            shutil.rmtree(self.directory / name, ignore_errors=True)

    def anchor(self, action: str, session: dict, *, start_record: str | None = None) -> str:
        record = self._anchor_record(action, session, start_record=start_record)
        open_sink().append(record)
        return record["id"]

    def _anchor_record(self, action: str, session: dict, *, start_record: str | None = None) -> dict:
        digest = session["log_hash"]
        return new_record("activity.session", ACTOR, action,
                          subject={"kind": "activity.session", "ref": session["id"], "sha256": digest},
                          data={**{key: session[key] for key in ("id", "project", "harness", "state", "log_hash",
                                                                "started", "ended", "end_reason")},
                                **self.platform_fields(session)},
                          links=[{"rel": "session", "ref": start_record}] if start_record else None)

    @staticmethod
    def platform_fields(session: dict) -> dict:
        fields = _observation_fields(session)
        if sample := fields.get("programs_sample"):
            # Canonical trail records require fractional numbers as strings.
            fields["programs_sample"] = {**sample, "max_gap_s": str(sample["max_gap_s"])}
        return fields

    def recover(self) -> None:
        if not self.header.is_file():
            return
        session = self.metadata()
        if session["state"] != "running" and session.get("end_proof") != "pending":
            return
        with self.claim() as claimed:
            if not claimed:
                return
            session = self.metadata()
            if session.get("end_proof") == "pending":
                self._deliver_end(session, retry=True)
                self.clear_runtime()
                return
            if session["state"] != "running":
                return
            with self.events.open("r+b") as handle:
                raw = handle.read()
                if raw and not raw.endswith(b"\n"):
                    handle.truncate(raw.rfind(b"\n") + 1)
            rows, _ = self.read()
            self.seq = max(rows, default=0)
            ended = stamp()
            for seq, row in rows.items():
                if row["source"] == "program" and row["ended"] is None:
                    fields = {"exit_known": False} if session.get("platform") == "windows" else {}
                    if row.get("background") or row.get("detached"):
                        fields["ended_by"] = "job" if session.get("platform") == "windows" else "box"
                    self.update(seq, ended=ended, **fields)
            try:
                state, reason = interrupted(session)
                self.finish(state, reason, ended, dict.fromkeys(session.get("coverage", COVERAGE), "off"))
            finally:
                self.clear_runtime()

    def launcher_alive(self) -> bool:
        try:
            with self.claim(create=False) as claimed:
                return not claimed
        except FileNotFoundError:
            return False

    def view(self, *, index=None) -> dict:
        session = self.metadata()
        if session["state"] == "running":
            rows, digest = self.read()
            counts = {**session.get("counts", {}), **self.counts(rows)}
            session.update(counts=counts, log_hash=digest)
            if (session.get("platform") == "windows" and session["coverage"]["programs"] == "all"
                    and counts.get("process_total") != counts["programs"]):
                session["coverage"]["programs"] = "sampled"
            # A read-only core can show the loss without repairing the journal.
            if not self.launcher_alive():
                current = self.metadata()
                if current["state"] != "running":
                    session = current
                else:
                    state, reason = interrupted(session)
                    session.update(state=state, ended=stamp(self.events.stat().st_mtime), end_reason=reason,
                                   coverage=dict.fromkeys(session.get("coverage", COVERAGE), "off"),
                                   observed="none" if state == "ended" else "partial", end_proof="pending")
        if session.get("end_proof") == "spooled":
            # Keep polling the trail for the saved proof's ID. The spool owns delivery.
            session["end_proof"] = "delivered" if _accepted_spooled_end(session, index) else "pending"
        session.pop("_pending_end_record", None)
        if not all(key in session.get("counts", {}) for key in COUNT_KEYS):
            session["counts"] = {**session.get("counts", {}), **self.counts(self.read()[0])}
        if session.get("observed") == "none":
            session["origin"] = "aqt"
        return session

    def page(self, query: dict) -> dict:
        rows = self.read()[0].values()
        if self.metadata().get("observed") == "none":
            rows = (row for row in rows if row["source"] == "tool")
        return page_events(rows, query)


def page_events(rows, query: dict) -> dict:
    source = query.get("source")
    try:
        after, limit = int(query.get("after", 0)), int(query.get("limit", 200))
    except (TypeError, ValueError):
        raise ActivityProblem("activity_events_query", 400) from None
    if after < 0 or limit < 1 or source not in (*SOURCES, None):
        raise ActivityProblem("activity_events_query", 400)
    limit = min(limit, 1000)
    events = [row for row in rows if row["seq"] > after and not row.get("reverted")
              and (source is None or row["source"] == source)]
    return {"events": events[:limit], "next": events[limit - 1]["seq"] if len(events) > limit else None}


class OutsideSession:
    """A read-only view of the existing hook records, with no observation journal."""

    def __init__(self, sid: str, record: dict):
        hook = record["_hook"]
        self.session = {"id": sid, "project": hook["cwd"], "harness": hook["harness"], "harness_version": hook["version"],
                        "started": record["time"], "ended": None, "state": "ended", "observed": "none", "origin": "outside",
                        "coverage": dict.fromkeys(COVERAGE, "off"), "grants": [], "notes": [],
                        "log_hash": None, "end_reason": None}
        self.tools: dict[str, dict] = {}

    def add(self, record: dict) -> None:
        action, hook = record["action"], record["_hook"]
        if action == "session.end":
            self.session["ended"] = record["time"]
        call_id = hook["call_id"]
        if not call_id or not hook["tool"] or action not in ("tool.call", "tool.result", "tool.refused", "hook.posttoolusefailure"):
            return
        row = self.tools.setdefault(call_id, {"seq": len(self.tools) + 1, "t": record["time"], "source": "tool",
                                              "tool": hook["tool"], "call_id": call_id, "summary": hook["summary"], "result": None})
        for field in ("tool_origin", "parent_call_id"):
            if hook[field]:
                row[field] = hook[field]
        if action == "tool.refused":
            row["result"] = "refused"
        elif action != "tool.call":
            row["result"] = "error" if hook["error"] or action == "hook.posttoolusefailure" else "ok"

    def view(self) -> dict:
        return {**self.session, "counts": SessionLog.counts(self.tools)}

    def page(self, query: dict) -> dict:
        return page_events(self.tools.values(), query)


def interrupted(session: dict) -> tuple[str, str]:
    return ("ended", "launcher_closed") if session.get("observed") == "none" else ("lost", "tracer_lost")


def observation(coverage: dict, late_sockets=None) -> str:
    # A socket an outside program opened in a granted folder is a way out that AQT does not observe.
    return "full" if not late_sockets and all(value == "all" for value in coverage.values()) else "partial"


def control_address(session: str, *, startup: bool = False) -> str:
    if platform.IS_MACOS:
        runtime = platform.runtime_base()
        if runtime is None or len(os.fsencode(runtime)) > 63:
            runtime = platform.runtime_base({})
        digest = hashlib.sha256(os.fsencode(folder()) + b"\0" + session.encode("ascii")).hexdigest()[:20]
        name = f"act-{'start' if startup else 'stop'}-{digest}.sock"
        return str(platform.ensure_private_dir(runtime / "aqt") / name)
    # Linux abstract sockets leave no file on crash. The boxed agent has a
    # separate network namespace, and the launcher checks peer credentials.
    return "\0aqt-" + ("start-" if startup else "stop-") + hashlib.sha256(session.encode("ascii")).hexdigest()


def local_peer(sock: socket.socket) -> bool:
    return platform.peer_credentials(sock).uid == platform.user_id()


@contextmanager
def control_listener(session: str, *, startup: bool = False):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener:
        address = control_address(session, startup=startup)
        listener.bind(address)
        try:
            yield listener
        finally:
            if platform.IS_MACOS:
                Path(address).unlink(missing_ok=True)


def system_env() -> dict:
    """The environment for system programs AQT starts (a terminal, the agent): without the frozen runtime's
    and the AppImage's own settings. The AppImage's start script points PYTHONHOME, PYTHONPATH, GTK, GIO and
    GI paths into its mount; Ubuntu's gnome-terminal is a Python script and fails with them."""
    env = dict(os.environ)
    if getattr(sys, "frozen", False):
        if platform.IS_WINDOWS:
            from .activity_win32 import system_environment
            return system_environment(env)
        original = env.pop("LD_LIBRARY_PATH_ORIG", None)
        env.pop("LD_LIBRARY_PATH", None)
        if original:
            env["LD_LIBRARY_PATH"] = original
        for key in [key for key in env if key.startswith("_PYI_")]:
            del env[key]
        if platform.IS_MACOS:
            for key in list(env):
                if key.startswith(("DYLD_", "GTK_", "GIO_", "GI_")) or key in ("PYTHONHOME", "PYTHONPATH",
                                                                             "PYTHONDONTWRITEBYTECODE"):
                    env.pop(key)
            bundle = next((path for path in Path(sys.executable).parents if path.suffix == ".app"), None)
            if bundle and "PATH" in env:
                env["PATH"] = os.pathsep.join(part for part in env["PATH"].split(os.pathsep)
                                             if part and not Path(part).is_relative_to(bundle))
        appdir = env.get("APPDIR")
        if appdir and env.get("APPIMAGE"):
            mount = os.path.normpath(appdir)
            inside = lambda part: os.path.normpath(part) == mount or os.path.normpath(part).startswith(mount + os.sep)
            for key in [key for key in env if key != "APPDIR"]:
                parts = env[key].split(os.pathsep)
                if any(part and inside(part) for part in parts):
                    kept = [part for part in parts if part and not inside(part)]
                    if kept:
                        env[key] = os.pathsep.join(kept)
                    else:
                        del env[key]
            # Set by the start script for the app's own window, not chosen by the user.
            for key in ("GTK_THEME", "PYTHONDONTWRITEBYTECODE"):
                env.pop(key, None)
    return env


def launch_terminal(command: list[str], project: Path):
    if platform.IS_MACOS:
        from .activity_macos import launch_terminal as launch_mac_terminal
        return launch_mac_terminal(command, project)
    from aqt_egress.netns import system_tool

    if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        raise ActivityProblem("activity_terminal")
    for name, flags in (("xdg-terminal-exec", ["--"]), ("gnome-terminal", ["--wait", "--"]),
                        ("x-terminal-emulator", ["-e"])):
        if terminal := system_tool(name):
            return subprocess.Popen([terminal, *flags, *command], cwd=project, env=system_env(),
                                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                    start_new_session=True)
    raise ActivityProblem("activity_terminal")


class Sessions:
    def __init__(self, trail=None):
        self.trail = trail
        self._outside_key = None
        self._outside_sessions: dict[str, OutsideSession] = {}
        self._outside_lock = threading.Lock()

    def _outside(self) -> dict[str, OutsideSession]:
        if self.trail is None:
            return {}
        index = self.trail.index
        with self._outside_lock:
            index.refresh()
            hooks = index.hooks.copy()
            key = (index.identity, len(hooks), hooks[-1]["id"] if hooks else None)
            if key == self._outside_key:
                return self._outside_sessions
            sessions = {}
            for record in hooks:
                hook = record["_hook"]
                native = hook["native_id"]
                if isinstance(native, str) and LAUNCHED_ID.fullmatch(native):
                    continue  # A1 used the launcher id without a provenance field.
                managed = hook["aqt_session"]
                if isinstance(managed, str) and LAUNCHED_ID.fullmatch(managed):
                    sid = managed  # An explicitly unobserved launch has its own session header.
                else:
                    source = str(native or record["id"])
                    if hook["harness"] == "pi":
                        source = f"pi:{source}"
                    sid = "outside-" + hashlib.sha256(source.encode()).hexdigest()[:20]
                if sid not in sessions:
                    sessions[sid] = OutsideSession(sid, record)
                sessions[sid].add(record)
            self._outside_sessions, self._outside_key = sessions, key
            return sessions

    def _logs(self):
        return (SessionLog(path) for path in folder().glob("*")
                if SESSION_ID.fullmatch(path.name) and (path / "session.json").is_file())

    def _view(self, log: SessionLog | OutsideSession) -> dict:
        if isinstance(log, SessionLog) and self.trail is not None:
            session = log.view(index=self.trail.index)
        else:
            session = log.view()
        if session.get("origin") == "aqt" and (reported := self._outside().get(session["id"])):
            session["counts"] = reported.view()["counts"]
        return session

    def view(self, session: str) -> dict:
        return self._view(self.get(session))

    def list(self) -> list[dict]:
        sessions = [self._view(log) for log in self._logs()]
        sessions.extend(session.view() for sid, session in self._outside().items() if sid.startswith("outside-"))
        return sorted(sessions, key=lambda row: row["started"], reverse=True)

    def running(self) -> list[dict]:
        return [session for session in self.list() if session["state"] == "running"]

    def get(self, session: str) -> SessionLog | OutsideSession:
        if SESSION_ID.fullmatch(session):
            directory = folder() / session
            if (directory / "session.json").is_file():
                return SessionLog(directory)
            if session.startswith("outside-") and (outside := self._outside().get(session)):
                return outside
        raise ActivityProblem("activity_missing", 404)

    def check(self, session: str) -> dict:
        """The log check: the session log's hash now against the one AQT wrote to the audit trail. ``state`` is
        ``match``, ``differs`` (the log changed after it was recorded), ``running`` (the end is recorded when it
        ends), ``pending`` (the saved end proof awaits acceptance), ``not_recorded`` (the trail has no end proof) or
        ``no_log`` (a session started outside AQT has only the agent's own records)."""
        log = self.get(session)
        if isinstance(log, OutsideSession):
            return {"id": session, "state": "no_log"}
        meta = log.metadata()
        _, digest = log.read()
        found = None
        if self.trail is not None:
            index = self.trail.index
            if meta.get("end_proof") == "spooled":
                found = _accepted_spooled_end(meta, index)
            else:
                for row in reversed(index.refresh()):
                    if row["type"] == "activity.session" and (row["subject"] or {}).get("ref") == meta["id"]:
                        found = index.full(row)
                        break
        out = {"id": meta["id"], "log_hash": digest}
        if found is not None:
            out.update(record=found.get("id"), recorded_at=found.get("time"), recorded_action=found.get("action"),
                       recorded_hash=(found.get("subject") or {}).get("sha256") or (found.get("data") or {}).get("log_hash"))
        if meta["state"] == "running":
            out["state"] = "running" if log.launcher_alive() else "pending"
        elif found is None or found.get("action") != "ended":
            out["state"] = "pending" if meta.get("end_proof") in ("pending", "spooled") else "not_recorded"
        else:
            out["state"] = "match" if out["recorded_hash"] == digest else "differs"
        return out

    @staticmethod
    def _seen_file() -> Path:
        return folder() / "seen.json"

    def seen(self) -> set[str]:
        """Sessions a person marked as seen: a lost observation or a session that was not observed leaves the queue."""
        try:
            data = json.loads(self._seen_file().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return set()
        return set(data) if isinstance(data, dict) else set()

    def mark_seen(self, session: str) -> dict:
        """POST /api/sessions/<id>/seen: the person looked at a session whose observation was lost or that was not
        observed. It leaves Needs you and stays in the list; ``ui.session.seen`` records who looked, when."""
        from .views.trail import TrailView
        view = self.view(session)
        if view["state"] != "lost" and view.get("observed") != "none":
            raise ActivityProblem("activity_seen", 409)
        person = TrailView._desk_person()
        seen = {}
        try:
            seen = json.loads(self._seen_file().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            seen = {}
        if not isinstance(seen, dict):
            seen = {}
        record = new_record("ui.session.seen", person, "seen", subject={"kind": "activity.session", "ref": view["id"]},
                            reason="looked at the session in AQT",
                            data={key: view.get(key) for key in ("id", "project", "harness", "state", "observed", "origin")})
        stored = open_sink().append(record)
        seen[view["id"]] = {"time": stored.get("time"), "record": stored.get("id")}
        platform.ensure_private_dir(folder())
        temp = self._seen_file().with_suffix(".tmp")
        _write_private(temp, json.dumps(seen, indent=2).encode())
        os.replace(temp, self._seen_file())
        return {"ok": True, "record_id": stored.get("id"), "time": stored.get("time")}

    def page(self, session: str, query: dict) -> dict:
        log = self.get(session)
        if isinstance(log, SessionLog) and log.metadata().get("observed") == "none":
            if reported := self._outside().get(session):
                return reported.page(query)
        return log.page(query)

    def recover(self) -> None:
        for log in self._logs():
            log.recover()

    def states(self, *, repair: bool) -> dict[str, str]:
        states = {}
        for log in self._logs():
            session = log.metadata()
            state = session["state"]
            if (state == "running" or session.get("end_proof") == "pending") and not log.launcher_alive():
                if repair:
                    log.recover()
                state = log.metadata()["state"]
                if state == "running":
                    state, _ = interrupted(session)
            states[log.directory.name] = state
        states.update(dict.fromkeys((sid for sid in self._outside() if sid.startswith("outside-")), "ended"))
        return states

    def start(self, project, harness, connected, *, observe: bool = True) -> str:
        if not (platform.IS_LINUX or platform.IS_WINDOWS or platform.IS_MACOS):
            raise ActivityProblem("activity_linux", 501)
        if harness not in ("claude", "codex", "pi"):
            raise ActivityProblem("activity_harness_choice", 400)
        if platform.IS_MACOS and harness == "codex" and not observe:
            raise ActivityProblem("activity_harness_macos", 501)
        from .activity_grants import connected_project, safe_grant
        selected = connected_project(project, connected)
        if observe:
            safe_grant(selected, Path.home().resolve())
        if platform.IS_WINDOWS:
            if harness == "codex":
                raise ActivityProblem("activity_codex_linux", 501)
            from .activity_windows import start
            return start(selected, harness=harness, observe=observe)
        try:
            if observe:
                from .box_setup import box_status
                if platform.IS_MACOS:
                    from .activity_macos import check_tools
                else:
                    from .activity_box import check_tools
                check_tools()
                if not box_status()["available"]:
                    raise ActivityProblem("activity_box_unavailable")
        except ImportError:
            raise ActivityProblem("activity_egress") from None
        from .activity_wrappers import launcher
        session, _ = new_session()
        command = [*launcher(), session, str(selected), harness]
        if not observe:
            command.append("--unobserved")
        with control_listener(session, startup=True) as listener:
            listener.listen(1)
            listener.settimeout(30 if getattr(sys, "frozen", False) and os.environ.get("APPIMAGE") else 12)
            try:
                terminal = launch_terminal(command, selected)
            except OSError:
                raise ActivityProblem("activity_terminal") from None
            threading.Thread(target=terminal.wait, daemon=True, name="aqt-terminal").start()
            try:
                conn, _ = listener.accept()
            except TimeoutError:
                raise ActivityProblem("activity_terminal") from None
        with conn:
            try:
                if not local_peer(conn):
                    raise ActivityProblem("activity_start")
                conn.settimeout(90)
                with conn.makefile("rb") as hello:
                    response = json.loads(hello.readline(65536))
            except (OSError, ValueError) as error:
                raise ActivityProblem("activity_start") from error
        if response.get("ready") is not True:
            code = response.get("code")
            raise ActivityProblem(code if code in MESSAGES else "activity_start", path=response.get("path"))
        return session

    def stop(self, session: str) -> dict:
        log = self.get(session)
        if isinstance(log, OutsideSession):
            raise ActivityProblem("activity_stop_outside", 409)
        if log.view()["state"] == "running":
            if log.metadata().get("platform") == "windows":
                from .activity_windows import stop
                stop(log)
                return {"ok": True}
            try:
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
                    conn.settimeout(2)
                    conn.connect(control_address(session))
                    if not local_peer(conn):
                        raise ActivityProblem("activity_stop_unreachable", 409)
                    conn.sendall(b"s")
            except OSError:
                if log.view()["state"] == "running":
                    raise ActivityProblem("activity_stop_unreachable", 409) from None
        return {"ok": True}
