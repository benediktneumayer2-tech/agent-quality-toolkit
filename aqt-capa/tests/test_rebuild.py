"""Rebuilds preserve evidence that has yet to reach the selected trail."""

import json
import os
import threading
from contextlib import closing, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from aqt_evidence import read_jsonl
from aqt_evidence.sink import shared_spool_base, spool_for_target

from aqt_capa.capa import Capa
from aqt_capa.cli import main
from aqt_capa.store import Store


@pytest.fixture
def trail(monkeypatch):
    # Use the sibling package so the CAPA suite can start the real writer.
    source = Path(__file__).resolve().parents[2] / "aqt-trail" / "src"
    if source.is_dir():
        monkeypatch.syspath_prepend(str(source))
    else:
        pytest.importorskip("aqt_trail")
    from aqt_trail import cli
    from aqt_trail.config import load_config
    from aqt_trail.server import build_server
    from aqt_trail.state import init_state, open_writer

    for name in ("AQT_SIGNERS", "AQT_KEYS_DIR", "AQT_SIGNOFF_CONFIG", "AQT_SIGNOFF_STATE"):
        monkeypatch.delenv(name, raising=False)
    with TemporaryDirectory(prefix="aqtc-", dir="/tmp" if os.name == "posix" else None) as runtime:
        monkeypatch.setenv("XDG_RUNTIME_DIR", runtime)
        config = load_config()
        init_state(config)

        @contextmanager
        def serve():
            with closing(open_writer(config)) as writer:
                server = build_server(config, writer)
                thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
                thread.start()
                try:
                    yield
                finally:
                    server.shutdown()
                    thread.join()
                    server.server_close()

        yield config, serve, cli.main


def _open(capa, title):
    return capa.new_deviation(title=title, description=None, severity="major", category="tool")


def test_rebuild_keeps_action_until_held_evidence_is_adopted(env, trail, capsys):
    config, serve, trail_main = trail
    capa = Capa(env.config(evidence_paths=None), context=env.context)
    with serve():
        opened = _open(capa, "Sample failure")

    metadata = config.meta_path.read_bytes()
    config.meta_path.unlink()
    (env.root / "sample.txt").write_text("original\n", encoding="utf-8")
    planned = capa.plan("DEV-0001", kind="corrective", target="sample.txt", description="Correct the sample")
    held = spool_for_target(shared_spool_base(), None)
    original = held.read_bytes()
    assert json.loads(original)["id"] == planned["id"]
    assert [r["id"] for r in read_jsonl(config.trail_path)] == [opened["id"]]
    snapshot = capa.store.snapshot()
    assert snapshot["deviations"][0]["state"] == "actions"
    assert snapshot["actions"][0]["action_id"] == "CAPA-0001-1"

    capsys.readouterr()
    rebuild = ["rebuild", "--json", "--db", str(env.db)]
    code = main(rebuild)
    output = capsys.readouterr()
    assert code == 2, output
    assert "CAPA-0001-1" in output.err or planned["id"] in output.err
    assert str(held) in output.err
    assert Store(env.db).snapshot() == snapshot
    assert held.read_bytes() == original

    config.meta_path.write_bytes(metadata)
    with serve():
        assert trail_main(["drain", "--json", "--adopt", str(held)]) == 0
        assert json.loads(capsys.readouterr().out)["appended"] == 1
        assert main(rebuild) == 0
        assert json.loads(capsys.readouterr().out) == {"replayed": 2}
    assert [r["id"] for r in read_jsonl(config.trail_path) if r["type"].startswith("capa.")] == [
        opened["id"], planned["id"]]
    assert Store(env.db).snapshot() == snapshot


@pytest.mark.parametrize("source_option", ["--evidence", "AQT_EVIDENCE"])
def test_rebuild_refuses_to_shrink_with_explicit_sources(env, trail, capsys, monkeypatch, tmp_path, source_option):
    config, serve, _ = trail
    capa = Capa(env.config(evidence_paths=None), context=env.context)
    with serve():
        opened = _open(capa, "Online case")
    offline = _open(capa, "Offline case")
    snapshot = capa.store.snapshot()
    assert [r["id"] for r in read_jsonl(config.trail_path)] == [opened["id"]]

    selected = []
    if source_option == "--evidence":
        selected = [source_option, str(config.trail_path)]
    else:
        monkeypatch.setenv(source_option, str(config.trail_path))

    capsys.readouterr()
    rebuild = ["rebuild", "--json", *selected, "--db"]
    code = main([*rebuild, str(env.db)])
    output = capsys.readouterr()
    assert code == 2, output
    assert offline["data"]["dev_id"] in output.err or offline["id"] in output.err
    assert Store(env.db).snapshot() == snapshot

    narrow_db = tmp_path / "narrow.db"
    assert main([*rebuild, str(narrow_db)]) == 0
    assert json.loads(capsys.readouterr().out) == {"replayed": 1}
    assert Store(narrow_db).record(opened["id"]) is not None
    assert Store(narrow_db).record(offline["id"]) is None
