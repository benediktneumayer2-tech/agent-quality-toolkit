"""Companion lanes and state through GET /api/overview and the stdio queue watcher."""

import subprocess
from types import SimpleNamespace

import pytest

from aqt_ui.config import UiConfig
from aqt_ui.core import Core, QueueWatch
from aqt_ui.guard import Mode
from aqt_ui.views import overview, qualifications


@pytest.fixture
def clock():
    return SimpleNamespace(now=0)


@pytest.fixture
def core(env, clock):
    return Core(UiConfig(), Mode(False), clock=lambda: clock.now)


@pytest.fixture
def trail_status(core, monkeypatch):
    status = core.trail.status()
    status["writer"]["running"] = True
    status["state"] = "intact"
    monkeypatch.setattr(core.trail, "status", lambda **_options: status)
    return status


def needs(core):
    response = core.handle("GET", "/api/overview", {})
    assert response.status == 200, response.body
    return {entry["id"]: entry for entry in response.body["needs"]}


def lane_state(entry):
    return entry["lane"], entry["state"]


@pytest.mark.parametrize(("case_state", "domain", "score", "key", "expected"), [
    ("held", "news.example", 600_000, "case_held", ("now", "held")),
    ("held", None, 600_000, "case_held_tool", ("now", "held")),
    ("warned", "news.example", 799_999, "case_warned", ("later", "warned")),
    ("warned", None, 799_999, "case_warned_tool", ("later", "warned")),
    ("warned", "news.example", 800_000, "case_warned", ("now", "warned_high")),
    ("warned", None, 800_000, "case_warned_tool", ("now", "warned_high")),
])
def test_quarantine_lanes(core, monkeypatch, case_state, domain, score, key, expected):
    case = {"case_id": "QTEST", "state": case_state, "domain": domain, "score_ppm": score,
            "tool": "WebFetch" if domain else "Read", "opened": None}
    monkeypatch.setattr(core, "quarantine", lambda: SimpleNamespace(cases=lambda: {"cases": [case]}))
    entry = needs(core)["quarantine:QTEST"]
    assert entry["key"] == key
    assert lane_state(entry) == expected
    if expected == ("later", "warned"):
        case["score_ppm"] = 800_000
        escalated = needs(core)[entry["id"]]
        assert escalated["key"] == key and lane_state(escalated) == ("now", "warned_high")


def test_actions_keep_id_and_report_material_changes(core, monkeypatch):
    action = {"id": "a1", "version": 1, "status": "prepared", "updated_at": "2026-01-01T00:00:00Z"}
    monkeypatch.setattr(core.changes, "actions", lambda: [action])
    watch = QueueWatch(core)

    def queued(body):
        return next(entry for entry in body["items"] if entry["id"] == "action:a1")

    first = watch.poll()
    entry = queued(first)
    assert entry["key"] == "action_prepared" and lane_state(entry) == ("now", "prepared:1")
    assert set(entry) == {"id", "key", "kind", "title", "args", "lane", "state"}
    assert first["new"] == [] and first["removed"] == []
    action["updated_at"] = "2026-01-01T00:00:01Z"
    assert watch.poll() is None

    for status, version, key in (("prepared", 2, "action_prepared"), ("expired", 2, "action_prepared"),
                                 ("unknown", 2, "action_unknown")):
        action.update(status=status, version=version)
        entry = needs(core)["action:a1"]
        assert entry["key"] == key and lane_state(entry) == ("now", f"{status}:{version}")
        change = watch.poll()
        assert lane_state(queued(change)) == lane_state(entry)
        assert change["new"] == [] and change["removed"] == [] and change["count"] == first["count"]
        assert watch.poll() is None


@pytest.mark.parametrize(("plan", "case_id", "key", "expected"), [
    ({"decision": "NO-GO", "approval": {"record": "rec_v2"}, "reasons": [{"code": "approval_unsigned"}]},
     "plan:0:p", "plan_approval", ("now", "approval:rec_v2")),
    ({"decision": "GO", "finish": "rec_f", "release": {"state": "unreleased"}},
     "release:0:p", "release", ("now", "release:rec_f")),
    ({"decision": "GO", "finish": "rec_f", "finish_problem": "finish changed"},
     "release:0:p", "finish_unbound", ("now", "unbound:rec_f")),
    ({"decision": "MANUAL_VERIFY_REQUIRED"}, "gate:0:p", "gate", ("now", "manual_verify_required")),
    ({"decision": "NO-GO"}, "gate:0:p", "gate", ("status", "no_go")),
    ({"error": "gate unavailable"}, "gate:0:p", "plan_error", ("later", "error")),
    ({"reasons": [None]}, "gate:0:p", "plan_error", ("later", "error")),
])
def test_plan_lanes(core, monkeypatch, plan, case_id, key, expected):
    monkeypatch.setattr(core.changes, "gates", lambda: [{"project": 0, "plans": [{"plan_id": "p", **plan}]}])
    entry = needs(core)[case_id]
    assert entry["key"] == key
    assert lane_state(entry) == expected


