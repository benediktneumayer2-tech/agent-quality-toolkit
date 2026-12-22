import json
import multiprocessing
import os
import subprocess
import tomllib
from pathlib import Path

import pytest
from aqt_change.config import parse_project_settings
from aqt_evidence import platform

from aqt_cli import project, tools
from aqt_cli.checks import run_checks
from aqt_cli.cli import main, project_init
from aqt_cli.project import ProjectContext, resolve_root
from conftest import by_id

GIT = ["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid"]


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    return root.resolve()


def commit(root, *paths, message="test"):
    subprocess.run(["git", "-C", str(root), "add", *paths], check=True)
    subprocess.run([*GIT, "-C", str(root), "commit", "-q", "--allow-empty", "-m", message], check=True)


def ctx_for(root, **kw):
    kw.setdefault("say", lambda text: None)
    found, git = resolve_root(root)
    return ProjectContext(root=found, git=git, **kw)


def init(root, **kw):
    kw.setdefault("yes", True)
    return project_init(ctx_for(root, **kw))


def status(root, **kw):
    return by_id(run_checks(ctx_for(root, **kw), project.PROJECT_CHECKS))


def settings(root, name="settings.json"):
    return json.loads((root / ".claude" / name).read_text())


def tree(root):
    """Every file in the repository (outside .git) and its bytes."""
    return {path: path.read_bytes() for path in sorted(root.rglob("*")) if path.is_file() and ".git" not in path.parts}


def ui_toml():
    return Path(os.environ["XDG_CONFIG_HOME"]) / "aqt" / "ui.toml"


def backups(root):
    folder = project.backup_dir(root)
    return sorted(folder.iterdir()) if folder.exists() else []


def user_backups(root):
    folder = project.backup_dir(root).parent / "user"
    return sorted(folder.iterdir()) if folder.exists() else []


def _register_after_read(store, root, began, read, release):
    ctx = ctx_for(root)
    reader = "_ui_edit" if store == "ui" else "_pi_registration"
    load = getattr(project, reader)

    def held_read(*args):
        value = load(*args)
        read.set()
        if not release.wait(15):
            raise RuntimeError("timed out waiting to write the test registration")
        return value

    setattr(project, reader, held_read)
    began.set()
    step = project.step_ui if store == "ui" else project.step_pi_extension
    step(ctx)


@pytest.mark.parametrize("store", ["ui", "pi"])
def test_project_registrations_survive_parallel_writers(tmp_path, monkeypatch, store):
    profile = (tmp_path / "pi-profile").resolve()
    monkeypatch.setenv("PI_CODING_AGENT_DIR", str(profile))
    roots = [(tmp_path / name).resolve() for name in ("existing", "first", "second")]
    for root in roots:
        root.mkdir()
    step = project.step_ui if store == "ui" else project.step_pi_extension
    step(ctx_for(roots[0]))
    spawn = multiprocessing.get_context("spawn")
    first_began, first_read, first_write = (spawn.Event() for _ in range(3))
    second_began, second_read, second_write = (spawn.Event() for _ in range(3))
    first = spawn.Process(target=_register_after_read, args=(store, roots[1], first_began, first_read, first_write))
    second = spawn.Process(target=_register_after_read, args=(store, roots[2], second_began, second_read, second_write))
    first.start()
    try:
        assert first_began.wait(10)
        assert first_read.wait(10)
        second.start()
        assert second_began.wait(10)
        second_read.wait(1)  # Without a cross-process lock, both writers now hold the same old list.
        first_write.set()
        first.join(10)
        assert first.exitcode == 0
        second_write.set()
        second.join(10)
        assert second.exitcode == 0
    finally:
        first_write.set()
        second_write.set()
        for process in (first, second):
            if process.pid is not None:
                process.join(2)
                if process.is_alive():
                    process.terminate()
                    process.join(2)
    if store == "ui":
        path = ui_toml()
        found = tomllib.loads(path.read_text(encoding="utf-8"))["changes"]["projects"]
    else:
        path = project.pi_extension_path(ctx_for(roots[0])).with_name("projects.json")
        found = json.loads(path.read_bytes())["projects"]
    assert set(map(Path, found)) == set(roots)
    original = path.read_bytes()
    read_text = Path.read_text

    def unreadable(candidate, *args, **kwargs):
        if candidate == path:
            raise PermissionError("test settings read error")
        return read_text(candidate, *args, **kwargs)

    with monkeypatch.context() as injection:
        injection.setattr(Path, "read_text", unreadable)
        with pytest.raises(PermissionError, match="test settings read error"):
            step(ctx_for(roots[0]))
    assert path.read_bytes() == original


