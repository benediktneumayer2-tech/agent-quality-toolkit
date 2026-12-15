import json

import aqt_evidence
import pytest
from aqt_evidence import platform, spool_file
from aqt_trail import anchors
from aqt_trail.config import load_config
from aqt_trail.state import init_state, open_writer

from aqt_cli import checks
from aqt_cli.checks import Context, run_checks
from aqt_cli.cli import main
from conftest import LINUX_SYSTEMD, PASSPHRASE, by_id, enrol


def _trail_with_records(count=3, checkpoint=True):
    config = load_config()
    init_state(config, log_id="trail_test")
    with open_writer(config) as writer:
        for number in range(count):
            writer.write_internal("trail.event", "demo", reason=f"record {number}")
        if checkpoint:
            anchors.save_checkpoint(writer, anchors.current_checkpoint(writer))
    return config


def test_fresh_machine_fails_with_a_fix_per_problem_and_pure_json(capsys):
    assert main(["status", "--json"]) == 1
    report = json.loads(capsys.readouterr().out)          # stdout is JSON only
    checks_ = {c["id"]: c for c in report["checks"]}
    assert report["verdict"] == "fail"
    assert [c["id"] for c in report["checks"]] == [c.id for c in checks.CHECKS]
    assert checks_["packages"]["result"] == "ok" and checks_["packages"]["data"]["versions"]["aqt-ui"]
    assert checks_["trail.init"] == {"id": "trail.init", "result": "fail", "fix": "aqt-trail init",
                                     "explanation": checks_["trail.init"]["explanation"]}
    # no systemd --user here; on Windows the logon task is simply not registered yet
    assert checks_["service"]["result"] == ("warn" if platform.IS_WINDOWS else "skip")
    assert checks_["writer"]["result"] == "skip"
    assert checks_["sink"]["result"] == "warn" and checks_["sink"]["data"]["kind"] == "file"
    assert checks_["signer"]["result"] == "fail" and "aqt-signoff init" in checks_["signer"]["fix"]
    assert checks_["vectors"]["result"] == "ok"
    assert all(set(c) >= {"id", "result", "explanation", "fix"} for c in report["checks"])


def test_text_output_shows_verdict_and_fixes(capsys):
    assert main(["status"]) == 1
    out = capsys.readouterr().out
    assert out.startswith("aqt status: FAIL") and "fix: aqt-trail init" in out


def test_malformed_aqt_sink_fails(monkeypatch):
    monkeypatch.setenv("AQT_SINK", "tcp:somewhere")
    sink = by_id(run_checks(Context()))["sink"]
    assert sink.result == "fail" and sink.fix == "set AQT_SINK to file:PATH or unix:PATH, or unset it"


def test_sink_unknown_when_aqt_spec_is_too_old(monkeypatch):
    monkeypatch.delattr(aqt_evidence, "resolve_sink")
    sink = by_id(run_checks(Context()))["sink"]
    assert sink.result == "warn" and "unknown" in sink.explanation


def test_stub_sink_on_the_trail_is_ok(monkeypatch):
    monkeypatch.setattr(aqt_evidence, "resolve_sink", lambda environ=None: {
        "kind": "unix", "target": "/run/x/trail.sock", "source": "discovered", "writer": True, "warning": None},
        raising=False)
    assert by_id(run_checks(Context()))["sink"].result == "ok"


def test_spooled_records_are_a_warning_with_drain_as_fix():
    init_state(load_config())
    spool_file().parent.mkdir(parents=True)
    spool_file().write_text('{"id": "rec_1"}\n{"id": "rec_2"}\n')
    spool = by_id(run_checks(Context()))["spool"]
    assert spool.result == "warn" and spool.fix == "aqt-trail drain"
    assert spool.data == {"spooled": 2, "waiting": 2, "unreadable": 0, "refused": 0}


def test_unreadable_spool_is_not_reported_empty():
    init_state(load_config())
    spool_file().mkdir(parents=True)
    spool = checks.check_spool(Context())
    assert spool.result == "warn" and "cannot read" in spool.explanation
    assert spool.data["waiting"] is None


