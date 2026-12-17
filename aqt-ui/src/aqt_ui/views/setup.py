"""Setup and projects for the page: aqt-cli's own checks and steps (``aqt status``, ``aqt setup``,
``aqt project status`` / ``init``) behind the first-run onboarding, Settings and the Projects area.

Nothing here is a second implementation. The checks, their explanations, their fixes and their steps are
aqt-cli's (``checks.CHECKS`` and ``project.PROJECT_CHECKS``); the page shows their results and applies their
steps one at a time. Enrolling a signer is aqt-signoff's ``init_signer``, as ``aqt-signoff init`` runs it, with
the passphrase the person typed instead of a terminal prompt. The core runs its guard before every step that
changes anything (``Core._setup_step`` and ``Core._decide``).

aqt-cli (the ``agent-quality-toolkit`` distribution) is imported lazily: without it these routes answer
"not installed", as a view without its package does.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import unicodedata
from dataclasses import replace
from pathlib import Path
from threading import Lock
from typing import Callable

from aqt_evidence import SinkError, Text, hide_secrets, state_dir

from ..config import (UiConfig, check_project_folder, check_project_target, load_config, read_text_if_exists,
                      remove_project, replace_text, set_project_checks, settings_lock)
from . import Stale, UsageProblem, coded_fields, message, require
from .codex_reporting import reporting
from .trail import TrailIndex

# The machine steps the page may apply (aqt setup's steps without the personal one, enrolling a signer).
MACHINE_STEPS = ("command", "trail.init", "service", "writer", "spool", "signoff.config", "trail.config")
# The project items the preview lists and Connect may apply, in the order aqt project init applies them.
PROJECT_ITEMS = ("claude.hooks", "claude.deny", "codex.hooks", "pi.extension", "instructions", "change.settings", "ui.project", "git.hook")
GERMAN = {"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss", "Ä": "Ae", "Ö": "Oe", "Ü": "Ue"}
WIZARD_STEPS = ("cover", "recorder", "you", "project", "try", "tray")
WIZARD_LOCK = Lock()
GIT_INIT_LOCK = Lock()


def _cli():
    require("aqt_cli", "agent-quality-toolkit")
    from aqt_cli import checks, project
    return checks, project


def _quiet(_text: str) -> None:
    pass


def _check_details(result) -> dict:
    row = result.as_dict()
    row["details"] = {"fix": row.pop("fix")}
    return row


def _row(checks, check, result) -> dict:
    """A check result with any terminal instructions kept in Details."""
    can_host = check.id == "writer" and result.result == checks.FAIL
    row = _check_details(result)
    explanation = result.explanation
    if check.id == "trail.intact":
        if (result.data or {}).get("verified") is False:
            explanation = Text("ui.setup.verify_again", "Choose Verify again to check the full audit trail.")
        elif row["details"]["fix"]:
            explanation = Text("ui.setup.verification_problem", "Choose Verify again to check the audit trail.")
    elif can_host:
        explanation = Text("ui.setup.start_recording", "Choose Start recording to bring the recorder online.")
    elif check.id == "service" and coded_fields("explanation", explanation).get("explanation_code") in (
            "cli.check.service.no_systemd", "cli.check.service.no_launchd"):
        explanation = Text("ui.setup.recorder_in_app", "AQT can run the recorder while the app is open.")
    elif check.id == "signoff.config" and coded_fields("explanation", explanation).get("explanation_code") == (
            "cli.check.signoff.missing"):
        explanation = Text("ui.setup.no_default_signer", "Open setup to choose your signing key.")
    if explanation != result.explanation:
        row["details"]["explanation"] = result.explanation
    row["explanation"] = explanation
    if check.step:
        row["details"]["does"] = check.describe(checks.Context(say=_quiet))
    return {**row, **coded_fields("explanation", explanation),
            "can_apply": (can_host or checks.needs_step(check, result)) and not check.personal,
            "personal": check.personal}


# -- the machine -----------------------------------------------------------------------------------------
def state() -> dict:
    """Is the setup complete enough to use the desk? (a trail and a signer with an active key); cheap."""
    checks, _ = _cli()
    trail = checks.run_check(checks.Context(say=_quiet),
                             next(c for c in checks.CHECKS if c.id == "trail.init")).result == checks.OK
    try:
        _settings, registry = checks._signoff()
        signers = checks._active_signers(registry)
    except Exception:  # noqa: BLE001 - a broken registry shows up in the signer check
        signers = []
    return {"needed": not (trail and signers), "trail": trail, "signer": bool(signers), "signers": signers}


def _wizard_path() -> Path:
    return state_dir() / "ui" / "setup.json"


def _saved_steps() -> list[str] | None:
    try:
        return json.loads(_wizard_path().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None


def recorder_completed() -> bool:
    return "recorder" in (_saved_steps() or ())


def wizard_state(practice_progress: Callable[[], tuple[str | None, bool]], *, connected: bool) -> dict:
    done = _saved_steps()
    if done is None:
        existing = state()
        done = list(WIZARD_STEPS) if not existing["needed"] else ["cover"] if existing["trail"] else []
    if done == ["cover", "recorder"] and state()["signer"]:
        done.append("you")
    if done == ["cover", "recorder", "you"] and connected:
        done.append("project")
    case_id = None
    if done == ["cover", "recorder", "you", "project"]:
        case_id, signed = practice_progress()
        if signed:
            done.append("try")
    step = next((name for name in WIZARD_STEPS if name not in done), "done")
    return {"step": step, "done": done, "resume": step not in ("cover", "done"),
            **({"practice_case": case_id} if step == "try" and case_id else {})}


def wizard_complete(step, practice_progress: Callable[[], tuple[str | None, bool]], *,
                    connected: bool, skip: bool = False) -> dict:
    """Record a completed screen or an explicit choice to skip practice before opening a case."""
    with WIZARD_LOCK:
        current = wizard_state(practice_progress, connected=connected)
        if step in current["done"]:
            return current
        may_skip_practice = step == "try" and skip and not current.get("practice_case")
        if step != current["step"] or not (step in ("cover", "recorder", "project", "tray") or may_skip_practice):
            raise Stale(Text("ui.setup.continue_current", "Return to setup and finish the current step."))
        if step == "recorder":
            from aqt_evidence.sink import WriterIdentityError

            checks, _ = _cli()
            try:
                head = checks._writer_head(checks._trail(), timeout=0.3)
            except WriterIdentityError as error:
                raise Stale(str(error)) from error
            if not head:
                raise Stale(Text("ui.setup.start_recorder", "Choose Continue to set up the recorder first."))
        replace_text(_wizard_path(), json.dumps([*current["done"], step]) + "\n")
        return wizard_state(practice_progress, connected=connected)


def command_info() -> dict:
    """Where the ``aqt`` command is: on PATH, and the one this process runs as (when it is one)."""
    checks, _ = _cli()
    launcher = checks.bundled_hook_launcher()
    own = os.path.abspath(sys.argv[0]) if sys.argv and os.path.basename(sys.argv[0]).split(".")[0] in (
        "aqt", "aqt-toolkit") else None
    return {"on_path": checks.which("aqt"), "this": str(launcher) if launcher else own}


def status() -> dict:
    """``aqt status``: every check with its result, explanation and fix, plus what the onboarding needs."""
    checks, _ = _cli()
    ctx = checks.Context(say=_quiet)
    rows = [_row(checks, check, checks.run_check(ctx, check)) for check in checks.CHECKS]
    try:
        settings, _registry = checks._signoff()
        minimum = settings.passphrase_min_length
    except Exception:  # noqa: BLE001 - shown by the signer check
        minimum = 12
    service = next(row for row in rows if row["id"] == "service")
    return {"verdict": checks.verdict([checks.Result(row["result"], "") for row in rows]), "checks": rows,
            **state(), "passphrase_min": minimum, "service": service["result"] != checks.SKIP or None,
            "command": command_info()}


def apply(check_id: str) -> dict:
    """Apply one machine step of ``aqt setup`` as ``aqt setup --yes`` would, then check again."""
    checks, _ = _cli()
    if check_id not in MACHINE_STEPS:
        raise UsageProblem(f"{check_id or '(none)'} is not a setup step the page can apply")
    check = next(c for c in checks.CHECKS if c.id == check_id)
    said: list[str] = []
    ctx = checks.Context(yes=True, say=said.append)
    applied = checks.needs_step(check, checks.run_check(ctx, check))
    error = _apply(checks, ctx, check)
    result = checks.run_check(ctx, check)
    ok = error is None and (result.result == checks.OK if check_id == "command" else result.result != checks.FAIL)
    explanation = error
    if error and check_id != "command":
        explanation = Text("ui.setup.try_again", "AQT could not finish this step. Choose Try again.")
    return {"ok": ok, "check": _row(checks, check, result), "error": explanation,
            **coded_fields("error", explanation), "details": {"error": error},
            "said": said, "applied": applied and error is None}


def _apply(checks, ctx, check, step: Callable | None = None, *, selected: bool = False) -> str | None:
    """Run the check's step when it needs one; the error in words, or None."""
    result = checks.run_check(ctx, check)
    if not checks.needs_step(check, result):
        if selected and result.result == checks.FAIL:
            return str(result.explanation)
        return None
    try:
        (step or check.step)(ctx)
    except checks.StepSkipped as skipped:
        return f"skipped: {skipped}"
    except Exception as error:  # noqa: BLE001 - reported to the page, as aqt setup reports it
        return message(error) or type(error).__name__
    return None


