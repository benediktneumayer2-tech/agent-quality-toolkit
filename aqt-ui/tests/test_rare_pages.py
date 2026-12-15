"""The keys of the rare pages that replace a terminal: disconnect a project, switch test mode off, use the built-in
review values; and the log check of a past session (its log against the hash AQT wrote to the audit trail). Each
change is refused in read-only mode and from an agent, and the settings changes go on record."""

import sys

import pytest
from conftest import SIGNER, trail_records

from aqt_ui.guard import Mode

AGENT = ["python3", "claude", "systemd"]


def refusing_clients(ui_factory, **options):
    for client in (ui_factory(mode=Mode(False, "started with --read-only", explicit=True), **options),
                   ui_factory(peer=AGENT, **options)):
        client.login()
        yield client


def test_disconnect_a_project_keeps_the_rest_of_ui_toml(env, ui_factory):
    one, two = env / "one", env / "two"
    one.mkdir()
    toml = env / "config/aqt/ui.toml"
    toml.parent.mkdir(parents=True)
    # TOML literal strings: Windows paths have backslashes.
    toml.write_text(f"# my settings\nreview_due_days = 9\n[changes]\nprojects = ['{one}', '{two}']   # two is gone\n")
    for client in refusing_clients(ui_factory):
        assert client.post("/api/projects/disconnect", {"project": str(one)})[0] == 403
    client = ui_factory()
    client.login()
    assert client.post("/api/projects/disconnect", {"project": str(env / "never")})[0] == 400
    status, data, _ = client.post("/api/projects/disconnect", {"project": str(one)})
    assert status == 200 and data["ok"] and data["removed"] == [str(one)], data
    text = toml.read_text()
    assert "# my settings" in text and "review_due_days = 9" in text and str(two) in text and str(one) not in text
    assert client.get("/api/session")[1]["projects"] == [str(two)]
    status, data, _ = client.post("/api/projects/disconnect", {"project": str(two)})      # a folder that is gone
    assert status == 200 and data["ok"]
    assert str(two) not in toml.read_text() and one.is_dir()


def test_switch_test_mode_off_on_record(trail, signer, ui_factory, env):
    toml = env / "config/aqt/trail.toml"
    toml.parent.mkdir(parents=True, exist_ok=True)
    toml.write_text('# the time stamps\n[anchor]\ntsa_url = "test:"\ntest_tsa = true\n')
    client = ui_factory()
    client.login()
    assert "test_mode" in {n["code"] for n in client.get("/api/overview")[1]["needs"]}
    for refusing in refusing_clients(ui_factory):
        assert refusing.post("/api/settings/test-mode", {"on": False})[0] == 403
    assert client.post("/api/settings/test-mode", {"on": True})[0] == 400
    status, data, _ = client.post("/api/settings/test-mode", {"on": False})
    assert status == 200 and data["ok"] and data["changed"], data
    text = toml.read_text()
    assert "test_tsa" not in text and 'tsa_url = "test:"' in text and "# the time stamps" in text
    record = next(r for r in trail_records(trail) if r["id"] == data["record_id"])
    assert record["type"] == "ui.test_mode.off" and record["actor"]["id"] == SIGNER and record["actor"]["kind"] == "human"
    assert record["before"] == {"test_tsa": True}
    assert "test_mode" not in {n["code"] for n in client.get("/api/overview")[1]["needs"]}
    assert client.post("/api/settings/test-mode", {"on": False})[1] == {"ok": True, "changed": False}


def test_use_the_built_in_review_values_on_record(trail, signer, ui_factory, env):
    toml = env / "config/aqt/trail.toml"
    toml.parent.mkdir(parents=True, exist_ok=True)
    toml.write_text("[review]\nrepeated_failures = 100000\n# kept\n")
    client = ui_factory(quality_module=True)
    client.login()
    differs = client.get("/api/trail/status")[1]["status"]["review_profile"]["differs_from_builtin"]
    for refusing in refusing_clients(ui_factory, quality_module=True):
        assert refusing.post("/api/trail/review-params/reset", {"params": differs})[0] == 403
    stale = {key: {**value, "value": 5} for key, value in differs.items()}
    assert client.post("/api/trail/review-params/reset", {"params": stale})[0] == 409
    status, data, _ = client.post("/api/trail/review-params/reset", {"params": differs})
    assert status == 200 and data["ok"] and data["reset"] == ["repeated_failures"], data
    assert "repeated_failures" not in toml.read_text() and "# kept" in toml.read_text()
    record = next(r for r in trail_records(trail) if r["id"] == data["record_id"])
    assert record["type"] == "ui.review_params.reset" and record["actor"]["id"] == SIGNER
    assert record["before"] == {"repeated_failures": 100000} and record["after"] == {"repeated_failures": 3}
    assert "review_params" not in {n["code"] for n in client.get("/api/overview")[1]["needs"]}


