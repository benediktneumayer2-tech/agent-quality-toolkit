"""Regression tests for interrupted trail setup and spool drains."""

import base64
import json
import stat
from contextlib import closing

import pytest

from aqt_evidence import SocketSink, canonical_json, generate_key, platform
from aqt_trail import cli
from aqt_trail.client import TrailClient, spool_append
from aqt_trail.config import spool_path
from aqt_trail.server import drain_local_spool
from aqt_trail.state import init_state, open_writer, read_records

from conftest import event, observed_stub


def test_reinit_preserves_existing_log_without_metadata(config):
    with closing(open_writer(config)) as writer:
        writer.append(event(), observed_stub())
    public = config.key_path.with_suffix(".key.pub")
    original = {path: path.read_bytes() for path in (config.trail_path, public)}
    config.meta_path.unlink()
    config.key_path.unlink()

    with pytest.raises((OSError, ValueError), match=r"missing .*trail\.json"):
        init_state(config, log_id="another_trail")
    assert not config.meta_path.exists() and not config.key_path.exists()
    assert all(path.read_bytes() == data for path, data in original.items())


@pytest.mark.parametrize("part", ["service.key", "service.key.pub"])
def test_writer_rejects_another_service_key_before_touching_log(config, tmp_path, part):
    with closing(open_writer(config)) as writer:
        writer.append(event(), observed_stub())
    other = tmp_path / "other" / "service.key"
    generate_key(other)
    target = config.key_path.with_name(part)
    original_key = target.read_bytes()
    target.write_bytes(other.with_name(part).read_bytes())
    with config.trail_path.open("ab") as handle:
        handle.write(b'{"torn"')
    original = {path: path.read_bytes() for path in (config.trail_path, config.meta_path, target)}

    with pytest.raises(ValueError, match=rf"{part}.*does not match"):
        open_writer(config).close()
    assert all(path.read_bytes() == data for path, data in original.items())
    target.write_bytes(original_key)
    with closing(open_writer(config)) as writer:
        assert writer.seq == 1  # the writer lock was released and the tail repair can proceed


@pytest.mark.parametrize("transport", [TrailClient, SocketSink])
def test_torn_shared_spool_line_isolated_at_next_append(config, transport):
    path = spool_path()
    path.parent.mkdir(parents=True)
    torn = b'{"incomplete":'
    path.write_bytes(torn)
    record = event("next")

    assert transport(config.socket_path).append(record) == record
    with closing(open_writer(config)) as writer:
        drain_local_spool(writer)
    assert any(row["id"] == record["id"] for row in read_records(config.trail_path))
    archive = path.parent.parent / "spool.refused.jsonl"
    saved = json.loads(archive.read_bytes())
    assert saved["line"] == 1 and base64.b64decode(saved["raw_base64"]) == torn + b"\n"


def test_socket_drain_archives_originals_and_reports_counts(server, config, capsys):
    path = spool_path()
    path.parent.mkdir(parents=True)
    good = event("keep")
    refused = canonical_json({**event("refuse"), "chain": {}}) + b"\r\n"
    unreadable = b"\xffbroken\n"
    path.write_bytes(canonical_json(good) + b"\n\n" + refused + unreadable)

    assert cli.main(["drain", "--json"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert {key: result[key] for key in ("appended", "refused", "unreadable", "waiting")} == {
        "appended": 1, "refused": 1, "unreadable": 1, "waiting": 0}
    archive = path.parent.parent / "spool.refused.jsonl"
    saved = [json.loads(line) for line in archive.read_bytes().splitlines()]
    assert [(row["line"], base64.b64decode(row["raw_base64"])) for row in saved] == [
        (3, refused), (4, unreadable)]
    assert "writer-owned field" in saved[0]["reason"] and "UTF-8" in saved[1]["reason"]
    assert platform.IS_WINDOWS or stat.S_IMODE(archive.stat().st_mode) == 0o600
    assert not path.read_bytes()

    assert cli.main(["status", "--json"]) == 0
    status = json.loads(capsys.readouterr().out)
    assert (status["waiting"], status["unreadable"], status["refused"]) == (0, 1, 1)


def test_legacy_drain_keeps_whole_batch_when_refusals_have_no_positions(config, monkeypatch, capsys):
    spool_append(event("maybe-stored"))
    spool_append({**event("refuse"), "chain": {}})
    path = spool_path()
    original = path.read_bytes()

    def legacy_reply(self, payload):
        if payload["op"] == "ping":
            return {"ok": True, "version": "0.4.0"}
        return {"ok": True, "appended": 1, "already_stored": 0, "refused": 1, "gap": None}

    monkeypatch.setattr(TrailClient, "request", legacy_reply)
    assert cli.main(["drain", "--json"]) != 0
    assert path.read_bytes() == original
    result = json.loads(capsys.readouterr().out)
    assert result["waiting"] == 2 and result["refused"] == 1


def test_archive_write_error_keeps_spool(server, config, monkeypatch):
    spool_append({**event("refuse"), "chain": {}})
    path = spool_path()
    original = path.read_bytes()
    real_open = platform.open_nofollow

    def fail_archive(path, *args):
        if path.name == "spool.refused.jsonl":
            raise PermissionError("could not write the refused spool")
        return real_open(path, *args)

    monkeypatch.setattr(platform, "open_nofollow", fail_archive)
    assert cli.main(["drain"]) != 0
    assert path.read_bytes() == original


@pytest.mark.parametrize("command", [("checkpoint",), ("head",), ("head", "--export"), ("drain",)])
def test_offline_command_opens_populated_trail_once(config, command):
    with closing(open_writer(config)) as writer:
        writer.append(event("before"), observed_stub())
    pending = event("pending")
    spool_append(pending)

    assert cli.main(list(command)) == 0
    assert cli.main(["verify"]) == 0
    if command == ("drain",):
        assert any(row["id"] == pending["id"] for row in read_records(config.trail_path))
