"""Client side: send records to the writer, spool them when it is down.

The spool is the shared file of aqt-spec spec §10.4,
``$XDG_STATE_HOME/aqt/spool/spool.jsonl`` (locked, mode 0600), so records
spooled by ``aqt_evidence.SocketSink`` and by this client are drained together.
"""

from __future__ import annotations

import json
import os
from contextlib import contextmanager
from pathlib import Path

from aqt_evidence import SinkError, validate_record, writer_request
from aqt_evidence.sink import RETRYABLE_WRITE_CODES, SpoolWriteError, append_spool_bytes, spool_batch

from .config import spool_path


class TrailRefused(SinkError):
    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code, self.message = code, message


def request(socket_path: str | os.PathLike, payload: dict, *, timeout: float = 5.0) -> dict:
    """One request to the writer (its Unix socket, or its named pipe on Windows); ``SinkError`` when it
    cannot be reached or answers unreadably."""
    return writer_request(socket_path, payload, timeout=timeout)


def spool_append(record: dict, path: str | os.PathLike | None = None) -> Path:
    path = Path(path) if path else spool_path()
    append_spool_bytes(path, json.dumps(record, ensure_ascii=False, sort_keys=True).encode("utf-8") + b"\n")
    return path


@contextmanager
def locked_spool(path: str | os.PathLike | None = None):
    """Yield the spooled entries under the spool lock; call ``clear()`` once they are stored.

    An unparseable line is passed on as a string, so the writer records it as
    a refusal instead of dropping it silently.
    """
    with spool_batch(path or spool_path()) as batch:
        yield batch.records, batch.clear


class TrailClient:
    """An ``aqt_evidence`` sink that talks to the writer and spools when it is unavailable."""

    def __init__(self, socket_path: str | os.PathLike, *, spool: str | os.PathLike | None = None,
                 timeout: float = 5.0, use_spool: bool = True):
        self.socket_path, self.spool, self.timeout, self.use_spool = socket_path, spool, timeout, use_spool
        self.last_spooled = False

    def request(self, payload: dict) -> dict:
        return request(self.socket_path, payload, timeout=self.timeout)

    def append(self, record: dict) -> dict:
        self.last_spooled = False
        try:
            response = self.request({"op": "append", "record": record})
        except SinkError:
            if not self.use_spool:
                raise
        else:
            if response.get("ok"):
                return response["record"]
            if not self.use_spool or response.get("code") not in RETRYABLE_WRITE_CODES:
                raise TrailRefused(response.get("code", "internal"), response.get("message", "append refused"))
        # A writer failure may leave the outcome unknown. A later drain checks the same record ID.
        errors = validate_record(record)
        if errors:
            raise SinkError("; ".join(errors))
        path = self.spool or spool_path()
        try:
            spool_append(record, path)
        except OSError as error:
            raise SpoolWriteError(path, error) from error
        self.last_spooled = True
        return record
