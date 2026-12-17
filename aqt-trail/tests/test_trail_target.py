"""Trail clients and the writer can select different states while sharing one socket."""

import json
import os
import subprocess
import sys
import time
from contextlib import contextmanager

import pytest

from aqt_evidence import SocketSink, canonical_json, open_sink, platform, state_dir, verify_chain
from aqt_evidence.sink import append_spool_bytes, shared_spool_base, spool_for_target
from aqt_trail import cli
from aqt_trail.client import TrailClient, spool_append
from aqt_trail.config import load_config
from aqt_trail.state import init_state, open_writer, read_records, service_keys

from conftest import event


WRITER = """
import sys
from pathlib import Path

from aqt_trail import server
from aqt_trail.config import load_config
from aqt_trail.writer import TrailWriter

ready, fail_write, trigger, timer_ran = map(Path, sys.argv[1:])
append = TrailWriter.append
drain = server.drain_local_spool
service_actions = server._TrailService.service_actions

def append_with_failure(self, record, observed):
    if fail_write.exists():
        raise OSError("test log write failed")
    return append(self, record, observed)

def observe_drain(*args, **kwargs):
    triggered = trigger.exists()
    result = drain(*args, **kwargs)
    if triggered:
        timer_ran.touch()
    return result

def run_timer_when_triggered(self):
    if trigger.exists():
        service_actions(self)

TrailWriter.append = append_with_failure
server.drain_local_spool = observe_drain
server._TrailService.service_actions = run_timer_when_triggered
config = load_config()
config.section("writer")["drain_interval_s"] = 0.05
server.run_service(config, ready=lambda _: ready.touch(), parent_fd=0)
"""

CLIENT = """
import json
import sys
from pathlib import Path

from aqt_evidence import open_sink
from aqt_trail import cli
from aqt_trail.client import TrailClient
from aqt_trail.config import load_config

live, during_error, probe = json.load(sys.stdin)
fail_write = Path(sys.argv[1])
client = TrailClient(load_config().socket_path)
client.append(live)
fail_write.touch()
try:
    reply = client.request({"op": "append", "record": probe})
    assert reply["code"] == "internal" and "test log write failed" in reply["message"], reply
    open_sink().append(during_error)
finally:
    fail_write.unlink()
raise SystemExit(cli.main(["drain"]))
"""


def wait_for_marker(path, process):
    deadline = time.monotonic() + 10
    while not path.exists() and process.poll() is None and time.monotonic() < deadline:
        time.sleep(0.02)
    assert path.exists(), f"{path.name} not reached by writer (exit {process.poll()})"


@contextmanager
def writer_process(environment, ready, fail_write, trigger, timer_ran):
    with subprocess.Popen([sys.executable, "-c", WRITER, *map(str, (ready, fail_write, trigger, timer_ran))],
                          env=environment, stdin=subprocess.PIPE) as process:
        try:
            wait_for_marker(ready, process)
            yield process
        finally:
            process.stdin.close()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)


def test_spool_records_stay_with_their_trail_across_processes(config, tmp_path):
    local = load_config(state=config.state.with_name("local"))
    init_state(local, log_id="trail_local")
    env_a = {**os.environ, "AQT_TRAIL_STATE": str(config.state)}
    if platform.IS_WINDOWS:
        # The default Windows pipe includes the state path. Use the same pipe to exercise the conflict there too.
        env_a["AQT_SINK"] = f"unix:{config.socket_path}"
    env_b = {**env_a, "AQT_TRAIL_STATE": str(local.state)}
    records = [event("live"), event("during-error")]
    ids = {row["id"] for row in records}
    fail_write, trigger, timer_ran = (tmp_path / name for name in ("fail-write", "run-timer", "timer-ran"))
    legacy = state_dir() / "spool" / "spool.jsonl"
    original = canonical_json(event("unknown-target")) + b"\n"
    append_spool_bytes(legacy, original)

    with writer_process(env_a, tmp_path / "ready-a", fail_write, trigger, timer_ran) as process:
        drained = subprocess.run([sys.executable, "-c", CLIENT, str(fail_write)], env=env_b,
                                 input=json.dumps([*records, event("test-write-error")]), text=True,
                                 capture_output=True, timeout=20)
        assert drained.returncode == 2, drained.stdout + drained.stderr
        assert all(ident in drained.stdout for ident in ("trail_test", "trail_local"))
        trigger.touch()
        wait_for_marker(timer_ran, process)
        assert [row["action"] for row in read_records(config.trail_path) if row["id"] in ids] == []
        assert legacy.read_bytes() == original

    with writer_process(env_b, tmp_path / "ready-b", fail_write, trigger, timer_ran):
        stored = read_records(local.trail_path)
        assert sorted(row["id"] for row in stored if row["id"] in ids) == sorted(ids)
        assert verify_chain(stored, keys=service_keys(local), require_signature=True).ok
        assert legacy.read_bytes() == original


