"""Regression tests for interrupted trail setup and spool drains."""

import base64
import json
import os
import stat
import threading
import time
from contextlib import closing
from pathlib import Path

import pytest

from aqt_evidence import SinkError, SocketSink, canonical_json, generate_key, platform
from aqt_evidence.sink import append_spool_bytes, shared_spool_base, spool_status
from aqt_trail import cli
from aqt_trail.client import TrailClient, spool_append
from aqt_trail.config import load_config, spool_path
from aqt_trail.server import drain_local_spool
from aqt_trail.state import init_state, open_writer, read_records

from conftest import event, observed_stub


@pytest.mark.parametrize("client_type", [TrailClient, SocketSink])
@pytest.mark.parametrize("code", ["internal", "unavailable"])
def test_write_error_reply_spools_original_and_drains_once(server, config, monkeypatch, client_type, code):
    writer = server.writer
    fail = True
    fsync = os.fsync

    def fail_writer_once(fd):
        nonlocal fail
        if fd == writer._fd and fail:
            fail = False
            raise OSError("test log write failed")
        fsync(fd)

    if code == "internal":
        monkeypatch.setattr(os, "fsync", fail_writer_once)
    else:
        writer.failed = "test writer unavailable"
    record = event("retry")
    client = client_type(config.socket_path)
    try:
        assert client.append(record) == record and client.last_spooled
    finally:
        writer.failed = None
    assert [row["id"] for row in read_records(spool_path())] == [record["id"]]
    assert cli.main(["drain"]) == 0
    assert sum(row["id"] == record["id"] for row in read_records(config.trail_path)) == 1
    assert spool_path().read_bytes() == b""


def test_write_error_reply_reports_when_local_spool_write_fails(config, tmp_path, monkeypatch):
    path = tmp_path / "cannot-write" / "spool.jsonl"
    path.parent.touch()
    client = TrailClient(config.socket_path, spool=path)
    monkeypatch.setattr(client, "request", lambda payload: {"ok": False, "code": "internal", "message": "write failed"})
    with pytest.raises(SinkError, match=r"could not write.*spool"):
        client.append(event())
    assert not client.last_spooled


def test_drain_keeps_batch_when_socket_serves_another_trail(server, config, monkeypatch, capsys):
    local = load_config(state=config.state.with_name("local"))
    init_state(local, log_id="trail_local")
    monkeypatch.setenv("AQT_TRAIL_STATE", str(local.state))
    monkeypatch.setenv("AQT_SINK", f"unix:{config.socket_path}")
    spool_append(event("belongs-to-local"))
    original = spool_path().read_bytes()
    other_log = config.trail_path.read_bytes()

    assert cli.main(["drain", "--state", str(local.state)]) != 0
    output = capsys.readouterr()
    assert all(ident in output.out + output.err for ident in ("trail_local", "trail_test"))
    assert drain_local_spool(server.writer) is None
    assert spool_path().read_bytes() == original and config.trail_path.read_bytes() == other_log
    assert not (local.state / "trail.lock").exists()


def test_timer_drain_does_not_block_manual_drain(server, config, monkeypatch, capsys):
    pending = event("manual")
    spool_append(pending)
    timer_due, timer_started = threading.Event(), threading.Event()
    request, service_actions = TrailClient.request, server.service_actions

    def run_due_timer():
        if timer_due.is_set() and not timer_started.is_set():
            server._last_drain = time.monotonic() - server.drain_interval_s
            timer_started.set()
        service_actions()

    def with_timer(self, payload):
        reply = request(self, payload)
        if payload["op"] == "head":
            timer_due.set()
            assert timer_started.wait(5)
        return reply

    monkeypatch.setattr(server, "service_actions", run_due_timer)
    monkeypatch.setattr(TrailClient, "request", with_timer)
    monkeypatch.setattr(cli, "_client", lambda cfg, timeout=5: TrailClient(cfg.socket_path, timeout=1))
    code = cli.main(["drain", "--json"])
    result = json.loads(capsys.readouterr().out)
    assert code == 0 and result["appended"] == 1 and result["waiting"] == 0, result
    assert sum(row["id"] == pending["id"] for row in read_records(config.trail_path)) == 1


