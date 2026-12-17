"""The CLI and Companion share records for settings and project removal."""

import json
import shutil
import subprocess
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from aqt_cli import project
from aqt_cli.cli import main
from aqt_evidence import AgentContext, generate_key
from aqt_signoff import Signoff, StaticPassphrase, cli as signoff_cli, load_settings
from aqt_ui.config import load_config
from aqt_ui.guard import Mode

from conftest import PASSPHRASE
from test_core_setup import AGENT, core_for, enrol_body, get, post


ITEMS = ["claude.hooks", "claude.deny", "instructions", "change.settings", "ui.project", "git.hook"]
NEW = "a different signing passphrase"
WRONG = "a wrong signing passphrase"


@pytest.fixture
def desk(tmp_path, monkeypatch):
    evidence = tmp_path / "decisions.jsonl"
    monkeypatch.setenv("AQT_SINK", f"file:{evidence}")
    monkeypatch.setattr("aqt_evidence.crypto.SCRYPT_N", 2**10)
    monkeypatch.setattr("aqt_evidence.require_human", lambda: AgentContext(False))
    monkeypatch.setattr("aqt_signoff.core.require_human", lambda **_: AgentContext(False))
    monkeypatch.setattr("aqt_signoff.registry.getpass.getpass", lambda _prompt: PASSPHRASE)
    core = core_for()
    result = post(core, "/api/setup/enrol", enrol_body())
    assert result[0] == 200 and result[1]["counts"], result
    return core, evidence


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "project"
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    return root.resolve()


