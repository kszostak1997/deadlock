"""The Performance page: Aiming skill and In-game performance.

Each half compares your recent games/sessions with the ones before (medians, so one odd game
doesn't swing it), says what got better and what got worse, explains it from the data and
suggests what to change. The PC agent computes both and pushes them to the site.

* Aiming skill: from AimCoach session reports (motor.json), i.e. physical mouse movement.
* In-game performance: from ReplayCoach match metrics, as percentiles against the pro
  benchmark when there is one, else as raw values.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass

import numpy as np

WINDOW = 5                # recent = last 5 sessions/games, previous = the 5 before
MIN_FLICKS = 60           # enough flicks across the recent sessions for a sensitivity call
GAIN_OK = (0.97, 1.03)
MAX_SENS_CHANGE = 0.08


def _median(v: Iterable[float | None]) -> float | None:
    a = [float(x) for x in v if x is not None and math.isfinite(float(x))]
    return float(np.median(a)) if a else None


@dataclass(frozen=True)
class AimStat:
    id: str
    label: str
    better: str          # "high" | "low" | "one" (closer to 1.0 is better)
    fmt: str
    unit: str = ""
    noise: float = 0.0   # changes smaller than this are "steady"


AIM_STATS = [
    AimStat("flick_gain", "Flick gain", "one", "{:.2f}", noise=0.02),
    AimStat("clean_pct", "Clean flicks (no correction)", "high", "{:.0f}", "%", noise=3),
    AimStat("corrections_per_flick", "Corrections per flick", "low", "{:.2f}", noise=0.08),
    AimStat("settle_ms", "Settling time", "low", "{:.0f}", "ms", noise=10),
    AimStat("overshoot_pct", "Flicks that overshoot", "low", "{:.0f}", "%", noise=3),
    AimStat("undershoot_pct", "Flicks that undershoot", "low", "{:.0f}", "%", noise=3),
    AimStat("dir_error_deg", "Flick direction error", "low", "{:.1f}", "°", noise=0.3),
    AimStat("hold_jitter_deg", "Hold jitter while firing", "low", "{:.2f}", "°", noise=0.02),
    AimStat("cut_short_right_pct", "Flicks cut short, right", "low", "{:.0f}", "%", noise=3),
    AimStat("cut_short_left_pct", "Flicks cut short, left", "low", "{:.0f}", "%", noise=3),
    AimStat("flick_peak_dps", "Flick peak speed", "high", "{:.0f}", "°/s", noise=20),
]


def _trend(better: str, recent: float | None, previous: float | None, noise: float) -> str:
    if recent is None or previous is None:
        return "new"
    if better == "one":
        a, b = abs(recent - 1), abs(previous - 1)
        d = b - a
    elif better == "low":
        d = previous - recent
    else:
        d = recent - previous
    if abs(d) <= noise:
        return "steady"
    return "improved" if d > 0 else "declined"


def _verdict(rows: list[dict]) -> str:
    up = sum(r["trend"] == "improved" for r in rows)
    down = sum(r["trend"] == "declined" for r in rows)
    if not any(r["trend"] != "new" for r in rows):
        return "baseline"
    if up >= down + 2:
        return "progressing"
    if down >= up + 2:
        return "regressing"
    return "steady"


VERDICT_TEXT = {
    "baseline": "First sessions: this is your baseline. Progress shows once there are more.",
    "progressing": "Progressing: more of your stats improved than got worse.",
    "regressing": "Regressing: more of your stats got worse than improved.",
    "steady": "Holding steady: no clear move either way.",
}


# ---- Aiming skill -------------------------------------------------------------------------------
def aim_performance(sessions: list[dict], *, dpi: int = 0, sensitivity: float = 0.0,
                    yaw: float = 0.044) -> dict:
    """``sessions``: [{"id", "started_at", "report": motor.json}], any order."""
    from aimcoach.analysis.motor import cut_short_findings

    done = sorted((s for s in sessions if s.get("report") and s["report"].get("metrics")),
                  key=lambda s: s.get("started_at") or 0)
    recent, previous = done[-WINDOW:], done[-2 * WINDOW:-WINDOW]
    out: dict = {"sessions": len(done), "recent_sessions": len(recent),
                 "previous_sessions": len(previous), "dpi": dpi or None,
                 "sensitivity": sensitivity or None, "stats": [], "feedback": [],
                 "suggestions": [], "series": {}}
    if not done:
        out["verdict"] = "none"
        out["verdict_text"] = ("No aim sessions yet. Start aim tracking in the desktop app "
                               "and play a match.")
        return out
    if dpi and sensitivity:
        out["cm_per_360"] = 360.0 / (yaw * sensitivity) / dpi * 2.54

    def med(group, key):
        return _median(s["report"]["metrics"].get(key) for s in group)

    for st in AIM_STATS:
        r, p = med(recent, st.id), med(previous, st.id)
        if r is None and p is None:
            continue
        out["stats"].append({"id": st.id, "label": st.label, "unit": st.unit, "fmt": st.fmt,
                             "better": st.better, "recent": r, "previous": p,
                             "trend": _trend(st.better, r, p, st.noise)})
    for key in ("flick_gain", "clean_pct", "corrections_per_flick", "hold_jitter_deg"):
        out["series"][key] = [{"session": s["id"], "started_at": s.get("started_at"),
                               "value": s["report"]["metrics"].get(key)} for s in done[-30:]]
    out["verdict"] = _verdict(out["stats"])
    out["verdict_text"] = VERDICT_TEXT[out["verdict"]]
    stat = {r["id"]: r for r in out["stats"]}
    fb, sg = out["feedback"], out["suggestions"]

    # Directions cut short in at least half the recent sessions (used below twice).
    seen: dict[tuple[str, str], list[dict]] = {}
    for s in recent:
        for f in cut_short_findings(s["report"]["metrics"]):
            seen.setdefault((f["direction"], f["kind"]), []).append(f)
    seen = {k: v for k, v in seen.items() if len(v) >= max(1, math.ceil(len(recent) / 2))}
    one_sided = sorted({d for (d, kind) in seen if kind == "lopsided"})

    # Sensitivity: consistent over- or undershoot across the recent sessions.
    gains = [s["report"]["metrics"].get("flick_gain") for s in recent]
    gains = [g for g in gains if g is not None]
    flicks = sum(int(s["report"]["metrics"].get("flicks") or 0) for s in recent)
    g = _median(gains)
    if g is not None:
        over = sum(x > GAIN_OK[1] for x in gains)
        under = sum(x < GAIN_OK[0] for x in gains)
        n = len(gains)
        if g > GAIN_OK[1] and over >= max(1, math.ceil(0.6 * n)):
            fb.append(f"You overshoot consistently: median flick gain {g:.2f} "
                      f"({over} of {n} recent sessions above {GAIN_OK[1]:.2f}).")
        elif g < GAIN_OK[0] and under >= max(1, math.ceil(0.6 * n)):
            fb.append(f"You undershoot consistently: median flick gain {g:.2f} "
                      f"({under} of {n} recent sessions below {GAIN_OK[0]:.2f}).")
        elif GAIN_OK[0] <= g <= GAIN_OK[1]:
            fb.append(f"Flick distance is on target: median gain {g:.2f}.")
        consistent = (g > GAIN_OK[1] and over >= math.ceil(0.6 * n)) or \
                     (g < GAIN_OK[0] and under >= math.ceil(0.6 * n))
        if consistent and g < 1 and one_sided:
            fb.append(f"The undershoot comes mostly from flicks to the {' and '.join(one_sided)}, "
                      "so it's physical, not sensitivity: keep your sensitivity for now.")
        elif consistent and flicks >= MIN_FLICKS:
            change = max(-MAX_SENS_CHANGE, min(MAX_SENS_CHANGE, -0.5 * math.log(g)))
            word = "lowering" if change < 0 else "raising"
            what = "overshooting" if g > 1 else "undershooting"
            new = f" from {sensitivity:.2f} to {sensitivity * (1 + change):.2f}" \
                if sensitivity else ""
            sg.append({"kind": "sensitivity",
                       "title": f"Try {word} sensitivity {abs(change) * 100:.0f}%",
                       "text": f"You have been {what} in most recent sessions ({flicks} flicks). "
                               f"Try {word} your in-game sensitivity{new}, play 3 sessions, and "
                               "check this page again."})
        elif consistent:
            fb.append(f"Only {flicks} flicks in the recent sessions: play a bit more before "
                      "changing sensitivity.")
        clean = (stat.get("clean_pct") or {}).get("recent")
        corr = (stat.get("corrections_per_flick") or {}).get("recent")
        if 0.95 <= g <= 1.05 and ((clean is not None and clean < 55) or
                                  (corr is not None and corr > 1.0)):
            sg.append({"kind": "training", "title": "Sensitivity is fine, polish in Aim Lab",
                       "text": f"Your flicks travel the right distance on average, but only "
                               f"{clean or 0:.0f}% land without a correction. That is "
                               "consistency, not settings: 10-15 min of Aim Lab before playing "
                               "(Gridshot and Sixshot for flicks, Microshot for the final "
                               "adjustment) and keep your sensitivity."})

    # Physical: flicks cut short in one direction, in at least half the recent sessions.
    for (d, kind), fs in seen.items():
        if kind == "lopsided":
            pct = _median(f["pct"] for f in fs)
            other = _median(f["other_pct"] for f in fs)
            fb.append(f"Flicks to the {d} are cut short {pct:.0f}% of the time vs {other:.0f}% "
                      f"the other way ({len(fs)} of {len(recent)} sessions).")
            sg.append({"kind": "physical", "title": f"Finish your flicks to the {d}",
                       "text": f"You stop early to the {d} and push on afterwards. Make room for "
                               f"your arm and mouse on that side (pad position, keyboard, "
                               "cable), check the grip doesn't lock your wrist that way, and "
                               f"practise full-length flicks to the {d}."})
        else:
            reach = _median(f.get("reach_cm") for f in fs)
            fb.append(f"Long flicks to the {d} fall short while short ones land"
                      + (f" (reach about {reach:.0f} cm)" if reach else "") + ".")
            sg.append({"kind": "physical", "title": f"You run out of reach to the {d}",
                       "text": "Free that side of the pad or move the pad, aim big turns from "
                               "the shoulder, or raise sensitivity a few percent."})

    j = (stat.get("hold_jitter_deg") or {}).get("recent")
    if j is not None and j > 0.25:
        fb.append(f"Your crosshair drifts {j:.2f}° per 50 ms while firing (aim for < 0.25°).")
        sg.append({"kind": "training", "title": "Steadier holds",
                   "text": "Practise tracking and micro-adjustment (Aim Lab Strafetrack, "
                           "Microshot), relax the grip, and rest the forearm on the desk."})

    # What got better / worse.
    for r in out["stats"]:
        if r["trend"] in ("improved", "declined"):
            fmt = r["fmt"]
            fb.append(f"{r['label']} {'improved' if r['trend'] == 'improved' else 'got worse'}: "
                      f"{fmt.format(r['previous'])}{r['unit']} → {fmt.format(r['recent'])}"
                      f"{r['unit']}.")
    if out["verdict"] == "regressing":
        sg.append({"kind": "habit", "title": "Find what changed",
                   "text": "Several aim stats dropped. If you changed sensitivity, DPI, mouse or "
                           "pad recently, give it a few more sessions or go back. Otherwise "
                           "check for fatigue: warm up before queueing and take breaks."})
    if not sg and done:
        sg.append({"kind": "keep", "title": "Keep it up",
                   "text": "Nothing to change right now. Keep warming up before you queue."})
    return out


# ---- In-game performance ------------------------------------------------------------------------
GAME_NOISE_PCT = 8.0      # percentile points
RAW_NOISE = 0.08          # relative change when there's no pro benchmark


def game_performance(db, account_id: int, min_start_time: float = 0) -> dict:
    """Recent vs previous analysed games of one player (replaycoach.db.Database)."""
    from replaycoach.analysis.catalog import CATEGORIES, METRICS
    from replaycoach.benchmark.compare import compare, focus_areas

    rows = [r for r in db.list_matches(account_id, limit=500)
            if r["status"] in ("analyzed", "metadata", "metadata_only")]
    analysed = [r for r in rows if r["status"] == "analyzed"]
    recent_g, prev_g = analysed[:WINDOW], analysed[WINDOW:2 * WINDOW]
    out: dict = {"games": len(analysed), "recent_games": len(recent_g),
                 "previous_games": len(prev_g), "stats": [], "overview": [], "feedback": [],
                 "suggestions": [], "categories": CATEGORIES}

    # Overview from every match with data (quick reports too).
    def overview(group):
        if not group:
            return {}
        wins = [r["result"] == "win" for r in group if r["result"]]
        kda = [((r["kills"] or 0) + (r["assists"] or 0)) / max(1, r["deaths"] or 0)
               for r in group if r["kills"] is not None]
        return {"win_rate": 100 * sum(wins) / len(wins) if wins else None,
                "kda": _median(kda), "score": _median(r["score"] for r in group)}

    ro, po = overview(rows[:WINDOW]), overview(rows[WINDOW:2 * WINDOW])
    for key, label, fmt, unit, noise in (("win_rate", "Win rate", "{:.0f}", "%", 10),
                                         ("kda", "KDA", "{:.1f}", "", 0.3),
                                         ("score", "Pro score", "{:.0f}", "", 4)):
        r, p = ro.get(key), po.get(key)
        if r is None and p is None:
            continue
        out["overview"].append({"id": key, "label": label, "fmt": fmt, "unit": unit,
                                "recent": r, "previous": p,
                                "trend": _trend("high", r, p, noise)})

    if not analysed:
        out["verdict"] = "none"
        out["verdict_text"] = ("No analysed matches yet. They appear once the desktop app has "
                               "downloaded and analysed a replay.")
        return out

    def per_game(group):
        vals: dict[str, list[float]] = {}
        pcts: dict[str, list[float]] = {}
        for g in group:
            metrics = db.get_metrics(g["match_id"], account_id)
            comp = compare(db, metrics, g["hero_id"], min_start_time)
            for mid, v in metrics.items():
                if v is None or mid not in METRICS:
                    continue
                vals.setdefault(mid, []).append(v)
                c = comp.get(mid)
                if c is not None and c.percentile is not None:
                    pcts.setdefault(mid, []).append(c.percentile)
        return vals, pcts

    rv, rp = per_game(recent_g)
    pv, pp = per_game(prev_g)
    for mid, m in METRICS.items():
        if m.better is None or m.weight <= 0 or mid not in rv:
            continue
        r, p = _median(rv.get(mid, [])), _median(pv.get(mid, []))
        r_pct, p_pct = _median(rp.get(mid, [])), _median(pp.get(mid, []))
        if r_pct is not None and p_pct is not None:
            trend = _trend("high", r_pct, p_pct, GAME_NOISE_PCT)
            size = abs(r_pct - p_pct) / 100
        elif r is not None and p is not None:
            noise = RAW_NOISE * max(abs(p), 1e-9)
            trend = _trend(m.better, r, p, noise)
            size = min(1.0, abs(r - p) / max(abs(p), 1e-9))
        else:
            trend, size = "new", 0.0
        out["stats"].append({"id": mid, "label": m.label, "category": m.category,
                             "unit": m.unit, "fmt": m.fmt, "better": m.better,
                             "recent": r, "previous": p, "recent_pct": r_pct,
                             "previous_pct": p_pct, "trend": trend, "weight": m.weight,
                             "impact": size * m.weight, "tip": m.tip})
    out["stats"].sort(key=lambda s: (list(CATEGORIES).index(s["category"])
                                     if s["category"] in CATEGORIES else 99, -s["weight"]))
    out["verdict"] = _verdict(out["stats"])
    out["verdict_text"] = VERDICT_TEXT[out["verdict"]]

    def fmtv(s, v):
        return "–" if v is None else s["fmt"].format(v) + (s["unit"] if s["unit"] == "%" else "")

    ups = sorted((s for s in out["stats"] if s["trend"] == "improved"), key=lambda s: -s["impact"])
    downs = sorted((s for s in out["stats"] if s["trend"] == "declined"),
                   key=lambda s: -s["impact"])
    for s in ups[:4]:
        out["feedback"].append({"kind": "improved", "text": f"{s['label']}: "
                                f"{fmtv(s, s['previous'])} → {fmtv(s, s['recent'])}"
                                + (f" (pro percentile {s['previous_pct']:.0f} → "
                                   f"{s['recent_pct']:.0f})" if s["recent_pct"] is not None
                                   and s["previous_pct"] is not None else "")})
    for s in downs[:4]:
        out["feedback"].append({"kind": "declined", "text": f"{s['label']}: "
                                f"{fmtv(s, s['previous'])} → {fmtv(s, s['recent'])}"
                                + (f" (pro percentile {s['previous_pct']:.0f} → "
                                   f"{s['recent_pct']:.0f})" if s["recent_pct"] is not None
                                   and s["previous_pct"] is not None else "")})
    for o in out["overview"]:
        if o["trend"] in ("improved", "declined") and o["previous"] is not None:
            out["feedback"].append({"kind": o["trend"], "text":
                                    f"{o['label']}: {o['fmt'].format(o['previous'])}{o['unit']} → "
                                    f"{o['fmt'].format(o['recent'])}{o['unit']}"})
    focus = focus_areas(db, account_id, min_start_time=min_start_time)
    out["focus"] = focus
    seen = set()
    for s in downs[:3]:
        if s["tip"] and s["id"] not in seen:
            seen.add(s["id"])
            out["suggestions"].append({"kind": "declined", "title": f"Get {s['label'].lower()} "
                                       "back up", "text": s["tip"]})
    for f in focus:
        if f["tip"] and f["metric"] not in seen:
            seen.add(f["metric"])
            out["suggestions"].append({"kind": "focus", "title": f"Work on {f['label'].lower()}",
                                       "text": f"Behind the pros in {f['gap_games']} of your last "
                                               f"{f['games']} games. {f['tip']}"})
    if not out["suggestions"]:
        out["suggestions"].append({"kind": "keep", "title": "Keep it up", "text":
                                   "No stat is dropping or far behind the pros right now."})
    return out
