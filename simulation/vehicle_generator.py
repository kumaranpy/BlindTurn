from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from backend.config import RoadProfile, get_profile


@dataclass
class GroundTruthVehicle:
    vehicle_id: str
    side: str                       # "node_a" or "node_b"
    speed_mps: float                # positive = approaching, negative = receding
    start_distance_m: float
    start_time_ms: int
    approaching: bool = True
    enter_curve_ms: Optional[int] = None
    exit_curve_ms: Optional[int] = None
    stops_at_m: Optional[float] = None
    fault_obscured: bool = False


@dataclass
class RecordedFrame:
    timestamp_ms: int
    reading_a: Tuple[bool, int, int]   # (i2c_ok, distance_cm, flux)
    reading_b: Tuple[bool, int, int]
    link_up: bool = True
    true_pos_a_m: Optional[float] = None
    true_pos_b_m: Optional[float] = None
    true_speed_a_mps: float = 0.0
    true_speed_b_mps: float = 0.0
    fault_active: bool = False


@dataclass
class RecordedScenario:
    scenario_id: str
    title: str
    category: str
    description: str
    profile_name: str
    dt_ms: int
    duration_ms: int
    vehicles: List[GroundTruthVehicle]
    frames: List[RecordedFrame]
    expected_notes: str = ""


def _scale_speed(profile: RoadProfile, road_speed_mps: float) -> float:
    """Scale a road-speed value cleanly to the active sensor profile."""
    if profile.name == "rural_road":
        return road_speed_mps
    if profile.name == "tfluna_corridor":
        return round(road_speed_mps * (profile.nominal_opposite_speed_mps / 11.11), 3)
    # tabletop_1m: scale to realistic toy-car tabletop speed (0.15 - 1.25 m/s)
    return round(road_speed_mps * (profile.nominal_opposite_speed_mps / 11.11), 3)