def records(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def comparable(record):
    return {key: value for key, value in record.items() if key not in ("id", "time")}


def connect(core, repo, **extra):
    result = post(core, "/api/projects/connect", {"path": str(repo), "items": ITEMS, **extra})
    assert result[0] == 200 and result[1]["ok"], result
    return result[1]


def hooks(repo, filename=".claude/settings.json"):
    data = json.loads((repo / filename).read_text())
    return {project._command(h["command"]) for groups in data["hooks"].values()
            for group in groups for h in group["hooks"]}


@pytest.mark.parametrize("route,body", [
    ("/api/settings/quality-module", {"on": True}),
    ("/api/settings/test-mode", {"on": True, "passphrase": PASSPHRASE}),
    ("/api/settings/test-mode", {"on": False}),
    ("/api/projects/connect", {"items": ITEMS, "change_checks": True}),
    ("/api/projects/change-checks", {"on": True}),
    ("/api/projects/change-checks", {"on": False, "reason": "Pause", "passphrase": PASSPHRASE}),
    ("/api/projects/remove", {"reason": "Moved", "passphrase": PASSPHRASE}),
    ("/api/signers/replace-key", {"new_passphrase": NEW, "passphrase": PASSPHRASE}),
])
def test_reshape_mutations_require_a_human(desk, repo, route, body):
    _, evidence = desk
    before = records(evidence)
    for core in (core_for(Mode(False, "read-only", explicit=True)), core_for(parent=AGENT)):
        status, answer = post(core, route, {**body, "path": str(repo), "project": str(repo)})
        assert status == 403 and answer["ok"] is False
        assert any("refused" in line for line in core.log_lines)
        assert PASSPHRASE not in repr(answer) + repr(core.log_lines)
        assert NEW not in repr(answer) + repr(core.log_lines)
    assert all(r["type"] == "signoff.refused" for r in records(evidence)[len(before):])
    assert not project.ui_config_path().exists()
    assert {p.name for p in repo.iterdir()} == {".git"}


@pytest.mark.parametrize("setting,secret", [("quality-module", {}), ("test-mode", {"passphrase": PASSPHRASE})])
def test_switches_write_the_same_records_as_the_command(desk, setting, secret):
    core, evidence = desk
    route = f"/api/settings/{setting}"
    before = records(evidence)
    if secret:
        assert post(core, route, {"on": True})[0] == 400
        status, answer = post(core, route, {"on": True, "passphrase": WRONG})
        assert status == 403 and answer["reason_code"] == "auth_failed"
        assert records(evidence) == before
    for on, args in ((True, secret), (False, {})):
        status, answer = post(core, route, {"on": on, **args})
        assert status == 200 and answer.get("record_id"), answer
    api = records(evidence)[len(before):]
    assert main(["settings", setting, "on"]) == 0
    assert main(["settings", setting, "off"]) == 0
    command = records(evidence)[len(before) + len(api):]
    assert list(map(comparable, api)) == list(map(comparable, command))


def test_a_new_folder_is_off_and_a_listed_legacy_folder_keeps_its_checks(desk, repo, tmp_path):
    core, evidence = desk
    assert connect(core, repo)["change_checks"] is False
    assert get(core, "/api/projects")[1]["projects"][0]["change_checks"] is False
    assert not (repo / ".aqt/change.toml").exists()
    assert "aqt trail hook claude-code" in hooks(repo) and "aqt change hook claude-code" not in hooks(repo)
    assert "## Change control" not in (repo / "CLAUDE.md").read_text()

    legacy = tmp_path / "legacy"
    subprocess.run(["git", "init", "-q", str(legacy)], check=True)
    init = project.ProjectContext(root=legacy.resolve(), git=True, yes=True, say=lambda _: None)
    project.step_ui(init)               # 0.3.x stored only the folder path
    assert [row["change_checks"] for row in get(core, "/api/projects")[1]["projects"]] == [False, True]
    assert connect(core, legacy, change_checks=False)["change_checks"] is True
    assert "aqt change hook claude-code" in hooks(legacy)
    assert "## Change control" in (legacy / "CLAUDE.md").read_text()
    assert not any(r["type"].startswith("ui.change_checks") for r in records(evidence))


def test_change_checks_can_be_enabled_and_disabled_with_a_record(desk, repo):
    core, evidence = desk
    connect(core, repo, change_checks=False)
    route = "/api/projects/change-checks"
    on = {"project": str(repo), "on": True}
    off = {**on, "on": False, "reason": "Pause the checks"}
    assert post(core, route, {**on, "project": str(repo / "missing")})[0] == 409
    starting = len(records(evidence))
    assert post(core, route, on)[0] == 200
    assert "aqt change hook claude-code" in hooks(repo) and "## Change control" in (repo / "CLAUDE.md").read_text()
    assert (repo / ".aqt/change.toml").exists()
    assert get(core, "/api/changes")[1]["projects"]
    before = evidence.read_bytes()
    assert post(core, route, off)[0] == 400
    assert post(core, route, {**off, "passphrase": WRONG})[0] == 403 and evidence.read_bytes() == before
    assert post(core, route, {**off, "passphrase": PASSPHRASE})[0] == 200
    assert "aqt change hook claude-code" not in hooks(repo) and "aqt trail hook claude-code" in hooks(repo)
    assert "## Change control" not in (repo / "CLAUDE.md").read_text()
    assert "## Decisions belong to a person" in (repo / "CLAUDE.md").read_text()
    assert get(core, "/api/changes")[1]["projects"] == []
    assert get(core, "/api/change/0/demo")[0] == 409
    api = records(evidence)[starting:]
    assert main(["project", "change-checks", "on", str(repo)]) == 0
    assert main(["project", "change-checks", "off", str(repo), "--reason", off["reason"]]) == 0
    assert list(map(comparable, records(evidence)[starting + len(api):])) == list(map(comparable, api))


def test_remove_during_a_change_keeps_evidence_and_unrelated_entries(desk, repo, monkeypatch):
    from aqt_change import cli as change_cli

    core, evidence = desk
    monkeypatch.chdir(repo)
    (repo / "AGENTS.md").write_text("# Team notes\n")
    (repo / "CLAUDE.md").write_text("# Project notes\n")
    connect(core, repo, change_checks=True)
    local = repo / ".claude/settings.local.json"
    local.write_text(json.dumps({"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "custom-check"},
                                                                 {"type": "command", "command": "aqt-change hook claude-code"}]}]},
                                 "permissions": {"deny": ["Bash(custom-command:*)", "Bash(aqt signoff sign:*)"]}}))
    marker = repo / ".git/hooks/commit-msg"
    assert marker.exists()
    initial_local = local.read_text()
    assert change_cli.main(["plan", "new", "plans/one.md", "--id", "one", "--title", "Try something"]) == 0
    assert change_cli.main(["begin", "plans/one.md", "--reason", "Start"]) == 0
    saved = {file: file.read_bytes() for file in (repo / ".aqt").rglob("*") if file.is_file()}
    assert saved
    route = "/api/projects/remove"
    body = {"project": str(repo), "reason": "The project moved"}
    before = evidence.read_bytes()
    assert post(core, route, {**body, "passphrase": WRONG})[0] == 403 and evidence.read_bytes() == before
    assert marker.exists() and get(core, "/api/projects")[1]["projects"]
    status, answer = post(core, route, {**body, "passphrase": PASSPHRASE})
    assert status == 200 and answer["unlisted"] is True, answer
    api = records(evidence)[-1]
    assert api["reason"] == body["reason"]
    assert not marker.exists() and not hooks(repo)
    assert hooks(repo, ".claude/settings.local.json") == {"custom-check"}
    assert json.loads(local.read_text())["permissions"]["deny"] == ["Bash(custom-command:*)"]
    assert all("<!-- aqt:" not in (repo / name).read_text() for name in ("CLAUDE.md", "AGENTS.md"))
    assert (repo / "AGENTS.md").read_text().strip() == "# Team notes"
    assert (repo / "CLAUDE.md").read_text().strip() == "# Project notes"
    assert {file: file.read_bytes() for file in (repo / ".aqt").rglob("*") if file.is_file()} == saved
    assert get(core, "/api/projects")[1]["projects"] == []
    assert post(core, route, {**body, "passphrase": PASSPHRASE})[0] == 409

    connect(core, repo, change_checks=True)
    assert marker.exists() and "aqt change hook claude-code" in hooks(repo)
    assert "<!-- aqt:begin -->" in (repo / "AGENTS.md").read_text()
    local.write_text(initial_local)
    assert main(["project", "remove", str(repo), "--reason", body["reason"]]) == 0
    assert comparable(records(evidence)[-1]) == comparable(api)


