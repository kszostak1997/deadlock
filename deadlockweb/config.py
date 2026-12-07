"""Server settings, all from environment variables (12-factor; see deploy/.env.example)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def _ids(raw: str) -> list[str]:
    return [x.strip() for x in raw.replace(";", ",").split(",") if x.strip()]


@dataclass(frozen=True)
class SiteConfig:
    data_dir: Path = Path("/data")
    host: str = "0.0.0.0"
    port: int = 8000
    # HTTP Basic password for the whole site (user name is ignored). Until Steam login and
    # per-user data exist, set this so strangers can't spend the deadlock-api budget.
    site_password: str = ""
    # Players ReplayCoach starts tracking on boot (Steam profile links, SteamID64 or SteamID3).
    seed_players: list[str] = field(default_factory=list)
    top_matches_url: str = "https://deadlock-builds.kszostak1997.workers.dev/"
    run_workers: bool = True

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> SiteConfig:
        e = os.environ if env is None else env
        return cls(
            data_dir=Path(e.get("DEADLOCK_DATA", "/data")),
            host=e.get("HOST", "0.0.0.0"),
            port=int(e.get("PORT", "8000")),
            site_password=e.get("SITE_PASSWORD", ""),
            seed_players=_ids(e.get("SEED_PLAYERS", "")),
            top_matches_url=e.get("TOP_MATCHES_URL", cls.top_matches_url),
            run_workers=e.get("RUN_WORKERS", "1") not in ("0", "false", "no"),
        )

    @property
    def replay_home(self) -> Path:
        return self.data_dir / "replaycoach"

    @property
    def aim_home(self) -> Path:
        return self.data_dir / "aimcoach"