def ascii_name(name: str) -> str:
    """``Jürgen Müller`` -> ``Juergen Mueller``: the letters an ID can keep."""
    text = "".join(GERMAN.get(char, char) for char in name)
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")


def signer_id(name: str = "", custom: str = "") -> dict:
    """The signer ID for ``name`` (or the ``custom`` one typed under Customise), checked with aqt-signoff's rule
    (``checks.SIGNER_ID``) and against the registry: IDs are never reused."""
    checks, _ = _cli()
    if custom.strip():
        value = checks._signer_id(custom)
    elif name.strip():
        value = checks._suggest_signer_id("human:" + ascii_name(name))
    else:
        value = ""
    valid = bool(value) and bool(checks.SIGNER_ID.match(value))
    taken = False
    if valid:
        try:
            _settings, registry = checks._signoff()
            taken = any(signer.id == value for signer in registry.signers)
        except Exception:  # noqa: BLE001 - the enrolment itself refuses a reused ID
            taken = False
    suggestion = None if valid else checks._suggest_signer_id(ascii_name(value)) if value else None
    return {"id": value, "valid": valid and not taken, "taken": taken, "suggestion": suggestion,
            "rule": "lower case letters, digits, . _ or -, after human:"}


def enrol(*, name: str, role: str, signer: str, passphrase: str, human_check: Callable) -> dict:
    """Create the signer and its key, as ``aqt-signoff init --id --name --role`` does, then write signoff.toml
    with this signer as the default (aqt setup's next step). The passphrase unlocks nothing else and is
    dropped with the request."""
    checks, _ = _cli()
    from .changes import signoff_call
    from .signatures import open_signoff
    value = checks._signer_id(signer)
    if not checks.SIGNER_ID.match(value):
        raise UsageProblem(f"{value or '(empty)'} is not a valid signer ID: lower case letters, digits, . _ or -, "
                           f"for example {checks._suggest_signer_id(ascii_name(value))}")
    if not name.strip() or not role.strip():
        raise UsageProblem("a printed name and a role are needed")
    so = open_signoff(passphrase=passphrase, human_check=human_check)
    stored, refusal = signoff_call(so, lambda: so.init_signer(value, name.strip(), role.strip()))
    if refusal:
        return refusal
    key_id = (stored.get("data") or {}).get("key_id")
    evidence = so.trust().key_evidence(key_id, value) if key_id else None
    counts = bool(evidence and evidence.counts)
    ctx = checks.Context(yes=True, signer_id=value, say=_quiet)
    config = next(c for c in checks.CHECKS if c.id == "signoff.config")
    _apply(checks, ctx, config)
    return {"ok": True, "record_id": stored.get("id"), "time": stored.get("time"), "signer_id": value,
            "key_id": key_id, "counts": counts,
            "message": f"enrolled {value} with key {key_id}" + ("" if counts else
                                                                 "; it counts once another enrolled signer approves it")}


