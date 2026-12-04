"""The guided first run in a real browser engine (WebKitGTK, the engine of the Linux desktop app), with the fake core of
firstrun_fixture.js: the step flow from the cover to the hidden window by clicks only, the exact typed name and
passphrase while the page refreshes, one signal key and no command, path or config name outside Details on every
setup screen, the admin step discloses strace and shows a network failure (the session is "Not observed"), the practice case through a
notification and the sign pad, the tray step applying its pre-set toggles on its last key, and after an interruption
at any step only the resume card on the Overview. The tray legend shows the tray's own icons."""

import json
import mimetypes
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
STATIC = HERE.parent / "src" / "aqt_ui" / "static"
TRAY = HERE.parents[1] / "aqt-desktop" / "icons-src" / "tray"
PRESET = {"at": "cover", "recorderFailures": 1, "git": False, "autoNotify": True, "boxFix": "offline",
          "box": {"available": False, "reason_code": "strace_missing", "fix": "admin_prompt",
                  "files": [{"package": "strace"}, {"path": "/etc/apparmor.d/aqt-bwrap"}]}}

CHECK = r"""
(async () => {
  const report = (error) => window.webkit.messageHandlers.result.postMessage(error);
  const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
  const until = async (read, description, tries = 400) => {
    for (let i = 0; i < tries; i++) {
      const value = read();
      if (value) return value;
      await wait(20);
    }
    throw new Error("Timed out waiting for " + description);
  };
  const get = (id) => document.getElementById(id);
  const check = (condition, description) => { if (!condition) throw new Error(description); };
  const title = () => (get("step-title") || {}).textContent;
  const atTitle = (words) => until(() => title() === words && document.querySelector(".fr-go:not(:disabled), .fr .key.signal"), `the screen "${words}"`);
  const type = async (input, text, delay) => {
    input.focus();
    for (const letter of text) {
      check(document.execCommand("insertText", false, letter), "WebKit could not insert text");
      await wait(delay);
    }
    check(input.value === text && document.activeElement === input, `Typing changed the value or focus: ${JSON.stringify(input.value)}`);
  };
  // the words a person sees outside Details: no command, path or config name; exactly one signal key
  const COMMAND = /(^|\s)(aqt|aqt-[a-z]+|git|systemctl|pip|bwrap|strace|sudo)\s+[a-z-]|~\/|\/home\/|\/usr\/|\/etc\/|\.toml\b|\.json\b|CLAUDE\.md|--[a-z]/;
  const visible = () => {
    const out = [];
    const walk = (node) => {
      if (node.nodeType === 3) { if (node.textContent.trim()) out.push(node.textContent.trim()); return; }
      if (node.nodeType !== 1 || node.hidden || node.classList.contains("fr-details") || node.classList.contains("case-details")) return;
      if (node.tagName === "DETAILS" && !node.open) { out.push(node.querySelector("summary").textContent.trim()); return; }
      for (const child of node.childNodes) walk(child);
    };
    walk(get("main"));
    return out;
  };
  const screens = [];
  // an interruption: back on the Overview only the resume card shows, and Continue returns to the same screen
  const resume = async (n, words) => {
    history.pushState(null, "", "/");
    window.dispatchEvent(new PopStateEvent("popstate"));
    const card = await until(() => document.querySelector(".resume-card") && get("main").textContent.includes(`step ${n} of 5`) && document.querySelector(".resume-card"), `the resume card at step ${n}`);
    const shown = [...get("main").querySelectorAll(".plate, .legend, .hero, .calm, section, .queue")].filter((el) => !card.contains(el) && el !== card);
    check(!shown.length, `At step ${n} the Overview shows more than the resume card`);
    check(get("status-pill").textContent.includes("Setup"), "The header says the setup is open");
    card.querySelector(".key.signal").click();
    await atTitle(words);
  };
  const plain = (name) => {
    const words = visible();
    const found = words.filter((w) => COMMAND.test(w));
    check(!found.length, `${name}: a command or path outside Details: ${JSON.stringify(found)}`);
    const signals = [...get("main").querySelectorAll(".key.signal, .btn.primary")].filter((k) => !k.closest("[hidden], .fr-details"));
    check(signals.length <= 1, `${name}: ${signals.length} signal keys`);
    screens.push(name);
  };
  try {
    // 0 the cover
    await atTitle("AQT shows what your coding agent does on this computer, lets you stop and approve it, and keeps a signed log.");
    plain("cover");
    get("main").querySelector(".fr-go").click();

    // 1 recording: the first start fails with one fix key and the socket under Details; the second runs
    await atTitle("First, AQT starts its recorder.");
    await resume(1, "First, AQT starts its recorder.");
    plain("recorder");
    get("main").querySelector(".fr-go").click();
    await until(() => document.querySelector(".fr-state.failed"), "the failed recorder");
    const keys = [...get("main").querySelectorAll("button.key")];
    check(keys.length === 1 && keys[0].textContent === "Try again", "A failed recorder needs exactly one fix key");
    check(get("fr-details").hidden && get("fr-details").textContent.includes("trail.sock"), "The socket belongs under Details");
    plain("recorder failed");
    keys[0].click();
    await atTitle("Recording runs.");
    check(get("main").textContent.includes("AQT runs the recorder itself"), "Say that AQT hosts the recorder");
    plain("recorder done");
    get("main").querySelector(".fr-go").click();

    // 2 you: the name and the passphrase arrive exactly, also while the page refreshes and routes
    await until(() => get("ob-name"), "the name field");
    await resume(2, "Who signs your decisions?");
    const name = await until(() => get("ob-name"), "the name field");
    plain("who");
    await type(name, "Test Person", 10);
    document.querySelector('input[name="ob-role"][value="developer"]').click();
    await until(() => document.querySelector(".id-big").textContent === "human:test-person", "the signer ID");
    const next = await until(() => document.querySelector('.fr-go[aria-disabled="false"]'), "the enabled key");
    check(name === get("ob-name") && name.value === "Test Person", "Checking the ID rebuilt the name field");
    next.click();
    const pass = await until(() => get("ob-pass"), "the passphrase field");
    plain("passphrase");
    const typed = type(pass, "test-passphrase!", 100);
    await wait(400);
    window.dispatchEvent(new PopStateEvent("popstate"));
    await window.aqtQueue?.();
    await typed;
    check(pass === get("ob-pass") && pass.value === "test-passphrase!", "A refresh rebuilt the passphrase step");
    await type(get("ob-pass2"), "test-passphrase!", 10);
    const create = await until(() => document.querySelector('.fr-go[aria-disabled="false"]'), "the key to create the signing key");
    check(create.textContent === "Create my signing key", "The key says what it does");
    create.click();
    await atTitle("Which folder does your agent work in?");
    await resume(3, "Which folder does your agent work in?");
    check(FR.enrolled && FR.enrolled.passphrase === "test-passphrase!" && FR.enrolled.name === "Test Person"
      && FR.enrolled.role === "developer" && FR.enrolled.signer_id === "human:test-person", "The signing key got exactly what was typed");
    check(!get("ob-pass") && !document.body.innerHTML.includes("test-passphrase!"), "The passphrase stays in no page element");

    // 3 project: connect and review what needs installing; on failure, continue without observation.
    plain("project");
    get("main").querySelector(".fr-choose .key").click();
    await until(() => document.querySelector(".preview .items"), "the preview");
    plain("project preview");
    check((document.querySelector(".fr-scope") || {}).textContent?.includes("Works however you start Claude Code in this folder"), "Connecting says it covers Claude Code however it is started");
    check(!get("main").textContent.includes("git init"), "No git init as a command");
    [...document.querySelectorAll(".fr-git button")].find((b) => b.textContent === "Create a Git repository here").click();
    await until(() => FR.git && document.querySelector("#pi-change\\.settings:not(:disabled)"), "change control after the Git repository");
    document.querySelector(".preview .fr-keys .key.signal").click();
    await atTitle("Allow AQT to set up session observation.");
    plain("admin step");
    check(get("main").textContent.includes("Installs the tracer AQT uses to observe sessions."), "Disclose the tracer");
    check(get("main").textContent.includes("Installs a helper"), "Disclose the AppArmor helper too");
    document.querySelector('[aria-controls="fr-details"]').click();
    check(!get("fr-details").hidden && get("fr-details").textContent.includes("strace"), "Name strace under Details");
    check(!FR.calls.some(([, path]) => path === "/api/setup/box/fix"), "Wait for Allow before installing");
    get("main").querySelector(".fr-go").click();
    await atTitle("AQT records what Claude Code reports.");
    check(visible().includes("Could not resolve the package server."), "Show the installation failure outside Details");
    check(get("main").textContent.includes("Not observed"), "A failed admin step says sessions are not observed");
    plain("not observed");
    [...get("main").querySelectorAll("button")].find((b) => b.textContent.trim() === "Start Claude Code").click();
    await atTitle("Claude Code opens in a terminal.");
    check(FR.sessions[0]?.observed === "none", "The core started an unobserved session");
    get("main").querySelector(".fr-go").click();

    // 4 practice: the window hides, the notification opens the case, the sign pad records it, back to the setup
    await atTitle("Let's do one decision for practice.");
    await resume(4, "Let's do one decision for practice.");
    plain("practice");
    get("main").querySelector(".fr-go").click();
    await until(() => get("case-sentence"), "the practice case from the notification");
    check(FR.invokes.some(([command]) => command === "hide_window"), "The window hides before the notification");
    check(document.querySelector(".practice-note") && document.querySelector(".practice-tag"), "The case says it is practice");
    document.querySelector(".decide .key.wide").click();
    const pad = await until(() => document.querySelector("dialog.sign-pad"), "the sign pad");
    pad.querySelector("textarea").value = "Practice";
    pad.querySelector("input[type=password]").value = "test-passphrase!";
    pad.querySelector(".key.signal").click();
    const back = await until(() => document.querySelector(".recorded .key.signal"), "the recorded decision");
    check(back.textContent === "Continue setup" && FR.practiceSigned, "After the practice decision the setup continues");
    back.click();

    // 5 tray: the five states as the tray draws them; the pre-set toggles are applied on the last key
    await atTitle("AQT now waits in the tray.");
    await resume(5, "AQT now waits in the tray.");
    plain("tray");
    check(document.querySelectorAll(".fr-tray img").length === 5, "Five tray states");
    const covers = document.querySelector(".fr-covers");
    check(covers && covers.querySelectorAll("dt").length === 3 && covers.textContent.includes("Claude Code in demo-shop, however you start it."),
      "The last step says what AQT covers now, at three levels");
    check(covers.textContent.includes("This computer cannot observe yet") && !get("main").textContent.includes("To have a session observed"),
      "Without the box the summary promises no observed session");
    const latches = await until(() => document.querySelectorAll(".fr-switch .latch").length === 2 && document.querySelectorAll(".fr-switch .latch"), "two toggles");
    check([...latches].every((l) => l.getAttribute("aria-checked") === "true") && FR.desktop.autostart === false, "Both toggles pre-set, nothing applied yet");
    latches[1].click();
    await until(() => document.querySelector('.fr-switch [data-key="notifications"][aria-checked="false"]'), "notifications off");
    get("main").querySelector(".fr-go").click();
    await until(() => location.pathname === "/" && FR.done.includes("tray"), "the Overview after the setup");
    check(FR.desktop.autostart === true && FR.desktop.notifications === false, "The toggles were applied on the last key");
    await until(() => FR.hidden, "the hidden window");
    check(!document.querySelector(".resume-card"), "No resume card after the setup");

    report("");
  } catch (error) {
    report(`${error} (screens passed: ${screens.join(", ")}; at ${location.pathname}: ${(get("main") || document.body).textContent.slice(0, 300)})`);
  }
})();
"""


