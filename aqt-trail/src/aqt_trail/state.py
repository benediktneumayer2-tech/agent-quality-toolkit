"""Creating and opening a trail state directory."""

from __future__ import annotations

import json
import os
from contextlib import ExitStack, nullcontext
from pathlib import Path

from aqt_evidence import Signer, generate_key, load_public_key, load_signer, platform, utc_now

from .config import Config
from .writer import TrailWriter, writer_lock


def _has_writer_history(config: Config) -> bool:
    return os.path.lexists(config.trail_path) or os.path.lexists(config.state / "trail.lock")


def _missing_identity(config: Config) -> FileNotFoundError:
    hint = "restore the original metadata" if _has_writer_history(config) else "run 'aqt-trail init' first"
    return FileNotFoundError(f"missing trail identity {config.meta_path}; {hint}")


def _read_identity(config: Config) -> dict:
    try:
        meta = config.meta()
    except FileNotFoundError:
        raise _missing_identity(config) from None
    except (ValueError, RecursionError):
        raise ValueError(f"cannot read trail identity {config.meta_path}: invalid JSON") from None
    if not isinstance(meta, dict):
        raise ValueError(f"invalid trail identity {config.meta_path}: expected a JSON object")
    for field in ("log_id", "key_id"):
        if not isinstance(meta.get(field), str) or not meta[field].strip():
            raise ValueError(f"missing or invalid {field} in trail identity {config.meta_path}")
    return meta


def _load_key(loader, path: Path, label: str):
    try:
        return loader(path)
    except FileNotFoundError:
        raise FileNotFoundError(f"missing {label} service key {path}") from None
    except (ValueError, TypeError) as error:
        raise ValueError(f"cannot read {label} service key {path}: {error}") from None


def _service_signer(config: Config, meta: dict | None = None) -> Signer:
    private = config.key_path
    public = Path(f"{private}.pub")
    signer = _load_key(load_signer, private, "private")
    if meta is not None and signer.key_id != meta["key_id"]:
        raise ValueError(f"private service key {private} does not match key_id in {config.meta_path}")
    _, public_key = _load_key(load_public_key, public, "public")
    if public_key.public_bytes_raw() != signer.public_key.public_bytes_raw():
        raise ValueError(f"public service key {public} does not match private service key {private}")
    return signer


def check_identity(config: Config) -> dict:
    """Check the local writer's identity without opening or repairing the log."""
    # Before the first open there is no log to guard or writer lock to leave as a startup marker.
    with writer_lock(config.state) if _has_writer_history(config) else nullcontext():
        meta = _read_identity(config)
        _service_signer(config, meta)
        return meta


def init_state(config: Config, *, log_id: str | None = None) -> dict:
    """Create the state directory, the service key and ``trail.json``. Idempotent."""
    config.state.mkdir(parents=True, exist_ok=True, mode=0o700)
    if os.path.lexists(config.meta_path) or _has_writer_history(config):
        return check_identity(config)
    if not str(config.section("writer")["log_mode"]).endswith("40"):
        platform.make_private(config.state, directory=True)
    if not os.path.lexists(config.key_path) and not os.path.lexists(f"{config.key_path}.pub"):
        generate_key(config.key_path)  # unencrypted: the writer must start unattended
    signer = _service_signer(config)
    meta = {"log_id": log_id or f"trail_{os.urandom(8).hex()}", "key_id": signer.key_id, "created": utc_now()}
    # Concurrent first-time setups can only create the identity once.
    with config.meta_path.open("x", encoding="utf-8") as handle:
        handle.write(json.dumps(meta, indent=2) + "\n")
    return meta


def service_keys(config: Config) -> dict:
    """Public keys of this trail's writer (all ``keys/*.pub`` in the state directory)."""
    keys = {}
    for path in sorted((config.state / "keys").glob("*.pub")):
        key_id, public = load_public_key(path)
        keys[key_id] = public
    return keys


def open_writer(config: Config) -> TrailWriter:
    if not os.path.lexists(config.meta_path) and not _has_writer_history(config):
        raise _missing_identity(config)
    with ExitStack() as locked:
        locked.enter_context(writer_lock(config.state))
        meta = _read_identity(config)
        signer = _service_signer(config, meta)
        writer = TrailWriter(config.state, signer, meta["log_id"],
                             clock_jump_ms=int(config.section("writer")["clock_jump_ms"]),
                             file_mode=int(str(config.section("writer")["log_mode"]), 8))
        return writer.open(locked=locked)


def read_records(path: str | os.PathLike) -> list[dict]:
    path = Path(path)
    if not path.exists():
        return []
    records = []
    with open(path, "rb") as handle:
        for line in handle:
            if line.strip():
                records.append(json.loads(line))
    return records
