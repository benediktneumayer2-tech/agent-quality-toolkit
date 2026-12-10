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
# Loosely what `claude setup-token` prints: sk-ant-oat01- (or oat02- since Claude Code 2.1.332) and base64url
# characters, a sane length. Every such token is also masked wherever AQT writes records (aqt_evidence.SECRET_TOKEN).
TOKEN = re.compile(r"sk-ant-oat\d\d-[A-Za-z0-9_-]{20,400}")
# the modification date of AQT's item, as `security find-generic-password` prints its attributes
SAVED = re.compile(r'"mdat"<timedate>=0x[0-9A-Fa-f]+\s+"(\d{4})(\d{2})(\d{2})(\d{2})(\d{2})(\d{2})Z')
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


def _security(*args: str, stdin: str | None = None, timeout: float | None = None) -> subprocess.CompletedProcess:
    """Run /usr/bin/security. Its output is never logged or shown: with -w it is the token. No time limit by default:
    a locked Keychain shows macOS's unlock dialog, which waits for the person."""
    try:
        return subprocess.run([SECURITY, *args], input=stdin, capture_output=True, text=True, timeout=timeout,
                              env=system_env())
    except (OSError, subprocess.TimeoutExpired):
        raise ActivityProblem("claude_login_keychain") from None


def clean(token) -> str:
    """The pasted token without any whitespace (a terminal may wrap it across lines)."""
    value = "".join(token.split()) if isinstance(token, str) else ""
    if value.startswith("sk-ant-api"):
        raise ActivityProblem("claude_login_api_key", 400)
    if not TOKEN.fullmatch(value):
        raise ActivityProblem("claude_login_input", 400)
    return value


def status() -> dict:
    """Whether AQT's item is in the Keychain, and when it was saved. Reads the item's attributes only, never the token.
    Exit 44 means no token; any other failure means the Keychain is not available (not "nothing saved")."""
    _macos()
    result = _security("find-generic-password", "-a", _account(), "-s", SERVICE, timeout=20)
    if result.returncode not in (0, NOT_FOUND):
        raise ActivityProblem("claude_login_keychain")
    found = SAVED.search(result.stdout) if result.returncode == 0 else None
    saved_at = "{}-{}-{}T{}:{}:{}Z".format(*found.groups()) if found else None
    return {"saved": result.returncode == 0, "saved_at": saved_at, "command": COMMAND}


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
