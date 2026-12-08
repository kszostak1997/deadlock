"""Everything the Windows desktop app does, without the window (so it can be tested on Linux).

* Site connection: URL + agent token (agent.json), a connection test, and the sync loop that
  pulls work from deadlock-analyzer and pushes results back (deadlockweb.agent).
* Replays: the ReplayCoach job worker (download, parse, analyse), paused while Deadlock runs.
* Aim tracking: records raw mouse input (Windows Raw Input) while Deadlock runs, or on demand,
  and analyses each session with the DPI and in-game sensitivity set here.
* Match picker: a player's match history from deadlock-api; the picked matches are queued
  for download and analysis.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import httpx

from aimcoach.config import Settings as AimSettings
from aimcoach.db import Database as AimDb
from aimcoach.paths import Paths as AimPaths
from replaycoach.config import Settings as ReplaySettings
from replaycoach.db import Database as ReplayDb
from replaycoach.paths import Paths as ReplayPaths

from .agent import CloudAgent, game_running, load_config, save_config, sync_loop

log = logging.getLogger("deadlock-desktop")


@dataclass
class HistoryRow:
    match_id: int
    start_time: float
    hero_id: int | None
    result: str | None
    kda: str
    duration_s: float | None
    local_status: str | None     # None = not queued yet


class DesktopCore:
    def __init__(self, replay: ReplayPaths | None = None, aim: AimPaths | None = None, *,
                 mouse_factory=None, context_factory=None):
        self.replay = (replay or ReplayPaths.default()).ensure()
        self.aim = (aim or AimPaths.default()).ensure()
        self.db = ReplayDb(self.replay.db)
        self.aim_db = AimDb(self.aim.db)
        if not self.aim.settings.exists():
            # Desktop default: aim from the mouse + the settings here; ReplayCoach already
            # downloads the replays, so AimCoach doesn't fetch them a second time.
            AimSettings(match_replays=False).save(self.aim.settings)
        self._mouse_factory = mouse_factory
        self._context_factory = context_factory
        self.sync_status = (False, "not connected")
        self._sync_stop: threading.Event | None = None
        self._sync_thread: threading.Thread | None = None
        self._replay_worker = None
        self._aim_worker = None
        self._watcher = None
        self.sessions = None   # aimcoach SessionManager, made on first use

    # ---- settings ---------------------------------------------------------------------------
    def connection(self) -> dict:
        return load_config(self.replay)

    def save_connection(self, url: str, token: str) -> None:
        save_config(self.replay, url.strip().rstrip("/"), token.strip())

    def aim_settings(self) -> AimSettings:
        return AimSettings.load(self.aim.settings)

    def save_aim_settings(self, **changes) -> AimSettings:
        s = self.aim_settings()
        for k, v in changes.items():
            setattr(s, k, v)
        s.save(self.aim.settings)
        return s

    def replay_settings(self) -> ReplaySettings:
        return ReplaySettings.load(self.replay.settings)

    def save_api_key(self, key: str) -> None:
        s = self.replay_settings()
        s.deadlock_api_key = key.strip()
        s.save(self.replay.settings)

    # ---- site -------------------------------------------------------------------------------
    def test_connection(self, client: httpx.Client | None = None) -> tuple[bool, str]:
        cfg = self.connection()
        if not cfg["token"]:
            return False, "Paste the agent token first."
        c = client or httpx.Client(timeout=20)
        try:
            r = c.get(cfg["url"].rstrip("/") + "/api/agent/pull",
                      headers={"Authorization": f"Bearer {cfg['token']}"})
        except httpx.HTTPError as e:
            return False, f"Can't reach {cfg['url']}: {e}"
        if r.status_code == 401:
            return False, "The site rejected the token (it must match AGENT_TOKEN on the Worker)."
        if r.status_code != 200:
            return False, f"The site answered HTTP {r.status_code}."
        n = len(r.json().get("players", []))
        return True, f"Connected. The site tracks {n} player(s)."

    def start_sync(self, interval: float = 30.0, client: httpx.Client | None = None) -> None:
        if self.syncing:
            return
        cfg = self.connection()
        if not cfg["token"]:
            raise ValueError("Set the agent token first.")
        from replaycoach.jobs import Pipeline, Worker

        settings = lambda: ReplaySettings.load(self.replay.settings)  # noqa: E731
        self._replay_worker = Worker(
            Pipeline(ReplayDb(self.replay.db), self.replay, settings),
            pause_when=lambda: settings().pause_while_playing and game_running())
        self._replay_worker.start()
        agent = CloudAgent(cfg["url"], cfg["token"], self.replay, self.aim, client=client)
        agent.extra_heartbeat = lambda: {"recording": self.recording}
        stop = threading.Event()

        def status(ok: bool, text: str) -> None:
            self.sync_status = (ok, f"{text} at {time.strftime('%H:%M:%S')}")

        self._sync_stop = stop
        self._sync_thread = threading.Thread(target=sync_loop, args=(agent, stop, interval),
                                             kwargs={"on_status": status}, daemon=True,
                                             name="deadlock-sync")
        self._sync_thread.start()
        self.sync_status = (True, "starting…")

    def stop_sync(self) -> None:
        if self._sync_stop:
            self._sync_stop.set()
        if self._replay_worker:
            self._replay_worker.stop()
        self._sync_stop = self._sync_thread = self._replay_worker = None
        self.sync_status = (False, "stopped")

    @property
    def syncing(self) -> bool:
        return self._sync_thread is not None and self._sync_thread.is_alive()

    # ---- aim tracking -----------------------------------------------------------------------
    def _ensure_aim(self) -> None:
        if self.sessions is not None:
            return
        from aimcoach.app import SessionManager
        from aimcoach.jobs import Pipeline, Worker

        settings = lambda: AimSettings.load(self.aim.settings)  # noqa: E731
        kw = {}
        if self._mouse_factory:
            kw["mouse_factory"] = self._mouse_factory
        if self._context_factory:
            kw["context_factory"] = self._context_factory
        self.sessions = SessionManager(self.aim, self.aim_db, settings, **kw)
        self._aim_worker = Worker(Pipeline(self.aim_db, self.aim, settings))
        self._aim_worker.start()

    def start_recording(self) -> str:
        """Record now (until stop_recording)."""
        self._ensure_aim()
        self.sessions.on_start("manual")
        return self.sessions.session_id or ""

    def stop_recording(self) -> None:
        if self.sessions:
            self.sessions.on_stop("manual")

    @property
    def recording(self) -> bool:
        return bool(self.sessions and self.sessions.recording)

    def recording_info(self) -> tuple[str | None, int, float]:
        """(session id, mouse events so far, seconds)."""
        s = self.sessions
        if not s or not s.recorder:
            return None, 0, 0.0
        rec = s.recorder
        started = rec.started_wall or time.time()
        return s.session_id, rec.stats.n_events, time.time() - started

    def set_auto_record(self, on: bool) -> None:
        """Record automatically whenever Deadlock is running."""
        from aimcoach.capture.process_watch import ProcessWatcher

        if on and self._watcher is None:
            self._ensure_aim()
            self._watcher = ProcessWatcher(self.aim_settings().game_exes, self.sessions.on_start,
                                           self.sessions.on_stop)
            self._watcher.start()
        elif not on and self._watcher is not None:
            self._watcher.stop()
            self._watcher = None

    @property
    def auto_record(self) -> bool:
        return self._watcher is not None

    def aim_sessions(self, limit: int = 30) -> list[dict]:
        import json

        out = []
        for row in self.aim_db.list_sessions(limit=limit):
            m = {}
            mp = Path(row["path"]) / "motor.json"
            if mp.exists():
                try:
                    m = json.loads(mp.read_text("utf-8")).get("metrics", {})
                except (OSError, ValueError):
                    m = {}
            out.append({"id": row["id"], "started_at": row["started_at"],
                        "ended_at": row["ended_at"], "status": row["status"],
                        "flicks": m.get("flicks"), "gain": m.get("flick_gain"),
                        "cut_right": m.get("cut_short_right_pct"),
                        "cut_left": m.get("cut_short_left_pct")})
        return out

    # ---- matches ----------------------------------------------------------------------------
    def players(self) -> list[dict]:
        return [{"account_id": int(p["account_id"]), "name": p["name"] or ""}
                for p in self.db.list_players()]

    def local_account(self) -> int | None:
        """This PC's Steam account (from Steam's own files), if any."""
        try:
            from aimcoach.deadlock import steam

            sp = steam.find_steam_path(self.replay_settings().steam_path)
            acc = steam.current_account(sp) if sp else None
            return int(acc.account_id) if acc else None
        except Exception:
            return None

    def _api(self):
        from replaycoach.jobs import Pipeline

        return Pipeline(self.db, self.replay, self.replay_settings).api()

    def history(self, account_id: int, api=None) -> list[HistoryRow]:
        api = api or self._api()
        known = {int(r["match_id"]): r["status"] for r in self.db.list_matches(account_id, 5000)}
        rows = []
        for h in sorted(api.history(account_id), key=lambda h: -h.start_time):
            kda = "/".join("–" if v is None else str(v) for v in (h.kills, h.deaths, h.assists))
            rows.append(HistoryRow(h.match_id, h.start_time, h.hero_id, h.result, kda,
                                   h.duration_s, known.get(h.match_id)))
        return rows

    def queue_matches(self, account_id: int, rows: list[HistoryRow]) -> int:
        """Download and analyse these matches (the sync loop's worker runs the jobs)."""
        if self.db.get_player(account_id) is None:
            self.db.add_player(account_id, "")
        n = 0
        for r in rows:
            existing = self.db.get_match(r.match_id, account_id)
            if existing is not None and existing["status"] not in ("error", "metadata_only"):
                continue
            self.db.upsert_match(r.match_id, account_id, start_time=r.start_time,
                                 duration_s=r.duration_s, hero_id=r.hero_id, result=r.result,
                                 status="pending", error=None)
            self.db.enqueue("fetch_metadata", {"match_id": r.match_id},
                            dedupe_key=f"meta:{r.match_id}", max_attempts=8)
            n += 1
        return n

    def local_matches(self, limit: int = 100) -> list[dict]:
        return [dict(r) for r in self.db.list_matches(None, limit=limit)]

    def shutdown(self) -> None:
        self.set_auto_record(False)
        self.stop_recording()
        self.stop_sync()
        if self._aim_worker:
            self._aim_worker.stop()
