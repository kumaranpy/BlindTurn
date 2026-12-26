from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field


WarningStateStr = Literal[
    "NORMAL_CAUTION",
    "ONCOMING_WARNING",
    "HIGH_PRIORITY_DUAL",
    "SYSTEM_FAULT",
]

NodeIdStr = Literal["node_a", "node_b"]


class RawReadingInput(BaseModel):
    node_id: NodeIdStr
    timestamp_ms: int = Field(ge=0)
    distance_cm: int = 0
    flux: int = 600
    i2c_ok: bool = True
    temperature_c: float = 28.0


class TelemetryPairInput(BaseModel):
    timestamp_ms: int = Field(ge=0)
    node_a: Optional[RawReadingInput] = None
    node_b: Optional[RawReadingInput] = None
    link_up: bool = True


class NodeTelemetry(BaseModel):
    node_id: NodeIdStr
    timestamp_ms: int
    distance_m: float
    speed_mps: float
    speed_kmh: float
    estimated_ttc_s: float
    vehicle_approaching: bool
    sensor_healthy: bool
    link_healthy: bool
    quality_flags: int
    quality_flag_names: List[str]
    rejected_readings: int
    total_readings: int
    warning_state: WarningStateStr
    relay_pattern: str
    warning_active: bool
    fast_approach: bool
    required_lead_time_s: float
    dynamic_trigger_distance_m: float
    oncoming_speed_mps: float
    oncoming_ttc_s: float
    active_warning_lead_time_s: Optional[float] = None
    fault_reasons: List[str] = Field(default_factory=list)


class IntersectionSnapshot(BaseModel):
    timestamp_ms: int
    profile_name: str
    system_state: WarningStateStr
    node_a: NodeTelemetry
    node_b: NodeTelemetry
    active_alerts: List[str]
    source_mode: str = "replay"
    scenario_id: Optional[str] = None
    scenario_title: Optional[str] = None
    step_index: int = 0
    total_steps: int = 0


class EventRecord(BaseModel):
    id: Optional[int] = None
    timestamp_ms: int
    created_at: Optional[str] = None
    node_id: str
    event_type: str
    severity: Literal["info", "warning", "critical"]
    strategy: str = "blindturn"
    scenario_id: Optional[str] = None
    message: str
    details: Dict[str, Any] = Field(default_factory=dict)


class ReplayControlRequest(BaseModel):
    scenario_id: Optional[str] = None
    profile_name: Optional[str] = None
    playback_speed: Optional[float] = Field(default=None, gt=0.1, le=20.0)


class FaultInjectionRequest(BaseModel):
    fault_type: Literal["none", "sensor_a", "sensor_b", "link_loss"]


class SimulationRequest(BaseModel):
    profile_name: str = "rural_road"
    scenario_id: Optional[str] = None


class StrategyMetrics(BaseModel):
    strategy: Literal["baseline", "blindturn"]
    scenarios_evaluated: int
    approaching_vehicles_total: int
    timely_warnings: int
    missed_detections: int
    premature_expirations: int
    false_alerts: int
    unnecessary_alert_seconds: float
    silent_fault_seconds: float
    mean_lead_time_s: Optional[float]
    min_lead_time_s: Optional[float]
    max_lead_time_s: Optional[float]
    adequate_warning_rate_pct: float


class ScenarioComparisonRow(BaseModel):
    scenario_id: str
    title: str
    category: str
    description: str
    profile_name: str
    vehicle_count: int
    expected_lead_min_s: float
    baseline_lead_times_s: List[Optional[float]]
    blindturn_lead_times_s: List[Optional[float]]
    baseline_missed: int
    blindturn_missed: int
    baseline_premature_expirations: int
    blindturn_premature_expirations: int
    baseline_false_alerts: int
    blindturn_false_alerts: int
    baseline_unnecessary_s: float
    blindturn_unnecessary_s: float
    baseline_silent_fault_s: float
    blindturn_silent_fault_s: float
    notes: str


class ComparisonReport(BaseModel):
    profile_name: str
    generated_at: str
    baseline: StrategyMetrics
    blindturn: StrategyMetrics
    scenarios: List[ScenarioComparisonRow]
