from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from backend.config import PROFILES, RoadProfile, get_profile
from backend.models import ComparisonReport, ScenarioComparisonRow, StrategyMetrics
from backend.warning_engine import BaselineFixedWarningEngine, SpeedAwareWarningEngine
from simulation.vehicle_generator import GroundTruthVehicle, RecordedScenario, generate_scenarios


@dataclass
class _TraceStep:
    timestamp_ms: int
    side_a_warn: bool
    side_b_warn: bool
    side_a_fault: bool
    side_b_fault: bool
    fault_active_gt: bool


def _evaluate_vehicle_warnings(
    veh: GroundTruthVehicle,
    trace: List[_TraceStep],
    profile: RoadProfile,
    dt_ms: int,
) -> Tuple[Optional[float], bool, bool]:
    """
    Measure achieved lead time, missed detection, and premature expiration for one vehicle.
    Side A vehicles must warn Side B sign; Side B vehicles must warn Side A sign.
    """
    assert veh.enter_curve_ms is not None
    t_enter = veh.enter_curve_ms

    def warned(step: _TraceStep) -> bool:
        return step.side_b_warn if veh.side == "node_a" else step.side_a_warn

    def faulted(step: _TraceStep) -> bool:
        return step.side_b_fault if veh.side == "node_a" else step.side_a_fault

    # Look at window [start_time_ms, t_enter + dt_ms]
    window = [s for s in trace if veh.start_time_ms <= s.timestamp_ms <= t_enter]
    if not window:
        return None, True, False

    # Check step closest to curve arrival
    at_arrival = window[-1]
    had_any_prior_warn = any(warned(s) for s in window[:-1])
    active_at_arrival = warned(at_arrival)

    # Check if system explicitly entered fail-safe SYSTEM_FAULT due to obscured fault
    fault_signaled_at_arrival = faulted(at_arrival)

    if not active_at_arrival:
        if fault_signaled_at_arrival:
            # Explicit SYSTEM_FAULT warning active (fail-safe: never implies road clear)
            # Find continuous fault start
            start_ms = at_arrival.timestamp_ms
            for s in reversed(window):
                if warned(s) or faulted(s):
                    start_ms = s.timestamp_ms
                else:
                    break
            lead_s = round((t_enter - start_ms) / 1000.0, 3)
            return lead_s, (lead_s < profile.min_adequate_lead_time_s), False
        return None, True, had_any_prior_warn

    # Find contiguous start of active warning covering curve entry
    start_ms = at_arrival.timestamp_ms
    for s in reversed(window):
        if warned(s):
            start_ms = s.timestamp_ms
        else:
            break

    lead_time_s = round((t_enter - start_ms) / 1000.0, 3)
    missed = lead_time_s < profile.min_adequate_lead_time_s
    return lead_time_s, missed, False


def _evaluate_false_and_unnecessary(
    scenario: RecordedScenario,
    trace: List[_TraceStep],
    profile: RoadProfile,
) -> Tuple[int, float, float]:
    """
    Count false alert episodes on no-threat intervals, unnecessary alert seconds,
    and silent fault seconds (fault active in ground truth while strategy indicates clear).
    """
    dt_s = scenario.dt_ms / 1000.0
    approaching_vehs = [v for v in scenario.vehicles if v.approaching and v.enter_curve_ms is not None]

    def is_justified_window(side_target: str, t_ms: int) -> bool:
        # Side B sign is justified when a vehicle is approaching on Node A (and vice versa)
        opp_side = "node_a" if side_target == "node_b" else "node_b"
        nominal_lead_s = (
            profile.reaction_time_s
            + (profile.nominal_opposite_speed_mps / max(profile.brake_decel_mps2, 0.2))
            + profile.safety_buffer_s
        )
        max_justified_lead_s = min(profile.max_warning_hold_s, nominal_lead_s + 1.5)
        for v in approaching_vehs:
            if v.side != opp_side or v.enter_curve_ms is None or v.exit_curve_ms is None:
                continue
            lead_horizon_ms = int(max_justified_lead_s * 1000)
            clear_tail_ms = int((profile.clearance_hold_s + 0.5) * 1000)
            if (v.enter_curve_ms - lead_horizon_ms) <= t_ms <= (v.exit_curve_ms + clear_tail_ms):
                return True
        return False

    false_alerts = 0
    unnecessary_s = 0.0
    silent_fault_s = 0.0

    for side in ("node_a", "node_b"):
        prev_false = False
        for step in trace:
            warn = step.side_a_warn if side == "node_a" else step.side_b_warn
            fault_shown = step.side_a_fault if side == "node_a" else step.side_b_fault

            if step.fault_active_gt and not fault_shown:
                silent_fault_s += dt_s

            if warn and not fault_shown:
                if not approaching_vehs:
                    # Pure no-threat scenario (e.g., receding + noise)
                    unnecessary_s += dt_s
                    if not prev_false:
                        false_alerts += 1
                    prev_false = True
                elif not is_justified_window(side, step.timestamp_ms):
                    unnecessary_s += dt_s
                    if not prev_false:
                        false_alerts += 1
                    prev_false = True
                else:
                    prev_false = False
            else:
                prev_false = False

    return false_alerts, round(unnecessary_s, 2), round(silent_fault_s, 2)


