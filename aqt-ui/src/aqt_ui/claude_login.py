"""Claude Code's sign-in for AQT's macOS box.

The box keeps the Keychain closed, and Claude Code on macOS saves a /login only in the Keychain, so /login fails in
the box. Instead the person runs ``claude setup-token`` once outside the box and pastes the long-lived token into AQT.
AQT keeps it in the login Keychain under its own item and gives it to the boxed Claude Code in CLAUDE_CODE_OAUTH_TOKEN,
in memory only. The token never goes to a file, a log, a record or a command line: ``security`` gets it on stdin
(``security -i``, hex-encoded, as Claude Code itself does) and prints it on stdout when the launcher reads it.
"""

from __future__ import annotations

import os
import re
import subprocess

from aqt_evidence import platform, state_dir

from .activity import ActivityProblem, system_env

SECURITY = "/usr/bin/security"
SERVICE = "Agent Quality Toolkit - Claude Code in the box"
VARIABLE = "CLAUDE_CODE_OAUTH_TOKEN"
COMMAND = "claude setup-token"
NOT_FOUND = 44                      # errSecItemNotFound, as security's exit code
# Loosely what `claude setup-token` prints (sk-ant-oat01-...): one line, no spaces, a sane length. The characters
# are those of base64, so the token is written into JSON unchanged and a log line can be checked for it.
TOKEN = re.compile(r"sk-ant-[A-Za-z0-9._~+/=-]{20,400}")
# Runs in Terminal, outside the box. It removes itself first; the token appears only in that window.
SCRIPT = """#!/bin/sh
rm -f -- "$0"
PATH="$HOME/.local/bin:$PATH:/opt/homebrew/bin:/usr/local/bin"
export PATH
clear
printf '%s\\n%s\\n\\n' \\
  "Sign in in your browser. Then copy the token that Claude Code shows and paste it into AQT." \\
  "Melde dich im Browser an. Kopiere dann das Token, das Claude Code anzeigt, und füge es in AQT ein."
claude setup-token
"""


def _macos() -> None:
    if not platform.IS_MACOS:
        raise ActivityProblem("claude_login_macos", 501)


def _account() -> str:
    import pwd                                  # macOS only (not on Windows)

    name = pwd.getpwuid(os.getuid()).pw_name
    if not re.fullmatch(r"[\w.@-]+", name):
        raise ActivityProblem("claude_login_keychain")
    return name


def _security(*args: str, stdin: str | None = None, timeout: float = 120) -> subprocess.CompletedProcess:
    """Run /usr/bin/security. Its output is never logged or shown: with -w it is the token."""
    try:
        return subprocess.run([SECURITY, *args], input=stdin, capture_output=True, text=True, timeout=timeout,
                              env=system_env())
    except (OSError, subprocess.TimeoutExpired):
        raise ActivityProblem("claude_login_keychain") from None


def clean(token) -> str:
    value = token.strip() if isinstance(token, str) else ""
    if not TOKEN.fullmatch(value):
        raise ActivityProblem("claude_login_input", 400)
    return value


def status() -> dict:
    """Whether AQT's item is in the Keychain. Reads the item's attributes only, never the token."""
    _macos()
    result = _security("find-generic-password", "-a", _account(), "-s", SERVICE, timeout=20)
    if result.returncode not in (0, NOT_FOUND):
        raise ActivityProblem("claude_login_keychain")
    return {"saved": result.returncode == 0, "command": COMMAND}


def read() -> str | None:
    """The saved token, or None when there is none. For the launcher, outside the box, right before it starts."""
    result = _security("find-generic-password", "-a", _account(), "-s", SERVICE, "-w")
    if result.returncode == NOT_FOUND:
        return None
    if result.returncode:
        raise ActivityProblem("claude_login_keychain")
    token = result.stdout.strip()
    return token if TOKEN.fullmatch(token) else None


def save(token) -> dict:
    """Save or replace the token in AQT's own Keychain item, then read it back."""
    _macos()
    value = clean(token)
    _security("-i", stdin=f'add-generic-password -U -a "{_account()}" -s "{SERVICE}" -X "{value.encode().hex()}"\n')
    if read() != value:
        raise ActivityProblem("claude_login_keychain")
    return {"ok": True, "saved": True}


def remove() -> dict:
    _macos()
    result = _security("delete-generic-password", "-a", _account(), "-s", SERVICE)
    if result.returncode not in (0, NOT_FOUND):
        raise ActivityProblem("claude_login_keychain")
    return {"ok": True, "saved": False}


def open_terminal() -> dict:
    """Open Terminal with `claude setup-token`, outside the box."""
    _macos()
    script = platform.ensure_private_dir(state_dir() / "claude-login") / "setup-token.command"
    script.write_text(SCRIPT, encoding="utf-8")
    script.chmod(0o700)
    try:
        opened = subprocess.run(["/usr/bin/open", "-a", "Terminal", str(script)], env=system_env(),
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        opened = None
    if opened is None or opened.returncode:
        script.unlink(missing_ok=True)
        raise ActivityProblem("activity_terminal")
    return {"ok": True}
