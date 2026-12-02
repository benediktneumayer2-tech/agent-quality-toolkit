from types import SimpleNamespace

from aqt_ui import activity_macos_process as mac


def test_pid_counter_counts_a_wrap_and_excludes_its_own_starts(monkeypatch):
    pids = iter((99995, 99996, 99997, 101, 102, 107))
    monkeypatch.setattr(mac, "_pid_marker", lambda: next(pids))
    counter = mac.PidCounter()

    assert counter.total == 0
    counter.read()
    assert counter.total == 2  # 99998 and 100, excluding the read at 101
    counter.read()
    assert counter.total == 2  # only AQT's read
    counter.read()
    assert counter.total == 6


def test_pid_counter_stops_if_it_cannot_read_often_enough(monkeypatch):
    pids = iter((400, 401, 402, 409))
    times = iter((0.0, 6.0, 6.0))
    monkeypatch.setattr(mac, "_pid_marker", lambda: next(pids))
    monkeypatch.setattr(mac, "time", SimpleNamespace(monotonic=lambda: next(times)))
    counter = mac.PidCounter()
    assert counter.total == 0

    counter.read()
    assert counter.total is None