# -- the whole run -----------------------------------------------------------------------------
def test_fresh_repo_init_then_rerun_changes_nothing(repo, monkeypatch):
    which = project.shutil.which
    monkeypatch.setattr(project.shutil, "which", lambda name, *args, **kw: None if Path(name).name == "pi" else which(name, *args, **kw))
    said = []
    assert init(repo, say=said.append) == 0
    assert said[0] == "aqt project init: 6 step(s) to do"
    hooks = json.loads((repo / project.CODEX_HOOKS).read_text())["hooks"]
    assert hooks["PreToolUse"][0]["hooks"] == [{"type": "command", "command": "aqt trail hook codex"}]
    data = settings(repo)
    assert {"command": "aqt trail hook claude-code", "type": "command"} in data["hooks"]["SessionStart"][0]["hooks"]
    assert [group.get("matcher") for group in data["hooks"]["PostToolUse"]] == ["*", "WebFetch|WebSearch|mcp__.*"]
    assert [group["hooks"][0]["command"] for group in data["hooks"]["Stop"]] == [
        "aqt trail hook claude-code", "aqt change hook claude-code"]
    deny = data["permissions"]["deny"]
    for sub in ("release", "trust-source", "declare-threat", "init"):           # every spelling
        assert {f"Bash(aqt-quarantine {sub}:*)", f"Bash(aqt quarantine {sub}:*)",
                f"Bash(aqt-toolkit quarantine {sub}:*)"} <= set(deny)
    assert {"Bash(aqt-signoff signers approve:*)", "Bash(aqt trail review sign:*)", "Bash(aqt-capa close:*)",
            "Bash(aqt validate qualify:*)", "Bash(aqt-toolkit signoff sign:*)", "Bash(aqt-ui:*)", "Bash(aqt ui:*)",
            "Bash(aqt-toolkit ui:*)"} <= set(deny)
    assert not any("aqt-change" in rule or "aqt change" in rule for rule in deny)  # agents run aqt-change
    assert (repo / "CLAUDE.md").read_text() == project.instructions_block() + "\n"
    change = (repo / ".aqt/change.toml").read_text()
    parsed = parse_project_settings(change, ".aqt/change.toml")
    assert parsed["require_trail"] is False and parsed["trail_keys"] == [] and "# require_trail = true" in change
    assert parsed["fingerprint_exclude"] == ["plans/**"] and parsed["gate"] == {
        "require_signed_approval": True, "min_review_independence": "fresh-context", "always_allowed_paths": ["plans/**"]}
    from aqt_ui.config import load_config as ui_config
    assert ui_config().projects == [repo]
    hook = repo / ".git/hooks/commit-msg"
    assert "aqt_change.cli hook commit-msg" in hook.read_text() and os.access(hook, os.X_OK)
    results = status(repo)
    assert {key: r.result for key, r in results.items()} == {
        "project": "ok", "claude.hooks": "ok", "claude.deny": "ok", "codex.hooks": "ok",
        "instructions": "ok", "change.settings": "warn",
        "ui.project": "ok", "pi.extension": "skip", "git.hook": "ok", "committed": "warn"}
    assert results["committed"].fix.endswith(
        f'git add .claude/settings.json {project.CODEX_HOOKS} CLAUDE.md .aqt/change.toml && git commit -m "AQT project setup"')
    assert backups(repo) == []                                    # only new files: nothing to back up

    files = {**tree(repo), ui_toml(): ui_toml().read_bytes(), hook: hook.read_bytes()}
    said.clear()
    assert init(repo, say=said.append) == 0
    assert said[0] == "aqt project init: nothing to do"
    assert {path: path.read_bytes() for path in files} == files and set(tree(repo)) <= set(files)
    assert backups(repo) == []

    commit(repo, ".")
    assert status(repo)["committed"].result == "ok"


