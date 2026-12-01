"""Exercise the Activity screens in WebKitGTK at 420 × 680.

Pass the fake session data, or use --core with the recorded scenario and the core's stdio protocol on the pipes.
Only the desktop shell and folder picker are stubbed in --core mode.
"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
STATIC = HERE.parent / "src" / "aqt_ui" / "static"

WEBKIT_CHECK = r"""
(async () => {
  const report = (error) => window.webkit.messageHandlers.result.postMessage(error);
  const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
  const until = async (read, what) => {
    for (let i = 0; i < 400; i++) { const value = read(); if (value) return value; await wait(20); }
    throw new Error("Timed out waiting for " + what);
  };
  const $ = (s, root = document) => root.querySelector(s);
  const $$ = (s, root = document) => [...root.querySelectorAll(s)];
  const go = (path) => { history.pushState(null, "", path); dispatchEvent(new PopStateEvent("popstate")); };
  const scenario = ACT.scenario || { observed: "s-lanes-ij90", outside: "s-outside-mn34", tools: 14, outsideTools: 6,
    hooks: 10, grants: 2, denied: "/home/you/.gnupg", allowed: "/home/you/data/invoices" };
  const sessionPath = (id) => "/activity/" + id;
  const noScroll = (where) => {
    const main = document.getElementById("main");
    if (main.scrollWidth > main.clientWidth || document.documentElement.scrollWidth > document.documentElement.clientWidth) throw new Error("horizontal scrolling on " + where);
  };
  try {
    // 1 the lanes: a Bash step heads the program AQT saw; an Edit heads its file; the unmatched step is flagged
    go(sessionPath(scenario.observed));
    await until(() => $$(".act-row.tool").length === scenario.tools, "the tool steps");
    const step = $$(".act-rows:not(.pinned) > .act-row.tool").find((li) => li.textContent.includes("git status --short"));
    if (!step.querySelector(".act-said-card .act-said-who") || step.querySelector(".act-said-card .led")) throw new Error("A step is the agent's account, without a lamp");
    const saw = step.querySelector(".act-saw .act-rows.caused > .act-row.program");
    if (!saw || !saw.textContent.includes("One process: bash → git") || !saw.querySelector(".led")) throw new Error("The step heads what AQT saw: " + (saw && saw.textContent));
    const edit = $$(".act-row.tool").find((li) => li.querySelector(".act-said-tool")?.textContent === "Edit" && li.textContent.includes("app.py"));
    if (!edit.querySelector(".act-saw .act-row.file")) throw new Error("An Edit heads its file row");
    const flagged = $(".act-row.tool.unmatched .act-saw-none.warn");
    if (!flagged || !flagged.textContent.includes("AQT saw no program for this command.")) throw new Error("The unmatched step is flagged");
    const pins = $$(".act-pinned .act-row.file");
    if (pins.length !== (scenario.pins || 2) || !$(".act-pinned .act-diff-text")) throw new Error("The pinned files with their change");
    const unstored = pins.filter((li) => li.querySelector(".act-unstored-text"));
    if (unstored.length !== 1 || unstored[0].querySelector(".act-diff") || !unstored[0].textContent.includes("AQT does not store the content of this file"))
      throw new Error("A pinned file whose content AQT does not keep says so: " + pins.map((li) => li.textContent).join(" | "));
    if (!$$(".act-divider").length || !$(".act-key li.unlinked")) throw new Error("Rows outside the agent's account are labelled");
    const said = getComputedStyle($(".act-said-card"));
    if (said.borderTopStyle !== "dashed") throw new Error("The agent's account is dashed, not " + said.borderTopStyle);
    const hooks = $(".act-row.group.hooks > button.act-line");
    hooks.click();
    await until(() => $$(".act-row.group.hooks.open .act-rows.nested > li").length === scenario.hooks, "the hook runs");
    noScroll("the lanes");
    // 2 a session AQT did not observe: its account only, no stop, the way to observe the next one
    go(sessionPath(scenario.outside));
    await until(() => $(".act-observed.none") && $$(".act-row.tool").length === scenario.outsideTools, "the session that was not observed");
    if (!$(".act-title").textContent.includes("Started outside AQT")) throw new Error("Not observed says where it started");
    if ($(".act-saw") || $(".act-saw-none") || $(".act-filter") || $(".act-box") || $(".act-stop")) throw new Error("Nothing of AQT's own is invented");
    $(".act-none-next .tbtn").click();
    await until(() => document.getElementById("observe-every"), "Settings › Observation");
    // 3 Observe every start
    const toggle = document.getElementById("observe-every");
    if (toggle.checked) throw new Error("Off at first");
    toggle.click();
    await until(() => $("#observation .result.ok"), "the switch turned on");
    if (!ACT.calls.some((c) => c[1] === "/api/settings/observe-every-start" && c[0] === "POST" && c[2].on === true)) throw new Error("The switch posts on");
    noScroll("Settings");
    // 4 Allow folder… from a session header, with the app's folder dialog: a refusal, then a folder allowed
    go(sessionPath(scenario.observed));
    await until(() => $(".act-allow .tbtn"), "Allow a folder… in the header");
    $(".act-allow .tbtn").click();
    await until(() => location.pathname.startsWith("/projects/") && document.activeElement?.dataset.focus === "allow", "the project's folders, focused");
    const box = document.activeElement.closest(".act-folders");
    document.activeElement.click();
    ACT.folder = scenario.denied;
    await until(() => $(".act-allow-flow .key", box), "the folder key");
    $(".act-allow-flow .key", box).click();
    await until(() => $(".act-modes", box), "the read or write choice");
    $("[data-focus=allow-confirm]", box).click();
    await until(() => $(".act-allow-flow .result.refused", box), "the refusal");
    if (!$(".act-allow-flow .result.refused", box).textContent.includes("GnuPG keys")) throw new Error("The refusal says why");
    ACT.folder = scenario.allowed;
    $(".act-allow-flow .key", box).click();
    await until(() => $(".act-chosen", box)?.textContent.includes("invoices"), "the new folder");
    $$(".act-mode input", box).find((x) => x.value === "write").click();
    $("[data-focus=allow-confirm]", box).click();
    await until(() => $$(".act-folder", box).length === scenario.grants + 1, "the folder in the list");
    const added = $$(".act-folder", box)[scenario.grants];
    if (!added.textContent.includes("invoices") || !added.textContent.includes("read and write")) throw new Error("Added as read and write: " + added.textContent);
    added.querySelector(".act-remove").click();
    await until(() => $$(".act-folder", box).length === scenario.grants, "the folder removed");
    noScroll("Projects");
    if (!ACT.invokes.some((c) => c[0] === "pick_folder")) throw new Error("The app's folder dialog was used");
    report("");
  } catch (error) {
    report(String(error) + "\n" + (error.stack || "") + "\n" + ($("main")?.textContent || ""));
  }
})();
"""


DESKTOP_BRIDGE = """
const pending = new Map();
let next = 0;
window.ACT = {
    scenario, calls: [], invokes: [],
    reply(response) {
        pending.get(response.id)(response);
        pending.delete(response.id);
    }
};
window.__TAURI__ = {
    event: { listen: async () => () => {} },
    core: { invoke: async (command, args) => {
        ACT.invokes.push([command, args]);
        if (command === "core_session") return session;
        if (command === "pick_folder") return ACT.folder;
        if (command === "window_state") return { mode: "slim", can_on_top: true, has_tray: true };
        if (command !== "core_request") return {};
        ACT.calls.push([args.method, args.path, args.body]);
        return new Promise((resolve) => {
            const id = String(++next);
            pending.set(id, resolve);
            window.webkit.messageHandlers.core.postMessage(JSON.stringify({ ...args, id }));
        });
    } },
};
"""


def run_webkit(data_file, *, real_core=False):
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

    def done(_manager, result):
        errors.append(result.get_js_value().to_string())
        Gtk.main_quit()

    errors = []
    manager = WebKit2.UserContentManager()
    manager.register_script_message_handler("result")
    manager.connect("script-message-received::result", done)
    data = Path(data_file).read_text(encoding="utf-8")
    if real_core:
        session = json.loads(sys.stdin.readline())["body"]

        def replied(webview, result):
            try:
                webview.evaluate_javascript_finish(result)
            except GLib.Error as error:
                print(error, file=sys.stderr)

        def request(_manager, result):
            print("request", result.get_js_value().to_string(), flush=True)
            response = sys.stdin.readline().strip()
            view.evaluate_javascript(f"window.ACT.reply({response})", -1, None, None, None, replied)

        manager.register_script_message_handler("core")
        manager.connect("script-message-received::core", request)
        bootstrap = f"const scenario = {data};\nconst session = {json.dumps(session)};\n" + DESKTOP_BRIDGE
    else:
        bootstrap = f"window.ACT_DATA = {data};\nwindow.ACT_PRESET = {{}};\n" + (HERE / "activity_fake.js").read_text()
    manager.add_script(WebKit2.UserScript.new(bootstrap, WebKit2.UserContentInjectedFrames.TOP_FRAME, WebKit2.UserScriptInjectionTime.START, None, None))
    view = WebKit2.WebView.new_with_user_content_manager(manager)
    context = view.get_context()
    context.get_security_manager().register_uri_scheme_as_secure("aqt-test")
    context.get_security_manager().register_uri_scheme_as_cors_enabled("aqt-test")
    context.register_uri_scheme("aqt-test", asset)
    started = []

    def loaded(_view, event):
        if event == WebKit2.LoadEvent.FINISHED and not started:
            started.append(True)
            view.evaluate_javascript(WEBKIT_CHECK, -1, None, None, None, None)

    view.connect("load-changed", loaded)
    window = Gtk.Window(default_width=420, default_height=680)
    window.add(view)
    window.show_all()
    initial = f"/activity/{json.loads(data)['observed']}" if real_core else "/"
    view.load_uri("aqt-test://localhost" + initial)
    GLib.timeout_add_seconds(100, Gtk.main_quit)
    Gtk.main()
    return errors[0] if errors else "The WebKitGTK page did not report a result"


if __name__ == "__main__":
    problem = run_webkit(sys.argv[-1], real_core="--core" in sys.argv[1:-1])
    if problem:
        sys.exit(problem)
