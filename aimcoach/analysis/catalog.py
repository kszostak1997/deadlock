"""Labels and explanations for every AimCoach metric (definitions: docs/ANALYSIS_CRITERIA.md)."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class AimMetric:
    id: str
    label: str
    group: str
    unit: str = ""
    fmt: str = "{:.2f}"
    help: str = ""
    good: str = ""   # what a good value looks like, shown next to it


GROUPS = {
    "flicks": "Flicks",
    "precision": "Precision and steadiness",
    "physical": "Physical movement (by direction, on the pad)",
    "setup": "Setup and consistency",
}

_M = [
    AimMetric("flicks", "Flicks found", "flicks", fmt="{:.0f}",
              help="Fast movements from rest (peak ≥ 150°/s, ≥ 2°)."),
    AimMetric("flicks_per_min", "Flicks per minute", "flicks", "/min", "{:.1f}"),
    AimMetric("flick_gain", "Flick gain (median)", "flicks", fmt="{:.2f}",
              help="Primary movement ÷ where you came to rest. 1.00 = landed on it first try; "
                   "above 1 overshoot, below 1 undershoot.", good="0.97 to 1.03"),
    AimMetric("flick_gain_lo", "Flick gain, 95% low", "flicks", fmt="{:.2f}"),
    AimMetric("flick_gain_hi", "Flick gain, 95% high", "flicks", fmt="{:.2f}"),
    AimMetric("overshoot_pct", "Flicks that overshoot", "flicks", "%", "{:.0f}",
              help="First correction goes back against the flick."),
    AimMetric("undershoot_pct", "Flicks that undershoot", "flicks", "%", "{:.0f}",
              help="First correction continues the flick."),
    AimMetric("clean_pct", "Clean flicks (no correction)", "flicks", "%", "{:.0f}"),
    AimMetric("corrections_per_flick", "Corrections per flick", "flicks", fmt="{:.2f}",
              good="under 1"),
    AimMetric("settle_ms", "Settling time", "flicks", "ms", "{:.0f}",
              help="From the end of the flick to the end of the last correction."),
    AimMetric("flick_peak_dps", "Flick peak speed", "flicks", "°/s", "{:.0f}"),
    AimMetric("gain_small", "Gain, short flicks (< 8°)", "flicks", fmt="{:.2f}"),
    AimMetric("gain_mid", "Gain, medium flicks (8-25°)", "flicks", fmt="{:.2f}"),
    AimMetric("gain_large", "Gain, long flicks (> 25°)", "flicks", fmt="{:.2f}"),
    AimMetric("dir_error_deg", "Flick direction error", "precision", "°", "{:.1f}",
              help="Angle between the flick and where you ended up: curved or off-line flicks."),
    AimMetric("gain_lr_diff", "Right minus left gain", "precision", fmt="{:+.2f}",
              good="within ±0.08"),
    AimMetric("vertical_flick_pct", "Mostly vertical flicks", "precision", "%", "{:.0f}"),
    AimMetric("hold_jitter_deg", "Hold jitter while firing", "precision", "°", "{:.2f}",
              help="RMS view drift per 50 ms while holding fire and not flicking.",
              good="under 0.25°"),
    AimMetric("firing_s", "Time holding fire", "precision", "s", "{:.0f}"),
    AimMetric("cm_per_360", "cm per 360°", "setup", "cm", "{:.1f}",
              help="Mouse travel for a full turn, from your DPI and in-game sensitivity.",
              good="most players: 25 to 60 cm"),
    AimMetric("flick_travel_cm", "Flick length on the pad (median)", "physical", "cm",
              "{:.1f}"),
    *[m for d, lbl in (("right", "right"), ("left", "left"), ("up", "up"), ("down", "down"))
      for m in (
          AimMetric(f"gain_{d}", f"Flick gain, {lbl}", "physical", fmt="{:.2f}",
                    good="0.97 to 1.03"),
          AimMetric(f"cut_short_{d}_pct", f"Flicks cut short, {lbl}", "physical", "%", "{:.0f}",
                    help="Undershoot (gain < 0.9) followed by a push the same way.",
                    good="similar on both sides"),
          AimMetric(f"gain_large_{d}", f"Long-flick gain (> 25°), {lbl}", "physical",
                    fmt="{:.2f}"),
          AimMetric(f"reach_{d}_cm", f"Longest flicks, {lbl} (p95)", "physical", "cm", "{:.1f}",
                    help="How far the mouse travels on your biggest flicks that way."),
      )],
    AimMetric("pad_range_p95_cm", "Mouse travel, big sweeps (p95)", "setup", "cm", "{:.1f}",
              help="Horizontal range covered in 3 s windows, 95th percentile.",
              good="under 80% of half your pad"),
    AimMetric("gain_first_5min", "Flick gain, first 5 minutes", "setup", fmt="{:.2f}"),
    AimMetric("gain_last_10min", "Flick gain, last 10 minutes", "setup", fmt="{:.2f}"),
]

AIM_METRICS: dict[str, AimMetric] = {m.id: m for m in _M}


def by_group() -> dict[str, list[AimMetric]]:
    out: dict[str, list[AimMetric]] = {g: [] for g in GROUPS}
    for m in _M:
        out[m.group].append(m)
    return out


def fmt(metric_id: str, value) -> str:
    if value is None:
        return "–"
    m = AIM_METRICS.get(metric_id)
    s = (m.fmt if m else "{:.2f}").format(value)
    return f"{s}{'%' if m and m.unit == '%' else ''}"
