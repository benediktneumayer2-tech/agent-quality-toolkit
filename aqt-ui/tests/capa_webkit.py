"""A person takes a possible deviation to a closed one in WebKitGTK at 420 × 680, in English or German (argument en or de):
accept the candidate, open the deviation it opened, record its investigation in the form (empty at first; Enter in a
one-line field decides nothing; the pad says "You record" and has an optional reason), then close it without a
corrective action. The five steps follow along. A small fake core in the page stands in for the desktop app; no
network, no real state. Runs under the system Python.
"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
STATIC = HERE.parent / "src" / "aqt_ui" / "static"

FAKE = r"""
(function () {
  const now = () => new Date().toISOString();
  const C = window.CAPA = { calls: [], accepted: false, state: "open", inv: null, version: 1 };
  const signers = [{ id: "human:demo", name: "Demo Example", role: "quality-manager" }];
  const candidate = { candidate_id: "CAND-1", rule: "refused", source_type: "signoff.refused", source_ref: "rec_refusal", severity: "minor",
    time: "2026-11-30T09:00:00Z", session: null, title: "Refused attempt: release by agent:test:worker-1 (agent_context)" };
  const choices = { root_categories: ["instructions", "missing-context", "tool", "model", "task-specification", "environment", "security", "unclassified"],
    factor_categories: ["method", "machine", "material", "measurement", "people", "environment"], whys: { min: 1, max: 5 },
    kinds: ["corrective", "preventive"], window: { sessions: 20 } };
  const names = ["investigation", "action", "approval", "effect", "closed"];
  const steps = () => {
    const at = { open: ["person", "open", "open", "open", "open"], investigated: ["done", "person", "open", "open", "open"],
      closed: ["done", "skipped", "skipped", "skipped", "done"] }[C.state];
    const current = names.find((n, i) => at[i] === "person" || at[i] === "evidence");
    return names.map((id, i) => ({ id, state: at[i], current: id === current }));
  };
  const deviation = () => ({
    deviation: { dev_id: "DEV-0001", title: candidate.title, state: C.state, severity: "minor", category: "instructions", opened_at: "2026-11-30T09:05:00Z",
      opened_by: "human:demo", due: "2026-11-30T09:05:00Z", basis: C.state === "closed" ? "no-action" : null },
    event: { rule: "refused", title: candidate.title, source_type: "signoff.refused", source_record: "rec_refusal", session: null, time: candidate.time,
      candidate: "CAND-1", opened_record: "rec_1", opened_by: "human:demo" },
    steps: steps(), actions: [], links: [], similar: [], timeline: [{ time: now(), type: "capa.deviation", action: "accepted", id: "rec_1", actor: "human:demo", reason: "A real one" }],
    investigation: C.inv, investigation_status: C.inv ? "recorded" : null, version: "rec_" + C.version,
    can_close_without_action: C.state === "investigated", choices, signers, project_root: "/home/you/agents" });
  const needs = () => C.accepted ? [] : [{ id: "capa:candidates", key: "capa_candidates", lane: "later", state: "pending", severity: "medium", view: "capa",
    since: now(), title: "1 CAPA candidate to accept or dismiss", detail: "", args: { n: 1 } }];
  const session = { mode: { decisions: true }, version: "0.5.0", installed: { aqt_signoff: true, aqt_capa: true }, install: {}, projects: [],
    features: { quality_module: true } };      // deviations belong to the quality process, off by default
  const ok = (body) => ({ status: 200, content_type: "application/json", body });
  function answer(method, url, body) {
    const path = url.split("?")[0];
    C.calls.push([method, path, body || null]);
    if (path === "/api/session") return ok(session);
    if (path === "/api/overview") return ok({ status: { state: "intact", writer: { running: true, spooled: 0 }, check: { checked_at: now() }, records: 40 },
      setup: { needed: false }, needs: needs(), alcoa: [], tools: [], refusals: [], checked_at: now(), project_count: 1 });
    if (path === "/api/sessions") return ok({ sessions: [] });
    if (path === "/api/setup/state") return ok({ step: "done", done: [], resume: false });
    if (path === "/api/setup") return ok({ checks: [], service: true, command: {} });
    if (path === "/api/capa") return ok({ candidates: C.accepted ? [] : [candidate], signers, effectiveness: [],
      deviations: C.accepted ? [{ dev_id: "DEV-0001", title: candidate.title, state: C.state, severity: "minor", overdue: false, due: now(), num: 1 }] : [],
      counts: { candidates: C.accepted ? 0 : 1, overdue: 0, open: C.accepted && C.state !== "closed" ? 1 : 0, not_effective: 0 } });
    if (path === "/api/capa/DEV-0001" && C.accepted) return ok(deviation());
    if (method === "POST" && path === "/api/capa/candidates/CAND-1/accept") {
      C.accepted = true;
      return ok({ ok: true, record_id: "rec_1", record_type: "capa.deviation", time: now(), dev_id: "DEV-0001",
        message: "accept recorded (DEV-0001)", message_code: "ui.capa.accept_recorded", message_args: { dev: "DEV-0001" } });
    }
    if (method === "POST" && path === "/api/capa/DEV-0001/investigate") {
      if (body.version !== "rec_" + C.version) return { status: 409, content_type: "application/json", body: { ok: false, message: "changed" } };
      C.state = "investigated";
      C.version += 1;
      C.inv = { dev_id: "DEV-0001", whys: body.whys, factors: body.factors, root_cause: body.root_cause, root_category: body.root_category };
      return ok({ ok: true, record_id: "rec_2", record_type: "capa.investigation", time: now(), dev_id: "DEV-0001", action: "recorded",
        message: "investigation recorded (DEV-0001)", message_code: "ui.capa.investigation_recorded", message_args: { dev: "DEV-0001" } });
    }
    if (method === "POST" && path === "/api/capa/DEV-0001/close") {
      if (body.version !== "rec_" + C.version || !body.no_action) return { status: 409, content_type: "application/json", body: { ok: false, message: "changed" } };
      C.state = "closed";
      C.version += 1;
      return ok({ ok: true, record_id: "rec_3", record_type: "capa.closure", time: now(), dev_id: "DEV-0001",
        message: "close recorded (DEV-0001)", message_code: "ui.capa.close_recorded", message_args: { dev: "DEV-0001" } });
    }
    return { status: 404, content_type: "application/json", body: { ok: false, message: "not found" } };
  }
  window.__TAURI__ = {
    event: { listen: async () => () => {} },
    core: { invoke: async (command, args) => {
      if (command === "core_session") return session;
      if (command === "core_request") return answer(args.method, args.path, args.body);
      if (command === "window_state") return { mode: "slim", can_on_top: true, has_tray: true };
      if (command === "machines") return { machines: [], current: null, state: { state: "ready" } };
      if (command === "updates") return { enabled: false };
      return null;
    } },
  };
})();
"""

CHECK = r"""
(async () => {
  const report = (error) => window.webkit.messageHandlers.result.postMessage(error);
  const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
  const until = async (read, what) => {
    for (let i = 0; i < 400; i++) { const value = read(); if (value) return value; await wait(20); }
    throw new Error("Timed out waiting for " + what);
  };
  const $ = (s, root = document) => root.querySelector(s);
  const posts = () => CAPA.calls.filter((c) => c[0] === "POST");
  const W = WORDS[EXPECTED];
  const keysOf = () => [...document.querySelectorAll(".decide .key.wide")];
  const keyNamed = (words) => keysOf().find((k) => k.textContent.trim() === words);
  const type = (el, value) => { el.value = value; el.dispatchEvent(new Event("input", { bubbles: true })); el.dispatchEvent(new Event("change", { bubbles: true })); };
  const enter = (el) => el.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true, cancelable: true }));
  const sign = async (reason, optional) => {
    const pad = await until(() => $("dialog.sign-pad[open]"), "the pad");
    const area = $("textarea", pad);
    if (area.value !== "") throw new Error("The reason starts with: " + area.value);
    if (area.required === !!optional) throw new Error("The reason field is " + (area.required ? "required" : "optional"));
    if (reason) type(area, reason);
    type($("input[type=password]", pad), "a passphrase 16c");
    const key = $(".pad-actions .key.signal", pad);
    const before = posts().length;
    enter(key);
    await wait(150);
    if (posts().length !== before) throw new Error("Enter on the pad's key recorded");
    return { pad, key };
  };
  const meter = () => [...document.querySelectorAll(".step-meter .seg-state")].map((x) => x.textContent.trim());
  try {
    // 1. the candidate: accept it
    await until(() => keyNamed(W.accept), "the candidate's options");
    if (document.documentElement.lang !== EXPECTED) throw new Error("The page language is " + document.documentElement.lang);
    if (document.activeElement && document.activeElement.closest(".decide")) throw new Error("A deciding key has the focus");
    enter(document.activeElement);
    await wait(150);
    if ($("dialog[open]") || posts().length) throw new Error("Enter decided something");
    keyNamed(W.accept).click();
    let { key } = await sign("A real deviation");
    key.click();
    await until(() => $(".recorded"), "the accept record");
    // 2. the deviation it opened, from the record
    const open = await until(() => [...document.querySelectorAll(".recorded a")].find((a) => a.textContent.includes("DEV-0001")), "the link to the deviation");
    open.click();
    await until(() => keyNamed(W.record), "the deviation's options");
    if (location.pathname !== "/log/deviations/DEV-0001") throw new Error("At " + location.pathname);
    if (meter()[0] !== W.waits || meter().length !== 5) throw new Error("The steps: " + meter().join(" | "));
    if (!$("#case-evidence").textContent.includes("rec_refusal")) throw new Error("No source record in the evidence");
    const form = $(".inv-form");
    if (!form.hidden) throw new Error("The form is open before it is asked for");
    keyNamed(W.record).click();
    await until(() => !form.hidden, "the form");
    const whys = $("textarea", form);
    const cause = form.querySelector("input[id^='inv-root_cause']");
    const category = form.querySelector("select[id^='inv-root_category']");
    if (whys.value || cause.value || category.value) throw new Error("The form does not start empty");
    type(whys, "The agent tried to release its own held input\nNothing in its rules says it may not");
    type(cause, "AGENTS.md has no rule about quarantine decisions");
    const before = posts().length;
    enter(cause);
    await wait(150);
    if ($("dialog[open]") || posts().length !== before) throw new Error("Enter in the root cause decided something");
    type(category, "instructions");
    [...form.querySelectorAll("button")].find((b) => b.textContent.trim() === W.addFactor).click();
    const row = form.querySelector("li.factor-row");
    type($("select", row), "method");
    type($("input", row), "No rule in AGENTS.md");
    [...form.querySelectorAll("button.key")].find((b) => b.textContent.trim() === W.review).click();
    ({ key } = await sign("", true));
    const pad = $("dialog.sign-pad[open]");
    if ($(".pad-title", pad).textContent !== W.record || !pad.textContent.includes(W.youRecord) || !pad.textContent.includes(W.line)
        || !pad.textContent.includes("AGENTS.md has no rule about quarantine decisions") || !pad.textContent.includes(W.counts))
      throw new Error("The pad says: " + pad.textContent.slice(0, 400));
    if (key.textContent.trim() !== W.final) throw new Error("The pad's key says " + key.textContent);
    key.click();
    await until(() => $(".recorded"), "the investigation record");
    const sent = posts().find((c) => c[1].endsWith("/investigate"));
    const body = sent && sent[2];
    if (!body || body.version !== "rec_1" || body.whys.length !== 2 || body.root_category !== "instructions" || body.factors[0].category !== "method"
        || body.reason !== "" || !body.passphrase) throw new Error("Sent: " + JSON.stringify(body));
    // 3. the next step: close it without a corrective action
    $(".recorded .key.signal").click();
    await until(() => keyNamed(W.closeWithout), "the close option");
    if (meter()[0] !== W.done || meter()[1] !== W.waits) throw new Error("The steps: " + meter().join(" | "));
    keyNamed(W.closeWithout).click();
    ({ key } = await sign("A one-off: the rule exists elsewhere"));
    key.click();
    await until(() => $(".recorded"), "the closure");
    const closed = posts().find((c) => c[1].endsWith("/close"));
    if (!closed || closed[2].no_action !== true || closed[2].version !== "rec_2") throw new Error("Sent: " + JSON.stringify(closed));
    if (meter().filter((x) => x === W.notNeeded).length !== 3) throw new Error("The steps: " + meter().join(" | "));
    const main = document.getElementById("main");
    if (main.scrollWidth > main.clientWidth) throw new Error("horizontal scrolling");
    report("");
  } catch (error) {
    report(String(error) + "\n" + (document.getElementById("main")?.textContent || "").slice(0, 600));
  }
})();
"""
WORDS = {"en": {"accept": "Accept as deviation", "record": "Record the investigation", "waits": "Waits for you", "done": "Done", "addFactor": "Add a factor",
                "review": "Review and record", "youRecord": "You record", "line": "the investigation of DEV-0001", "counts": "2 whys · 1 factor",
                "final": "RECORD THE INVESTIGATION", "closeWithout": "Close without a corrective action", "notNeeded": "not needed"},
         "de": {"accept": "Als Abweichung annehmen", "record": "Untersuchung erfassen", "waits": "Wartet auf dich", "done": "Erledigt",
                "addFactor": "Faktor hinzufügen", "review": "Prüfen und erfassen", "youRecord": "Du erfasst", "line": "die Untersuchung von DEV-0001",
                "counts": "2 Warum · 1 Faktor", "final": "UNTERSUCHUNG ERFASSEN", "closeWithout": "Ohne Korrekturmaßnahme abschließen",
                "notNeeded": "nicht nötig"}}


def run(lang: str) -> str:
    import mimetypes

    import gi
    gi.require_version("Gtk", "3.0")
    gi.require_version("WebKit2", "4.1")
    from gi.repository import Gio, GLib, Gtk, WebKit2

    def asset(request):
        path = request.get_path()
        name = path.removeprefix("/static/") if path.startswith("/static/") else "index.html"
        body = (STATIC / name).read_bytes()
        request.finish(Gio.MemoryInputStream.new_from_bytes(GLib.Bytes.new(body)), len(body), mimetypes.guess_type(name)[0])

    errors = []

    def done(_manager, result):
        errors.append(result.get_js_value().to_string())
        Gtk.main_quit()

    manager = WebKit2.UserContentManager()
    manager.register_script_message_handler("result")
    manager.connect("script-message-received::result", done)
    language = (f"Object.defineProperty(Navigator.prototype, 'language', {{ get: () => {json.dumps('de-DE' if lang == 'de' else 'en-GB')} }});\n"
                "try { localStorage.removeItem('aqt-ui-lang'); } catch (e) {}\n")
    manager.add_script(WebKit2.UserScript.new(language + FAKE, WebKit2.UserContentInjectedFrames.TOP_FRAME,
                                              WebKit2.UserScriptInjectionTime.START, None, None))
    view = WebKit2.WebView.new_with_user_content_manager(manager)
    context = view.get_context()
    context.get_security_manager().register_uri_scheme_as_secure("aqt-test")
    context.get_security_manager().register_uri_scheme_as_cors_enabled("aqt-test")
    context.register_uri_scheme("aqt-test", asset)
    started = []

    def loaded(_view, event):
        if event == WebKit2.LoadEvent.FINISHED and not started:
            started.append(True)
            view.evaluate_javascript(f"const WORDS = {json.dumps(WORDS)};\nconst EXPECTED = {json.dumps(lang)};\n" + CHECK, -1, None, None, None, None)

    view.connect("load-changed", loaded)
    window = Gtk.Window(default_width=420, default_height=680)
    window.add(view)
    window.show_all()
    view.load_uri("aqt-test://localhost/case/capa:candidates")
    GLib.timeout_add_seconds(60, Gtk.main_quit)
    Gtk.main()
    return errors[0] if errors else "The WebKitGTK page did not report a result"


if __name__ == "__main__":
    problem = run(sys.argv[-1])
    if problem:
        sys.exit(problem)
