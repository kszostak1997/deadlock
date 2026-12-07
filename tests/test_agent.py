"""PC agent <-> Cloudflare Worker sync, against a fake Worker (httpx.MockTransport)."""

import bz2
import json

import httpx

from deadlockweb.agent import CloudAgent
from replaycoach.db import Database
from replaycoach.paths import Paths

DEMO = bz2.compress(b"PBDEMS2\x00" + b"\x00" * 64)


class FakeWorker:
    def __init__(self):
        self.pushes = []
        self.aim_pushes = []
        self.pull = {
            "players": [{"account_id": 106086685, "name": "Kamil", "active": 1, "added_at": 1.0}],
            "commands": [{"id": 7, "kind": "poll_players", "payload": {}}],
            "queued": [{"match_id": 555, "account_id": 106086685, "start_time": 100.0,
                        "hero_id": 7, "status": "queued"}],
            "demos": [{"match_id": 555, "size": len(DEMO)}],
        }

    def __call__(self, req: httpx.Request) -> httpx.Response:
        assert req.headers["authorization"] == "Bearer tok"
        if req.url.path == "/api/agent/pull":
            return httpx.Response(200, json=self.pull)
        if req.url.path == "/api/agent/demo":
            return httpx.Response(200, content=DEMO)
        if req.url.path == "/api/agent/push":
            if req.url.host == "aim":
                self.aim_pushes.append(json.loads(req.content))
                return httpx.Response(200, json={"ok": True})
            self.pushes.append(json.loads(req.content))
            return httpx.Response(200, json={"ok": True})
        return httpx.Response(404)


def test_sync_round_trip(tmp_path):
    fake = FakeWorker()
    paths = Paths(tmp_path / "rc").ensure()
    agent = CloudAgent("http://site", "tok", paths, None, is_playing=lambda: False,
                       client=httpx.Client(transport=httpx.MockTransport(fake)),
                       aim_url="http://aim")
    res = agent.sync_once()
    db = Database(paths.db)
    # Player mirrored, queued match created locally, replay pulled from R2, command done.
    assert [p["account_id"] for p in db.list_players()] == [106086685]
    assert db.get_match(555, 106086685)["status"] == "pending"
    assert (paths.demos / "555.dem").read_bytes().startswith(b"PBDEMS2")
    kinds = {j["kind"] for j in db.list_jobs(50)}
    assert {"poll_player", "poll_players", "fetch_metadata"} <= kinds
    first = fake.pushes[0]
    assert first["done_commands"] == [7] and first["demos_taken"] == [555]
    assert first["matches"][0]["status"] == "pending" and "catalog" in first
    assert res["demos"] == 1
    # The aim site gets its own heartbeat and catalog; aim sessions never go to the analyzer.
    assert "catalog" in fake.aim_pushes[0] and "heartbeat" in fake.aim_pushes[0]
    assert "aim_sessions" not in first
    # Second round: nothing changed, so nothing is re-sent.
    fake.pull = {"players": fake.pull["players"], "commands": [], "queued": [], "demos": []}
    agent.sync_once()
    assert fake.pushes[-1]["matches"] == [] and "catalog" not in fake.pushes[-1]


def test_no_replay_download_while_playing(tmp_path):
    fake = FakeWorker()
    paths = Paths(tmp_path / "rc").ensure()
    agent = CloudAgent("http://site", "tok", paths, None, is_playing=lambda: True,
                       client=httpx.Client(transport=httpx.MockTransport(fake)))
    agent.sync_once()
    assert not (paths.demos / "555.dem").exists()
    assert fake.pushes[0]["demos_taken"] == [] and fake.pushes[0]["heartbeat"]["playing"]


def test_worker_pauses_while_playing(tmp_path):
    import time

    from replaycoach.config import Settings
    from replaycoach.jobs import Pipeline, Worker

    paths = Paths(tmp_path / "rc").ensure()
    db = Database(paths.db)
    db.enqueue("cleanup", {})
    w = Worker(Pipeline(db, paths, lambda: Settings()), idle_s=0.05, pause_when=lambda: True)
    w.start()
    time.sleep(0.3)
    w.stop()
    assert w.paused and db.list_jobs(10)[0]["status"] == "queued"