@pytest.mark.skipif(sys.platform != "linux", reason="observed sessions are recorded on Linux")
def test_the_log_check_compares_the_session_log_with_the_trail(trail, ui_factory):
    from aqt_ui.activity import SessionLog, new_session
    sid, directory = new_session()
    log = SessionLog(directory)
    session = {"id": sid, "project": "/nowhere", "harness": "claude", "started": "2026-12-01T10:00:00+00:00",
               "ended": None, "state": "running", "observed": "full", "coverage": {}, "grants": [], "notes": [],
               "counts": {}, "log_hash": None, "end_reason": None}
    client = ui_factory()
    client.login()
    with log.claim():
        log.save(session)
        log.start(session)
        log.emit("program", argv=["ls"], exit=0)
        assert client.get(f"/api/sessions/{sid}/check")[1]["state"] == "running"
        log.finish("ended", "harness_exited", "2026-12-01T10:01:00+00:00", {"programs": "all", "connections": "all", "files": "all"})
    status, check, _ = client.get(f"/api/sessions/{sid}/check")
    assert status == 200 and check["state"] == "match" and check["recorded_hash"] == check["log_hash"], check
    assert check["recorded_action"] == "ended" and check["record"]
    with open(directory / "events.jsonl", "ab") as journal:      # the log changed after AQT recorded it
        journal.write(b'{"seq": 99, "source": "program", "argv": ["added later"]}\n')
    assert client.get(f"/api/sessions/{sid}/check")[1]["state"] == "differs"
    assert client.get("/api/sessions/s-nothing-here/check")[0] == 404


def test_session_end_proof_recovers_after_save(trail, monkeypatch):
    from aqt_evidence import SinkError, open_sink

    from aqt_ui.activity import COVERAGE, SessionLog, Sessions, new_session
    from aqt_ui.views.trail import TrailView

    sid, directory = new_session()
    log = SessionLog(directory)
    sessions = Sessions(TrailView())
    session = {"id": sid, "project": "/example", "harness": "claude", "started": "2026-12-01T10:00:00+00:00",
               "ended": None, "state": "running", "observed": "full", "coverage": dict(COVERAGE), "end_reason": None}

    def crash_after_save(meta):
        save(meta)
        raise KeyboardInterrupt

    with log.claim():
        start = log.start(session)
        save = log.save
        monkeypatch.setattr(log, "save", crash_after_save)
        with pytest.raises(KeyboardInterrupt):
            log.finish("ended", "harness_exited", "2026-12-01T10:01:00+00:00", COVERAGE, start_record=start)

    pending = sessions.view(sid)
    check_before = sessions.check(sid)
    journal = log.events.read_bytes()
    sink = open_sink()
    attempts = []

    class LostAcknowledgement:
        def append(self, record):
            attempts.append(record)
            stored = sink.append(record)
            if len(attempts) == 1:
                raise SinkError("test acknowledgement lost")
            return stored

    monkeypatch.setattr("aqt_ui.activity.open_sink", LostAcknowledgement)
    with log.claim() as claimed:
        assert claimed
        sessions.recover()
    assert not attempts
    sessions.recover()
    sessions.recover()
    sessions.recover()

    ends = [row for row in trail_records(trail) if row["type"] == "activity.session" and row["action"] == "ended"]
    assert len(ends) == 1
    assert pending["end_proof"] == check_before["state"] == "pending"
    assert attempts == [attempts[0]] * 2 and attempts[0]["id"] == ends[0]["id"]
    assert ends[0]["links"] == [{"rel": "session", "ref": start}]
    assert ends[0]["subject"]["sha256"] == log.read()[1]
    assert sessions.view(sid)["end_proof"] == "delivered"
    assert sessions.check(sid)["state"] == "match"
    assert journal == log.events.read_bytes()