@pytest.mark.parametrize("removing", [False, True])
def test_unreadable_project_settings_give_a_refusal_in_the_app_and_cli(desk, repo, capsys, removing):
    core, evidence = desk
    connect(core, repo, change_checks=True)
    settings_path = repo / ".claude/settings.json"
    settings_path.write_text("{", encoding="utf-8")
    start = evidence.read_bytes()
    route = "/api/projects/remove" if removing else "/api/projects/change-checks"
    body = {"project": str(repo), "reason": "Finished", "passphrase": PASSPHRASE}
    if not removing:
        body["on"] = False
    status, answer = post(core, route, body)
    assert status == 400 and not answer["ok"], answer
    assert ".claude/settings.json is not valid JSON" in answer["message"]
    if removing:
        assert "Removal is pending" in answer["message"]
        [pending] = get(core, "/api/projects")[1]["pending_removals"]
        assert pending["root"] == str(repo) and pending["steps"][0] == "cleanup"

    command = ["remove"] if removing else ["change-checks", "off"]
    assert main(["project", *command, str(repo), "--reason", body["reason"]]) == 2
    assert answer["message"] in capsys.readouterr().err
    assert evidence.read_bytes() == start and settings_path.read_bytes() == b"{"


@pytest.mark.parametrize("appended", [False, True])
def test_removal_stays_pending_until_its_record_is_confirmed(desk, repo, monkeypatch, appended):
    from aqt_evidence import SinkError
    from aqt_ui.views import settings

    core, evidence = desk
    connect(core, repo, change_checks=True)
    start = len(records(evidence))
    route = "/api/projects/remove"
    body = {"project": str(repo), "reason": "Finished", "passphrase": PASSPHRASE}

    sink = settings.open_sink()

    class LostReply:
        def append(self, record):
            if appended:
                sink.append(record)
            raise SinkError("temporary recording failure")

    with monkeypatch.context() as injection:
        injection.setattr(settings, "open_sink", LostReply)
        assert not post(core, route, body)[1]["ok"]

    assert not hooks(repo)
    assert repo not in load_config(project.ui_config_path()).projects
    reopened = core_for()
    [pending] = get(reopened, "/api/projects")[1]["pending_removals"]
    assert pending["root"] == str(repo) and pending["steps"] == ["record"]
    (repo / "CLAUDE.md").write_text("# Notes after cleanup\n", encoding="utf-8")
    status, answer = post(reopened, route, body)
    assert status == 200 and answer["ok"] and answer["unlisted"], answer
    assert (repo / "CLAUDE.md").read_text(encoding="utf-8") == "# Notes after cleanup\n"
    assert get(reopened, "/api/projects")[1]["pending_removals"] == []
    [record] = records(evidence)[start:]
    assert record["id"] == answer["record_id"] and record["type"] == "ui.project.removed"
    assert ".claude/settings.json" in record["data"]["files"]


