"""Where tools write their records.

``open_sink()`` without an argument uses ``resolve_sink()``, which picks, in this order:
1. ``AQT_SINK``: ``file:/path/evidence.jsonl`` appends records as JSON lines (locked,
   fsynced); ``unix:/path/aqt-trail.sock`` sends them to an aqt-trail writer service
   (on Windows ``unix:\\\\.\\pipe\\aqt-trail-…``, its named pipe).
2. The aqt-trail writer socket at its default place (``[writer] socket`` in
   ``$XDG_CONFIG_HOME/aqt/trail.toml``, else ``$XDG_RUNTIME_DIR/aqt/trail.sock``, else
   ``aqt-trail.sock`` in the trail state directory; on Windows a named pipe instead,
   ``platform.trail_socket()``), when a writer answers there or a
   trail has been initialised or its log exists in the trail state directory. A trail
   whose writer is down gets the records through the spool below.
3. The fallback file ``$XDG_STATE_HOME/aqt/evidence.jsonl`` (not chained, not in a trail).
The folders are those of ``aqt_evidence.platform`` (XDG on Linux; macOS and Windows have their own,
and the XDG variables win where they are set).
Degraded routes carry a warning in ``resolve_sink()``; spooling also prints one line on
stderr per process.

Trail socket protocol (one JSON object per line, one request per connection):
request ``{"op": "append", "record": {...}}``; response
``{"ok": true, "record": {...stored record with chain, time and observed...}}`` or
``{"ok": false, "code": "...", "message": "..."}`` with ``code`` one of
``invalid_record``, ``unauthorized``, ``duplicate_id``, ``unavailable``, ``internal``.
Appends are idempotent by record ``id``. Discovery checks the writer with the aqt-trail
request ``{"op": "ping"}``, which stores nothing.

When the writer cannot store the record, ``SocketSink`` puts it in the target's
queue under ``$XDG_STATE_HOME/aqt/spool`` and sets ``last_spooled``. A drain
later writes it behind a ``trail.gap`` record. ``spool=False`` raises instead.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import socket
import sys
import tomllib
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator, Protocol

from . import platform
from .canonical import CanonicalError, canonical_json, parse_canonical_line, parse_json
from .record import record_content_hash, validate_record


class SinkError(RuntimeError):
    pass


class SinkUnavailable(SinkError):
    """The writer could not be reached or could not confirm a write. Retrying by record ID is safe."""


class SpoolWriteError(SinkError):
    def __init__(self, path, error: OSError):
        super().__init__(f"could not write record to spool {path}: {error}")


class WriterIdentityError(SinkError):
    def __init__(self, message: str, *, local_id: str | None = None, writer_id: str | None = None):
        super().__init__(message)
        self.identities = {"local": local_id, "writer": writer_id} if local_id and writer_id else None


class RecordLineError(SinkError):
    """A line of a JSON-lines file could not be read (``path``, 1-based ``line``, ``reason``)."""

    def __init__(self, path, line: int, reason: str):
        super().__init__(f"{path}:{line}: {reason}")
        self.path, self.line, self.reason = str(path), line, reason


ERROR_CODES = ("invalid_record", "unauthorized", "duplicate_id", "unavailable", "internal")
RETRYABLE_WRITE_CODES = ("internal", "unavailable")
PROBE_TIMEOUT = 0.5  # seconds for the discovery ping; a local writer answers in about a millisecond
_warned: set[str] = set()


def _warn_once(message: str) -> None:
    if message not in _warned:
        _warned.add(message)
        print(f"aqt: warning: {message}", file=sys.stderr)


def _spool_warning(socket_path, spool) -> str:
    warning = f"No aqt-trail writer answers at {socket_path}. Records are spooled to {spool}"
    if spool in held_spool_paths(shared_spool_base(), socket_path=socket_path):
        return f"{warning}. {HELD_SPOOL_NOTE}"
    return f"{warning} and reach the trail when the writer runs (aqt-trail serve)."


class Sink(Protocol):
    def append(self, record: dict) -> dict: ...


def state_dir() -> Path:
    """The AQT state folder (``platform.state_dir()``): ``$XDG_STATE_HOME/aqt`` on Linux."""
    return platform.state_dir()


def shared_spool_base() -> Path:
    """The former shared queue, whose existing lines have no recorded destination."""
    return state_dir() / "spool" / "spool.jsonl"


def egress_spool_base() -> Path:
    return state_dir() / "egress" / "spool.jsonl"


def spool_for_target(path: Path, log_id: str | None, *, socket_path: str | os.PathLike | None = None) -> Path:
    """Place spool bytes in a file for their trail, or for the selected external endpoint."""
    if log_id is not None:
        target = f"trail:{log_id}"
    elif socket_path is not None:
        target = "socket:" + os.path.normcase(os.path.abspath(socket_path))
    else:
        # A 0.4.0 writer still drains the original filename.
        return path.with_suffix(".unassigned.jsonl")
    digest = hashlib.sha256(target.encode("utf-8", "surrogatepass")).hexdigest()
    return path.with_name(f"{path.stem}.{digest}{path.suffix}")


HELD_SPOOL_NOTE = ("The destination trail is unknown. Confirm the trail, then run aqt-trail drain --adopt PATH. "
                   "For a former socket, add --former-address unix:PATH.")


def held_spool_paths(base: Path, *, socket_path: str | os.PathLike | None = None) -> tuple[Path, ...]:
    """The legacy, unassigned and endpoint-only queues, even if they are empty or absent."""
    if socket_path is None:
        _, default_socket = _trail_location(os.environ)
        socket_path = _sink_socket(default_socket)
    return base, spool_for_target(base, None), spool_for_target(base, None, socket_path=socket_path)


def unassigned_spools(base: Path, *, socket_path: str | os.PathLike | None = None) -> list[str]:
    """Where legacy or newly buffered records without a destination are being held."""
    retained = []
    for path in held_spool_paths(base, socket_path=socket_path):
        try:
            if path.is_file() and path.stat().st_size:
                retained.append(str(path))
        except OSError:
            continue
    return retained


def _sink_socket(default_socket: Path) -> str | Path:
    sink = os.environ.get("AQT_SINK", "")
    return sink[5:] if sink.startswith("unix:") else default_socket


def selected_spool(path: Path, *, meta_path: Path | None = None,
                   socket_path: str | os.PathLike | None = None) -> Path:
    state, default_socket = _trail_location(os.environ)
    try:
        log_id = local_trail_id(meta_path or state / "trail.json")
    except WriterIdentityError:
        return spool_for_target(path, None)
    return spool_for_target(path, log_id, socket_path=socket_path or _sink_socket(default_socket))


def spool_file(*, meta_path: Path | None = None, socket_path: str | os.PathLike | None = None) -> Path:
    """Where records for the selected trail are waiting."""
    return selected_spool(shared_spool_base(), meta_path=meta_path, socket_path=socket_path)


def _refused_file(path: Path) -> Path:
    # Keep refused originals outside the shared spool directory that Activity can write.
    archive = path.with_suffix(".refused.jsonl")
    return archive.parent.parent / archive.name if path.parent == shared_spool_base().parent else archive


@contextmanager
def _locked_spool_fd(fd: int, *, blocking: bool = True):
    with os.fdopen(fd, "r+b") as handle:
        platform.lock(handle, blocking=blocking)
        try:
            yield handle
        finally:
            platform.unlock(handle)


def append_spool_bytes(path: str | os.PathLike, data: bytes, *, nofollow: bool = False) -> None:
    """Append newline-terminated data under the spool lock, isolating a torn previous line."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    opener = platform.open_nofollow if nofollow else platform.open_fd
    with _locked_spool_fd(opener(path, os.O_RDWR | os.O_CREAT | os.O_APPEND, 0o600)) as handle:
        if nofollow:
            platform.fchmod(handle.fileno(), 0o600)
        if handle.seek(0, os.SEEK_END):
            handle.seek(-1, os.SEEK_END)
            if handle.read(1) != b"\n":
                handle.write(b"\n")
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())


