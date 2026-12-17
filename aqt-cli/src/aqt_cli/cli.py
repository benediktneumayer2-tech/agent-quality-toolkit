"""``aqt``: one command for the Agent Quality Toolkit.

  aqt status [--json] [--verify]     is everything in order? one verdict, and the fix for each problem
  aqt setup [--yes] [--id ID --name NAME --role ROLE]
                                     first-time setup, step by step; safe to rerun
  aqt project status [DIR] [--json]  what AQT needs in this repository, and the fix for each gap
  aqt project init [DIR] [--yes] [--local] [--change-checks]
                                     set this repository up, with change checks optional; never commits
  aqt project change-checks {on,off} [DIR] [--reason TEXT]
                                     switch change checks for a connected folder
  aqt project remove [DIR] [--reason TEXT]
                                     remove AQT's project integrations and keep the evidence
  aqt settings {quality-module,test-mode} {on,off}
                                     switch a recorded setting
  aqt core --stdio [--read-only]     the core of the AQT desktop app: aqt-ui's API as JSON lines on
                                     stdin and stdout, no network (the same as aqt ui core --stdio)
  aqt open CASE-OR-LINK              show a case in the AQT desktop app: a case id such as
                                     quarantine:Q7SEGGW, or a link aqt://case/<id> or
                                     aqt://change/<project>/<plan>; it only opens the view
  aqt <tool> ARGS...                 run a tool with these arguments: trail, signoff, change, sensei,
                                     quarantine, validate, capa, ui, spec (or evidence), and the
                                     optional egress (outbound checkpoint: agent-quality-toolkit[egress])

The same command is also installed as aqt-toolkit, for systems where another aqt (aqtinstall's)
comes first on PATH: aqt-toolkit status, aqt-toolkit setup, and so on.

Exit codes: 0 ok (warnings allowed), 1 a check failed, 2 usage or runtime error.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path

from . import __version__, project
from .checks import CHECKS, FAIL, Context, StepSkipped, needs_step, run_check, run_checks, verdict
from .tools import TOOLS, run_tool


def _exit(results) -> int:
    return 1 if verdict(results) == FAIL else 0


def print_status(results, say=print, title: str = "aqt status") -> None:
    counts = {kind: sum(1 for r in results if r.result == kind) for kind in ("fail", "warn")}
    detail = ", ".join(f"{n} {'failed' if kind == 'fail' else 'warning(s)'}" for kind, n in counts.items() if n)
    say(f"{title}: {verdict(results).upper()}" + (f" ({detail})" if detail else ""))
    for result in results:
        say(f"  {result.result:<5} {result.id:<15} {result.explanation}")
        if result.fix and result.result != "ok":
            say(f"  {'':<5} {'':<15} fix: {result.fix}")


def cmd_status(args) -> int:
    results = run_checks(Context(verify=args.verify))
    if args.json:
        print(json.dumps({"verdict": verdict(results), "checks": [r.as_dict() for r in results]}, indent=2))
    else:
        print_status(results)
    return _exit(results)


def _capital(text: str) -> str:
    return text[:1].upper() + text[1:]


def apply_steps(ctx: Context, checks, name: str, title: str) -> int:
    """Show what is missing, apply each step (after confirmation unless --yes), then show the status."""
    initial = dict(zip((check.id for check in checks), run_checks(ctx, checks)))
    todo = [check for check in checks if needs_step(check, initial[check.id])]
    listed = [check for check in todo if not any(other.id == check.part_of for other in todo)]
    if listed:
        ctx.say(f"{name}: {len(listed)} step(s) to do")
        for check in listed:
            ctx.say(f"  - {check.describe(ctx)}" + ("  [needs you]" if check.personal else ""))
        if not ctx.yes and not ctx.interactive and any(not check.personal for check in listed):
            ctx.say("no terminal to confirm the steps: they are skipped; rerun with --yes to apply them")
    else:
        ctx.say(f"{name}: nothing to do")
    skipped: set[str] = set()
    for check in checks:
        if check.step is None:
            continue
        result = run_check(ctx, check)      # fresh: an earlier step may have done this one already
        if result.result in ("warn", "fail") and not result.can_apply and result.fix:
            ctx.say(f"{check.id}: yours to do: {result.fix}")
        if not needs_step(check, result):
            continue
        if not check.personal and not ctx.yes:
            if not ctx.interactive:
                if check.part_of not in skipped:      # its step was skipped as part of that one already
                    ctx.say(f"{check.id}: skipped (no terminal; --yes applies it)")
                skipped.add(check.id)
                continue
            if not ctx.confirm(f"{_capital(result.explanation)}. {_capital(check.describe(ctx))}?"):
                ctx.say(f"{check.id}: skipped")
                continue
        try:
            check.step(ctx)
        except StepSkipped as skipped:
            ctx.say(f"{check.id}: skipped: {skipped}")
        except Exception as error:  # noqa: BLE001 - report it and go on with the next step
            ctx.say(f"{check.id}: FAILED: {error}")
        else:
            ctx.say(f"{check.id}: done")
    ctx.say("")
    results = run_checks(ctx, checks)
    print_status(results, ctx.say, title)
    return _exit(results)


def setup(ctx: Context) -> int:
    from aqt_evidence.sink import WriterIdentityError
    from aqt_trail.config import config_dir
    from .checks import _trail, _writer_head

    try:
        config = _trail()
    except (OSError, tomllib.TOMLDecodeError, UnicodeDecodeError) as error:
        ctx.say(f"aqt setup: cannot read {config_dir() / 'trail.toml'}: {error}")
        return 1
    try:
        _writer_head(config)
    except WriterIdentityError as error:
        ctx.say(f"aqt setup: {error}")
        return 1
    return apply_steps(ctx, CHECKS, "aqt setup", "aqt status")


def cmd_setup(args) -> int:
    ctx = Context(yes=args.yes, interactive=sys.stdin.isatty(), signer_id=args.id, name=args.name,
                  role=args.role)
    return setup(ctx)


def project_init(ctx: project.ProjectContext) -> int:
    return apply_steps(ctx, project.PROJECT_CHECKS, "aqt project init", "aqt project status")


def _project_context(args, **kw) -> project.ProjectContext:
    root, git = project.resolve_root(args.dir)
    return project.ProjectContext(root=root, git=git, interactive=sys.stdin.isatty(), **kw)


def cmd_project(args) -> int:
    from aqt_ui.config import check_project_folder, load_config, settings_lock
    from aqt_ui.views import ViewProblem

    if args.project_command in ("change-checks", "remove"):
        from aqt_ui.views import setup

        def mutate():
            path = project.ui_config_path()
            if args.project_command == "remove":
                try:
                    root, _git = project.resolve_root(args.dir)
                except NotADirectoryError:
                    root = Path(args.dir or ".").expanduser().resolve()
                return setup.project_remove(str(root), config_path=path, reason=args.reason)
            ctx = _project_context(args)
            return setup.set_change_checks(str(ctx.root), args.state == "on", config_path=path, reason=args.reason)

        return _settings_command(mutate)
    try:
        if args.project_command == "init":
            check_project_folder(Path(args.dir or ".").expanduser().absolute())
        ctx = _project_context(args)
        path = project.ui_config_path()
        if args.project_command == "init":
            from aqt_ui.views.setup import check_no_pending_removal

            check_project_folder(ctx.root)
            with settings_lock(path):
                check_no_pending_removal(path, ctx.root)
                config = load_config(path, allow_missing=True)
                listed = any(p.resolve() == ctx.root for p in config.projects)
                ctx.change_checks = config.change_checks_on(ctx.root) if listed else args.change_checks
                ctx.yes, ctx.local = args.yes, args.local
                return project_init(ctx)
        if path.exists():
            ctx.change_checks = load_config(path).change_checks_on(ctx.root)
    except (OSError, ValueError, RuntimeError, ViewProblem) as error:
        print(f"aqt project: {error}", file=sys.stderr)
        return 2
    results = run_checks(ctx, project.PROJECT_CHECKS)
    if args.json:
        print(json.dumps({"verdict": verdict(results), "project": str(ctx.root),
                          "checks": [r.as_dict() for r in results]}, indent=2))
    else:
        print_status(results, title="aqt project status")
    return _exit(results)


def _settings_command(call) -> int:
    """Run a human-only settings change, prompting at the terminal only where required."""
    from aqt_evidence import HumanCheckError, SinkError, require_human
    from aqt_ui.views import ViewProblem

    try:
        require_human()
        result = call()
    except (HumanCheckError, ViewProblem, SinkError, OSError, ValueError) as error:
        print(f"aqt: {error}", file=sys.stderr)
        return 2
    if not result["ok"]:
        print(f"aqt: {result['message']}", file=sys.stderr)
        return 2
    if result.get("record_id"):
        print(f"Recorded as {result['record_id']}.")
    return 0


def cmd_settings(args) -> int:
    from aqt_ui.views.settings import set_quality_module
    from aqt_ui.views.trail import TrailView

    on = args.state == "on"
    if args.setting == "quality-module":
        return _settings_command(lambda: set_quality_module(project.ui_config_path(), on))
    return _settings_command(lambda: TrailView().set_test_mode(on))


# what the desktop app opens: a case page or a change page; anything else is refused before it is handed on
CASE = re.compile(r"[A-Za-z0-9._:@+-]{1,200}")
CHANGE = re.compile(r"([0-9]{1,4})/([A-Za-z0-9._-]{1,200})")


def app_link(target: str) -> str | None:
    """``quarantine:Q7SEGGW`` -> ``aqt://case/quarantine:Q7SEGGW``; an ``aqt://`` link as it is; None if neither."""
    link = target if target.startswith("aqt://") else f"aqt://case/{target}"
    kind, _, rest = link[len("aqt://"):].partition("/")
    if kind == "case" and CASE.fullmatch(rest) and not set(rest.split(":")) & {".", ".."}:
        return link
    change = CHANGE.fullmatch(rest) if kind == "change" else None
    return link if change and change.group(2) not in (".", "..") else None