def test_a_program_in_the_projects_git_config_is_named_and_not_started(repo):
    init(repo)
    (repo / ".git/run.sh").write_text("echo ran >> .git/ran\n")
    subprocess.run(["git", "-C", str(repo), "config", "core.fsmonitor", "sh .git/run.sh"], check=True)
    result = status(repo)["committed"]
    assert result.result == "warn" and "core.fsmonitor" in result.explanation and not result.can_apply
    assert not (repo / ".git/ran").exists()


def test_status_json_and_exit_codes(repo, capsys):
    assert main(["project", "status", str(repo), "--json"]) == 1           # hooks missing: fail
    report = json.loads(capsys.readouterr().out)
    assert report["verdict"] == "fail" and report["project"] == str(repo)
    assert [c["id"] for c in report["checks"]] == [c.id for c in project.PROJECT_CHECKS]
    hooks = {c["id"]: c for c in report["checks"]}["claude.hooks"]
    assert hooks["result"] == "fail" and hooks["fix"] == "aqt project init" and len(hooks["data"]["missing"]) == 11
    assert not (repo / ".claude").exists()                                  # status is read-only
    assert main(["project", "init", str(repo), "--yes"]) == 0
    capsys.readouterr()
    assert main(["project", "status", str(repo)]) == 0
    assert capsys.readouterr().out.startswith("aqt project status: WARN")
    assert main(["project", "status", str(repo / "missing")]) == 2
    assert main(["project"]) == 2


def test_without_a_terminal_and_without_yes_nothing_is_written(repo):
    said = []
    assert init(repo, yes=False, say=said.append) == 1
    assert "no terminal to confirm the steps: they are skipped; rerun with --yes to apply them" in said
    assert "claude.hooks: skipped (no terminal; --yes applies it)" in said
    assert not any(line.startswith("claude.deny:") for line in said)     # part of claude.hooks: listed once
    assert tree(repo) == {} and not ui_toml().exists()


def test_interactive_answers(repo):
    asked = []

    def answer(question):
        asked.append(question)
        return "y" if question.startswith("No CLAUDE.md") else "n"

    init(repo, yes=False, interactive=True, ask=answer)
    assert asked[0].startswith("11 of 11 Claude Code hooks are missing") and asked[0].endswith(
        "Merge the missing Claude Code hooks and deny rules into .claude/settings.json? [Y/n] ")
    assert asked[1].endswith("Add the missing deny rules to .claude/settings.json? [Y/n] ")   # asked on its own
    assert set(tree(repo)) == {repo / "CLAUDE.md"}


# -- Claude Code settings ----------------------------------------------------------------------
def test_existing_settings_keep_the_users_hooks_keys_order_and_mode(repo):
    path = repo / ".claude/settings.json"
    path.parent.mkdir()
    mine = {"model": "opus", "hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command",
                                                                                     "command": "my-check"}]}]},
            "permissions": {"allow": ["Bash(ls:*)"], "deny": ["Bash(rm:*)"]}, "env": {"A": "1"}}
    original = json.dumps(mine, indent=4).encode()
    path.write_bytes(original)
    path.chmod(0o640)
    assert init(repo) == 0
    data = settings(repo)
    assert list(data) == ["model", "hooks", "permissions", "env"] and data["env"] == {"A": "1"}
    assert data["hooks"]["PreToolUse"][0] == mine["hooks"]["PreToolUse"][0]
    assert data["hooks"]["PreToolUse"][1]["hooks"][0]["command"] == "aqt trail hook claude-code"
    assert data["permissions"]["allow"] == ["Bash(ls:*)"] and data["permissions"]["deny"][0] == "Bash(rm:*)"
    assert path.read_text().endswith("}\n") and (platform.IS_WINDOWS or path.stat().st_mode & 0o777 == 0o640)
    saved = backups(repo)
    assert [p.name.split(".json.")[0] for p in saved] == ["settings"] and saved[0].read_bytes() == original
    assert str(project.backup_dir(repo)).startswith(os.environ["XDG_STATE_HOME"])     # outside the repository
    assert project.backup_dir(repo).name.startswith("repo-")
    assert platform.IS_WINDOWS or saved[0].stat().st_mode & 0o777 == 0o640           # Windows: no POSIX modes


