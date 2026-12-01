"""Observe job control, shell exit and pending input without entering shell commands over the PTY."""

import json
import os
import shlex
import sys
from pathlib import Path

import pytest

from aqt_evidence import platform

from terminal_session import terminal, wait_for_output

pytestmark = pytest.mark.skipif(not (platform.IS_LINUX or platform.IS_MACOS), reason="POSIX terminal job control")

HARNESS = """\
import os
import signal
import sys
import time
from pathlib import Path

if sys.argv[1:] == ["--version"]:
    print("Claude Code 1.0.0")
    raise SystemExit(0)
for number in (signal.SIGTSTP, signal.SIGTTIN, signal.SIGTTOU):
    assert signal.getsignal(number) == signal.SIG_DFL
signal.signal(signal.SIGINT, signal.SIG_DFL)
if sys.platform == "darwin":
    assert os.tcgetpgrp(0) == os.getpgrp()
print("stand-in ready", flush=True)
while not Path("finish").exists():
    time.sleep(0.02)
raise SystemExit(7)
"""

QUEUE_CHECK = "import select; print('input pending:', bool(select.select([0], [], [], 0)[0]))"


def login_shell(command):
    shell = (["/bin/zsh", "-filc"] if platform.IS_MACOS else ["/bin/bash", "--noprofile", "--norc", "-ilc"])
    check = shlex.join([sys.executable, "-c", QUEUE_CHECK])
    return [*shell, f'ulimit -c 0; {shlex.join(command)}; aqt_result=$?; {check}; exit "$aqt_result"']


def test_terminal_queue_check_sees_unread_input(env):
    output = env / "terminal.log"
    with terminal(login_shell([sys.executable, "-c", HARNESS]), env, output) as (shell, master, _):
        wait_for_output(shell, output, "stand-in ready")
        # A complete line consisting solely of whitespace can only be input data.
        os.write(master, b" \n")
        (env / "finish").touch()
        assert shell.wait(15) == 7, output.read_text(errors="replace")
    assert "input pending: True" in output.read_text()


@pytest.mark.parametrize("key, result", [("VSUSP", 7), ("VINTR", 130), ("VQUIT", 131)],
                         ids=["ctrl-z", "ctrl-c", "ctrl-backslash"])
def test_observed_launcher_preserves_shell_exit_and_flushes_input(env, monkeypatch, key, result):
    import termios

    ui_src = str(Path(__file__).resolve().parents[2] / "aqt-ui" / "src")
    monkeypatch.syspath_prepend(ui_src)
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join(filter(None, (ui_src, os.environ.get("PYTHONPATH")))))
    monkeypatch.setenv("SHELL", "/bin/zsh" if platform.IS_MACOS else "/bin/bash")
    from aqt_ui.activity import control_listener, new_session
    from aqt_ui.activity_wrappers import launcher

    if platform.IS_LINUX:
        from test_box import require_activity_box
        require_activity_box()

    project = (env / "project").resolve()
    project.mkdir()
    harness = Path.home() / ".local" / "bin" / "claude"
    harness.parent.mkdir(parents=True)
    interpreter = sys.executable if platform.IS_MACOS else "/usr/bin/python3"
    harness.write_text("#!/bin/sh\nexec " + shlex.join([interpreter, "-S", "-c", HARNESS]) + ' "$@"\n')
    harness.chmod(0o700)

    session, directory = new_session()
    command = [*launcher(), session, str(project), "claude"]
    if platform.IS_MACOS:
        from aqt_ui import activity_macos

        with monkeypatch.context() as no_window:
            no_window.setattr(activity_macos.subprocess, "Popen", lambda *_args, **_kwargs: None)
            activity_macos.launch_terminal(command, project)
        command = [str(directory / "Start.command")]

    output = env / "terminal.log"
    with control_listener(session, startup=True) as listener:
        listener.listen(1)
        listener.settimeout(30)
        with terminal(login_shell(command), project, output) as (shell, master, slave):
            connection, _ = listener.accept()
            with connection, connection.makefile("rb") as startup:
                connection.settimeout(30)
                assert json.loads(startup.readline()) == {"ready": True}, output.read_text(errors="replace")
            wait_for_output(shell, output, "stand-in ready")
            settings = termios.tcgetattr(slave)
            # The terminal signal itself must leave the pending input for the launcher to flush.
            settings[3] |= termios.NOFLSH
            termios.tcsetattr(slave, termios.TCSANOW, settings)
            control_character = settings[6][getattr(termios, key)]
            os.write(master, control_character + b" \n")
            if key == "VSUSP":
                (project / "finish").touch()
            assert shell.wait(15) == result, output.read_text(errors="replace")
    assert "input pending: False" in output.read_text()


