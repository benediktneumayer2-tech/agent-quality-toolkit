"""CAPA view (aqt-capa): candidates, deviations with their timeline, effectiveness, and the
human decisions (accept or dismiss a candidate, record an investigation, approve a corrective action,
close a deviation).

``effectiveness(record=False)`` writes no evidence; it runs aqt-capa's scan first, which
refreshes its SQLite working index (not evidence), exactly as the CLI's read commands do.

Decisions: aqt-capa itself records accept, dismiss, the investigation and close without a signature,
under the identity it is given. The UI gives it the signer chosen in the panel and lets aqt-capa record
the decision only after the passphrase has unlocked that signer's key (a failed unlock is
recorded by aqt-signoff as ``signoff.auth.failed``). The record names that signer but carries
no signature, so the record alone does not prove who decided (a limit of aqt-capa). A corrective
action is approved as the CLI recommends: an aqt-signoff signature with the meaning
"approved" over the implementation record (approval state ``signed-verified``).
"""

from __future__ import annotations

import dataclasses
from typing import Callable

from aqt_evidence import Text

from . import NotFound, Stale, UsageProblem, coded_fields, coded_list, message, require
from .changes import CLAIMED, _signers, guard_first, signoff_call
from .signatures import open_signoff

ATTEMPTED = {"accept": "candidate.accept", "dismiss": "candidate.dismiss", "close": "deviation.close"}
STEPS = ("investigation", "action", "approval", "effect", "closed")


def steps(shown: dict) -> list[dict]:
    """Investigation -> Action -> Approval -> Effect -> Closed, each ``done``, ``person`` (waits for a person),
    ``evidence`` (waits for the agent's work or for time to pass), ``open`` (not reached) or ``skipped`` (a deviation
    closed without a corrective action needs none). The first ``person`` or ``evidence`` step is the current one."""
    dev = shown["deviation"]
    closed = dev["state"] == "closed"
    investigated = dev["state"] != "open"
    acts = [a for a in shown["actions"] if a["state"] != "cancelled"]
    last = acts[-1] if acts else None
    state = {"investigation": "done" if investigated else "person"}
    if closed:                            # closed on an effective action, or without one (none needed)
        word = "done" if acts else "skipped"
        state.update(action=word, approval=word, effect=word)
    elif not investigated:
        state.update(action="open", approval="open", effect="open")
    elif last is None:
        state.update(action="person", approval="open", effect="open")
    else:
        implemented = last["state"] in ("implemented", "approved")
        approved = bool((last.get("approval") or {}).get("approved"))
        result = (last.get("effect") or {}).get("result") if approved else None
        state.update(action="done" if implemented else "evidence",
                     approval="done" if approved else "person" if implemented else "open",
                     effect="done" if result == "effective" else "person" if result == "not-effective"
                     else "evidence" if approved else "open")
    state["closed"] = "done" if closed else "person" if state["effect"] == "done" else "open"
    current = next((name for name in STEPS if state[name] in ("person", "evidence")), None)
    return [{"id": name, "state": state[name], "current": name == current} for name in STEPS]