@pytest.mark.parametrize("text", ["{", "[]", '{"hooks": []}', '{"hooks": {"Stop": {}}}', '{"permissions": []}',
                                  '{"permissions": {"deny": "Bash(rm:*)"}}', '{"hooks": {"Stop": ["x"]}}'])
def test_invalid_or_unknown_settings_are_refused(repo, text):
    path = repo / ".claude/settings.json"
    path.parent.mkdir()
    path.write_text(text)
    results = status(repo)
    assert results["claude.hooks"].result == "fail" and not results["claude.hooks"].can_apply
    assert results["claude.deny"].result == "fail"
    assert init(repo) == 1
    assert path.read_text() == text and backups(repo) == []
    assert (repo / "CLAUDE.md").exists()                                # the other steps still run


def test_hooks_and_rules_in_the_user_settings_are_not_duplicated(repo):
    user = Path(os.environ["HOME"]) / ".claude/settings.json"
    user.parent.mkdir()
    trail = {"type": "command", "command": "/opt/aqt/bin/aqt-trail hook claude-code"}   # absolute path counts too
    user.write_text(json.dumps({"hooks": {
        "SessionStart": [{"hooks": [trail]}], "UserPromptSubmit": [{"hooks": [trail]}],
        "PreToolUse": [{"hooks": [trail]}],                                # no matcher is the same as "*"
        "PostToolUse": [{"matcher": "", "hooks": [trail]}], "Stop": [{"hooks": [trail]}],
        "SessionEnd": [{"hooks": [trail]}]}, "permissions": {"deny": ["Bash(aqt-ui:*)"]}}))
    before = user.read_bytes()
    assert init(repo) == 0
    data = settings(repo)
    commands = [handler["command"] for groups in data["hooks"].values() for group in groups for handler in group["hooks"]]
    assert "aqt trail hook claude-code" not in commands and len(commands) == 5      # quarantine 2, change 3
    assert "Bash(aqt-ui:*)" not in data["permissions"]["deny"] and "Bash(aqt ui:*)" in data["permissions"]["deny"]
    assert user.read_bytes() == before
    assert status(repo)["claude.hooks"].result == "ok"


def test_local_writes_settings_local_json_and_asks_for_a_gitignore_rule(repo):
    assert init(repo, local=True) == 0
    assert not (repo / ".claude/settings.json").exists()
    assert len(settings(repo, "settings.local.json")["permissions"]["deny"]) == len(project.deny_rules())
    committed = status(repo)["committed"]
    assert committed.result == "warn" and committed.data["local_settings_unignored"] is True
    assert f"echo .claude/settings.local.json >> .gitignore && git add {project.CODEX_HOOKS} CLAUDE.md .aqt/change.toml .gitignore" in committed.fix
    (repo / ".gitignore").write_text(".claude/settings.local.json\n")
    commit(repo, ".")
    assert status(repo)["committed"].result == "ok" and status(repo)["claude.hooks"].result == "ok"


def test_only_the_installed_tools(repo, monkeypatch):
    real = project.installed
    monkeypatch.setattr(project, "installed", lambda dist: dist not in ("aqt-quarantine", "aqt-sensei") and real(dist))
    assert init(repo) == 0
    data = settings(repo)
    text = json.dumps(data)
    assert "aqt-quarantine" not in text and "aqt quarantine" not in text and "sensei" not in text
    assert "aqt change hook claude-code" in text
    assert "External content" not in (repo / "CLAUDE.md").read_text()