# -- projects ----------------------------------------------------------------------------------------------
def _project_ctx(path: str, say=_quiet, *, config_path: Path | None = None, connecting: bool = False):
    if not str(path or "").strip():
        raise UsageProblem("choose a folder")
    candidate = Path(str(path)).expanduser()
    if not candidate.is_absolute():
        raise UsageProblem("give the folder as a full path, for example ~/code/my-project")
    try:
        if connecting:  # a refused folder is named even where the aqt command is not installed yet
            check_project_folder(candidate)
    except (OSError, ValueError, RuntimeError) as error:
        raise UsageProblem(str(error)) from error
    _checks, project = _cli()
    try:
        root, git = project.resolve_root(candidate)
        if connecting and root != candidate:
            check_project_folder(root)
    except (OSError, ValueError, RuntimeError) as error:
        raise UsageProblem(str(error)) from error
    return project.ProjectContext(root=root, git=git, say=say, yes=True, ui_config=config_path)


def _shown(project, ctx, path: Path) -> str:
    return project.show(ctx, path)


def _preview_text(project, ctx, check_id: str, result) -> tuple[str | None, str]:
    """(the file it writes, what goes into it) for one project item."""
    data = result.data or {}
    if check_id in ("claude.hooks", "codex.hooks"):
        lines = [f"{hook['event']}{' ' + hook['matcher'] if hook.get('matcher') not in (None, '', '*') else ''}: "
                 f"{hook['command']}" for hook in data.get("missing", [])]
        path = project.settings_target(ctx) if check_id == "claude.hooks" else ctx.root / project.CODEX_HOOKS
        return _shown(project, ctx, path), "\n".join(lines)
    if check_id == "claude.deny":
        return _shown(project, ctx, project.settings_target(ctx)), "\n".join(data.get("missing", []))
    if check_id == "pi.extension" and result.result != "skip":
        return _shown(project, ctx, project.pi_extension_path(ctx)), ""
    if check_id == "instructions":
        files = [name for name, state in (data.get("files") or {}).items() if state != "current"]
        return " + ".join(files) or "CLAUDE.md", project.instructions_block(change_checks=ctx.change_checks)
    if check_id == "change.settings":
        return ".aqt/change.toml", project.change_settings_text(project.service_key_id())
    if check_id == "ui.project":
        return _shown(project, ctx, ctx.ui_config or project.ui_config_path()), f"[changes] projects += \"{project._project_entry(ctx.root)}\""
    if check_id == "git.hook":
        try:
            hook = _shown(project, ctx, project._commit_msg_hook(ctx))
        except Exception:  # noqa: BLE001 - no aqt-change or no git: the check says so
            hook = ".git/hooks/commit-msg"
        return hook, f'{project.agent_command()} change hook commit-msg "$1"'
    return None, ""