@pytest.mark.parametrize("command", [("checkpoint",), ("head", "--export")])
def test_checkpoint_commands_refuse_the_wrong_trail(server, config, monkeypatch, capsys, command):
    local = load_config(state=config.state.with_name("local"))
    init_state(local, log_id="trail_local")
    monkeypatch.setenv("AQT_SINK", f"unix:{config.socket_path}")
    original = config.trail_path.read_bytes()
    request = TrailClient.request
    ops = []

    def observe_requests(self, payload):
        ops.append(payload["op"])
        return request(self, payload)

    monkeypatch.setattr(TrailClient, "request", observe_requests)
    assert cli.main([*command, "--state", str(local.state)]) == 2
    error = capsys.readouterr().err
    assert "trail_local" in error and "trail_test" in error
    assert ops == ["ping", "head"]
    assert config.trail_path.read_bytes() == original and not config.checkpoints_path.exists()


@pytest.mark.parametrize("op", ["append", "checkpoint"])
def test_writer_checks_target_before_mutating_the_trail(server, config, op):
    original = config.trail_path.read_bytes()
    reply = TrailClient(config.socket_path).request({
        "op": op, "log_id": "trail_local", "record": event(), "export": True})
    assert not reply["ok"] and "trail_local" in reply["message"] and "trail_test" in reply["message"]
    assert config.trail_path.read_bytes() == original and not config.checkpoints_path.exists()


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
    archive = Path(spool_status(path)["refused_path"])
    assert archive.parent == path.parent.parent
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
    archive = Path(result["refused_path"])
    saved = [json.loads(line) for line in archive.read_bytes().splitlines()]
    assert [(row["line"], base64.b64decode(row["raw_base64"])) for row in saved] == [
        (3, refused), (4, unreadable)]
    assert "writer-owned field" in saved[0]["reason"] and "UTF-8" in saved[1]["reason"]
    assert platform.IS_WINDOWS or stat.S_IMODE(archive.stat().st_mode) == 0o600
    assert not path.read_bytes()

    assert cli.main(["status", "--json"]) == 0
    status = json.loads(capsys.readouterr().out)
    assert (status["waiting"], status["unreadable"], status["refused"]) == (0, 1, 1)


def test_adopt_reports_incomplete_delivery(server, capsys):
    path = shared_spool_base()
    good = canonical_json(event("deliver")) + b"\n"
    refused = canonical_json({**event("refuse"), "chain": {}}) + b"\n"
    unreadable = b"\xffbroken\n"
    append_spool_bytes(path, good + refused + unreadable)

    code = cli.main(["drain", "--adopt", str(path), "--json"])
    result = json.loads(capsys.readouterr().out)
    assert (result["appended"], result["refused"], result["unreadable"], result["waiting"]) == (1, 1, 1, 0)
    archive = Path(result["refused_path"])
    saved = [json.loads(line) for line in archive.read_bytes().splitlines()]
    assert [base64.b64decode(row["raw_base64"]) for row in saved] == [refused, unreadable]
    assert path.read_bytes() == b""
    assert code == 1


def test_legacy_drain_keeps_whole_batch_when_refusals_have_no_positions(config, monkeypatch, capsys):
    spool_append(event("maybe-stored"))
    spool_append({**event("refuse"), "chain": {}})
    path = spool_path()
    original = path.read_bytes()

    def legacy_reply(self, payload):
        if payload["op"] == "ping":
            return {"ok": True, "version": "0.4.0"}
        if payload["op"] == "head":
            return {"ok": True, "log_id": config.meta()["log_id"]}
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
        if path.name.endswith(".refused.jsonl"):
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