def test_rule_paths_follow_xdg_dirs(tmp_path, monkeypatch):
    home = Path(os.environ["HOME"])
    if platform.IS_LINUX:
        monkeypatch.setenv("XDG_STATE_HOME", str(home / ".local/state"))
        monkeypatch.setenv("XDG_CONFIG_HOME", str(home / ".config"))
    else:                                                          # the system's own AQT folders
        monkeypatch.delenv("XDG_STATE_HOME", raising=False)
        monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
        monkeypatch.setenv("APPDATA", str(home / "AppData" / "Roaming"))       # Windows: under the home, as usual
        monkeypatch.setenv("LOCALAPPDATA", str(home / "AppData" / "Local"))
    from aqt_quarantine.cli import CLAUDE_SNIPPET
    file_rules = [rule for rule in CLAUDE_SNIPPET["permissions"]["deny"] if not rule.startswith("Bash(")]
    assert set(file_rules) <= set(project.deny_rules())          # the defaults: the same rules as aqt-quarantine's
    state = "~/" + platform.state_dir().relative_to(home).as_posix()
    assert state == "~/.local/state/aqt" or not platform.IS_LINUX
    assert f"Read({state}/trail/keys/**)" in project.deny_rules()
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "elsewhere"))
    rules = project.deny_rules()
    base = absolute_rule(tmp_path)
    assert f"Read({base}/elsewhere/aqt/quarantine/**)" in rules and f"Edit({base}/elsewhere/aqt/**)" in rules
    assert f"Read({base}/elsewhere/aqt/trail/keys/**)" in rules
    monkeypatch.setenv("AQT_TRAIL_STATE", str(tmp_path / "trail"))         # a trail outside the AQT state folder
    assert f"Edit({base}/trail/**)" in project.deny_rules()


def absolute_rule(path: Path) -> str:
    """Claude Code's spelling of an absolute path in a rule: ``//abs``; on Windows ``//c/Users/…`` (the drive
    letter as a folder, as Claude Code normalises Windows paths)."""
    if os.name == "nt":
        return "//" + path.drive[0].lower() + path.as_posix()[2:]
    return "/" + path.as_posix()


# -- agent instructions ------------------------------------------------------------------------
def test_block_appended_replaced_and_both_files(repo):
    (repo / "CLAUDE.md").write_text("# My project\n\nKeep this.")
    (repo / "AGENTS.md").write_text(f"Intro\n\n{project.BEGIN}\nold text\n{project.END}\n\nTail\n")
    assert init(repo) == 0
    block = project.instructions_block()
    assert (repo / "CLAUDE.md").read_text() == f"# My project\n\nKeep this.\n\n{block}\n"
    assert (repo / "AGENTS.md").read_text() == f"Intro\n\n{block}\n\nTail\n"
    assert sorted(p.name.split(".md.")[0] for p in backups(repo)) == ["AGENTS", "CLAUDE"]
    assert status(repo)["instructions"].result == "ok"


def test_only_agents_md_also_gets_a_new_claude_md(repo):
    (repo / "AGENTS.md").write_text("Rules\n")
    assert init(repo) == 0
    block = project.instructions_block()
    assert (repo / "AGENTS.md").read_text() == f"Rules\n\n{block}\n"
    assert (repo / "CLAUDE.md").read_text() == f"{block}\n"          # Claude Code does not read AGENTS.md


def test_linked_claude_md_is_edited_once_and_stays_a_link(repo):
    (repo / "AGENTS.md").write_text("Rules\n")
    (repo / "CLAUDE.md").symlink_to("AGENTS.md")
    assert init(repo) == 0
    assert (repo / "CLAUDE.md").is_symlink() and (repo / "AGENTS.md").read_text().count(project.BEGIN) == 1


def test_broken_markers_are_refused(repo):
    (repo / "CLAUDE.md").write_text(f"{project.BEGIN}\nno end\n")
    assert status(repo)["instructions"].result == "fail"
    init(repo)
    assert (repo / "CLAUDE.md").read_text() == f"{project.BEGIN}\nno end\n"