@dataclass(frozen=True)
class _SpoolLine:
    number: int
    raw: bytes
    record: object
    error: str | None = None


def _spool_lines(handle) -> Iterator[_SpoolLine]:
    for number, line in enumerate(handle, 1):
        if line.strip():
            try:
                yield _SpoolLine(number, line, parse_json(line))
            except CanonicalError as error:
                # The writer still records a refusal. The archive keeps the original bytes.
                yield _SpoolLine(number, line, line.decode("utf-8", "replace"), str(error))


class SpoolBatch:
    """One locked spool snapshot, including the bytes to retain when an entry is refused."""

    def __init__(self, path: Path, handle):
        self.path, self.handle = path, handle
        self.lines = list(_spool_lines(handle)) if handle is not None else []

    @property
    def records(self) -> list:
        return [line.record for line in self.lines]

    def counts(self) -> dict:
        unreadable = sum(line.error is not None for line in self.lines)
        return {"waiting": len(self.lines) - unreadable, "unreadable": unreadable, "refused": 0}

    def clear(self) -> None:
        if self.handle is not None:
            self.handle.seek(0)
            self.handle.truncate()
            self.handle.flush()
            os.fsync(self.handle.fileno())

    def send(self, request, *, source: str, log_id: str | None) -> dict:
        if not self.lines:
            return {"appended": 0, "already_stored": 0, **self.counts()}
        try:
            reply = request_for_trail(request, {"op": "drain", "records": self.records, "source": source}, log_id)
        except SinkError as error:
            return {"appended": 0, "already_stored": 0, **self.counts(), "error": str(error)}
        return self.acknowledge(reply)

    def acknowledge(self, reply: dict) -> dict:
        """Clear only after every line is accounted for and the refused originals are durable."""
        result = {"appended": 0, "already_stored": 0, **self.counts()}
        if not isinstance(reply, dict):
            return {**result, "error": "unreadable writer reply; batch kept"}
        if reply.get("ok") is not True:
            return {**result, "error": reply.get("message") or "drain refused"}
        counts = {key: reply.get(key) for key in ("appended", "already_stored", "refused")}
        if any(type(n) is not int or n < 0 for n in counts.values()) or sum(counts.values()) != len(self.lines):
            return {**result, "error": "writer reply did not account for every line; batch kept"}
        result.update(counts)
        # An unreadable line goes over the wire as a string, so the writer also counts it as refused.
        result["refused"] = max(0, counts["refused"] - result["unreadable"])
        details = reply.get("refusal_details", [])
        if not isinstance(details, list) or len(details) != counts["refused"]:
            return {**result, "error": "writer did not identify the refused lines; batch kept"}
        saved = {}
        for item in details:
            index = item.get("index") if isinstance(item, dict) else None
            if type(index) is not int or not 0 <= index < len(self.lines) or index in saved \
                    or not isinstance(item.get("code"), str) or not isinstance(item.get("message"), str):
                return {**result, "error": "writer gave invalid refusal details; batch kept"}
            line = self.lines[index]
            saved[index] = {
                "line": line.number, "raw_base64": base64.b64encode(line.raw).decode("ascii"),
                "code": "unreadable" if line.error else item["code"], "reason": line.error or item["message"],
            }
        if any(line.error and index not in saved for index, line in enumerate(self.lines)):
            return {**result, "error": "writer reply did not identify the unreadable lines; batch kept"}
        if saved:
            path = _refused_file(self.path)
            data = b"".join(canonical_json(row) + b"\n" for row in saved.values())
            try:
                append_spool_bytes(path, data, nofollow=True)
                if not platform.IS_WINDOWS:
                    fd = os.open(path.parent, os.O_RDONLY)
                    try:
                        os.fsync(fd)
                    finally:
                        os.close(fd)
            except OSError as error:
                return {**result, "error": f"could not save refused spool lines: {error}"}
            result["refused_path"] = str(path)
        self.clear()
        return {**result, "ok": True, "gap": reply.get("gap"), "waiting": 0}


