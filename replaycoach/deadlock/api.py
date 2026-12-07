"""deadlock-api.com client for ReplayCoach: AimCoach's client plus metadata, search and
analytics. Endpoint shapes checked against the published OpenAPI spec (2026-12-07); the
build sandbox could not call the API, so responses are validated defensively.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from aimcoach.deadlock.api import (  # noqa: F401 - re-exported for jobs.py
    KEY_LIMITS,
    NO_KEY_LIMITS,
    ApiDisabled,
    ApiError,
    InvalidResponse,
    NotFound,
    RateLimited,
    RateLimiter,
    Salts,
    ServerError,
    _int,
)
from aimcoach.deadlock.api import (
    DeadlockApi as _BaseApi,
)
from aimcoach.deadlock.steam import STEAMID64_BASE

USER_AGENT = "ReplayCoach/0.1 (+local Deadlock replay analyzer)"

# Rate-limit buckets (per hour). Stored history is cheap (100 req/s by IP); salts from Steam
# and forced history refreshes are the scarce ones.
RC_NO_KEY_LIMITS = {**NO_KEY_LIMITS, "history": 600, "metadata": 600, "analytics": 120}
RC_KEY_LIMITS = {**KEY_LIMITS, "history": 3000, "metadata": 3000, "analytics": 600}


@dataclass(frozen=True)
class HistoryEntry:
    match_id: int
    account_id: int | None
    start_time: float
    duration_s: float | None
    hero_id: int | None
    kills: int | None = None
    deaths: int | None = None
    assists: int | None = None
    net_worth: int | None = None
    last_hits: int | None = None
    denies: int | None = None
    result: str | None = None       # win|loss
    match_mode: int | None = None


def parse_history(data: Any) -> list[HistoryEntry]:
    if isinstance(data, dict):
        for k in ("matches", "data", "match_history"):
            if isinstance(data.get(k), list):
                data = data[k]
                break
    if not isinstance(data, list):
        raise InvalidResponse("match history is not a list")
    out = []
    for it in data:
        if not isinstance(it, dict):
            raise InvalidResponse("match history item is not an object")
        result = None
        outcome = it.get("player_match_outcome")
        team, winner = it.get("player_team"), it.get("match_result")
        if outcome is not None:
            result = "win" if int(outcome) == 0 else "loss"
        elif team is not None and winner is not None:
            result = "win" if int(team) == int(winner) else "loss"
        out.append(HistoryEntry(
            match_id=_int(it.get("match_id"), "match_id"),
            account_id=_int(it.get("account_id"), "account_id", required=False),
            start_time=float(_int(it.get("start_time"), "start_time")),
            duration_s=_int(it.get("match_duration_s", it.get("duration_s")), "duration",
                            required=False),
            hero_id=_int(it.get("hero_id"), "hero_id", required=False),
            kills=_int(it.get("player_kills"), "kills", required=False),
            deaths=_int(it.get("player_deaths"), "deaths", required=False),
            assists=_int(it.get("player_assists"), "assists", required=False),
            net_worth=_int(it.get("net_worth"), "net_worth", required=False),
            last_hits=_int(it.get("last_hits"), "last_hits", required=False),
            denies=_int(it.get("denies"), "denies", required=False),
            result=result,
            match_mode=_int(it.get("match_mode"), "match_mode", required=False),
        ))
    return out


class DeadlockApi(_BaseApi):
    def __init__(self, *a, **kw):
        kw.setdefault("limiter", RateLimiter(RC_KEY_LIMITS if kw.get("api_key")
                                             else RC_NO_KEY_LIMITS))
        super().__init__(*a, **kw)
        self.headers["User-Agent"] = USER_AGENT
        if self.api_key:
            self.headers["X-API-KEY"] = self.headers.pop("X-API-Key", self.api_key)

    def history(self, account_id: int, *, force_refetch: bool = False) -> list[HistoryEntry]:
        self.limiter.acquire("history_force" if force_refetch else "history")
        params = {"force_refetch": "true"} if force_refetch else None
        return parse_history(self._get(f"/v1/players/{int(account_id)}/match-history", params))

    def metadata(self, match_id: int) -> dict:
        self.limiter.acquire("metadata")
        data = self._get(f"/v1/matches/{int(match_id)}/metadata")
        if not isinstance(data, dict):
            raise InvalidResponse("metadata is not an object")
        return data

    def steam_search(self, query: str, limit: int = 8) -> list[dict]:
        data = self._get("/v1/players/steam-search",
                         {"search_query": query, "limit": limit,
                          "min_matches_played_last_30d": 0})
        if not isinstance(data, list):
            raise InvalidResponse("steam-search is not a list")
        return [d for d in data if isinstance(d, dict) and "account_id" in d]

    def player_metrics(self, account_ids: list[int], hero_ids: list[int] | None = None,
                       min_unix_timestamp: int | None = None) -> Any:
        """Distribution of scoreboard stats over these players' matches (pro tier 'cheap')."""
        self.limiter.acquire("analytics")
        params: dict[str, Any] = {"account_ids": ",".join(map(str, account_ids))}
        if hero_ids:
            params["hero_ids"] = ",".join(map(str, hero_ids))
            params["bucket"] = "hero"
        if min_unix_timestamp:
            params["min_unix_timestamp"] = min_unix_timestamp
        return self._get("/v1/analytics/player-stats/metrics", params)


# ---- "input the user" ------------------------------------------------------------------------
_PROFILE_ID = re.compile(r"steamcommunity\.com/profiles/(\d{17})")
_STEAM3 = re.compile(r"^\[?U:1:(\d+)\]?$", re.IGNORECASE)
_SITE_ID = re.compile(r"(?:statlocker\.gg|deadlock-api\.com|tracklock\.gg|mobalytics\.gg)"
                      r"\S*?/(\d{5,17})(?:\D|$)")


def parse_player_input(text: str) -> int | None:
    """SteamID3 from a profile URL, SteamID64, [U:1:N], plain account id or a stats-site URL.
    Returns None for anything else (a name: use steam_search)."""
    t = text.strip()
    if m := _PROFILE_ID.search(t):
        return int(m.group(1)) - STEAMID64_BASE
    if m := _STEAM3.match(t):
        return int(m.group(1))
    if m := _SITE_ID.search(t):
        n = int(m.group(1))
        return n - STEAMID64_BASE if n >= STEAMID64_BASE else n
    if t.isdigit():
        n = int(t)
        return n - STEAMID64_BASE if n >= STEAMID64_BASE else n
    return None