def test_offline_drain_keeps_other_trails_and_legacy_records(config, monkeypatch):
    local = load_config(state=config.state.with_name("local"))
    init_state(local, log_id="trail_local")
    pending = event("local")
    with monkeypatch.context() as patch:
        patch.setenv("AQT_TRAIL_STATE", str(local.state))
        spool_append(pending)
    legacy = state_dir() / "spool" / "spool.jsonl"
    original = canonical_json(event("unknown-target")) + b"\n"
    append_spool_bytes(legacy, original)
    legacy_before = legacy.read_bytes()

    assert cli.main(["drain"]) == 0
    assert read_records(config.trail_path) == []
    assert legacy.read_bytes() == legacy_before
    assert cli.main(["drain", "--state", str(local.state)]) == 0
    assert [row["id"] for row in read_records(local.trail_path) if row["action"] == "local"] == [pending["id"]]
    assert not any(row["action"] == "unknown-target" for row in read_records(local.trail_path))
    assert legacy.read_bytes() == original


@pytest.mark.parametrize("kind", ["unassigned", "socket", "private"])
def test_held_spool_is_reported_and_requires_adoption(env, request, capsys, kind):
    config = load_config()
    pending = event(kind)
    if kind == "unassigned":
        config = request.getfixturevalue("config")
        # A previous writer left history, but the client cannot read the local identity.
        with open_writer(config) as writer:
            writer.write_internal("trail.event", "previous")
        metadata = config.meta_path.read_bytes()
        config.meta_path.unlink()
        path = spool_for_target(shared_spool_base(), None)
        TrailClient(config.socket_path).append(pending)
        config.meta_path.write_bytes(metadata)
    elif kind == "socket":
        path = spool_for_target(shared_spool_base(), None, socket_path=config.socket_path)
        TrailClient(config.socket_path).append(pending)
        assert cli.main(["status", "--json"]) == 0
        status = json.loads(capsys.readouterr().out)
        assert status["waiting"] == 0 and status["held_back"] == [{"path": str(path), "records": 1}]
    else:
        path = spool_for_target(state_dir() / "egress" / "spool.jsonl", None, socket_path=config.socket_path)
        append_spool_bytes(path, canonical_json(pending) + b"\n")
    original = path.read_bytes()
    request.getfixturevalue("server")
    assert cli.main(["drain", "--json"]) == 0
    drained = json.loads(capsys.readouterr().out)
    assert drained["appended"] == 0 and path.read_bytes() == original
    if kind != "private":
        assert str(path) in drained["unassigned_paths"]
    assert cli.main(["status", "--json"]) == 0
    status = json.loads(capsys.readouterr().out)
    assert status["waiting"] == 0 and status["held_back"] == [{"path": str(path), "records": 1}]
    assert "--adopt" in status["held_back_note"]
    assert cli.main(["drain", "--adopt", str(path)]) == 0
    assert path.read_bytes() == b""
    assert sum(row["id"] == pending["id"] for row in read_records(config.trail_path)) == 1


def test_former_socket_spool_requires_matching_address(env, request, monkeypatch, capsys):
    monkeypatch.chdir(env)
    former = (platform.trail_socket(load_config().state.with_name("former"))
              if platform.IS_WINDOWS else "rt/former.sock")
    monkeypatch.setenv("AQT_SINK", f"unix:{former}")
    path = spool_for_target(shared_spool_base(), None, socket_path=former)
    record = event("former-socket")
    client = open_sink()
    client.append(record)
    assert client.last_spooled
    original = path.read_bytes()
    held = [{"path": str(path), "records": 1}]
    assert cli.main(["status", "--json"]) == 0
    assert json.loads(capsys.readouterr().out).get("held_back") == held

    monkeypatch.delenv("AQT_SINK")
    config = request.getfixturevalue("config")
    request.getfixturevalue("server")
    assert cli.main(["status", "--json"]) == 0
    status = json.loads(capsys.readouterr().out)
    assert status["waiting"] == 0 and status.get("held_back") == held

    adopt = ["drain", "--adopt", str(path), "--json"]
    for options in ([], ["--former-address", "unix:rt/wrong.sock"]):
        assert cli.main([*adopt, *options]) == 2
        assert path.read_bytes() == original
        capsys.readouterr()
    assert cli.main([*adopt, "--former-address", f"unix:{former}"]) == 0
    assert json.loads(capsys.readouterr().out)["appended"] == 1
    assert path.read_bytes() == b""
    stored = read_records(config.trail_path)
    assert sum(row["id"] == record["id"] for row in stored) == 1
    assert verify_chain(stored, keys=service_keys(config), require_signature=True).ok