@contextmanager
def spool_batch(path: str | os.PathLike, *, nofollow: bool = False, blocking: bool = True) -> Iterator[SpoolBatch]:
    path = Path(path)
    opener = platform.open_nofollow if nofollow else platform.open_fd
    try:
        fd = opener(path, os.O_RDWR)
    except FileNotFoundError:
        yield SpoolBatch(path, None)
        return
    with _locked_spool_fd(fd, blocking=blocking) as handle:
        yield SpoolBatch(path, handle)


def _count_refused_archive(status: dict, archive: Path) -> None:
    try:
        fd = platform.open_nofollow(archive, os.O_RDONLY)
        with os.fdopen(fd, "rb") as handle:
            unreadable, refused = 0, 0
            for row in _spool_lines(handle):
                if row.error or not isinstance(row.record, dict):
                    raise ValueError(f"{archive} has unreadable lines")
                if row.record.get("code") == "unreadable":
                    unreadable += 1
                else:
                    refused += 1
    except FileNotFoundError:
        return
    except (OSError, ValueError) as error:
        status.update(unreadable=None, refused=None)
        status.setdefault("error", f"cannot read refused spool: {error}")
        return
    status.setdefault("refused_archives", []).append(
        {"path": str(archive), "unreadable": unreadable, "refused": refused})
    for key, count in (("unreadable", unreadable), ("refused", refused)):
        if status[key] is not None:
            status[key] += count


