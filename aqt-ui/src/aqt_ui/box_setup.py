"""Probe the Linux observation box and plan its system dependencies."""

from __future__ import annotations

import os
import platform as os_platform
import stat
import subprocess
from pathlib import Path
from threading import Lock

from aqt_evidence import platform

SYSTEM_BWRAP = Path("/usr/bin/bwrap")
SYSTEM_STRACE = Path("/usr/bin/strace")
APT_GET = Path("/usr/bin/apt-get")
DPKG = Path("/usr/bin/dpkg")
HELPER = Path("/usr/local/libexec/aqt/bwrap")
PROFILE = Path("/etc/apparmor.d/aqt-bwrap")
PARSER = Path("/usr/sbin/apparmor_parser")
PKEXEC = Path("/usr/bin/pkexec")
USERNS_RESTRICTION = Path("/proc/sys/kernel/apparmor_restrict_unprivileged_userns")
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


def strace_path() -> str | None:
    return next((str(path) for path in (SYSTEM_STRACE, Path("/bin/strace"))
                 if _root_executable(path)), None)


def _probe(bwrap: str) -> tuple[bool, str | None]:
    try:
        from .activity_box import probe_box
        tracer = strace_path()
        if tracer is not None:
            return probe_box(bwrap, tracer)
    except (ImportError, AttributeError):
        pass
    return False, "The network recorder is unavailable. Die Netzwerkaufzeichnung ist nicht verfügbar."


def _can_install_strace() -> bool:
    return _root_executable(APT_GET) and _root_executable(DPKG)


def _apparmor_restricted() -> bool:
    try:
        return (os_platform.freedesktop_os_release().get("ID") == "ubuntu"
                and USERNS_RESTRICTION.read_text().strip() == "1"
                and all(_root_executable(tool) for tool in (SYSTEM_BWRAP, PARSER)))
    except OSError:
        return False


def _admin_status(reason_code: str, **details) -> dict:
    plan = install_plan(repair_helper=reason_code == "apparmor_userns")
    return {"available": False, "reason_code": reason_code, "fix": "admin_prompt", "files": plan["files"], **details}


def box_status() -> dict:
    if not platform.IS_LINUX:
        if platform.IS_MACOS:
            from .activity_macos import box_status as macos_status
            return macos_status()
        return {"available": False, "reason_code": "unsupported", "fix": "unsupported"}
    bwrap = box_path()
    if not bwrap:
        return {"available": False, "reason_code": "bwrap_missing", "fix": "unsupported"}
    if not strace_path():
        from .activity import words
        if _can_install_strace():
            return _admin_status("strace_missing", **words("activity_strace"))
        return {"available": False, "reason_code": "strace_missing", "fix": "unsupported",
                **words("activity_strace")}
    if os.environ.get("AQT_FORCE_BOX_FIX") == "1" and not helper_path():
        return _admin_status("apparmor_userns")
    available, detail = _probe(bwrap)
    if available:
        return {"available": True, "reason_code": "available", "fix": "none"}
    if _apparmor_restricted() and _root_executable(PKEXEC):
        return _admin_status("apparmor_userns", details=detail)
    return {"available": False, "reason_code": "probe_failed", "fix": "unsupported", "details": detail}


def install_plan(*, repair_helper: bool = False) -> dict:
    # The entire privileged program is fixed here. It never reads a user-writable script or arguments.
    script = "set -eu\numask 022\n"
    files = []
    if platform.IS_LINUX and not strace_path() and _can_install_strace():
        apt_install = f"{APT_GET} install -y --no-install-recommends strace"
        # C-locale diagnostics distinguish a missing/stale package index from other installation failures.
        # Keep stdout in the setup log while capturing stderr to decide whether to retry.
        script += f"""cd /
export PATH=/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C DEBIAN_FRONTEND=noninteractive
if apt_error=$({apt_install} 2>&1 >&3); then
  :
else
  case "$apt_error" in
    *"Unable to locate package strace"*|*"Package 'strace' has no installation candidate"*|*" 404 "*"Not Found"*|*"Hash Sum mismatch"*)
      {APT_GET} update -o APT::Update::Error-Mode=any
      {apt_install}
      ;;
    *)
      printf '%s\\n' "$apt_error" >&2
      exit 1
      ;;
  esac
fi 3>&1
"""
        files.append({"package": "strace"})
    if repair_helper or (platform.IS_LINUX and not helper_path() and _apparmor_restricted()):
        script += f"""for dir in /usr /usr/local {HELPER.parent.parent} {HELPER.parent} /etc {PROFILE.parent}; do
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
        files.extend([
            {"path": str(HELPER), "source": str(SYSTEM_BWRAP), "owner": "root:root", "mode": "0755"},
            {"path": str(PROFILE), "text": PROFILE_TEXT, "owner": "root:root", "mode": "0644"},
        ])
    return {"command": [str(PKEXEC), "--disable-internal-agent", "/bin/sh", "-c", script],
            "files": files}


def fix_box(body: dict) -> dict:
    # Overlapping requests share the result of an installed helper instead of opening two prompts.
    with FIX_LOCK:
        status = box_status()
        if status["available"] or status["fix"] != "admin_prompt":
            return {"ok": status["available"], "reason_code": status["reason_code"]}
        plan = install_plan(repair_helper=status["reason_code"] == "apparmor_userns")
        if body.get("dry_run") is True:
            return {"ok": True, "reason_code": "dry_run", "details": plan}
        if body.get("allow") is not True:
            return {"ok": False, "reason_code": "permission_required"}
        if not _root_executable(PKEXEC):
            return {"ok": False, "reason_code": "fix_failed", "details": f"{PKEXEC} is unavailable."}
        try:
            result = subprocess.run(plan["command"], cwd="/", stdin=subprocess.DEVNULL,
                                    capture_output=True, text=True, timeout=110)
        except subprocess.TimeoutExpired:
            return {"ok": False, "reason_code": "fix_failed", "message": "The installation timed out.",
                    "message_de": "Die Installation hat zu lange gedauert."}
        except OSError as error:
            return {"ok": False, "reason_code": "fix_failed", "details": str(error)}
        if result.returncode == 126:
            return {"ok": False, "reason_code": "declined"}
        if result.returncode != 0:
            return {"ok": False, "reason_code": "fix_failed", "details": result.stderr.strip() or result.stdout.strip()}
        status = box_status()
        return {"ok": status["available"], "reason_code": status["reason_code"],
                **({"details": status["details"]} if status.get("details") else {})}