def _exists(project, ctx, check_id: str) -> bool:
    if check_id in ("claude.hooks", "claude.deny"):
        return project.settings_target(ctx).exists()
    if check_id == "codex.hooks":
        return (ctx.root / project.CODEX_HOOKS).exists()
    if check_id == "pi.extension":
        return project.pi_extension_path(ctx).exists()
    if check_id == "instructions":
        return any(path.exists() for path in project.instruction_files(ctx))
    if check_id == "ui.project":
        return (ctx.ui_config or project.ui_config_path()).exists()
    return False


def _project_rows(checks, project, ctx, *, preview: bool = False) -> list[dict]:
    rows = []
    for check in project.PROJECT_CHECKS:
        candidate = replace(ctx, change_checks=True) if preview and check.id == "change.settings" else ctx
        result = checks.run_check(candidate, check)
        row = _project_row(checks, check, result)
        if check.id in PROJECT_ITEMS:
            row["file"], row["preview"] = _preview_text(project, ctx, check.id, result)
            row["backup"] = row["can_apply"] and _exists(project, ctx, check.id)
        rows.append(row)
    return rows


def _project_row(checks, check, result) -> dict:
    row = _check_details(result)
    explanation = result.explanation
    if check.id == "project" and result.result == checks.WARN:
        row["details"]["explanation"] = explanation
        explanation = Text("ui.project.choose_git_init", "Choose Create a Git repository here to enable change checks.")
    return {**row, "explanation": explanation, **coded_fields("explanation", explanation),
            "can_apply": checks.needs_step(check, result)}