def spool_status(path: str | os.PathLike, *, nofollow: bool = False) -> dict:
    """Count waiting, unreadable and refused lines without exposing the saved originals."""
    path = Path(path)
    archive = _refused_file(path)
    status = {"spooled": None, "waiting": None, "unreadable": None, "refused": None}
    try:
        with spool_batch(path, nofollow=nofollow) as batch:
            status.update(batch.counts(), spooled=len(batch.lines))
            _count_refused_archive(status, archive)
    except OSError as error:
        status["error"] = f"cannot read spool: {error}"
        _count_refused_archive(status, archive)
    if status.get("refused_archives"):
        status["refused_path"] = str(archive)
    return status


def _known_spool(base: Path, meta_path: Path) -> Path | None:
    try:
        log_id = local_trail_id(meta_path)
    except WriterIdentityError:
        return None
    return spool_for_target(base, log_id) if log_id is not None else None


def _spool_paths_for_status(base: Path, socket_path) -> tuple[Path, ...]:
    known = held_spool_paths(base, socket_path=socket_path)
    pattern = f"{base.stem}.*{base.suffix}"
    archive_suffix = f".refused{base.suffix}"
    # Only names AQT gives a queue (spool_for_target: 64 hex digits); a backup copy beside them is no queue.
    named = re.compile(rf"{re.escape(base.stem)}\.[0-9a-f]{{64}}{re.escape(base.suffix)}")
    other = sorted(path for path in base.parent.glob(pattern) if named.fullmatch(path.name) and path.is_file())
    # An archive can outlast the queue it came from. Reverse the archive filename to find its queue.
    archived = sorted(queue for archive in _refused_file(base).parent.glob(pattern)
                      if archive.name.endswith(archive_suffix) and archive.is_file()
                      for queue in [base.with_name(archive.name.removesuffix(archive_suffix) + base.suffix)]
                      if queue in known or named.fullmatch(queue.name))
    return tuple(dict.fromkeys((*known, *other, *archived)))


