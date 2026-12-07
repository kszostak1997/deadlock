"""Durable pipeline (same design as AimCoach's): every step is a job in SQLite, so a crash,
reboot or rate limit only delays work. Handlers are idempotent.

    poll_players ─► poll_player ─► fetch_metadata ─► download_replay ─► parse_demo ─► analyze_match
    bench_poll ───────────────────────────────► download_replay ─► … ─► (bench samples)
"""

from __future__ import annotations

import json
import logging
import threading
import time
import traceback
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

from aimcoach.db import Job
from aimcoach.deadlock import fetch, steam
from aimcoach.deadlock.parse import DemoParseError
from aimcoach.jobs import Permanent

from .analysis.context import PlayerNotFound
from .analysis.metadata import basic_fields
from .analysis.report import analyze_metadata, analyze_parsed, read_report, write_report
from .benchmark import compare as cmp
from .benchmark.roster import load_roster, roster_accounts
from .config import Settings
from .db import Database
from .deadlock.api import (
    RC_KEY_LIMITS,
    RC_NO_KEY_LIMITS,
    ApiError,
    DeadlockApi,
    NotFound,
    RateLimited,
    RateLimiter,
)
from .deadlock.parse import load_parsed, parse_demo
from .paths import Paths

log = logging.getLogger(__name__)

PRIVATE_LOBBY = 2          # ECitadelMatchMode; league games are played in private lobbies
ITEMS_CATALOG_TTL_S = 86400
BENCH_INTERVAL_S = 6 * 3600