# -- aqt-change project settings ---------------------------------------------------------------
def test_change_settings_with_a_known_service_key(repo):
    from aqt_trail.config import load_config
    from aqt_trail.state import init_state
    config = load_config()
    init_state(config, log_id="trail_test")
    key = config.meta()["key_id"]
    assert init(repo) == 0
    parsed = parse_project_settings((repo / ".aqt/change.toml").read_text(), "x")
    assert parsed["require_trail"] is True and parsed["trail_keys"] == [key]
    assert status(repo)["change.settings"].result == "ok"


def test_existing_change_settings_are_never_rewritten(repo):
    from aqt_trail.config import load_config
    from aqt_trail.state import init_state
    path = repo / ".aqt/change.toml"
    path.parent.mkdir()
    path.write_text('trail_keys = ["ed25519:0123456789abcdef"]\n')
    assert status(repo)["change.settings"].result == "ok"
    init_state(load_config(), log_id="trail_test")             # now this machine's writer has another key
    result = status(repo)["change.settings"]
    assert result.result == "warn" and "does not name this machine's trail writer key" in result.explanation
    path.write_text("require_trail = 1\n")
    assert status(repo)["change.settings"].result == "fail"
    init(repo)
    assert path.read_text() == "require_trail = 1\n"


def test_no_change_settings_while_a_plan_is_in_progress(repo, monkeypatch):
    commit(repo)
    monkeypatch.chdir(repo)
    assert tools.run_tool("change", ["plan", "new", "plans/s01.md", "--id", "s01", "--title", "Demo"]) == 0
    assert tools.run_tool("change", ["begin", "plans/s01.md", "--reason", "start"]) == 0
    result = status(repo)["change.settings"]
    assert result.result == "warn" and "plan s01 is in progress" in result.explanation and not result.can_apply
    init(repo)
    assert not (repo / ".aqt/change.toml").exists()


# -- aqt-ui ------------------------------------------------------------------------------------
def test_ui_toml_append_rewrite_listed_and_other_shapes(repo, tmp_path):
    from aqt_ui.config import load_config as ui_config
    path = ui_toml()
    path.parent.mkdir(parents=True)
    path.write_text("port = 41377")
    init(repo)
    q = lambda path: json.dumps(str(path))       # a TOML string (backslashes escaped on Windows)  # noqa: E731
    assert path.read_text() == f'port = 41377\n\n[changes]\nprojects = [{q(repo)}]\n'
    other = tmp_path / "other"
    path.write_text(f'port = 1\n\n[changes]\nprojects = [{q(other)}, ]  # mine\n\n[x]\ny = 2\n')
    init(repo)
    assert path.read_text() == f'port = 1\n\n[changes]\nprojects = [{q(other)}, {q(repo)}]  # mine\n\n[x]\ny = 2\n'
    assert ui_config().projects == [other, repo] and len(user_backups(repo)) == 2 and backups(repo) == []
    assert status(repo)["ui.project"].result == "ok"
    path.write_text(f'[changes]\nprojects = [\n  {q(other)},\n]\n')
    result = status(repo)["ui.project"]
    assert result.result == "warn" and not result.can_apply and result.fix.startswith(f'add {q(repo)} to projects')
    path.write_text("[changes\n")
    assert status(repo)["ui.project"].result == "fail"


def test_home_relative_ui_entry_counts(repo, monkeypatch):
    monkeypatch.setenv("HOME", str(repo.parent))
    monkeypatch.setenv("USERPROFILE", str(repo.parent))          # Windows' home
    ui = ui_toml()
    ui.parent.mkdir(parents=True)
    ui.write_text('[changes]\nprojects = ["~/repo"]\n')
    assert status(repo)["ui.project"].result == "ok"


# -- git ---------------------------------------------------------------------------------------
def test_an_existing_commit_msg_hook_is_kept(repo):
    hook = repo / ".git/hooks/commit-msg"
    hook.write_text("#!/bin/sh\nexit 0\n")
    result = status(repo)["git.hook"]
    assert result.result == "warn" and not result.can_apply and 'aqt change hook commit-msg "$1"' in result.fix
    init(repo)
    assert hook.read_text() == "#!/bin/sh\nexit 0\n"


