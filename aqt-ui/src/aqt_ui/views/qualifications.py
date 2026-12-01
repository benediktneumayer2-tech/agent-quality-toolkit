"""Qualifications view: the latest ``validate.qualification`` per detector or AI reviewer, its expiry,
requalification triggers already recorded, the quarantine thresholds in use, and the test runs that wait for a
person's decision (found by aqt-validate in the evidence; their folders are in AQT's runs folder). Nothing is
re-checked here (``aqt-validate check`` would write ``validate.requalification`` records); expiry is computed from
the recorded dates.

The decision is ``aqt-validate qualify`` with approve or reject: the same function and ``validate.qualification``
record, under the signer whose key the passphrase unlocked (the record carries no signature, as on the command
line), bound to the report shown. A run that does not meet its protocol is only rejected here."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Callable

from aqt_evidence import HumanCheckError, SinkError, Text, actor, bytes_hash, iter_evidence

from . import Stale, UsageProblem, coded_fields, evidence_fingerprint, installed, message, require
from .trail import parse_time

REPORT_LIMIT = 400_000          # characters of report.md the page receives (the rest is under the run's folder)

_CACHE: dict = {}


def _records() -> list[dict]:
    """``validate.*`` records, re-read only when an evidence file changed (large trails)."""
    key = evidence_fingerprint()
    if _CACHE.get("key") == key:
        return _CACHE["records"]
    try:
        records = [r for r in iter_evidence() if isinstance(r, dict) and str(r.get("type", "")).startswith("validate.")]
    except (SinkError, OSError):
        return []
    _CACHE.update(key=key, records=records)
    return records


def thresholds_in_use() -> dict | None:
    if not installed("aqt_quarantine"):
        return None
    from aqt_quarantine import thresholds as thresholds_mod
    from aqt_quarantine.config import load_config
    config = load_config()
    try:
        info = thresholds_mod.load(config.thresholds).summary()
    except thresholds_mod.ThresholdsError as error:
        return {"error": str(error), **coded_fields("error", error), "path": config.thresholds}
    return {**info, "path": config.thresholds or str(thresholds_mod.default_path())}


def _validate():
    from aqt_validate.config import load_config, validate_state_dir
    config = load_config()
    return config, validate_state_dir(config)


def rerun_prompt(subject_id: str, kind: str, protocol: dict | None) -> Text:
    """The request for the agent: run the locked protocol again for this subject, into AQT's runs folder, and decide
    nothing. Built per kind: a detector's run and an AI reviewer's run are different commands."""
    words = {"subject": subject_id, "protocol": str((protocol or {}).get("id") or "?")}
    if kind == "reviewer":
        return Text("ui.validate.rerun_reviewer", "Please run the qualification of the AI reviewer {subject} again "
                    "under its locked protocol {protocol}: aqt-validate reviewer run with that protocol file and the test "
                    "split, into AQT's runs folder (no --out). Tell me its conclusion when it is done. Do not qualify "
                    "it and run no aqt-validate qualify: I decide in AQT.", **words)
    return Text("ui.validate.rerun_detector", "Please run the validation of the detector {subject} again under its "
                "locked protocol {protocol}: aqt-validate detector run with that protocol file and the test split, "
                "into AQT's runs folder (no --out). Tell me its conclusion when it is done. Do not qualify it and run "
                "no aqt-validate qualify: I decide in AQT.", **words)


def waiting(records: list[dict], *, now: datetime | None = None) -> list[dict]:
    """The test runs that wait for a decision, with what the page shows of them: the report as text (agent-written
    data), its hash (what a decision is bound to) and the date a qualification approved now would be valid until."""
    if not installed("aqt_validate"):
        return []
    from aqt_validate.decisions import waiting_runs
    _, state = _validate()
    now = now or datetime.now(UTC)
    out = []
    for run in waiting_runs(records, state):
        problems = list(run.pop("problems"))
        run["problem"] = problems[0] if problems else None
        run.update(coded_fields("problem", problems[0]) if problems else {})
        try:
            raw = (state / "runs" / run["run_id"] / "report.md").read_bytes()
        except OSError:
            raw = None
        if raw is not None:
            run["report_sha256"] = bytes_hash(raw)
            text = raw.decode("utf-8", errors="replace")
            run["report"] = text[:REPORT_LIMIT]
            run["report_cut"] = len(text) > REPORT_LIMIT
        days = run.get("validity_days")
        run["valid_until"] = (now + timedelta(days=int(days))).strftime("%Y-%m-%dT%H:%M:%SZ") if days else None
        run["criteria"] = [{k: c.get(k) for k in ("id", "metric", "op", "bound", "band", "target", "target_ppm",
                                                     "observed", "observed_ppm", "status", "note") if k in c}
                           for c in run["criteria"]]
        out.append(run)
    return out


def qualifications(warn_days: int = 30, *, now: datetime | None = None) -> dict:
    now = now or datetime.now(UTC)
    records = _records()
    latest: dict[tuple, dict] = {}
    for record in records:
        if record.get("type") != "validate.qualification" or record.get("action") not in ("approve", "reject"):
            continue
        data = record.get("data") or {}
        key = (data.get("subject_id"), data.get("kind"))
        if key not in latest or str(record.get("time", "")) >= str(latest[key].get("time", "")):
            latest[key] = record
    thresholds = thresholds_in_use()
    rows = []
    for (subject_id, kind), record in sorted(latest.items(), key=lambda item: str(item[0])):
        data = record.get("data") or {}
        until = parse_time(data.get("valid_until"))
        days_left = int((until - now).total_seconds() // 86400) if until else None
        triggers = [r for r in records if r.get("type") == "validate.requalification"
                    and (r.get("data") or {}).get("qualification") == record.get("id")]
        fired = sorted({f.get("trigger") for t in triggers for f in ((t.get("data") or {}).get("fired") or [])
                        if isinstance(f, dict)} | {(t.get("data") or {}).get("trigger") for t in triggers} - {None})
        if data.get("decision") == "reject":
            state = "rejected"
        elif fired:
            state = "triggered"
        elif days_left is None or days_left < 0:
            state = "expired"
        elif days_left <= warn_days:
            state = "expiring"
        else:
            state = "valid"
        same_thresholds = None
        if thresholds and data.get("thresholds_sha256") and thresholds.get("sha256"):
            same_thresholds = thresholds["sha256"] == data["thresholds_sha256"]
        rows.append({"subject_id": subject_id, "kind": kind, "state": state, "decision": data.get("decision"),
                     "conclusion": data.get("conclusion"), "valid_until": data.get("valid_until"),
                     "days_left": days_left, "approver": (record.get("actor") or {}).get("id"),
                     "approver_name": (record.get("actor") or {}).get("display"), "record": record.get("id"),
                     "time": record.get("time"), "reason": record.get("reason"), "triggers": fired,
                     "report": data.get("report"), "band": data.get("band"),
                     "expected_fpr_upper_ppm": data.get("expected_fpr_upper_ppm"),
                     "thresholds_sha256": data.get("thresholds_sha256"), "same_thresholds": same_thresholds,
                     "protocol": data.get("protocol")})
    runs = waiting(records, now=now)
    known = {(r["subject_id"], r["kind"]) for r in rows}
    for run in runs:                      # a subject's first qualification: its row is the waiting run
        if (run["subject_id"], run["kind"]) not in known:
            rows.append({"subject_id": run["subject_id"], "kind": run["kind"], "state": "waiting", "decision": None,
                         "triggers": [], "record": None, "report": None, "protocol": run.get("protocol")})
    for row in rows:
        row["waiting"] = next((r["run_id"] for r in runs
                               if (r["subject_id"], r["kind"]) == (row["subject_id"], row["kind"])), None)
        if installed("aqt_validate"):
            from aqt_validate.decisions import locked_protocol
            lock = locked_protocol(records, row["subject_id"], row["kind"])
            protocol = (lock or {}).get("data", {}).get("protocol") or row.get("protocol")
            prompt = rerun_prompt(row["subject_id"], row["kind"], protocol)
            row.update(prompt=prompt, **coded_fields("prompt", prompt))
    order = {"waiting": 0, "triggered": 1, "expired": 2, "rejected": 3, "expiring": 4, "valid": 5}
    rows.sort(key=lambda r: (not r.get("waiting"), order.get(r["state"], 9)))
    reports = {r.get("id"): r for r in records if r.get("type") == "validate.report"}
    for row in rows:
        report = reports.get(row["report"]) or {}
        row["report_summary"] = {"time": report.get("time"), "reason": report.get("reason"),
                                 "subject": (report.get("subject") or {}).get("ref"),
                                 "data": {k: v for k, v in (report.get("data") or {}).items()
                                          if k in ("conclusion", "criteria", "bands", "subject_id", "kind",
                                                   "thresholds_sha256", "confidence_ppm")}} if report else None
    from .changes import _signers
    return {"installed": installed("aqt_validate"), "qualifications": rows, "thresholds": thresholds,
            "warn_days": warn_days, "waiting": runs, "signers": _signers()}


def decide(run_id: str, *, decision: str, report_sha256: str, reason: str, passphrase: str, signer_id: str | None,
           human_check: Callable) -> dict:
    """Approve or reject the waiting run shown: ``aqt-validate qualify`` (approve or reject) for the run in AQT's
    runs folder, never a path from the request. In this order: the human check (an agent is refused and recorded as
    ``validate.refused``), the signer, a reason, the run still waiting and its report as shown (409 otherwise), the
    decision allowed for it (only reject for a run that does not meet its protocol), the key unlock, the record."""
    require("aqt_validate", "aqt-validate")
    from aqt_signoff import SignoffError
    from aqt_validate.config import get_sink, load_config, records as all_records, validate_state_dir
    from aqt_validate.decisions import DecisionError, RunChanged, qualify, refuse_agent, run_folder
    from .changes import CLAIMED, signoff_call
    from .signatures import open_signoff
    config = load_config()
    state = validate_state_dir(config)
    sink = get_sink(config)
    so = open_signoff(passphrase=passphrase)
    claimed = str(signer_id or so.settings.signer or "")
    claimed_actor = actor("human", claimed if CLAIMED.fullmatch(claimed) else "human:unknown")
    try:
        refuse_agent(sink, claimed_actor, guard=human_check, run=str(run_id))
    except HumanCheckError as error:
        found = [r for r in iter_evidence() if isinstance(r, dict) and r.get("type") == "validate.refused"]
        code = "agent_context" if error.context.is_agent else "no_tty"
        return {"ok": False, "message": message(error), **coded_fields("message", error), "reason_code": code,
                "record_id": found[-1].get("id") if found else None, "markers": list(error.context.markers)}
    try:
        signer = so.signer_entry(signer_id or None)
    except SignoffError as error:
        raise UsageProblem(message(error)) from error
    if decision not in ("approve", "reject"):
        raise UsageProblem(f"unknown decision {decision}")
    if not (reason or "").strip():
        raise UsageProblem(Text("ui.changes.reason_required", "A reason is required."))
    records = all_records(config)
    run = next((r for r in waiting(records) if r["run_id"] == run_id), None)
    if run is None or not report_sha256 or run.get("report_sha256") != report_sha256:
        raise Stale(Text("ui.validate.run_changed", "the run is not the one shown (it was decided, or a newer run or "
                         "report came); nothing was recorded. Look at it again."))
    if not (run["can_approve"] if decision == "approve" else run["can_reject"]):
        raise UsageProblem(run["problem"] or Text("ui.validate.only_reject", "the run does not meet its protocol; "
                                                  "here it can only be rejected"))
    _, refusal = signoff_call(so, lambda: so.unlock(signer, "validate qualify"))
    if refusal:
        return refusal
    try:
        record = qualify(run_folder(state, run_id), decision=decision, reason=reason.strip(), sink=sink,
                         records=records, human=actor("human", signer.id), claimed_actor=claimed_actor,
                         guard=human_check, expected_report_sha256=report_sha256)
    except RunChanged as error:
        raise Stale(message(error)) from error
    except HumanCheckError as error:
        raise UsageProblem(message(error)) from error
    except DecisionError as error:
        raise UsageProblem(message(error)) from error
    data = record.get("data") or {}
    done = (Text("ui.validate.approved", "qualification of {subject} approved", subject=str(data.get("subject_id")))
            if decision == "approve" else
            Text("ui.validate.rejected", "qualification of {subject} rejected", subject=str(data.get("subject_id"))))
    return {"ok": True, "message": done, **coded_fields("message", done), "record_id": record.get("id"),
            "record_type": record.get("type"), "time": record.get("time"), "valid_until": data.get("valid_until"),
            "decision": decision, "subject_id": data.get("subject_id")}
