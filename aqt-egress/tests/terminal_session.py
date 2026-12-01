"""Use a private terminal for tests without opening a desktop window."""

import errno
import os
import select
import signal
import subprocess
import sys
import threading
import time
from contextlib import contextmanager, suppress


def _read_terminal(master, output, done):
    # macOS drains the controlling terminal's output before its session leader exits.
    while True:
        ready, _, _ = select.select([master], [], [], 0 if done.is_set() else 0.1)
        if not ready:
            if done.is_set():
                return
            continue
        try:
            data = os.read(master, 16384)
        except OSError as error:
            if error.errno == errno.EIO:
                return
            raise
        if not data:
            return
        output.write(data)


@contextmanager
def terminal(command, cwd, output):
    import pty

    attach = ("import fcntl, os, sys, termios; fcntl.ioctl(0, termios.TIOCSCTTY, 0); "
              "os.execv(sys.argv[1], sys.argv[1:])")
    master, slave = pty.openpty()
    process = None
    try:
        with output.open("wb", buffering=0) as stream:
            process = subprocess.Popen([sys.executable, "-c", attach, *command], cwd=cwd,
                                       stdin=slave, stdout=slave, stderr=slave, start_new_session=True)
            done = threading.Event()
            reader = threading.Thread(target=_read_terminal, args=(master, stream, done), daemon=True)
            reader.start()
            try:
                yield process, master, slave
            except (subprocess.TimeoutExpired, TimeoutError) as error:
                error.add_note(output.read_text(errors="replace"))
                raise
            finally:
                if process.poll() is None:
                    # The foreground job, if any, belongs to our private terminal session.
                    with suppress(OSError):
                        foreground = os.tcgetpgrp(master)
                        if foreground > 0 and os.getsid(foreground) == process.pid:
                            os.killpg(foreground, signal.SIGKILL)
                    process.kill()
                done.set()
                reader.join()
    finally:
        os.close(slave)
        os.close(master)
        if process is not None and process.poll() is None:
            process.wait(5)


def wait_for_output(process, output, text):
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if text in output.read_text(errors="replace"):
            return
        if process.poll() is not None:
            break
        time.sleep(0.02)
    raise AssertionError(output.read_text(errors="replace"))