@dataclass
class Pipeline:
    db: Database
    paths: Paths
    settings: Callable[[], Settings]
    http: httpx.Client | None = None
    demo_factory: Callable[[str], Any] | None = None
    name_lookup: Callable[[], dict] | None = None
    api_override: DeadlockApi | None = None
    on_match_ready: Callable[[int, int], None] | None = None
    handlers: dict[str, Callable[[dict], None]] = field(init=False)

    def __post_init__(self) -> None:
        self.handlers = {
            "poll_players": self.poll_players,
            "poll_player": self.poll_player,
            "fetch_metadata": self.fetch_metadata,
            "download_replay": self.download_replay,
            "parse_demo": self.parse_demo,
            "analyze_match": self.analyze_match,
            "bench_poll": self.bench_poll,
            "items_catalog": self.items_catalog,
            "cleanup": self.cleanup,
        }

    # ---- helpers ---------------------------------------------------------------------------
    def api(self) -> DeadlockApi:
        if self.api_override is not None:
            return self.api_override
        s = self.settings()
        limiter = RateLimiter(
            RC_KEY_LIMITS if s.deadlock_api_key else RC_NO_KEY_LIMITS,
            load=lambda k: self.db.kv_get(f"ratelimit:{k}"),
            save=lambda k, v: self.db.kv_set(f"ratelimit:{k}", v),
        )
        return DeadlockApi(s.deadlock_api_base, api_key=s.deadlock_api_key, limiter=limiter,
                           client=self.http)

    def steam_path(self) -> Path | None:
        return steam.find_steam_path(self.settings().steam_path)

    def replay_folders(self) -> list[Path]:
        return steam.replay_folder_candidates(self.steam_path(), self.settings().replay_folder)

    def demo_path(self, match_id: int) -> Path:
        return self.paths.demos / f"{match_id}.dem"

    def report_path(self, match_id: int, account_id: int) -> Path:
        return self.paths.match_dir(match_id) / f"report_{account_id}.json"

    def catalog(self) -> dict[int, dict]:
        p = self.paths.home / "items.json"
        try:
            return {int(k): v for k, v in json.loads(p.read_text("utf-8")).items()}
        except (OSError, ValueError):
            return {}

    def tracked(self) -> set[int]:
        return {int(p["account_id"]) for p in self.db.list_players()}

    # ---- detecting new matches -------------------------------------------------------------
    def poll_players(self, p: dict) -> None:
        for pl_ in self.db.list_players():
            self.db.enqueue("poll_player", {"account_id": pl_["account_id"]},
                            dedupe_key=f"poll:{pl_['account_id']}")

    def poll_player(self, p: dict) -> None:
        acct = int(p["account_id"])
        player = self.db.get_player(acct)
        if player is None or not player["active"]:
            return
        s = self.settings()
        history = self.api().history(acct, force_refetch=bool(p.get("force")))
        first_poll = player["last_polled_at"] is None
        known = {r["match_id"] for r in self.db.list_matches(acct, limit=5000)}
        new = [h for h in sorted(history, key=lambda h: -h.start_time)
               if h.match_id not in known]
        if first_poll:   # backfill a few recent games, not the whole history
            cutoff = time.time() - s.backfill_days * 86400
            new = [h for h in new if h.start_time >= cutoff][: s.backfill_max_matches]
        else:
            new = [h for h in new if h.start_time >= float(player["added_at"]) - 86400]
        for h in new:
            self.db.upsert_match(h.match_id, acct, start_time=h.start_time,
                                 duration_s=h.duration_s, hero_id=h.hero_id, result=h.result,
                                 kills=h.kills, deaths=h.deaths, assists=h.assists,
                                 net_worth=h.net_worth, last_hits=h.last_hits,
                                 denies=h.denies, status="pending")
            self.db.enqueue("fetch_metadata", {"match_id": h.match_id},
                            dedupe_key=f"meta:{h.match_id}", max_attempts=8)
        self.db.update_player(acct, last_polled_at=time.time(),
                              last_seen_match_id=max((h.match_id for h in history), default=None))

    # ---- metadata (quick report) -----------------------------------------------------------
    def fetch_metadata(self, p: dict) -> None:
        mid = int(p["match_id"])
        out = self.paths.match_dir(mid) / "metadata.json"
        if out.exists():
            meta = json.loads(out.read_text("utf-8"))
        else:
            meta = self.api().metadata(mid)       # NotFound -> retried with backoff
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(json.dumps(meta), "utf-8")
        catalog = self.catalog()
        for row in self.db.match_rows(mid):
            acct = int(row["account_id"])
            fields = {k: v for k, v in basic_fields(meta, acct).items() if v is not None}
            if row["status"] in ("pending", "metadata", "metadata_only", "error"):
                fields["status"] = "metadata"
            self.db.update_match(mid, acct, **fields)
            if row["status"] == "analyzed":
                continue
            res = analyze_metadata(meta, acct, catalog)
            self._store(mid, acct, fields.get("hero_id") or row["hero_id"], res, "metadata")
        self.db.enqueue("download_replay", {"match_id": mid}, dedupe_key=f"download:{mid}")

    # ---- replay ----------------------------------------------------------------------------
    def download_replay(self, p: dict) -> None:
        mid = int(p["match_id"])
        dest = self.demo_path(mid)
        if not dest.exists():
            self.db.update_match(mid, status="downloading", error=None)
            local = fetch.find_local_replays(self.replay_folders()).get(mid)
            if local:
                fetch.import_local_replay(local, dest)
            else:
                url = self._replay_url(mid)
                fetch.download_replay(url, dest, self.http)
        self.db.update_match(mid, status="downloaded", demo_path=str(dest), error=None)
        self.db.enqueue("parse_demo", {"match_id": mid}, dedupe_key=f"parse:{mid}")

    def _replay_url(self, mid: int) -> str:
        """Replay URL, asked for once per match: salts calls are rate limited (3/hour without
        an API key), so a retried download must not spend another one."""
        saved = self.paths.match_dir(mid) / "replay_url.txt"
        if saved.exists() and (url := saved.read_text("utf-8").strip()):
            return url
        cached = fetch.scan_steam_cache(fetch.steam_cache_dirs(self.steam_path())).get(mid)
        if cached:
            url = cached.url
        else:
            try:
                url = self.api().salts(mid).replay_url()
            except RateLimited as e:
                # Show "waiting" instead of a download that looks stuck.
                self.db.update_match(mid, status="metadata",
                                     error=f"waiting for a replay link: {e}")
                raise
        saved.parent.mkdir(parents=True, exist_ok=True)
        saved.write_text(url, "utf-8")
        return url

    def parse_demo(self, p: dict) -> None:
        mid = int(p["match_id"])
        kw: dict[str, Any] = {}
        if self.demo_factory:
            kw["demo_factory"] = self.demo_factory
        if self.name_lookup:
            kw["name_lookup"] = self.name_lookup
        try:
            parsed = parse_demo(self.demo_path(mid), self.paths.match_dir(mid), **kw)
        except DemoParseError as e:
            self.db.update_match(mid, status="error", error=str(e))
            raise Permanent(str(e)) from e
        self.db.update_match(mid, status="parsed", parsed_dir=str(parsed.dir))
        self.db.enqueue("analyze_match", {"match_id": mid}, dedupe_key=f"analyze:{mid}")

    def analyze_match(self, p: dict) -> None:
        mid = int(p["match_id"])
        parsed = load_parsed(self.paths.match_dir(mid))
        catalog = self.catalog()
        for row in self.db.match_rows(mid):
            acct = int(row["account_id"])
            try:
                ctx, res = analyze_parsed(parsed, acct, catalog)
            except PlayerNotFound as e:
                self.db.update_match(mid, acct, status="metadata_only", error=str(e))
                continue
            self._store(mid, acct, ctx.hero_id, res, "replay")
            self.db.update_match(mid, acct, status="analyzed", error=None, hero_id=ctx.hero_id)
            if self.on_match_ready:
                self.on_match_ready(mid, acct)
        for b in self.db.bench_matches():
            if int(b["match_id"]) != mid:
                continue
            try:
                ctx, res = analyze_parsed(parsed, int(b["account_id"]), catalog)
            except PlayerNotFound as e:
                self.db.upsert_bench_match(mid, int(b["account_id"]), status="error",
                                           error=str(e))
                continue
            self.db.save_bench_samples(mid, int(b["account_id"]), ctx.hero_id, b["kind"],
                                       b["start_time"], res.metrics)
            self.db.upsert_bench_match(mid, int(b["account_id"]), status="analyzed",
                                       hero_id=ctx.hero_id)

    def _store(self, mid: int, acct: int, hero_id: int | None, res, tier: str) -> None:
        self.db.save_metrics(mid, acct, hero_id, res.metrics)
        s = self.settings()
        since = time.time() - max(s.bench_max_age_days, 1) * 86400 * 3
        comp = cmp.compare(self.db, res.metrics, hero_id, min_start_time=since)
        scores = cmp.category_scores(comp)
        overall = cmp.overall_score(scores)
        write_report(self.report_path(mid, acct), res, tier, {
            "hero_id": hero_id,
            "scores": scores, "overall": overall, "gap": cmp.pro_gap(comp),
            "compare": {k: vars(v) for k, v in comp.items()},
        })
        self.db.update_match(mid, acct, score=overall)

    def rescore(self, mid: int, acct: int) -> dict | None:
        """Recompute the pro comparison for an existing report (after the benchmark grew)."""
        rep = read_report(self.report_path(mid, acct))
        if not rep:
            return None
        from .analysis.context import Result

        res = Result(rep.get("metrics", {}), rep.get("charts", {}), rep.get("notes", []))
        self._store(mid, acct, rep.get("hero_id"), res, rep.get("tier", "replay"))
        return read_report(self.report_path(mid, acct))

    # ---- benchmark -------------------------------------------------------------------------
    def bench_poll(self, p: dict) -> None:
        s = self.settings()
        pros = roster_accounts(load_roster(self.paths.roster))
        self.db.set_pros((a, pro.name, pro.team, pro.region) for a, pro in pros.items())
        if not pros:
            return
        cutoff = time.time() - s.bench_max_age_days * 86400
        per_hero: dict[int, int] = {}
        for b in self.db.bench_matches():
            if b["hero_id"] is not None and b["status"] in ("pending", "analyzed"):
                per_hero[int(b["hero_id"])] = per_hero.get(int(b["hero_id"]), 0) + 1
        api = self.api()
        candidates = []
        for acct in pros:
            try:
                hist = api.history(acct)
            except NotFound:
                continue
            for h in hist:
                if h.start_time < cutoff:
                    continue
                league = h.match_mode == PRIVATE_LOBBY
                if not league and not s.bench_include_pubs:
                    continue
                candidates.append((0 if league else 1, -h.start_time, acct, h, league))
        candidates.sort(key=lambda c: (c[0], c[1]))      # league games first, newest first
        known = {(int(b["match_id"]), int(b["account_id"])) for b in self.db.bench_matches()}
        for _, _, acct, h, league in candidates:
            if (h.match_id, acct) in known or h.hero_id is None:
                continue
            if per_hero.get(h.hero_id, 0) >= s.bench_matches_per_hero:
                continue
            per_hero[h.hero_id] = per_hero.get(h.hero_id, 0) + 1
            self.db.upsert_bench_match(h.match_id, acct, hero_id=h.hero_id,
                                       start_time=h.start_time,
                                       kind="league" if league else "pub", status="pending")
            dem = self.demo_path(h.match_id)
            if Path(self.paths.match_dir(h.match_id), "meta.json").exists():
                self.db.enqueue("analyze_match", {"match_id": h.match_id},
                                dedupe_key=f"analyze:{h.match_id}")
            elif dem.exists():
                self.db.enqueue("parse_demo", {"match_id": h.match_id},
                                dedupe_key=f"parse:{h.match_id}")
            else:
                self.db.enqueue("download_replay", {"match_id": h.match_id},
                                dedupe_key=f"download:{h.match_id}", delay_s=0)

    def items_catalog(self, p: dict) -> None:
        api = self.api()
        data = api._get("/v1/assets/items")
        if not isinstance(data, list):
            raise Permanent("items catalog is not a list")
        out = {}
        for it in data:
            if not isinstance(it, dict) or "id" not in it:
                continue
            out[int(it["id"])] = {
                "name": it.get("name") or it.get("class_name"),
                "class_name": it.get("class_name"),
                "tier": it.get("item_tier"),
                "cost": it.get("cost"),
                "slot": it.get("item_slot_type"),
                "is_active": bool(it.get("is_active_item") or it.get("activation") in
                                  ("instant_cast", "press", "press_toggle", "hold_toggle")),
                "type": it.get("type"),
            }
        p_ = self.paths.home / "items.json"
        p_.write_text(json.dumps(out), "utf-8")
        try:
            heroes = api._get("/v1/assets/heroes")
            names = {int(h["id"]): h.get("name") for h in heroes
                     if isinstance(h, dict) and "id" in h}
            (self.paths.home / "heroes.json").write_text(json.dumps(names), "utf-8")
        except (ApiError, TypeError, ValueError) as e:
            log.info("hero names unavailable: %s", e)
        self.db.kv_set("items_catalog_at", time.time())

    def cleanup(self, p: dict) -> None:
        fetch.cleanup_demos(self.paths.demos, self.settings().demo_retention_days)

    # ---- running ---------------------------------------------------------------------------
    def run_job(self, job: Job) -> None:
        handler = self.handlers.get(job.kind)
        if handler is None:
            self.db.fail(job.id, f"unknown job kind {job.kind}")
            return
        try:
            handler(job.payload)
        except RateLimited as e:
            self.db.retry(job, str(e), delay_s=e.retry_after_s, count_attempt=False)
        except Permanent as e:
            self.db.fail(job.id, str(e))
        except ApiError as e:
            if not e.retryable or not self.db.retry(job, str(e)):
                self._give_up(job, str(e))
        except Exception as e:
            log.exception("job %s failed", job.kind)
            msg = f"{type(e).__name__}: {e}\n{traceback.format_exc(limit=5)}"
            if not self.db.retry(job, msg):
                self._give_up(job, msg)
        else:
            self.db.complete(job.id)

    def _give_up(self, job: Job, error: str) -> None:
        self.db.fail(job.id, error)
        mid = job.payload.get("match_id")
        if mid is None:
            return
        short = error.splitlines()[0][:300]
        if job.kind == "download_replay":
            self.db.update_match(int(mid), status="metadata_only",
                                 error=f"replay unavailable after retries: {short}")
            for b in self.db.bench_matches("pending"):
                if int(b["match_id"]) == int(mid):
                    self.db.upsert_bench_match(int(mid), int(b["account_id"]), status="skipped",
                                               error=short)
        elif job.kind == "fetch_metadata":
            self.db.update_match(int(mid), status="pending", error=f"no metadata yet: {short}")
            self.db.enqueue("download_replay", {"match_id": int(mid)},
                            dedupe_key=f"download:{mid}")

    def run_pending(self, max_jobs: int = 1000, now: float | None = None) -> int:
        n = 0
        while n < max_jobs and (job := self.db.claim(now)):
            self.run_job(job)
            n += 1
        return n