def project_git_init(path, connected) -> dict:
    """Initialize a connected folder, leaving existing worktrees, repositories and Git pointers alone."""
    try:
        root = Path(path).expanduser().resolve() if isinstance(path, str) and path else None
        allowed = root is not None and root.is_dir() and root in {p.resolve() for p in connected}
    except (OSError, RuntimeError, ValueError):
        allowed = False
    if not allowed:
        raise UsageProblem(Text("ui.project.choose_connected", "Choose a connected project folder."))

    # A project launched from another Git process may inherit its repository location.
    git_env = {key: value for key, value in os.environ.items()
               if key not in ("GIT_DIR", "GIT_COMMON_DIR", "GIT_WORK_TREE", "GIT_IMPLICIT_WORK_TREE",
                              "GIT_CEILING_DIRECTORIES")}
    with GIT_INIT_LOCK:
        try:
            args = ["git", "-C", str(root)]
            repo = subprocess.run([*args, "rev-parse", "--git-dir"], env=git_env, capture_output=True,
                                  text=True, timeout=10)
            if repo.returncode == 0:
                return {"ok": True}
            if os.path.lexists(root / ".git"):
                detail = repo.stderr.strip()
            else:
                check_project_target(root, root / ".git", ".git")
                created = subprocess.run([*args, "init"], env=git_env, capture_output=True, text=True, timeout=20)
                if created.returncode == 0:
                    return {"ok": True}
                detail = created.stderr.strip()
        except (OSError, ValueError, subprocess.TimeoutExpired) as error:
            detail = str(error)
        explanation = Text("ui.project.git_init_failed", "AQT could not create the repository. Open Details.")
        return {"ok": False, "message": explanation, **coded_fields("message", explanation), "details": detail}


def _listed(config: UiConfig, root: Path) -> bool:
    return any(p.resolve() == root for p in config.projects)


def _project_config(path: Path) -> UiConfig:
    return load_config(path, allow_missing=True)


def project_preview(path: str, config_path: Path) -> dict:
    """What ``aqt project init DIR`` would write, item by item, without writing anything."""
    ctx = _project_ctx(path, config_path=config_path, connecting=True)
    checks, project = _cli()
    config = _project_config(config_path)
    ctx.change_checks = _listed(config, ctx.root) and config.change_checks_on(ctx.root)
    rows = _project_rows(checks, project, ctx, preview=True)
    return {"root": str(ctx.root), "git": ctx.git, "checks": rows,
            "items": [row for row in rows if row["id"] in PROJECT_ITEMS],
            "backup_dir": project.show(ctx, project.backup_dir(ctx.root)),
            "connected": any(row["id"] == "ui.project" and row["result"] == checks.OK for row in rows)}


def project_connect(path: str, items, *, change_checks: bool, config_path: Path) -> dict:
    """Apply the chosen items of ``aqt project init`` in its order (each changed file is backed up first, nothing
    is committed), then check the project again."""
    chosen = {str(item) for item in items or []} & set(PROJECT_ITEMS)
    if not chosen:
        raise UsageProblem("choose at least one item")
    said: list[str] = []
    ctx = _project_ctx(path, say=said.append, config_path=config_path, connecting=True)
    check_no_pending_removal(config_path, ctx.root)
    checks, project = _cli()
    config = _project_config(config_path)
    connected = _listed(config, ctx.root)
    already_on = connected and config.change_checks_on(ctx.root)
    if change_checks and not already_on and not ctx.git:
        raise Stale("Set up a Git repository in the folder before turning on change checks.")
    ctx.change_checks = already_on or change_checks
    if change_checks:
        chosen.add("change.settings")
    elif not already_on:
        chosen.discard("change.settings")
    # Hooks call the AppImage's launcher by its full path, so agents need no PATH entry: install it before the
    # hooks are written. When that fails, they call aqt from PATH and the command check names the problem.
    if checks.appimage_path() and checks.bundled_hook_launcher() is None:
        try:
            checks.step_command(checks.Context(say=_quiet))
        except checks.StepFailed:
            pass
    errors = {}
    for check in project.PROJECT_CHECKS:
        if check.step is None or check.id not in chosen:
            continue
        step = None
        if check.id == "claude.hooks":       # the hooks, with the deny rules only when those are chosen too
            step = lambda c: project._merge_settings(c, hooks=True, deny="claude.deny" in chosen)  # noqa: E731
        error = _apply(checks, ctx, check, step, selected=True)
        if error:
            errors[check.id] = error
    if connected and not already_on and ctx.change_checks and not errors:
        set_change_checks(str(ctx.root), True, config_path=config_path)
    rows = _project_rows(checks, project, ctx)
    done = [row["id"] for row in rows if row["id"] in chosen and row["result"] == checks.OK and row["id"] not in errors]
    return {"ok": not errors, "root": str(ctx.root), "change_checks": ctx.change_checks,
            "errors": errors, "said": said, "checks": rows, "done": done,
            "backups": sum(1 for line in said if "(backup:" in line),
            "backup_dir": project.show(ctx, project.backup_dir(ctx.root))}