@pytest.mark.parametrize("via_cli", [False, True])
def test_removal_finishes_the_original_record_after_the_folder_moves(desk, repo, monkeypatch, via_cli):
    from aqt_evidence import SinkError
    from aqt_ui.views import settings

    core, evidence = desk
    connect(core, repo, change_checks=True)
    start = evidence.read_bytes()
    route = "/api/projects/remove"
    first = {"project": str(repo), "reason": "Original reason", "passphrase": PASSPHRASE}
    attempted = []

    class Unavailable:
        def append(self, record):
            attempted.append(record)
            raise SinkError("temporary recording failure")

    with monkeypatch.context() as injection:
        injection.setattr(settings, "open_sink", Unavailable)
        assert not post(core, route, first)[1]["ok"]

    # Cleanup already finished. Moving the folder out of the way must not block writing the record.
    repo.rename(repo.with_name("moved-project"))
    reopened = core_for()
    [pending] = get(reopened, "/api/projects")[1]["pending_removals"]
    [original] = attempted
    assert pending["steps"] == ["record"]

    def unexpected(*args, **kwargs):
        pytest.fail("a record-only retry must not edit the project or its registration")

    monkeypatch.setattr(project, "pi_uninstall_edits", unexpected)
    monkeypatch.setattr("aqt_ui.views.setup.remove_project", unexpected)
    if via_cli:
        prompts = []

        def unlock(prompt):
            prompts.append(prompt)
            return PASSPHRASE

        monkeypatch.setattr("aqt_signoff.registry.getpass.getpass", unlock)
        assert main(["project", "remove", str(repo)]) == 0
        [prompt] = prompts
        assert original["reason"] in prompt and original["actor"]["display"] in prompt
    else:
        retry = {"project": str(repo), "passphrase": PASSPHRASE, "decision_id": original["id"]}
        status, answer = post(reopened, route, retry)
        assert status == 200 and answer["unlisted"] and answer["record_id"] == original["id"], answer

    assert pending["decision"] == {key: original[key] for key in ("id", "actor", "reason")}
    [record] = map(json.loads, evidence.read_bytes()[len(start):].splitlines())
    assert record == original
    assert get(reopened, "/api/projects")[1]["pending_removals"] == []


