"""Status of held-back spool files: never wait for another queue's lock, and only count files AQT names."""

import hashlib
import threading

from aqt_evidence import platform
from aqt_evidence.sink import target_spool_status


def _held_name(base, target):
    return base.with_name(f"{base.stem}.{hashlib.sha256(target.encode()).hexdigest()}{base.suffix}")


def _status(tmp_path):
    base = tmp_path / "spool" / "spool.jsonl"
    return base, lambda: target_spool_status(base=base, meta_path=tmp_path / "trail" / "trail.json",
                                             socket_path=tmp_path / "rt" / "trail.sock")


def test_a_locked_held_file_does_not_block_status(tmp_path):
    base, status = _status(tmp_path)
    base.parent.mkdir()
    held = _held_name(base, "trail:other-trail")
    held.write_text('{"type": "x"}\n')
    result = {}
    with open(held, "r+b") as handle:
        platform.lock(handle)                     # another trail's drain holds this queue
        worker = threading.Thread(target=lambda: result.update(status()), daemon=True)
        worker.start()
        worker.join(timeout=5)
        assert not worker.is_alive(), "status waited for another queue's lock"
        platform.unlock(handle)
    assert [(entry["path"], entry["records"]) for entry in result["held_back"]] == [(str(held), None)]


def test_status_ignores_files_aqt_did_not_name(tmp_path):
    base, status = _status(tmp_path)
    base.parent.mkdir()
    (base.parent / "spool.backup.jsonl").write_text('{"type": "x"}\n')
    (base.parent / "spool.backup.refused.jsonl").write_text('{"code": "unreadable"}\n')
    held = _held_name(base, "socket:/former.sock")
    held.write_text('{"type": "x"}\n')
    result = status()
    assert [entry["path"] for entry in result["held_back"]] == [str(held)]
    assert "refused_archives" not in result