def compare_scenario(scenario: RecordedScenario) -> Tuple[ScenarioComparisonRow, List[_TraceStep], List[_TraceStep]]:
    profile = get_profile(scenario.profile_name)
    baseline_engine = BaselineFixedWarningEngine(profile)
    blindturn_engine = SpeedAwareWarningEngine(profile)

    base_trace: List[_TraceStep] = []
    bt_trace: List[_TraceStep] = []

    for idx, frame in enumerate(scenario.frames):
        b_out = baseline_engine.step_raw(
            frame.timestamp_ms,
            reading_a=frame.reading_a,
            reading_b=frame.reading_b,
            link_up=frame.link_up,
        )
        base_trace.append(
            _TraceStep(
                timestamp_ms=frame.timestamp_ms,
                side_a_warn=b_out.side_a_warning,
                side_b_warn=b_out.side_b_warning,
                side_a_fault=False,
                side_b_fault=False,
                fault_active_gt=frame.fault_active,
            )
        )

        bt_snap = blindturn_engine.step_raw(
            frame.timestamp_ms,
            reading_a=frame.reading_a,
            reading_b=frame.reading_b,
            link_up=frame.link_up,
            scenario_id=scenario.scenario_id,
            scenario_title=scenario.title,
            step_index=idx,
            total_steps=len(scenario.frames),
        )
        bt_trace.append(
            _TraceStep(
                timestamp_ms=frame.timestamp_ms,
                side_a_warn=bt_snap.node_a.warning_active,
                side_b_warn=bt_snap.node_b.warning_active,
                side_a_fault=bt_snap.node_a.warning_state == "SYSTEM_FAULT",
                side_b_fault=bt_snap.node_b.warning_state == "SYSTEM_FAULT",
                fault_active_gt=frame.fault_active,
            )
        )

    approaching = [v for v in scenario.vehicles if v.approaching and v.enter_curve_ms is not None]

    b_leads: List[Optional[float]] = []
    bt_leads: List[Optional[float]] = []
    b_missed = 0
    bt_missed = 0
    b_premature = 0
    bt_premature = 0

    for veh in approaching:
        bl, bm, bp = _evaluate_vehicle_warnings(veh, base_trace, profile, scenario.dt_ms)
        tl, tm, tp = _evaluate_vehicle_warnings(veh, bt_trace, profile, scenario.dt_ms)
        b_leads.append(bl)
        bt_leads.append(tl)
        if bm:
            b_missed += 1
        if tm:
            bt_missed += 1
        if bp:
            b_premature += 1
        if tp:
            bt_premature += 1

    b_false, b_unnec, b_silent = _evaluate_false_and_unnecessary(scenario, base_trace, profile)
    bt_false, bt_unnec, bt_silent = _evaluate_false_and_unnecessary(scenario, bt_trace, profile)

    row = ScenarioComparisonRow(
        scenario_id=scenario.scenario_id,
        title=scenario.title,
        category=scenario.category,
        description=scenario.description,
        profile_name=scenario.profile_name,
        vehicle_count=len(approaching),
        expected_lead_min_s=profile.min_adequate_lead_time_s,
        baseline_lead_times_s=b_leads,
        blindturn_lead_times_s=bt_leads,
        baseline_missed=b_missed,
        blindturn_missed=bt_missed,
        baseline_premature_expirations=b_premature,
        blindturn_premature_expirations=bt_premature,
        baseline_false_alerts=b_false,
        blindturn_false_alerts=bt_false,
        baseline_unnecessary_s=b_unnec,
        blindturn_unnecessary_s=bt_unnec,
        baseline_silent_fault_s=b_silent,
        blindturn_silent_fault_s=bt_silent,
        notes=scenario.expected_notes,
    )
    return row, base_trace, bt_trace


