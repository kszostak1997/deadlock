"""Metadata-only report: what can be computed from deadlock-api's match metadata JSON when the
replay is not (yet) available. Shape per the OpenAPI notes: ``match_info.players[]`` with
``account_id``, ``hero_id``, ``kills``…, ``stats[]`` (time series with ``time_stamp_s``),
``items[]`` (``game_time_s``, ``item_id``, ``sold_time_s``) and ``death_details[]``. Parsed
tolerantly; anything missing is simply not reported."""

from __future__ import annotations

from typing import Any

from .context import LANE_END_S, Result


def find_player(meta: dict, account_id: int) -> dict | None:
    info = meta.get("match_info", meta)
    for p in info.get("players", []) or []:
        if int(p.get("account_id", -1)) == int(account_id):
            return p
    return None


def duration_s(meta: dict) -> float | None:
    info = meta.get("match_info", meta)
    d = info.get("duration_s") or info.get("match_duration_s")
    return float(d) if d else None


def analyze(meta: dict, account_id: int, items_catalog: dict[int, dict] | None = None
            ) -> Result:
    r = Result()
    p = find_player(meta, account_id)
    dur = duration_s(meta)
    if p is None or not dur:
        r.notes.append("You were not found in this match's metadata.")
        return r
    minutes = dur / 60
    m = r.metrics
    for k in ("kills", "deaths", "assists", "last_hits", "denies"):
        if p.get(k) is not None:
            m[k] = float(p[k])
    if p.get("net_worth") is not None:
        m["souls_per_min"] = float(p["net_worth"]) / minutes
    if m.get("deaths") is not None:
        m["deaths_per_10"] = 10 * m["deaths"] / minutes

    stats = sorted(p.get("stats") or [], key=lambda s: s.get("time_stamp_s", 0))

    def at(key: str, t: float) -> float | None:
        best = None
        for s in stats:
            if s.get("time_stamp_s", 0) <= t + 1 and s.get(key) is not None:
                best = float(s[key])
        return best

    lane = min(LANE_END_S, dur)
    if stats:
        for minute in (10, 20, 30):
            if dur >= minute * 60:
                m[f"nw_{minute}"] = at("net_worth", minute * 60)
        nw_lane = at("net_worth", lane)
        if nw_lane is not None:
            m["souls_per_min_lane"] = nw_lane / (lane / 60)
        lh, dn = at("creep_kills", lane) or at("last_hits", lane), at("denies", lane)
        if lh is not None:
            m["last_hits_per_min_lane"] = lh / (lane / 60)
        if dn is not None:
            m["denies_per_min_lane"] = dn / (lane / 60)
        last = stats[-1]
        if last.get("player_damage") is not None:
            m["hero_damage_per_min"] = float(last["player_damage"]) / minutes
        r.charts["net_worth"] = {"t": [round(s.get("time_stamp_s", 0) / 60, 2) for s in stats],
                                 "v": [s.get("net_worth") for s in stats]}
    items = p.get("items") or []
    timeline = []
    first_tier: dict[int, float] = {}
    for it in sorted(items, key=lambda i: i.get("game_time_s", 0)):
        iid = int(it.get("item_id", 0))
        info = (items_catalog or {}).get(iid, {})
        t = float(it.get("game_time_s", 0))
        tier = info.get("tier")
        if tier and tier not in first_tier:
            first_tier[int(tier)] = t
        timeline.append({"t": round(t / 60, 2), "id": iid, "sold": bool(it.get("sold_time_s")),
                         "name": info.get("name") or str(iid), "tier": tier,
                         "cost": info.get("cost")})
    if timeline:
        m["items_bought"] = float(len(timeline))
        m["items_sold"] = float(sum(1 for x in timeline if x["sold"]))
        m["first_t3_min"] = first_tier[3] / 60 if 3 in first_tier else None
        m["first_t4_min"] = first_tier[4] / 60 if 4 in first_tier else None
        r.charts["items"] = {"timeline": timeline}
    deaths = [{"t": round(float(d.get("game_time_s", 0)) / 60, 2),
               "x": _pos(d, 0), "y": _pos(d, 1), "isolated": None}
              for d in p.get("death_details") or []]
    if deaths:
        r.charts["deaths"] = {"rows": deaths}
    r.notes.append("Replay not analysed yet: this is the quick report from match metadata. "
                   "Movement, active items and abilities need the replay.")
    return r


def _pos(d: dict, i: int) -> Any:
    pos = d.get("death_pos") or d.get("position") or {}
    if isinstance(pos, dict):
        return pos.get("xyz"[i])
    if isinstance(pos, (list, tuple)) and len(pos) > i:
        return pos[i]
    return None


def basic_fields(meta: dict, account_id: int) -> dict:
    """Row fields for the matches table."""
    p = find_player(meta, account_id) or {}
    info = meta.get("match_info", meta)
    out: dict[str, Any] = {"duration_s": duration_s(meta), "hero_id": p.get("hero_id")}
    for k in ("kills", "deaths", "assists", "net_worth", "last_hits", "denies"):
        out[k] = p.get(k)
    winner, team = info.get("winning_team"), p.get("team")
    if winner is not None and team is not None:
        out["result"] = "win" if str(winner) == str(team) else "loss"
    if info.get("start_time"):
        out["start_time"] = float(info["start_time"])
    return out
