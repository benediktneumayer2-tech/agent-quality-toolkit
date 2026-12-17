"""A person confirms a manual check in WebKitGTK at 420 × 680, in English or German (argument en or de): the gate case
with MANUAL_VERIFY_REQUIRED, one item, the agent's text shown as data, nothing decided by Enter, the pad that says
"You confirm" (the record carries no signature), the reason field empty at first, then the record and the gate again.
A small fake core in the page stands in for the desktop app; no network, no real state. Runs under the system Python.
"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
STATIC = HERE.parent / "src" / "aqt_ui" / "static"

FAKE = r"""
(function () {
  const now = () => new Date().toISOString();
  const A = window.ATTEST = { calls: [], confirmed: false };
  const plan = () => ({
    plan_id: "s01", path: "plans/s01.md", basis: "sha256:" + "2".repeat(64), evaluated_at: now(), error: null,
    decision: A.confirmed ? "GO" : "MANUAL_VERIFY_REQUIRED",
    reasons: A.confirmed ? [] : [{ code: "manual_item_agent_attested", item: "V02", text: "A manual check was confirmed by an agent" }],
    receipts: [{ item: "V01", text: "Unit check passes", state: "ok", manual: false, commands: [] },
      { item: "V02", text: "The login page looks right on a phone", state: "ok", manual: true, attested_by: A.confirmed ? "human" : "agent",
        attest_reason: "Looked at it, fine‮", commands: [] }],
    approval: { state: "signed", record: "rec_plan", sha256: "sha256:" + "3".repeat(64) }, review_records: [], waivers: [],
    finish: "rec_finish", release: { state: "unreleased" }, open_tasks: [] });
  const gate = { id: "gate:0:s01", key: "gate", lane: "now", state: "manual", severity: "high", view: "changes", since: now(),
    title: "Gate MANUAL_VERIFY_REQUIRED for s01", detail: "", args: { plan: "s01", decision: "MANUAL_VERIFY_REQUIRED" } };
  const session = { mode: { decisions: true }, version: "0.5.0", installed: { aqt_signoff: true, aqt_change: true }, install: {}, projects: ["/home/you/shop"] };
  const ok = (body) => ({ status: 200, content_type: "application/json", body });
  function answer(method, url, body) {
    const path = url.split("?")[0];
    A.calls.push([method, path, body || null]);
    if (path === "/api/session") return ok(session);
    if (path === "/api/overview") return ok({ status: { state: "intact", writer: { running: true, spooled: 0 }, check: { checked_at: now() }, records: 40 },
      setup: { needed: false }, needs: A.confirmed ? [] : [gate], alcoa: [], tools: [], refusals: [], checked_at: now(), project_count: 1 });
    if (path === "/api/sessions") return ok({ sessions: [] });
    if (path === "/api/setup/state") return ok({ step: "done", done: [], resume: false });
    if (path === "/api/setup") return ok({ checks: [], service: true, command: {} });
    if (path === "/api/change/0/s01") return ok({ project: 0, root: "/home/you/shop", plan: plan(), installed: { "aqt-signoff": true },
      signers: [{ id: "human:demo", name: "Demo Example", role: "quality-manager" }], steps: [] });
    if (method === "POST" && path === "/api/change/0/s01/attest") {
      A.confirmed = true;
      return ok({ ok: true, record_id: "rec_attest", record_type: "change.receipt", time: now(), item: "V02",
        message: "check V02 confirmed", message_code: "ui.changes.attested", message_args: { item: "V02" } });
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
  const posts = () => ATTEST.calls.filter((c) => c[0] === "POST");
  try {
    const keys = await until(() => document.querySelectorAll(".decide .key.wide").length >= 2 && [...document.querySelectorAll(".decide .key.wide")], "the options");
    const words = WORDS[EXPECTED];
    if (document.documentElement.lang !== EXPECTED) throw new Error("The page language is " + document.documentElement.lang);
    if (keys[0].textContent.trim() !== words.confirm || keys[1].textContent.trim() !== words.ask) throw new Error("The options: " + keys.map((k) => JSON.stringify(k.textContent)).join(" | ") + " expected " + JSON.stringify([words.confirm, words.ask]));
    if (document.activeElement && document.activeElement.closest(".decide")) throw new Error("A deciding key has the focus");
    const evidence = $("#case-evidence").textContent;
    if (!evidence.includes("<U+202E>") || !evidence.includes("The login page looks right on a phone")) throw new Error("The agent's text is not shown as data: " + evidence);
    document.activeElement.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
    await wait(150);
    if ($("dialog[open]") || posts().length) throw new Error("Enter decided something");
    keys[0].click();
    const pad = await until(() => $("dialog.sign-pad[open]"), "the pad");
    if (!pad.textContent.includes(words.youConfirm) || pad.textContent.includes(words.youSign)) throw new Error("The pad says: " + pad.textContent.slice(0, 200));
    const reason = $("textarea", pad);
    if (reason.value !== "") throw new Error("The reason field starts with: " + reason.value);
    reason.value = "Checked on my phone";
    reason.dispatchEvent(new Event("input", { bubbles: true }));
    const pass = $("input[type=password]", pad);
    pass.value = "a passphrase 16c";
    pass.dispatchEvent(new Event("input", { bubbles: true }));
    const confirm = $(".pad-actions .key.signal", pad);
    confirm.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true, cancelable: true }));
    await wait(150);
    if (posts().length) throw new Error("Enter on the key confirmed");
    confirm.click();
    await until(() => $(".recorded"), "the record");
    const sent = posts()[0];
    if (!sent || sent[2].item !== "V02" || sent[2].basis !== "sha256:" + "2".repeat(64) || sent[2].reason !== "Checked on my phone" || !sent[2].passphrase)
      throw new Error("Sent: " + JSON.stringify(sent));
    await until(() => $("#case-evidence") && $("#case-evidence").textContent.includes("GO"), "the gate again");
    if (!$(".recorded .key.signal")) throw new Error("No signal key after the record");
    const main = document.getElementById("main");
    if (main.scrollWidth > main.clientWidth) throw new Error("horizontal scrolling");
    report("");
  } catch (error) {
    report(String(error) + "\n" + (document.getElementById("main")?.textContent || "").slice(0, 600));
  }
})();
"""
WORDS = {"en": {"confirm": "I checked it: confirm", "ask": "It does not hold: ask for changes", "youConfirm": "You confirm", "youSign": "You sign"},
         "de": {"confirm": "Ich habe es geprüft: bestätigen", "ask": "Es stimmt nicht: Änderungen erbitten", "youConfirm": "Du bestätigst",
                "youSign": "Du unterschreibst"}}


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
    view.load_uri("aqt-test://localhost/case/gate:0:s01")
    GLib.timeout_add_seconds(60, Gtk.main_quit)
    Gtk.main()
    return errors[0] if errors else "The WebKitGTK page did not report a result"


if __name__ == "__main__":
    problem = run(sys.argv[-1])
    if problem:
        sys.exit(problem)
