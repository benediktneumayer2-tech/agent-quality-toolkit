"""The core of aqt-ui without a transport: the JSON API (``Core.handle``) and ``aqt core --stdio``.

The same ``Core.handle(method, path, query, body)`` answers the browser through the HTTP server
(``aqt-ui``, which keeps login, session, CSRF and Host checks to itself) and a desktop app through
stdin and stdout (``aqt core --stdio``, also ``aqt-ui core --stdio``). The app starts the core as its
child process; nothing listens on a port.

Protocol 1 of ``--stdio``: newline-delimited UTF-8 JSON, one object per line.

- At start the core writes ``{"event": "ready", "body": {...}}``: what ``GET /api/session`` answers
  (``mode``, ``version``, ``installed``, ``install``, ``projects``, ``platform``) plus ``"protocol": 1``.
- A request is ``{"id": "<string>", "method": "GET" | "POST", "path": "/api/...?...", "body": <object|null>}``;
  the query string is part of ``path``, ``body`` is what the browser POSTs as JSON.
- Each response is ``{"id": "<same>", "status": <int>, "content_type": "<mime>", ...}`` with one of
  ``"body"`` (a JSON answer), ``"text"`` (a text download, UTF-8) or ``"base64"`` (a binary download), and
  ``"filename"`` where the HTTP API sends ``Content-Disposition``. Status codes, content types and problem
  JSON (``{"ok": false, "message": ...}``) are the HTTP API's. A line that is not a request object is
  answered with status 400 (405 for another method) and the ``id`` it carried, ``null`` if none.
- Requests may overlap: a small thread pool answers them, each response is written as one line under a
  lock, so responses can arrive in another order than the requests; match them by ``id``.
- Lines with ``"event"`` are messages the core sends unasked: ``ready``, then ``queue`` with
  ``{"count": n, "items": [...], "new": [...], "removed": ["<id>", ...]}`` in its body. ``count`` is the
  number of cases in lane ``now``, the number the app shows; ``items`` is the current queue. ``new`` lists newly appearing IDs after the first event using the same item shape:
  ``{"id", "title", "kind", "key", "args", "lane", "state"}``. ``id`` names the case (at ``/case/<id>``),
  ``kind`` is its area, ``title`` is one line in the requested ``--lang`` (English by default), and
  ``key``, ``args``, ``lane`` and ``state`` come from the overview. The core looks every few seconds
  (``AQT_CORE_QUEUE_SECONDS``, default 5; 0 turns it off) without verifying the trail again. An event
  follows a change in a case's presence, lane or state. On the first event, ``new`` and ``removed`` are empty.
  The body includes ``"recorder_hosted": true`` while this core owns the recorder.
  The same watch sends ``sessions`` with ``{"running": n}`` when observed sessions change state.
- End of input (stdin closed) lets running requests finish, then the core exits with code 0.

Stdout carries protocol lines only: at start the real stdout is kept for them and file descriptor 1 is
pointed at stderr, so a stray ``print`` or a child process cannot corrupt the stream; stdin likewise
becomes ``/dev/null`` for child processes. Logs and tracebacks go to stderr. Request bodies, which carry
the passphrase of a decision, are never logged; the passphrase is dropped with the request.

Decisions are on only when the core runs for a person: no agent markers in its own environment and
no agent among its ancestors (its parent is the desktop app; the check walks on above it). No terminal
is needed, the app's window is the person's place to decide. Each decision request checks the parent
process, its ancestry and markers again, as the HTTP server checks the peer of a request. With
``--read-only`` decisions are refused as the read-only HTTP server refuses them.

``aqt core --mode-check`` only prints that start-up verdict as one JSON line (``decisions``, ``reason``,
``markers``, ``harness``, ``explicit``) and exits. The desktop app asks it before it opens another machine's
core over SSH: the remote guard cannot see who started the app, so an app started by an agent opens it
read-only.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import sys
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, unquote, urlsplit

from aqt_evidence import HumanCheckError, Text, platform

from . import __version__
from .activity import ActivityProblem, Sessions, words as activity_words
from .config import UiConfig, load_config, settings_lock, ui_config_path
from .guard import Guard, Mode, parent_peer, startup_mode
from .recorder import Recorder
from .views import (NotInstalled, Stale, UsageProblem, ViewProblem, coded_fields, install_command, installed, message,
                    refusal_text)
from .views.trail import PAGE

JSON_TYPE = "application/json; charset=utf-8"
PROTOCOL = 1
WORKERS = 4                    # stdio requests answered at once
QUEUE_SECONDS = 5.0            # how often the core looks at the "Needs you" queue
REMOVED = "[passphrase removed]"


@dataclass
class Response:
    """One API answer: a JSON ``body``, or a download as ``text`` or binary ``data``."""
    status: int
    body: Any = None
    content_type: str = JSON_TYPE
    text: str | None = None
    data: bytes | None = None
    filename: str | None = None          # sent as Content-Disposition: attachment

    def payload(self) -> bytes:
        """The bytes of an HTTP answer."""
        if self.text is not None:
            return self.text.encode("utf-8")
        if self.data is not None:
            return self.data
        return json.dumps(self.body, default=str, ensure_ascii=False).encode("utf-8")

    def message(self, request_id) -> dict:
        """The stdio response object for request ``request_id``."""
        out: dict = {"id": request_id, "status": self.status, "content_type": self.content_type}
        if self.text is not None:
            out["text"] = self.text
        elif self.data is not None:
            out["base64"] = base64.b64encode(self.data).decode("ascii")
        else:
            out["body"] = self.body
        if self.filename:
            out["filename"] = self.filename
        return out


def problem(status: int, message: str, **extra) -> Response:
    return Response(status, {"ok": False, "message": message, **extra})


def scrub(value, secret: str | None):
    """Safety net only: no code path echoes the passphrase. Very short values are not scrubbed
    because replacing them would garble ordinary words in the response."""
    if not secret or len(secret) < 8:
        return value
    if isinstance(value, str):
        return value.replace(secret, REMOVED)
    if isinstance(value, dict):
        return {scrub(key, secret): scrub(item, secret) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [scrub(item, secret) for item in value]
    if value is None or isinstance(value, (bool, int, float)):
        return value
    return scrub(str(value), secret)          # what the JSON encoder writes for other values


@dataclass
class Request:
    """One API request while it is answered. ``secret`` holds a decision's passphrase until the
    answer is made, then it is dropped."""
    method: str
    path: str
    query: dict
    body: Any                                   # the JSON object, None, or a callable that reads it
    human_check: Callable[[], Callable]         # makes the package's human check of a decision
    shown: dict
    secret: str | None = field(default=None, repr=False)
    new_secret: str | None = field(default=None, repr=False)

    def read_body(self) -> dict:
        value = self.body() if callable(self.body) else self.body
        if value is None:
            return {}
        if not isinstance(value, dict):
            raise UsageProblem("the request body must be a JSON object")
        return value


class Core:
    """Settings, decision mode, guard and view adapters, and the JSON API on top of them."""

    kind = "aqt core"           # names this process in refusals

    def __init__(self, config: UiConfig, mode: Mode, guard: Guard | None = None, *, log=None,
                 clock: Callable[[], float] = time.monotonic):
        from .views.changes import ChangesView
        from .views.overview import TrailAttention
        from .views.trail import TrailView
        self.config, self.mode = config, mode
        self.guard = guard or Guard(mode, peer_lookup=parent_peer)     # the HTTP server passes its own
        self.log = log or (lambda line: print(line, file=sys.stderr, flush=True))
        self.trail = TrailView()
        self.recorder = Recorder()
        self.activity = Sessions(self.trail)
        self.trail_attention = TrailAttention(clock)
        self.changes = ChangesView(config.projects, config.change_checks)
        self.shown: dict = {}       # quarantine pages sent; the core has one session, the HTTP server one per browser

    def start_recorder(self) -> None:
        if self.mode.decisions:
            threading.Thread(target=self.recorder.resume, daemon=True, name="aqt-recorder-start").start()

    # fresh adapters per request: they read the tools' configuration each time
    def quarantine(self):
        from .views.quarantine import QuarantineView
        return QuarantineView()

    def capa(self):
        from .views.capa import CapaView
        return CapaView()

    def signatures(self):
        from .views.signatures import SignaturesView
        return SignaturesView()

    def session_info(self) -> dict:
        self.reload_config()
        views = ("aqt_quarantine", "aqt_signoff", "aqt_change", "aqt_capa", "aqt_validate")
        return {"mode": self.mode.as_dict(), "version": __version__,
                "installed": {name: installed(name) for name in views},
                "install": {name.replace("_", "-"): install_command(name.replace("_", "-"))
                            for name in views if not installed(name)},
                "projects": [str(p) for p in self.config.projects],
                "features": {"quality_module": self.config.quality_module},
                "platform": platform.SYSTEM}

    def handle(self, method: str, path: str, query: dict, body=None, *,
               human_check: Callable[[], Callable] | None = None, shown: dict | None = None) -> Response:
        """Answer one API request (``path`` starts with ``/api/``). ``body`` is the JSON object sent, or a
        callable that reads it (the HTTP server reads a body only for routes that use one).
        ``human_check`` makes the human check of a decision (default: the guard's check, which in the
        core looks at this process's parent); ``shown`` is the session's record of quarantine pages sent. Never raises."""
        request = Request(method, path, query, body,
                          human_check or (lambda: self.guard.human_check(None, None)),
                          self.shown if shown is None else shown)
        try:
            response = self._route(request)
        except ActivityProblem as error:
            fields = {"reason_text": str(error)} if request.path.rstrip("/") in (
                "/api/projects/grants", "/api/projects/grants/remove") else {}
            response = Response(error.status, {"ok": False, "reason_code": error.code, **fields,
                                               **activity_words(error.code, error.path)})
        except ViewProblem as error:
            response = problem(error.status, str(error),
                               **({"install": error.install} if isinstance(error, NotInstalled) else {}),
                               **({"field": error.field} if getattr(error, "field", None) else {}),
                               **coded_fields("message", error))
        except Exception as error:  # noqa: BLE001 - never crash the core; never echo the request
            detail = traceback.format_exc()
            for secret in (request.secret, request.new_secret):
                if secret:
                    detail = detail.replace(secret, REMOVED)
            self.log(f"aqt-ui internal error: {detail}")
            response = problem(500, f"internal error: {type(error).__name__}")
        if response.text is None and response.data is None:
            response.body = scrub(scrub(response.body, request.secret), request.new_secret)
        request.secret = request.new_secret = None
        return response

    def _route(self, req: Request) -> Response:
        query = req.query
        parts = [part for part in req.path.split("/")[2:] if part]
        route = (req.method, *parts)
        quality_route = (route[1:2] in (("capa",), ("qualifications",))
                         or route[1:3] in (("trail", "review"), ("trail", "review-params")))
        if quality_route or route[1:2] in (("change",), ("changes",)) or route == ("GET", "trail", "status"):
            self.reload_config()
        if quality_route and not self.config.quality_module:
            if req.method == "POST":
                self.log(f"aqt-ui {req.path}: refused (module_off)")
            return problem(404, "The quality module is off.", reason_code="module_off")
        if route == ("GET", "session"):
            return Response(200, self.session_info())
        if route == ("GET", "overview"):
            from .views.overview import build
            self.reload_config()
            return Response(200, {**build(self), "project_count": sum(p.is_dir() for p in self.config.projects),
                                  "running_sessions": self.activity.running()})
        if route == ("GET", "sessions"):
            if not (platform.IS_LINUX or platform.IS_WINDOWS or platform.IS_MACOS):
                raise ActivityProblem("activity_linux", 501)
            state = {"sessions": self.activity.list()}
            if platform.IS_MACOS:
                state["codex_file_login_missing"] = not (Path.home() / ".codex" / "auth.json").is_file()
            return Response(200, state)
        if req.method == "GET" and len(parts) in (2, 3) and parts[0] == "sessions":
            if len(parts) == 2:
                return Response(200, self.activity.view(parts[1]))
            if parts[2] == "events":
                return Response(200, self.activity.page(parts[1], query))
            if parts[2] == "check":
                return Response(200, self.activity.check(parts[1]))
        if route == ("POST", "sessions"):
            def start(body):
                self.reload_config()
                return {"id": self.activity.start(body.get("project"), body.get("harness"), self.config.projects,
                                                  observe=body.get("observe") is not False)}
            return self._session_change(req, start)
        if req.method == "POST" and len(parts) == 3 and parts[0] == "sessions" and parts[2] == "stop":
            return self._session_change(req, lambda _body: self.activity.stop(parts[1]))
        if req.method == "POST" and len(parts) == 3 and parts[0] == "sessions" and parts[2] == "seen":
            return self._session_change(req, lambda _body: self.activity.mark_seen(parts[1]))
        if route == ("POST", "trail", "verify"):
            started = self.trail.verify_now()
            return Response(202, {"ok": True, "started": started})
        if route == ("GET", "trail", "status"):
            return Response(200, {"status": self.trail.status(include_review=self.config.quality_module),
                                  "alcoa": self.trail.alcoa()})
        if route == ("GET", "trail", "records"):
            before, offset, limit = query.get("before"), query.get("offset"), query.get("limit")
            return Response(200, self.trail.records(
                since=query.get("since"), until=query.get("until"), type=query.get("type"),
                actor=query.get("actor"), action=query.get("action"), subject=query.get("subject"),
                session=query.get("session"), before=int(before) if before and before.isdigit() else None,
                offset=int(offset) if offset and offset.isdigit() else 0,
                limit=int(limit) if limit and limit.isdigit() else PAGE))
        if route == ("POST", "trail", "review", "run"):
            return self._setup_step(req, lambda body: {"ok": True, **self.trail.review_run(
                since=str(body.get("since") or "") or None, until=str(body.get("until") or "") or None),
                "signers": signer_list()})
        if len(route) == 5 and route[:3] == ("POST", "trail", "review") and route[4] == "sign":
            return self._decide(req, lambda body, check: self.trail.review_sign(
                route[3], shown_head=str(body.get("head") or ""),
                shown_sha256=str(body.get("worksheet_sha256") or ""), dispositions=body.get("dispositions") or {},
                notes=body.get("notes") or {}, reason=str(body.get("reason") or ""),
                conclusion=str(body.get("conclusion") or ""), passphrase=req.secret or "",
                signer_id=str(body.get("signer_id") or ""), human_check=check))
        if route == ("GET", "trail", "export"):
            name, data = self.trail.export()
            return Response(200, content_type="application/gzip", data=data, filename=name)
        if len(route) == 4 and route[:3] == ("GET", "trail", "record"):
            found = self.trail.record(route[3])
            return problem(404, f"no record {route[3]}") if found is None else Response(200, found)
        if route == ("GET", "quarantine"):
            return Response(200, self.quarantine().cases(query.get("state")))
        if len(route) == 3 and route[:2] == ("GET", "quarantine"):
            page = query.get("page") or "0"
            return Response(200, self.quarantine().case(unquote(route[2]), full=query.get("full") == "1",
                                                        page=int(page) if page.isdigit() else 0, shown=req.shown))
        if len(route) == 4 and route[:3] == ("POST", "quarantine", "sources") and route[3] in ("trust", "revoke"):
            return self._decide(req, lambda body, check: self.quarantine().trust(
                str(body.get("domain") or ""), reason=str(body.get("reason") or ""), passphrase=req.secret or "",
                signer_id=body.get("signer_id"), human_check=check, expires=str(body.get("expires") or "") or None,
                subdomains=bool(body.get("subdomains")), revoke=route[3] == "revoke",
                shown_record=str(body.get("record") or "") or None))
        if len(route) == 4 and route[:2] == ("POST", "quarantine") and route[3] in ("release", "threat"):
            return self._decide(req, lambda body, check: self.quarantine().decide(
                unquote(route[2]), route[3], reason=str(body.get("reason") or ""), passphrase=req.secret or "",
                shown_sha256=str(body.get("content_sha256") or ""), signer_id=body.get("signer_id"),
                human_check=check, overrule_threat=bool(body.get("overrule_threat")), shown=req.shown))
        if route == ("GET", "changes"):
            return Response(200, self.changes.summary())
        if len(route) == 4 and route[:3] == ("GET", "changes", "actions"):
            return Response(200, self.changes.action(route[3]))
        if len(route) == 5 and route[:3] == ("POST", "changes", "actions") and route[4] == "resolve":
            return self._decide(req, lambda body, check: self.changes.resolve_action(
                route[3], outcome=str(body.get("outcome") or ""), expected_hash=str(body.get("expected_hash") or ""),
                reason=str(body.get("reason") or ""), passphrase=req.secret or "", signer_id=body.get("signer_id"),
                human_check=check))
        if route == ("POST", "trail", "anchor"):
            return self._setup_step(req, lambda body: self.trail.anchor_now())
        if route == ("POST", "trail", "review-params", "keep"):
            return self._setup_step(req, lambda body: self.trail.accept_review_params(
                body.get("params") if isinstance(body.get("params"), dict) else {}))
        if route == ("POST", "trail", "review-params", "reset"):
            return self._setup_step(req, lambda body: self.trail.reset_review_params(
                body.get("params") if isinstance(body.get("params"), dict) else {}))
        if len(route) == 5 and route[:3] == ("POST", "changes", "actions") and route[4] in ("approve", "reject"):
            return self._decide(req, lambda body, check: self.changes.decide_action(
                route[3], route[4], expected_hash=str(body.get("expected_hash") or ""),
                reason=str(body.get("reason") or ""), passphrase=req.secret or "",
                signer_id=body.get("signer_id"), human_check=check))
        if route == ("POST", "changes", "plans", "approve"):
            return self._decide(req, lambda body, check: self.changes.approve_plan(
                str(body.get("root") or ""), str(body.get("plan_id") or ""),
                shown_record=str(body.get("record") or ""), shown_sha256=str(body.get("sha256") or ""),
                reason=str(body.get("reason") or ""), passphrase=req.secret or "",
                signer_id=body.get("signer_id"), human_check=check))
        if len(route) == 4 and route[:2] == ("GET", "change"):
            return Response(200, self.changes.change(route[2], unquote(route[3]), fresh=query.get("fresh") == "1"))
        if len(route) == 5 and route[:2] == ("POST", "change") and route[4] == "attest":
            return self._decide(req, lambda body, check: self.changes.attest_item(
                route[2], unquote(route[3]), item=str(body.get("item") or ""), shown_basis=str(body.get("basis") or ""),
                reason=str(body.get("reason") or ""), passphrase=req.secret or "", signer_id=body.get("signer_id"),
                human_check=check))
        if len(route) == 5 and route[:2] == ("POST", "change") and route[4] == "release":
            return self._decide(req, lambda body, check: self.changes.sign_release(
                route[2], unquote(route[3]), shown_record=str(body.get("record") or ""),
                shown_sha256=str(body.get("sha256") or ""), shown_path=str(body.get("path") or ""),
                reason=str(body.get("reason") or ""),
                passphrase=req.secret or "", signer_id=body.get("signer_id"), human_check=check))
        if route == ("GET", "signatures"):
            return Response(200, self.signatures().registry())
        if route == ("POST", "signers", "replace-key"):
            from .views.signatures import replace_key
            return self._decide(req, lambda _body, check: replace_key(req.secret or "", req.new_secret or "", check))
        if route == ("GET", "signatures", "verify"):
            return Response(200, self.signatures().verify(file=query.get("file"), record=query.get("record"),
                                                          sha256=query.get("sha256")))
        if route == ("GET", "signatures", "manifest"):
            result = self.signatures().verify(file=query.get("file"), record=query.get("record"),
                                              sha256=query.get("sha256"))
            html_format = query.get("format") == "html"
            # an attachment, never rendered as a page of this origin
            return Response(200, text=result["manifest_html"] if html_format else result["manifest_md"],
                            content_type="application/octet-stream" if html_format else "text/markdown; charset=utf-8",
                            filename="signature-manifest." + ("html" if html_format else "md"))
        if route == ("GET", "capa"):
            return Response(200, self.capa().summary())
        if route == ("GET", "capa", "trends"):
            return Response(200, text=self.capa().trends(), content_type="text/markdown; charset=utf-8",
                            filename="capa-trends.md")
        if len(route) == 3 and route[:2] == ("GET", "capa"):
            return Response(200, self.capa().deviation(route[2]))
        if len(route) == 5 and route[:3] == ("POST", "capa", "candidates") and route[4] in ("accept", "dismiss"):
            return self._decide(req, lambda body, check: self.capa().decide(
                route[4], route[3], reason=str(body.get("reason") or ""), passphrase=req.secret or "",
                signer_id=body.get("signer_id"), human_check=check))
        if len(route) == 5 and route[:3] == ("POST", "capa", "actions") and route[4] == "approve":
            return self._decide(req, lambda body, check: self.capa().approve_action(
                route[3], expected_hash=str(body.get("expected_hash") or ""), reason=str(body.get("reason") or ""),
                passphrase=req.secret or "", signer_id=body.get("signer_id"), human_check=check))
        if len(route) == 4 and route[:2] == ("POST", "capa") and route[3] == "actions":
            return self._decide(req, lambda body, check: self.capa().plan_action(
                route[2], body, passphrase=req.secret or "", signer_id=body.get("signer_id"), human_check=check,
                shown_version=str(body.get("version") or "")))
        if len(route) == 5 and route[:3] == ("POST", "capa", "actions") and route[4] == "implement":
            return self._decide(req, lambda body, check: self.capa().implement_action(
                route[3], expected_sha256=str(body.get("expected_sha256") or ""), reason=str(body.get("reason") or ""),
                passphrase=req.secret or "", signer_id=body.get("signer_id"), human_check=check,
                shown_version=str(body.get("version") or "")))
        if len(route) == 5 and route[:3] == ("POST", "capa", "actions") and route[4] == "cancel":
            return self._decide(req, lambda body, check: self.capa().cancel_action(
                route[3], reason=str(body.get("reason") or ""), passphrase=req.secret or "",
                signer_id=body.get("signer_id"), human_check=check, shown_version=str(body.get("version") or "")))
        if len(route) == 4 and route[:2] == ("POST", "capa") and route[3] == "investigate":
            return self._decide(req, lambda body, check: self.capa().investigate(
                route[2], body, passphrase=req.secret or "", signer_id=body.get("signer_id"), human_check=check,
                shown_version=str(body.get("version") or "")))
        if len(route) == 4 and route[:2] == ("POST", "capa") and route[3] == "close":
            return self._decide(req, lambda body, check: self.capa().decide(
                "close", route[2], reason=str(body.get("reason") or ""), passphrase=req.secret or "",
                signer_id=body.get("signer_id"), human_check=check, shown_version=str(body.get("version") or ""),
                no_action=bool(body.get("no_action"))))
        if route == ("POST", "qualifications", "decide"):
            from .views.qualifications import decide
            return self._decide(req, lambda body, check: decide(
                str(body.get("run") or ""), decision=str(body.get("decision") or ""),
                report_sha256=str(body.get("report_sha256") or ""), reason=str(body.get("reason") or ""),
                passphrase=req.secret or "", signer_id=body.get("signer_id"), human_check=check))
        if route == ("GET", "qualifications"):
            from .views.qualifications import qualifications
            return Response(200, qualifications(self.config.qualification_warn_days))
        if route[1:2] in (("setup",), ("projects",), ("settings",)):
            return self._setup_route(req, route)
        return problem(404, "not found")

    # -- first-run setup, Settings and Projects: aqt-cli's checks and steps (views/setup.py) ---------------
    def _setup_route(self, req: Request, route: tuple) -> Response:
        from .views import settings, setup
        query = req.query
        if route == ("GET", "setup"):
            return Response(200, setup.status())
        if route == ("GET", "setup", "state"):
            self.reload_config()
            return Response(200, setup.wizard_state(self._practice_progress, connected=bool(self.config.projects)))
        if route == ("POST", "setup", "state"):
            def complete(body):
                self.reload_config()
                return setup.wizard_complete(body.get("step", body.get("done")), self._practice_progress,
                                             connected=bool(self.config.projects), skip=body.get("skip") is True)
            return self._setup_step(req, complete)
        if route == ("POST", "setup", "practice"):
            return self._setup_step(req, lambda _body: self.quarantine().practice())
        if route in (("GET", "setup", "box"), ("POST", "setup", "box", "fix")):
            from .box_setup import box_status, fix_box
            if req.method != "GET":
                return self._setup_step(req, fix_box)
            status = box_status()
            if platform.IS_WINDOWS:
                from .activity import system_env
                from .activity_pi import git_bash

                status["pi_git_bash_missing"] = not git_bash(system_env(), Path.home())
            return Response(200, status)
        if route == ("GET", "setup", "signer-id"):
            return Response(200, setup.signer_id(str(query.get("name") or ""), str(query.get("id") or "")))
        if route == ("POST", "setup", "apply"):
            def apply(body):
                check = str(body.get("check") or "")
                if check == "writer":
                    result = self.recorder.ensure()
                    if self.trail.check is None or self.trail.check.get("missing"):
                        self.trail.verify_now()
                    return result
                result = setup.apply(check)
                if result.get("applied") and check == "trail.init":
                    self.trail.verify_now()
                if result.get("applied") and check == "trail.config":
                    # the setup wrote trail.toml with this computer's time zone: the person keeps those values, on record
                    differs = self.trail.review_profile()["differs_from_builtin"]
                    if differs:
                        try:
                            self.trail.accept_review_params(differs, reason="written by the AQT setup with this "
                                                            "computer's time zone")
                        except ViewProblem as error:
                            result["kept_error"] = str(error)
                return result
            return self._setup_step(req, apply)
        if route == ("POST", "setup", "enrol"):
            return self._decide(req, lambda body, check: setup.enrol(
                name=str(body.get("name") or ""), role=str(body.get("role") or ""),
                signer=str(body.get("signer_id") or ""), passphrase=req.secret or "", human_check=check))
        if route == ("GET", "projects", "grants"):
            from .activity_grants import connected_project, project_grants
            self.reload_config()
            project = connected_project(query.get("project"), self.config.projects)
            return Response(200, {"project": str(project), "grants": project_grants(project)})
        if route in (("POST", "projects", "grants"), ("POST", "projects", "grants", "remove")):
            from .activity_grants import connected_project, set_grant

            def grant(body):
                self.reload_config()
                project = connected_project(body.get("project"), self.config.projects)
                return set_grant(project, body.get("path"), body.get("mode"), remove=route[-1] == "remove")
            return self._session_change(req, grant)
        if route == ("GET", "projects"):
            self.reload_config()
            return Response(200, setup.projects(self.config, self.trail.index))
        if route == ("GET", "projects", "preview"):
            return Response(200, setup.project_preview(str(query.get("path") or ""), self.config.path or ui_config_path()))
        if route == ("POST", "projects", "connect"):
            def connect(body):
                items = body.get("items")
                on = settings.toggle({"on": body.get("change_checks", False)})
                path = self.config.path or ui_config_path()
                with settings_lock(path):
                    result = setup.project_connect(
                        str(body.get("path") or ""), items if isinstance(items, list) else [],
                        change_checks=on, config_path=path)
                self.reload_config()                 # ui.toml may list the project now
                return result
            return self._setup_step(req, connect)
        if route == ("POST", "projects", "change-checks"):
            def change_checks(body):
                result = setup.set_change_checks(body.get("project"), settings.toggle(body),
                                                 config_path=self.config.path or ui_config_path(),
                                                 reason=body.get("reason"), passphrase=req.secret or "")
                self.reload_config()
                return result
            return self._setup_step(req, change_checks)
        if route == ("POST", "projects", "remove"):
            def remove(body):
                result = setup.project_remove(body.get("project"), reason=body.get("reason"),
                                              config_path=self.config.path or ui_config_path(), passphrase=req.secret or "",
                                              decision_id=body.get("decision_id"))
                self.reload_config()
                return result
            return self._setup_step(req, remove)
        if route == ("POST", "projects", "git-init"):
            def git_init(body):
                self.reload_config()
                result = setup.project_git_init(body.get("project"), self.config.projects)
                if result["ok"]:
                    self.changes.forget(Path(body["project"]).expanduser().resolve())
                return result
            return self._setup_step(req, git_init)
        if route == ("POST", "projects", "disconnect"):
            return self._setup_step(req, self._disconnect)
        if route == ("POST", "settings", "quality-module"):
            def quality_module(body):
                result = settings.set_quality_module(self.config.path or ui_config_path(), settings.toggle(body))
                self.reload_config()
                return result
            return self._setup_step(req, quality_module)
        if route == ("POST", "settings", "test-mode"):
            return self._setup_step(req, lambda body: self.trail.set_test_mode(settings.toggle(body), req.secret or ""))
        if route == ("GET", "settings", "timestamp"):
            return Response(200, self.trail.timestamp())
        if route == ("POST", "settings", "timestamp"):
            return self._setup_step(req, self.trail.set_timestamp)
        if route in (("GET", "settings", "observe-every-start"), ("POST", "settings", "observe-every-start")):
            if platform.IS_WINDOWS:
                def unavailable(_body):
                    raise ActivityProblem("activity_observe_shell", 501)
                return unavailable(None) if req.method == "GET" else self._session_change(req, unavailable)
            from .activity_wrappers import observe_status, set_observe

            def linux_only(body=None):
                if not platform.IS_LINUX:
                    raise ActivityProblem("activity_observe_shell", 501)
                return observe_status() if body is None else set_observe(body)

            return Response(200, linux_only()) if req.method == "GET" else self._session_change(req, linux_only)
        if route == ("GET", "settings", "autostart"):
            return Response(200, {"on": False, "available": False})
        if route == ("POST", "settings", "autostart"):
            return self._setup_step(req, lambda _body: _desktop_only(), status=501)
        if route == ("POST", "settings", "autostart", "authorize"):
            return self._setup_step(req, _authorize_autostart)
        # macOS: Claude Code's sign-in for the box, a token kept in the Keychain (claude_login.py); never echoed
        if route == ("GET", "settings", "claude-login"):
            from .claude_login import status
            return Response(200, status())
        if route[:3] == ("POST", "settings", "claude-login") and route[3:] in ((), ("remove",), ("terminal",)):
            from . import claude_login

            def claude_sign_in(body):
                if route[3:] == ("remove",):
                    return claude_login.remove()
                if route[3:] == ("terminal",):
                    return claude_login.open_terminal()
                token = body.get("token")
                req.secret = "".join(token.split()) if isinstance(token, str) else None  # kept out of answers, logs
                return claude_login.save(token)
            return self._session_change(req, claude_sign_in)
        return problem(404, "not found")

    def _disconnect(self, body: dict) -> dict:
        """Stop listing a connected folder (POST /api/projects/disconnect {project}). Its hooks, rules and records
        stay; connecting it again lists it again."""
        from .config import remove_project
        from .views.setup import check_no_pending_removal

        path = self.config.path or ui_config_path()
        with settings_lock(path):
            self.reload_config()
            folder = body.get("project")
            try:
                target = Path(folder).expanduser().resolve() if isinstance(folder, str) and folder else None
                listed = target is not None and target in {p.resolve() for p in self.config.projects}
            except (OSError, RuntimeError, ValueError):
                listed = False
            if not listed or self.config.path is None:
                raise UsageProblem(Text("ui.project.choose_connected", "Choose a connected project folder."))
            check_no_pending_removal(path, target)
            removed = remove_project(path, target)
        self.reload_config()
        return {"ok": bool(removed), "root": str(target), "removed": removed}

    def _practice_progress(self) -> tuple[str | None, bool]:
        return self.quarantine().practice_progress()

    def reload_config(self) -> None:
        """Read ui.toml again (the Projects area and project init change it); keep the old one if it is broken."""
        from .views.changes import ChangesView
        try:
            fresh = load_config(self.config.path)
        except (OSError, ValueError) as error:
            self.log(f"aqt-ui: ui.toml cannot be read again: {error}")
            return
        if fresh.path is None:
            return
        if fresh.projects != self.config.projects or fresh.change_checks != self.config.change_checks:
            self.changes = ChangesView(fresh.projects, fresh.change_checks)
        self.config = fresh

    def _session_change(self, req: Request, call) -> Response:
        if not self.mode.decisions:
            raise ActivityProblem("activity_read_only", 403)
        return self._setup_step(req, call)

    def _setup_step(self, req: Request, call, *, status: int = 200) -> Response:
        """A setup step that changes files or services (no signature): refused in read-only mode and checked by
        the same human check as a decision, before anything is done."""
        if self.mode.explicit:
            self.log(f"aqt-ui setup {req.path}: refused (read_only)")
            text = Text("ui.setup.read_only", "Open AQT with changes enabled to continue.")
            return problem(403, text, reason_code="read_only", **coded_fields("message", text))
        check = req.human_check()
        peer = getattr(check, "peer", None)
        outcome = "failed"
        try:
            try:
                check()
            except HumanCheckError as error:
                code = "agent_context" if error.context.is_agent else "no_tty"
                outcome = f"refused ({code})"
                text = Text("ui.setup.open_yourself", "Open AQT yourself to make changes.")
                return problem(403, text, reason_code=code, reason_text=str(text), **coded_fields("message", text))
            body = req.read_body()
            passphrase = body.get("passphrase")
            req.secret = passphrase if isinstance(passphrase, str) else None
            result = call(body)
            if result.get("reason_code") == "auth_failed":
                outcome = "refused (auth_failed)"
                return Response(403, result)
            outcome = "done" if result.get("ok", True) else "not done"
            return Response(status, result)
        except Stale:
            outcome = "refused (stale)"
            raise
        finally:
            who = peer.describe() if peer is not None else "an unidentified process"
            self.log(f"aqt-ui setup {req.path} from {who}: {outcome}")

    def _decide(self, req: Request, call) -> Response:
        """A human-only request. The package runs the guard first and records a refusal itself;
        the passphrase is used once to unlock the key and dropped with the request."""
        if self.mode.explicit:
            self.log(f"aqt-ui decision {req.path}: refused (read_only)")
            return problem(403, f"refused: this {self.kind} was started with --read-only")
        body = req.read_body()
        passphrase = body.pop("passphrase", None)
        req.secret = passphrase if isinstance(passphrase, str) and passphrase else None
        new_passphrase = body.pop("new_passphrase", None)
        req.new_secret = new_passphrase if isinstance(new_passphrase, str) and new_passphrase else None
        check = req.human_check()
        peer = getattr(check, "peer", None)
        outcome = "failed"
        try:
            result = call(body, check)
            outcome = ("recorded " if result.get("ok") else "refused ") + str(result.get("record_id") or "-")
            return Response(200 if result.get("ok") else 403, result)
        except ViewProblem as error:
            outcome = f"not signed ({error.status})"
            raise
        finally:
            who = peer.describe() if peer is not None else "an unidentified process"
            self.log(f"aqt-ui decision {req.path} from {who}: {outcome}")


def _desktop_only() -> dict:
    text = Text("ui.autostart.desktop_only", "Open AQT Companion to change when it starts.")
    return {"ok": False, "reason_code": "desktop_only", "message": text, **coded_fields("message", text)}


def _authorize_autostart(body: dict) -> dict:
    """The desktop asks its local core to check each setting change before using the OS launcher."""
    on = body.get("on")
    if not isinstance(on, bool):
        raise UsageProblem(Text("ui.autostart.choose_toggle", "Choose whether AQT starts with your computer."))
    return {"on": on}


def signer_list() -> list[dict]:
    from .views import installed as has
    if not has("aqt_signoff"):
        return []
    from .views.changes import _signers
    return _signers()


# -- the queue event -------------------------------------------------------------------------------------
NOTICE_DE = {
    "observation_interrupted": "Beobachtung unterbrochen",
    "observation_outside": "Sitzung außerhalb von AQT",
    "case_practice": "Übungsfall",
    "case_held": "Quarantäne hält Inhalt von {source} zurück",
    "case_held_tool": "Quarantäne hält das Ergebnis von {source} zurück",
    "case_warned": "Quarantäne warnt vor Inhalt von {source}",
    "case_warned_tool": "Quarantäne warnt vor dem Ergebnis von {source}",
    "action_prepared": "Aktion {action} wartet auf Freigabe",
    "action_unknown": "Ergebnis von Aktion {action} unklar",
    "plan_approval": "Plan {plan} wartet auf Genehmigung",
    "git_program": "Git-Konfiguration von {project_name} nennt ein Programm",
    "plan_error": "Änderung {plan} kann nicht angezeigt werden",
    "release": "Änderung {plan} ist bereit zur Freigabe",
    "finish_unbound": "Abschluss passt nicht zu Änderung {plan}",
    "trail_missing": "Audit Trail einrichten",
    "trail_broken": "Audit Trail beschädigt",
    "trail_changed": "Audit Trail wurde verändert",
    "trail_problems": "Prüfung des Audit Trails meldet Probleme",
    "writer_down": "Aufzeichnung pausiert",
    "spooled": "Einträge warten auf die Aufzeichnung",
    "review_due": "Review des Audit Trails fällig",
    "review_params": "Review-Einstellungen weichen ab",
    "unanchored": "Externer Zeitstempel fehlt",
    "test_mode": "Testmodus ist aktiv",
    "refusals": "Entscheidungsversuche wurden abgelehnt",
    "alcoa_fail": "Nachweisprüfung fehlgeschlagen",
    "capa_candidates": "Mögliche Abweichungen zur Prüfung",
    "capa_overdue": "Untersuchungen überfällig",
    "qualification_expired": "Qualifizierung von {subject} abgelaufen",
    "qualification_expiring": "Qualifizierung von {subject} läuft ab",
    "qualification_triggered": "Erneute Qualifizierung von {subject} nötig",
    "qualification_waiting": "Ein Lauf von {subject} wartet auf deine Entscheidung",
}


def notice_title(entry: dict, lang: str = "en") -> str:
    """One line for a system notification about a queue entry."""
    args, key, state = entry["args"], entry["key"], entry["state"]
    if key == "trail_missing" and state == "missing":
        return "Audit Trail fehlt" if lang == "de" else "Audit trail is missing"
    if key == "action_prepared" and state.startswith("expired:"):
        action = args["action"]
        return f"Freigabe für Aktion {action} abgelaufen" if lang == "de" else f"Approval for action {action} expired"
    if lang == "de":
        if key == "gate":
            plan = args.get("plan", "?")
            return (f"Manuelle Prüfung für {plan} nötig" if args["decision"] == "MANUAL_VERIFY_REQUIRED"
                    else f"{plan} wartet auf Prüfungen")
        template = NOTICE_DE.get(key)
        if template:
            return template.format_map({name: args.get(name, "?") for name in ("source", "action", "plan", "subject")})
    if key != "case_practice" and entry.get("view") == "quarantine" and entry.get("code") in ("held", "warned"):
        verb = "holds" if entry["code"] == "held" else "warns about"
        return f"Quarantine {verb} content from {args.get('source') or 'an unknown source'}"
    return str(entry.get("title") or entry.get("id"))


class QueueWatch:
    """What changed in the "Needs you" queue since the last look (``poll``). The queue comes from the
    overview, which reads the tools' stored state; the trail is not verified for it."""

    def __init__(self, core: Core, *, lang: str = "en"):
        self.core = core
        self.lang = lang
        self.known: dict[str, dict] | None = None
        self.hosted = False

    def poll(self) -> dict | None:
        """The body of a ``queue`` event, or None while IDs and states stay the same."""
        from .views.overview import build
        self.core.reload_config()
        current = {entry["id"]: {"id": entry["id"], "title": notice_title(entry, self.lang), "kind": entry["view"],
                                 "key": entry["key"], "args": entry["args"], "lane": entry["lane"],
                                 "state": entry["state"]}
                   for entry in build(self.core)["needs"]}
        hosted, previously_hosted = self.core.recorder.hosted, self.hosted
        self.hosted = hosted
        known, self.known = self.known, current
        if known is None:
            new, removed = [], []
        else:
            new = [entry for key, entry in current.items() if key not in known]
            removed = [key for key in known if key not in current]
            if not (new or removed or hosted != previously_hosted or any(
                    (entry["lane"], entry["state"]) != (known[key]["lane"], known[key]["state"])
                    for key, entry in current.items())):
                return None
        # count: the cases that need a person now, the number the app shows; items holds the whole queue
        now = sum(1 for entry in current.values() if entry["lane"] == "now")
        body = {"count": now, "items": list(current.values()), "new": new, "removed": removed}
        if hosted:
            body["recorder_hosted"] = True
        return body


def watch_queue(core: Core, write: Callable[[dict], None], stop: threading.Event, seconds: float, lang: str) -> None:
    """Publish queue and observed-session changes until the core shuts down."""
    watch = QueueWatch(core, lang=lang)
    sessions = {}
    while True:
        try:
            body = watch.poll()
        except Exception:  # noqa: BLE001 - the next look tries again; the requests go on
            core.log(f"aqt core: the queue could not be read: {traceback.format_exc()}")
            body = None
        if body is not None:
            write({"event": "queue", "body": body})
        if platform.IS_LINUX or platform.IS_WINDOWS:
            try:
                fresh = core.activity.states(repair=core.mode.decisions)
                if fresh != sessions:
                    sessions = fresh
                    write({"event": "sessions", "body": {"running": sum(state == "running" for state in fresh.values())}})
            except Exception:  # noqa: BLE001 - try again at the next queue refresh
                core.log(f"aqt core: the sessions could not be read: {traceback.format_exc()}")
        if stop.wait(seconds):
            return


def queue_seconds(environ=os.environ) -> float:
    try:
        return max(0.0, float(environ.get("AQT_CORE_QUEUE_SECONDS", QUEUE_SECONDS)))
    except ValueError:
        return QUEUE_SECONDS


# -- stdio -----------------------------------------------------------------------------------------------
def _line(message: dict) -> bytes:
    return json.dumps(message, default=str, ensure_ascii=False).encode("utf-8") + b"\n"


def serve(core: Core, stdin, stdout, *, workers: int = WORKERS, queue_seconds: float = 0, queue_lang: str = "en") -> int:
    """Answer protocol lines from ``stdin`` (bytes) on ``stdout`` (bytes) until end of input; returns 0.
    With ``queue_seconds`` > 0 a ``queue`` event follows the ready event, and again on every change."""
    lock = threading.Lock()
    stop = threading.Event()

    def write(message: dict) -> None:
        try:
            line = _line(message)
        except (TypeError, ValueError, UnicodeError) as error:   # an answer that cannot be encoded
            line = _line(problem(500, f"internal error: {type(error).__name__}").message(message.get("id")))
        with lock:
            try:
                stdout.write(line)
                stdout.flush()
            except OSError as error:      # the app is gone; its end of input follows
                core.log(f"aqt core: cannot write a response: {error}")

    def answer(request_id, method: str, path: str, body) -> None:
        started = time.monotonic()
        try:
            url = urlsplit(path)
            query = {key: values[-1] for key, values in parse_qs(url.query).items()}
            response = core.handle(method, url.path, query, body)
            core.log(f"aqt core {method} {url.path} {response.status} {(time.monotonic() - started) * 1000:.0f}ms")
        except Exception as error:  # noqa: BLE001 - every request gets an answer
            core.log(f"aqt core internal error: {traceback.format_exc()}")
            response = problem(500, f"internal error: {type(error).__name__}")
        write(response.message(request_id))

    write({"event": "ready", "body": {**core.session_info(), "protocol": PROTOCOL}})
    if queue_seconds > 0:
        threading.Thread(target=watch_queue, args=(core, write, stop, queue_seconds, queue_lang), daemon=True,
                         name="aqt-core-queue").start()
    try:
        _answer_lines(stdin, write, answer, workers)
    finally:
        stop.set()
    return 0


def _answer_lines(stdin, write, answer, workers: int) -> None:
    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="aqt-core") as pool:
        for raw in stdin:
            if not raw.strip():
                continue
            try:
                request = json.loads(raw.decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                write(problem(400, "the request line is not valid JSON").message(None))
                continue
            if not isinstance(request, dict):
                write(problem(400, "a request must be a JSON object").message(None))
                continue
            request_id = request.get("id")
            method, path = request.get("method"), request.get("path")
            if not isinstance(request_id, str):
                write(problem(400, "a request needs a string id").message(request_id))
            elif method not in ("GET", "POST"):
                write(problem(405, "the method must be GET or POST").message(request_id))
            elif not isinstance(path, str) or not path.startswith("/api/"):
                write(problem(404, "not found").message(request_id))
            else:
                pool.submit(answer, request_id, method, path, request.get("body"))


def _protocol_streams():
    """The real stdin and stdout, kept for the protocol; file descriptors 0 and 1 then point at
    ``/dev/null`` and stderr, so neither a stray ``print`` nor a child process can touch the stream."""
    sys.stdout.flush()
    stdin = os.fdopen(os.dup(0), "rb")
    stdout = os.fdopen(os.dup(1), "wb")
    null = os.open(os.devnull, os.O_RDONLY)
    os.dup2(null, 0)
    os.close(null)
    try:
        os.dup2(2, 1)
    except OSError:                  # no stderr: drop such output
        sink = os.open(os.devnull, os.O_WRONLY)
        os.dup2(sink, 1)
        os.close(sink)
    return stdin, stdout


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="aqt core", description="The AQT core for a desktop app: the JSON API "
                                     "of aqt-ui over stdin and stdout (JSON lines, protocol 1), no network.")
    parser.add_argument("--stdio", action="store_true", help="speak the protocol on stdin and stdout (required)")
    parser.add_argument("--read-only", action="store_true", help="never allow decisions from this core")
    parser.add_argument("--config", help="ui.toml to use (default: $XDG_CONFIG_HOME/aqt/ui.toml)")
    parser.add_argument("--lang", choices=("en", "de"), default="en", help="language of queue titles (default: en)")
    parser.add_argument("--mode-check", action="store_true",
                        help="print the mode a core started here would have (JSON) and exit")
    args = parser.parse_args(argv)
    if args.mode_check:
        print(json.dumps(startup_mode(args.read_only, terminal=False).as_dict()))
        return 0
    if not args.stdio:
        parser.error("--stdio is required (the only transport)")
    try:
        config = load_config(args.config)
    except (OSError, ValueError) as error:
        print(f"aqt core: {error}", file=sys.stderr)
        return 2
    mode = startup_mode(args.read_only, terminal=False)
    core = Core(config, mode)
    print("aqt core: decisions are on (each one asks for your passphrase)" if mode.decisions
          else f"aqt core: READ-ONLY. {mode.reason}", file=sys.stderr, flush=True)
    stdin, stdout = _protocol_streams()
    try:
        core.start_recorder()
        if mode.decisions:
            core.activity.recover()
        core.trail.verify_now()      # full verification once at start, in the background
        return serve(core, stdin, stdout, queue_seconds=queue_seconds(), queue_lang=args.lang)
    except KeyboardInterrupt:
        return 0
    finally:
        core.recorder.close()