class CapaView:
    def __init__(self):
        require("aqt_capa", "aqt-capa")
        from aqt_capa import Capa, load_config
        self.capa = Capa(load_config())

    def summary(self) -> dict:
        capa = self.capa
        try:
            effectiveness = capa.effectiveness(record=False)
        except Exception as error:  # noqa: BLE001 - shown as a message in the view
            effectiveness, error_text = [], f"{type(error).__name__}: {error}"
        else:
            error_text = None
        deviations = capa.list()
        deviations.sort(key=lambda d: (d.get("state") == "closed", not d.get("overdue"), d.get("num") or 0))
        effectiveness.sort(key=lambda e: {"not-effective": 0, "pending": 1}.get(e.get("result"), 2))
        return {"candidates": capa.candidates(), "deviations": deviations, "signers": _signers(),
                "effectiveness": [{**{k: e.get(k) for k in ("action_id", "dev_id", "result", "reasons", "counts",
                                                            "window", "approval")},
                                   "reason_codes": coded_list(e.get("reasons"))} for e in effectiveness],
                "effectiveness_error": error_text,
                "counts": {"candidates": len(capa.candidates()),
                           "overdue": sum(1 for d in deviations if d.get("overdue")),
                           "open": sum(1 for d in deviations if d.get("state") != "closed"),
                           "not_effective": sum(1 for e in effectiveness if e.get("result") == "not-effective")}}

    def counts(self) -> dict:
        """Cheap counts for the home queue (no scan)."""
        deviations = self.capa.list()
        candidates = self.capa.candidates()
        times = sorted(str(c.get("time")) for c in candidates if c.get("time"))
        return {"candidates": len(candidates), "overdue": sum(1 for d in deviations if d.get("overdue")),
                "open": sum(1 for d in deviations if d.get("state") != "closed"), "oldest": times[0] if times else None}

    def deviation(self, dev_id: str) -> dict:
        from aqt_capa import CapaError, investigation_choices
        capa = self.capa
        try:
            shown = capa.show(dev_id)
        except CapaError as error:
            raise NotFound(message(error)) from error
        records = None
        for item in shown["actions"]:           # what an approval is bound to, and the effect as computed now
            row = capa.store.action(item["action_id"])
            item.update(implemented_record=row["implemented_record"], implemented_hash=row["implemented_hash"],
                        implementer=row["implementer"])
            if item["state"] != "cancelled" and (item.get("approval") or {}).get("approved"):
                records = capa.evidence() if records is None else records
                effect = capa.evaluate(item["action_id"], records=records)     # computed, nothing recorded
                item["effect"] = {"result": effect["result"], "reasons": effect["reasons"],
                                  "reason_codes": coded_list(effect["reasons"])}
        shown["version"] = shown["timeline"][-1]["id"] if shown["timeline"] else None
        recorded = capa.store.one("SELECT 1 FROM investigations WHERE dev_id = ? AND status = 'recorded'", dev_id)
        drafted = capa.store.one("SELECT 1 FROM investigations WHERE dev_id = ? AND status = 'draft'", dev_id)
        shown["investigation_status"] = "recorded" if recorded else "draft" if drafted else None
        if not recorded:
            shown["investigation"] = None        # an agent's draft is not the investigation; the person records it
        shown["event"] = self.event(shown)
        shown["steps"] = steps(shown)
        dev = shown["deviation"]
        shown["can_close_without_action"] = (dev["state"] not in ("open", "closed") and dev["severity"] != "critical"
                                             and not any(a["state"] != "cancelled" for a in shown["actions"]))
        shown["choices"] = investigation_choices()
        shown["signers"] = _signers()
        return shown

    def event(self, shown: dict) -> dict:
        """AQT's own records of what happened: the rule and the record that raised the candidate, its session and
        time, and the record that opened the deviation (by whom)."""
        opened = next((t for t in shown["timeline"]
                       if t["type"] == "capa.deviation" and t["action"] in ("opened", "accepted")), None)
        record = (self.capa.store.record(opened["id"]) if opened else None) or {}
        data = record.get("data") or {}
        candidate, source = data.get("candidate") or {}, data.get("source") or {}
        dev = shown["deviation"]
        return {"rule": candidate.get("rule") or source.get("rule"), "title": candidate.get("title"),
                "source_type": candidate.get("source_type") or source.get("type"),
                "source_record": candidate.get("source_ref") or source.get("ref"), "session": candidate.get("session"),
                "time": candidate.get("time") or dev.get("occurred_at"), "candidate": candidate.get("candidate_id"),
                "subject": data.get("subject_ref"), "opened_record": opened["id"] if opened else None,
                "opened_by": opened["actor"] if opened else dev.get("opened_by")}

    # -- decisions ---------------------------------------------------------------------------------------
    def decide(self, kind: str, ref: str, *, reason: str, passphrase: str, signer_id: str | None,
               human_check: Callable, shown_version: str | None = None, no_action: bool = False) -> dict:
        """Accept or dismiss a candidate, or close a deviation, as the signer shown."""
        from aqt_capa import CapaError
        from aqt_capa.capa import Blocked, Refused
        if kind not in ATTEMPTED:
            raise UsageProblem(f"unknown decision {kind}")
        so = open_signoff(passphrase=passphrase)
        capa, signer, unknown, written = as_signer(so, signer_id, human_check)
        try:
            capa.require_human(ATTEMPTED[kind])               # records capa.refused itself
        except Refused as error:
            return refused(error, written)
        if unknown is not None:
            raise UsageProblem(message(unknown))
        if not (reason or "").strip():
            raise UsageProblem("a reason is required")
        if kind == "close":
            try:
                current = capa.show(ref)
            except CapaError as error:
                raise NotFound(message(error)) from error
            version = current["timeline"][-1]["id"] if current["timeline"] else None
            if not shown_version or version != shown_version:
                raise Stale("the deviation changed since it was shown; nothing was recorded. Reload it.")
        _, refusal = signoff_call(so, lambda: so.unlock(signer, f"CAPA {ATTEMPTED[kind]}"))
        if refusal:
            return refusal
        try:
            if kind == "accept":
                record = capa.accept(ref, reason=reason)
            elif kind == "dismiss":
                record = capa.dismiss(ref, reason=reason)
            else:
                record = capa.close(ref, reason=reason, no_action=no_action)
        except Refused as error:
            return {"ok": False, "message": message(error), **coded_fields("message", error),
                    "record_id": written[-1]["id"] if written else None}
        except (Blocked, CapaError) as error:
            raise UsageProblem(message(error)) from error
        data = record.get("data") or {}
        dev = data.get("dev_id")
        if dev and kind == "accept":
            done = Text("ui.capa.accept_recorded", "accept recorded ({dev})", dev=dev)
        elif dev and kind == "close":
            done = Text("ui.capa.close_recorded", "close recorded ({dev})", dev=dev)
        elif not dev and kind == "dismiss":
            done = Text("ui.capa.dismiss_recorded", "dismiss recorded")
        else:
            done = f"{kind} recorded" + (f" ({dev})" if dev else "")
        return {"ok": True, "message": done, **coded_fields("message", done),
                "record_id": record.get("id"), "record_type": record.get("type"), "time": record.get("time"),
                "dev_id": data.get("dev_id")}

    def investigate(self, dev_id: str, body: dict, *, passphrase: str, signer_id: str | None, human_check: Callable,
                    shown_version: str) -> dict:
        """Record the investigation of the deviation shown: the same function and ``capa.investigation`` record as
        ``aqt-capa investigate`` (whys, factors, root cause and its category; impact, evidence records and a reason
        where given), under the signer whose key the passphrase unlocked; the record carries no signature, as on
        the command line. In this order: the human check (an agent is refused and recorded), the signer, the
        deviation's version as shown (409 when another record came since), the inputs by aqt-capa's own rules (an
        error names its field), the key unlock (a failed one is recorded by aqt-signoff), then the record."""
        from aqt_capa import CapaError
        from aqt_capa.capa import Blocked, Refused
        so = open_signoff(passphrase=passphrase)
        capa, signer, unknown, written = as_signer(so, signer_id, human_check)
        try:
            capa.require_human("investigation.record")
        except Refused as error:
            return refused(error, written)
        if unknown is not None:
            raise UsageProblem(message(unknown))
        try:
            current = capa.show(dev_id)
        except CapaError as error:
            raise NotFound(message(error)) from error
        version = current["timeline"][-1]["id"] if current["timeline"] else None
        if not shown_version or version != shown_version:
            raise Stale(Text("ui.capa.deviation_changed", "the deviation changed since it was shown; nothing was "
                             "recorded. Look at it again."))
        fields = investigation_fields(body)
        try:
            capa.check_investigation(dev_id, whys=fields["whys"], factors=fields["factors"],
                                     root_cause=fields["root_cause"], root_category=fields["root_category"])
        except CapaError as error:
            raise UsageProblem(message(error), field=error.field) from error
        except Blocked as error:
            raise UsageProblem(message(error)) from error
        _, refusal = signoff_call(so, lambda: so.unlock(signer, "CAPA investigation.record"))
        if refusal:
            return refusal
        try:
            record = capa.investigate(dev_id, **fields)
        except Refused as error:
            return refused(error, written)
        except CapaError as error:
            raise UsageProblem(message(error), field=error.field) from error
        except Blocked as error:
            raise UsageProblem(message(error)) from error
        done = Text("ui.capa.investigation_recorded", "investigation recorded ({dev})", dev=dev_id)
        return {"ok": True, "message": done, **coded_fields("message", done), "record_id": record.get("id"),
                "record_type": record.get("type"), "time": record.get("time"), "dev_id": dev_id,
                "action": record.get("action")}

    def approve_action(self, action_id: str, *, expected_hash: str, reason: str, passphrase: str,
                       signer_id: str | None, human_check: Callable) -> dict:
        """Approve the implemented corrective action shown: an aqt-signoff signature ("approved")
        over its implementation record, bound to that record's hash."""
        capa = self.capa
        act = capa.store.action(action_id)
        so = open_signoff(passphrase=passphrase, human_check=human_check)

        def sign():
            guard_first(so, "sign", signer_id)                         # before anything else; refusals are recorded
            signer = so.signer_entry(signer_id or None)
            if act is None:
                raise NotFound(f"unknown action {action_id}")
            if act["state"] != "implemented" or not act["implemented_record"]:
                raise UsageProblem(f"{action_id} is {act['state']}; only an implemented action can be approved")
            if not expected_hash or expected_hash != act["implemented_hash"]:
                raise Stale("the action is not the one shown; nothing was signed. Reload the deviation.")
            if act["implementer"] == signer.id and not capa.cfg.allow_self_approval:
                raise UsageProblem(f"{signer.id} implemented {action_id}; approval needs another person")
            if capa.verify(action_id)[0]["status"] != "ok":
                raise UsageProblem(f"{act['path']} changed after implementation; run 'aqt-capa action implement' again")
            if capa.approval(act)["approved"]:
                raise UsageProblem(f"{action_id} is already approved")
            subject, _ = so.record_subject(act["implemented_record"])
            if subject["sha256"] != act["implemented_hash"]:
                raise Stale("the implementation record changed; nothing was signed. Reload the deviation.")
            return so.sign(subject, "approved", reason, signer_id=signer.id)
        stored, refusal = signoff_call(so, sign)
        if refusal:
            return refusal
        done = Text("ui.capa.action_approved", "{action} approved (signed)", action=action_id)
        return {"ok": True, "message": done, **coded_fields("message", done), "record_id": stored.get("id"),
                "record_type": stored.get("type"), "time": stored.get("time")}

    def trends(self) -> str:
        from aqt_capa import render_markdown, trends
        return render_markdown(trends(self.capa))


