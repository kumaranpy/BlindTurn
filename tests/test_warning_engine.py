from __future__ import annotations

import pytest

from backend.config import get_profile
from backend.warning_engine import (
    ApproachTracker,
    BaselineFixedWarningEngine,
    QualityFlag,
    SpeedAwareWarningEngine,
)


def test_approach_tracker_estimates_speed_and_ignores_receding() -> None:
    profile = get_profile("rural_road")
    tracker = ApproachTracker(profile)

    # Vehicle approaching at 12 m/s (distance drops 0.60 m per 50 ms)
    t = 1000
    d_m = 40.0
    for _ in range(6):
        state = tracker.update(t, True, int(d_m * 100), 850)
        t += 50
        d_m -= 0.60

    assert state.sensor_healthy is True
    assert state.vehicle_approaching is True
    assert abs(state.speed_mps - 12.0) < 0.3
    assert state.estimated_ttc_s > 0

    # Receding vehicle should never trigger approaching
    tracker.reset()
    t = 3000
    d_m = 10.0
    for _ in range(6):
        state = tracker.update(t, True, int(d_m * 100), 850)
        t += 50
        d_m += 0.60

    assert state.vehicle_approaching is False
    assert state.estimated_ttc_s == -1.0


def test_unreliable_readings_rejected_and_fault_escalated() -> None:
    profile = get_profile("tabletop_1m")
    tracker = ApproachTracker(profile)

    tracker.update(100, True, 90, 700)
    tracker.update(150, True, 90, 700)
    spike = tracker.update(200, True, 12, 700)
    assert (spike.quality_flags & int(QualityFlag.IMPLAUSIBLE_JUMP)) != 0
    assert spike.vehicle_approaching is False

    low_flux = tracker.update(250, True, 45, 25)
    assert (low_flux.quality_flags & int(QualityFlag.LOW_FLUX)) != 0
    assert low_flux.vehicle_approaching is False

    for i in range(6):
        faulted = tracker.update(300 + i * 50, False, 0, 0)
    assert faulted.sensor_healthy is False
    assert (faulted.quality_flags & int(QualityFlag.I2C_FAIL)) != 0


def test_speed_aware_engine_states_and_fast_early_trigger() -> None:
    engine = SpeedAwareWarningEngine("rural_road")

    # 1. Clear road -> NORMAL_CAUTION
    snap = engine.step_raw(0, (True, 0, 40), (True, 0, 40), link_up=True)
    assert snap.system_state == "NORMAL_CAUTION"
    assert snap.node_a.warning_active is False
    assert snap.node_b.warning_active is False

    # 2. Fast vehicle approaching on Node A at 20 m/s starting at 55 m (outside baseline 20m fixed trigger)
    t = 100
    d = 55.0
    for _ in range(6):
        snap = engine.step_raw(t, (True, int(d * 100), 900), (True, 0, 40), link_up=True)
        t += 50
        d -= 1.0

    # Side B must warn early!
    assert snap.node_b.warning_state == "ONCOMING_WARNING"
    assert snap.node_b.fast_approach is True
    assert snap.node_b.warning_active is True
    assert snap.node_a.warning_state == "NORMAL_CAUTION"

    # 3. Vehicle also starts approaching on Node B -> HIGH_PRIORITY_DUAL on both sides
    d_b = 35.0
    for _ in range(6):
        snap = engine.step_raw(t, (True, int(d * 100), 900), (True, int(d_b * 100), 900), link_up=True)
        t += 50
        d -= 1.0
        d_b -= 0.6

    assert snap.system_state == "HIGH_PRIORITY_DUAL"
    assert snap.node_a.warning_state == "HIGH_PRIORITY_DUAL"
    assert snap.node_b.warning_state == "HIGH_PRIORITY_DUAL"

    # 4. Link drops past link_timeout_ms -> SYSTEM_FAULT on both sides
    snap = engine.step_raw(t + 1500, (True, 1000, 900), (True, 1000, 900), link_up=False)
    assert snap.system_state == "SYSTEM_FAULT"
    assert snap.node_a.warning_state == "SYSTEM_FAULT"
    assert snap.node_b.warning_state == "SYSTEM_FAULT"
    assert snap.node_a.warning_active is True


def test_baseline_fails_silently_on_fault_and_false_triggers_on_receding() -> None:
    baseline = BaselineFixedWarningEngine("rural_road")

    # Receding vehicle inside 20 m falsely triggers baseline
    t = 0
    d = 4.0
    triggered = False
    for _ in range(6):
        out = baseline.step_raw(t, (True, int(d * 100), 900), (True, 0, 40), link_up=True)
        if out.side_b_warning:
            triggered = True
        t += 50
        d += 0.5
    assert triggered is True

    # On I2C failure, baseline turns off after 3s with zero fault indication
    out = baseline.step_raw(t + 4000, (False, 0, 0), (False, 0, 0), link_up=False)
    assert out.side_a_warning is False
    assert out.side_b_warning is False