def target_spool_status(*, base: Path | None = None, meta_path: Path | None = None,
                        socket_path: str | os.PathLike | None = None,
                        nofollow: bool = False) -> dict:
    """Count the active queue and show held files, including private egress files in trail status."""
    active_base = base or shared_spool_base()
    metadata = meta_path or trail_metadata_path()
    active = _known_spool(active_base, metadata)
    status = (spool_status(active, nofollow=nofollow) if active is not None
              else {"spooled": 0, "waiting": 0, "unreadable": 0, "refused": 0})
    paths = _spool_paths_for_status(active_base, socket_path)
    bound = {active}
    if base is None:
        private = egress_spool_base()
        bound.add(_known_spool(private, metadata))
        paths += _spool_paths_for_status(private, socket_path)
    held = []
    for path in paths:
        if path == active:
            continue
        archive = _refused_file(path)
        if path in bound and not archive.is_file():
            continue
        try:
            # Never wait for another queue's lock (a drain of another trail): show it with an unknown count.
            with spool_batch(path, nofollow=True, blocking=False) as batch:
                if batch.lines and path not in bound:
                    held.append({"path": str(path), "records": len(batch.lines)})
                _count_refused_archive(status, archive)
        except BlockingIOError:
            if path not in bound:
                held.append({"path": str(path), "records": None, "error": "busy: another process is filing it"})
            _count_refused_archive(status, archive)
        except OSError as error:
            if path not in bound:
                held.append({"path": str(path), "records": None, "error": f"cannot read spool: {error}"})
            _count_refused_archive(status, archive)
    if held:
        status.update(held_back=held, held_back_note=HELD_SPOOL_NOTE)
    return status


def held_spool_summary(status: dict) -> str:
    if not status.get("held_back"):
        return ""
    lines = [status["held_back_note"]]
    for entry in status["held_back"]:
        detail = entry["error"] if entry["records"] is None else f"{entry['records']} record(s)"
        lines.append(f"  {entry['path']} ({detail})")
    return "\n".join(lines)


def refused_spool_summary(status: dict) -> str:
    return "\n".join(f"Original lines saved in {entry['path']} ({entry['unreadable']} unreadable, {entry['refused']} refused)"
                     for entry in status.get("refused_archives", []))


class JsonlSink:
    """Append-only JSON-lines file. Does not chain; aqt-trail does."""

    def __init__(self, path: str | os.PathLike):
        self.path = Path(path)

    def append(self, record: dict) -> dict:
        errors = validate_record(record)
        if errors:
            raise SinkError("; ".join(errors))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_APPEND | platform.O_BINARY, 0o600)
        with os.fdopen(fd, "ab") as handle:
            platform.lock(handle)
            try:
                handle.write(canonical_json(record) + b"\n")
                handle.flush()
                os.fsync(handle.fileno())
            finally:
                platform.unlock(handle)
        return record


def writer_request(address: str | os.PathLike, payload: dict, *, timeout: float = 5.0) -> dict:
    """One request to the aqt-trail writer at ``address`` and its answer: over its Unix socket, or on
    Windows over its named pipe (``\\\\.\\pipe\\…``, ``aqt_evidence.pipes``). ``SinkUnavailable`` when
    nothing answers there, ``SinkError`` for an unreadable answer."""
    data = canonical_json(payload) + b"\n"
    if platform.is_pipe(address):
        if not platform.IS_WINDOWS:
            raise SinkUnavailable(f"aqt-trail pipe {address}: named pipes exist only on Windows")
        from . import pipes
        try:
            raw = pipes.request(str(address), data, timeout=timeout)
        except OSError as error:
            raise SinkUnavailable(f"aqt-trail pipe {address}: {error}") from error
    elif not hasattr(socket, "AF_UNIX"):
        raise SinkUnavailable(platform.not_available(f"the aqt-trail socket {address}", "no Unix sockets; the "
                                                     "writer listens on a named pipe (\\\\.\\pipe\\…)"))
    else:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.settimeout(timeout)
            try:
                client.connect(str(address))
                client.sendall(data)
                client.shutdown(socket.SHUT_WR)
                chunks = []
                while chunk := client.recv(65536):
                    chunks.append(chunk)
            except OSError as error:
                raise SinkUnavailable(f"aqt-trail socket {address}: {error}") from error
        raw = b"".join(chunks)
    try:
        return json.loads(raw.decode("utf-8"))
    except ValueError as error:
        raise SinkError("aqt-trail sent an unreadable response") from error


