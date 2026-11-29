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
window.recorderStarted = false;
window.launcherAttempts = 0;
window.enrolled = false;
window.projectCount = 0;
window.trailProblem = false;
window.__TAURI__ = {
  event: { listen: async () => () => {} },
  core: { invoke: async (command, args) => {
    if (command === "core_session") return { mode: { decisions: true }, installed: {} };
    if (command === "window_state") return { mode: "slim", on_top: false, can_on_top: true, has_tray: false };
    if (command !== "core_request") return {};
    let body;
    if (args.path === "/api/overview") body = {
      setup: { needed: !window.enrolled },
      status: { state: window.trailProblem ? "problems" : window.recorderStarted ? "intact" : "unverified",
                verifying: !window.verificationDone, records: window.recorderStarted ? 3 : 0,
                writer: { running: window.recorderStarted } },
      needs: window.trailProblem ? [{ id: "trail:trail_problems", key: "trail_problems", severity: "high",
                                    lane: "now", title: "Trail problem", args: {} }] : [],
      alcoa: [], tools: [], refusals: [],
      checked_at: new Date().toISOString(), project_count: window.projectCount,
    };
    else if (args.path === "/api/setup") body = {
      needed: !window.enrolled, signer: window.enrolled, signers: [],
      checks: [{ id: "command", result: window.launcherAttempts > 1 ? "ok" : "warn",
                 can_apply: window.launcherAttempts <= 1, data: { in_app: "aqt_command" } }],
    };
    else if (args.path === "/api/projects") body = { projects: [] };
    else if (args.path.startsWith("/api/projects/preview?")) body = {
      items: [{ id: "ui.project", can_apply: true }], root: "/fake/project", git: true, backup_dir: "/fake/backups",
    };
    else if (args.path === "/api/projects/connect") {
      window.projectCount = 1;
      body = { ok: true, root: "/fake/project", done: ["ui.project"] };
    }
    else if (args.path.startsWith("/api/setup/signer-id?")) {
      const q = new URLSearchParams(args.path.split("?")[1]);
      const id = q.get("id") || q.get("name").toLowerCase().replaceAll(" ", "-");
      await new Promise((resolve) => setTimeout(resolve, 80));
      body = { id: id ? "human:" + id : "", valid: !!id };
    }
    else if (args.path === "/api/setup/enrol") {
      window.enrolled = true;
      body = { ok: true };
    }
    else if (args.path === "/api/setup/apply") {
      const failures = [
        { ok: false, reason_code: "recorder_locked", socket: "/tmp/test-trail.sock", error: "/tmp/test-trail.lock" },
        { ok: false, reason_code: "recorder_failed", socket: "/tmp/test-trail.sock" },
      ];
      if (args.body.check === "command") {
        body = ++window.launcherAttempts > 1 ? { ok: true }
          : { ok: false, error: "AQT does not have permission to write its launcher in /fake/bin.",
              error_code: "cli.check.command.write_denied", error_args: { folder: "/fake/bin" } };
      } else if (args.body.check === "writer") {
        body = failures[window.recorderAttempts++] ?? { ok: true, hosted: true };
        window.recorderStarted = body.ok;
      } else body = { ok: true };
    }
    else if (args.path === "/api/trail/verify") {
      window.trailProblem = false;
      body = { ok: true };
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
  const type = async (input, text, delay, native = false) => {
    input.focus();
    for (const letter of text) {
      if (native) check(document.execCommand("insertText", false, letter), "WebKit could not insert text");
      else {
        input.value += letter;
        input.dispatchEvent(new Event("input", { bubbles: true }));
      }
      await wait(delay);
    }
    check(input.value === text && document.activeElement === input, "Typing changed the value or focus");
  };
  try {
    (await until(() => document.querySelector(".step-body .primary"), "setup wizard")).click();
    const name = get("ob-name");
    document.querySelector(".id-line button").click();
    const custom = get("ob-custom");
    await type(custom, "testperson", 0, true);
    await until(() => document.querySelector(".id-big").textContent === "human:testperson", "first custom ID");
    custom.setSelectionRange(4, 4);
    check(document.execCommand("insertText", false, "-"), "WebKit could not edit the middle of the ID");
    const idHint = get("ob-id-msg").firstChild;
    await until(() => document.querySelector(".id-big").textContent === "human:test-person", "edited custom ID");
    check(custom === get("ob-custom") && custom.value === "test-person" && custom.selectionStart === 5
      && document.activeElement === custom, "Checking the ID changed the field or the caret");
    document.querySelector('input[name="ob-role"][value="developer"]').click();
    await type(name, "Test Person", 0, true);
    const next = await until(() => document.querySelector(".step-body .primary:not(:disabled)"), "signer ID");
    check(name === get("ob-name") && name.value === "Test Person" && name.selectionStart === 11
      && document.activeElement === name, "Checking the name changed the field or the caret");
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
    await until(() => keys()[0]?.textContent === "Try again", "launcher retry");
    check(keys().length === 1 && window.recorderAttempts === 0, "The installer needs one retry key");
    check(document.querySelector(".step-body .lede").textContent.includes("permission to write its launcher"),
      "Show the reason the launcher could not be installed");
    keys()[0].click();
    await until(() => keys()[0]?.textContent === "Try again" && !keys()[0].disabled, "recorder retry");
    check(keys().length === 1, "The unreachable recorder needs one fix key");
    check(document.querySelector(".step-body .lede").textContent === "The audit trail is locked and AQT cannot reach its recorder.", "The failure needs one plain sentence");
    const details = document.querySelector(".step-body details");
    check(!details.open && details.textContent.includes("/tmp/test-trail.lock"), "Put the lock path in collapsed details");
    keys()[0].click();
    await until(() => document.querySelector(".step-body .lede").textContent === "AQT could not start the recorder.", "recorder could not start");
    check(keys().length === 1 && keys()[0].textContent === "Try again", "A failed start also needs one fix key");
    keys()[0].click();
    await until(() => get("step-title").textContent === "First project", "the next step after recording starts");
    check(window.launcherAttempts === 2 && !get("recorder-note"), "The recorder notice must stay off the project step");
    document.querySelector(".steps li:nth-child(4) button").click();
    check(!get("recorder-note").hidden && get("recorder-note").classList.contains("muted")
      && get("recorder-note").textContent === "AQT records while it runs and starts with your computer.", "Explain hosted recording on its own step");
    document.querySelector(".steps li:nth-child(5) button").click();
    const folder = await until(() => get("project-path"), "project path field");
    await type(folder, "/fake/project", 0);
    window.dispatchEvent(new PopStateEvent("popstate"));
    check(folder === get("project-path") && folder.value === "/fake/project", "Reloaded a focused form");
    folder.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
    (await until(() => document.querySelector(".preview .btn.primary"), "project preview")).click();
    (await until(() => document.querySelector(".preview .result + .actions .btn.primary"), "project result")).click();
    await until(() => get("step-title").textContent === "All set", "setup completed with an intact trail");
    document.querySelector(".step-body .btn.primary").click();
    await until(() => get("main").textContent.includes("1 project connected"), "project on Overview before visiting Projects");
    window.trailProblem = true;
    history.pushState(null, "", "/case/trail:trail_problems");
    window.dispatchEvent(new PopStateEvent("popstate"));
    await until(() => get("case-sentence")?.textContent === "The audit trail does not verify.", "trail case");
    [...document.querySelectorAll(".decide button")].find((key) => key.textContent === "Verify again").click();
    await until(() => get("case-sentence")?.textContent === "Log intact", "resolved trail case on the same page");
    check(get("case-sentence").closest("article").querySelector(".state.finished") && get("status-pill").textContent === "Quiet",
      "Verification must update the case and the status readout together");
    window.launcherAttempts = 0;
    history.pushState(null, "", "/settings");
    window.dispatchEvent(new PopStateEvent("popstate"));
    (await until(() => get("check-command")?.querySelector("button"), "Settings install key")).click();
    await until(() => get("check-command")?.textContent.includes("permission to write its launcher"), "visible install failure");
    check(get("check-command").querySelectorAll("button").length === 1, "The failed install needs one fix key");
    history.pushState(null, "", "/");
    window.dispatchEvent(new PopStateEvent("popstate"));
    (await until(() => document.querySelector(".hero.health button"), "Overview fix key")).click();
    await until(() => get("status-pill").textContent === "Quiet" && window.launcherAttempts === 2, "launcher installed from Overview");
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
