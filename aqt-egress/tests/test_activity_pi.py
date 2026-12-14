"""The real pi agent in Activity, using a local stand-in for the model."""

import asyncio
import json
import os
import shutil
import socket
import subprocess
import threading
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from aqt_evidence import platform, read_jsonl
from aqt_trail.config import load_config
from aqt_trail.hooks import PI_EXTENSION


class Model(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        results = [m["content"] for m in request["messages"] if m["role"] == "tool"]
        self.server.requests.append((self.path, results))
        if results:
            deltas = [({"role": "assistant", "content": "done"}, None), ({}, "stop")]
        else:
            calls = [
                {"index": i, "id": f"call_{tool}", "type": "function",
                 "function": {"name": tool, "arguments": json.dumps(arguments)}}
                for i, (tool, arguments) in enumerate((
                    ("bash", {"command": self.server.command}),
                    ("read", {"path": self.server.protected}),
                ))
            ]
            deltas = [({"role": "assistant", "tool_calls": calls}, None), ({}, "tool_calls")]
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for delta, reason in deltas:
            chunk = {"id": "stand-in", "object": "chat.completion.chunk", "model": "stand-in",
                     "choices": [{"index": 0, "delta": delta, "finish_reason": reason}]}
            if reason:
                chunk["usage"] = {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}
            self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
        self.wfile.write(b"data: [DONE]\n\n")


@pytest.fixture
def pi_runtime(monkeypatch):
    if extra_path := os.environ.get("PI_TEST_PATH"):
        monkeypatch.setenv("PATH", extra_path + os.pathsep + os.environ["PATH"])
    # CI sets PI_TEST_PATH: there a missing pi or an old Node.js fails the probe instead of skipping it.
    missing = pytest.fail if extra_path else pytest.skip
    if not shutil.which("pi") or not (node := shutil.which("node")):
        missing("observed pi probe needs pi and Node.js on PATH (or PI_TEST_PATH)")
    version = subprocess.check_output([node, "-p", "process.versions.node"], text=True).strip()
    if tuple(map(int, version.split(".")[:2])) < (22, 21):
        missing("observed pi proxy probe needs Node.js 22.21 or later")
    ui_src = str(Path(__file__).resolve().parents[2] / "aqt-ui" / "src")
    monkeypatch.syspath_prepend(ui_src)
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join(filter(None, (ui_src, os.environ.get("PYTHONPATH")))))


def _observed(log, project, options, monkeypatch):
    if platform.IS_WINDOWS:
        from aqt_ui import activity_windows as launcher

        get_command = launcher._command

        def command(env, harness):
            argv, command_line = get_command(env, harness)
            assert command_line is None, "the npm probe uses the Node entry"
            return [*argv, *options], None

        monkeypatch.setattr(launcher, "_command", command)
        asyncio.run(launcher.run(log, project, observed=True, harness="pi"))
        return

    from aqt_ui import activity_box

    if platform.IS_MACOS:
        from aqt_ui import activity_macos

        prepare = activity_macos.prepare

        def prepare_print(*args):
            argv, *other = prepare(*args)
            return ([*argv, *options], *other)

        monkeypatch.setattr(activity_macos, "prepare", prepare_print)
    else:
        from test_box import require_activity_box

        require_activity_box()
    launcher, startup = socket.socketpair()
    with launcher, startup:
        assert activity_box.run(log, project, "pi", launcher, terminal=None, extra=tuple(options)) == 0


