import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from aqt_trail import hooks
from aqt_trail.client import locked_spool
from aqt_trail.importers import hook_payload


def test_pi_extension_reports_nested_refused_and_user_calls_and_fails_open(tmp_path):
    node = shutil.which("node")
    if node is None:
        pytest.skip("pi extension test needs Node.js")
    major = int(subprocess.check_output([node, "-p", "process.versions.node.split('.')[0]"], text=True))
    if major < 22:
        pytest.skip("pi extension test needs Node.js 22 or later")
    test = Path(__file__).with_name("pi_extension.mjs")
    result = subprocess.run([node, str(test), str(hooks.PI_EXTENSION), str(tmp_path / "events.jsonl"), str(tmp_path)],
                            capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stderr


def test_pi_refusal_matches_paths_by_scope_and_bash_by_text(tmp_path, monkeypatch):
    config = tmp_path / "configuration"
    keys = tmp_path / "keys"
    token = tmp_path / "token"
    monkeypatch.setattr(hooks, "protected_paths", lambda **_: ([(keys, True), (token, False)], [config]))

    def policy(tool, **args):
        return hooks.pi_refusal({"cwd": str(tmp_path), "tool_name": tool, "tool_input": args})

    assert policy("read", path="@keys/inside") == hooks.REFUSED
    assert policy("read", path="safe/../token") == hooks.REFUSED
    assert not policy("read", path="keys-alike")
    assert not policy("read", path="token-neighbour")
    assert policy("edit", path=str(config / "settings")) == hooks.REFUSED
    assert policy("write", path=str(config / "settings")) == hooks.REFUSED
    assert not policy("write", path=str(tmp_path / "safe" / "configuration"))
    assert policy("bash", command=f"cat '{keys}/inside'") == hooks.REFUSED
    assert not policy("bash", command="echo harmless")


@pytest.mark.parametrize(("duration", "expected"), [(0.5, "0.5"), (12, 12)])
def test_pi_hook_records_tool_duration(duration, expected):
    event = {"harness": "pi", "hook_event_name": "PostToolUse", "session_id": "pi-session",
             "tool_name": "read", "tool_use_id": "call", "duration_ms": duration}
    records, refusal = hooks.hook_records(event, json.dumps(event).encode(), excerpt_chars=0)
    assert refusal is None
    [record] = records
    assert record["data"]["tool"]["duration_ms"] == expected


def test_pi_result_refusal_uses_the_trail_spool(env, tmp_path):
    from aqt_trail.config import spool_path

    event = {"harness": "pi", "hook_event_name": "PostToolUse", "session_id": "pi-session", "cwd": str(tmp_path),
             "tool_name": "read", "tool_use_id": "child", "parent_tool_call_id": "parent", "refused": True,
             "tool_response": {"is_error": True, "result": "refused"}}
    subprocess.run([sys.executable, "-m", "aqt_trail.cli", "hook", "pi"], input=json.dumps(event), text=True,
                   check=True, capture_output=True, timeout=10)
    with locked_spool() as (entries, _):
        [record] = entries
        assert record["action"] == "tool.refused"
        assert record["data"]["source"]["format"] == "pi-hook"
        assert record["data"]["tool"]["parent_call_id"] == "parent"
    assert spool_path().is_file()
    assert hook_payload(json.dumps(event), "pi")["harness"] == "pi"