class SocketSink:
    """Client for an aqt-trail writer listening on a Unix socket (a named pipe on Windows)."""

    def __init__(self, path: str | os.PathLike, *, timeout: float = 5.0, spool: bool = True,
                 spool_path: str | os.PathLike | None = None):
        self.path, self.timeout = str(path), timeout
        self.spool, self.spool_path = spool, spool_path
        self.last_spooled = False

    def request(self, payload: dict) -> dict:
        return writer_request(self.path, payload, timeout=self.timeout)

    def append(self, record: dict) -> dict:
        """Send ``record``; on a temporary writer failure spool it (unless ``spool=False``).
        Returns the stored record, or the record itself when spooled."""
        self.last_spooled = False
        log_id = socket_path = None
        try:
            log_id = local_trail_id(trail_metadata_path())
            socket_path = self.path
            return append_to_writer(self.request, record, log_id)
        except (SinkUnavailable, WriterIdentityError) as error:
            if not self.spool:
                raise
            base = Path(self.spool_path) if self.spool_path else shared_spool_base()
            spool = spool_for_target(base, log_id, socket_path=socket_path)
            errors = validate_record(record)
            if errors:
                raise SinkError("; ".join(errors))
            try:
                append_spool_bytes(spool, canonical_json(record) + b"\n")
            except OSError as error:
                raise SpoolWriteError(spool, error) from error
            self.last_spooled = True
            reason = (str(error).rstrip(".") if isinstance(error, WriterIdentityError)
                      else f"could not write to the writer at {self.path}")
            _warn_once(f"{reason}. Records are spooled to {spool}")
            return record


def _trail_location(environ) -> tuple[Path, Path]:
    """aqt-trail's state directory and writer socket, computed as ``aqt_trail.config`` does
    (``trail.toml`` ``[trail] state`` and ``[writer] socket``, ``AQT_TRAIL_STATE``, XDG dirs)."""
    config = platform.config_dir() / "trail.toml"
    try:
        with open(config, "rb") as handle:
            values = tomllib.load(handle)
    except (OSError, tomllib.TOMLDecodeError):
        values = {}
    trail, writer = (values.get(name) if isinstance(values.get(name), dict) else {} for name in ("trail", "writer"))
    state = Path(trail.get("state") or environ.get("AQT_TRAIL_STATE") or state_dir() / "trail")
    if writer.get("socket"):
        return state, Path(writer["socket"])
    return state, platform.trail_socket(state)


def trail_metadata_path() -> Path:
    return _trail_location(os.environ)[0] / "trail.json"


def local_trail_id(meta_path: Path) -> str | None:
    """Read the public identity without using the service key or taking the writer lock."""
    try:
        meta = json.loads(meta_path.read_bytes())
    except FileNotFoundError:
        if os.path.lexists(meta_path):
            raise WriterIdentityError(f"cannot read local trail identity {meta_path}") from None
        if any(os.path.lexists(meta_path.with_name(name)) for name in (TRAIL_LOG_NAME, "trail.lock")):
            raise WriterIdentityError(f"missing trail identity {meta_path}; restore the original metadata") from None
        return None
    except (OSError, ValueError, RecursionError):
        raise WriterIdentityError(f"cannot read local trail identity {meta_path}") from None
    local_id = meta.get("log_id") if isinstance(meta, dict) else None
    if not isinstance(local_id, str) or not local_id.strip():
        raise WriterIdentityError(f"missing or invalid log_id in {meta_path}")
    return local_id


def check_writer_identity(local_id: str | None, head: dict) -> None:
    if local_id is None:
        return
    writer_id = head.get("log_id") if isinstance(head, dict) and head.get("ok") else None
    if not isinstance(writer_id, str) or not writer_id.strip():
        raise WriterIdentityError(f"the writer did not identify itself for local trail {local_id}")
    if local_id != writer_id:
        raise WriterIdentityError(f"The writer serves trail {writer_id}. This trail is {local_id}.",
                                  local_id=local_id, writer_id=writer_id)