def _simulate_track(
    profile: RoadProfile,
    vehicles: List[GroundTruthVehicle],
    duration_ms: int,
    dt_ms: int = 50,
    seed: int = 42,
    spike_frames_a: Optional[Dict[int, int]] = None,
    spike_frames_b: Optional[Dict[int, int]] = None,
    low_flux_frames_a: Optional[set[int]] = None,
    low_flux_frames_b: Optional[set[int]] = None,
    i2c_fail_window_a: Optional[Tuple[int, int]] = None,
    i2c_fail_window_b: Optional[Tuple[int, int]] = None,
    link_drop_window: Optional[Tuple[int, int]] = None,
) -> List[RecordedFrame]:
    rng = random.Random(seed)
    spike_frames_a = spike_frames_a or {}
    spike_frames_b = spike_frames_b or {}
    low_flux_frames_a = low_flux_frames_a or set()
    low_flux_frames_b = low_flux_frames_b or set()

    # Compute exact curve entry & exit times for ground-truth approaching vehicles
    for v in vehicles:
        if v.approaching and v.speed_mps > 0 and v.stops_at_m is None:
            dist_to_curve = v.start_distance_m + profile.sensor_offset_to_curve_m
            v.enter_curve_ms = v.start_time_ms + int((dist_to_curve / v.speed_mps) * 1000)
            v.exit_curve_ms = v.enter_curve_ms + int((profile.conflict_zone_length_m / v.speed_mps) * 1000)

    frames: List[RecordedFrame] = []
    steps = (duration_ms // dt_ms) + 1

    for step_idx in range(steps):
        t_ms = step_idx * dt_ms

        def sample_side(side: str) -> Tuple[Optional[float], float]:
            closest_dist: Optional[float] = None
            closest_speed = 0.0
            for v in vehicles:
                if v.side != side or t_ms < v.start_time_ms:
                    continue
                elapsed_s = (t_ms - v.start_time_ms) / 1000.0
                if v.approaching:
                    pos = v.start_distance_m - v.speed_mps * elapsed_s
                    if v.stops_at_m is not None and pos <= v.stops_at_m:
                        pos = v.stops_at_m
                        spd = 0.0
                    else:
                        spd = v.speed_mps
                    if 0.05 <= pos <= profile.sensor_range_m:
                        if closest_dist is None or pos < closest_dist:
                            closest_dist = pos
                            closest_speed = spd
                else:
                    # Receding away from sensor
                    pos = v.start_distance_m + abs(v.speed_mps) * elapsed_s
                    if 0.05 <= pos <= profile.sensor_range_m:
                        if closest_dist is None or pos < closest_dist:
                            closest_dist = pos
                            closest_speed = -abs(v.speed_mps)
            return closest_dist, closest_speed

        pos_a, spd_a = sample_side("node_a")
        pos_b, spd_b = sample_side("node_b")

        def make_reading(
            pos_m: Optional[float],
            step: int,
            t_cur: int,
            spikes: Dict[int, int],
            low_flux: set[int],
            i2c_win: Optional[Tuple[int, int]],
        ) -> Tuple[bool, int, int]:
            if i2c_win is not None and i2c_win[0] <= t_cur <= i2c_win[1]:
                return (False, 0, 0)
            if step in spikes:
                return (True, spikes[step], 750)
            if step in low_flux:
                noisy_cm = int((pos_m if pos_m is not None else profile.sensor_range_m * 0.4) * 100)
                return (True, noisy_cm, 35)
            if pos_m is None:
                # Clear road: TF-Luna beyond range returns 0 cm with weak background flux
                return (True, 0, 45)
            noise_m = rng.gauss(0.0, 0.008 if profile.name == "tabletop_1m" else 0.03)
            dist_cm = max(5, int(round((pos_m + noise_m) * 100)))
            flux = rng.randint(550, 1400)
            return (True, dist_cm, flux)

        r_a = make_reading(pos_a, step_idx, t_ms, spike_frames_a, low_flux_frames_a, i2c_fail_window_a)
        r_b = make_reading(pos_b, step_idx, t_ms, spike_frames_b, low_flux_frames_b, i2c_fail_window_b)
        link_up = not (link_drop_window is not None and link_drop_window[0] <= t_ms <= link_drop_window[1])
        fault_active = (not r_a[0]) or (not r_b[0]) or (not link_up)

        frames.append(
            RecordedFrame(
                timestamp_ms=t_ms,
                reading_a=r_a,
                reading_b=r_b,
                link_up=link_up,
                true_pos_a_m=pos_a,
                true_pos_b_m=pos_b,
                true_speed_a_mps=spd_a,
                true_speed_b_mps=spd_b,
                fault_active=fault_active,
            )
        )

    return frames


def generate_scenarios(profile_name: str = "rural_road") -> List[RecordedScenario]:
    """Generate the canonical deterministic suite of 10 recorded scenarios for a profile."""
    profile = get_profile(profile_name)
    r = profile.sensor_range_m
    scenarios: List[RecordedScenario] = []

    # 1. Moderate two-wheeler
    v1 = _scale_speed(profile, 10.6)  # ~38 km/h
    veh1 = [GroundTruthVehicle("veh_a1", "node_a", v1, r * 0.98, 500)]
    dur1 = int(((r + profile.sensor_offset_to_curve_m + profile.conflict_zone_length_m) / v1) * 1000) + 2500
    scenarios.append(
        RecordedScenario(
            scenario_id="moderate_two_wheeler",
            title="Moderate Two-Wheeler Approach",
            category="nominal",
            description="Single two-wheeler approaching blind curve at ~38 km/h nominal speed.",
            profile_name=profile_name,
            dt_ms=50,
            duration_ms=dur1,
            vehicles=veh1,
            frames=_simulate_track(profile, veh1, dur1, seed=101),
            expected_notes="BlindTurn triggers earlier based on dynamic stopping lead time and holds through bend clearance.",
        )
    )

    # 2. Fast motorcycle approach
    v2 = _scale_speed(profile, 20.0)  # 72 km/h
    veh2 = [GroundTruthVehicle("veh_a_fast", "node_a", v2, r * 0.98, 400)]
    dur2 = int(((r + profile.sensor_offset_to_curve_m + profile.conflict_zone_length_m) / v2) * 1000) + 2500
    scenarios.append(
        RecordedScenario(
            scenario_id="fast_motorcycle",
            title="Fast Motorcycle Approach (72 km/h)",
            category="fast_approach",
            description="High-speed rider entering sensor zone. Tests early trigger advantage.",
            profile_name=profile_name,
            dt_ms=50,
            duration_ms=dur2,
            vehicles=veh2,
            frames=_simulate_track(profile, veh2, dur2, seed=102),
            expected_notes="Baseline waits for fixed trigger distance and yields insufficient lead time; BlindTurn triggers at outer sensor edge.",
        )
    )

    # 3. Extreme speed physical-limit failure case
    v3 = _scale_speed(profile, 34.0)  # ~122 km/h — physically exceeds sensor horizon reaction+braking window
    veh3 = [GroundTruthVehicle("veh_a_extreme", "node_a", v3, r * 0.98, 400)]
    dur3 = int(((r + profile.sensor_offset_to_curve_m + profile.conflict_zone_length_m) / v3) * 1000) + 2500
    scenarios.append(
        RecordedScenario(
            scenario_id="extreme_speed_limit",
            title="Extreme Speed Beyond Sensor Horizon (122 km/h)",
            category="failure_analysis",
            description="Physical coverage limit test: vehicle arrives faster than minimum adequate reaction + braking lead time.",
            profile_name=profile_name,
            dt_ms=50,
            duration_ms=dur3,
            vehicles=veh3,
            frames=_simulate_track(profile, veh3, dur3, seed=103),
            expected_notes="Honest physical failure case: even immediate edge triggering cannot exceed (sensor_range / speed).",
        )
    )

    # 4. Slow tractor / loaded cart
    v4 = _scale_speed(profile, 3.2)  # ~11.5 km/h
    veh4 = [GroundTruthVehicle("veh_a_slow", "node_a", v4, r * 0.95, 500)]
    dur4 = int(((r + profile.sensor_offset_to_curve_m + profile.conflict_zone_length_m) / v4) * 1000) + 3000
    scenarios.append(
        RecordedScenario(
            scenario_id="slow_tractor",
            title="Slow Rural Tractor / Loaded Cart (11.5 km/h)",
            category="slow_approach",
            description="Slow heavy vehicle taking >5 s from fixed trigger distance to reach the curve.",
            profile_name=profile_name,
            dt_ms=50,
            duration_ms=dur4,
            vehicles=veh4,
            frames=_simulate_track(profile, veh4, dur4, seed=104),
            expected_notes="Baseline 3s fixed warning expires mid-approach before curve entry; BlindTurn tracks adaptively until clearance.",
        )
    )

    # 5. Dual opposite approaches
    v5a = _scale_speed(profile, 14.0)  # 50.4 km/h
    v5b = _scale_speed(profile, 12.5)  # 45.0 km/h
    veh5 = [
        GroundTruthVehicle("veh_a_dual", "node_a", v5a, r * 0.96, 400),
        GroundTruthVehicle("veh_b_dual", "node_b", v5b, r * 0.94, 700),
    ]
    dur5 = int(((r + profile.sensor_offset_to_curve_m + profile.conflict_zone_length_m) / min(v5a, v5b)) * 1000) + 3000
    scenarios.append(
        RecordedScenario(
            scenario_id="dual_opposite_approach",
            title="Simultaneous Dual Opposite Approaches",
            category="dual_approach",
            description="Vehicles approach from both Side A and Side B toward a narrow single-lane blind bend.",
            profile_name=profile_name,
            dt_ms=50,
            duration_ms=dur5,
            vehicles=veh5,
            frames=_simulate_track(profile, veh5, dur5, seed=105),
            expected_notes="BlindTurn escalates both signs to HIGH_PRIORITY_DUAL rapid strobe.",
        )
    )

    # 6. Receding vehicle + LiDAR spike & low-flux noise
    v6 = _scale_speed(profile, 9.0)
    veh6 = [
        GroundTruthVehicle("veh_a_receding", "node_a", v6, r * 0.15, 500, approaching=False),
    ]
    dur6 = 7000
    spikes_b = {20: int(r * 35), 21: int(r * 25), 75: int(r * 30), 76: int(r * 18)}
    low_flux_a = {35, 36, 37, 90, 91}
    scenarios.append(
        RecordedScenario(
            scenario_id="receding_and_noise",
            title="Receding Vehicle + LiDAR Spikes & Low-Flux Glitches",
            category="noise_rejection",
            description="No oncoming threat: departing traffic on A plus single-frame distance spikes and weak-flux returns.",
            profile_name=profile_name,
            dt_ms=50,
            duration_ms=dur6,
            vehicles=veh6,
            frames=_simulate_track(
                profile,
                veh6,
                dur6,
                seed=106,
                spike_frames_b=spikes_b,
                low_flux_frames_a=low_flux_a,
            ),
            expected_notes="Baseline false-triggers on receding speed and glitches; BlindTurn rejects unreliable frames cleanly.",
        )
    )

    # 7. Vehicle creeps forward and stops well outside curve (outside dynamic trigger, inside baseline)
    v7 = _scale_speed(profile, 2.5)
    start_7 = min(r * 0.55, profile.baseline_trigger_distance_m * 1.15)
    stop_dist = min(r * 0.42, profile.baseline_trigger_distance_m * 0.85)
    veh7 = [
        GroundTruthVehicle("veh_a_stopped", "node_a", v7, start_7, 400, approaching=True, stops_at_m=stop_dist),
    ]
    dur7 = 7000
    scenarios.append(
        RecordedScenario(
            scenario_id="stopped_before_curve",
            title="Slow Vehicle Stops Roadside Before Curve",
            category="false_alert_control",
            description="Slow vehicle pulls up and parks safely before entering BlindTurn's dynamic trigger zone.",
            profile_name=profile_name,
            dt_ms=50,
            duration_ms=dur7,
            vehicles=veh7,
            frames=_simulate_track(profile, veh7, dur7, seed=107),
            expected_notes="Baseline triggers at fixed distance even for a slow vehicle stopping short; BlindTurn avoids unnecessary alert.",
        )
    )

    # 8. Sensor I2C disconnection during approach
    v8 = _scale_speed(profile, 11.5)
    veh8 = [GroundTruthVehicle("veh_a_fault", "node_a", v8, r * 0.96, 1500, fault_obscured=True)]
    dur8 = 9000
    scenarios.append(
        RecordedScenario(
            scenario_id="sensor_i2c_fault",
            title="Node A TF-Luna I2C Disconnect Fault",
            category="fault_safety",
            description="Node A LiDAR disconnects at t=1.0s while an unseen vehicle approaches at 41 km/h.",
            profile_name=profile_name,
            dt_ms=50,
            duration_ms=dur8,
            vehicles=veh8,
            frames=_simulate_track(profile, veh8, dur8, seed=108, i2c_fail_window_a=(1000, 7800)),
            expected_notes="Baseline stays dark (falsely implies clear road); BlindTurn detects I2C_FAIL and triggers SYSTEM_FAULT.",
        )
    )

    # 9. ESP-NOW link outage during approach
    v9 = _scale_speed(profile, 13.0)
    veh9 = [GroundTruthVehicle("veh_b_linkdrop", "node_b", v9, r * 0.96, 1400, fault_obscured=True)]
    dur9 = 9000
    scenarios.append(
        RecordedScenario(
            scenario_id="espnow_link_outage",
            title="ESP-NOW Peer Link Outage",
            category="fault_safety",
            description="Wireless ESP-NOW link drops between t=0.8s and t=7.2s during an approach on Side B.",
            profile_name=profile_name,
            dt_ms=50,
            duration_ms=dur9,
            vehicles=veh9,
            frames=_simulate_track(profile, veh9, dur9, seed=109, link_drop_window=(800, 7200)),
            expected_notes="Baseline misses the oncoming vehicle silently; BlindTurn triggers SYSTEM_FAULT after 0.8s link timeout.",
        )
    )

    # 10. Back-to-back platoon (slow scooter followed closely by fast car)
    v10a = _scale_speed(profile, 9.5)
    v10b = _scale_speed(profile, 17.5)
    gap_ms = 2400 if profile_name == "rural_road" else 1600
    veh10 = [
        GroundTruthVehicle("veh_a_lead", "node_a", v10a, r * 0.96, 400),
        GroundTruthVehicle("veh_a_chase", "node_a", v10b, r * 0.98, 400 + gap_ms),
    ]
    dur10 = gap_ms + int(((r + profile.sensor_offset_to_curve_m + profile.conflict_zone_length_m) / v10a) * 1000) + 2500
    scenarios.append(
        RecordedScenario(
            scenario_id="platoon_back_to_back",
            title="Back-to-Back Platoon (Slow Lead + Fast Tail)",
            category="multi_vehicle",
            description="Two consecutive vehicles on Side A where the trailing vehicle approaches faster.",
            profile_name=profile_name,
            dt_ms=50,
            duration_ms=dur10,
            vehicles=veh10,
            frames=_simulate_track(profile, veh10, dur10, seed=110),
            expected_notes="BlindTurn tracks continuous oncoming threat across both vehicles without premature gap-outs.",
        )
    )

    return scenarios


def get_scenario_by_id(scenario_id: str, profile_name: str = "rural_road") -> RecordedScenario:
    for sc in generate_scenarios(profile_name):
        if sc.scenario_id == scenario_id:
            return sc
    raise ValueError(f"Unknown scenario '{scenario_id}'")