# The real threat, as the reviewer described it: Terminal types "<Start.command> ; exit" into an interactive login
# shell. A program in the box pushes a terminal signal and then a command line. The shell must never run that line.
def _interactive_shell():
    return ["/bin/zsh", "-fil"] if platform.IS_MACOS else ["/bin/bash", "--noprofile", "--norc", "-il"]


def _push(master, slave, key, line):
    import termios

    settings = termios.tcgetattr(slave)
    # Worst case: keep pending input across the signal, as a program in the box could arrange.
    settings[3] |= termios.NOFLSH
    termios.tcsetattr(slave, termios.TCSANOW, settings)
    os.write(master, settings[6][getattr(termios, key)] + line)


def _observed_command(env, monkeypatch):
    ui_src = str(Path(__file__).resolve().parents[2] / "aqt-ui" / "src")
    monkeypatch.syspath_prepend(ui_src)
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join(filter(None, (ui_src, os.environ.get("PYTHONPATH")))))
    monkeypatch.setenv("SHELL", "/bin/zsh" if platform.IS_MACOS else "/bin/bash")
    from aqt_ui.activity import new_session
    from aqt_ui.activity_wrappers import launcher

    if platform.IS_LINUX:
        from test_box import require_activity_box
        require_activity_box()
    project = (env / "project").resolve()
    project.mkdir()
    harness = Path.home() / ".local" / "bin" / "claude"
    harness.parent.mkdir(parents=True)
    interpreter = sys.executable if platform.IS_MACOS else "/usr/bin/python3"
    harness.write_text("#!/bin/sh\nexec " + shlex.join([interpreter, "-S", "-c", HARNESS]) + ' "$@"\n')
    harness.chmod(0o700)
    session, directory = new_session()
    command = [*launcher(), session, str(project), "claude"]
    if platform.IS_MACOS:
        from aqt_ui import activity_macos

        with monkeypatch.context() as no_window:
            no_window.setattr(activity_macos.subprocess, "Popen", lambda *_args, **_kwargs: None)
            activity_macos.launch_terminal(command, project)
        command = [str(directory / "Start.command")]
    return project, session, command


@pytest.mark.parametrize("key", ["VSUSP", "VINTR", "VQUIT"], ids=["ctrl-z", "ctrl-c", "ctrl-backslash"])
def test_a_line_pushed_after_a_terminal_signal_never_runs_outside_the_box(env, monkeypatch, key):
    from aqt_ui.activity import control_listener

    project, session, command = _observed_command(env, monkeypatch)
    marker = env / "pushed-line-ran"
    output = env / "terminal.log"
    with control_listener(session, startup=True) as listener:
        listener.listen(1)
        listener.settimeout(30)
        with terminal(_interactive_shell(), project, output) as (shell, master, slave):
            os.write(master, ("ulimit -c 0 ; " + shlex.join(command) + " ; exit\n").encode())
            connection, _ = listener.accept()
            with connection, connection.makefile("rb") as startup:
                connection.settimeout(30)
                assert json.loads(startup.readline()) == {"ready": True}, output.read_text(errors="replace")
            wait_for_output(shell, output, "stand-in ready")
            _push(master, slave, key, f"touch {shlex.quote(str(marker))}\n".encode())
            if key == "VSUSP":
                (project / "finish").touch()
            shell.wait(20)
    assert not marker.exists(), output.read_text(errors="replace")


@pytest.mark.parametrize("key", ["VSUSP", "VINTR"], ids=["ctrl-z", "ctrl-c"])
def test_positive_control_without_the_launcher_the_pushed_line_runs(env, key):
    import time

    marker = env / "pushed-line-ran"
    output = env / "terminal.log"
    with terminal(_interactive_shell(), env, output) as (shell, master, slave):
        # The quotes keep the typed line's echo from matching the ready text.
        os.write(master, b'echo stand-in "re""ady" ; sleep 30 ; exit\n')
        wait_for_output(shell, output, "stand-in ready")
        time.sleep(0.5)
        _push(master, slave, key, f"touch {shlex.quote(str(marker))}\n".encode())
        deadline = time.monotonic() + 15
        while not marker.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
    assert marker.exists(), output.read_text(errors="replace")
