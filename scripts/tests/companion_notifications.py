#!/usr/bin/env python3
"""Exercise the Linux desktop against a real core and private tray/notification services.

Run with system Python (python3-dbus and PyGObject/GTK 3), Xvfb, xauth, xprop, xwininfo and bubblewrap:
  /usr/bin/python3 scripts/tests/companion_notifications.py --app DEBUG_BINARY --python AQT_VENV/bin/python

AQT_VENV needs the toolkit packages as in aqt-cli's test environment. The script uses this checkout's
sources. It prints the isolated run directory with notifications.jsonl, tray.jsonl and desktop logs.
"""

import argparse
import ctypes
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
from contextlib import ExitStack

from companion_cases import HOLD, WARN

HERE = Path(__file__).resolve()
ROOT = HERE.parents[2]
SECRET = "SYNTHETIC-HELD-EXCERPT"
SESSION = "s-20260101-000000-0123456789ab"
WATCHER = "org.kde.StatusNotifierWatcher"
ITEM = "org.kde.StatusNotifierItem"
NOTIFICATIONS = "org.freedesktop.Notifications"


def fixture(action, args):
    """Operations that need a test signer's passphrase or the Activity launcher's journal lock."""
    from aqt_signoff import Signoff, StaticPassphrase, load_settings
    from aqt_trail.config import load_config as trail_config
    from aqt_trail.state import init_state

    signer_id, passphrase = "human:companion-fixture", "Companion example passphrase"
    signoff = lambda: Signoff(load_settings(), authenticator=StaticPassphrase(passphrase),
                              environ={}, chain=[], require_tty=False)
    if action == "init":
        init_state(trail_config(), log_id="trail_companion_test")
    elif action == "signer":
        from aqt_quarantine.config import load_config
        from aqt_quarantine.decisions import create_identity
        create_identity(load_config(), signer_id=signer_id, name="Companion Fixture", role="quality-manager",
                        passphrase=lambda _: passphrase)
        signoff().rekey(signer_id)
    elif action in ("hold", "warn"):
        from aqt_quarantine.config import load_config
        from aqt_quarantine.engine import Engine, Source
        from aqt_quarantine.store import Store
        config = load_config()
        engine = Engine(config, Store(config.state_dir, sink=config.sink))
        for name in args:
            source = Source("WebFetch", f"https://{name}.example.invalid/path/{SECRET}", "claude-code")
            case = engine.scan(f"{HOLD if action == 'hold' else WARN}\n{SECRET}-{name}", source)
            assert case.band == action, case.band
            print(case.case_id)
    elif action == "unknown":
        action_id, action_hash = args
        actions = signoff().actions
        actions.approve(action_id, action_hash, "Fixture approval", signer_id=signer_id)
        claim = actions.claim(action_id, action_hash)
        claim.unknown()
    elif action == "observed":
        from aqt_ui.activity import COVERAGE, SessionLog, folder, stamp
        directory = folder() / SESSION
        directory.mkdir(mode=0o700, parents=True)
        with (log := SessionLog(directory)).claim() as claimed:
            assert claimed
            project = Path.home() / "fixture-project"
            project.mkdir()
            log.start({"id": SESSION, "project": str(project), "harness": "claude", "state": "running",
                       "started": stamp(), "ended": None, "end_reason": None,
                       "coverage": dict.fromkeys(COVERAGE, "all"), "observed": "full",
                       "counts": dict.fromkeys(COVERAGE, 0)})
            print("ready", flush=True)
            sys.stdin.read()


def isolated(run, base=None):
    env = dict(os.environ if base is None else base)
    paths = {"HOME": "h", "XDG_CONFIG_HOME": "c", "XDG_STATE_HOME": "s", "XDG_DATA_HOME": "d",
             "XDG_CACHE_HOME": "k", "XDG_RUNTIME_DIR": "r"}
    for name, folder in paths.items():
        path = run / folder
        path.mkdir(mode=0o700, parents=True)
        env[name] = str(path)
    env["DBUS_SYSTEM_BUS_ADDRESS"] = f"unix:path={run}/no-system-bus"
    return env


