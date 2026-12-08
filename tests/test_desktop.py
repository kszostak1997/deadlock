"""Desktop app core (no window): connection, aim recording, match picker."""

import time

import httpx

from aimcoach.capture.base import MouseEvent, NullContext, now_us
from aimcoach.paths import Paths as AimPaths
from deadlockweb.desktop_core import DesktopCore
from replaycoach.deadlock.api import HistoryEntry
from replaycoach.paths import Paths


class FakeMouse:
    name = "fake"

    def start(self, sink):
        for i in range(50):
            sink(MouseEvent(now_us() + i, 3, 0))

    def stop(self):
        pass

    def devices(self):
        return {0: "fake"}


def _core(tmp_path):
    return DesktopCore(Paths(tmp_path / "rc"), AimPaths(tmp_path / "aim"),
                       mouse_factory=FakeMouse, context_factory=lambda exe="": NullContext(exe))


def test_defaults_and_settings(tmp_path):
    core = _core(tmp_path)
    assert core.aim_settings().match_replays is False      # no double replay downloads
    core.save_aim_settings(dpi=1600, deadlock_sensitivity=0.9)
    s = core.aim_settings()
    assert (s.dpi, s.deadlock_sensitivity) == (1600, 0.9)
    core.save_connection("https://example.test/", " tok ")
    assert core.connection() == {"url": "https://example.test", "token": "tok"}


def test_connection_test(tmp_path):
    core = _core(tmp_path)
    assert core.test_connection()[0] is False              # no token yet
    core.save_connection("http://site", "tok")

    def handler(req):
        if req.headers["authorization"] != "Bearer tok":
            return httpx.Response(401)
        return httpx.Response(200, json={"players": [{"account_id": 1}]})
    ok, text = core.test_connection(httpx.Client(transport=httpx.MockTransport(handler)))
    assert ok and "1 player" in text
    core.save_connection("http://site", "bad")
    ok, text = core.test_connection(httpx.Client(transport=httpx.MockTransport(handler)))
    assert not ok and "token" in text


def test_manual_recording_makes_a_session(tmp_path):
    core = _core(tmp_path)
    sid = core.start_recording()
    assert core.recording and sid
    time.sleep(0.3)
    core.stop_recording()
    assert not core.recording
    rows = core.aim_sessions()
    assert rows and rows[0]["id"] == sid
    jobs = {j["kind"] for j in core.aim_db.list_jobs(20)}
    assert "motor_session" in jobs and "fetch_session" not in jobs
    core.shutdown()


class FakeApi:
    def history(self, account_id):
        return [HistoryEntry(11, account_id, 100.0, 1800, 7, 5, 2, 9, result="win"),
                HistoryEntry(12, account_id, 200.0, 1700, 8, 1, 6, 2, result="loss")]


def test_pick_and_queue_matches(tmp_path):
    core = _core(tmp_path)
    rows = core.history(42, api=FakeApi())
    assert [r.match_id for r in rows] == [12, 11] and rows[0].local_status is None
    assert core.queue_matches(42, rows[:1]) == 1
    assert core.queue_matches(42, rows[:1]) == 0           # already queued
    assert core.db.get_match(12, 42)["status"] == "pending"
    assert any(j["kind"] == "fetch_metadata" for j in core.db.list_jobs(10))
    assert core.history(42, api=FakeApi())[0].local_status == "pending"


def test_self_test_runs(tmp_path):
    import os

    import pytest

    from deadlockweb.desktop import self_test
    if not os.environ.get("DISPLAY") and os.name != "nt":
        pytest.skip("tkinter needs a display")
    self_test(tmp_path / "ok.txt")
    assert (tmp_path / "ok.txt").read_text() == "ok"
