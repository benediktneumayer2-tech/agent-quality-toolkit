"""Home and Health: the "Needs you" queue, trail status band, ALCOA++ strip and tool health.

The queue is derived on every request from the tools' own state. The core keeps trail outage timers
in memory. Each entry is a case with an ``id`` that names its page (``/case/<id>``): ``quarantine:<case>``,
``action:<id>``, ``plan:<project>:<plan>``, ``gate:<project>:<plan>``, ``release:<project>:<plan>``,
``capa:candidates``, ``capa:overdue``, ``trail:<code>``, ``trail:alcoa:<id>`` and
``qualification:<subject>``. A plan has one entry, for the step it stops at: its version to
approve, a gate that is not GO, or a finished GO change to sign as released.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from threading import Lock
from typing import Callable

from aqt_evidence import Text, bytes_hash, text_join

from . import ViewProblem, coded_fields, evidence_fingerprint, fingerprint, install_command, installed
from .trail import TrailView, parse_time

SEVERITY = {"critical": 0, "high": 1, "medium": 2, "low": 3}
WRITER_GRACE_SECONDS = 90
SPOOL_GRACE_SECONDS = 120
INTEGRITY_ATTRIBUTES = {"alcoa:original", "alcoa:accurate", "alcoa:complete"}
TOOLS = [("aqt-trail", "aqt_trail", "trail."), ("aqt-quarantine", "aqt_quarantine", "quarantine."),
         ("aqt-signoff", "aqt_signoff", "signoff."), ("aqt-change", "aqt_change", "change."),
         ("aqt-capa", "aqt_capa", "capa."), ("aqt-validate", "aqt_validate", "validate."),
         ("aqt-sensei", "aqt_sensei", "sensei.")]


def item(severity: str, view: str, title: str, detail: str = "", ref: str | None = None, code: str = "",
         key: str = "", page: str = "", since: str | None = None, *, lane: str, state: str, **args) -> dict:
    """One queue entry. ``key`` and ``args`` let the page show the title in the chosen language;
    ``title`` and ``detail`` are the English words; a ``detail`` from a tool that carries a message code
    adds ``detail_code`` / ``detail_args``. ``page`` is the case id (its page is ``/case/<id>``), ``since``
    when the case began, if known. ``lane`` sets the urgency and ``state`` marks a change worth surfacing."""
    return {"severity": severity, "view": view, "title": title, "detail": detail, **coded_fields("detail", detail),
            "ref": ref, "code": code, "key": key or code, "id": page or f"{view}:{code or key}", "since": since,
            "lane": lane, "state": state,
            "args": {name: value for name, value in args.items() if value is not None}}


class TrailAttention:
    """Remember when each ongoing trail condition was first observed by this core."""

    def __init__(self, clock: Callable[[], float]):
        self._clock = clock
        self._lock = Lock()
        self._seen_trail = False
        self._since: dict[str, float] = {}

    def read(self, trail: TrailView, *, include_review: bool) -> tuple[dict, bool, bool, bool]:
        # Read and time the sample together, including when the watcher and API overlap.
        with self._lock:
            status = trail.status(include_review=include_review)
            writer = status["writer"]
            present = status["state"] != "missing"
            # Init writes metadata before the first run. The writer leaves a lock file when opening
            # the log. A remaining lock file or checkpoint can show prior use after a core restart.
            self._seen_trail = (
                self._seen_trail or present or writer["running"]
                or (status["check"] or {}).get("head") is not None
                or (trail.config.state / "trail.lock").exists() or trail.config.checkpoints_path.exists()
            )
            now = self._clock()
            paused = self._age("writer_down", present and not writer["running"], now) > WRITER_GRACE_SECONDS
            backlog = self._age("spooled", writer["running"] and bool(_waiting(writer)), now) > SPOOL_GRACE_SECONDS
            return status, self._seen_trail, paused, backlog

    def _age(self, condition: str, active: bool, now: float) -> float:
        if not active:
            self._since.pop(condition, None)
            return 0
        return now - self._since.setdefault(condition, now)


def _waiting(writer: dict) -> int:
    """The spool lines that wait to be filed (spool_status "waiting"); 0 when the spool cannot be read."""
    return (writer.get("spool") or {}).get("waiting") or 0


def suspicion(score_ppm) -> str:
    """How suspicious the detectors found a page, in a word: high from 80 %, medium from 40 %, else low."""
    score = score_ppm if isinstance(score_ppm, (int, float)) else 0
    return "high" if score >= 800_000 else "medium" if score >= 400_000 else "low"


def _word(value) -> str:
    return json.dumps(value)


def _age_hours(value) -> float | None:
    moment = parse_time(value) if value else None
    return (datetime.now(UTC) - moment).total_seconds() / 3600 if moment else None


def build(app) -> dict:
    """Everything the home screen shows. ``app`` provides the view adapters and settings."""
    trail: TrailView = app.trail
    quality_module = app.config.quality_module
    status, seen_trail, paused, backlog = app.trail_attention.read(trail, include_review=quality_module)
    trail_state = status["state"]
    check = status["check"] or {}
    alcoa = trail.alcoa()
    needs: list[dict] = []
    counts = {"trail": 0, "quarantine": 0, "changes": 0, "signatures": 0, "capa": 0, "qualifications": 0}

    # trail
    if trail_state == "missing":
        needs.append(item("high", "trail", "No audit trail yet",
                          Text("ui.overview.open_setup", "Open setup to create the audit trail and your signing key."),
                          code="trail_missing", lane="now" if seen_trail else "status",
                          state="missing" if seen_trail else "first_run"))
    elif trail_state == "broken":
        seq = check.get("first_bad_seq")
        needs.append(item("critical", "trail", f"Trail broken from seq {seq}",
                          check.get("reason") or "", code="trail_broken", since=check.get("checked_at"),
                          lane="now", state=f"broken:{seq}", seq=seq))
    elif trail_state == "changed":
        cause = (status.get("changed_code") or "file").removeprefix("ui.trail.")
        needs.append(item("critical", "trail", "Trail changed since the last check",
                          Text("ui.overview.trail_changed", "{change}; the last result no longer applies. Verify the "
                               "trail again.", change=status["changed"]), code="trail_changed",
                          lane="now", state=f"changed:{cause}"))
    elif trail_state == "problems":
        problems = check.get("problems") or []
        digest = bytes_hash(json.dumps(sorted(set(problems))).encode()).removeprefix("sha256:")[:16]
        needs.append(item("critical", "trail", "Trail verification found problems",
                          text_join("; ", problems[:2]), code="trail_problems", since=check.get("checked_at"),
                          lane="now", state=f"problems:{digest}"))
    time_stamps = bool(status.get("time_stamps"))
    anchor_age = _age_hours(status["last_anchor"])
    unanchored = status["records"] > 0 and time_stamps and (anchor_age is None or anchor_age > 24)
    log_problem = trail_state in ("broken", "changed", "problems") or (trail_state == "missing" and seen_trail)
    for result in alcoa:
        # without a time-stamp service, "enduring" cannot be met; Settings recommends one, Evidence shows the result
        enduring = result["id"] == "alcoa:enduring"
        if result["status"] == "fail" and (time_stamps or not enduring):
            covered = (log_problem and result["id"] in INTEGRITY_ATTRIBUTES) or (enduring and unanchored)
            needs.append(item("critical", "trail", f"Log check failed: {result['attribute']}", result["detail"],
                              code=result["id"], key="alcoa_fail", page=f"trail:alcoa:{result['id']}",
                              since=check.get("checked_at"), attribute=result["attribute"],
                              lane="status" if covered else "later", state="covered" if covered else "failed"))
    refusals = trail.refusals_since(24)
    if refusals:
        tools = sorted({row["type"].split(".")[0] for row in refusals})
        attempts = "1 refused decision attempt" if len(refusals) == 1 else f"{len(refusals)} refused decision attempts"
        needs.append(item("medium", "trail", f"{attempts} in the last 24 h",
                          "An agent or another process tried to decide: " + ", ".join(tools),
                          ref="type=*.refused", code="refusals", since=refusals[0].get("time"),
                          lane="later", state=f"refused:{refusals[-1]['id']}", n=len(refusals), tools=", ".join(tools)))
    writer = status["writer"]
    if trail_state != "missing" and not writer["running"] and writer.get("problem"):
        # it answers, but not for this trail (or AQT cannot tell): a restart does not help; Settings says the same
        identities = writer.get("identities") or {}
        title = ("The recorder writes to another log" if identities
                 else "AQT cannot tell which log the recorder writes to")
        needs.append(item("medium", "trail", title, writer["problem"],
                          code="writer_down", lane="now" if paused else "status", state="other" if paused else "waiting",
                          socket=writer["socket"], problem=writer["problem"], writer=identities.get("writer"),
                          local=identities.get("local")))
    elif trail_state != "missing" and not writer["running"]:
        needs.append(item("medium", "trail", "The background service (writer) is not running",
                          "Records wait in a spool until it runs again; restart it on this case's page",
                          code="writer_down", lane="now" if paused else "status", state="paused" if paused else "waiting",
                          socket=writer["socket"]))
    if waiting := _waiting(writer):        # lines that can be filed; unreadable and refused ones never wait
        words = "1 record waits outside the audit trail" if waiting == 1 else f"{waiting} records wait outside the audit trail"
        needs.append(item("medium", "trail", words, "Move them into the trail on this case's page", code="spooled",
                          lane="later" if backlog else "status", state="backlog" if backlog else "waiting", n=waiting))
    if quality_module and status["records"]:
        rows = trail.index.refresh()
        # never reviewed: due review_due_days after the trail's first record, not at once
        review_age = _age_hours(status["last_review"] or (rows[0].get("time") if rows else None))
        if review_age is None or review_age > 24 * app.config.review_due_days:
            needs.append(item("low", "trail", "Audit-trail review due",
                              f"No signed audit-trail review in {app.config.review_due_days} days", ref="review",
                              code="review_due", since=status["last_review"], lane="later", state="due",
                              days=app.config.review_due_days))
    if unanchored:
        needs.append(item("low", "trail", "Audit trail has had no external time stamp for 24 h",
                          "An external time stamp proves when the trail had this state", code="unanchored",
                          since=status["last_anchor"], lane="later", state="stale"))
    if status.get("test_mode"):
        needs.append(item("high", "trail", "TEST MODE: TEST ONLY anchors count",
                          Text("ui.overview.test_time_stamps", "Test time stamps count in the log and its reviews."),
                          code="test_mode",
                          lane="later", state="enabled"))
    differs = (status.get("review_profile") or {}).get("differs_from_builtin") or {}
    if quality_module and differs and not trail.review_params_accepted(differs):
        what = ", ".join(f"{key}={_word(value['value'])} (built-in {_word(value['builtin'])})"
                         for key, value in sorted(differs.items()))
        needs.append(item("medium", "trail", "Review parameters differ from the built-in defaults",
                          Text("ui.overview.review_settings", "Open the case to check your review settings."),
                          ref="review", code="review_params", lane="later",
                          state=f"changed:{trail._params_digest(differs)[:16]}", params=what,
                          changes=", ".join(f"{key}: {_word(value['builtin'])} → {_word(value['value'])}"
                                            for key, value in sorted(differs.items()))))
    counts["trail"] = sum(1 for n in needs if n["view"] == "trail" and n["severity"] in ("critical", "high"))

    # quarantine
    tools_state: dict[str, str | None] = {}
    if installed("aqt_quarantine"):
        try:
            cases = app.quarantine().cases()
            for case in cases["cases"]:
                if case.get("practice") and case["state"] == "held":
                    entry = item("high", "quarantine", "Practice case", ref=case["case_id"],
                                 code=case["state"], key="case_practice", page=f"quarantine:{case['case_id']}",
                                 since=case["opened"], lane="now", state="held", case=case["case_id"])
                    needs.append({**entry, "practice": True})
                    counts["quarantine"] += 1
                    continue
                if case["state"] in ("held", "warned"):
                    source = case["domain"] or case["tool"] or "?"
                    held = case["state"] == "held"
                    if case["domain"]:
                        title = (f"A web page from {source} was held back" if held
                                 else f"A web page from {source} came through with a warning")
                    else:
                        title = (f"Content from {source} was held back" if held
                                 else f"Content from {source} came through with a warning")
                    level = suspicion(case["score_ppm"])
                    high_warning = not held and level == "high"
                    needs.append(item("high", "quarantine", title, f"Suspicion: {level} (case {case['case_id']})",
                                      ref=case["case_id"], code=case["state"],
                                      key=f"case_{case['state']}" + ("" if case["domain"] else "_tool"),
                                      page=f"quarantine:{case['case_id']}", since=case["opened"],
                                      lane="now" if held or high_warning else "later",
                                      state="warned_high" if high_warning else case["state"],
                                      case=case["case_id"], source=source, score=case["score_ppm"], suspicion=level))
                    counts["quarantine"] += 1
        except (ViewProblem, OSError, ValueError) as error:
            tools_state["aqt-quarantine"] = str(error)

    # changes and prepared actions
    try:
        changes = app.changes
        for action in changes.actions():
            if action["status"] in ("prepared", "expired"):
                needs.append(item("high", "changes", f"Prepared action {action['id']} awaits approval",
                                  (action.get("spec") or {}).get("description") or action.get("detail") or "",
                                  ref=action["id"], code="action_prepared", page=f"action:{action['id']}",
                                  since=action.get("updated_at"), lane="now",
                                  state=f"{action['status']}:{action['version']}", action=action["id"]))
                counts["changes"] += 1
            elif action["status"] == "unknown":
                needs.append(item("high", "changes", f"Outcome of action {action['id']} unknown",
                                  action.get("detail") or "", ref=action["id"], code="action_unknown",
                                  page=f"action:{action['id']}", since=action.get("claimed_at"),
                                  lane="now", state=f"unknown:{action['version']}", action=action["id"]))
                counts["changes"] += 1
        for project in changes.gates():
            if project.get("git_program"):
                needs.append(git_program_item(project))
                counts["changes"] += 1
            for plan in project["plans"]:
                try:
                    entry = plan_item(project, plan)
                except Exception as error:  # noqa: BLE001 - one plan's problem must not hide the others
                    entry = item("high", "changes", f"Change {plan.get('plan_id')} cannot be shown",
                                 f"{type(error).__name__}: {error}", code="plan_error", lane="later", state="error",
                                 page=f"gate:{project.get('project')}:{plan.get('plan_id')}", plan=plan.get("plan_id"))
                if entry:
                    if project.get("root"):
                        entry["args"]["project_name"] = Path(project["root"]).name
                    needs.append(entry)
                    counts["changes"] += 1
    except (ViewProblem, OSError, ValueError) as error:
        tools_state["aqt-change"] = str(error)

    # CAPA
    if quality_module and installed("aqt_capa"):
        try:
            capa = capa_counts(app)
            if capa["candidates"]:
                needs.append(item("medium", "capa", "1 CAPA candidate to accept or dismiss" if capa["candidates"] == 1
                                  else f"{capa['candidates']} CAPA candidates to accept or dismiss",
                                  "aqt-capa found new candidates in the evidence", ref="candidates",
                                  code="capa_candidates", page="capa:candidates", since=capa.get("oldest"),
                                  lane="later", state="pending", n=capa["candidates"]))
            if capa["overdue"]:
                needs.append(item("medium", "capa", "1 deviation overdue" if capa["overdue"] == 1
                                  else f"{capa['overdue']} deviations overdue",
                                  "Investigation not recorded by the due date", code="capa_overdue",
                                  page="capa:overdue", lane="later", state="overdue", n=capa["overdue"]))
            counts["capa"] = capa["candidates"] + capa["overdue"]
        except Exception as error:  # noqa: BLE001 - one tool's problem must not hide the others
            tools_state["aqt-capa"] = f"{type(error).__name__}: {error}"

    # qualifications
    quals = {}
    if quality_module:
        from .qualifications import qualifications
        quals = qualifications(app.config.qualification_warn_days)
    for row in quals.get("qualifications", []):
        if row["state"] in ("expired", "expiring", "triggered"):
            words = {"expired": "expired", "expiring": "expires in 1 day" if row["days_left"] == 1
                     else f"expires in {row['days_left']} days",
                     "triggered": "requalification triggered: " + ", ".join(row["triggers"])}[row["state"]]
            needs.append(item("medium", "qualifications", f"Qualification of {row['subject_id']} {words}",
                              f"{row['kind']}, valid until {row['valid_until']}", ref=row["subject_id"],
                              code=row["state"], key=f"qualification_{row['state']}",
                              page=f"qualification:{row['subject_id']}",
                              since=row["valid_until"] if row["state"] == "expired" else None,
                              lane="later", state=row["state"],
                              subject=row["subject_id"],
                              days=row.get("days_left"), triggers=", ".join(row["triggers"]),
                              kind=row["kind"], until=row["valid_until"]))
            counts["qualifications"] += 1
    cased = {n["args"].get("subject") for n in needs if str(n.get("key", "")).startswith("qualification_")}
    for run in quals.get("waiting", []):
        if run["subject_id"] in cased:
            continue                      # its expired, expiring or triggered case shows the run
        needs.append(item("medium", "qualifications", f"A run of {run['subject_id']} waits for your decision",
                          f"{run['kind']}, conclusion {run.get('conclusion') or '-'}", ref=run["subject_id"],
                          code="qualification_waiting", key="qualification_waiting", page=f"qualification:{run['subject_id']}",
                          since=run.get("report_time"), lane="later", state=f"waiting:{run['run_id']}",
                          subject=run["subject_id"], kind=run["kind"]))
        counts["qualifications"] += 1

    # A lost observation needs attention. The Activity page shows the end of its coverage.
    activity = getattr(app, "activity", None)
    if activity is not None:
        seen = activity.seen()
        for session in activity.list():
            if session["id"] in seen:
                continue                       # a person looked at it; it stays under Records › Sessions
            if session["state"] == "lost" and session.get("observed") != "none":
                needs.append(item("high", "activity", "Observation interrupted",
                                  "Open Sessions to see where observation stopped.",
                                  code="observation_interrupted", page=f"activity:{session['id']}",
                                  since=session.get("ended"), lane="now", state="lost",
                                  project_name=Path(session["project"]).name))
            elif session.get("observed") == "none":
                agent = {"claude": "Claude Code", "codex": "Codex"}.get(session["harness"], session["harness"])
                project_name = Path(session["project"]).name
                where = "outside AQT" if session["origin"] == "outside" else "by AQT without its box"
                entry = item("low", "activity", f"{agent} in {project_name} was started {where}",
                             "Sessions shows the steps the agent reported.", code="session_unobserved",
                             page=f"activity:{session['id']}", since=session["started"], lane="later", state="none",
                             agent=agent, project_name=project_name, session=session["id"])
                entry["origin"] = session["origin"]
                needs.append(entry)

    needs.sort(key=lambda n: SEVERITY[n["severity"]])
    return {"status": status, "alcoa": alcoa, "needs": needs, "counts": {"overview": len(needs), **counts},
            "tools": tool_health(trail, tools_state), "refusals": refusals[-20:], "setup": setup_state(trail, status),
            "checked_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")}


def setup_state(trail: TrailView, status: dict) -> dict:
    """Whether the first-run setup is done: a trail (its state folder, or a writer that answers) and a signer
    with an active key. The page opens the onboarding while either is missing."""
    has_trail = trail.config.meta_path.exists() or status["state"] != "missing" or bool(status["writer"]["running"])
    signers = []
    if installed("aqt_signoff"):
        try:
            from .changes import _signers
            signers = [row["id"] for row in _signers()]
        except Exception:  # noqa: BLE001 - a broken registry is shown by aqt status and Settings
            signers = []
    return {"needed": not (has_trail and signers), "trail": has_trail, "signer": bool(signers), "signers": signers}


def git_program_item(project: dict) -> dict:
    """A project whose own Git configuration names a program: AQT does not run it, so it does not read the project."""
    keys, name = project["git_program"], Path(project["root"]).name
    named = ", ".join(keys[:5])
    return item("high", "changes", f"The Git configuration of {name} names a program to run",
                Text("ui.overview.git_program", "AQT did not run it and does not check this project until you decide: "
                     "{keys}", keys=named), code="git_program", page=f"git:{project.get('project')}", lane="now",
                state=f"git_program:{bytes_hash(chr(10).join(keys).encode())[7:23]}", project_name=name, keys=named)


def plan_item(project: dict, plan: dict) -> dict | None:
    """The one queue entry of a plan, for the step it stops at (or None): the plan version to
    approve, a gate that is not GO, or a finished GO change without a valid "released" signature. A plan
    that cannot be evaluated, or whose finish record cannot be tied to it, is an entry too."""
    index, plan_id, decision = project.get("project"), plan["plan_id"], plan.get("decision")
    if plan.get("error"):
        return item("high", "changes", f"Change {plan_id} cannot be shown", plan["error"], ref=plan_id,
                    code="plan_error", page=f"gate:{index}:{plan_id}", lane="later", state="error", plan=plan_id)
    approval, release = plan.get("approval") or {}, plan.get("release") or {}
    first = (plan.get("reasons") or [{}])[0]
    waits = {r.get("code") for r in plan.get("reasons") or []} & {"approval_unsigned", "approval_stale"}
    if approval.get("record") and waits:
        return item("high", "changes", f"Plan version of {plan_id} to approve",
                    f"Version {approval['record']} waits for your approval; gate {decision}", ref=plan_id,
                    code="plan_approval", page=f"plan:{index}:{plan_id}", since=plan.get("approval_time"),
                    lane="now", state=f"approval:{approval['record']}", plan=plan_id,
                    record=approval["record"], decision=decision)
    if decision in ("NO-GO", "MANUAL_VERIFY_REQUIRED"):
        manual = decision == "MANUAL_VERIFY_REQUIRED"
        return item("high", "changes", f"Gate {decision} for {plan_id}", first.get("text", ""), ref=plan_id,
                    code=first.get("code", ""), key="gate", page=f"gate:{index}:{plan_id}",
                    since=plan.get("approval_time"), lane="now" if manual else "status",
                    state="manual_verify_required" if manual else "no_go",
                    decision=decision, plan=plan_id, reason_code=first.get("code"))
    if decision == "GO" and plan.get("finish_problem"):
        return item("high", "changes", f"Finish record of {plan_id} not tied to the change", plan["finish_problem"],
                    ref=plan_id, code="finish_unbound", page=f"release:{index}:{plan_id}", plan=plan_id,
                    lane="now", state=f"unbound:{plan['finish']}", record=plan["finish"])
    if decision == "GO" and plan.get("finish") and release.get("state") == "unreleased":
        return item("high", "changes", f"Release to sign: {plan_id}",
                    f"Gate GO and finished ({plan['finish']}); no valid released signature yet", ref=plan_id,
                    code="release", page=f"release:{index}:{plan_id}",
                    since=(plan.get("finish_record") or {}).get("time"), lane="now",
                    state=f"release:{plan['finish']}", plan=plan_id, record=plan["finish"])
    return None


_CAPA_CACHE: dict = {}


def capa_counts(app) -> dict:
    """aqt-capa's counts for the queue, recomputed only when the evidence or its index changed:
    opening aqt-capa reads the whole trail while its index is empty."""
    from aqt_capa import load_config
    db = load_config().db_path

    def key():
        return evidence_fingerprint(), fingerprint(db, f"{db}-wal")
    if _CAPA_CACHE.get("key") != key():
        counts = app.capa().counts()
        _CAPA_CACHE.update(key=key(), counts=counts)
    return _CAPA_CACHE["counts"]


def tool_health(trail: TrailView, problems: dict) -> list[dict]:
    trail.index.refresh()
    last = trail.index.last_time
    out = []
    for package, module, prefix in TOOLS:
        present = installed(module)
        out.append({"package": package, "installed": present, "last_record": last.get(prefix),
                    "problem": problems.get(package),
                    "install": None if present else install_command(package)})
    return out


__all__ = ["build"]
