"""Probe the Linux observation box and plan Ubuntu's narrowly scoped AppArmor install."""

from __future__ import annotations

import os
import stat
import subprocess
from pathlib import Path
from threading import Lock

from aqt_evidence import platform

SYSTEM_BWRAP = Path("/usr/bin/bwrap")
HELPER = Path("/usr/local/libexec/aqt/bwrap")
PROFILE = Path("/etc/apparmor.d/aqt-bwrap")
PARSER = Path("/usr/sbin/apparmor_parser")
PKEXEC = Path("/usr/bin/pkexec")
PROFILE_TEXT = f"""abi <abi/4.0>,
include <tunables/global>

profile aqt-bwrap {HELPER} flags=(unconfined) {{
  userns,
}}
"""
FIX_LOCK = Lock()


def _root_executable(path: Path) -> bool:
    """Use only root-owned, non-writable system paths for the launcher and its tools."""
    try:
        real = path.resolve(strict=True)
        info = real.stat()
        return (stat.S_ISREG(info.st_mode) and os.access(real, os.X_OK)
                and all(item.st_uid == 0 and not item.st_mode & 0o022
                        for item in (info, *(folder.stat() for folder in real.parents))))
    except (OSError, RuntimeError):
        return False


def helper_path() -> str | None:
    if not _root_executable(HELPER) or HELPER.is_symlink():
        return None
    if HELPER.stat().st_mode & (stat.S_ISUID | stat.S_ISGID):
        return None
    return str(HELPER)


def box_path() -> str | None:
    return helper_path() or next((str(path) for path in (SYSTEM_BWRAP, Path("/bin/bwrap"))
                                  if _root_executable(path)), None)


def _probe(bwrap: str) -> tuple[bool, str | None]:
    # A1 uses an outer user/PID namespace for the observer and a second box for the agent.
    outer = [bwrap, "--unshare-user", "--unshare-pid", "--as-pid-1", "--die-with-parent",
             "--ro-bind", "/", "/", "--dev-bind", "/dev", "/dev", "--proc", "/proc"]
    inner = [bwrap, "--unshare-user", "--unshare-pid", "--unshare-net", "--unshare-ipc", "--unshare-uts",
             "--unshare-cgroup-try", "--disable-userns", "--die-with-parent",
             "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc"]
    try:
        result = subprocess.run([*outer, "--", *inner, "--", "/usr/bin/true"], cwd="/",
                                env={"PATH": "/usr/bin:/bin", "LC_ALL": "C"}, stdin=subprocess.DEVNULL,
                                capture_output=True, text=True, timeout=6)
    except (OSError, subprocess.TimeoutExpired) as error:
        return False, str(error)
    return result.returncode == 0, result.stderr.strip() or None


def _can_fix() -> bool:
    try:
        import platform as os_platform  # the standard library's, not aqt_evidence.platform

        return (os_platform.freedesktop_os_release().get("ID") == "ubuntu"
                and Path("/proc/sys/kernel/apparmor_restrict_unprivileged_userns").read_text().strip() == "1"
                and all(_root_executable(tool) for tool in (SYSTEM_BWRAP, PKEXEC, PARSER)))
    except OSError:
        return False


def box_status() -> dict:
    if not platform.IS_LINUX:
        return {"available": False, "reason_code": "unsupported", "fix": "unsupported"}
    if os.environ.get("AQT_FORCE_BOX_FIX") == "1" and not helper_path():
        return {"available": False, "reason_code": "apparmor_userns", "fix": "admin_prompt"}
    bwrap = box_path()
    if not bwrap:
        return {"available": False, "reason_code": "bwrap_missing", "fix": "unsupported"}
    available, detail = _probe(bwrap)
    if available:
        return {"available": True, "reason_code": "available", "fix": "none"}
    if _can_fix():
        return {"available": False, "reason_code": "apparmor_userns", "fix": "admin_prompt", "details": detail}
    return {"available": False, "reason_code": "probe_failed", "fix": "unsupported", "details": detail}


def install_plan() -> dict:
    # The entire privileged program is fixed here. It never reads a user-writable script or arguments.
    script = f"""set -eu
umask 022
for dir in /usr /usr/local {HELPER.parent.parent} {HELPER.parent} /etc {PROFILE.parent}; do
  [ ! -L "$dir" ]
  [ -d "$dir" ] || /usr/bin/install -d -o root -g root -m 0755 "$dir"
  [ "$(/usr/bin/stat -c %u "$dir")" = 0 ]
  mode=$(/usr/bin/stat -c %a "$dir")
  [ "$((0$mode & 022))" -eq 0 ]
done
helper_tmp=$(/usr/bin/mktemp {HELPER.parent}/.bwrap.XXXXXX)
profile_tmp=
trap '/usr/bin/rm -f -- "$helper_tmp" "$profile_tmp"' EXIT
profile_tmp=$(/usr/bin/mktemp {PROFILE.parent}/.aqt-bwrap.XXXXXX)
/usr/bin/install -o root -g root -m 0755 {SYSTEM_BWRAP} "$helper_tmp"
/usr/bin/cat > "$profile_tmp" <<'AQT_PROFILE'
{PROFILE_TEXT}AQT_PROFILE
/usr/bin/chown root:root "$profile_tmp"
/usr/bin/chmod 0644 "$profile_tmp"
{PARSER} -r "$profile_tmp"
/usr/bin/mv -fT -- "$profile_tmp" {PROFILE}
/usr/bin/mv -fT -- "$helper_tmp" {HELPER}
"""
    return {"command": [str(PKEXEC), "--disable-internal-agent", "/bin/sh", "-c", script],
            "files": [{"path": str(HELPER), "source": str(SYSTEM_BWRAP), "owner": "root:root", "mode": "0755"},
                      {"path": str(PROFILE), "text": PROFILE_TEXT, "owner": "root:root", "mode": "0644"}]}


def fix_box(body: dict) -> dict:
    # Overlapping requests share the result of an installed helper instead of opening two prompts.
    with FIX_LOCK:
        status = box_status()
        if status["available"] or status["fix"] != "admin_prompt":
            return {"ok": status["available"], "reason_code": status["reason_code"]}
        plan = install_plan()
        if body.get("dry_run") is True:
            return {"ok": True, "reason_code": "dry_run", "details": plan}
        if body.get("allow") is not True:
            return {"ok": False, "reason_code": "permission_required"}
        try:
            result = subprocess.run(plan["command"], cwd="/", stdin=subprocess.DEVNULL,
                                    capture_output=True, text=True, timeout=110)
        except (OSError, subprocess.TimeoutExpired) as error:
            return {"ok": False, "reason_code": "fix_failed", "details": str(error)}
        if result.returncode == 126:
            return {"ok": False, "reason_code": "declined"}
        if result.returncode != 0:
            return {"ok": False, "reason_code": "fix_failed", "details": result.stderr.strip()}
        status = box_status()
        return {"ok": status["available"], "reason_code": status["reason_code"],
                **({"details": status["details"]} if status.get("details") else {})}