def test_spooled_session_end_proof_waits_for_the_trail(trail, tmp_path, monkeypatch):
    from aqt_evidence import SocketSink
    from aqt_evidence.sink import SinkUnavailable, spool_for_target
    from aqt_trail.client import locked_spool, request

    from aqt_ui.activity import COVERAGE, SessionLog, Sessions, new_session
    from aqt_ui.views.trail import TrailView

    sid, directory = new_session()
    log = SessionLog(directory)
    sessions = Sessions(TrailView())
    session = {"id": sid, "project": "/example", "harness": "pi", "started": "2026-12-01T10:00:00+00:00",
               "ended": None, "state": "running", "observed": "full", "coverage": dict(COVERAGE), "end_reason": None}
    # Drain this test queue explicitly to avoid racing the writer's timer.
    base = tmp_path / "spool.jsonl"
    spool = spool_for_target(base, trail.meta()["log_id"])
    sink = SocketSink(trail.socket_path, spool_path=base)

    def offline(_payload):
        raise SinkUnavailable("test writer offline")

    with log.claim():
        log.start(session)
        monkeypatch.setattr(sink, "request", offline)
        monkeypatch.setattr("aqt_ui.activity.open_sink", lambda: sink)
        log.finish("ended", "harness_exited", "2026-12-01T10:01:00+00:00", COVERAGE)

    for _ in range(2):
        sessions.recover()
        assert sessions.view(sid)["end_proof"] == sessions.check(sid)["state"] == "pending"
    with locked_spool(spool) as (records, clear):
        [record] = records
        assert record["action"] == "ended"
        assert request(trail.socket_path, {"op": "drain", "records": records, "source": "client spool"})["ok"]
        clear()
    assert sessions.view(sid)["end_proof"] == "delivered"
    check = sessions.check(sid)
    assert check["state"] == "match" and check["record"] == record["id"]
    sessions.recover()
    with locked_spool(spool) as (records, _):
        assert not records


def test_session_end_proof_file_retry_after_append_is_idempotent(env, monkeypatch):
    from aqt_evidence import JsonlSink, read_jsonl

    from aqt_ui.activity import COVERAGE, SessionLog, Sessions, new_session

    _, directory = new_session()
    log = SessionLog(directory)
    session = {"id": directory.name, "project": "/example", "harness": "pi", "started": "2026-12-01T10:00:00+00:00",
               "ended": None, "state": "running", "observed": "full", "coverage": dict(COVERAGE), "end_reason": None}
    path = env / "evidence.jsonl"
    monkeypatch.setenv("AQT_SINK", f"file:{path}")
    append = JsonlSink.append

    def crash_after_append(sink, record):
        append(sink, record)
        raise KeyboardInterrupt

    with log.claim(), monkeypatch.context() as crash:
        log.start(session)
        crash.setattr(JsonlSink, "append", crash_after_append)
        with pytest.raises(KeyboardInterrupt):
            log.finish("ended", "harness_exited", "2026-12-01T10:01:00+00:00", COVERAGE)
    records = list(read_jsonl(path))
    assert [record["action"] for record in records] == ["started", "ended"]
    Sessions().recover()
    assert list(read_jsonl(path)) == records


@pytest.mark.skipif(sys.platform != "linux", reason="observed sessions are recorded on Linux")
def test_a_lost_observation_leaves_the_queue_once_marked_as_seen(trail, signer, ui_factory):
    from aqt_ui.activity import SessionLog, new_session
    ids = {}
    for state, reason in (("lost", "tracer_lost"), ("ended", "harness_exited")):
        sid, directory = new_session()
        log = SessionLog(directory)
        session = {"id": sid, "project": "/nowhere/shop", "harness": "claude", "started": "2026-12-01T10:00:00+00:00",
                   "ended": None, "state": "running", "observed": "full", "coverage": {}, "grants": [], "notes": [],
                   "counts": {}, "log_hash": None, "end_reason": None}
        with log.claim():
            log.save(session)
            log.start(session)
            log.finish(state, reason, "2026-12-01T10:01:00+00:00", {"programs": "all", "connections": "all", "files": "all"})
        ids[state] = sid
    client = ui_factory()
    client.login()
    queue = lambda: {n["id"] for n in client.get("/api/overview")[1]["needs"]}       # noqa: E731
    assert f"activity:{ids['lost']}" in queue()
    for refusing in refusing_clients(ui_factory):
        assert refusing.post(f"/api/sessions/{ids['lost']}/seen", {})[0] == 403
    assert client.post(f"/api/sessions/{ids['ended']}/seen", {})[0] == 409      # nothing to mark: fully observed, ended
    status, data, _ = client.post(f"/api/sessions/{ids['lost']}/seen", {})
    assert status == 200 and data["ok"], data
    record = next(r for r in trail_records(trail) if r["id"] == data["record_id"])
    assert record["type"] == "ui.session.seen" and record["actor"] == {"kind": "human", "id": SIGNER, "role": "quality-manager",
                                                                         "display": "Quinn Test"} and record["time"]
    assert record["subject"]["ref"] == ids["lost"] and record["data"]["state"] == "lost"
    assert f"activity:{ids['lost']}" not in queue()
    listed = next(s for s in client.get("/api/sessions")[1]["sessions"] if s["id"] == ids["lost"])
    assert listed["state"] == "lost" and listed["end_reason"] == "tracer_lost"         # still listed, still "interrupted"