class Worker:
    """Background thread: drains the queue and schedules polling, benchmark and cleanup."""

    def __init__(self, pipeline: Pipeline, idle_s: float = 3.0,
                 pause_when: Callable[[], bool] | None = None):
        self.pipeline = pipeline
        self.idle_s = idle_s
        # While this returns True (Deadlock is running) no jobs run, so parsing never costs
        # frames; the backlog is worked off after the game closes.
        self.pause_when = pause_when
        self.paused = False
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._last: dict[str, float] = {}

    def start(self) -> None:
        self.pipeline.db.recover_running()
        self._thread = threading.Thread(target=self._run, name="replaycoach-worker",
                                        daemon=True)
        self._thread.start()

    def _every(self, kind: str, interval_s: float) -> None:
        if time.time() - self._last.get(kind, 0) >= interval_s:
            self.pipeline.db.enqueue(kind, {}, dedupe_key=kind)
            self._last[kind] = time.time()

    def tick(self) -> None:
        s = self.pipeline.settings()
        self._every("poll_players", max(30, s.poll_interval_s))
        self._every("items_catalog", ITEMS_CATALOG_TTL_S)
        self._every("bench_poll", BENCH_INTERVAL_S)
        self._every("cleanup", 86400)

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                paused = bool(self.pause_when and self.pause_when())
            except Exception:
                paused = False
            if paused != self.paused:
                log.info("Deadlock is %s: jobs %s", "running" if paused else "closed",
                         "paused" if paused else "resumed")
                self.paused = paused
            if paused:
                self._stop.wait(15)
                continue
            try:
                self.tick()
                ran = self.pipeline.run_pending(max_jobs=20)
            except Exception:
                log.exception("worker loop error")
                ran = 0
            if not ran:
                self._stop.wait(self.idle_s)

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=10)


def retry_match(db: Database, paths: Paths, match_id: int) -> None:
    """User pressed Retry: start over from whatever stage is missing."""
    d = paths.match_dir(match_id)
    if (d / "meta.json").exists():
        db.enqueue("analyze_match", {"match_id": match_id}, dedupe_key=f"analyze:{match_id}")
    elif (paths.demos / f"{match_id}.dem").exists():
        db.enqueue("parse_demo", {"match_id": match_id}, dedupe_key=f"parse:{match_id}")
    elif (d / "metadata.json").exists():
        db.enqueue("download_replay", {"match_id": match_id},
                   dedupe_key=f"download:{match_id}")
    else:
        db.enqueue("fetch_metadata", {"match_id": match_id}, dedupe_key=f"meta:{match_id}")
    db.update_match(match_id, status="pending", error=None)