def test_upgrade_keeps_capa_case_until_legacy_spool_is_adopted(start_writer, capsys):
    from aqt_capa.capa import Capa
    from aqt_capa.cli import main as capa_main
    from aqt_capa.config import load_config as capa_config
    from aqt_evidence import JsonlSink, read_jsonl
    from aqt_evidence.sink import shared_spool_base
    from aqt_trail.cli import main as trail_main

    config = load_config()
    init_state(config, log_id="trail_upgrade")
    legacy = shared_spool_base()
    # 5881bee's offline SocketSink wrote the same canonical JSON line to this shared file.
    capa = Capa(capa_config(), sink=JsonlSink(legacy))
    opened = capa.new_deviation(title="Missing test evidence", description=None, severity="minor", category="tool")
    assert [row["dev_id"] for row in capa.list()] == ["DEV-0001"]
    capa.store.db.close()
    assert list(read_jsonl(legacy)) == [opened]
    original = legacy.read_bytes()

    start_writer()
    assert capa_main(["rebuild"]) == 2
    error = capsys.readouterr().err
    assert "DEV-0001" in error and str(legacy) in error
    assert capa_main(["list", "--json"]) == 0
    assert [row["dev_id"] for row in json.loads(capsys.readouterr().out)] == ["DEV-0001"]

    assert trail_main(["status", "--json"]) == 0
    status = json.loads(capsys.readouterr().out)
    held = [{"path": str(legacy), "records": 1}]
    assert status["waiting"] == 0 and status["held_back"] == held
    spool = checks.check_spool(Context())
    assert spool.result == "warn" and not spool.can_apply
    assert spool.data["held_back"] == held and str(legacy) in spool.explanation
    assert legacy.read_bytes() == original

    adopt = ["drain", "--adopt", str(legacy), "--json"]
    assert trail_main(adopt) == 0
    assert json.loads(capsys.readouterr().out)["appended"] == 1
    assert legacy.read_bytes() == b""

    # A writer can commit the record before the client acknowledges the batch.
    legacy.write_bytes(original)
    assert capa_main(["rebuild", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == {"replayed": 1}
    for stored in (1, 0):
        assert trail_main(adopt) == 0
        reply = json.loads(capsys.readouterr().out)
        assert reply["appended"] == 0 and reply["already_stored"] == stored
    assert legacy.read_bytes() == b""
    assert sum(row["id"] == opened["id"] for row in read_jsonl(config.trail_path)) == 1
    assert capa_main(["show", "DEV-0001", "--json"]) == 0
    assert [row["id"] for row in json.loads(capsys.readouterr().out)["timeline"]] == [opened["id"]]


def test_status_warns_about_legacy_spool_with_no_deliverable_records(monkeypatch):
    from aqt_evidence.sink import shared_spool_base

    legacy = shared_spool_base()
    legacy.parent.mkdir(parents=True)
    legacy.write_text('{"id":"rec_old"}\n', encoding="utf-8")
    spool = checks.check_spool(Context())
    assert spool.result == "warn" and not spool.can_apply
    assert spool.data["waiting"] == 0
    assert spool.data["held_back"] == [{"path": str(legacy), "records": 1}]
    assert str(legacy) in spool.explanation and "--adopt" in spool.explanation
    monkeypatch.setenv("AQT_SINK", f"unix:{load_config().socket_path}")
    assert "--adopt" in checks.check_sink(Context()).explanation


def test_status_counts_archives_from_adopted_spools(start_writer, capsys):
    from aqt_evidence.sink import append_spool_bytes, egress_spool_base, shared_spool_base, spool_for_target
    from aqt_trail.cli import main as trail_main

    config = load_config()
    init_state(config)
    start_writer()
    shared = shared_spool_base()
    private = spool_for_target(egress_spool_base(), None, socket_path=config.socket_path)
    archives = []
    for path, data, refused, unreadable in ((shared, b'{"bad":"record"}\n', 1, 0),
                                            (private, b"\xffbroken\n", 0, 1)):
        append_spool_bytes(path, data, nofollow=True)
        trail_main(["drain", "--adopt", str(path), "--json"])
        archive = json.loads(capsys.readouterr().out)["refused_path"]
        archives.append({"path": archive, "refused": refused, "unreadable": unreadable})
        path.unlink()

    assert trail_main(["status", "--json"]) == 0
    status = json.loads(capsys.readouterr().out)
    assert (status["waiting"], status["refused"], status["unreadable"]) == (0, 1, 1)
    assert status["refused_archives"] == archives and not status.get("held_back")

    check = checks.check_spool(Context())
    assert check.result == "warn" and not check.can_apply
    assert check.data["refused_archives"] == archives
    assert all(archive["path"] in check.explanation for archive in archives)


def test_setup_reports_missing_private_key_for_an_offline_writer():
    config = _trail_with_records()
    config.key_path.unlink()

    result = checks.check_trail_init(Context())
    assert result.result == "fail" and not result.can_apply
    assert "missing" in result.explanation and str(config.key_path) in result.explanation


@pytest.mark.parametrize("external", [False, True])
def test_running_writer_clients_need_no_local_private_key(start_writer, monkeypatch, external):
    config = _trail_with_records()
    start_writer()
    config.key_path.unlink()
    if external:
        monkeypatch.setenv("AQT_TRAIL_STATE", str(config.state.with_name("external")))
        monkeypatch.setenv("AQT_SINK", f"unix:{config.socket_path}")

    result = checks.check_trail_init(Context())
    assert result.result == "ok" and "trail_test" in result.explanation


def test_intact_is_cheap_by_default_and_full_with_verify():
    config = _trail_with_records()
    assert by_id(run_checks(Context()))["trail.intact"].result == "ok"
    lines = config.trail_path.read_bytes().splitlines(keepends=True)
    lines[0] = lines[0].replace(b"record 0", b"record X")        # an edit in the middle of the log
    config.trail_path.write_bytes(b"".join(lines))
    quick = by_id(run_checks(Context()))["trail.intact"]
    assert quick.result == "ok" and "aqt status --verify" in quick.explanation
    full = by_id(run_checks(Context(verify=True)))["trail.intact"]
    assert full.result == "fail" and full.fix == "aqt-trail verify"


def test_cut_short_trail_is_found_without_full_verification():
    config = _trail_with_records()
    lines = config.trail_path.read_bytes().splitlines(keepends=True)
    config.trail_path.write_bytes(b"".join(lines[:-1]))            # the last record removed
    intact = by_id(run_checks(Context()))["trail.intact"]
    assert intact.result == "fail" and "cut short" in intact.explanation


@LINUX_SYSTEMD
def test_writer_and_service_with_systemd(systemd, start_writer):
    _trail_with_records(checkpoint=False)
    systemd.available = True
    results = by_id(run_checks(Context()))
    assert results["service"].result == "warn" and results["service"].fix == "aqt setup"
    assert results["writer"].result == "fail"
    start_writer()
    results = by_id(run_checks(Context()))
    assert results["writer"].result == "ok" and results["sink"].result == "ok"
    assert results["trail.intact"].result == "ok" and "matches the writer" in results["trail.intact"].explanation


@LINUX_SYSTEMD
def test_unit_with_a_missing_program_is_reported_not_rewritten(systemd):
    _trail_with_records(checkpoint=False)
    systemd.available = True
    unit = checks.unit_path()
    unit.parent.mkdir(parents=True)
    unit.write_text("[Service]\nExecStart=%h/gone/.venv/bin/aqt-trail serve\n")
    service = by_id(run_checks(Context()))["service"]
    assert service.result == "warn" and not service.can_apply and "does not exist" in service.explanation


def test_time_zone_detection(monkeypatch):
    assert checks.detect_timezone() == "Europe/Vienna"
    monkeypatch.setenv("TZ", ":America/New_York")
    assert checks.detect_timezone() == "America/New_York"
    monkeypatch.setenv("TZ", "Not/AZone")
    assert checks.detect_timezone() != "Not/AZone"


# -- signer: every registry key backed by its enrolment record (aqt_signoff.check_signers) ---------------------
def _registry_edit(**fields):
    from aqt_signoff.settings import load_settings
    path = load_settings().registry_path
    registry = json.loads(path.read_text())
    registry["signers"][0].update(fields)
    path.write_text(json.dumps(registry))


def test_signer_enrolled_with_aqt_signoff_counts():
    enrol()
    signer = by_id(run_checks(Context()))["signer"]
    assert signer.result == "ok" and "human:alice" in signer.explanation and "enrolment records" in signer.explanation
    assert signer.data["keys"][0]["counts"] is True


def test_key_without_enrolment_record_fails_with_rekey_as_fix():
    from aqt_quarantine.config import load_config as quarantine_config
    from aqt_quarantine.decisions import create_identity
    create_identity(quarantine_config(), signer_id="human:bob", name="Bob Example", role="developer",
                    passphrase=lambda _prompt: PASSPHRASE)      # a key enrolled by another tool, no record
    signer = by_id(run_checks(Context()))["signer"]
    assert signer.result == "fail" and not signer.can_apply
    assert "human:bob" in signer.explanation and "no signoff.key.enrolled record" in signer.explanation
    assert signer.fix == "aqt-signoff rekey --signer human:bob"


def test_second_signer_waits_for_approval_and_the_fix_is_the_approve_command():
    from aqt_signoff import Signoff, StaticPassphrase, load_settings
    enrol()                                              # the first signer counts at once
    enrol("human:bob", "Bob Example", "developer")       # everyone after that waits for an approval
    signer = by_id(run_checks(Context()))["signer"]
    assert signer.result == "fail" and "wait for approval" in signer.explanation and "human:bob" in signer.explanation
    key = next(k["key_id"] for k in signer.data["keys"] if k["signer"] == "human:bob")
    assert signer.fix == f"aqt-signoff signers approve human:bob --key {key} --signer <you>"
    Signoff(load_settings(), authenticator=StaticPassphrase(PASSPHRASE), environ={}, chain=[],
            require_tty=False).approve_enrolment("human:bob", key, approver_id="human:alice")
    signer = by_id(run_checks(Context()))["signer"]
    assert signer.result == "ok" and "first signer: human:alice" in signer.explanation


def test_registry_that_contradicts_the_enrolment_record_fails():
    enrol()
    _registry_edit(role="auditor")                  # the role was changed in signers.json, not re-enrolled
    signer = by_id(run_checks(Context()))["signer"]
    assert signer.result == "fail" and "enrolled role" in signer.explanation
    assert signer.fix == "aqt-signoff signers check" and signer.data["keys"][0]["counts"] is False


def test_discrepancy_that_does_not_stop_the_key_is_a_warning():
    enrol()
    _registry_edit(name="Alice Renamed")
    signer = by_id(run_checks(Context()))["signer"]
    assert signer.result == "warn" and "enrolled name" in signer.explanation
    assert signer.fix == "aqt-signoff signers check" and not signer.can_apply


def test_signer_check_with_an_aqt_signoff_too_old_to_check_keys(monkeypatch):
    import aqt_signoff
    enrol()
    monkeypatch.delattr(aqt_signoff, "check_signers")
    signer = by_id(run_checks(Context()))["signer"]
    assert signer.result == "warn" and "too old" in signer.explanation and "human:alice" in signer.explanation


def test_rebootstrap_after_unsigned_revocations_is_a_warning_that_says_so():
    from aqt_signoff import Signoff, StaticPassphrase, load_settings
    enrol()
    so = Signoff(load_settings(), authenticator=StaticPassphrase(PASSPHRASE), environ={}, chain=[], require_tty=False)
    so.revoke("human:alice", "passphrase forgotten", lost=True)          # unsigned: 'revoke --lost'
    so.init_signer("human:alice", "", "", add_key=True)                   # a re-bootstrap: a solo owner recovers
    signer = by_id(run_checks(Context()))["signer"]
    assert signer.result == "warn" and "RE-BOOTSTRAP" in signer.explanation
    assert "NOT signed (human:alice key" in signer.explanation and signer.fix == "aqt-signoff signers check"


def test_egress_line_never_fails_the_verdict(monkeypatch):
    monkeypatch.setattr(checks, "_egress_status", lambda: None)
    assert by_id(run_checks(Context()))["egress"].result == "skip"
    monkeypatch.setattr(checks, "_egress_status", lambda: {"version": "0.1", "ca": True, "box": True,
                                                            "box_detail": "ok", "last_session": {
                                                                "session": "egs_1", "ended": "2026-10-31T10:00:00Z",
                                                                "requests": 4}})
    line = by_id(run_checks(Context()))["egress"]
    assert line.result == "ok" and "CA present" in line.explanation and "egs_1" in line.explanation
    monkeypatch.setattr(checks, "_egress_status", lambda: {"version": "0.1", "ca": False, "box": False,
                                                            "box_detail": "bwrap missing", "last_session": None})
    line = by_id(run_checks(Context()))["egress"]
    assert line.result == ("warn" if platform.IS_LINUX else "skip") and "bwrap missing" in line.explanation

    def broken():
        raise ModuleNotFoundError("No module named 'mitmproxy'", name="mitmproxy")
    monkeypatch.setattr(checks, "_egress_status", broken)
    assert by_id(run_checks(Context()))["egress"].result == "warn"


def test_on_other_systems_the_service_and_the_box_are_reported_as_not_available(monkeypatch):
    for name in ("IS_LINUX", "IS_MACOS", "IS_WINDOWS"):           # a system with neither systemd nor launchd
        monkeypatch.setattr(platform, name, False)
    monkeypatch.setattr(platform, "SYSTEM_NAME", "FreeBSD")
    monkeypatch.setattr(checks, "_egress_status", lambda: {"version": "0.2", "ca": False, "box": False,
                                                            "box_detail": "the egress box is not available on FreeBSD",
                                                            "last_session": None})
    results = by_id(run_checks(Context()))
    assert results["service"].result == "skip" and "not available on FreeBSD" in results["service"].explanation
    assert results["egress"].result == "skip" and "not available on FreeBSD" in results["egress"].explanation
    assert results["egress"].fix is None


def test_on_macos_the_egress_line_names_what_the_seatbelt_box_cannot_do(monkeypatch):
    monkeypatch.setattr(platform, "IS_LINUX", False)
    monkeypatch.setattr(platform, "IS_MACOS", True)
    detail = "Seatbelt (sandbox-exec) works; macOS (Seatbelt) box, unlike Linux: a direct connection is refused"
    monkeypatch.setattr(checks, "_egress_status", lambda: {"version": "0.2", "ca": True, "box": True,
                                                            "box_detail": detail, "last_session": None})
    line = by_id(run_checks(Context()))["egress"]
    assert line.result == "ok" and line.explanation.endswith(detail)
