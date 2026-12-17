"""Recorded settings shared by the API and command line."""

from pathlib import Path

from aqt_evidence import JsonlSink, SinkError, actor, content_hash, new_record, open_sink, read_jsonl, subject

from ..config import read_text_if_exists, replace_text, settings_lock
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


def change_record(kind: str, action: str, who: dict, path: Path, *, reason: str,
                  before: dict, after: dict, data: dict | None = None, project: bool = False) -> dict:
    target = subject("agent-control" if project else "file", str(path), sha256=content_hash(after))
    return new_record(kind, who, action, subject=target, reason=reason, before=before, after=after, data=data or {})


def store_change(record: dict, *, retry: bool = False) -> dict:
    sink = open_sink()
    stored = None
    if retry and isinstance(sink, JsonlSink):
        # The socket writer deduplicates IDs. A plain evidence file needs this check on retry.
        try:
            for existing in read_jsonl(sink.path):
                if isinstance(existing, dict) and existing.get("id") == record["id"]:
                    if existing != record:
                        raise SinkError("The settings record ID is already in use.")
                    stored = existing
                    break
        except FileNotFoundError:
            pass
    if stored is None:
        stored = sink.append(record)
    if stored.get("id") != record["id"]:
        raise SinkError("AQT could not confirm the settings record.")
    return {"record_id": stored.get("id"), "time": stored.get("time"),
            "spooled": bool(getattr(sink, "last_spooled", False))}


def record_change(kind: str, action: str, who: dict, path: Path, *, reason: str,
                  before: dict, after: dict, data: dict | None = None, project: bool = False) -> dict:
    return store_change(change_record(kind, action, who, path, reason=reason, before=before, after=after,
                                      data=data, project=project))


def set_quality_module(path: Path, on: bool) -> dict:
    import tomlkit

    with settings_lock(path):
        text = read_text_if_exists(path)
        doc = tomlkit.parse(text) if text is not None else tomlkit.document()
        before = doc.get("quality_module") is True
        if before == on:
            return {"ok": True, "on": on}
        who = desk_actor()
        doc["quality_module"] = on
        action = "on" if on else "off"
        replace_text(path.resolve(), doc.as_string())
        stored = record_change(f"ui.quality_module.{action}", action, who, path,
                               reason=f"switched the quality module {action} in AQT",
                               before={"quality_module": before}, after={"quality_module": on})
        return {"ok": True, "on": on, **stored}