def private_session(args):
    work = Path(tempfile.mkdtemp(prefix="companion-", dir=args.tmpdir)).resolve()
    print(f"Evidence in {work}", flush=True)
    bus = work / "bus.conf"
    bus.write_text(f"""<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-Bus Bus Configuration 1.0//EN"
        "http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd">
        <busconfig><type>session</type><listen>unix:tmpdir={work}</listen><auth>EXTERNAL</auth>
        <policy context="default"><allow send_destination="*"/><allow receive_sender="*"/><allow own="*"/></policy></busconfig>
        """)
    shims = work / "bin"
    shims.mkdir()
    systemctl = shims / "systemctl"
    systemctl.write_text("#!/bin/sh\nexit 1\n")
    systemctl.chmod(0o755)
    env = {
        "PATH": f"{shims}:{os.defpath}", "LANG": "C.UTF-8", "GDK_BACKEND": "x11",
        "TMPDIR": str(work), "NO_AT_BRIDGE": "1", "PYTHONDONTWRITEBYTECODE": "1",
        "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
        "HTTPS_PROXY": "http://127.0.0.1:1", "HTTP_PROXY": "http://127.0.0.1:1",
    }
    return subprocess.call(["dbus-run-session", f"--config-file={bus}", "--",
                            "xvfb-run", "-a", "-n", "180", "-s", "-screen 0 1280x800x24 -nolisten tcp",
                            sys.executable, str(HERE), "--app", str(args.app.resolve()),
                            "--python", str(args.python.absolute()), "--inside", str(work)],
                           cwd=work, env=isolated(work / "session", env))


def append(path, value):
    with path.open("a") as log:
        print(json.dumps(value, ensure_ascii=False), file=log)


def stop(proc):
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


