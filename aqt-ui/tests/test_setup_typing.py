"""Exercise verification completion and the wizard's live hints in WebKitGTK."""

import mimetypes
import os
import shutil
import subprocess
import sys
from pathlib import Path

STATIC = Path(__file__).resolve().parents[1] / "src" / "aqt_ui" / "static"

CORE = r"""
window.verificationDone = false;
window.recorderAttempts = 0;
window.__TAURI__ = {
  event: { listen: async () => () => {} },
  core: { invoke: async (command, args) => {
    if (command === "core_session") return { mode: { decisions: true }, installed: {} };
    if (command === "window_state") return { mode: "slim", on_top: false, can_on_top: true, has_tray: false };
    if (command !== "core_request") return {};
    let body;
    if (args.path === "/api/overview") body = {
      setup: { needed: true }, status: { state: "unverified", verifying: !window.verificationDone, writer: {} },
      needs: [], checked_at: new Date().toISOString(),
    };
    else if (args.path === "/api/setup") body = { needed: true, signer: false, checks: [] };
    else if (args.path === "/api/projects") body = { projects: [] };
    else if (args.path.startsWith("/api/setup/signer-id?")) body = { id: "human:test-person", valid: true };
    else if (args.path === "/api/setup/enrol") body = { ok: true };
    else if (args.path === "/api/setup/apply") {
      const failures = [
        { ok: false, reason_code: "recorder_locked", socket: "/tmp/test-trail.sock", error: "/tmp/test-trail.lock" },
        { ok: false, reason_code: "recorder_failed", socket: "/tmp/test-trail.sock" },
      ];
      body = args.body.check === "writer" ? failures[window.recorderAttempts++] ?? { ok: true, hosted: true } : { ok: true };
    }
    else throw new Error("Unexpected request " + args.path);
    return { status: 200, body };
  } }
};
"""

CHECK = r"""
(async () => {
  const report = (error) => window.webkit.messageHandlers.result.postMessage(error);
  const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
  const until = async (read, description) => {
    for (let i = 0; i < 250; i++) {
      const value = read();
      if (value) return value;
      await wait(20);
    }
    throw new Error("Timed out waiting for " + description);
  };
  const get = (id) => document.getElementById(id);
  const check = (condition, description) => { if (!condition) throw new Error(description); };
  const type = async (input, text, delay) => {
    input.focus();
    for (const letter of text) {
      input.value += letter;
      input.dispatchEvent(new Event("input", { bubbles: true }));
      await wait(delay);
    }
    check(input.value === text && document.activeElement === input, "Typing changed the value or focus");
  };
  try {
    (await until(() => document.querySelector(".step-body .primary"), "setup wizard")).click();
    const name = await until(() => get("ob-name"), "name field");
    const idHint = get("ob-id-msg").firstChild;
    document.querySelector('input[name="ob-role"][value="developer"]').click();
    await type(name, "Test Person", 10);
    const next = await until(() => document.querySelector(".step-body .primary:not(:disabled)"), "signer ID");
    check(get("ob-id-msg").firstChild === idHint && idHint.textContent.includes("This ID can be used."), "Replaced the ID hint");
    next.click();
    const pass = await until(() => get("ob-pass"), "passphrase field");
    const hint = get("ob-pass-hint");
    const text = hint.firstChild.lastChild;
    let childrenChanged = false;
    const mutations = new MutationObserver(() => { childrenChanged = true; });
    mutations.observe(hint, { childList: true, subtree: true });
    const typed = type(pass, "test-passphrase!", 100);
    window.verificationDone = true;
    await until(() => get("live").textContent.includes("Verification finished"), "verification completion");
    await typed;
    check(pass === get("ob-pass"), "Verification rebuilt the passphrase step");
    await until(() => text.data.includes("Now type it again."), "passphrase hint");
    check(text === hint.firstChild.lastChild && !childrenChanged, "Rebuilt the passphrase hint");
    pass.blur();
    window.dispatchEvent(new PopStateEvent("popstate"));
    check(pass === get("ob-pass") && pass.value === "test-passphrase!", "Reloaded a wizard step with no focused input");
    await type(get("ob-pass2"), "test-passphrase!", 0);
    const keys = () => [...document.querySelectorAll(".step-body button")];
    document.querySelector(".step-body .primary").click();
    check(keys().length === 1 && keys()[0].textContent === "Continue", "The recorder needs one Continue key");
    keys()[0].click();
    await until(() => keys()[0]?.textContent === "Try again", "recorder retry");
    check(keys().length === 1, "The unreachable recorder needs one fix key");
    check(document.querySelector(".step-body .lede").textContent === "The audit trail is locked and AQT cannot reach its recorder.", "The failure needs one plain sentence");
    const details = document.querySelector(".step-body details");
    check(!details.open && details.textContent.includes("/tmp/test-trail.lock"), "Put the lock path in collapsed details");
    keys()[0].click();
    await until(() => document.querySelector(".step-body .lede").textContent === "AQT could not start the recorder.", "recorder could not start");
    check(keys().length === 1 && keys()[0].textContent === "Try again", "A failed start also needs one fix key");
    keys()[0].click();
    await until(() => get("step-title").textContent === "First project", "the next step after recording starts");
    check(document.querySelector(".step-body .note-box").textContent === "AQT records while it runs and starts with your computer.", "Explain hosted recording");
    history.pushState(null, "", "/projects");
    window.dispatchEvent(new PopStateEvent("popstate"));
    (await until(() => document.querySelector(".projects .primary"), "projects page")).click();
    const folder = await until(() => get("project-path"), "project path field");
    await type(folder, "sample/workspace", 10);
    window.dispatchEvent(new PopStateEvent("popstate"));
    check(folder === get("project-path") && folder.value === "sample/workspace", "Reloaded a focused form");
    report("");
  } catch (error) {
    report(String(error));
  }
})();
"""