def test_a_program_in_the_git_configuration_is_a_case_until_it_is_gone(core, monkeypatch, tmp_path):
    from aqt_ui.views.changes import ChangesView
    repo = tmp_path / "shop"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    monkeypatch.setattr(core, "changes", ChangesView([repo]))
    assert "git:0" not in needs(core)
    core.changes.forget(repo)
    config = (repo / ".git/config").read_text()
    (repo / ".git/config").write_text(config + '[filter "x"]\n\tclean = evil\n')
    entry = needs(core)["git:0"]
    assert entry["key"] == "git_program" and entry["lane"] == "now"
    assert entry["args"] == {"project_name": "shop", "keys": "filter.x.clean"}
    (repo / ".git/config").write_text(config)
    assert "git:0" not in needs(core)                    # a refusal is not cached: Check again sees the change


def test_gate_verdict_changes_state_at_the_same_id(core, monkeypatch):
    plan = {"plan_id": "p", "decision": "NO-GO", "reasons": [{"code": "checks_missing"}]}
    monkeypatch.setattr(core.changes, "gates", lambda: [{"project": 0, "plans": [plan]}])
    watch = QueueWatch(core, lang="de")
    initial = next(entry for entry in watch.poll()["items"] if entry["id"] == "gate:0:p")
    assert initial["title"] == "p wartet auf Prüfungen" and lane_state(initial) == ("status", "no_go")
    plan["reasons"] = [{"code": "review_missing"}]
    assert watch.poll() is None
    plan["decision"] = "MANUAL_VERIFY_REQUIRED"
    current = next(entry for entry in watch.poll()["items"] if entry["id"] == initial["id"])
    assert current["title"] == "Manuelle Prüfung für p nötig"
    assert lane_state(current) == ("now", "manual_verify_required")


def test_capa_and_qualification_lanes(core, monkeypatch):
    core.config.quality_module = True
    monkeypatch.setattr(overview, "capa_counts", lambda _: {"candidates": 2, "overdue": 1})
    rows = [{"subject_id": state, "state": state, "kind": "detector", "valid_until": "2026-01-01T00:00:00Z",
             "days_left": days_left, "triggers": ["drift"] if state == "triggered" else []}
            for state, days_left in (("expiring", 1), ("expired", -1), ("triggered", 3))]
    monkeypatch.setattr(qualifications, "qualifications", lambda _: {"qualifications": rows})
    entries = needs(core)
    for key, case_id, state in [
        ("capa_candidates", "capa:candidates", "pending"), ("capa_overdue", "capa:overdue", "overdue"),
        ("qualification_expiring", "qualification:expiring", "expiring"),
        ("qualification_expired", "qualification:expired", "expired"),
        ("qualification_triggered", "qualification:triggered", "triggered"),
    ]:
        entry = entries[case_id]
        assert entry["key"] == key and lane_state(entry) == ("later", state)
    rows[0].update(state="expired", days_left=-1)
    expired = needs(core)["qualification:expiring"]
    assert expired["key"] == "qualification_expired" and lane_state(expired) == ("later", "expired")


@pytest.mark.parametrize(("condition", "fields", "state"), [
    ("broken", {"check": {"first_bad_seq": 12}}, "broken:12"),
    ("changed", {"changed": "the trail file was replaced by another file",
                 "changed_code": "ui.trail.file_replaced"}, "changed:file_replaced"),
    ("problems", {"check": {"problems": ["checkpoint does not match"]}}, "problems:"),
])
def test_trail_integrity_lanes(core, trail_status, condition, fields, state):
    trail_status.update(state=condition, **fields)
    key = f"trail_{condition}"
    entry = needs(core)[f"trail:{key}"]
    assert entry["key"] == key and entry["lane"] == "now" and entry["state"].startswith(state)


def test_missing_trail_escalates_after_log_is_seen(core):
    from aqt_trail.state import init_state

    config = core.trail.config
    case_id = "trail:trail_missing"
    assert lane_state(needs(core)[case_id]) == ("status", "first_run")
    init_state(config)
    assert lane_state(needs(core)[case_id]) == ("status", "first_run")
    config.trail_path.touch()
    assert case_id not in needs(core)
    config.trail_path.unlink()
    assert lane_state(needs(core)[case_id]) == ("now", "missing")


def test_missing_trail_after_a_restart_uses_existing_writer_lock(env):
    from aqt_trail.config import load_config
    from aqt_trail.state import init_state, open_writer

    config = load_config()
    init_state(config)
    open_writer(config).close()
    config.trail_path.unlink()
    core = Core(UiConfig(), Mode(False))
    entry = needs(core)["trail:trail_missing"]
    assert lane_state(entry) == ("now", "missing")


