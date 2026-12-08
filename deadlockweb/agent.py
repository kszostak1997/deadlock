"""PC agent for the Cloudflare site (cloud/): deadlock-analyzer (replays and aim in one site).

The website, database and replay archive live on Cloudflare; the heavy work runs here.
Every ``interval`` seconds the agent:

1. pulls from the Worker: tracked players, UI commands (retry, check now), matches the Worker's
   cron found while the PC was off, and replays it already copied into R2;
2. mirrors that into the local ReplayCoach database (the normal job worker does the rest);
3. downloads archived replays from R2 into the demos folder, so the download job finds them;
4. pushes back match rows, reports, trends and performance, aim sessions and the catalog.

While Deadlock is running, jobs and replay downloads pause so the game isn't affected, and the
agent runs at low CPU priority. ``deadlock-agent setup TOKEN`` saves the connection;
``deadlock-agent`` runs it. Run it instead of ``replaycoach run`` (both would drain the same
queue). The Windows desktop app (deadlockweb/desktop.py) runs the same agent.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import sys
import threading
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any

import httpx

from aimcoach.config import DEFAULT_GAME_EXES
from aimcoach.db import Database as AimDb
from aimcoach.paths import Paths as AimPaths
from replaycoach.config import Settings as ReplaySettings
from replaycoach.db import Database as ReplayDb
from replaycoach.paths import Paths as ReplayPaths

log = logging.getLogger("deadlock-agent")

VERSION = "0.2"
TRENDS_GAMES = 30
DONE = ("analyzed", "parsed", "downloaded", "metadata_only")


def game_running(exes: list[str] | None = None) -> bool:
    try:
        from aimcoach.capture.process_watch import running_process_names
    except ImportError:
        return False
    names = running_process_names()
    return any(e.lower() in names for e in (exes or DEFAULT_GAME_EXES))


def lower_priority() -> None:
    try:
        import psutil

        p = psutil.Process()
        if sys.platform == "win32":
            p.nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
        else:
            p.nice(10)
    except Exception:  # best effort
        log.debug("could not lower priority", exc_info=True)


class CloudAgent:
    def __init__(self, url: str, token: str, replay: ReplayPaths, aim: AimPaths | None = None,
                 client: httpx.Client | None = None, is_playing=game_running):
        self.url = url.rstrip("/")
        self.replay = replay
        self.aim = aim
        self.db = ReplayDb(replay.db)
        self.aim_db = AimDb(aim.db) if aim and aim.db.exists() else None
        self.headers = {"Authorization": f"Bearer {token}",
                        "User-Agent": f"deadlock-agent/{VERSION}"}
        self.client = client or httpx.Client(timeout=300, follow_redirects=True)
        self.client.headers.update(self.headers)
        self.is_playing = is_playing
        self.extra_heartbeat = None   # () -> dict merged into the heartbeat (desktop app)
        self.state_path = replay.home / "cloud_state.json"
        self.state = self._load_state()

    # ---- state ----------------------------------------------------------------------------
    def _load_state(self) -> dict:
        try:
            s = json.loads(self.state_path.read_text("utf-8"))
        except (OSError, ValueError):
            s = {}
        for k in ("matches", "reports", "aim", "trends"):
            s.setdefault(k, {})
        s.setdefault("catalog", "")
        s.setdefault("aim_perf", "")
        return s

    def _save_state(self) -> None:
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state), "utf-8")
        tmp.replace(self.state_path)

    # ---- HTTP -----------------------------------------------------------------------------
    def _get(self, path: str) -> Any:
        r = self.client.get(self.url + path, headers=self.headers)
        r.raise_for_status()
        return r.json()

    def _post(self, path: str, body: dict) -> Any:
        r = self.client.post(self.url + path, headers=self.headers, json=body)
        r.raise_for_status()
        return r.json()

    # ---- pull -----------------------------------------------------------------------------
    def apply(self, pulled: dict, playing: bool) -> tuple[list[int], list[int]]:
        """Mirror the Worker's state locally. Returns (done command ids, demos taken)."""
        from replaycoach.jobs import retry_match

        local = {int(p["account_id"]): p for p in self.db.list_players(active_only=False)}
        for p in pulled.get("players", []):
            acct = int(p["account_id"])
            lp = local.get(acct)
            if p["active"] and (lp is None or not lp["active"]):
                self.db.add_player(acct, p.get("name") or "")
                self.db.enqueue("poll_player", {"account_id": acct}, dedupe_key=f"poll:{acct}")
            elif not p["active"] and lp is not None and lp["active"]:
                self.db.remove_player(acct)

        done = []
        for c in pulled.get("commands", []):
            kind, payload = c["kind"], c.get("payload") or {}
            if kind == "poll_players":
                self.db.enqueue("poll_players", {}, dedupe_key="poll_players")
            elif kind == "retry_match" and payload.get("match_id"):
                retry_match(self.db, self.replay, int(payload["match_id"]))
            done.append(int(c["id"]))

        for m in pulled.get("queued", []):
            mid, acct = int(m["match_id"]), int(m["account_id"])
            if self.db.get_match(mid, acct) is None:
                self.db.upsert_match(mid, acct, start_time=m.get("start_time"),
                                     duration_s=m.get("duration_s"), hero_id=m.get("hero_id"),
                                     result=m.get("result"), kills=m.get("kills"),
                                     deaths=m.get("deaths"), assists=m.get("assists"),
                                     net_worth=m.get("net_worth"), status="pending")
            self.db.enqueue("fetch_metadata", {"match_id": mid}, dedupe_key=f"meta:{mid}",
                            max_attempts=8)
            # Make sure the row goes back up as "pending" so it leaves the cloud queue.
            self.state["matches"].pop(f"{mid}:{acct}", None)

        taken = []
        for d in pulled.get("demos", []):
            mid = int(d["match_id"])
            dest = self.replay.demos / f"{mid}.dem"
            rows = self.db.match_rows(mid)
            if dest.exists() or (rows and all(r["status"] in DONE for r in rows)):
                taken.append(mid)
            elif not playing:
                try:
                    self.download_demo(mid, dest)
                    taken.append(mid)
                except Exception as e:  # retried next round
                    log.warning("downloading replay %s from the cloud failed: %s", mid, e)
        return done, taken

    def download_demo(self, mid: int, dest: Path) -> None:
        from aimcoach.deadlock.fetch import download_replay

        download_replay(f"{self.url}/api/agent/demo?m={mid}", dest, self.client)
        log.info("replay %s downloaded from the cloud archive", mid)

    # ---- push -----------------------------------------------------------------------------
    def catalog(self) -> dict:
        from aimcoach.analysis.catalog import AIM_METRICS
        from aimcoach.analysis.catalog import GROUPS as AIM_GROUPS
        from replaycoach.analysis.catalog import CATEGORIES, METRICS

        heroes = {}
        try:
            heroes = json.loads((self.replay.home / "heroes.json").read_text("utf-8"))
        except (OSError, ValueError):
            pass
        body = {"replay_metrics": [asdict(m) for m in METRICS.values()],
                "replay_categories": CATEGORIES,
                "aim_metrics": [asdict(m) for m in AIM_METRICS.values()],
                "aim_groups": AIM_GROUPS, "heroes": heroes}
        body["version"] = hashlib.sha1(json.dumps(body, sort_keys=True).encode()).hexdigest()[:12]
        return body

    def _report_path(self, mid: int, acct: int) -> Path:
        return self.replay.match_dir(mid) / f"report_{acct}.json"

    def collect(self) -> dict:
        from replaycoach.analysis.report import read_report

        out: dict[str, Any] = {"matches": [], "reports": [], "trends": [], "aim_sessions": []}
        changed_players = set()
        tracked = {int(p["account_id"]) for p in self.db.list_players()}
        for r in self.db.list_matches(None, limit=2000):
            mid, acct = int(r["match_id"]), int(r["account_id"])
            key = f"{mid}:{acct}"
            stamp = f"{r['status']}|{r['updated_at']}"
            if self.state["matches"].get(key) != stamp:
                row = {k: r[k] for k in ("match_id", "account_id", "start_time", "duration_s",
                                         "hero_id", "result", "kills", "deaths", "assists",
                                         "net_worth", "status", "error", "score")}
                rp = self._report_path(mid, acct)
                rep = read_report(rp) if rp.exists() else None
                row["tier"] = rep.get("tier") if rep else None
                out["matches"].append((key, stamp, row))
            rp = self._report_path(mid, acct)
            if rp.exists():
                mtime = str(rp.stat().st_mtime)
                if self.state["reports"].get(key) != mtime:
                    rep = read_report(rp)
                    if rep:
                        out["reports"].append((key, mtime, {"match_id": mid, "account_id": acct,
                                                            "body": rep}))
                        if acct in tracked:
                            changed_players.add(acct)
        for acct in changed_players:
            out["trends"].append({"account_id": acct, "body": self.trends(acct)})
        out["aim_sessions"] = self.aim_sessions()
        return out

    def trends(self, acct: int) -> dict:
        from replaycoach.analysis.catalog import METRICS
        from replaycoach.benchmark.compare import focus_areas

        s = ReplaySettings.load(self.replay.settings)
        since = time.time() - max(s.bench_max_age_days, 1) * 86400 * 3
        series, pro_median = {}, {}
        for mid in METRICS:
            hist = [dict(r) for r in self.db.metric_history(acct, mid, TRENDS_GAMES)]
            if hist:
                series[mid] = [{"match_id": h["match_id"], "start_time": h["start_time"],
                                "hero_id": h["hero_id"], "value": h["value"]} for h in hist]
            bench = sorted(self.db.bench_values(mid))
            if bench:
                pro_median[mid] = bench[len(bench) // 2]
        from .performance import game_performance

        return {"focus": focus_areas(self.db, acct, min_start_time=since), "series": series,
                "pro_median": pro_median,
                "performance": game_performance(self.db, acct, min_start_time=since)}

    def aim_performance(self) -> tuple[str, dict] | None:
        """Aiming-skill half of the Performance page, from every local aim session."""
        from aimcoach.config import Settings as AimSettings

        from .performance import aim_performance

        if self.aim_db is None or self.aim is None:
            return None
        s = AimSettings.load(self.aim.settings)
        sessions = []
        for row in self.aim_db.list_sessions(limit=500):
            mp = Path(row["path"]) / "motor.json"
            if not mp.exists():
                continue
            try:
                rep = json.loads(mp.read_text("utf-8"))
            except (OSError, ValueError):
                continue
            sessions.append({"id": row["id"], "started_at": row["started_at"],
                             "report": {"metrics": rep.get("metrics", {})}})
        body = aim_performance(sessions, dpi=s.dpi, sensitivity=s.deadlock_sensitivity,
                               yaw=s.deadlock_yaw)
        stamp = hashlib.sha1(json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()
        return stamp, body

    def aim_sessions(self) -> list:
        if self.aim_db is None:
            if self.aim and self.aim.db.exists():
                self.aim_db = AimDb(self.aim.db)
            else:
                return []
        matches: dict[str, list] = {}
        for m in self.aim_db.list_matches():
            if m["session_id"]:
                matches.setdefault(m["session_id"], []).append(
                    {"match_id": m["match_id"], "status": m["status"],
                     "est_sensitivity": m["est_sensitivity"]})
        out = []
        for s in self.aim_db.list_sessions(limit=200):
            mp = Path(s["path"]) / "motor.json"
            mtime = str(mp.stat().st_mtime) if mp.exists() else ""
            ms = matches.get(s["id"], [])
            stamp = f"{s['status']}|{mtime}|{json.dumps(ms, sort_keys=True)}"
            if self.state["aim"].get(s["id"]) == stamp:
                continue
            report = None
            if mtime:
                try:
                    report = json.loads(mp.read_text("utf-8"))
                    report.pop("flicks", None)   # per-flick rows stay local; the chart has enough
                except (OSError, ValueError):
                    report = None
            met = (report or {}).get("metrics", {})
            out.append((s["id"], stamp, {
                "id": s["id"], "started_at": s["started_at"], "ended_at": s["ended_at"],
                "status": s["status"], "n_events": s["n_events"],
                "summary": {"matches": ms, "flicks": met.get("flicks"),
                            "flick_gain": met.get("flick_gain")},
                "report": report}))
        return out

    # ---- one round ------------------------------------------------------------------------
    def sync_once(self) -> dict:
        playing = bool(self.is_playing())
        pulled = self._get("/api/agent/pull")
        done, taken = self.apply(pulled, playing)
        c = self.collect()
        jobs = {}
        for j in self.db.list_jobs(500):
            jobs[j["status"]] = jobs.get(j["status"], 0) + 1
        body: dict[str, Any] = {
            "heartbeat": {"version": VERSION, "playing": playing, "jobs": jobs,
                          **(self.extra_heartbeat() if self.extra_heartbeat else {})},
            "done_commands": done, "demos_taken": taken,
            "matches": [row for _, _, row in c["matches"]],
            "reports": [rep for _, _, rep in c["reports"]],
            "trends": c["trends"],
            "aim_sessions": [s for _, _, s in c["aim_sessions"]],
        }
        perf = self.aim_performance()
        if perf and perf[0] != self.state["aim_perf"]:
            body["aim_performance"] = perf[1]
        cat = self.catalog()
        if cat["version"] != self.state["catalog"]:
            body["catalog"] = cat
        # Reports can be large: send them a few at a time.
        reports = body.pop("reports")
        self._post("/api/agent/push", body)
        for i in range(0, len(reports), 5):
            self._post("/api/agent/push", {"reports": reports[i:i + 5]})
        for key, stamp, _ in c["matches"]:
            self.state["matches"][key] = stamp
        for key, mtime, _ in c["reports"]:
            self.state["reports"][key] = mtime
        for sid, stamp, _ in c["aim_sessions"]:
            self.state["aim"][sid] = stamp
        if "catalog" in body:
            self.state["catalog"] = cat["version"]
        if "aim_performance" in body:
            self.state["aim_perf"] = perf[0]
        self._save_state()
        return {"commands": len(done), "demos": len(taken), "matches": len(c["matches"]),
                "reports": len(reports), "aim": len(c["aim_sessions"]), "playing": playing}


def sync_loop(agent: CloudAgent, stop: threading.Event, interval: float = 30.0, *,
              once: bool = False, on_status=None) -> None:
    """Sync every ``interval`` s until ``stop`` is set. ``on_status(ok, text)`` reports each
    round (the desktop app shows it)."""
    while not stop.is_set():
        try:
            res = agent.sync_once()
            log.info("synced: %s", res)
            ok, text = True, "synced"
        except httpx.HTTPStatusError as e:
            code = e.response.status_code
            ok, text = False, f"site answered {code}" + (" (wrong agent token?)"
                                                        if code == 401 else "")
            log.error(text)
        except httpx.HTTPError as e:
            ok, text = False, f"site unreachable: {e}"
            log.warning(text)
        except Exception as e:  # keep the loop alive; the log has the details
            ok, text = False, f"sync failed: {e}"
            log.exception("sync failed")
        if on_status:
            on_status(ok, text)
        if once:
            break
        stop.wait(interval)


# ---- CLI ---------------------------------------------------------------------------------------
def _config_path(paths: ReplayPaths) -> Path:
    return paths.home / "agent.json"


ANALYZER_URL = "https://deadlock-analyzer.kszostak1997.workers.dev"


def load_config(paths: ReplayPaths) -> dict:
    """{"url", "token"} from agent.json, overridden by DEADLOCK_ANALYZER_URL and
    DEADLOCK_AGENT_TOKEN."""
    try:
        cfg = json.loads(_config_path(paths).read_text("utf-8"))
    except (OSError, ValueError):
        cfg = {}
    env = {"url": "DEADLOCK_ANALYZER_URL", "token": "DEADLOCK_AGENT_TOKEN"}
    out = {k: os.environ.get(v) or cfg.get(k, "") for k, v in env.items()}
    out["url"] = out["url"] or ANALYZER_URL
    return out


def save_config(paths: ReplayPaths, url: str, token: str) -> None:
    _config_path(paths).write_text(json.dumps({"url": url, "token": token}), "utf-8")


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="deadlock-agent",
                                description="Sync this PC with the Cloudflare site.")
    p.add_argument("--home", help="ReplayCoach data folder (default: the usual one)")
    p.add_argument("--aim-home", help="AimCoach data folder (default: the usual one)")
    p.add_argument("--interval", type=float, default=30.0)
    p.add_argument("--no-worker", action="store_true",
                   help="only sync; use when `replaycoach run` is already running")
    p.add_argument("--once", action="store_true", help="sync once and exit")
    p.add_argument("-v", "--verbose", action="store_true")
    sub = p.add_subparsers(dest="cmd")
    s = sub.add_parser("setup", help="save the agent token and the site URL")
    s.add_argument("token", help="the AGENT_TOKEN secret set on the Worker")
    s.add_argument("--analyzer-url", default=ANALYZER_URL)
    args = p.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    replay = (ReplayPaths(Path(args.home)) if args.home else ReplayPaths.default()).ensure()
    aim = AimPaths(Path(args.aim_home)) if args.aim_home else AimPaths.default()

    if args.cmd == "setup":
        save_config(replay, args.analyzer_url, args.token)
        print(f"saved to {_config_path(replay)}; now run: deadlock-agent")
        return
    cfg = load_config(replay)
    if not (cfg["url"] and cfg["token"]):
        sys.exit("not set up: run `deadlock-agent setup AGENT_TOKEN`")

    lower_priority()
    agent = CloudAgent(cfg["url"], cfg["token"], replay, aim)
    worker = None
    if not args.no_worker and not args.once:
        from replaycoach.jobs import Pipeline, Worker

        settings = lambda: ReplaySettings.load(replay.settings)  # noqa: E731
        worker = Worker(Pipeline(ReplayDb(replay.db), replay, settings),
                        pause_when=lambda: settings().pause_while_playing and game_running())
        worker.start()
    stop = threading.Event()
    try:
        sync_loop(agent, stop, args.interval, once=args.once)
    except KeyboardInterrupt:
        pass
    finally:
        if worker:
            worker.stop()


if __name__ == "__main__":
    main()