def as_signer(so, signer_id, human_check: Callable):
    """aqt-capa as the signer named (or the default one): (capa, signer, unknown, written). ``unknown`` is the error of
    a signer that is not registered; it is raised after the human check, so an agent's attempt is still recorded.
    ``written`` collects every record aqt-capa writes."""
    from aqt_capa import Capa, load_config
    from aqt_signoff import SignoffError
    try:
        signer, unknown = so.signer_entry(signer_id or None), None
    except SignoffError as error:
        signer, unknown = None, error
    claimed = str(signer_id or "")
    config = dataclasses.replace(load_config(), identity_id=signer.id if signer else claimed if CLAIMED.fullmatch(
        claimed) else "human:unknown", identity_role=(signer.role if signer else None) or None,
        identity_display=(signer.name if signer else None) or None)
    capa = Capa(config, guard=human_check)
    written: list[dict] = []
    original = capa.write

    def write(record: dict) -> dict:
        stored = original(record)
        written.append(stored)
        return stored
    capa.write = write
    return capa, signer, unknown, written


def refused(error, written: list[dict]) -> dict:
    """The answer to a request aqt-capa refused for a caller that looks like an agent (it recorded capa.refused)."""
    last = written[-1] if written else {}
    return {"ok": False, "message": message(error), **coded_fields("message", error), "record_id": last.get("id"),
            "reason_code": (last.get("data") or {}).get("reason_code"),
            "markers": (last.get("data") or {}).get("agent_markers", [])}


