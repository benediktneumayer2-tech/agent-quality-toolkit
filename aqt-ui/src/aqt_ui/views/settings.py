"""Recorded settings shared by the API and command line."""

from pathlib import Path

from aqt_evidence import actor, content_hash, new_record, open_sink, subject

from ..config import CONFIG_LOCK, load_config, replace_text
from . import UsageProblem, require


def toggle(body: dict) -> bool:
    on = body.get("on")
    if not isinstance(on, bool):
        raise UsageProblem("Give 'on' as true or false.")
    return on


def desk_actor() -> dict:
    from .trail import _person
    return _person() or actor("human", "human:local")


def authenticate(purpose: str, passphrase: str | None = None) -> dict:
    """Unlock the desk signer's key without writing an authentication failure to the evidence."""
    require("aqt_signoff", "aqt-signoff")
    from aqt_signoff import AuthFailed, Signoff, SignoffError, StaticPassphrase
    from .trail import _person

    person = _person()
    if person is None:
        raise UsageProblem("Set up your signing identity first.")
    if passphrase == "":
        raise UsageProblem("A passphrase is required.")
    so = Signoff.open(authenticator=StaticPassphrase(passphrase) if passphrase is not None else None)
    try:
        signer = so.signer_entry(person["id"])
        so.unlock(signer, purpose, adopt=False, record_auth_failure=False)
    except AuthFailed as error:
        return {"ok": False, "reason_code": "auth_failed", "message": str(error)}
    except SignoffError as error:
        raise UsageProblem(str(error)) from error
    return {"ok": True, "actor": person}


def record_change(kind: str, action: str, who: dict, path: Path, *, reason: str,
                  before: dict, after: dict, data: dict | None = None, project: bool = False) -> dict:
    target = subject("agent-control" if project else "file", str(path), sha256=content_hash(after))
    sink = open_sink()
    stored = sink.append(new_record(kind, who, action, subject=target, reason=reason,
                                    before=before, after=after, data=data or {}))
    return {"record_id": stored.get("id"), "time": stored.get("time"),
            "spooled": bool(getattr(sink, "last_spooled", False))}


def set_quality_module(path: Path, on: bool) -> dict:
    import tomlkit

    with CONFIG_LOCK:
        before = load_config(path).quality_module if path.exists() else False
        if before == on:
            return {"ok": True, "on": on}
        who = desk_actor()
        doc = tomlkit.parse(path.read_text(encoding="utf-8")) if path.exists() else tomlkit.document()
        doc["quality_module"] = on
        action = "on" if on else "off"
        replace_text(path.resolve(), doc.as_string())
        stored = record_change(f"ui.quality_module.{action}", action, who, path,
                               reason=f"switched the quality module {action} in AQT",
                               before={"quality_module": before}, after={"quality_module": on})
        return {"ok": True, "on": on, **stored}
