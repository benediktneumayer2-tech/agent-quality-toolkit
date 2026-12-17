"""A person approves a qualification run in WebKitGTK at 420 × 680, in English or German (argument en or de): the case
of a detector whose run waits, AQT's records of the run and the protocol's limits beside the measured numbers, the
report only under "Read the report" with its hidden characters shown, nothing decided by Enter, the pad that says
"You approve: the qualification of … Valid until …" with an empty reason, then the record and the case settled. A
small fake core in the page stands in for the desktop app; no network, no real state. Runs under the system Python.
"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
STATIC = HERE.parent / "src" / "aqt_ui" / "static"

FAKE = r"""
(function () {
  const now = () => new Date().toISOString();
  const Q = window.QUAL = { calls: [], decided: false };
  const signers = [{ id: "human:demo", name: "Demo Example", role: "quality-manager" }];
  const run = { subject_id: "web guard", kind: "detector", run_id: "20261130T090000Z-abc123", folder: "/home/you/.local/state/aqt/validate/runs/20261130T090000Z-abc123",
    run_record: "rec_run", run_time: "2026-11-30T09:00:00Z", started_by: { kind: "agent", id: "agent:claude-code:s-7" }, report_record: "rec_report",
    report_time: "2026-11-30T09:00:00Z", report_sha256: "sha256:" + "1".repeat(64), protocol: { id: "web-guard-2026-11", sha256: "sha256:" + "2".repeat(64) },
    locked: { id: "web-guard-2026-11", sha256: "sha256:" + "2".repeat(64) }, conclusion: "meets",
    criteria: [{ id: "C1", metric: "tpr", band: "warn", op: ">=", bound: "lower", target_ppm: 500000, status: "pass",
      observed: { k: 45, n: 50, rate_ppm: 900000, lower1_ppm: 812000, upper1_ppm: 960000 } }],
    thresholds_sha256: "sha256:" + "3".repeat(64), validity_days: 90, triggers: ["expired"], problem: null, can_reject: true, can_approve: true,
    report: "# Validation report\n\nConclusion: meets‮\n", report_cut: false, valid_until: "2027-02-28T09:00:00Z" };
  const row = () => ({ subject_id: "web guard", kind: "detector", state: Q.decided ? "valid" : "expired", decision: "approve", conclusion: "meets",
    valid_until: Q.decided ? "2027-02-28T09:00:00Z" : "2026-11-01T09:00:00Z", days_left: Q.decided ? 89 : -29, approver: "human:demo",
    approver_name: "Demo Example", record: Q.decided ? "rec_q2" : "rec_q1", time: now(), triggers: [], waiting: Q.decided ? null : run.run_id,
    same_thresholds: true, prompt: "Please run the validation again.", prompt_code: null });
  const need = { id: "qualification:web guard", key: "qualification_expired", lane: "later", state: "expired", severity: "medium", view: "qualifications",
    since: now(), title: "Qualification of web guard expired", detail: "", args: { subject: "web guard", kind: "detector", until: "2026-11-01" } };
  const session = { mode: { decisions: true }, version: "0.5.0", installed: { aqt_signoff: true, aqt_validate: true }, install: {}, projects: [],
    features: { quality_module: true } };      // qualification belongs to the quality process, off by default
  const ok = (body) => ({ status: 200, content_type: "application/json", body });
  function answer(method, url, body) {
    const path = url.split("?")[0];
    Q.calls.push([method, path, body || null]);
    if (path === "/api/session") return ok(session);
    if (path === "/api/overview") return ok({ status: { state: "intact", writer: { running: true, spooled: 0 }, check: { checked_at: now() }, records: 40 },
      setup: { needed: false }, needs: Q.decided ? [] : [need], alcoa: [], tools: [], refusals: [], checked_at: now(), project_count: 1 });
    if (path === "/api/sessions") return ok({ sessions: [] });
    if (path === "/api/setup/state") return ok({ step: "done", done: [], resume: false });
    if (path === "/api/setup") return ok({ checks: [], service: true, command: {} });
    if (path === "/api/qualifications") return ok({ installed: true, qualifications: [row()], waiting: Q.decided ? [] : [run], signers,
      thresholds: { version: "t1", calibrated: true, sha256: "sha256:" + "3".repeat(64) } });
    if (method === "POST" && path === "/api/qualifications/decide") {
      if (body.run !== run.run_id || body.report_sha256 !== run.report_sha256) return { status: 409, content_type: "application/json", body: { ok: false, message: "changed" } };
      Q.decided = true;
      return ok({ ok: true, record_id: "rec_q2", record_type: "validate.qualification", time: now(), decision: body.decision, valid_until: "2027-02-28T09:00:00Z",
        subject_id: "web guard", message: "qualification of web guard approved", message_code: "ui.validate.approved", message_args: { subject: "web guard" } });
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
  const posts = () => QUAL.calls.filter((c) => c[0] === "POST");
  const W = WORDS[EXPECTED];
  const keyNamed = (words) => [...document.querySelectorAll(".decide .key.wide")].find((k) => k.textContent.trim() === words);
  const enter = (el) => el.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true, cancelable: true }));
  const type = (el, value) => { el.value = value; el.dispatchEvent(new Event("input", { bubbles: true })); };
  try {
    await until(() => keyNamed(W.approve) && keyNamed(W.reject), "the options");
    if (document.documentElement.lang !== EXPECTED) throw new Error("The page language is " + document.documentElement.lang);
    if (document.activeElement && document.activeElement.closest(".decide")) throw new Error("A deciding key has the focus");
    enter(document.activeElement);
    await wait(150);
    if ($("dialog[open]") || posts().length) throw new Error("Enter decided something");
    const evidence = $("#case-evidence");
    if (!evidence.textContent.includes("agent:claude-code:s-7") || !evidence.textContent.includes("≥ 50 %")) throw new Error("The run's records: " + evidence.textContent.slice(0, 400));
    const read = $("details.read-report", evidence);
    if (!read || read.open) throw new Error("The report is not behind Read the report");
    read.open = true;
    await wait(50);
    if (!$("pre.report", read).textContent.includes("<U+202E>")) throw new Error("The report's hidden character is not shown");
    keyNamed(W.approve).click();
    const pad = await until(() => $("dialog.sign-pad[open]"), "the pad");
    if (!pad.textContent.includes(W.youApprove) || !pad.textContent.includes(W.line)) throw new Error("The pad says: " + pad.textContent.slice(0, 300));
    const reason = $("textarea", pad);
    if (reason.value !== "" || !reason.required) throw new Error("The reason field starts with: " + reason.value);
    type(reason, "Criteria met; report read");
    type($("input[type=password]", pad), "a passphrase 16c");
    const key = $(".pad-actions .key.signal", pad);
    if (key.textContent.trim() !== W.final) throw new Error("The pad's key says " + key.textContent);
    enter(key);
    await wait(150);
    if (posts().length) throw new Error("Enter on the pad's key recorded");
    key.click();
    await until(() => $(".recorded"), "the record");
    const sent = posts()[0][2];
    if (sent.run !== "20261130T090000Z-abc123" || sent.decision !== "approve" || sent.report_sha256 !== "sha256:" + "1".repeat(64) || sent.reason !== "Criteria met; report read")
      throw new Error("Sent: " + JSON.stringify(sent));
    await until(() => $("#case-sentence") && $("#case-sentence").textContent.includes("2027-02-28"), "the settled case");
    const main = document.getElementById("main");
    if (main.scrollWidth > main.clientWidth) throw new Error("horizontal scrolling");
    report("");
  } catch (error) {
    report(String(error) + "\n" + (document.getElementById("main")?.textContent || "").slice(0, 600));
  }
})();
"""
WORDS = {"en": {"approve": "Approve this run", "reject": "Reject this run", "youApprove": "You approve",
                "line": "the qualification of web guard from the run of", "final": "APPROVE QUALIFICATION"},
         "de": {"approve": "Diesen Lauf genehmigen", "reject": "Diesen Lauf ablehnen", "youApprove": "Du genehmigst",
                "line": "die Qualifizierung von web guard aus dem Lauf vom", "final": "QUALIFIZIERUNG GENEHMIGEN"}}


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
    view.load_uri("aqt-test://localhost/case/qualification:web%20guard")
    GLib.timeout_add_seconds(60, Gtk.main_quit)
    Gtk.main()
    return errors[0] if errors else "The WebKitGTK page did not report a result"


if __name__ == "__main__":
    problem = run(sys.argv[-1])
    if problem:
        sys.exit(problem)
