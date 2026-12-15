import multiprocessing

import pytest
from aqt_evidence import SinkError, new_record, read_jsonl

from aqt_capa.capa import CapaError
from aqt_capa.store import Store


def _open(capa, title):
    return capa.new_deviation(title=title, description=None, severity="major", category="tool")


def _open_in_process(env, title, first_in_sink, release_first, second_ready):
    capa = env.capa()
    if title == "A":
        append = capa.sink.append

        def held_append(record):
            first_in_sink.set()
            assert release_first.wait(30)
            return append(record)

        capa.sink.append = held_append
    else:
        second_ready.set()
        assert first_in_sink.wait(30)
    _open(capa, title)


def test_deviation_ids_are_serialized_through_the_commit(env):
    env.capa()  # create the index before either process opens it
    ctx = multiprocessing.get_context("spawn")
    first_in_sink, release_first, second_ready = ctx.Event(), ctx.Event(), ctx.Event()
    args = (first_in_sink, release_first, second_ready)
    first = ctx.Process(target=_open_in_process, args=(env, "A", *args))
    second = ctx.Process(target=_open_in_process, args=(env, "B", *args))
    second.start()
    first.start()
    try:
        assert second_ready.wait(15) and first_in_sink.wait(15)
        second.join(1)  # B would commit the same ID while A is still in the sink
        release_first.set()
        first.join(15)
        second.join(15)
        assert first.exitcode == second.exitcode == 0
    finally:
        release_first.set()
        for process in (first, second):
            if process.is_alive():
                process.terminate()
                process.join(5)
    assert [(row["dev_id"], row["title"]) for row in env.capa().list()] == [("DEV-0001", "A"), ("DEV-0002", "B")]


def test_conflicting_deviation_is_visible_and_keeps_the_first_case(env):
    capa = env.capa()
    first = _open(capa, "A")
    conflict = new_record(first["type"], first["actor"], first["action"], subject=first["subject"],
                          data=first["data"] | {"title": "B"})
    with pytest.raises(CapaError, match="DEV-0001"):
        capa.write(conflict)
    assert [row["title"] for row in capa.list()] == ["A"]
    assert [r["id"] for r in read_jsonl(env.sink_path)] == [first["id"]]

    # This can also be present in evidence written before the fix.
    capa.sink.append(conflict)
    with pytest.raises(CapaError, match="DEV-0001"):
        capa.rebuild()
    assert [row["title"] for row in capa.list()] == ["A"]


def test_failed_rebuild_keeps_the_previous_index(env):
    capa = env.capa()
    _open(capa, "A")
    snapshot = capa.store.snapshot()
    env.others.write_bytes(b'{"unreadable":\n')
    with pytest.raises((SinkError, CapaError), match="not valid JSON"):
        capa.rebuild()
    assert Store(env.db).snapshot() == snapshot
    assert len(list(read_jsonl(env.sink_path))) == 1


@pytest.mark.parametrize("source_config", ["paths", "environment"])
def test_rebuild_keeps_index_when_configured_evidence_is_missing(env, monkeypatch, source_config):
    if source_config == "environment":
        monkeypatch.setenv("AQT_EVIDENCE", str(env.sink_path))
        capa = env.capa(evidence_paths=None)
    else:
        capa = env.capa(evidence_paths=[env.sink_path])
    _open(capa, "A")
    snapshot = capa.store.snapshot()
    env.sink_path.rename(env.sink_path.with_suffix(".moved"))
    with pytest.raises(CapaError, match="capa-evidence[.]jsonl"):
        capa.rebuild()
    assert Store(env.db).snapshot() == snapshot


def test_first_index_uses_available_automatic_evidence(env, monkeypatch, tmp_path):
    _open(env.capa(), "A")
    monkeypatch.setenv("AQT_SINK", f"file:{env.sink_path}")
    capa = env.capa(db_path=tmp_path / "fresh.db", evidence_paths=None)
    assert [row["title"] for row in capa.list()] == ["A"]


def test_an_id_from_a_durable_append_survives_a_lost_reply(env, monkeypatch):
    capa = env.capa()
    _open(capa, "A")
    append = capa.sink.append

    def lose_reply(record):
        append(record)
        raise SinkError("lost reply")

    monkeypatch.setattr(capa.sink, "append", lose_reply)
    with pytest.raises(CapaError, match="lost reply"):
        _open(capa, "B")
    recovered = env.capa()
    assert _open(recovered, "C")["data"]["dev_id"] == "DEV-0003"
    assert recovered.rebuild() == 3
    assert [row["title"] for row in recovered.list()] == ["A", "B", "C"]
