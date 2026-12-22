"""What AQT needs in one repository, as checks plus steps: ``aqt project status`` and ``aqt project init``.

The same ``Check``/``Result``/``Context`` as the machine setup (``checks.py``), with the repository in
``ProjectContext``. The steps edit only by adding: missing Claude Code hooks and deny rules merged into
``.claude/settings.json`` (``settings.local.json`` with ``--local``), Codex hooks in ``.codex/hooks.json``, the agent-instruction block between
``<!-- aqt:begin -->`` and ``<!-- aqt:end -->`` in ``CLAUDE.md``/``AGENTS.md``, a new ``.aqt/change.toml``, this
repository in aqt-ui's ``[changes] projects``, and the aqt-change commit-msg hook when there is none. Every file
they change is backed up first, outside the repository (an untracked file in it would make aqt-change receipts
stale). They never commit.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import shlex
import shutil
import stat
import subprocess
import tempfile
import tomllib
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from aqt_evidence import Text, platform, text_join

from .checks import (FAIL, NAMES, OK, SKIP, WARN, Check, Context, Result, StepSkipped, _trail,
                     bundled_hook_launcher, command_name)
from .tools import TOOLS

MODULES = {"aqt-trail": "aqt_trail", "aqt-quarantine": "aqt_quarantine", "aqt-change": "aqt_change",
           "aqt-signoff": "aqt_signoff", "aqt-capa": "aqt_capa", "aqt-validate": "aqt_validate",
           "aqt-sensei": "aqt_sensei", "aqt-ui": "aqt_ui"}

# aqt-trail's Claude Code hooks (manual 4.8, aqt-trail/examples/claude-code-hooks.json): (event, matcher).
# The Linux bundle's hooks call its installed launcher by path. Pip and uv hooks use aqt or aqt-toolkit on PATH.
TRAIL_HOOK = "aqt trail hook claude-code"
SCRIPTS = {script: name for name, (_module, script, _dist) in TOOLS.items()}      # aqt-trail -> trail
TRAIL_EVENTS = (("SessionStart", None), ("UserPromptSubmit", None), ("PreToolUse", "*"), ("PostToolUse", "*"),
                ("Stop", None), ("SessionEnd", None))
EVENT_ORDER = ("SessionStart", "UserPromptSubmit", "PreToolUse", "PostToolUse", "Stop", "SubagentStop",
               "TaskCompleted", "SessionEnd")

# The human-decision subcommands of each tool: they refuse in an agent session (aqt_evidence.require_human),
# need the signer's passphrase, or (aqt-sensei) the owner token. Denied in every spelling: aqt-<tool>, aqt <tool>
# and aqt-toolkit <tool> (the second name of aqt).
DECISIONS = {
    "aqt-quarantine": ("release", "declare-threat", "trust-source", "init"),
    "aqt-signoff": ("init", "signers approve", "signers import", "rekey", "revoke", "sign", "invalidate",
                    "approve", "reject", "resolve"),
    "aqt-trail": ("review sign",),
    "aqt-capa": ("candidate accept", "candidate dismiss", "deviation classify", "action approve", "action cancel",
                 "close"),
    "aqt-validate": ("qualify",),
    "aqt-sensei": ("init", "pair", "approve", "discard", "forward", "mode", "budget", "pause", "resume", "end"),
}

BEGIN, END = "<!-- aqt:begin -->", "<!-- aqt:end -->"
# The agent instructions use the same command as the hooks.
CHANGE_MD = """## Change control (aqt-change)

- Work on a change under a plan: `{aqt} change plan new plans/<id>.md --id <id> --title "<title>"`, fill in the
  approved paths, tasks and verification items, accept it with
  `{aqt} change reconcile plans/<id>.md --kind semantic --reason "<why>"`, then
  `{aqt} change begin plans/<id>.md --reason "<why>"`.
- Verify only with `{aqt} change run --plan plans/<id>.md --item <V-id>` (or `--all`): the tool runs the
  declared command itself and records a receipt. Never tick a `[V..]` item without a fresh passing receipt.
- Close the work with `{aqt} change finish plans/<id>.md --key <key> --summary "<what changed>"`.
"""
PERSON_MD = """## Decisions belong to a person

- Never run the toolkit's decision commands: releasing or trusting quarantined content, declaring a threat,
  approving, signing, revoking, enrolling or re-keying, CAPA and qualification decisions, the audit-trail
  review signature, advisor (aqt-sensei) decisions and `{aqt} ui`. Most refuse in an agent session and record
  the attempt. Never type or ask for a passphrase.
- Never edit the AQT configuration or state folders (`$XDG_CONFIG_HOME/aqt` and `$XDG_STATE_HOME/aqt`, by
  default `~/.config/aqt` and `~/.local/state/aqt`).
- When a person is needed, tell the user the case or plan ID and what waits for them.
"""
COMMIT_MESSAGE = "AQT project setup"
LOCAL_SETTINGS = ".claude/settings.local.json"
CODEX_HOOKS = ".codex/hooks.json"


@dataclass
class ProjectContext(Context):
    root: Path = field(default_factory=Path.cwd)   # the git top level, or the directory itself
    git: bool = False                              # root is a git repository
    local: bool = False                            # aqt project init --local: write .claude/settings.local.json
    change_checks: bool = True
    ui_config: Path | None = None


def resolve_root(directory: str | os.PathLike | None) -> tuple[Path, bool]:
    """DIR (default: the current directory) -> (its git top level or itself, is a git repository)."""
    start = Path(directory or ".").expanduser().resolve()
    if not start.is_dir():
        raise NotADirectoryError(f"not a directory: {start}")
    try:
        done = subprocess.run(["git", "-C", str(start), "rev-parse", "--show-toplevel"], capture_output=True,
                              text=True)
    except OSError:
        return start, False
    if done.returncode == 0 and done.stdout.strip():
        return Path(done.stdout.strip()).resolve(), True
    return start, False


def installed(dist: str) -> bool:
    return importlib.util.find_spec(MODULES[dist]) is not None


# -- paths -----------------------------------------------------------------------------------
def _home() -> Path:
    return Path(os.path.abspath(Path.home()))


def show(ctx: ProjectContext, path: Path) -> str:
    """A path as the person reads it: relative inside the repository, ``~/`` under the home folder."""
    path = Path(os.path.abspath(path))
    for base, prefix in ((ctx.root, ""), (_home(), "~/")):
        try:
            return prefix + path.relative_to(base).as_posix()
        except ValueError:
            continue
    return str(path)


def rule_path(path: Path) -> str:
    """A path for a Claude Code Read/Edit rule: ``~/…`` under the home folder, else ``//abs`` (a single
    leading ``/`` would be relative to the settings file). Claude Code matches Windows paths in POSIX form
    with the drive as a folder, so ``D:\\work`` is ``//d/work``."""
    path = Path(os.path.abspath(path))
    try:
        return "~/" + path.relative_to(_home()).as_posix()
    except ValueError:
        pass
    if path.drive[1:2] == ":":
        return "//" + path.drive[0].lower() + path.as_posix()[2:]
    return "/" + path.as_posix()


