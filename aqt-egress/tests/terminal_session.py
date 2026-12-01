"""Use a private terminal for tests without opening a desktop window."""

import os
import signal
import subprocess
import sys
import time
from contextlib import contextmanager, suppress


@contextmanager
def terminal(command, cwd, output):
    import pty

    attach = ("import fcntl, os, sys, termios; fcntl.ioctl(0, termios.TIOCSCTTY, 0); "
              "os.execv(sys.argv[1], sys.argv[1:])")
    master, slave = pty.openpty()
    try:
        with output.open("wb") as stream:
            process = subprocess.Popen([sys.executable, "-c", attach, *command], cwd=cwd,
                                       stdin=slave, stdout=stream, stderr=stream, start_new_session=True)
        try:
            yield process, master, slave
        finally:
            if process.poll() is None:
                # The foreground job, if any, belongs to our private terminal session.
                with suppress(OSError):
                    foreground = os.tcgetpgrp(master)
                    if foreground > 0 and os.getsid(foreground) == process.pid:
                        os.killpg(foreground, signal.SIGKILL)
                process.kill()
                process.wait(5)
    finally:
        os.close(slave)
        os.close(master)


def wait_for_output(process, output, text):
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if text in output.read_text(errors="replace"):
            return
        if process.poll() is not None:
            break
        time.sleep(0.02)
    raise AssertionError(output.read_text(errors="replace"))