def test_later_trail_lanes_and_overlapping_alcoa(core, trail_status, monkeypatch):
    core.config.quality_module = True
    differences = {"skew_ms": {"value": 6000, "builtin": 5000}}
    trail_status.update(state="problems", records=1, last_review="2020-01-01T00:00:00Z", test_mode=True,
                        check={"problems": ["verification found a bad signature"]},
                        time_stamps=True, review_profile={"differs_from_builtin": differences})
    results = [{"id": f"alcoa:{name}", "attribute": name, "status": "fail", "detail": name}
               for name in ("attributable", "legible", "available", "original", "accurate", "complete", "enduring")]
    monkeypatch.setattr(core.trail, "alcoa", lambda: results)
    monkeypatch.setattr(core.trail, "refusals_since",
                        lambda _: [{"id": "rec_refused", "type": "signoff.refused", "time": "2026-01-01T00:00:00Z"}])

    entries = needs(core)
    assert lane_state(entries["trail:review_due"]) == ("later", "due")
    assert lane_state(entries["trail:unanchored"]) == ("later", "stale")
    assert lane_state(entries["trail:test_mode"]) == ("later", "enabled")
    assert lane_state(entries["trail:refusals"]) == ("later", "refused:rec_refused")
    params = entries["trail:review_params"]
    assert params["lane"] == "later" and params["state"].startswith("changed:")
    differences["skew_ms"]["value"] = 7000
    assert needs(core)["trail:review_params"]["state"] != params["state"]
    for result in results:
        entry = entries[f"trail:alcoa:{result['id']}"]
        assert entry["key"] == "alcoa_fail"
        expected = (("later", "failed") if result["attribute"] in {"attributable", "legible", "available"}
                    else ("status", "covered"))
        assert lane_state(entry) == expected
    trail_status["state"] = "intact"
    assert lane_state(needs(core)["trail:alcoa:alcoa:accurate"]) == ("later", "failed")


def test_writer_grace_is_shared_by_overview_and_queue_and_resets(core, clock, trail_status):
    writer = trail_status["writer"]
    writer["running"] = False
    case_id = "trail:writer_down"
    assert lane_state(needs(core)[case_id]) == ("status", "waiting")
    watch = QueueWatch(core)
    clock.now = 90
    [entry] = watch.poll()["items"]
    assert entry["id"] == case_id and lane_state(entry) == ("status", "waiting")
    clock.now = 91
    [entry] = watch.poll()["items"]
    assert entry["id"] == case_id and lane_state(entry) == ("now", "paused")
    assert watch.poll() is None

    writer["running"] = True
    assert case_id not in needs(core)
    assert watch.poll()["removed"] == [case_id]
    clock.now = 300
    writer["running"] = False
    assert lane_state(needs(core)[case_id]) == ("status", "waiting")
    clock.now = 391
    assert lane_state(needs(core)[case_id]) == ("now", "paused")


def spool(writer, waiting, unreadable=0, refused=0):
    writer.update(spooled=waiting + unreadable, spool={"spooled": waiting + unreadable, "waiting": waiting,
                                                       "unreadable": unreadable, "refused": refused})


def test_spool_grace_requires_running_writer_and_resets(core, clock, trail_status):
    writer = trail_status["writer"]
    case_id = "trail:spooled"

    def expect(time, lane, state):
        clock.now = time
        assert lane_state(needs(core)[case_id]) == (lane, state)

    writer["running"] = False
    spool(writer, 1)
    expect(0, "status", "waiting")
    expect(121, "status", "waiting")
    writer["running"] = True
    expect(121, "status", "waiting")
    expect(241, "status", "waiting")
    expect(242, "later", "backlog")
    spool(writer, 2)
    expect(243, "later", "backlog")
    writer["running"] = False
    expect(244, "status", "waiting")
    writer["running"] = True
    expect(400, "status", "waiting")
    expect(521, "later", "backlog")
    spool(writer, 0)
    assert case_id not in needs(core)
    spool(writer, 1)
    expect(700, "status", "waiting")


def test_a_writer_for_another_trail_is_named_and_only_waiting_lines_wait(core, trail_status):
    """Nachprüfung 5881bee, item 3: a writer that answers for another trail is not "not running" with a restart to do;
    its case says what Settings says. Only lines that can be filed count as waiting: unreadable and refused lines
    never do, and do not keep a backlog case open."""
    writer = trail_status["writer"]
    message = "The writer serves trail log-other. This trail is log-here."
    writer.update(running=False, problem=message, identities={"local": "log-here", "writer": "log-other"})
    entry = needs(core)["trail:writer_down"]
    assert "not running" not in entry["title"] and "restart" not in entry["detail"].lower()
    assert entry["detail"] == message and entry["args"]["problem"] == message
    assert (entry["args"]["writer"], entry["args"]["local"]) == ("log-other", "log-here")
    writer.pop("problem"), writer.pop("identities")
    assert "not running" in needs(core)["trail:writer_down"]["title"]

    writer["running"] = True
    spool(writer, 2, unreadable=1)
    entry = needs(core)["trail:spooled"]
    assert entry["args"]["n"] == 2 and entry["title"] == "2 records wait outside the audit trail"
    spool(writer, 0, unreadable=1, refused=1)
    assert "trail:spooled" not in needs(core)
