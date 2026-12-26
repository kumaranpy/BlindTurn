from __future__ import annotations

from simulation.compare_strategies import run_comparison


def test_blindturn_outperforms_baseline_on_rural_road() -> None:
    report = run_comparison(profile_name="rural_road")

    assert report.blindturn.scenarios_evaluated == 10
    assert report.blindturn.approaching_vehicles_total == 10

    # Higher timely warning rate & fewer missed detections
    assert report.blindturn.timely_warnings > report.baseline.timely_warnings
    assert report.blindturn.missed_detections < report.baseline.missed_detections

    # Zero false alerts on noise/receding/stopped scenarios
    assert report.blindturn.false_alerts == 0
    assert report.baseline.false_alerts > 0

    # Dramatically lower silent fault exposure than baseline
    assert report.blindturn.silent_fault_seconds < report.baseline.silent_fault_seconds * 0.25

    # Honest reporting of the extreme speed horizon failure case
    extreme = next(r for r in report.scenarios if r.scenario_id == "extreme_speed_limit")
    assert extreme.blindturn_missed == 1


def test_tabletop_and_corridor_profiles_run_cleanly() -> None:
    for profile in ("tfluna_corridor", "tabletop_1m"):
        report = run_comparison(profile_name=profile)
        assert report.blindturn.scenarios_evaluated == 10
        assert report.blindturn.false_alerts == 0
        assert report.blindturn.timely_warnings >= report.baseline.timely_warnings
