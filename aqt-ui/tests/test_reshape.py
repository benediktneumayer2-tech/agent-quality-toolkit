"""The quality module and solo decisions through the Companion core."""

from aqt_capa.capa import Capa
from aqt_evidence import actor, load_signer, open_sink
from aqt_signoff import Signoff
from aqt_trail.review import build_review, load_profile, run_review
from aqt_trail.signers import key_file, load_registry
from aqt_trail.state import service_keys
from aqt_trail.verify import verify_trail
from aqt_ui.core import QueueWatch
from aqt_ui.guard import Mode

from conftest import PASSPHRASE, SIGNER, trail_records
from test_core import core_for


MODULE_ROUTES = [
    ("GET", "/api/capa"),
    ("GET", "/api/capa/trends"),
    ("GET", "/api/capa/DEV-0001"),
    ("POST", "/api/capa/DEV-0001/actions"),
    ("POST", "/api/capa/DEV-0001/investigate"),
    ("POST", "/api/capa/DEV-0001/close"),
    ("POST", "/api/capa/candidates/one/accept"),
    ("POST", "/api/capa/candidates/one/dismiss"),
    ("POST", "/api/capa/actions/one/approve"),
    ("POST", "/api/capa/actions/one/implement"),
    ("POST", "/api/capa/actions/one/cancel"),
    ("GET", "/api/qualifications"),
    ("POST", "/api/qualifications/decide"),
    ("POST", "/api/trail/review/run"),
    ("POST", "/api/trail/review/rv_0123456789ab/sign"),
    ("POST", "/api/trail/review-params/keep"),
    ("POST", "/api/trail/review-params/reset"),
]


def verify(config):
    report = verify_trail(config.trail_path, keys=service_keys(config), signers=load_registry())
    assert report.ok, report.problems
    return report


def test_module_switch_gates_the_queue_and_scan_and_keeps_old_records(trail, held_case, monkeypatch):
    original_scan = Capa.scan
    scans = []

    def scan(capa):
        scans.append(True)
        return original_scan(capa)

    monkeypatch.setattr(Capa, "scan", scan)
    review = run_review(trail_records(trail), load_profile("default", trail.section("review")),
                        log_id=trail.meta()["log_id"])
    old = build_review(review, trail_records(trail), reviewer_id=SIGNER,
                       signer=load_signer(key_file(SIGNER), passphrase=PASSPHRASE.encode()),
                       dispositions={"all": "ok"}, notes={}, reason="Periodic review", conclusion="Checked",
                       registry=load_registry(), require_independent_reviewer=True)
    assert "independence_required" not in old["data"]      # 0.3.x record format
    open_sink().append(old)
    legacy = trail_records(trail)
    assert verify(trail).reviews == 1

    core = core_for()
    watch = QueueWatch(core)
    assert core.session_info()["features"] == {"quality_module": False}
    for method, route in MODULE_ROUTES:
        response = core.handle(method, route, {}, {})
        assert response.status == 404 and response.body["reason_code"] == "module_off", route
    assert not scans and trail_records(trail) == legacy
    assert {e["id"] for e in watch.poll()["items"] if e["kind"] == "capa"} == set()

    on = core.handle("POST", "/api/settings/quality-module", {}, {"on": True})
    assert on.status == 200 and on.body["on"] is True
    assert core_for().session_info()["features"] == {"quality_module": True}
    summary = core.handle("GET", "/api/capa", {})
    assert summary.status == 200 and summary.body["candidates"] and scans == [True]
    assert "capa:candidates" in {e["id"] for e in watch.poll()["new"]}
    assert core.handle("GET", "/api/trail/status", {}).body["status"]["last_review"]
    off = core.handle("POST", "/api/settings/quality-module", {}, {"on": False})
    assert off.status == 200 and off.body["on"] is False
    assert "capa:candidates" in watch.poll()["removed"]
    assert core.handle("GET", "/api/capa", {}).status == 404 and scans == [True]
    assert core.handle("GET", "/api/trail/status", {}).body["status"]["last_review"] is None
    records = trail_records(trail)
    assert records[:-2] == legacy and verify(trail).reviews == 1
    assert [r["type"] for r in records[-2:]] == ["ui.quality_module.on", "ui.quality_module.off"]


def test_one_signer_approves_their_action_and_reviews_their_own_log(trail, signer):
    core = core_for()
    core.config.quality_module = True
    action = Signoff.open().actions.prepare("other", "solo", {"text": "Check the folder"},
                                           who=actor("human", SIGNER))
    approved = core.handle("POST", f"/api/changes/actions/{action['id']}/approve", {},
                           {"expected_hash": action["action_sha256"], "signer_id": SIGNER,
                            "passphrase": PASSPHRASE, "reason": "Checked the action"})
    assert approved.status == 200, approved.body
    for refusing in (core_for(mode=Mode(False, "read-only", explicit=True)), core_for(parent=["claude"])):
        refusing.config.quality_module = True
        assert refusing.handle("POST", "/api/trail/review/run", {}, {}).status == 403
    sheet = core.handle("POST", "/api/trail/review/run", {}, {}).body
    assert SIGNER in sheet["actors_reviewed"]
    signed = core.handle("POST", f"/api/trail/review/{sheet['id']}/sign", {},
                         {"head": sheet["scope"]["head"], "worksheet_sha256": sheet["worksheet_sha256"],
                          "dispositions": {"all": "ok"}, "reason": "Checked the log",
                          "signer_id": SIGNER, "passphrase": PASSPHRASE})
    assert signed.status == 200, signed.body
    assert trail_records(trail)[-1]["data"]["independence_required"] is False
    assert verify(trail).reviews == 1
