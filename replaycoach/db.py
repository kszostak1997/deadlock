"""SQLite storage: tracked players, matches, metrics, benchmark samples, jobs and key/value.

The job queue and key/value methods are AimCoach's (``aimcoach.db.Database``); only the
schema and the match/player/metric tables are ReplayCoach's own.
"""

from __future__ import annotations

import sqlite3
import time
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from aimcoach.db import Database as _BaseDatabase

SCHEMA = """
CREATE TABLE IF NOT EXISTS players (
    account_id INTEGER PRIMARY KEY,     -- SteamID3
    name TEXT,
    avatar TEXT,
    added_at REAL NOT NULL,
    last_polled_at REAL,
    last_seen_match_id INTEGER,
    active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS matches (
    match_id INTEGER NOT NULL,
    account_id INTEGER NOT NULL,        -- the tracked player this report is for
    start_time REAL,
    duration_s REAL,
    hero_id INTEGER,
    result TEXT,                        -- win|loss|null
    kills INTEGER, deaths INTEGER, assists INTEGER, net_worth INTEGER,
    last_hits INTEGER, denies INTEGER,
    status TEXT NOT NULL DEFAULT 'pending',
        -- pending|metadata|downloading|downloaded|parsed|analyzed|metadata_only|error
    error TEXT,
    demo_path TEXT,
    parsed_dir TEXT,
    score REAL,                         -- overall pro-percentile score, 0..100
    updated_at REAL,
    PRIMARY KEY (match_id, account_id)
);
CREATE INDEX IF NOT EXISTS matches_by_player ON matches(account_id, start_time);

-- One row per (match, player, metric). Used for reports, trends and the benchmark alike.
CREATE TABLE IF NOT EXISTS metrics (
    match_id INTEGER NOT NULL,
    account_id INTEGER NOT NULL,
    hero_id INTEGER,
    metric TEXT NOT NULL,
    value REAL,
    PRIMARY KEY (match_id, account_id, metric)
);

-- Pro roster (seeded from pros.toml) and the pro matches we analysed.
CREATE TABLE IF NOT EXISTS pros (
    account_id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    team TEXT,
    region TEXT
);
CREATE TABLE IF NOT EXISTS bench_matches (
    match_id INTEGER NOT NULL,
    account_id INTEGER NOT NULL,
    hero_id INTEGER,
    start_time REAL,
    kind TEXT,                           -- league|pub
    status TEXT NOT NULL DEFAULT 'pending',  -- pending|analyzed|skipped|error
    error TEXT,
    updated_at REAL,
    PRIMARY KEY (match_id, account_id)
);
CREATE TABLE IF NOT EXISTS bench_samples (
    match_id INTEGER NOT NULL,
    account_id INTEGER NOT NULL,
    hero_id INTEGER,
    kind TEXT,
    metric TEXT NOT NULL,
    value REAL,
    start_time REAL,
    PRIMARY KEY (match_id, account_id, metric)
);
CREATE INDEX IF NOT EXISTS bench_by_metric ON bench_samples(metric, hero_id);

CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    payload TEXT NOT NULL,
    dedupe_key TEXT UNIQUE,
    status TEXT NOT NULL DEFAULT 'queued',
    attempts INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL DEFAULT 6,
    run_after REAL NOT NULL,
    last_error TEXT,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS jobs_ready ON jobs(status, run_after);

CREATE TABLE IF NOT EXISTS kv (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


class Database(_BaseDatabase):
    def __init__(self, path: Path):  # noqa: D107 - replaces the AimCoach schema
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as c:
            c.executescript(SCHEMA)

    # ---- players ---------------------------------------------------------------------------
    def add_player(self, account_id: int, name: str = "", avatar: str = "") -> None:
        with self.connect() as c:
            c.execute(
                "INSERT INTO players(account_id, name, avatar, added_at) VALUES(?,?,?,?) "
                "ON CONFLICT(account_id) DO UPDATE SET active=1, "
                "name=COALESCE(NULLIF(excluded.name, ''), name), "
                "avatar=COALESCE(NULLIF(excluded.avatar, ''), avatar)",
                (int(account_id), name, avatar, time.time()),
            )

    def remove_player(self, account_id: int) -> None:
        with self.connect() as c:
            c.execute("UPDATE players SET active=0 WHERE account_id=?", (int(account_id),))

    def list_players(self, active_only: bool = True) -> list[sqlite3.Row]:
        q = "SELECT * FROM players" + (" WHERE active=1" if active_only else "")
        with self.connect() as c:
            return c.execute(q + " ORDER BY added_at").fetchall()

    def get_player(self, account_id: int) -> sqlite3.Row | None:
        with self.connect() as c:
            return c.execute("SELECT * FROM players WHERE account_id=?",
                             (int(account_id),)).fetchone()

    def update_player(self, account_id: int, **fields: Any) -> None:
        sets = ", ".join(f"{k}=?" for k in fields)
        with self.connect() as c:
            c.execute(f"UPDATE players SET {sets} WHERE account_id=?",
                      (*fields.values(), int(account_id)))

    # ---- matches ---------------------------------------------------------------------------
    def upsert_match(self, match_id: int, account_id: int, **fields: Any) -> None:  # type: ignore[override]
        fields["updated_at"] = time.time()
        cols = ", ".join(fields)
        marks = ", ".join("?" for _ in fields)
        updates = ", ".join(f"{k}=COALESCE(excluded.{k}, {k})" for k in fields)
        with self.connect() as c:
            c.execute(
                f"INSERT INTO matches(match_id, account_id, {cols}) VALUES(?, ?, {marks}) "
                f"ON CONFLICT(match_id, account_id) DO UPDATE SET {updates}",
                (int(match_id), int(account_id), *fields.values()),
            )

    def update_match(self, match_id: int, account_id: int | None = None,  # type: ignore[override]
                     **fields: Any) -> None:
        """Update one player's row, or every tracked player's row of a match."""
        fields["updated_at"] = time.time()
        sets = ", ".join(f"{k}=?" for k in fields)
        where, args = "match_id=?", [int(match_id)]
        if account_id is not None:
            where += " AND account_id=?"
            args.append(int(account_id))
        with self.connect() as c:
            c.execute(f"UPDATE matches SET {sets} WHERE {where}", (*fields.values(), *args))

    def get_match(self, match_id: int, account_id: int | None = None  # type: ignore[override]
                  ) -> sqlite3.Row | None:
        with self.connect() as c:
            if account_id is None:
                return c.execute("SELECT * FROM matches WHERE match_id=? LIMIT 1",
                                 (int(match_id),)).fetchone()
            return c.execute("SELECT * FROM matches WHERE match_id=? AND account_id=?",
                             (int(match_id), int(account_id))).fetchone()

    def match_rows(self, match_id: int) -> list[sqlite3.Row]:
        with self.connect() as c:
            return c.execute("SELECT * FROM matches WHERE match_id=?",
                             (int(match_id),)).fetchall()

    def list_matches(self, account_id: int | None = None,  # type: ignore[override]
                     limit: int = 200) -> list[sqlite3.Row]:
        q = ("SELECT m.*, p.name AS player_name FROM matches m "
             "LEFT JOIN players p ON p.account_id = m.account_id")
        args: list[Any] = []
        if account_id is not None:
            q += " WHERE m.account_id=?"
            args.append(int(account_id))
        q += " ORDER BY m.start_time DESC, m.match_id DESC LIMIT ?"
        args.append(limit)
        with self.connect() as c:
            return c.execute(q, args).fetchall()

    # ---- metrics ---------------------------------------------------------------------------
    def save_metrics(self, match_id: int, account_id: int, hero_id: int | None,
                     values: dict[str, float | None]) -> None:
        rows = [(int(match_id), int(account_id), hero_id, k, _num(v))
                for k, v in values.items()]
        with self.connect() as c:
            c.execute("DELETE FROM metrics WHERE match_id=? AND account_id=?",
                      (int(match_id), int(account_id)))
            c.executemany("INSERT INTO metrics VALUES(?,?,?,?,?)", rows)

    def get_metrics(self, match_id: int, account_id: int) -> dict[str, float | None]:
        with self.connect() as c:
            rows = c.execute("SELECT metric, value FROM metrics WHERE match_id=? AND "
                             "account_id=?", (int(match_id), int(account_id))).fetchall()
        return {r["metric"]: r["value"] for r in rows}

    def metric_history(self, account_id: int, metric: str, limit: int = 30
                       ) -> list[sqlite3.Row]:
        with self.connect() as c:
            return c.execute(
                "SELECT m.match_id, m.start_time, m.hero_id, x.value FROM metrics x "
                "JOIN matches m ON m.match_id=x.match_id AND m.account_id=x.account_id "
                "WHERE x.account_id=? AND x.metric=? AND x.value IS NOT NULL "
                "ORDER BY m.start_time DESC LIMIT ?", (int(account_id), metric, limit),
            ).fetchall()

    # ---- benchmark -------------------------------------------------------------------------
    def set_pros(self, pros: Iterable[tuple[int, str, str, str]]) -> None:
        with self.connect() as c:
            c.execute("DELETE FROM pros")
            c.executemany("INSERT OR REPLACE INTO pros VALUES(?,?,?,?)", list(pros))

    def list_pros(self) -> list[sqlite3.Row]:
        with self.connect() as c:
            return c.execute("SELECT * FROM pros ORDER BY region, team, name").fetchall()

    def upsert_bench_match(self, match_id: int, account_id: int, **fields: Any) -> None:
        fields["updated_at"] = time.time()
        cols = ", ".join(fields)
        marks = ", ".join("?" for _ in fields)
        updates = ", ".join(f"{k}=COALESCE(excluded.{k}, {k})" for k in fields)
        with self.connect() as c:
            c.execute(
                f"INSERT INTO bench_matches(match_id, account_id, {cols}) "
                f"VALUES(?, ?, {marks}) ON CONFLICT(match_id, account_id) DO UPDATE SET "
                f"{updates}", (int(match_id), int(account_id), *fields.values()))

    def bench_matches(self, status: str | None = None) -> list[sqlite3.Row]:
        q, args = "SELECT * FROM bench_matches", []
        if status:
            q += " WHERE status=?"
            args.append(status)
        with self.connect() as c:
            return c.execute(q + " ORDER BY start_time DESC", args).fetchall()

    def save_bench_samples(self, match_id: int, account_id: int, hero_id: int | None,
                           kind: str, start_time: float | None,
                           values: dict[str, float | None]) -> None:
        rows = [(int(match_id), int(account_id), hero_id, kind, k, _num(v), start_time)
                for k, v in values.items() if _num(v) is not None]
        with self.connect() as c:
            c.execute("DELETE FROM bench_samples WHERE match_id=? AND account_id=?",
                      (int(match_id), int(account_id)))
            c.executemany("INSERT INTO bench_samples VALUES(?,?,?,?,?,?,?)", rows)

    def bench_values(self, metric: str, hero_id: int | None = None,
                     min_start_time: float = 0) -> list[float]:
        q = ("SELECT value FROM bench_samples WHERE metric=? AND value IS NOT NULL "
             "AND COALESCE(start_time, 0) >= ?")
        args: list[Any] = [metric, min_start_time]
        if hero_id is not None:
            q += " AND hero_id=?"
            args.append(int(hero_id))
        with self.connect() as c:
            return [r[0] for r in c.execute(q, args).fetchall()]

    def bench_counts(self) -> list[sqlite3.Row]:
        with self.connect() as c:
            return c.execute(
                "SELECT hero_id, kind, COUNT(DISTINCT match_id || ':' || account_id) AS n "
                "FROM bench_samples GROUP BY hero_id, kind ORDER BY n DESC").fetchall()


def _num(v: Any) -> float | None:
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if f == f and abs(f) != float("inf") else None