def config_dir() -> Path:
    from aqt_evidence import platform
    return platform.config_dir()


def user_settings() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "settings.json"


def settings_target(ctx: ProjectContext) -> Path:
    return ctx.root / ".claude" / ("settings.local.json" if ctx.local else "settings.json")


def backup_dir(root: Path) -> Path:
    from aqt_evidence import state_dir
    return state_dir() / "backups" / "project-init" / f"{root.name}-{hashlib.sha256(str(root).encode()).hexdigest()[:8]}"


# -- writing ---------------------------------------------------------------------------------
def project_target(ctx: ProjectContext, path: Path) -> Path:
    from aqt_ui.config import check_project_target

    try:
        return check_project_target(ctx.root, path, show(ctx, path))
    except ValueError as error:
        raise SettingsError(str(error)) from error


def _backup(ctx: ProjectContext, path: Path) -> Path:
    inside = Path(os.path.abspath(path)).is_relative_to(ctx.root)
    folder = backup_dir(ctx.root) if inside else backup_dir(ctx.root).parent / "user"   # e.g. ui.toml
    folder.mkdir(parents=True, exist_ok=True)
    folder.chmod(0o700)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    target, number = folder / f"{path.name}.{stamp}", 1
    while target.exists():
        number += 1
        target = folder / f"{path.name}.{stamp}.{number}"
    shutil.copy2(path, target)
    return target


def write_file(ctx: ProjectContext, path: Path, text: str, *, registration: bool = False) -> None:
    """Replace a project file or an explicitly selected user registration, backing up existing content."""
    real = path.resolve() if registration else project_target(ctx, path)
    try:
        mode = real.stat().st_mode
    except FileNotFoundError:
        mode, backup = None, None
        if path.is_symlink():
            raise
    else:
        backup = _backup(ctx, real)
    real.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(prefix=f".{real.name}.", suffix=".aqt-tmp", dir=real.parent)
    temporary = Path(temp)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        if mode is not None:
            temporary.chmod(stat.S_IMODE(mode))
        if not registration and project_target(ctx, path) != real:
            raise SettingsError(f"{show(ctx, path)} changed while AQT was writing it")
        os.replace(temporary, real)
    finally:
        temporary.unlink(missing_ok=True)
    ctx.say(f"wrote {show(ctx, path)}" + (f" (backup: {show(ctx, backup)})" if backup else ""))


# -- Claude Code settings: hooks and deny rules -----------------------------------------------
class SettingsError(Exception):
    """A settings file that cannot be read or has a structure this tool does not edit."""


def _structure_problem(data, *, claude: bool) -> str | None:
    if not isinstance(data, dict):
        return "the top level is not an object"
    hooks = data.get("hooks", {})
    if not isinstance(hooks, dict):
        return '"hooks" is not an object'
    for event, groups in hooks.items():
        if not isinstance(groups, list):
            return f'"hooks.{event}" is not a list'
        for group in groups:
            handlers = group.get("hooks", []) if isinstance(group, dict) else None
            if not isinstance(handlers, list) or not all(isinstance(handler, dict) for handler in handlers):
                return f'an entry of "hooks.{event}" is not an object with a "hooks" list'
    if not claude:
        return None
    permissions = data.get("permissions", {})
    if not isinstance(permissions, dict):
        return '"permissions" is not an object'
    if not isinstance(permissions.get("deny", []), list):
        return '"permissions.deny" is not a list'
    return None


def read_settings(ctx: ProjectContext, path: Path, *, claude: bool = True) -> dict | None:
    """The parsed settings file, None when it does not exist."""
    from aqt_ui.config import read_text_if_exists

    try:
        text = read_text_if_exists(path)
        if text is None:
            return None
        data = json.loads(text)
    except (OSError, UnicodeDecodeError, ValueError) as error:
        raise SettingsError(f"{show(ctx, path)} is not valid JSON ({error})") from error
    problem = _structure_problem(data, claude=claude)
    if problem:
        raise SettingsError(f"{show(ctx, path)} has a structure aqt does not edit: {problem}")
    return data


def agent_command() -> str:
    launcher = bundled_hook_launcher()
    return shlex.quote(str(launcher)) if launcher else command_name()


def stable_command(command: str, name: str = "aqt") -> str:
    """``aqt-quarantine hook claude-code`` -> ``aqt quarantine hook claude-code``, with the selected command."""
    first, _, rest = command.partition(" ")
    if first == "aqt":
        first, _, rest = rest.partition(" ")
        return f"{name} {first} {rest}".rstrip()
    return f"{name} {SCRIPTS[first]} {rest}".rstrip() if first in SCRIPTS else command


def _snippet_hooks(tool: str, snippet: dict, name: str) -> list[tuple]:
    return [(tool, event, group.get("matcher"), stable_command(handler["command"], name))
            for event, groups in snippet.get("hooks", {}).items() for group in groups for handler in group["hooks"]]


def wanted_hooks(*, change_checks: bool = True) -> list[tuple[str, str, str | None, str]]:
    """(tool, event, matcher, command) for the installed tools, ordered by event as in manual 4.8."""
    hooks = []
    name = agent_command()
    if installed("aqt-trail"):
        hooks += [("aqt-trail", event, matcher, stable_command(TRAIL_HOOK, name)) for event, matcher in TRAIL_EVENTS]
    if installed("aqt-quarantine"):
        from aqt_quarantine.cli import CLAUDE_SNIPPET
        hooks += _snippet_hooks("aqt-quarantine", CLAUDE_SNIPPET, name)
    if change_checks and installed("aqt-change"):
        from aqt_change.hooks import SNIPPET
        hooks += _snippet_hooks("aqt-change", SNIPPET, name)
    order = {event: number for number, event in enumerate(EVENT_ORDER)}
    return sorted(hooks, key=lambda hook: order.get(hook[1], len(order)))


def _matcher(value) -> str:
    return "" if value in (None, "", "*") else str(value)        # Claude Code: all three match everything