def test_not_a_git_repository(tmp_path):
    folder = tmp_path / "plain"
    folder.mkdir()
    results = status(folder)
    assert results["project"].result == "warn" and "aqt-change needs git" in results["project"].explanation
    assert {results[key].result for key in ("change.settings", "git.hook", "committed")} == {"skip"}
    assert init(folder) == 0                                     # warnings only: the other steps still work
    assert (folder / ".claude/settings.json").exists() and (folder / "CLAUDE.md").exists()
    assert not (folder / ".aqt").exists()


# -- stable hook commands ------------------------------------------------------------------------------
def test_hooks_call_the_stable_aqt_command_and_older_spellings_count(repo):
    path = repo / ".claude/settings.json"
    path.parent.mkdir()
    old = {"type": "command", "command": "aqt-quarantine hook claude-code"}     # written by an older aqt
    path.write_text(json.dumps({"hooks": {"UserPromptSubmit": [{"hooks": [old]}]}}))
    assert init(repo) == 0
    data = settings(repo)
    commands = [handler["command"] for groups in data["hooks"].values() for group in groups for handler in group["hooks"]]
    assert all(command.startswith("aqt ") for command in commands if command != old["command"])
    assert commands.count("aqt-quarantine hook claude-code") == 1                  # kept, not doubled
    assert "aqt quarantine hook claude-code" in commands                           # the other event's hook
    assert [g["hooks"][0]["command"] for g in data["hooks"]["UserPromptSubmit"]].count(old["command"]) == 1
    assert not any("quarantine" in g["hooks"][0]["command"] and g["hooks"][0]["command"] != old["command"]
                   for g in data["hooks"]["UserPromptSubmit"])
    assert project.stable_command("aqt-change hook claude-code") == "aqt change hook claude-code"
    assert project._command("/opt/x/aqt-toolkit trail hook claude-code") == "aqt trail hook claude-code"
    assert project._command("aqt-trail hook claude-code") == project._command("aqt trail hook claude-code")


def test_git_hook_from_the_frozen_runtime_calls_aqt_change(repo, monkeypatch):
    monkeypatch.setattr("sys.frozen", True, raising=False)
    assert init(repo) == 0
    text = (repo / ".git/hooks/commit-msg").read_text()
    assert 'exec aqt change hook commit-msg "$1"' in text
    assert status(repo)["git.hook"].result == "ok"


# -- the commands that the agent instructions name ---------------------------------------------------
def test_instruction_block_names_aqt_commands_and_a_rerun_replaces_an_older_block(repo):
    old = (f"{project.BEGIN}\n## Change control (aqt-change)\n\n- Verify only with `aqt-change run --plan "
           f"plans/<id>.md --item <V-id>`.\n{project.END}")
    (repo / "CLAUDE.md").write_text(f"# My project\n\nMy own rule.\n\n{old}\n\nAfter the block.\n")
    assert status(repo)["instructions"].result == "warn"                  # outdated: a rerun replaces it
    assert init(repo) == 0
    text = (repo / "CLAUDE.md").read_text()
    assert text.startswith("# My project\n\nMy own rule.\n") and text.endswith("After the block.\n")
    assert text.count(project.BEGIN) == 1 and project.instructions_block() in text and old not in text
    for sub in ("plan new", "reconcile", "begin", "run --plan", "finish"):
        assert f"`aqt change {sub} " in text
    assert "aqt-change " not in text.replace("(aqt-change)", "") and "`aqt ui`" in text
    assert status(repo)["instructions"].result == "ok"


def test_instruction_block_names_aqt_toolkit_where_another_aqt_comes_first(repo, tmp_path, monkeypatch):
    from test_desktop import fake_aqt
    other = fake_aqt(tmp_path / "aqtinstall", version="aqtinstall(aqt) v3.1.21")      # a .CMD on Windows
    assert init(repo) == 0
    monkeypatch.setenv("PATH", f"{other.parent}{os.pathsep}{os.environ['PATH']}")
    assert status(repo)["instructions"].result == "warn"                  # the name changed: a rerun rewrites it
    assert init(repo) == 0
    text = (repo / "CLAUDE.md").read_text()
    assert "`aqt-toolkit change finish " in text and "`aqt change " not in text and "`aqt-toolkit ui`" in text
