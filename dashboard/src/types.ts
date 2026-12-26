export type WarningState =
  | "NORMAL_CAUTION"
  | "ONCOMING_WARNING"
  | "HIGH_PRIORITY_DUAL"
  | "SYSTEM_FAULT";

export interface RoadProfile {
  name: string;
  label: string;
  description: string;
  sensor_range_m: number;
  sensor_offset_to_curve_m: number;
  conflict_zone_length_m: number;
  reaction_time_s: number;
  brake_decel_mps2: number;
  safety_buffer_s: number;
  nominal_opposite_speed_mps: number;
  fast_approach_speed_mps: number;
  min_adequate_lead_time_s: number;
  baseline_trigger_distance_m: number;
  baseline_fixed_duration_s: number;
}

export interface NodeTelemetry {
  node_id: "node_a" | "node_b";
  timestamp_ms: number;
  distance_m: number;
  speed_mps: number;
  speed_kmh: number;
  estimated_ttc_s: number;
  vehicle_approaching: boolean;
  sensor_healthy: boolean;
  link_healthy: boolean;
  quality_flags: number;
  quality_flag_names: string[];
  rejected_readings: number;
  total_readings: number;
  warning_state: WarningState;
  relay_pattern: string;
  warning_active: boolean;
  fast_approach: boolean;
  required_lead_time_s: number;
  dynamic_trigger_distance_m: number;
  oncoming_speed_mps: number;
  oncoming_ttc_s: number;
  active_warning_lead_time_s: number | null;
  fault_reasons: string[];
}

export interface IntersectionSnapshot {
  timestamp_ms: number;
  profile_name: string;
  system_state: WarningState;
  node_a: NodeTelemetry;
  node_b: NodeTelemetry;
  active_alerts: string[];
  source_mode: string;
  scenario_id: string | null;
  scenario_title: string | null;
  step_index: number;
  total_steps: number;
}

export interface EventRecord {
  id: number;
  timestamp_ms: number;
  created_at: string;
  node_id: string;
  event_type: string;
  severity: "info" | "warning" | "critical";
  strategy: string;
  scenario_id: string | null;
  message: string;
  details: Record<string, unknown>;
}

export interface ScenarioSummary {
  scenario_id: string;
  title: string;
  category: string;
  description: string;
  profile_name: string;
  duration_ms: number;
  total_frames: number;
  expected_notes: string;
}

export interface StrategyMetrics {
  strategy: "baseline" | "blindturn";
  scenarios_evaluated: number;
  approaching_vehicles_total: number;
  timely_warnings: number;
  missed_detections: number;
  premature_expirations: number;
  false_alerts: number;
  unnecessary_alert_seconds: number;
  silent_fault_seconds: number;
  mean_lead_time_s: number | null;
  min_lead_time_s: number | null;
  max_lead_time_s: number | null;
  adequate_warning_rate_pct: number;
}

export interface ScenarioComparisonRow {
  scenario_id: string;
  title: string;
  category: string;
  description: string;
  profile_name: string;
  vehicle_count: number;
  expected_lead_min_s: number;
  baseline_lead_times_s: Array<number | null>;
  blindturn_lead_times_s: Array<number | null>;
  baseline_missed: number;
  blindturn_missed: number;
  baseline_premature_expirations: number;
  blindturn_premature_expirations: number;
  baseline_false_alerts: number;
  blindturn_false_alerts: number;
  baseline_unnecessary_s: number;
  blindturn_unnecessary_s: number;
  baseline_silent_fault_s: number;
  blindturn_silent_fault_s: number;
  notes: string;
}

export interface ComparisonReport {
  profile_name: string;
  generated_at: string;
  baseline: StrategyMetrics;
  blindturn: StrategyMetrics;
  scenarios: ScenarioComparisonRow[];
}

export interface ReplayStatus {
  playing: boolean;
  profile_name: string;
  scenario_id: string;
  playback_speed: number;
  injected_fault: "none" | "sensor_a" | "sensor_b" | "link_loss";
  step_index: number;
  total_steps: number;
}