def request_for_trail(request, payload: dict, log_id: str | None) -> dict:
    """Check before a write for old writers, and carry the target in case the listener changes."""
    if log_id is not None:
        check_writer_identity(log_id, request({"op": "head"}))
        payload = {**payload, "log_id": log_id}
    reply = request(payload)
    if isinstance(reply, dict) and reply.get("code") == "unauthorized" and "log_id" in reply:
        check_writer_identity(log_id, {"ok": True, "log_id": reply["log_id"]})
    return reply


def append_to_writer(request, record: dict, log_id: str | None) -> dict:
    response = request_for_trail(request, {"op": "append", "record": record}, log_id)
    if response.get("ok"):
        return response["record"]
    code = response.get("code", "error")
    message = f"{code}: {response.get('message', 'append refused')}"
    if code in RETRYABLE_WRITE_CODES:
        raise SinkUnavailable(message)
    raise SinkError(message)


def _ping(path) -> dict | None:
    """The writer's answer to ``{"op": "ping"}``, or None when nothing answers. (aqt-trail
    records a connection that closes without a request as a refused request; a ping stores nothing.)"""
    try:
        answer = SocketSink(path, timeout=PROBE_TIMEOUT, spool=False).request({"op": "ping"})
    except SinkError:
        return None
    return answer if isinstance(answer, dict) else None


def _resolve(environ, *, probe: bool) -> dict:
    def route(kind, target, source, writer=None, warning=None):
        return {"kind": kind, "target": str(target), "source": source, "writer": writer, "warning": warning}

    def answered(target, answer):
        if answer.get("ok"):
            return route("unix", target, source, True)
        return route("unix", target, source, True, f"the aqt-trail writer at {target} refused the check: "
                                                     f"{answer.get('code', 'error')}: {answer.get('message', '')}")

    spec = environ.get("AQT_SINK")
    if spec:
        source = "env"
        if spec.startswith("file:"):
            return route("file", spec[5:], source)
        if not spec.startswith("unix:"):
            raise SinkError("AQT_SINK must start with file: or unix:")
        target = spec[5:]
    else:
        source = "discovered"
        trail, target = _trail_location(environ)
        if not any(os.path.lexists(trail / name) for name in ("trail.json", TRAIL_LOG_NAME)):
            answer = _ping(target)
            if answer is not None:
                return answered(target, answer)
            fallback = state_dir() / "evidence.jsonl"
            return route("file", fallback, "default", False,
                         f"no aqt-trail writer answers at {target}; records go to the fallback file {fallback}, "
                         "not into a trail (aqt-trail init and aqt-trail serve, or set AQT_SINK)")
    if not probe:
        return route("unix", target, source)
    answer = _ping(target)
    if answer is None:
        return route("unix", target, source, False,
                     _spool_warning(target, spool_file(meta_path=_trail_location(environ)[0] / "trail.json",
                                                       socket_path=target)))
    return answered(target, answer)


def resolve_sink(environ: dict | None = None) -> dict:
    """Where ``open_sink()`` sends records, and how sure that is.

    Returns ``kind`` (``"file"`` or ``"unix"``), ``target`` (path), ``source`` (``"env"`` for
    ``AQT_SINK``, ``"discovered"`` for the aqt-trail socket, ``"default"`` for the fallback
    file), ``writer`` (True when a writer answered a ping, False when none did, None when not
    asked: a ``file:`` ``AQT_SINK``) and ``warning`` (None, or why records may be missing from
    the trail). ``environ`` supplies the ``AQT_*`` variables; directories come from the
    process environment, as in ``state_dir()``. A malformed ``AQT_SINK`` raises ``SinkError``.
    """
    return _resolve(os.environ if environ is None else environ, probe=True)


def open_sink(spec: str | None = None) -> Sink:
    """The sink for ``spec`` (``file:PATH`` or ``unix:PATH``) or, without one, for ``resolve_sink()``.
    It only pings when that decides the route (no initialised trail here)."""
    if not spec:
        route = _resolve(os.environ, probe=False)
        spec = f"{route['kind']}:{route['target']}"
    if spec.startswith("file:"):
        return JsonlSink(spec[5:])
    if spec.startswith("unix:"):
        return SocketSink(spec[5:])
    raise SinkError("AQT_SINK must start with file: or unix:")


