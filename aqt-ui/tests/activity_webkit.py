"""The A2 screens of the Activity view in WebKitGTK (the engine of the Linux desktop app), at 420 x 680, with the fake
core of activity_fake.js in place of the desktop app: a step heads what AQT saw, the unmatched step is flagged, two
files are pinned, rows outside the agent's account are labelled, the session that was not observed invents nothing
and leads to Observe every start, and Allow folder… from a session header works with the app's folder dialog (a
refusal, a folder allowed, then removed). Run by test_activity_lanes.py under the system Python (GTK bindings):

    python3 activity_webkit.py <file with activity_fixture.fake_data() as JSON>
"""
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
  const noScroll = (where) => {
    const main = document.getElementById("main");
    if (main.scrollWidth > main.clientWidth || document.documentElement.scrollWidth > document.documentElement.clientWidth) throw new Error("horizontal scrolling on " + where);
  };
  try {
    // 1 the lanes: a Bash step heads the program AQT saw; an Edit heads its file; the unmatched step is flagged
    go("/activity/s-lanes-ij90");
    await until(() => $$(".act-row.tool").length === 14, "the 14 steps");
    const step = $$(".act-rows:not(.pinned) > .act-row.tool").find((li) => li.textContent.includes("git status --short"));
    if (!step.querySelector(".act-said-card .act-said-who") || step.querySelector(".act-said-card .led")) throw new Error("A step is the agent's account, without a lamp");
    const saw = step.querySelector(".act-saw .act-rows.caused > .act-row.program");
    if (!saw || !saw.textContent.includes("One process: bash → git") || !saw.querySelector(".led")) throw new Error("The step heads what AQT saw: " + (saw && saw.textContent));
    const edit = $$(".act-row.tool").find((li) => li.querySelector(".act-said-tool")?.textContent === "Edit" && li.textContent.includes("src/app.py"));
    if (!edit.querySelector(".act-saw .act-row.file")) throw new Error("An Edit heads its file row");
    const flagged = $(".act-row.tool.unmatched .act-saw-none.warn");
    if (!flagged || !flagged.textContent.includes("AQT saw no program for this command.")) throw new Error("The unmatched step is flagged");
    if ($$(".act-pinned .act-row.file").length !== 2 || !$(".act-pinned .act-diff-text")) throw new Error("Two pinned files with their change");
    if (!$$(".act-divider").length || !$(".act-key li.unlinked")) throw new Error("Rows outside the agent's account are labelled");
    const said = getComputedStyle($(".act-said-card"));
    if (said.borderTopStyle !== "dashed") throw new Error("The agent's account is dashed, not " + said.borderTopStyle);
    const hooks = $(".act-row.group.hooks > button.act-line");
    hooks.click();
    await until(() => $$(".act-row.group.hooks.open .act-rows.nested > li").length === 10, "the 10 hook runs");
    noScroll("the lanes");
    // 2 a session AQT did not observe: its account only, no stop, the way to observe the next one
    go("/activity/s-outside-mn34");
    await until(() => $(".act-observed.none") && $$(".act-row.tool").length === 6, "the session that was not observed");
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
    go("/activity/s-lanes-ij90");
    await until(() => $(".act-allow .tbtn"), "Allow a folder… in the header");
    $(".act-allow .tbtn").click();
    await until(() => location.pathname === "/projects" && document.activeElement?.dataset.focus === "allow", "the project's folders, focused");
    const box = document.activeElement.closest(".act-folders");
    document.activeElement.click();
    ACT.folder = "/home/you/.gnupg";
    await until(() => $(".act-allow-flow .key", box), "the folder key");
    $(".act-allow-flow .key", box).click();
    await until(() => $(".act-modes", box), "the read or write choice");
    $("[data-focus=allow-confirm]", box).click();
    await until(() => $(".act-allow-flow .result.refused", box), "the refusal");
    if (!$(".act-allow-flow .result.refused", box).textContent.includes("GnuPG keys")) throw new Error("The refusal says why");
    ACT.folder = "/home/you/data/invoices";
    $(".act-allow-flow .key", box).click();
    await until(() => $(".act-chosen", box)?.textContent.includes("invoices"), "the new folder");
    $$(".act-mode input", box).find((x) => x.value === "write").click();
    $("[data-focus=allow-confirm]", box).click();
    await until(() => $$(".act-folder", box).length === 3, "the folder in the list");
    const added = $$(".act-folder", box)[2];
    if (!added.textContent.includes("invoices") || !added.textContent.includes("read and write")) throw new Error("Added as read and write: " + added.textContent);
    added.querySelector(".act-remove").click();
    await until(() => $$(".act-folder", box).length === 2, "the folder removed");
    noScroll("Projects");
    if (!ACT.invokes.some((c) => c[0] === "pick_folder")) throw new Error("The app's folder dialog was used");
    report("");
  } catch (error) { report(String(error && error.stack || error)); }
})();
"""


def run_webkit(data_file):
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
    fake = f"window.ACT_DATA = {Path(data_file).read_text()};\nwindow.ACT_PRESET = {{}};\n" + (HERE / "activity_fake.js").read_text()
    manager.add_script(WebKit2.UserScript.new(fake, WebKit2.UserContentInjectedFrames.TOP_FRAME, WebKit2.UserScriptInjectionTime.START, None, None))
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
    view.load_uri("aqt-test://localhost/")
    GLib.timeout_add_seconds(100, Gtk.main_quit)
    Gtk.main()
    return errors[0] if errors else "The WebKitGTK page did not report a result"


if __name__ == "__main__":
    problem = run_webkit(sys.argv[1])
    if problem:
        sys.exit(problem)