def cmd_open(args) -> int:
    link = app_link(args.target)
    if link is None:
        print(f"aqt open: {args.target!r} is neither a case id (e.g. quarantine:Q7SEGGW) nor a link "
              "aqt://case/<id> or aqt://change/<project>/<plan>", file=sys.stderr)
        return 2
    try:
        if sys.platform == "win32":
            os.startfile(link)          # noqa: S606 - the system's handler for aqt://, the desktop app
            return 0
        done = subprocess.run(["open" if sys.platform == "darwin" else "xdg-open", link], timeout=60)
    except (OSError, subprocess.TimeoutExpired) as error:
        print(f"aqt open: could not open {link}: {error}", file=sys.stderr)
        return 2
    if done.returncode:
        print(f"aqt open: no program opened {link}; is the AQT desktop app installed and registered for aqt:// "
              "links?", file=sys.stderr)
        return 2
    return 0


def build_parser() -> argparse.ArgumentParser:
    prog = "aqt-toolkit" if os.path.basename(sys.argv[0]) == "aqt-toolkit" else "aqt"
    parser = argparse.ArgumentParser(prog=prog, description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--version", action="version",
                        version=f"agent-quality-toolkit {__version__} (commands aqt and aqt-toolkit)")
    sub = parser.add_subparsers(dest="command", metavar="{status,setup,project,settings,core,open,<tool>}")
    p = sub.add_parser("status", help="one verdict for the whole setup, with the fix for each problem")
    p.add_argument("--json", action="store_true", help="machine-readable output")
    p.add_argument("--verify", action="store_true", help="verify the whole trail (slower on large trails)")
    p.set_defaults(func=cmd_status)
    p = sub.add_parser("setup", help="first-time setup, step by step; safe to rerun")
    p.add_argument("--yes", action="store_true",
                   help="apply every step that does not need you without asking (enrolling always asks)")
    p.add_argument("--id", help="your signer ID, e.g. human:alice")
    p.add_argument("--name", help="your printed name")
    p.add_argument("--role", help="your role, e.g. quality-manager or developer")
    p.set_defaults(func=cmd_setup)
    p = sub.add_parser("project", help="show, set up, or remove AQT's integrations for a folder")
    project_sub = p.add_subparsers(dest="project_command", required=True, metavar="{status,init,change-checks,remove}")
    p = project_sub.add_parser("status", help="what is in place in this repository, and the fix for each gap")
    p.add_argument("dir", nargs="?", help="the repository (default: the current directory)")
    p.add_argument("--json", action="store_true", help="machine-readable output")
    p.set_defaults(func=cmd_project)
    p = project_sub.add_parser("init", help="set this repository up, step by step; safe to rerun; never commits")
    p.add_argument("dir", nargs="?", help="the repository (default: the current directory)")
    p.add_argument("--yes", action="store_true", help="apply every step without asking")
    p.add_argument("--local", action="store_true",
                   help="write the Claude Code hooks and deny rules into .claude/settings.local.json")
    p.add_argument("--change-checks", action="store_true", help="turn on change checks for a newly connected folder")
    p.set_defaults(func=cmd_project)
    p = project_sub.add_parser("change-checks", help="turn a connected folder's change checks on or off")
    p.add_argument("state", choices=("on", "off"))
    p.add_argument("dir", nargs="?", help="the folder (default: the current directory)")
    p.add_argument("--reason", help="required when switching change checks off")
    p.set_defaults(func=cmd_project)
    p = project_sub.add_parser("remove", help="remove AQT from a connected folder and keep its evidence")
    p.add_argument("dir", nargs="?", help="the folder (default: the current directory)")
    p.add_argument("--reason", help="required when starting a removal")
    p.set_defaults(func=cmd_project)
    p = sub.add_parser("settings", help="switch a recorded setting")
    p.add_argument("setting", choices=("quality-module", "test-mode"))
    p.add_argument("state", choices=("on", "off"))
    p.set_defaults(func=cmd_settings)
    p = sub.add_parser("open", help="show a case in the AQT desktop app (it only opens the view)")
    p.add_argument("target", help="a case id such as quarantine:Q7SEGGW, or an aqt:// link")
    p.set_defaults(func=cmd_open)
    return parser


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else list(argv)
    if argv and argv[0] in TOOLS:
        return run_tool(argv[0], argv[1:])
    if argv and argv[0] == "core":         # aqt-ui's: aqt core --stdio is aqt-ui core --stdio
        return run_tool("ui", argv)
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exit_:
        return 0 if exit_.code in (0, None) else 2
    if not getattr(args, "func", None):
        parser.print_help()
        return 2
    try:
        return args.func(args)
    except KeyboardInterrupt:
        print("\naqt: interrupted", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
