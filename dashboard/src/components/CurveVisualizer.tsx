import React from "react";
import type { IntersectionSnapshot, RoadProfile, WarningState } from "../types";

interface CurveVisualizerProps {
  snapshot: IntersectionSnapshot;
  profile: RoadProfile | undefined;
}

function stateColor(state: WarningState): string {
  switch (state) {
    case "SYSTEM_FAULT":
      return "#ef4444";
    case "HIGH_PRIORITY_DUAL":
      return "#f97316";
    case "ONCOMING_WARNING":
      return "#f59e0b";
    default:
      return "#22c55e";
  }
}

function signBadgeLabel(state: WarningState, fastApproach: boolean): string {
  switch (state) {
    case "SYSTEM_FAULT":
      return "FAULT - CHECK";
    case "HIGH_PRIORITY_DUAL":
      return "DUAL ALERT!";
    case "ONCOMING_WARNING":
      return fastApproach ? "FAST ONCOMING!" : "ONCOMING";
    default:
      return "CAUTION";
  }
}

export const CurveVisualizer: React.FC<CurveVisualizerProps> = ({ snapshot, profile }) => {
  const maxRange = profile?.sensor_range_m ?? 60;
  const { node_a, node_b } = snapshot;

  // Map distance_m [maxRange .. 0] along left/right approach segments
  // Left approach runs x = 60 (far) -> x = 250 (curve mouth)
  // Right approach runs x = 660 (far) -> x = 470 (curve mouth)
  const mapDistToXLeft = (d: number) => {
    const clamped = Math.max(0, Math.min(maxRange, d));
    const ratio = 1 - clamped / maxRange;
    return 65 + ratio * 195;
  };
  const mapDistToXRight = (d: number) => {
    const clamped = Math.max(0, Math.min(maxRange, d));
    const ratio = 1 - clamped / maxRange;
    return 655 - ratio * 195;
  };

  const trigXLeft =
    node_b.dynamic_trigger_distance_m > 0 ? mapDistToXLeft(node_b.dynamic_trigger_distance_m) : null;
  const trigXRight =
    node_a.dynamic_trigger_distance_m > 0 ? mapDistToXRight(node_a.dynamic_trigger_distance_m) : null;

  const hasVehA = node_a.distance_m >= 0 && node_a.sensor_healthy;
  const hasVehB = node_b.distance_m >= 0 && node_b.sensor_healthy;
  const linkHealthy = node_a.link_healthy && node_b.link_healthy;

  const colorA = stateColor(node_a.warning_state);
  const colorB = stateColor(node_b.warning_state);

  return (
    <div className="panel visualizer-panel">
      <div className="panel-header">
        <div>
          <h2>Blind Curve Live Geometry</h2>
          <p className="panel-subtitle">
            {snapshot.scenario_title ?? "Live Telemetry Stream"} ·{" "}
            {profile?.label ?? snapshot.profile_name}
          </p>
        </div>
        <div className="progress-pill">
          {snapshot.total_steps > 0
            ? `Frame ${snapshot.step_index + 1} / ${snapshot.total_steps}`
            : "Live Stream"}
        </div>
      </div>

      <svg viewBox="0 0 720 270" className="curve-svg" role="img" aria-label="Blind curve diagram">
        <defs>
          <linearGradient id="roadGrad" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="#1e293b" />
            <stop offset="100%" stopColor="#0f172a" />
          </linearGradient>
          <linearGradient id="hillGrad" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="#14532d" stopOpacity="0.65" />
            <stop offset="100%" stopColor="#052e16" stopOpacity="0.9" />
          </linearGradient>
        </defs>

        {/* Roadway path forming narrow blind curve */}
        <path
          d="M 40 205 L 245 205 Q 360 205 360 95 Q 360 205 475 205 L 680 205"
          fill="none"
          stroke="url(#roadGrad)"
          strokeWidth="54"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
        {/* Proper U-bend conflict curve */}
        <path
          d="M 40 205 L 240 205 C 315 205 320 75 360 75 C 400 75 405 205 480 205 L 680 205"
          fill="none"
          stroke="#1e293b"
          strokeWidth="50"
          strokeLinecap="round"
        />
        <path
          d="M 40 205 L 240 205 C 315 205 320 75 360 75 C 400 75 405 205 480 205 L 680 205"
          fill="none"
          stroke="#eab308"
          strokeWidth="2"
          strokeDasharray="10 8"
          opacity="0.65"
        />

        {/* Blind Obstruction Hill / Foliage inside curve */}
        <path
          d="M 270 232 Q 360 120 450 232 Z"
          fill="url(#hillGrad)"
          stroke="#166534"
          strokeWidth="1.5"
        />
        <text x="360" y="198" textAnchor="middle" fill="#86efac" fontSize="11" fontWeight="700">
          BLIND OBSTRUCTION
        </text>
        <text x="360" y="213" textAnchor="middle" fill="#4ade80" fontSize="9.5" opacity="0.85">
          No Direct Line-of-Sight
        </text>

        {/* Conflict Zone Marker at Bend Apex */}
        <ellipse
          cx="360"
          cy="75"
          rx="38"
          ry="18"
          fill={
            node_a.warning_state === "HIGH_PRIORITY_DUAL" ||
            node_b.warning_state === "HIGH_PRIORITY_DUAL"
              ? "rgba(249,115,22,0.28)"
              : "rgba(245,158,11,0.14)"
          }
          stroke="#f59e0b"
          strokeWidth="1.5"
          strokeDasharray="4 3"
        />
        <text x="360" y="45" textAnchor="middle" fill="#fcd34d" fontSize="10.5" fontWeight="700">
          CONFLICT ZONE
        </text>

        {/* Dynamic Trigger Distance Markers */}
        {trigXLeft !== null && (
          <g>
            <line
              x1={trigXLeft}
              y1="172"
              x2={trigXLeft}
              y2="235"
              stroke="#38bdf8"
              strokeWidth="1.5"
              strokeDasharray="3 3"
            />
            <text x={trigXLeft} y="250" textAnchor="middle" fill="#38bdf8" fontSize="9.5">
              Dyn Trig A ({node_b.dynamic_trigger_distance_m.toFixed(1)}m)
            </text>
          </g>
        )}
        {trigXRight !== null && (
          <g>
            <line
              x1={trigXRight}
              y1="172"
              x2={trigXRight}
              y2="235"
              stroke="#38bdf8"
              strokeWidth="1.5"
              strokeDasharray="3 3"
            />
            <text x={trigXRight} y="250" textAnchor="middle" fill="#38bdf8" fontSize="9.5">
              Dyn Trig B ({node_a.dynamic_trigger_distance_m.toFixed(1)}m)
            </text>
          </g>
        )}

        {/* ESP-NOW Wireless Link Line between Node A & Node B */}
        <path
          d="M 255 135 Q 360 15 465 135"
          fill="none"
          stroke={linkHealthy ? "#10b981" : "#ef4444"}
          strokeWidth="2"
          strokeDasharray={linkHealthy ? "6 4" : "3 6"}
        />
        <rect
          x="308"
          y="9"
          width="104"
          height="20"
          rx="10"
          fill="#0f172a"
          stroke={linkHealthy ? "#10b981" : "#ef4444"}
          strokeWidth="1.2"
        />
        <text
          x="360"
          y="22.5"
          textAnchor="middle"
          fill={linkHealthy ? "#34d399" : "#f87171"}
          fontSize="10"
          fontWeight="700"
        >
          {linkHealthy ? "ESP-NOW OK" : "ESP-NOW LOST"}
        </text>

        {/* Roadside Unit A & Warning Sign */}
        <g transform="translate(225, 118)">
          <rect
            x="0"
            y="0"
            width="92"
            height="42"
            rx="7"
            fill="#0f172a"
            stroke={colorA}
            strokeWidth="2.2"
          />
          <circle cx="14" cy="14" r="5.5" fill={colorA} />
          <text x="25" y="17.5" fill="#e2e8f0" fontSize="10" fontWeight="700">
            SIGN A
          </text>
          <text x="46" y="33" textAnchor="middle" fill={colorA} fontSize="9.5" fontWeight="700">
            {signBadgeLabel(node_a.warning_state, node_a.fast_approach)}
          </text>
        </g>

        {/* Roadside Unit B & Warning Sign */}
        <g transform="translate(403, 118)">
          <rect
            x="0"
            y="0"
            width="92"
            height="42"
            rx="7"
            fill="#0f172a"
            stroke={colorB}
            strokeWidth="2.2"
          />
          <circle cx="14" cy="14" r="5.5" fill={colorB} />
          <text x="25" y="17.5" fill="#e2e8f0" fontSize="10" fontWeight="700">
            SIGN B
          </text>
          <text x="46" y="33" textAnchor="middle" fill={colorB} fontSize="9.5" fontWeight="700">
            {signBadgeLabel(node_b.warning_state, node_b.fast_approach)}
          </text>
        </g>

        {/* Vehicle on Approach A */}
        {hasVehA && (
          <g transform={`translate(${mapDistToXLeft(node_a.distance_m)}, 205)`}>
            <rect
              x="-16"
              y="-10"
              width="32"
              height="20"
              rx="5"
              fill={node_a.vehicle_approaching ? "#38bdf8" : "#64748b"}
              stroke="#0f172a"
              strokeWidth="2"
            />
            <polygon
              points="16,-6 23,0 16,6"
              fill={node_a.vehicle_approaching ? "#38bdf8" : "#64748b"}
            />
            <text x="0" y="-17" textAnchor="middle" fill="#e0f2fe" fontSize="10.5" fontWeight="700">
              {node_a.speed_kmh.toFixed(1)} km/h
            </text>
            <text x="0" y="24" textAnchor="middle" fill="#94a3b8" fontSize="9.5">
              {node_a.distance_m.toFixed(1)}m
              {node_a.estimated_ttc_s >= 0 ? ` · ETA ${node_a.estimated_ttc_s.toFixed(1)}s` : ""}
            </text>
          </g>
        )}

        {/* Vehicle on Approach B */}
        {hasVehB && (
          <g transform={`translate(${mapDistToXRight(node_b.distance_m)}, 205)`}>
            <rect
              x="-16"
              y="-10"
              width="32"
              height="20"
              rx="5"
              fill={node_b.vehicle_approaching ? "#a855f7" : "#64748b"}
              stroke="#0f172a"
              strokeWidth="2"
            />
            <polygon
              points="-16,-6 -23,0 -16,6"
              fill={node_b.vehicle_approaching ? "#a855f7" : "#64748b"}
            />
            <text x="0" y="-17" textAnchor="middle" fill="#f3e8ff" fontSize="10.5" fontWeight="700">
              {node_b.speed_kmh.toFixed(1)} km/h
            </text>
            <text x="0" y="24" textAnchor="middle" fill="#94a3b8" fontSize="9.5">
              {node_b.distance_m.toFixed(1)}m
              {node_b.estimated_ttc_s >= 0 ? ` · ETA ${node_b.estimated_ttc_s.toFixed(1)}s` : ""}
            </text>
          </g>
        )}

        {/* Approach Labels */}
        <text x="45" y="170" fill="#94a3b8" fontSize="10.5" fontWeight="600">
          APPROACH A ({maxRange} m)
        </text>
        <text x="675" y="170" textAnchor="end" fill="#94a3b8" fontSize="10.5" fontWeight="600">
          APPROACH B ({maxRange} m)
        </text>
      </svg>

      <div className="alert-banner" data-state={snapshot.system_state}>
        {snapshot.active_alerts.map((alert, i) => (
          <div key={i} className="alert-line">
            {alert}
          </div>
        ))}
      </div>
    </div>
  );
};