def read_jsonl(path: str | os.PathLike, *, strict: bool = False) -> Iterator[dict]:
    """Yield records from a JSON-lines file; a bad line raises ``RecordLineError`` (a
    ``SinkError``) with its line number. Blank lines are skipped.

    ``strict=True`` is for verifiers (spec §4): every line must be a record in canonical form
    (``parse_canonical_line``: no duplicate keys, floats, lone surrogates or other bytes than
    the canonical ones), so what is verified is exactly what every reader sees."""
    with open(path, "rb") as handle:
        for number, line in enumerate(handle, 1):
            if not line.strip():
                continue
            try:
                record = parse_canonical_line(line) if strict else json.loads(line)
            except CanonicalError as error:
                raise RecordLineError(path, number, str(error)) from error
            except (ValueError, RecursionError) as error:
                raise RecordLineError(path, number, "not valid JSON") from error
            yield record


TRAIL_LOG_NAME = "trail.jsonl"


def evidence_sources(environ: dict | None = None) -> list[Path]:
    """Files other tools read records from: ``AQT_EVIDENCE`` (paths separated by ``os.pathsep``:
    a colon, a semicolon on Windows) or, by
    default, the aqt-trail log, the sink file and the identified trail's spool, when they exist."""
    environ = os.environ if environ is None else environ
    if environ.get("AQT_EVIDENCE"):
        return [Path(part) for part in environ["AQT_EVIDENCE"].split(os.pathsep) if part]
    sink = environ.get("AQT_SINK", "")
    trail = _trail_location(environ)[0]
    candidates = [trail / TRAIL_LOG_NAME]
    candidates.append(Path(sink[5:]) if sink.startswith("file:") else state_dir() / "evidence.jsonl")
    if path := _known_spool(shared_spool_base(), trail / "trail.json"):
        candidates.append(path)
    unique = list(dict.fromkeys(candidates))
    return [path for path in unique if path.exists()]


def _same_content(first: dict, second: dict) -> bool:
    try:
        return record_content_hash(first) == record_content_hash(second)
    except CanonicalError:
        return False


def iter_evidence(paths: list[Path] | None = None, *, conflicts: list[dict] | None = None) -> Iterator[dict]:
    """All records from ``paths`` (default ``evidence_sources()``), file by file, deduplicated by id.

    aqt-trail logs (files named ``trail.jsonl``) are read first, then the other files in the
    given order, so a record in a side file (sink file, spool) can neither hide nor replace a
    trail record with the same id. The first copy of an id is used. A later copy with other
    content (``record_content_hash`` differs) is not used and is reported as a conflict
    ``{"id", "kept", "dropped"}`` (file paths): appended to ``conflicts`` when a list is given,
    otherwise printed once as a warning on stderr. Copies with the same content (a spooled
    record that the trail stored later) are deduplicated silently."""
    paths = evidence_sources() if paths is None else list(paths)
    ordered = [path for path in paths if Path(path).name == TRAIL_LOG_NAME]
    ordered += [path for path in paths if Path(path).name != TRAIL_LOG_NAME]
    seen: dict[str, tuple[str, dict]] = {}
    for path in ordered:
        for record in read_jsonl(path):
            identity = record.get("id") if isinstance(record, dict) else None
            if not isinstance(identity, str) or not identity:
                yield record
                continue
            if identity in seen:
                kept_path, kept = seen[identity]
                if not _same_content(kept, record):
                    conflict = {"id": identity, "kept": kept_path, "dropped": str(path)}
                    if conflicts is not None:
                        conflicts.append(conflict)
                    else:
                        _warn_once(f"record {identity} in {path} differs from the copy in {kept_path}; "
                                   f"only the copy in {kept_path} is used")
                continue
            seen[identity] = (str(path), record)
            yield record