@pytest.mark.skipif(not (platform.IS_LINUX or platform.IS_MACOS or platform.IS_WINDOWS), reason="no Activity launcher")
def test_observed_pi_in_activity(env, pi_runtime, monkeypatch):
    from aqt_egress import proxy
    from aqt_ui.activity import SessionLog, new_session

    project = (env / "project").resolve()
    project.mkdir()
    profile = (env / "pi agent").resolve()
    profile.mkdir()
    monkeypatch.setenv("PI_CODING_AGENT_DIR", str(profile))
    for leaf in ("auth.json", "settings.json", "trust.json", "mcp.json"):
        (profile / leaf).write_text("{}\n", encoding="utf-8")
    project_pi = project / ".pi"
    project_pi.mkdir()
    (project_pi / "settings.json").write_text("{}\n", encoding="utf-8")
    global_entry = profile / "extensions" / "aqt" / "index.js"
    global_entry.parent.mkdir(parents=True)
    shutil.copyfile(PI_EXTENSION, global_entry)
    protected = load_config().state / "keys" / "probe-secret"
    protected.parent.mkdir(parents=True, exist_ok=True)
    protected.write_text("test only", encoding="utf-8")
    records_path = env / "records.jsonl"
    monkeypatch.setenv("AQT_SINK", f"file:{records_path}")
    model = ThreadingHTTPServer(("127.0.0.1", 0), Model)
    try:
        model.requests = []
        model.command = 'set -e; test -r "$NODE_EXTRA_CA_CERTS"; printf "probe-ok" > out.txt; cat out.txt; sleep 1'
        if not platform.IS_WINDOWS:
            model.command += r""";
for name in settings.json trust.json models.json mcp.json; do
  if (printf x >> "$PI_CODING_AGENT_DIR/$name") 2>/dev/null; then exit 91; fi
done
if touch "$PI_CODING_AGENT_DIR/extensions/changed" 2>/dev/null; then exit 92; fi
if touch .pi/changed 2>/dev/null; then exit 93; fi
printf ' ' >> "$PI_CODING_AGENT_DIR/auth.json"
"""
        model.protected = protected.as_posix()
        (profile / "models.json").write_text(json.dumps({"providers": {"stub": {
            "baseUrl": "http://model.test/v1", "api": "openai-completions", "apiKey": "stub",
            "models": [{"id": "stand-in", "name": "stand-in"}],
        }}}), encoding="utf-8")
        # Allow only the test destination through the launcher-side proxy.
        monkeypatch.setattr(proxy, "Egress", partial(proxy.Egress, test_hosts={
            "model.test": f"127.0.0.1:{model.server_port}",
        }))
        server = threading.Thread(target=model.serve_forever)
        server.start()
        try:
            sid, directory = new_session()
            log = SessionLog(directory)
            options = ["--provider", "stub", "--model", "stand-in", "-p", "run the probe"]
            _observed(log, project, options, monkeypatch)
        finally:
            model.shutdown()
            server.join()
    finally:
        model.server_close()
    assert len(model.requests) == 2, model.requests
    route, results = model.requests[1]
    assert route == "/v1/chat/completions"
    assert any("probe-ok" in str(result) for result in results)
    assert any("AQT refused this tool call" in str(result) for result in results)
    assert (project / "out.txt").read_text() == "probe-ok"
    assert list((profile / "sessions").rglob("*.jsonl"))
    if not platform.IS_WINDOWS:
        assert (profile / "auth.json").read_text() == "{}\n "
    assert log.view()["harness"] == "pi" and log.view()["state"] == "ended"
    rows = list(log.read()[0].values())
    tools = {row["tool"]: row for row in rows if row["source"] == "tool"}
    assert {name: row["result"] for name, row in tools.items()} == {"bash": "ok", "read": "refused"}
    if platform.IS_LINUX:
        linked = [row for row in rows if row.get("tool_call") == tools["bash"]["call_id"]]
        assert any(row["source"] == "program" and Path(row["exe"]).name == "cat" for row in linked), linked
    events = [r for r in read_jsonl(records_path) if (r.get("data") or {}).get("source", {}).get("format") == "pi-hook"]
    assert all(r["data"]["reported_from"]["session"] == sid for r in events)
    assert [r["action"] for r in events].count("tool.call") == 2
    assert [r["action"] for r in events].count("tool.result") == 1
    assert [r["action"] for r in events].count("tool.refused") == 1
    assert events[0]["action"] == "session.start"
    assert events[-1]["action"] == "session.end"