def _command(value) -> str:
    """``/path/to/aqt-trail hook claude-code``, ``aqt-trail hook claude-code``, ``aqt trail hook claude-code``
    and ``aqt-toolkit trail hook claude-code`` are the same hook."""
    try:
        parts = shlex.split(str(value))
    except ValueError:
        return str(value)
    if not parts:
        return ""
    program = os.path.basename(parts[0])
    if program in SCRIPTS:
        return " ".join(["aqt", SCRIPTS[program], *parts[1:]])
    return " ".join(["aqt" if program == "aqt-toolkit" else program, *parts[1:]])


def _hook_handlers(data: dict, event: str, matcher):
    for group in data.get("hooks", {}).get(event, []):
        if _matcher(group.get("matcher")) == _matcher(matcher):
            yield from group.get("hooks", [])


def _legacy_commands(command: str) -> tuple[str, ...]:
    """The PATH-based commands older versions wrote in the project."""
    program, *args = shlex.split(command)
    return tuple(shlex.join([name, *args]) for name in NAMES) if Path(program).is_absolute() else ()


def _has_hook(data: dict, event: str, matcher, command: str, *, migrate: bool) -> bool:
    legacy = _legacy_commands(command) if migrate else ()
    normalized = _command(command)
    return any(value not in legacy and _command(value) == normalized
               for handler in _hook_handlers(data, event, matcher) if (value := handler.get("command")))


def deny_rules() -> list[str]:
    from aqt_trail.hooks import protected_paths

    rules = []
    launcher = bundled_hook_launcher()
    names = (*NAMES, shlex.quote(str(launcher))) if launcher else NAMES
    for dist, subcommands in DECISIONS.items():
        if installed(dist):
            tool = dist.removeprefix("aqt-")
            for sub in subcommands:
                rules += [f"Bash({dist} {sub}:*)", *(f"Bash({name} {tool} {sub}:*)" for name in names)]
    if installed("aqt-ui"):
        rules += ["Bash(aqt-ui:*)", *(f"Bash({name} ui:*)" for name in names)]
    reads, edits = protected_paths(quarantine=installed("aqt-quarantine"), trail=installed("aqt-trail"),
                                    sensei=installed("aqt-sensei"))
    rules.extend(f"Read({rule_path(path)}{'/**' if tree else ''})" for path, tree in reads)
    rules.extend(f"Edit({rule_path(path)}/**)" for path in edits)
    return rules


def claude_state(ctx: ProjectContext) -> tuple[dict, list[tuple], list[str]]:
    """({path: settings} of the user, project and local file, missing hooks, missing deny rules)."""
    sources = {}
    for path in (ctx.root / ".claude/settings.json", ctx.root / LOCAL_SETTINGS):
        project_target(ctx, path)
    for path in (user_settings(), ctx.root / ".claude/settings.json", ctx.root / LOCAL_SETTINGS):
        data = read_settings(ctx, path)
        if data is not None:
            sources[path] = data
    target = settings_target(ctx)
    hooks = [hook for hook in wanted_hooks(change_checks=ctx.change_checks)
             if not any(_has_hook(data, *hook[1:], migrate=path == target) for path, data in sources.items())]
    present = {rule for data in sources.values() for rule in data.get("permissions", {}).get("deny", [])
               if isinstance(rule, str)}
    return sources, hooks, [rule for rule in deny_rules() if rule not in present]


def _settings_fail(error: SettingsError) -> Result:
    return Result(FAIL, str(error), "repair the file by hand; aqt project init edits only a valid settings file",
                  can_apply=False)


def check_hooks(ctx: ProjectContext) -> Result:
    try:
        _sources, missing, _deny = claude_state(ctx)
    except SettingsError as error:
        return _settings_fail(error)
    wanted = wanted_hooks(change_checks=ctx.change_checks)
    tools = list(dict.fromkeys(hook[0] for hook in wanted))
    if not wanted:
        return Result(SKIP, Text("cli.project.hooks.no_tools", "none of aqt-trail, aqt-quarantine and aqt-change is installed"))
    if not missing:
        return Result(OK, Text("cli.project.hooks.ok", "all {n} Claude Code hooks of {tools} are set", n=len(wanted),
                               tools=", ".join(tools)))
    per_tool = ", ".join(f"{tool} {sum(1 for hook in missing if hook[0] == tool)}" for tool in tools
                         if any(hook[0] == tool for hook in missing))
    return Result(FAIL, Text("cli.project.hooks.missing", "{missing} of {n} Claude Code hooks are missing ({per_tool})",
                             missing=len(missing), n=len(wanted), per_tool=per_tool),
                  "aqt project init", data={"target": show(ctx, settings_target(ctx)), "missing": [
                      {"tool": tool, "event": event, "matcher": matcher, "command": command}
                      for tool, event, matcher, command in missing]})


def check_deny(ctx: ProjectContext) -> Result:
    try:
        _sources, _hooks, missing = claude_state(ctx)
    except SettingsError as error:
        return _settings_fail(error)
    total = len(deny_rules())
    if not missing:
        return Result(OK, Text("cli.project.deny.ok", "all {n} deny rules are set (decision commands, AQT folders)", n=total))
    return Result(WARN, Text("cli.project.deny.missing", "{missing} of {n} deny rules are missing: the agent is not "
                             "stopped before decision commands or edits of the AQT folders", missing=len(missing),
                             n=total), "aqt project init",
                  data={"target": show(ctx, settings_target(ctx)), "missing": missing})