def projects(config: UiConfig, trail: TrailIndex) -> dict:
    """``aqt project status`` of every project listed in ui.toml."""
    checks, project = _cli()
    out = []
    codex_installs = {}
    for index, path in enumerate(config.projects):
        on = config.change_checks_on(path)
        entry = {"index": index, "root": str(path), "change_checks": on}
        if not Path(path).is_dir():
            out.append({**entry, "missing": True, "verdict": checks.FAIL, "checks": []})
            continue
        try:
            ctx = _project_ctx(str(path.resolve()), config_path=config.path)
        except UsageProblem as error:
            out.append({**entry, "missing": True, "verdict": checks.FAIL, "checks": [], "error": str(error)})
            continue
        ctx.change_checks = on
        rows = [_project_row(checks, check, checks.run_check(ctx, check)) for check in project.PROJECT_CHECKS]
        for row in rows:
            if row["id"] == "codex.hooks" and row["result"] == checks.OK:
                codex_installs[ctx.root] = row["data"]["installed_at"]
        out.append({**entry, "root": str(ctx.root), "git": ctx.git, "checks": rows,
                    "verdict": checks.verdict([checks.Result(row["result"], "") for row in rows])})
    statuses = reporting(codex_installs, trail)
    for entry in out:
        entry["codex_reporting"] = statuses.get(Path(entry["root"]), {"state": "not_recorded"})
    path = config.path or project.ui_config_path()
    pending = [{"root": root, "steps": list(REMOVAL_STEPS[REMOVAL_STEPS.index(entry["step"]):]),
                "decision": {key: entry["record"][key] for key in ("id", "actor", "reason")}}
               for root, entry in _pending_removals(path).items()]
    return {"projects": out, "config": str(path), "can_disconnect": True, "pending_removals": pending}


def _connected_context(path, config_path: Path, *, pending=()):
    config = _project_config(config_path)
    try:
        root = Path(path).expanduser().resolve() if isinstance(path, str) and path else None
        if root and (_listed(config, root) or str(root) in pending):
            ctx = _project_ctx(path, config_path=config_path, connecting=True)
        else:
            ctx = None
    except (OSError, ValueError, RuntimeError, UsageProblem):
        ctx = None
    if ctx is None or ctx.root != root:
        raise Stale("The connected folder changed or is no longer available. Open Projects again.")
    return config, ctx


def _reason(reason) -> str:
    if not isinstance(reason, str) or not reason.strip():
        raise UsageProblem("A reason is required.")
    return reason.strip()


def set_change_checks(path, on: bool, *, config_path: Path, reason=None, passphrase: str | None = None) -> dict:
    import tomlkit
    from .settings import authenticate, desk_actor, record_change
    _, project = _cli()
    with settings_lock(config_path):
        config, ctx = _connected_context(path, config_path)
        check_no_pending_removal(config_path, ctx.root)
        before = config.change_checks_on(ctx.root)
        if not on:
            reason = _reason(reason)
            auth = authenticate("turn off change checks", passphrase)
            if not auth["ok"]:
                return auth
            who = auth["actor"]
        else:
            reason = "switched change checks on in AQT"
            who = desk_actor()
        if before == on:
            return {"ok": True, "on": on}
        doc = tomlkit.parse(config_path.read_text(encoding="utf-8"))
        set_project_checks(doc, ctx.root, on)
        try:
            if on:
                project.enable_change_checks(ctx)
            else:
                project.apply_project_edits(ctx, project.uninstall_project_edits(ctx, change_only=True))
            replace_text(config_path.resolve(), doc.as_string())
        except (OSError, ValueError, project.SettingsError) as error:
            raise UsageProblem(str(error)) from error
        action = "on" if on else "off"
        stored = record_change(f"ui.change_checks.{action}", action, who, ctx.root, reason=reason,
                               before={"change_checks": before}, after={"change_checks": on}, project=True)
        return {"ok": True, "on": on, **stored}


REMOVAL_STEPS = ("cleanup", "unregister", "record")


def _removal_file(config_path: Path) -> Path:
    path = config_path.resolve()
    return path.with_name(path.name + ".removals.json")


def _pending_removals(config_path: Path) -> dict:
    text = read_text_if_exists(_removal_file(config_path))
    return {} if text is None else json.loads(text)