def test_verification_preserves_wizard_fields(env):
    import pytest

    python = Path("/usr/bin/python3")
    if not all(shutil.which(tool) for tool in ("xvfb-run", "xauth", "dbus-run-session")) or not python.is_file():
        pytest.skip("WebKitGTK test needs system Python, Xvfb and D-Bus")
    probe = subprocess.run([str(python), "-c", "import gi; gi.require_version('WebKit2', '4.1')"], capture_output=True)
    if probe.returncode:
        pytest.skip("WebKitGTK introspection bindings are missing")
    runner = ["xvfb-run", "-a", "-s", "-screen 0 1024x768x24 -nolisten tcp", "dbus-run-session", "--"]
    result = subprocess.run(
        [*runner, str(python), __file__],
        env=dict(os.environ, GDK_BACKEND="x11", LC_ALL="C", WEBKIT_DISABLE_DMABUF_RENDERER="1", LIBGL_ALWAYS_SOFTWARE="1"),
        capture_output=True, text=True, timeout=20,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def run_webkit():
    import gi

    gi.require_version("Gtk", "3.0")
    gi.require_version("WebKit2", "4.1")
    from gi.repository import Gio, GLib, Gtk, WebKit2

    def asset(request):
        path = request.get_path()
        name = path.removeprefix("/static/") if path.startswith("/static/") else "index.html"
        data = (STATIC / name).read_bytes()
        request.finish(Gio.MemoryInputStream.new_from_bytes(GLib.Bytes.new(data)), len(data), mimetypes.guess_type(name)[0])

    def done(_manager, result):
        errors.append(result.get_js_value().to_string())
        Gtk.main_quit()

    errors = []
    manager = WebKit2.UserContentManager()
    manager.register_script_message_handler("result")
    manager.connect("script-message-received::result", done)
    manager.add_script(WebKit2.UserScript.new(
        CORE, WebKit2.UserContentInjectedFrames.TOP_FRAME, WebKit2.UserScriptInjectionTime.START, None, None,
    ))
    view = WebKit2.WebView.new_with_user_content_manager(manager)
    context = view.get_context()
    context.get_security_manager().register_uri_scheme_as_secure("aqt-test")
    context.get_security_manager().register_uri_scheme_as_cors_enabled("aqt-test")
    context.register_uri_scheme("aqt-test", asset)
    view.connect("load-changed", lambda _, event: event == WebKit2.LoadEvent.FINISHED
                 and view.evaluate_javascript(CHECK, -1, None, None, None, None))
    window = Gtk.Window(default_width=420, default_height=680)
    window.add(view)
    window.show_all()
    view.load_uri("aqt-test://localhost/")
    GLib.timeout_add_seconds(12, Gtk.main_quit)
    Gtk.main()
    return errors[0] if errors else "The WebKitGTK page did not report a result"


if __name__ == "__main__":
    problem = run_webkit()
    if problem:
        sys.exit(problem)