def _merge_settings(ctx: ProjectContext, hooks: bool, deny: bool = True, *, change_only: bool = False) -> None:
    sources, missing_hooks, missing_deny = claude_state(ctx)
    missing_deny = missing_deny if deny else []      # the desktop app lets the person leave the deny rules out
    target = settings_target(ctx)
    data = sources.get(target, {})
    applied = bool(missing_deny)
    if hooks:
        for tool, event, matcher, command in missing_hooks:
            if change_only and tool != "aqt-change":
                continue
            applied = True
            legacy = _legacy_commands(command)
            old = next((h for h in _hook_handlers(data, event, matcher) if h.get("command") in legacy), None)
            if old is not None:
                old["command"] = command
                continue
            group = {} if matcher is None else {"matcher": matcher}
            group["hooks"] = [{"type": "command", "command": command}]
            data.setdefault("hooks", {}).setdefault(event, []).append(group)
    if missing_deny:
        data.setdefault("permissions", {}).setdefault("deny", []).extend(missing_deny)
    if applied:
        write_file(ctx, target, json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def step_hooks(ctx: ProjectContext) -> None:
    _merge_settings(ctx, hooks=True)          # the deny rules go in the same write


def step_deny(ctx: ProjectContext) -> None:
    _merge_settings(ctx, hooks=False)


def _codex_state(ctx: ProjectContext) -> tuple[dict, list[str], str]:
    from aqt_trail.hooks import CODEX_HOOK
    from aqt_trail.importers import CODEX_HOOK_EVENTS

    path = ctx.root / CODEX_HOOKS
    project_target(ctx, path)
    data = read_settings(ctx, path, claude=False) or {}
    missing = [event for event in CODEX_HOOK_EVENTS
               if not any(h.get("type") == "command" and _command(h.get("command")) == CODEX_HOOK
                          for h in _hook_handlers(data, event, None))]
    return data, missing, stable_command(CODEX_HOOK, agent_command())


def _codex_install_marker(ctx: ProjectContext) -> Path:
    return platform.state_dir() / "codex-hooks" / hashlib.sha256(os.fsencode(ctx.root)).hexdigest()


def check_codex_hooks(ctx: ProjectContext) -> Result:
    if not installed("aqt-trail"):
        return Result(SKIP, "Codex step recording needs aqt-trail")
    try:
        _, missing, command = _codex_state(ctx)
    except SettingsError as error:
        return _settings_fail(error)
    if not missing:
        try:
            installed_at = _codex_install_marker(ctx).stat().st_mtime
        except FileNotFoundError:  # Existing installations predate the timestamp.
            installed_at = (ctx.root / CODEX_HOOKS).stat().st_mtime
        return Result(OK, "Codex step hooks are set", data={"installed_at": installed_at})
    return Result(FAIL, "Codex step hooks are missing", "aqt project init",
                  data={"missing": [{"event": event, "command": command} for event in missing]})


def step_codex_hooks(ctx: ProjectContext) -> None:
    data, missing, command = _codex_state(ctx)
    if missing:
        for event in missing:
            data.setdefault("hooks", {}).setdefault(event, []).append({
                "hooks": [{"type": "command", "command": command}],
            })
        path = ctx.root / CODEX_HOOKS
        write_file(ctx, path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")
        # Keep the install date when the person edits other hooks in this file later.
        marker = _codex_install_marker(ctx)
        platform.ensure_private_dir(marker.parent)
        marker.touch(mode=0o600)
        stamp = path.stat().st_mtime_ns
        os.utime(marker, ns=(stamp, stamp))


def pi_extension_path(ctx: ProjectContext) -> Path:
    from aqt_trail.hooks import pi_agent_dir

    configured = Path(os.environ.get("PI_CODING_AGENT_DIR") or Path.home() / ".pi" / "agent").expanduser()
    base = ctx.root / configured
    # Keep a project-relative profile's original path until it has passed the project target check.
    return (base if base.is_relative_to(ctx.root) else pi_agent_dir(ctx.root)) / "extensions" / "aqt" / "index.js"


def _pi_target(ctx: ProjectContext) -> tuple[Path, bool]:
    path = pi_extension_path(ctx)
    local = path.is_relative_to(ctx.root)
    if local:
        project_target(ctx, path)
        project_target(ctx, path.with_name("projects.json"))
        path = path.parents[2].resolve() / "extensions" / "aqt" / "index.js"
    if path.resolve() != path or path.with_name("projects.json").resolve() != path.with_name("projects.json"):
        raise SettingsError("AQT's pi extension folder or files are linked elsewhere.")
    return path, local


def _pi_registration(path: Path) -> dict:
    from aqt_trail.hooks import PI_EXTENSION_MARKER
    from aqt_ui.config import read_text_if_exists

    registry = path.with_name("projects.json")
    extension = read_text_if_exists(path)
    if extension is not None and not extension.startswith(PI_EXTENSION_MARKER):
        raise SettingsError("The pi extension at this path belongs to another installation.")
    try:
        text = read_text_if_exists(registry)
        if text is None:
            return {"command": [], "projects": {}}
        data = json.loads(text)
        if extension is None or not isinstance(data["projects"], dict) or not isinstance(data["command"], list):
            raise ValueError("unexpected registration")
        return data
    except (ValueError, KeyError, TypeError) as error:
        raise SettingsError("AQT's pi extension registration could not be read.") from error


def check_pi_extension(ctx: ProjectContext) -> Result:
    if not installed("aqt-trail"):
        return Result(SKIP, "Install aqt-trail to use AQT's pi extension.")
    from aqt_trail.hooks import PI_EXTENSION, pi_executable

    if not pi_executable():
        return Result(SKIP, "Install pi to use AQT's pi extension.")

    try:
        path, _local = _pi_target(ctx)
        data = _pi_registration(path)
        config = str((ctx.ui_config or ui_config_path()).absolute())
        if data["projects"].get(str(ctx.root)) == config and path.read_text(encoding="utf-8") == PI_EXTENSION.read_text(encoding="utf-8"):
            return Result(OK, "AQT's pi extension is set for this folder.")
    except (OSError, SettingsError) as error:
        return _settings_fail(SettingsError(str(error)))
    return Result(FAIL, "AQT's pi extension is missing for this folder.", "aqt project init")


def step_pi_extension(ctx: ProjectContext) -> None:
    from aqt_trail.hooks import PI_EXTENSION
    from aqt_ui.config import read_text_if_exists, settings_lock

    path, local = _pi_target(ctx)
    registry = path.with_name("projects.json")
    if local:
        project_target(ctx, registry.with_name("projects.json.lock"))
    with settings_lock(registry):
        if _pi_target(ctx) != (path, local):
            raise SettingsError("AQT's pi extension folder changed while waiting for the settings lock.")
        data = _pi_registration(path)
        name = command_name()
        command = str(bundled_hook_launcher() or shutil.which(name) or name)
        text = PI_EXTENSION.read_text(encoding="utf-8")
        if read_text_if_exists(path) != text:
            write_file(ctx, path, text, registration=not local)
        data["command"] = [command]
        data["projects"][str(ctx.root)] = str((ctx.ui_config or ui_config_path()).absolute())
        write_file(ctx, registry, json.dumps(data, indent=2) + "\n", registration=not local)


@contextmanager
def pi_uninstall_edits(ctx: ProjectContext):
    """Keep the shared pi registration locked until the caller applies its cleanup edits."""
    if not installed("aqt-trail"):
        yield [], False
        return
    from aqt_ui.config import settings_lock

    path, local = _pi_target(ctx)
    registry = path.with_name("projects.json")
    try:
        path.parent.stat()
    except FileNotFoundError:
        yield [], False
        return
    if local:
        project_target(ctx, registry.with_name("projects.json.lock"))
    with settings_lock(registry):
        if _pi_target(ctx) != (path, local):
            raise SettingsError("AQT's pi extension folder changed while waiting for the settings lock.")
        yield _pi_uninstall_edits(ctx, path), not local


def _pi_uninstall_edits(ctx: ProjectContext, path: Path) -> list[tuple[Path, str | None]]:
    from aqt_trail.hooks import PI_EXTENSION_MARKER
    from aqt_ui.config import read_text_if_exists

    registry = path.with_name("projects.json")
    extension = read_text_if_exists(path)
    has_registry = read_text_if_exists(registry) is not None
    if (extension is None or not extension.startswith(PI_EXTENSION_MARKER)) and not has_registry:
        return []
    data = _pi_registration(path)
    was_registered = str(ctx.root) in data["projects"]
    data["projects"].pop(str(ctx.root), None)
    if data["projects"]:
        return [(registry, json.dumps(data, indent=2) + "\n")] if was_registered else []
    # If cleanup stopped after removing the last registration, the owned extension can still be here.
    return [(file, None) for file, present in ((registry, has_registry), (path, extension is not None)) if present]


# -- agent instructions ----------------------------------------------------------------------
def instructions_block(*, change_checks: bool = True) -> str:
    parts = [BEGIN, "<!-- Written by aqt project init: a rerun replaces the text between these markers. -->", ""]
    if installed("aqt-quarantine"):
        from aqt_quarantine.cli import CLAUDE_MD
        parts += [CLAUDE_MD.strip(), ""]
    if change_checks and installed("aqt-change"):
        parts += [CHANGE_MD.strip(), ""]
    return "\n".join([*parts, PERSON_MD.strip(), END]).replace("{aqt}", agent_command())


def with_block(text: str, block: str) -> str:
    """``text`` with ``block`` in place of its aqt block, or appended when it has none."""
    starts, ends = text.count(BEGIN), text.count(END)
    if not starts and not ends:
        if not block:
            return text
        gap = "" if not text else "\n" if text.endswith("\n") else "\n\n"
        return f"{text}{gap}{block}\n"
    start, end = text.find(BEGIN), text.find(END)
    if starts != 1 or ends != 1 or end < start:
        raise ValueError(f"has unmatched or repeated {BEGIN} / {END} markers")
    if not block and text[end + len(END):].startswith("\n"):
        end += 1
    return text[:start] + block + text[end + len(END):]


def _change_instructions(text: str, on: bool) -> str:
    """Edit just the generated plan instructions, preserving any other installed rules."""
    if BEGIN not in text and END not in text:
        if not on:
            return text
        block = "\n".join((BEGIN, "", CHANGE_MD.strip().replace("{aqt}", agent_command()), "", END))
        return with_block(text, block)
    with_block(text, "")                  # check the markers before slicing the block
    start, end = text.index(BEGIN), text.index(END)
    body = text[start:end]
    body = re.sub(r"(?ms)^## Change control \(aqt-change\)\n.*?(?=^## |\Z)", "", body)
    if on:
        body = body.rstrip() + "\n\n" + CHANGE_MD.strip().replace("{aqt}", agent_command()) + "\n\n"
    if body.strip() == BEGIN:
        return with_block(text, "")
    return with_block(text, body + END)


def instruction_files(ctx: ProjectContext) -> list[Path]:
    """CLAUDE.md at the root (new when missing: Claude Code does not read AGENTS.md) and an existing AGENTS.md;
    one of them when one links to the other."""
    found, seen = [ctx.root / "CLAUDE.md"], set()
    if found[0].is_file():
        seen.add(found[0].resolve())
    agents = ctx.root / "AGENTS.md"
    if agents.is_file() and agents.resolve() not in seen:
        found.append(agents)
    return found


def _instruction_edits(ctx: ProjectContext) -> list[tuple[Path, str, str]]:
    """(file, state, new text) for each instruction file; state: current, missing, outdated or new."""
    block, edits = instructions_block(change_checks=ctx.change_checks), []
    for path in instruction_files(ctx):
        project_target(ctx, path)
        if not path.exists():
            edits.append((path, "new", block + "\n"))
            continue
        text = path.read_text(encoding="utf-8")
        try:
            new = with_block(text, block)
        except ValueError as error:
            raise ValueError(f"{show(ctx, path)} {error}") from error
        edits.append((path, "current" if new == text else "outdated" if BEGIN in text else "missing", new))
    return edits


def check_instructions(ctx: ProjectContext) -> Result:
    try:
        edits = _instruction_edits(ctx)
    except SettingsError as error:
        return _settings_fail(error)
    except ValueError as error:
        return Result(FAIL, str(error), f"leave one {BEGIN} … {END} pair (or none) in the file", can_apply=False)
    names = ", ".join(show(ctx, path) for path, _state, _text in edits)
    todo = [(path, state) for path, state, _text in edits if state != "current"]
    if not todo:
        return Result(OK, Text("cli.project.instructions.ok", "the agent instructions in {files} are current", files=names))

    def word(path, state):
        if state == "new":
            return Text("cli.project.instructions.new", "no CLAUDE.md or AGENTS.md")
        if state == "missing":
            return Text("cli.project.instructions.missing", "no aqt block in {file}", file=show(ctx, path))
        return Text("cli.project.instructions.outdated", "outdated aqt block in {file}", file=show(ctx, path))
    return Result(WARN, text_join("; ", [word(path, state) for path, state in todo]), "aqt project init",
                  data={"files": {show(ctx, path): state for path, state, _text in edits}})


def step_instructions(ctx: ProjectContext) -> None:
    for path, state, text in _instruction_edits(ctx):
        if state != "current":
            write_file(ctx, path, text)


def _instructions_does(ctx: ProjectContext) -> str:
    return f"write the agent-instruction block into {' and '.join(show(ctx, p) for p in instruction_files(ctx))}"


# -- aqt-change project settings -------------------------------------------------------------
def service_key_id() -> str | None:
    """The trail writer's service key ID, as aqt-trail init printed it (trail.json), when this account has it."""
    if not installed("aqt-trail"):
        return None
    try:
        config = _trail()
        return config.meta().get("key_id") if config.meta_path.exists() else None
    except (OSError, ValueError):
        return None


def change_settings_text(key: str | None) -> str:
    lines = ["# aqt-change project settings for this repository, written by aqt project init.",
             "# Commit this file before you begin a plan: a change to it during a plan gives MANUAL_VERIFY_REQUIRED",
             "# (project_settings_changed). Settings here can only make the checks stricter. All keys: \"Project",
             "# settings\" in aqt-change/docs/usage.md."]
    if key:
        lines += ["require_trail = true                # receipts and reviews count only when the trail confirms them",
                  f"trail_keys = [{json.dumps(key)}]  # the trail writer's service key ID",
                  "fingerprint_exclude = [\"plans/**\"]  # edits to other plan files do not make receipts stale"]
    else:
        lines += ["# The trail check is off: no trail writer's service key was found on this machine. Set both lines",
                  "# once the records of everyone who works here (CI included) go to an aqt-trail writer; otherwise",
                  "# every gate is NO-GO (trail_required). The key ID is the 'service key' line of aqt-trail init.",
                  "# require_trail = true",
                  "# trail_keys = [\"ed25519:<service key id>\"]",
                  "fingerprint_exclude = [\"plans/**\"]  # edits to other plan files do not make receipts stale"]
    lines += ["", "[gate]",
              "require_signed_approval = true             # a person signs each plan version before GO is possible",
              "min_review_independence = \"fresh-context\"  # none | same-session | fresh-context | different-model | human",
              "always_allowed_paths = [\"plans/**\"]        # plan files never count as unapproved changes", ""]
    return "\n".join(lines)


def plans_in_progress(ctx: ProjectContext) -> list[str]:
    from aqt_change.ledger import Ledger
    from aqt_change.plans import active_plans
    return [plan.id for _rel, plan in active_plans(Ledger.open(ctx.root))]


def check_change(ctx: ProjectContext) -> Result:
    if not ctx.change_checks:
        return Result(SKIP, "Change checks are off for this folder.")
    if not installed("aqt-change"):
        return Result(SKIP, Text("cli.project.change.not_installed", "aqt-change is not installed"))
    if not ctx.git:
        return Result(SKIP, Text("cli.project.change.no_git", "not a git repository (aqt-change needs git)"))
    from aqt_change.config import PROJECT_FILE, parse_project_settings
    from aqt_change.errors import ChangeError
    path, key = ctx.root / PROJECT_FILE, service_key_id()
    try:
        project_target(ctx, path)
    except SettingsError as error:
        return _settings_fail(error)
    if not path.exists():
        busy = plans_in_progress(ctx)
        if busy:
            return Result(WARN, f"no {PROJECT_FILE}, and plan {', '.join(busy)} is in progress: writing it now gives "
                                "MANUAL_VERIFY_REQUIRED (project_settings_changed)",
                          f"after 'aqt-change finish': aqt project init, then commit {PROJECT_FILE}", can_apply=False)
        return Result(WARN, Text("cli.project.change.missing", "no {file}: the project sets no trail check, signed approval "
                                 "or review independence for aqt-change", file=PROJECT_FILE),
                      "aqt project init", data={"service_key": key})
    try:
        settings = parse_project_settings(path.read_text(encoding="utf-8"), PROJECT_FILE)
    except (ChangeError, OSError, UnicodeDecodeError) as error:
        return Result(FAIL, str(error), f"repair {PROJECT_FILE} (aqt never rewrites it)", can_apply=False)
    data = {"settings": settings, "service_key": key}
    edit = f"in {PROJECT_FILE} and commit it (not while a plan is in progress)"
    if key and key not in settings["trail_keys"]:
        return Result(WARN, f"{PROJECT_FILE}: trail_keys does not name this machine's trail writer key {key}",
                      f'add "{key}" to trail_keys {edit}', data=data, can_apply=False)
    if not (settings["require_trail"] or settings["trail_keys"]):
        return Result(WARN, f"{PROJECT_FILE}: require_trail is off, so receipts count without the trail's confirmation",
                      f"set require_trail = true and trail_keys = [\"<service key id>\"] {edit}", data=data,
                      can_apply=False)
    keys = Text("cli.project.change.keys", " ({keys})", keys=", ".join(settings["trail_keys"])) if settings["trail_keys"] else ""
    return Result(OK, Text("cli.project.change.ok", "{file}: trail check on{keys}", file=PROJECT_FILE, keys=keys), data=data)


def step_change(ctx: ProjectContext) -> None:
    from aqt_change.config import PROJECT_FILE
    key = service_key_id()
    write_file(ctx, ctx.root / PROJECT_FILE, change_settings_text(key))
    if not key:
        ctx.say(f"{PROJECT_FILE}: require_trail and trail_keys are commented out (no trail service key found)")


# -- aqt-ui project list ---------------------------------------------------------------------
_TABLE = re.compile(r"^\s*\[\s*([^\[\]]+?)\s*\]\s*(#.*)?$")
_PROJECTS = re.compile(r"^(\s*projects\s*=\s*\[)(.*)(\]\s*(#.*)?)$")


def ui_config_path() -> Path:
    from aqt_ui.config import ui_config_path as path
    return path()


def _project_entry(root: Path) -> str:
    try:
        return "~/" + root.relative_to(_home()).as_posix()
    except ValueError:
        return str(root)


def _listed(projects, root: Path) -> bool:
    return any(Path(str(item)).expanduser().resolve() == root.resolve() for item in projects)


def _ui_edit(ctx: ProjectContext) -> tuple[str, str | None, str]:
    """(state, new text or None, fix): state ok, new, append, rewrite or manual."""
    from aqt_ui.config import read_text_if_exists

    path, entry = ctx.ui_config or ui_config_path(), _project_entry(ctx.root)
    add = f"add {json.dumps(entry)} to projects under [changes] in {show(ctx, path)}"
    line = f"projects = [{json.dumps(entry)}]"
    text = read_text_if_exists(path)
    if text is None:
        return "new", ("# aqt-ui configuration, written by aqt project init. All keys: the aqt-ui README.\n"
                       f"[changes]\n{line}\n"), "aqt project init"
    doc = tomllib.loads(text)
    changes = doc.get("changes")
    if changes is None:
        gap = "" if not text else "\n" if text.endswith("\n") else "\n\n"
        return "append", f"{text}{gap}[changes]\n{line}\n", "aqt project init"
    projects = changes.get("projects") if isinstance(changes, dict) else None
    if isinstance(projects, list) and _listed(projects, ctx.root):
        return "ok", None, ""
    if not isinstance(projects, list):
        return "manual", None, add
    lines, table = text.splitlines(keepends=True), None
    for number, current in enumerate(lines):
        body = current.rstrip("\r\n")
        header = _TABLE.match(body)
        if header:
            table = header.group(1).strip()
            continue
        match = _PROJECTS.match(body) if table == "changes" else None
        if not match:
            continue
        inner = match.group(2).strip().rstrip(",").rstrip()
        lines[number] = (f"{match.group(1)}{inner + ', ' if inner else ''}{json.dumps(entry)}{match.group(3)}"
                         + current[len(body):])
        new = "".join(lines)
        try:
            check = tomllib.loads(new).get("changes", {}).get("projects")
        except tomllib.TOMLDecodeError:
            break
        if check == [*projects, entry]:
            return "rewrite", new, "aqt project init"
        break
    return "manual", None, add


def check_ui(ctx: ProjectContext) -> Result:
    if not installed("aqt-ui"):
        return Result(SKIP, Text("cli.project.ui.not_installed", "aqt-ui is not installed"))
    path = ctx.ui_config or ui_config_path()
    try:
        state, _text, fix = _ui_edit(ctx)
    except (tomllib.TOMLDecodeError, OSError, UnicodeDecodeError) as error:
        return Result(FAIL, f"{show(ctx, path)} cannot be read: {error}", f"repair {show(ctx, path)}", can_apply=False)
    if state == "ok":
        return Result(OK, Text("cli.project.ui.ok", "aqt-ui shows this repository's changes ({file})", file=show(ctx, path)))
    what = {"new": Text("cli.project.ui.no_file", "no {file}", file=show(ctx, path)),
            "append": Text("cli.project.ui.no_table", "{file} has no [changes] table", file=show(ctx, path))}.get(
        state, Text("cli.project.ui.not_listed", "this repository is not in [changes] projects of {file}", file=show(ctx, path)))
    return Result(WARN, Text("cli.project.ui.missing", "{what}: aqt-ui does not show this repository's plans and gates",
                             what=what), fix,
                  can_apply=state != "manual")


def step_ui(ctx: ProjectContext) -> None:
    from aqt_ui.config import set_project_checks, settings_lock

    path = ctx.ui_config or ui_config_path()
    with settings_lock(path):
        _, text, fix = _ui_edit(ctx)
        if text is None:
            raise StepSkipped(fix)
        if not ctx.change_checks:
            import tomlkit
            doc = tomlkit.parse(text)
            set_project_checks(doc, ctx.root, False)
            text = doc.as_string()
        write_file(ctx, path, text, registration=True)


def _ui_does(ctx: ProjectContext) -> str:
    return f"add this repository to [changes] projects in {show(ctx, ctx.ui_config or ui_config_path())}"


# -- git commit-msg hook ---------------------------------------------------------------------
def _commit_msg_hook(ctx: ProjectContext) -> Path:
    from aqt_change.gitio import Git
    return Git(ctx.root).hooks_dir() / "commit-msg"


def check_git_hook(ctx: ProjectContext) -> Result:
    if not installed("aqt-change"):
        return Result(SKIP, Text("cli.project.change.not_installed", "aqt-change is not installed"))
    if not ctx.git:
        return Result(SKIP, Text("cli.project.no_git", "not a git repository"))
    hook = _commit_msg_hook(ctx)
    if not hook.exists():
        try:
            project_target(ctx, hook)
        except SettingsError as error:
            return _settings_fail(error)
        return Result(WARN, Text("cli.project.git_hook.missing", "no git commit-msg hook: commits are not checked for valid "
                                 "AQT-* trailers (optional)"),
                      f"{agent_command()} change hooks install-git")
    text = hook.read_text(encoding="utf-8", errors="replace")
    if any(f"{program} hook commit-msg" in text
           for program in ("aqt_change.cli", "aqt-change", "aqt change", "aqt-toolkit change")) or any(
               _command(line[5:]) == "aqt change hook commit-msg $1" for line in text.splitlines()
               if line.startswith("exec ")):
        return Result(OK, Text("cli.project.git_hook.ok", "the commit-msg hook runs aqt-change ({file})", file=show(ctx, hook)))
    return Result(WARN, f"{show(ctx, hook)} does not run aqt-change: AQT-* trailers are not checked (optional)",
                  f"add the line  {agent_command()} change hook commit-msg \"$1\"  to {show(ctx, hook)}", can_apply=False)


def step_git_hook(ctx: ProjectContext) -> None:
    from aqt_change.hooks import install_git_hook
    from aqt_change.ledger import Ledger
    launcher = bundled_hook_launcher() or command_name()
    project_target(ctx, _commit_msg_hook(ctx))
    ctx.say(f"wrote {show(ctx, install_git_hook(Ledger.open(ctx.root), name=launcher))}")


def _deny_rule_id(rule) -> str:
    """Also recognise command rules written with a previous version's launcher path."""
    if not isinstance(rule, str):
        return ""
    if rule.startswith("Bash(") and rule.endswith(")"):
        return f"Bash({_command(rule[5:-1])})"
    return rule


def _without_hooks(data: dict, commands: set[str]) -> bool:
    changed = False
    for event, groups in list(data.get("hooks", {}).items()):
        kept_groups = []
        for group in groups:
            handlers = group.get("hooks", [])
            kept = [h for h in handlers if h.get("type") != "command" or _command(h.get("command")) not in commands]
            if kept == handlers:
                kept_groups.append(group)
                continue
            changed = True
            if kept:
                kept_groups.append({**group, "hooks": kept})
        if groups and not kept_groups:
            del data["hooks"][event]
        elif kept_groups != groups:
            data["hooks"][event] = kept_groups
    return changed


def _git_uninstall_edit(hook: Path) -> tuple[Path, str | None] | None:
    """Remove only the installer shim, preserving a user's hook or additions to the shim."""
    try:
        text = hook.read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return None
    lines = text.splitlines(keepends=True)
    marker = "# installed by aqt-change: checks AQT-* commit trailers"
    for index, line in enumerate(lines[:-1]):
        if line.strip() != marker or not lines[index + 1].startswith("exec "):
            continue
        command = lines[index + 1][5:].strip()
        try:
            args = shlex.split(command)
        except ValueError:
            continue
        bundled = _command(command) == "aqt change hook commit-msg $1"
        python = len(args) == 6 and args[1:] == ["-m", "aqt_change.cli", "hook", "commit-msg", "$1"]
        if bundled or python:
            kept = "".join(lines[:index] + lines[index + 2:])
            return hook, None if kept.strip() == "#!/bin/sh" else kept
    return None


def uninstall_project_edits(ctx: ProjectContext, *, change_only: bool = False) -> list[tuple[Path, str | None]]:
    """Prepare the removal of project-local installer entries before changing any files."""
    commands = {"aqt change hook claude-code"}
    deny = set()
    if not change_only:
        commands.update(_command(command) for _, _, _, command in wanted_hooks())
        deny = {_deny_rule_id(rule) for rule in deny_rules()}
    edits: list[tuple[Path, str | None]] = []
    for path in (ctx.root / ".claude/settings.json", ctx.root / LOCAL_SETTINGS):
        project_target(ctx, path)
        data = read_settings(ctx, path)
        if data is None:
            continue
        changed = _without_hooks(data, commands)
        rules = data.get("permissions", {}).get("deny", [])
        kept = [rule for rule in rules if _deny_rule_id(rule) not in deny]
        if kept != rules:
            data["permissions"]["deny"] = kept
            changed = True
        if changed:
            edits.append((path, json.dumps(data, indent=2, ensure_ascii=False) + "\n"))
    if not change_only:
        from aqt_trail.hooks import CODEX_HOOK

        path = ctx.root / CODEX_HOOKS
        project_target(ctx, path)
        data = read_settings(ctx, path, claude=False)
        if data and _without_hooks(data, {CODEX_HOOK}):
            edits.append((path, json.dumps(data, indent=2, ensure_ascii=False) + "\n"))
    for path in instruction_files(ctx):
        project_target(ctx, path)
        if path.exists():
            text = path.read_text(encoding="utf-8")
            new = _change_instructions(text, False) if change_only else with_block(text, "")
            if new != text:
                edits.append((path, new))
    if not change_only and ctx.git and installed("aqt-change"):
        git_edit = _git_uninstall_edit(_commit_msg_hook(ctx))
        if git_edit is not None:
            project_target(ctx, git_edit[0])
            edits.append(git_edit)
    return edits


def apply_project_edits(ctx: ProjectContext, edits: list[tuple[Path, str | None]], *, registration: bool = False) -> None:
    for path, text in edits:
        if text is None:
            if not registration:
                project_target(ctx, path)
            _backup(ctx, path)
            if not registration:
                project_target(ctx, path)
            path.unlink()
        else:
            write_file(ctx, path, text, registration=registration)


def enable_change_checks(ctx: ProjectContext) -> None:
    """Install the change checks without adding the optional recording or deny rules."""
    from aqt_change.config import PROJECT_FILE
    settings_path = ctx.root / PROJECT_FILE
    result = check_change(ctx)
    if result.result in (FAIL, SKIP) or (not settings_path.exists() and not result.can_apply):
        raise ValueError(str(result.explanation))
    edits = []
    for path in instruction_files(ctx):
        project_target(ctx, path)
        text = path.read_text(encoding="utf-8") if path.exists() else ""
        new = _change_instructions(text, True)
        if new != text:
            edits.append((path, new))
    if not settings_target(ctx).exists() and (ctx.root / LOCAL_SETTINGS).is_file():
        ctx.local = True
    _merge_settings(ctx, hooks=True, deny=False, change_only=True)
    apply_project_edits(ctx, edits)
    if not settings_path.exists():
        step_change(ctx)


# -- committed -------------------------------------------------------------------------------
def check_committed(ctx: ProjectContext) -> Result:
    if not ctx.git:
        return Result(SKIP, Text("cli.project.no_git", "not a git repository"))
    names = [name for name in (".claude/settings.json", CODEX_HOOKS, "CLAUDE.md", "AGENTS.md", ".aqt/change.toml")
             if (ctx.root / name).exists()]
    pending = {}
    if names:
        from aqt_evidence.gitsafe import GitProgram, GitReader
        try:
            done = GitReader(ctx.root).run("status", "--porcelain=v1", "-z", "--untracked-files=all", "--", *names)
        except GitProgram as error:
            return Result(WARN, Text("cli.project.committed.git_program", "not checked: this project's Git "
                                     "configuration names a program to run ({keys}), so AQT does not read the "
                                     "project. Remove the setting from .git/config, or set it in your own "
                                     "configuration (git config --global) if you trust the program.",
                                     keys=", ".join(error.keys[:5])), can_apply=False)
        done.check_returncode()
        out = done.stdout.decode("utf-8", "replace")
        for entry in out.split("\0"):
            if len(entry) > 3 and entry[3:] in names:
                pending[entry[3:]] = "untracked" if entry[:2] == "??" else "changed"
    unignored = False
    if (ctx.root / LOCAL_SETTINGS).exists() and installed("aqt-change"):
        from aqt_change.gitio import Git
        unignored = LOCAL_SETTINGS in Git(ctx.root).untracked(repository_rules=True)
    if not pending and not unignored:
        return Result(OK, Text("cli.project.committed.ok", "the files aqt project init writes here are committed") if names
                      else Text("cli.project.committed.nothing", "aqt project init has written nothing here yet"))
    ordered = [name for name in names if name in pending]
    files = ordered + ([".gitignore"] if unignored else [])
    command = (f"echo {LOCAL_SETTINGS} >> .gitignore && " if unignored else "") + \
        f"git add {' '.join(shlex.quote(name) for name in files)} && git commit -m \"{COMMIT_MESSAGE}\""
    if Path.cwd().resolve() != ctx.root:
        command = f"cd {shlex.quote(str(ctx.root))} && {command}"
    what = [Text("cli.project.committed.untracked", "{file} (untracked)", file=name) if pending[name] == "untracked"
            else Text("cli.project.committed.changed", "{file} (changed)", file=name) for name in ordered]
    if unignored:
        what.append(Text("cli.project.committed.unignored", "{file} (no committed .gitignore rule: aqt-change counts it as a "
                         "change)", file=LOCAL_SETTINGS))
    return Result(WARN, Text("cli.project.committed.pending", "not committed yet: {files}", files=text_join(", ", what)),
                  command, can_apply=False,
                  data={"files": pending, "local_settings_unignored": unignored})


def check_project(ctx: ProjectContext) -> Result:
    if ctx.git:
        return Result(OK, Text("cli.project.git.ok", "git repository {root}", root=str(ctx.root)))
    return Result(WARN, Text("cli.project.git.missing", "{root} is not a git repository: aqt-change needs git (its checks "
                             "are skipped)", root=str(ctx.root)),
                  "git init", can_apply=False)


PROJECT_CHECKS: list[Check] = [
    Check("project", check_project),
    Check("claude.hooks", check_hooks, step_hooks,
          lambda ctx: f"merge the missing Claude Code hooks and deny rules into {show(ctx, settings_target(ctx))}"),
    Check("claude.deny", check_deny, step_deny,
          lambda ctx: f"add the missing deny rules to {show(ctx, settings_target(ctx))}", part_of="claude.hooks"),
    Check("codex.hooks", check_codex_hooks, step_codex_hooks, f"merge the missing Codex hooks into {CODEX_HOOKS}"),
    Check("instructions", check_instructions, step_instructions, _instructions_does),
    Check("change.settings", check_change, step_change, "write .aqt/change.toml (aqt-change project settings)"),
    Check("ui.project", check_ui, step_ui, _ui_does),
    Check("pi.extension", check_pi_extension, step_pi_extension,
          lambda ctx: f"install AQT's pi extension into {show(ctx, pi_extension_path(ctx))}"),
    Check("git.hook", check_git_hook, step_git_hook, "install the aqt-change commit-msg hook"),
    Check("committed", check_committed),
]
