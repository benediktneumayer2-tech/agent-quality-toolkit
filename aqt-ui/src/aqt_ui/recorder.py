"""Resolve the writer for this core's trail and supervise it when AQT hosts it."""

from __future__ import annotations

import os
import subprocess
import sys
import threading
import time

from aqt_evidence import platform
from aqt_evidence.sink import WriterIdentityError
from aqt_trail.writer import WriterBusy

from .views import NotInstalled, setup


def _has_service_manager(ctx) -> bool:
    if platform.IS_WINDOWS:
        return ctx.task("/Query")[0] == 0
    return ctx.systemd_available() or ctx.launchd_available()


def _lock_held(path) -> bool:
    """Check the existing writer lock without creating or replacing it."""
    try:
        fd = platform.open_fd(path, os.O_RDWR)
    except FileNotFoundError:
        return False
    try:
        platform.lock(fd, blocking=False)
        platform.unlock(fd)
    except BlockingIOError:
        return True
    finally:
        os.close(fd)
    return False


class Recorder:
    def __init__(self):
        self._lock = threading.Lock()
        self._closing = threading.Event()
        self._child: subprocess.Popen | None = None
        self._watching = False

    @property
    def hosted(self) -> bool:
        child = self._child
        return child is not None and child.poll() is None

    def resume(self) -> None:
        """Resume hosting after setup, including a restart before the signer step."""
        try:
            if setup.recorder_completed() or not setup.state()["needed"]:
                self.ensure(install=False)
        except (NotInstalled, OSError, ValueError):
            pass  # setup and the normal trail checks report unavailable packages or broken state

    def ensure(self, *, install: bool = True) -> dict:
        """Start recording on request, or resume hosting without installing services at startup."""
        checks, _ = setup._cli()
        steps = {check.id: check for check in checks.CHECKS}
        said: list[str] = []
        ctx = checks.Context(yes=True, say=said.append)
        config = None
        with self._lock:
            try:
                config = checks._trail()
                applied = self._ensure(checks, ctx, steps, config, install)
                result = {"ok": True, "applied": applied, "hosted": self.hosted}
            except WriterIdentityError as error:
                result = {"ok": False, "applied": False, "error": str(error), "details": {"error": str(error)},
                          "reason_code": "recorder_identity", "identities": error.identities,
                          "socket": str(config.socket_path)}
            except (WriterBusy, checks.StepFailed, OSError, ValueError) as error:
                explanation = str(error) if isinstance(error, WriterBusy) else None
                result = {"ok": False, "applied": False, "error": explanation, "details": {"error": str(error)},
                          "reason_code": "recorder_locked" if isinstance(error, WriterBusy) else "recorder_failed",
                          "socket": str(config.socket_path) if config else None}
            if install:
                writer = steps["writer"]
                result.update(check=setup._row(checks, writer, checks.run_check(ctx, writer)), said=said)
        return result

    def _ensure(self, checks, ctx, steps, config, install: bool) -> bool:
        if self._closing.is_set() or checks._writer_head(config):
            return False
        lock = config.state / "trail.lock"
        if _lock_held(lock):
            if checks._writer_head(config):
                return False
            raise WriterBusy(str(lock))
        managed = _has_service_manager(ctx)
        if install:
            init = steps["trail.init"]
            state = checks.run_check(ctx, init)
            if checks.needs_step(init, state):
                init.step(ctx)
            elif state.result == checks.FAIL:
                raise checks.StepFailed(state.explanation)
            for step in (("service", "writer") if managed else ()):
                error = setup._apply(checks, ctx, steps[step])
                if error:
                    raise checks.StepFailed(error)
        if managed:
            if install and not checks._writer_head(config):
                raise checks.StepFailed("the service did not answer on the recorder socket")
            return install
        return self._start_hosted(checks, ctx, config, lock)

    def _spawn(self) -> None:
        # In a desktop bundle this is the shipped CLI that --cli invokes. Start it directly so
        # the child inherits the core's environment and working directory, even in an AppImage.
        argv = [sys.executable, "trail"] if getattr(sys, "frozen", False) else [sys.executable, "-m", "aqt_trail.cli"]
        self._child = subprocess.Popen([*argv, "serve", "--parent-stdin"], stdin=subprocess.PIPE,
                                       stdout=subprocess.DEVNULL, start_new_session=True,
                                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

    def _start_hosted(self, checks, ctx, config, lock) -> bool:
        if self._closing.is_set():
            return False
        if not self.hosted:
            self._stop_child()
            self._spawn()
        deadline = time.monotonic() + ctx.writer_wait_s
        while not self._closing.is_set():
            try:
                head = checks._writer_head(config, timeout=0.3)
            except WriterIdentityError:
                self._stop_child()
                raise
            if head:
                if self.hosted and not self._watching:
                    self._watching = True
                    threading.Thread(target=self._watch, args=(checks,), daemon=True, name="aqt-recorder").start()
                return self.hosted
            if not self.hosted or time.monotonic() >= deadline:
                break
            self._closing.wait(0.1)
        child = self._child
        exit_code = child.poll()
        self._stop_child()
        if _lock_held(lock):
            if checks._writer_head(config):
                return False
            raise WriterBusy(str(lock))
        raise checks.StepFailed(f"recorder exit code {exit_code}" if exit_code is not None else
                                "the recorder did not answer on its socket")

    def _watch(self, checks) -> None:
        while not self._closing.wait(2):
            with self._lock:
                if self._closing.is_set() or self.hosted:
                    continue
                self._stop_child()
                try:
                    config = checks._trail()
                    if not checks._writer_head(config, timeout=0.3) and not _lock_held(config.state / "trail.lock"):
                        self._spawn()
                except (OSError, ValueError, WriterIdentityError):
                    pass  # recheck on the next pass, or when the person tries again

    def _stop_child(self) -> None:
        child, self._child = self._child, None
        if child is not None:
            child.stdin.close()
            try:
                child.wait(timeout=1.5)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()

    def close(self) -> None:
        self._closing.set()
        with self._lock:
            self._stop_child()