def run_tests(app, python, work):
    import dbus
    import dbus.service
    from dbus.mainloop.glib import DBusGMainLoop
    import gi

    gi.require_version("Gtk", "3.0")
    gi.require_version("GdkX11", "3.0")
    gi.require_version("GdkPixbuf", "2.0")
    from gi.repository import GdkPixbuf, GdkX11, GLib, Gtk

    assert int(os.environ["DISPLAY"].split(":")[1].split(".")[0]) >= 180
    assert Path(os.environ["DBUS_SESSION_BUS_ADDRESS"].split("unix:path=", 1)[1].split(",")[0]).parent == work
    DBusGMainLoop(set_as_default=True)
    bus = dbus.SessionBus()
    props = "org.freedesktop.DBus.Properties"
    menu_interface = "com.canonical.dbusmenu"
    records = []

    class Notifications(dbus.service.Object):
        @dbus.service.method(NOTIFICATIONS, out_signature="as")
        def GetCapabilities(self):
            return ["actions", "body"]

        @dbus.service.method(NOTIFICATIONS, out_signature="ssss")
        def GetServerInformation(self):
            return "Companion test", "AQT", "1", "1.2"

        @dbus.service.method(NOTIFICATIONS, in_signature="susssasa{sv}i", out_signature="u")
        def Notify(self, app_name, replaced, icon, title, body, actions, hints, timeout):
            row = {"id": len(records) + 1, "at": time.monotonic(), "app": app_name, "replaces": replaced,
                   "icon": icon, "title": title, "body": body, "actions": list(actions),
                   "hints": dict(hints), "timeout": timeout}
            append(work / "notifications.jsonl", row)
            records.append(row)
            return row["id"]

        @dbus.service.signal(NOTIFICATIONS, signature="us")
        def ActionInvoked(self, notification_id, action):
            pass

        @dbus.service.signal(NOTIFICATIONS, signature="uu")
        def NotificationClosed(self, notification_id, reason):
            pass

    class Watcher(dbus.service.Object):
        item = None

        @dbus.service.method(WATCHER, in_signature="s", sender_keyword="sender")
        def RegisterStatusNotifierItem(self, item, sender):
            self.item = (sender, item) if item.startswith("/") else (item, "/StatusNotifierItem")

        @dbus.service.method(props, in_signature="ss", out_signature="v")
        def Get(self, interface, name):
            return self.GetAll(interface)[name]

        @dbus.service.method(props, in_signature="s", out_signature="a{sv}")
        def GetAll(self, interface):
            assert interface == WATCHER
            return {"IsStatusNotifierHostRegistered": dbus.Boolean(True), "ProtocolVersion": dbus.Int32(0),
                    "RegisteredStatusNotifierItems": dbus.Array([], signature="s")}

    notifications = Notifications(dbus.service.BusName(NOTIFICATIONS, bus), "/org/freedesktop/Notifications")
    watcher = Watcher(dbus.service.BusName(WATCHER, bus), "/StatusNotifierWatcher")
    clock = time.monotonic
    glib = GLib.MainContext.default()

    def poll(ready, timeout=8, label="condition"):
        end = clock() + timeout
        while clock() < end:
            while glib.pending():
                glib.iteration(False)
            if result := ready():
                return result
            time.sleep(0.035)
        raise AssertionError(f"Timed out waiting for {label}")

    def quiet(start, seconds=5.25):
        end = clock() + seconds
        while clock() < end:
            while glib.pending():
                glib.iteration(False)
            assert len(records) == start, records[start:]
            time.sleep(0.035)

    def note(start, title, timeout=6):
        row = poll(lambda: records[start] if len(records) > start else False, timeout, title)
        assert row["title"] == title, row
        assert row["actions"] == ["default", "Show"], row
        return row

    def click_note(row):
        time.sleep(0.2)  # the helper subscribes to actions just after Notify returns
        notifications.ActionInvoked(row["id"], "default")
        notifications.NotificationClosed(row["id"], 2)

    def pixels(path):
        pix = GdkPixbuf.Pixbuf.new_from_file(str(path))
        return pix.get_width(), pix.get_height(), bytes(pix.get_pixels())

    icon_dir = ROOT / "aqt-desktop" / "src-tauri" / "icons" / "tray"
    icons = {pixels(path): path.name.split("@")[0] for path in icon_dir.glob("*@2x.png")
             if "-template" not in path.name}
    last_tray = None

    def layout():
        nonlocal last_tray
        if not watcher.item:
            return None
        service, path = watcher.item
        try:
            item = dbus.Interface(bus.get_object(service, path, introspect=False), props).GetAll(ITEM, timeout=2)
            bare = Path(item.get("IconName", ""))
            theme = Path(item.get("IconThemePath", ""))
            icon = next((p for p in (bare, theme / bare, theme / (str(bare) + ".png")) if p.is_file()), None)
            icon_state = icons.get(pixels(icon), "unknown") if icon else "unknown"
            menu = dbus.Interface(bus.get_object(service, item["Menu"], introspect=False), menu_interface)
            _, tree = menu.GetLayout(0, -1, dbus.Array([], signature="s"), timeout=2)
        except (dbus.DBusException, GLib.Error):
            return None

        def children(node):
            return [{"id": int(entry[0]), "label": str(entry[1].get("label", "")).replace("_", ""),
                     "enabled": bool(entry[1].get("enabled", True)), "children": children(entry)}
                    for entry in node[2] if entry[1].get("visible", True)]
        entries = children(tree)
        saved = {"icon": icon_state, "title": str(item.get("Label", item.get("XAyatanaLabel", ""))),
                 "menu": entries}
        if last_tray != saved:
            append(work / "tray.jsonl", saved)
            last_tray = saved
        return menu, saved

    def tray_is(icon, headline, title=None):
        def ready():
            snap = layout()
            if not snap:
                return False
            _, state = snap
            labels = [entry["label"] for entry in state["menu"]]
            return (state if state["icon"] == icon and labels[:2] == ["Show / hide AQT", headline]
                    and (title is None or str(title) == state["title"]) else False)
        return poll(ready, label=f"tray {icon}: {headline}")

    def menu_click(label):
        menu, state = layout()

        def walk(entries):
            for entry in entries:
                yield entry
                yield from walk(entry["children"])
        entry = next(entry for entry in walk(state["menu"]) if entry["label"] == label)
        assert entry["enabled"], entry
        menu.Event(entry["id"], "clicked", dbus.String("", variant_level=1), dbus.UInt32(0))

    other = Gtk.Window(title="Companion test foreground")
    other.set_default_size(210, 160)
    other.move(940, 100)
    other.show_all()
    other_id = GdkX11.X11Window.get_xid(other.get_window())
    x11 = ctypes.CDLL("libX11.so.6")
    x11.XOpenDisplay.restype = ctypes.c_void_p
    display = ctypes.c_void_p(x11.XOpenDisplay(None))
    assert display.value

    def focus(window_id, *, raise_window=False):
        if raise_window:
            x11.XRaiseWindow(display, ctypes.c_ulong(window_id))
        x11.XSetInputFocus(display, ctypes.c_ulong(window_id), 1, 0)
        x11.XSync(display, 0)

    def focused():
        window_id, revert = ctypes.c_ulong(), ctypes.c_int()
        x11.XGetInputFocus(display, ctypes.byref(window_id), ctypes.byref(revert))
        return window_id.value

    def windows():
        tree = subprocess.check_output(["xwininfo", "-root", "-tree"], text=True)
        return [(int(wid, 16), title) for wid, title in
                re.findall(r'^\s*(0x[0-9a-f]+) "([^"]*)"', tree, re.MULTILINE)]

    def aqt_window(title="AQT"):
        for wid, name in windows():
            if name == title and "Map State: IsViewable" in subprocess.check_output(
                    ["xwininfo", "-id", hex(wid)], text=True):
                return wid
        return False

    def stacking(id):
        return [wid for wid, _ in windows() if wid in (other_id, id)]

    def attention(id):
        return "urgency hint" in subprocess.check_output(["xprop", "-id", hex(id), "WM_HINTS"], text=True)

    def logged(out, phrase):
        return phrase in out.read_text(errors="replace")

    sources = os.pathsep.join(str(path) for path in sorted(ROOT.glob("aqt-*/src")))
    cli = [str(python), "-m", "aqt_cli.cli"]
    script = [str(python), str(HERE), "--fixture"]

    def session(name, stack):
        run = work / name
        env = isolated(run)
        env.update(PYTHONPATH=sources, AQT_CORE=" ".join([*cli, "core", "--stdio"]))

        def command(args, **kw):
            return subprocess.run(args, env=env, cwd=env["HOME"], text=True, capture_output=True,
                                  check=True, timeout=15, **kw).stdout

        def start(args, *, output=None, **kw):
            proc = subprocess.Popen(args, cwd=env["HOME"], env=env, stdout=output or subprocess.DEVNULL,
                                    stderr=output or subprocess.DEVNULL, **kw)
            stack.callback(stop, proc)
            return proc

        command([*script, "init"])
        writer = start([*cli, "trail", "serve"])
        poll(lambda: "running" == json.loads(command([*cli, "trail", "status", "--json"]))["writer"],
             label="the temporary recorder")
        command([*script, "signer"])

        def launch(*args):
            watcher.item = None
            log = run / "desktop.log"
            with log.open("w") as output:
                # The app sees the process tree of this fixture session. Keep the real core's guard enabled.
                sandbox = ["bwrap", "--unshare-pid", "--die-with-parent", "--ro-bind", "/", "/",
                           "--bind", str(work), str(work), "--proc", "/proc", "--dev-bind", "/dev", "/dev"]
                proc = start([*sandbox, str(app), *args], output=output)
            return proc, log

        return command, start, launch, writer

    # Tauri in the foreground on Xvfb, with an SNI host and a real but disposable recorder.
    with ExitStack() as stack:
        command, start, launch, writer = session("tray", stack)
        proc, log = launch("--hidden")
        tray_is("quiet", "Nothing needs you")

        before = len(records)
        command([*script, "warn", "warned"])
        later = poll(lambda: (state := layout()) and state[1]["icon"] == "later" and state[1], label="Later tray")
        assert later["menu"][1]["label"].endswith(" for later")
        assert len(records) == before
        menu_click(later["menu"][1]["label"])
        aqt = poll(aqt_window, label="Overview window")
        focus(aqt, raise_window=True)
        tray_is("quiet", "Nothing needs you")
        assert len(records) == before
        print("ok warned case: silent Later icon, cleared when Overview was shown", flush=True)

        focus(other_id, raise_window=True)
        order = stacking(aqt)
        at = clock()
        held_id = command([*script, "hold", "held"]).strip()
        hold = note(before, "Held page from held.example.invalid")
        elapsed = hold["at"] - at
        assert elapsed <= 5.8, f"held notification took {elapsed:.2f}s"
        tray_is("needs-you", "1 needs you now", 1)
        assert len(records) == before + 1
        assert focused() == other_id and stacking(aqt) == order
        click_note(hold)
        poll(lambda: logged(log, f"open /case/quarantine:{held_id} (notification)"), label="notification click")
        focus(other_id, raise_window=True)
        print(f"ok held case: one notification in {elapsed:.2f}s, count 1, Show opened the case, focus and stacking kept", flush=True)

        before = len(records)
        # The preceding notification marks the core's poll, so four real case writes land before the next poll.
        command([*script, "hold", "batch1", "batch2", "batch3", "batch4"])
        note(before, "4 new cases need you")
        snap = tray_is("needs-you", "5 need you now", 5)
        assert len(records) == before + 1
        assert len([item for item in snap["menu"] if item["label"].startswith("Held page")]) == 3
        print("ok four at once: one summary and three named case entries", flush=True)

        before = len(records)
        action = json.loads(command([*cli, "signoff", "prepare", "--json", "--request-key", "prepared-fixture",
                                     "--description", SECRET, "--", "true"]))
        note(before, "Action waiting for approval")
        command([*script, "unknown", action["id"], action["action_sha256"]])
        note(before + 1, "Action outcome unknown")
        assert len(records) == before + 2
        print("ok prepared → unknown: a new notification for the same case ID", flush=True)

        before = len(records)
        observed = start([*script, "observed"], output=subprocess.PIPE, stdin=subprocess.PIPE)
        assert observed.stdout.readline().strip() == b"ready"
        quiet(before)
        stop(observed)
        lost = note(before, "Observation interrupted · fixture-project")
        tray_is("needs-you", "7 need you now", 7)
        click_note(lost)
        poll(lambda: logged(log, f"open /activity/{SESSION} (notification)"), label="lost-session click")
        focus(other_id, raise_window=True)
        print("ok lost observed session: Now case and Show opened Activity", flush=True)

        # Keep the outage running for two minutes without any other scenario's notifications on this bus.
        before = len(records)
        stopped_at = clock()
        stop(writer)
        fault = note(before, "Recording is paused", timeout=102)
        assert 89 <= fault["at"] - stopped_at <= 102
        tray_is("fault", "Recording is paused — fix", 8)
        quiet(before + 1, max(0, stopped_at + 120 - clock()))
        start([*cli, "trail", "serve"])
        tray_is("needs-you", "7 need you now", 7)
        assert len(records) == before + 1
        menu_click("Quit AQT")
        assert proc.wait(timeout=8) == 0
        print(f"ok recorder stopped for 120s: Fault and one alert at {fault['at'] - stopped_at:.1f}s, silent recovery", flush=True)

    with ExitStack() as stack:
        command, _, launch, _ = session("pause", stack)
        before = len(records)
        proc, _ = launch("--hidden")
        tray_is("quiet", "Nothing needs you")
        menu_click("1 hour")
        snap = poll(lambda: (state := layout()) and state[1]["icon"] == "paused" and state[1], label="Paused tray")
        assert snap["menu"][1]["label"].startswith("Paused until")
        command([*script, "hold", "pause1", "pause2"])
        tray_is("needs-you", "2 need you now", 2)
        quiet(before)
        menu_click("Resume notifications")
        note(before, "2 cases have been waiting")
        menu_click("Quit AQT")
        assert proc.wait(timeout=8) == 0
        proc, _ = launch("--hidden")
        note(before + 1, "2 cases have been waiting")
        tray_is("needs-you", "2 need you now", 2)
        quiet(before + 2, 1)
        menu_click("Quit AQT")
        assert proc.wait(timeout=8) == 0
        print("ok pause: Paused icon, silent Now cases; resume and start with two waiting each showed one summary", flush=True)

    bus.release_name(WATCHER)
    with ExitStack() as stack:
        command, _, launch, _ = session("no-tray", stack)
        launch()
        aqt = poll(aqt_window, label="non-tray window")
        focus(other_id, raise_window=True)
        order = stacking(aqt)
        before = len(records)
        command([*script, "hold", "no-tray"])
        note(before, "Held page from no-tray.example.invalid")
        poll(lambda: aqt_window("AQT · 1"), label="count in the window title")
        poll(lambda: attention(aqt), label="X11 taskbar urgency hint")
        assert focused() == other_id and stacking(aqt) == order
        focus(aqt)
        poll(lambda: not attention(aqt), label="attention cleared when focused")
        before = len(records)
        command([*script, "hold", "focused"])
        poll(lambda: aqt_window("AQT · 2"), label="focused count")
        quiet(before, 1)
        print("ok no tray: title count and taskbar urgency, focus and stacking kept; focused window stayed silent", flush=True)

    assert all(SECRET not in json.dumps(row) and "/path/" not in row["title"] for row in records)
    print(f"ok privacy: no held text or URL path in {len(records)} Notify calls", flush=True)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--fixture"]:
        fixture(sys.argv[2], sys.argv[3:])
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("--app", type=Path, required=True)
        parser.add_argument("--python", type=Path, required=True)
        parser.add_argument("--tmpdir", type=Path, default=Path(tempfile.gettempdir()))
        parser.add_argument("--inside", type=Path, help=argparse.SUPPRESS)
        args = parser.parse_args()
        if args.inside:
            run_tests(args.app, args.python, args.inside)
        else:
            sys.exit(private_session(args))