def test_repeat_removal_rechecks_files_after_cleanup_stops(desk, repo, monkeypatch):
    core, evidence = desk
    connect(core, repo, change_checks=True)
    start = len(records(evidence))
    route = "/api/projects/remove"
    body = {"project": str(repo), "reason": "Finished", "passphrase": PASSPHRASE}
    replace = project.os.replace

    def refuse_instructions(source, target):
        if target == repo / "CLAUDE.md":
            raise OSError("temporary write failure")
        return replace(source, target)

    with monkeypatch.context() as injection:
        injection.setattr(project.os, "replace", refuse_instructions)
        assert not post(core, route, body)[1]["ok"]
    assert not hooks(repo) and len(records(evidence)) == start
    assert repo in load_config(project.ui_config_path()).projects
    reopened = core_for()
    [pending] = get(reopened, "/api/projects")[1]["pending_removals"]
    assert pending["root"] == str(repo) and pending["steps"] == ["cleanup", "unregister", "record"]
    assert post(reopened, route, {**body, "reason": "A different decision"})[0] == 409

    with (repo / "CLAUDE.md").open("a", encoding="utf-8") as handle:
        handle.write("\n# Notes after first attempt\n")
    status, answer = post(reopened, route, body)
    assert status == 200 and answer["ok"] and answer["unlisted"], answer
    assert (repo / "CLAUDE.md").read_text(encoding="utf-8").strip() == "# Notes after first attempt"
    assert len(list(project.backup_dir(repo).glob("settings.json.*"))) == 1
    [record] = records(evidence)[start:]
    assert {".claude/settings.json", "CLAUDE.md"} <= set(record["data"]["files"])


def test_key_rotation_matches_the_command_and_keeps_old_signatures(desk, tmp_path, monkeypatch):
    core, evidence = desk
    signer = load_settings().signer
    so = Signoff.open(authenticator=StaticPassphrase(PASSPHRASE), require_tty=False, environ={}, chain=[])
    target = tmp_path / "approved.md"
    target.write_text("already approved\n")
    so.sign(so.file_subject(target), "approved", "Already reviewed")
    key_path = so.registry.key_path(signer)
    original = {file: file.read_bytes() for file in
                (evidence, so.settings.registry_path, key_path, key_path.with_suffix(".key.pub"))}
    route = "/api/signers/replace-key"
    assert post(core, route, {"passphrase": WRONG, "new_passphrase": NEW})[0] == 403
    assert all(file.read_bytes() == content for file, content in original.items())

    # Give both callers the same key, clock and statement nonce so even the signatures can be compared.
    fixed_key = tmp_path / "test-replacement.key"
    generate_key(fixed_key, passphrase=NEW.encode())

    def generate(path, *, passphrase):
        assert passphrase == NEW.encode()
        shutil.copyfile(fixed_key, path)
        shutil.copyfile(f"{fixed_key}.pub", f"{path}.pub")

    monkeypatch.setattr("aqt_signoff.core.generate_key", generate)
    monkeypatch.setattr("aqt_signoff.statements.secrets", SimpleNamespace(token_hex=lambda _: "0" * 16))
    now = datetime.now(UTC) + timedelta(seconds=1)
    init = Signoff.__init__

    def fixed_clock(self, *args, **kwargs):
        init(self, *args, **{**kwargs, "clock": lambda: now})

    monkeypatch.setattr(Signoff, "__init__", fixed_clock)

    def freeze_ids():
        ids = iter([f"rec_{n:028x}" for n in range(1, 4)])
        monkeypatch.setattr("aqt_evidence.record.new_id", lambda: next(ids))

    start = len(records(evidence))
    freeze_ids()
    status, response = post(core, route, {"passphrase": PASSPHRASE, "new_passphrase": NEW})
    assert status == 200, response
    api = records(evidence)[start:]
    for file, content in original.items():
        file.write_bytes(content)
    freeze_ids()
    answers = iter([PASSPHRASE, NEW, NEW])
    monkeypatch.setattr("aqt_signoff.registry.getpass.getpass", lambda _prompt: next(answers))
    assert signoff_cli.main(["init", "--id", signer, "--add-key"]) == 0
    assert list(map(comparable, records(evidence)[start:])) == list(map(comparable, api))
    now += timedelta(seconds=1)
    fresh = Signoff.open(authenticator=StaticPassphrase(NEW), require_tty=False, environ={}, chain=[])
    assert fresh.verify_file(target).signatures[0].valid
    assert fresh.unlock(fresh.signer_entry(None), "verify rotation").key_id == response["key_id"]