def run_comparison(profile_name: str = "rural_road", scenario_id: Optional[str] = None) -> ComparisonReport:
    scenarios = generate_scenarios(profile_name)
    if scenario_id is not None:
        scenarios = [s for s in scenarios if s.scenario_id == scenario_id]
        if not scenarios:
            raise ValueError(f"Unknown scenario '{scenario_id}'")

    rows: List[ScenarioComparisonRow] = []
    b_all_leads: List[float] = []
    bt_all_leads: List[float] = []

    total_veh = 0
    b_missed_total = 0
    bt_missed_total = 0
    b_prem_total = 0
    bt_prem_total = 0
    b_false_total = 0
    bt_false_total = 0
    b_unnec_total = 0.0
    bt_unnec_total = 0.0
    b_silent_total = 0.0
    bt_silent_total = 0.0

    for sc in scenarios:
        row, _, _ = compare_scenario(sc)
        rows.append(row)
        total_veh += row.vehicle_count
        b_missed_total += row.baseline_missed
        bt_missed_total += row.blindturn_missed
        b_prem_total += row.baseline_premature_expirations
        bt_prem_total += row.blindturn_premature_expirations
        b_false_total += row.baseline_false_alerts
        bt_false_total += row.blindturn_false_alerts
        b_unnec_total += row.baseline_unnecessary_s
        bt_unnec_total += row.blindturn_unnecessary_s
        b_silent_total += row.baseline_silent_fault_s
        bt_silent_total += row.blindturn_silent_fault_s
        b_all_leads.extend([x for x in row.baseline_lead_times_s if x is not None])
        bt_all_leads.extend([x for x in row.blindturn_lead_times_s if x is not None])

    def build_metrics(
        strategy: str,
        missed: int,
        prem: int,
        false_cnt: int,
        unnec_s: float,
        silent_s: float,
        leads: List[float],
    ) -> StrategyMetrics:
        timely = max(0, total_veh - missed)
        rate = round((timely / total_veh) * 100.0, 1) if total_veh > 0 else 100.0
        return StrategyMetrics(
            strategy=strategy,  # type: ignore[arg-type]
            scenarios_evaluated=len(rows),
            approaching_vehicles_total=total_veh,
            timely_warnings=timely,
            missed_detections=missed,
            premature_expirations=prem,
            false_alerts=false_cnt,
            unnecessary_alert_seconds=round(unnec_s, 2),
            silent_fault_seconds=round(silent_s, 2),
            mean_lead_time_s=round(sum(leads) / len(leads), 3) if leads else None,
            min_lead_time_s=round(min(leads), 3) if leads else None,
            max_lead_time_s=round(max(leads), 3) if leads else None,
            adequate_warning_rate_pct=rate,
        )

    return ComparisonReport(
        profile_name=profile_name,
        generated_at=datetime.now(timezone.utc).isoformat(),
        baseline=build_metrics(
            "baseline", b_missed_total, b_prem_total, b_false_total, b_unnec_total, b_silent_total, b_all_leads
        ),
        blindturn=build_metrics(
            "blindturn", bt_missed_total, bt_prem_total, bt_false_total, bt_unnec_total, bt_silent_total, bt_all_leads
        ),
        scenarios=rows,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Compare Baseline vs BlindTurn warning strategies.")
    parser.add_argument("--profile", default="rural_road", choices=list(PROFILES.keys()))
    parser.add_argument("--scenario", default=None)
    parser.add_argument("--json-out", default=None)
    args = parser.parse_args()

    report = run_comparison(profile_name=args.profile, scenario_id=args.scenario)
    if args.json_out:
        out_path = Path(args.json_out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(report.model_dump_json(indent=2), encoding="utf-8")

    print(f"=== BlindTurn vs Baseline Comparison ({report.profile_name}) ===")
    print(f"Scenarios: {report.blindturn.scenarios_evaluated} | Approaching vehicles: {report.blindturn.approaching_vehicles_total}")
    print(
        f"Baseline  -> Timely: {report.baseline.timely_warnings}/{report.baseline.approaching_vehicles_total} "
        f"({report.baseline.adequate_warning_rate_pct}%), Missed: {report.baseline.missed_detections}, "
        f"Premature Expiry: {report.baseline.premature_expirations}, False Alerts: {report.baseline.false_alerts}, "
        f"Unnecessary s: {report.baseline.unnecessary_alert_seconds}, Silent Fault s: {report.baseline.silent_fault_seconds}, "
        f"Mean Lead: {report.baseline.mean_lead_time_s}s"
    )
    print(
        f"BlindTurn -> Timely: {report.blindturn.timely_warnings}/{report.blindturn.approaching_vehicles_total} "
        f"({report.blindturn.adequate_warning_rate_pct}%), Missed: {report.blindturn.missed_detections}, "
        f"Premature Expiry: {report.blindturn.premature_expirations}, False Alerts: {report.blindturn.false_alerts}, "
        f"Unnecessary s: {report.blindturn.unnecessary_alert_seconds}, Silent Fault s: {report.blindturn.silent_fault_seconds}, "
        f"Mean Lead: {report.blindturn.mean_lead_time_s}s"
    )


if __name__ == "__main__":
    main()
