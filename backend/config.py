from __future__ import annotations

from pathlib import Path
from typing import Dict
from pydantic import BaseModel, Field


BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "backend" / "data"
DEFAULT_DB_PATH = DATA_DIR / "blindturn_events.db"


class RoadProfile(BaseModel):
    name: str
    label: str
    description: str
    sensor_range_m: float = Field(gt=0)
    sensor_offset_to_curve_m: float = Field(ge=0)
    conflict_zone_length_m: float = Field(gt=0)
    reaction_time_s: float = Field(gt=0)
    brake_decel_mps2: float = Field(gt=0)
    safety_buffer_s: float = Field(ge=0)
    nominal_opposite_speed_mps: float = Field(gt=0)
    fast_approach_speed_mps: float = Field(gt=0)
    min_approach_speed_mps: float = Field(gt=0)
    max_plausible_speed_mps: float = Field(gt=0)
    min_warning_hold_s: float = Field(gt=0)
    max_warning_hold_s: float = Field(gt=0)
    clearance_hold_s: float = Field(ge=0)
    link_timeout_ms: int = Field(gt=0)
    min_flux: int = Field(ge=0, default=100)
    max_flux: int = Field(gt=0, default=65000)
    min_adequate_lead_time_s: float = Field(gt=0)
    baseline_trigger_distance_m: float = Field(gt=0)
    baseline_fixed_duration_s: float = Field(gt=0)


PROFILES: Dict[str, RoadProfile] = {
    "rural_road": RoadProfile(
        name="rural_road",
        label="Rural Road Pilot (60 m Sensor Coverage)",
        description=(
            "Full-scale narrow rural road bend simulation with long-range roadside sensing (60 m), "
            "40 km/h nominal opposite speed, and 1.5 s human perception-reaction time."
        ),
        sensor_range_m=60.0,
        sensor_offset_to_curve_m=5.0,
        conflict_zone_length_m=15.0,
        reaction_time_s=1.5,
        brake_decel_mps2=4.5,
        safety_buffer_s=1.0,
        nominal_opposite_speed_mps=11.11,  # 40 km/h
        fast_approach_speed_mps=15.28,     # 55 km/h
        min_approach_speed_mps=0.8,
        max_plausible_speed_mps=45.0,
        min_warning_hold_s=2.0,
        max_warning_hold_s=12.0,
        clearance_hold_s=1.5,
        link_timeout_ms=800,
        min_adequate_lead_time_s=2.5,      # Reaction (1.5s) + minimum braking margin (1.0s)
        baseline_trigger_distance_m=20.0,  # Fixed-distance trigger baseline
        baseline_fixed_duration_s=3.0,     # SAFE-TURN fixed 3 s duration
    ),
    "tfluna_corridor": RoadProfile(
        name="tfluna_corridor",
        label="TF-Luna Corridor Test (8 m Hardware Max Range)",
        description=(
            "Controlled corridor/bench test using TF-Luna's maximum ~8 m range with low-speed "
            "two-wheelers or walking/push-cart surrogates."
        ),
        sensor_range_m=8.0,
        sensor_offset_to_curve_m=2.0,
        conflict_zone_length_m=3.0,
        reaction_time_s=1.0,
        brake_decel_mps2=3.5,
        safety_buffer_s=0.6,
        nominal_opposite_speed_mps=4.0,
        fast_approach_speed_mps=6.0,
        min_approach_speed_mps=0.4,
        max_plausible_speed_mps=25.0,
        min_warning_hold_s=1.5,
        max_warning_hold_s=10.0,
        clearance_hold_s=1.2,
        link_timeout_ms=800,
        min_adequate_lead_time_s=1.4,
        baseline_trigger_distance_m=3.5,
        baseline_fixed_duration_s=3.0,
    ),
    "tabletop_1m": RoadProfile(
        name="tabletop_1m",
        label="Tabletop 1 m Demo (SAFE-TURN Reference Scale)",
        description=(
            "1-metre tabletop prototype matching SAFE-TURN's default 1.0 m detection zone and "
            "3.0 s fixed relay duration with toy vehicles. Cannot support real highway speeds."
        ),
        sensor_range_m=1.0,
        sensor_offset_to_curve_m=0.0,
        conflict_zone_length_m=0.3,
        reaction_time_s=0.5,
        brake_decel_mps2=0.8,
        safety_buffer_s=0.3,
        nominal_opposite_speed_mps=0.4,
        fast_approach_speed_mps=0.55,
        min_approach_speed_mps=0.12,
        max_plausible_speed_mps=4.0,
        min_warning_hold_s=1.0,
        max_warning_hold_s=6.0,
        clearance_hold_s=0.8,
        link_timeout_ms=800,
        min_adequate_lead_time_s=0.8,
        baseline_trigger_distance_m=1.0,   # Exact SAFE-TURN default threshold
        baseline_fixed_duration_s=3.0,     # Exact SAFE-TURN default relay duration
    ),
}


def get_profile(name: str) -> RoadProfile:
    if name not in PROFILES:
        raise ValueError(f"Unknown profile '{name}'. Available: {list(PROFILES.keys())}")
    return PROFILES[name]