def test_bound_spool_is_held_without_its_metadata(config, request, capsys):
    path = spool_for_target(shared_spool_base(), config.meta()["log_id"])
    record = event("known-trail")
    TrailClient(config.socket_path).append(record)
    original = path.read_bytes()
    metadata = config.meta_path.read_bytes()
    config.meta_path.unlink()

    assert cli.main(["status", "--json"]) == 0
    status = json.loads(capsys.readouterr().out)
    assert status["waiting"] == 0 and status.get("held_back") == [{"path": str(path), "records": 1}]
    assert cli.main(["drain", "--adopt", str(path)]) == 2
    assert path.read_bytes() == original

    config.meta_path.write_bytes(metadata)
    request.getfixturevalue("server")
    foreign = spool_for_target(shared_spool_base(), "trail_other")
    append_spool_bytes(foreign, canonical_json(event("other-trail")) + b"\n")
    foreign_bytes = foreign.read_bytes()
    adopt = ["drain", "--adopt", str(foreign)]
    assert cli.main(adopt) == 2
    assert cli.main([*adopt, "--former-address", f"unix:{config.socket_path}"]) == 2
    assert foreign.read_bytes() == foreign_bytes
    assert cli.main(["drain", "--adopt", str(path)]) == 0
    assert path.read_bytes() == b""
    assert sum(row["id"] == record["id"] for row in read_records(config.trail_path)) == 1


@pytest.mark.parametrize("command", ["head", "status", "drain"])
def test_cli_reports_a_foreign_writer(server, config, monkeypatch, capsys, command):
    local = load_config(state=config.state.with_name("local"))
    init_state(local, log_id="trail_local")
    monkeypatch.setenv("AQT_SINK", f"unix:{config.socket_path}")
    args = [command, "--state", str(local.state), "--json"]
    legacy = shared_spool_base()
    original = canonical_json(event("unknown-target")) + b"\n"
    append_spool_bytes(legacy, original)
    if command == "drain":
        args += ["--adopt", str(legacy)]
    assert cli.main(args) == 2
    output = capsys.readouterr()
    assert all(ident in output.out + output.err for ident in ("trail_test", "trail_local"))
    if command == "status":
        value = json.loads(output.out)
        assert value["writer"] == "conflict" and "head" not in value and value["head_seq"] is None
    else:
        assert server.writer.head not in output.out
    assert legacy.read_bytes() == original


@pytest.mark.parametrize("client_type", [TrailClient, SocketSink])
def test_append_checks_identity_before_sending_to_an_old_writer(config, monkeypatch, client_type):
    client = client_type(config.socket_path)
    ops = []

    def old_writer(payload):
        ops.append(payload["op"])
        if payload["op"] == "head":
            return {"ok": True, "log_id": "trail_other"}
        return {"ok": True, "record": payload["record"]}

    monkeypatch.setattr(client, "request", old_writer)
    record = event()
    assert client.append(record) == record and client.last_spooled
    assert ops == ["head"]


def test_external_spool_can_be_adopted_using_the_writer_config(server, config, tmp_path, monkeypatch):
    settings = tmp_path / "external-writer.toml"
    address = config.socket_path
    settings.write_text(f"[trail]\nstate = {json.dumps(str(config.state))}\n"
                        f"[writer]\nsocket = {json.dumps(str(address))}\n", encoding="utf-8")
    client_state = config.state.with_name("external")
    monkeypatch.setenv("AQT_TRAIL_STATE", str(client_state))
    monkeypatch.setenv("AQT_SINK", f"unix:{address}")
    config.key_path.unlink()
    direct, pending = event("external-direct"), event("external-spooled")

    client = open_sink()
    assert client.append(direct)["id"] == direct["id"] and not client.last_spooled
    server.writer.failed = "test write failure"
    try:
        assert client.append(pending) == pending and client.last_spooled
    finally:
        server.writer.failed = None

    path = spool_for_target(shared_spool_base(), None, socket_path=address)
    assert cli.main(["drain", "--config", str(settings)]) == 0
    assert path.stat().st_size > 0
    assert cli.main(["drain", "--config", str(settings), "--adopt", str(path)]) == 0
    ids = {row["id"] for row in read_records(config.trail_path)}
    assert {direct["id"], pending["id"]} <= ids
    assert not client_state.exists() and not config.key_path.exists()
