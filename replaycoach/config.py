"""User settings, stored as JSON next to the database (same pattern as AimCoach)."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, fields
from pathlib import Path


@dataclass
class Settings:
    deadlock_api_key: str = ""
    deadlock_api_base: str = "https://api.deadlock-api.com"
    # How often each tracked player's match history is checked for new matches.
    poll_interval_s: int = 180
    # Only matches newer than this many days are pulled when a player is first added.
    backfill_days: int = 3
    backfill_max_matches: int = 5
    # Overrides for things auto-detected (blank = auto).
    steam_path: str = ""
    replay_folder: str = ""
    demo_retention_days: int = 7
    # Benchmark: how many pro replays to analyze per hero, and how old they may be.
    bench_matches_per_hero: int = 20
    bench_max_age_days: int = 30
    bench_include_pubs: bool = True
    web_port: int = 8766
    # Don't download or parse while Deadlock is running; catch up after the game closes.
    pause_while_playing: bool = True

    @classmethod
    def load(cls, path: Path) -> Settings:
        if not path.exists():
            return cls().with_env()
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return cls().with_env()
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in raw.items() if k in known}).with_env()

    def with_env(self) -> Settings:
        """Server deployments pass secrets as env vars instead of settings.json."""
        if key := os.environ.get("DEADLOCK_API_KEY"):
            self.deadlock_api_key = key
        return self

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")
        tmp.replace(path)
