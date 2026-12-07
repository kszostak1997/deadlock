"""Place a player's metrics in the pro distribution: percentiles, category scores, Pro gap.

Percentile = share of pro samples (same hero when there are enough) that the value beats,
flipped for "lower is better" metrics, so 100 always means "better than every pro sample".
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from ..analysis.catalog import CATEGORIES, METRICS
from ..db import Database

MIN_HERO_SAMPLES = 5
MIN_ANY_SAMPLES = 8
GAP_BELOW = 35.0


@dataclass
class Comparison:
    metric: str
    value: float | None
    pro_median: float | None
    pro_p25: float | None
    pro_p75: float | None
    n: int
    scope: str            # "hero" | "all heroes" | "none"
    percentile: float | None


def percentile_of(value: float, samples: list[float], better: str | None) -> float:
    a = np.asarray(samples, dtype=float)
    below = float((a < value).sum()) + 0.5 * float((a == value).sum())
    p = 100 * below / a.size
    return 100 - p if better == "low" else p


def compare(db: Database, metrics: dict[str, float | None], hero_id: int | None,
            min_start_time: float = 0) -> dict[str, Comparison]:
    out: dict[str, Comparison] = {}
    for mid, value in metrics.items():
        meta = METRICS.get(mid)
        if meta is None:
            continue
        samples, scope = [], "none"
        if hero_id is not None:
            samples = db.bench_values(mid, hero_id, min_start_time)
            scope = "hero"
        if len(samples) < MIN_HERO_SAMPLES:
            samples = db.bench_values(mid, None, min_start_time)
            scope = "all heroes" if len(samples) >= MIN_ANY_SAMPLES else "none"
        if scope == "none":
            out[mid] = Comparison(mid, value, None, None, None, len(samples), scope, None)
            continue
        q = np.percentile(samples, [25, 50, 75])
        pct = None
        if value is not None and meta.better is not None:
            pct = percentile_of(value, samples, meta.better)
        out[mid] = Comparison(mid, value, float(q[1]), float(q[0]), float(q[2]), len(samples),
                              scope, pct)
    return out


def category_scores(comp: dict[str, Comparison]) -> dict[str, float | None]:
    scores: dict[str, float | None] = {}
    for cat in CATEGORIES:
        num = den = 0.0
        for c in comp.values():
            m = METRICS[c.metric]
            if m.category == cat and c.percentile is not None and m.weight > 0:
                num += m.weight * c.percentile
                den += m.weight
        scores[cat] = num / den if den else None
    return scores


def overall_score(scores: dict[str, float | None]) -> float | None:
    vals = [v for v in scores.values() if v is not None]
    return float(np.mean(vals)) if vals else None


def pro_gap(comp: dict[str, Comparison], n: int = 3) -> list[dict]:
    """The scored metrics furthest below the pros, weighted by how much they matter."""
    rows = []
    for c in comp.values():
        m = METRICS[c.metric]
        if c.percentile is None or m.weight <= 0 or c.percentile >= GAP_BELOW:
            continue
        rows.append({"metric": c.metric, "label": m.label, "category": m.category,
                     "value": c.value, "pro_median": c.pro_median, "percentile": c.percentile,
                     "tip": m.tip, "priority": (GAP_BELOW - c.percentile) * m.weight})
    rows.sort(key=lambda r: -r["priority"])
    return rows[:n]


FOCUS_MIN_GAMES = 3


def focus_areas(db: Database, account_id: int, last_n: int = 10, n: int = 3,
                min_start_time: float = 0) -> list[dict]:
    """What to work on across the last ``last_n`` analysed games, not just one.

    For each scored metric: the median percentile vs pros over those games and how often it was
    a gap (< GAP_BELOW). Priority = (GAP_BELOW - median) x weight x share of games it was a gap,
    so a weakness that shows up every game outranks one bad game.
    """
    games = [r for r in db.list_matches(account_id) if r["status"] == "analyzed"][:last_n]
    per_metric: dict[str, list[float]] = {}
    values: dict[str, list[float]] = {}
    for g in games:
        metrics = db.get_metrics(g["match_id"], account_id)
        for c in compare(db, metrics, g["hero_id"], min_start_time).values():
            if c.percentile is None or METRICS[c.metric].weight <= 0:
                continue
            per_metric.setdefault(c.metric, []).append(c.percentile)
            values.setdefault(c.metric, []).append(c.value)
    rows = []
    for mid, pcts in per_metric.items():
        if len(pcts) < FOCUS_MIN_GAMES:
            continue
        med = float(np.median(pcts))
        share = sum(p < GAP_BELOW for p in pcts) / len(pcts)
        if med >= GAP_BELOW:
            continue
        m = METRICS[mid]
        rows.append({"metric": mid, "label": m.label, "category": m.category,
                     "median_percentile": med, "games": len(pcts),
                     "gap_games": int(round(share * len(pcts))),
                     "median_value": float(np.median(values[mid])), "tip": m.tip,
                     "priority": (GAP_BELOW - med) * m.weight * share})
    rows.sort(key=lambda r: -r["priority"])
    return rows[:n]
