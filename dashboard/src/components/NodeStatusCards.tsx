import React from "react";
import { Activity, AlertTriangle, Radio, ShieldCheck, Timer } from "lucide-react";
import type { NodeTelemetry } from "../types";

interface NodeStatusCardsProps {
  nodeA: NodeTelemetry;
  nodeB: NodeTelemetry;
}

function warningClass(state: NodeTelemetry["warning_state"]): string {
  switch (state) {
    case "SYSTEM_FAULT":
      return "badge-critical";
    case "HIGH_PRIORITY_DUAL":
      return "badge-urgent";
    case "ONCOMING_WARNING":
      return "badge-warning";
    default:
      return "badge-safe";
  }
}

const SingleNodeCard: React.FC<{ node: NodeTelemetry; title: string; opposite: string }> = ({
  node,
  title,
  opposite,
}) => {
  return (
    <div className="panel node-card">
      <div className="panel-header">
        <div>
          <h3>{title}</h3>
          <span className="node-sub">{node.relay_pattern}</span>
        </div>
        <span className={`badge ${warningClass(node.warning_state)}`}>
          {node.warning_state}
        </span>
      </div>

      <div className="metrics-grid">
        <div className="metric-box">
          <div className="metric-label">Local Vehicle Distance</div>
          <div className="metric-value">
            {node.distance_m >= 0 ? `${node.distance_m.toFixed(2)} m` : "Clear"}
          </div>
          <div className="metric-hint">
            {node.vehicle_approaching ? "Approaching bend" : "No approaching target"}
          </div>
        </div>

        <div className="metric-box">
          <div className="metric-label">Local Estimated Speed</div>
          <div className="metric-value">
            {node.speed_mps > 0 ? `${node.speed_kmh.toFixed(1)} km/h` : "0.0 km/h"}
          </div>
          <div className="metric-hint">{node.speed_mps.toFixed(2)} m/s</div>
        </div>

        <div className="metric-box">
          <div className="metric-label">
            <Timer size={13} /> ETA to Curve (Local)
          </div>
          <div className="metric-value">
            {node.estimated_ttc_s >= 0 ? `${node.estimated_ttc_s.toFixed(2)} s` : "—"}
          </div>
          <div className="metric-hint">Dynamic trig: {node.dynamic_trigger_distance_m.toFixed(1)} m</div>
        </div>

        <div className="metric-box">
          <div className="metric-label">
            <AlertTriangle size={13} /> Lead Time ({opposite} Alert)
          </div>
          <div className="metric-value">
            {node.active_warning_lead_time_s !== null
              ? `${node.active_warning_lead_time_s.toFixed(2)} s`
              : `${node.required_lead_time_s.toFixed(2)} s req`}
          </div>
          <div className="metric-hint">
            {node.oncoming_ttc_s >= 0
              ? `Oncoming ETA ${node.oncoming_ttc_s.toFixed(1)} s (${(node.oncoming_speed_mps * 3.6).toFixed(1)} km/h)`
              : `Target lead ${node.required_lead_time_s.toFixed(2)} s`}
          </div>
        </div>
      </div>

      <div className="health-strip">
        <div className={`health-pill ${node.sensor_healthy ? "ok" : "bad"}`}>
          {node.sensor_healthy ? <ShieldCheck size={14} /> : <AlertTriangle size={14} />}
          <span>TF-Luna: {node.sensor_healthy ? "Healthy" : "FAULT"}</span>
        </div>
        <div className={`health-pill ${node.link_healthy ? "ok" : "bad"}`}>
          <Radio size={14} />
          <span>ESP-NOW: {node.link_healthy ? "Linked" : "Timeout"}</span>
        </div>
        <div className="health-pill neutral">
          <Activity size={14} />
          <span>
            Rejected: {node.rejected_readings}/{node.total_readings} ({node.quality_flag_names.join(", ")})
          </span>
        </div>
      </div>
    </div>
  );
};

export const NodeStatusCards: React.FC<NodeStatusCardsProps> = ({ nodeA, nodeB }) => {
  return (
    <div className="two-col">
      <SingleNodeCard node={nodeA} title="Node A · Roadside Unit A" opposite="from B" />
      <SingleNodeCard node={nodeB} title="Node B · Roadside Unit B" opposite="from A" />
    </div>
  );
};