def _text(value, field: str) -> str:
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise UsageProblem(Text("ui.capa.not_text", "{field} must be text", field=field), field=field)
    return value.strip()


def investigation_fields(body: dict) -> dict:
    """The investigation as the page sends it, in the form of ``aqt-capa investigate``'s flags: whys (one per line),
    factors as ``CATEGORY:TEXT``, root cause and category, and optional impact, evidence records and reason."""
    whys, factors, evidence = body.get("whys"), body.get("factors") or [], body.get("evidence") or []
    if not isinstance(whys, list) or not all(isinstance(why, str) for why in whys):
        raise UsageProblem(Text("ui.capa.not_text", "{field} must be text", field="whys"), field="whys")
    if not isinstance(factors, list) or not isinstance(evidence, list):
        raise UsageProblem(Text("ui.capa.not_text", "{field} must be text", field="factors"), field="factors")
    pairs = []
    for factor in factors:
        if isinstance(factor, dict):
            pairs.append(f"{_text(factor.get('category'), 'factors')}:{_text(factor.get('text'), 'factors')}")
        else:
            pairs.append(_text(factor, "factors"))
    return {"whys": [why.strip() for why in whys], "factors": pairs,
            "root_cause": _text(body.get("root_cause"), "root_cause"),
            "root_category": _text(body.get("root_category"), "root_category"),
            "impact": _text(body.get("impact"), "impact") or None,
            "evidence": [ref for ref in (_text(x, "evidence") for x in evidence) if ref],
            "reason": _text(body.get("reason"), "reason") or None}
