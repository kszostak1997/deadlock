"""Mouse-only motor analysis on synthetic flicks with a known gain."""

import pytest

from aimcoach.analysis import motor
from tests.aim_fakes import DPC, flicks_stream


@pytest.mark.parametrize("gain", [0.85, 1.0, 1.15])
def test_flick_gain_recovered(gain):
    rep = motor.analyze(flicks_stream(gain), DPC)
    m = rep["metrics"]
    assert m["flicks"] == pytest.approx(80, abs=2)
    assert m["flick_gain"] == pytest.approx(gain, abs=0.02)
    if gain < 1:
        assert m["undershoot_pct"] > 90
    elif gain > 1:
        assert m["overshoot_pct"] > 90
    else:
        assert m["clean_pct"] > 90


def test_undershoot_triggers_sensitivity_rule():
    rep = motor.analyze(flicks_stream(0.85), DPC)
    sens = [r for r in rep["recommendations"] if r["kind"] == "sensitivity"]
    assert sens and sens[0]["change_pct"] > 0       # undershoot -> raise sensitivity
    assert sens[0]["change_pct"] <= 8.0


def test_accurate_flicks_no_sensitivity_change():
    rep = motor.analyze(flicks_stream(1.0), DPC)
    assert not [r for r in rep["recommendations"] if r["kind"] == "sensitivity"]


def test_too_few_flicks_no_rule():
    rep = motor.analyze(flicks_stream(0.85, n=20), DPC)
    assert not [r for r in rep["recommendations"] if r["kind"] == "sensitivity"]


def test_hold_jitter_measured_while_firing():
    calm = motor.analyze(flicks_stream(1.0, fire=True), DPC)["metrics"]
    shaky = motor.analyze(flicks_stream(1.0, fire=True, jitter_counts=0.8), DPC)["metrics"]
    assert calm["hold_jitter_deg"] is not None and shaky["hold_jitter_deg"] is not None
    assert shaky["hold_jitter_deg"] > calm["hold_jitter_deg"] + 0.05
    assert shaky["firing_s"] > 20


def test_pad_range():
    m = motor.analyze(flicks_stream(1.0), DPC, dpi=800)["metrics"]
    assert m["pad_range_p95_cm"] is not None and m["pad_range_p95_cm"] > 0


def test_motor_job_and_page(tmp_path):
    from fastapi.testclient import TestClient

    from aimcoach.capture.recorder import write_session
    from aimcoach.config import Settings
    from aimcoach.db import Database
    from aimcoach.jobs import Pipeline
    from aimcoach.paths import Paths
    from aimcoach.web.server import create_app

    paths = Paths(tmp_path).ensure()
    Settings(deadlock_sensitivity=1.0).save(paths.settings)
    db = Database(paths.db)
    mouse = flicks_stream(0.85)
    write_session(paths.session_dir("s1"), mouse, 1_700_000_000.0)
    db.add_session("s1", 1_700_000_000.0, str(paths.session_dir("s1")), "deadlock.exe",
                   "recorded")
    db.finish_session("s1", 1_700_000_100.0, mouse.height)
    db.enqueue("motor_session", {"session_id": "s1"})
    Pipeline(db, paths, lambda: Settings.load(paths.settings)).run_pending()
    assert (paths.session_dir("s1") / "motor.json").exists()
    page = TestClient(create_app(paths)).get("/sessions/s1")
    assert page.status_code == 200
    assert "Flick gain (median)" in page.text and "from Settings" in page.text
    assert "Sensitivity" in page.text   # the undershoot recommendation