RESUME = r"""
(async () => {
  const report = (error) => window.webkit.messageHandlers.result.postMessage(error);
  const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
  const until = async (read, description) => {
    for (let i = 0; i < 300; i++) { const value = read(); if (value) return value; await wait(20); }
    throw new Error("Timed out waiting for " + description);
  };
  try {
    const main = document.getElementById("main");
    const card = await until(() => document.querySelector(".resume-card"), "the resume card on opening");
    if (location.pathname !== "/") throw new Error("An interrupted setup opens on the Overview, not " + location.pathname);
    if (main.querySelectorAll("button").length !== 1) throw new Error("Only the resume card's key may show");
    if (!card.textContent.includes("step 3 of 5") || !card.textContent.includes("Next: connect your project.")) throw new Error("The card names the step: " + card.textContent);
    card.querySelector(".key.signal").click();
    await until(() => (document.getElementById("step-title") || {}).textContent === "Which folder does your agent work in?", "the project step");
    report("");
  } catch (error) { report(String(error)); }
})();
"""


def run_in_webkit(scenario):
    import pytest

    python = Path("/usr/bin/python3")
    if not all(shutil.which(tool) for tool in ("xvfb-run", "xauth", "dbus-run-session")) or not python.is_file():
        pytest.skip("WebKitGTK test needs system Python, Xvfb and D-Bus")
    probe = subprocess.run([str(python), "-c", "import gi; gi.require_version('WebKit2', '4.1')"], capture_output=True)
    if probe.returncode:
        pytest.skip("WebKitGTK introspection bindings are missing")
    runner = ["xvfb-run", "-a", "-s", "-screen 0 1024x768x24 -nolisten tcp", "dbus-run-session", "--"]
    result = subprocess.run(
        [*runner, str(python), __file__, scenario],
        env=dict(os.environ, GDK_BACKEND="x11", LC_ALL="C", WEBKIT_DISABLE_DMABUF_RENDERER="1", LIBGL_ALWAYS_SOFTWARE="1"),
        capture_output=True, text=True, timeout=90,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_first_run_in_webkit(env):
    run_in_webkit("flow")


def test_an_interrupted_setup_opens_on_the_resume_card(env):
    run_in_webkit("resume")


def test_the_tray_legend_shows_the_trays_own_icons():
    from firstrun_tray import TRAY_LEGEND, page_copy
    for state in TRAY_LEGEND:
        assert (STATIC / f"tray-{state}.svg").read_text() == page_copy((TRAY / f"{state}.svg").read_text(), state), state
        assert "<style" not in (STATIC / f"tray-{state}.svg").read_text()      # the page's CSP allows no inline style
    assert "TRAY_STATES" in (STATIC / "app.js").read_text()


def test_no_passphrase_is_held_across_steps():
    app = (STATIC / "app.js").read_text()
    assert "pendingPass" not in app
    first_run = app[app.index("// ---- First run (/welcome)"):app.index("// ---- Activity: what an agent did")]
    assert "W.pass" not in first_run and "passphrase:" in first_run      # sent once from the field, never kept in W


def test_setup_text_has_no_terminal_hints():
    app = (STATIC / "app.js").read_text()
    for leftover in ("git init", "aqt-trail verify", "The same list as", "Add these lines to", "Use the aqt command in a terminal"):
        assert leftover not in app, leftover


def run_webkit(scenario):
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
    preset = PRESET if scenario == "flow" else {"at": "project"}
    fixture = f"window.FR_PRESET = {json.dumps(preset)};\n" + (HERE / "firstrun_fixture.js").read_text()
    manager.add_script(WebKit2.UserScript.new(
        fixture, WebKit2.UserContentInjectedFrames.TOP_FRAME, WebKit2.UserScriptInjectionTime.START, None, None,
    ))
    view = WebKit2.WebView.new_with_user_content_manager(manager)
    context = view.get_context()
    context.get_security_manager().register_uri_scheme_as_secure("aqt-test")
    context.get_security_manager().register_uri_scheme_as_cors_enabled("aqt-test")
    context.register_uri_scheme("aqt-test", asset)
    started = []

    def loaded(_view, event):
        if event == WebKit2.LoadEvent.FINISHED and not started:
            started.append(True)
            view.evaluate_javascript(CHECK if scenario == "flow" else RESUME, -1, None, None, None, None)

    view.connect("load-changed", loaded)
    window = Gtk.Window(default_width=420, default_height=680)
    window.add(view)
    window.show_all()
    view.load_uri("aqt-test://localhost/")
    GLib.timeout_add_seconds(75, Gtk.main_quit)
    Gtk.main()
    return errors[0] if errors else "The WebKitGTK page did not report a result"


if __name__ == "__main__":
    problem = run_webkit(sys.argv[1] if len(sys.argv) > 1 else "flow")
    if problem:
        sys.exit(problem)