def check_no_pending_removal(config_path: Path, root: Path) -> None:
    if str(root) in _pending_removals(config_path):
        raise Stale(Text("ui.project.removal_pending", "Finish removing AQT from this folder first."))


def _absent_folder_awaiting_record(path, removals: dict) -> Path | None:
    if not isinstance(path, str) or not path:
        return None
    try:
        candidate = Path(path).expanduser()
        if not candidate.is_absolute():
            return None
        root = candidate.resolve()
        if removals.get(str(root), {}).get("step") != "record":
            return None
        try:
            root.stat()
        except FileNotFoundError:
            return root
    except (OSError, ValueError, RuntimeError):
        pass  # Let the normal project check handle any problem inspecting the folder.
    return None


def project_remove(path, *, config_path: Path, reason=None, passphrase: str | None = None,
                   decision_id: str | None = None) -> dict:
    from .settings import authenticate, change_record, store_change
    _, project = _cli()
    with settings_lock(config_path):
        removals = _pending_removals(config_path)
        absent = _absent_folder_awaiting_record(path, removals)
        if absent is None:
            config, ctx = _connected_context(path, config_path, pending=removals)
            root = str(ctx.root)
        else:
            ctx = None
            root = str(absent)

        operation = removals.get(root)
        original = operation["record"] if operation is not None else None
        stale = Text("ui.project.removal_decision_changed", "Open Projects again to see the original removal decision.")
        if decision_id is not None and (original is None or original["id"] != decision_id):
            raise Stale(stale)
        purpose = "remove AQT from this folder"
        if original is None:
            reason = _reason(reason)
        else:
            if reason is not None and hide_secrets(_reason(reason)) != original["reason"]:
                raise Stale(stale)
            if passphrase is None:
                actor = original["actor"]
                person = json.dumps(actor.get("display") or actor["id"])
                why = json.dumps(original["reason"])
                purpose = f"finish the removal confirmed by {person} with reason {why}"
        auth = authenticate(purpose, passphrase)
        if not auth["ok"]:
            return auth
        if original is not None and reason is not None and auth["actor"]["id"] != original["actor"]["id"]:
            raise Stale(stale)

        journal = _removal_file(config_path)
        retry = original is not None
        if not retry:
            record = change_record("ui.project.removed", "remove", auth["actor"], ctx.root, reason=reason,
                                   before={"listed": True, "change_checks": config.change_checks_on(ctx.root)},
                                   after={"listed": False}, data={"files": []}, project=True)
            removals[root] = {"step": "cleanup", "record": record}
            replace_text(journal, json.dumps(removals, indent=2) + "\n")
        operation = removals[root]

        def mark(step):
            operation["step"] = step
            replace_text(journal, json.dumps(removals, indent=2) + "\n")

        try:
            # Recompute edits from the current files, even if a previous attempt reached the log step.
            if ctx is not None:
                with project.pi_uninstall_edits(ctx) as (pi_edits, pi_global):
                    edits = project.uninstall_project_edits(ctx)
                    if edits or pi_edits:
                        record = operation["record"]
                        names = hide_secrets([project.show(ctx, file) for file, _ in edits + pi_edits])
                        files = list(dict.fromkeys([*record["data"]["files"], *names]))
                        if files != record["data"]["files"]:
                            operation["record"] = change_record("ui.project.removed", "remove", record["actor"],
                                                                ctx.root, reason=record["reason"], before=record["before"],
                                                                after=record["after"], data={"files": files}, project=True)
                        mark("cleanup")
                    project.apply_project_edits(ctx, edits)
                    project.apply_project_edits(ctx, pi_edits, registration=pi_global)
                    project._codex_install_marker(ctx).unlink(missing_ok=True)
                    if operation["step"] != "record" or _listed(config, ctx.root):
                        mark("unregister")
                    remove_project(config_path, ctx.root)
                    if operation["step"] != "record":
                        mark("record")
            stored = store_change(operation["record"], retry=retry)
            del removals[root]
            replace_text(journal, json.dumps(removals, indent=2) + "\n")
        except project.SettingsError as error:
            raise UsageProblem(Text("ui.project.removal_repair", "Removal is pending. Fix the reported file and try again. {error}",
                                    error=str(error))) from error
        except (OSError, ValueError, SinkError) as error:
            raise UsageProblem(Text("ui.project.removal_incomplete", "Removal is pending. {error}",
                                    error=str(error))) from error
        return {"ok": True, "root": root, "unlisted": True, **stored}
