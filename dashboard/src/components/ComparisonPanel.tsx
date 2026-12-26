import React from "react";
import { RefreshCw } from "lucide-react";
import type { ComparisonReport } from "../types";

interface ComparisonPanelProps {
  report: ComparisonReport | null;
  loading: boolean;
  onRerun: () => void;
  onSelectScenario: (scenarioId: string) => void;
}

export const ComparisonPanel: React.FC<ComparisonPanelProps> = ({
  report,
  loading,
  onRerun,
  onSelectScenario,
}) => {
  if (!report) {
    return (
      <div className="panel">
        <div className="panel-header">
          <h2>Baseline vs BlindTurn Evaluation</h2>
        </div>
        <p className="muted">Loading strategy comparison...</p>
      </div>
    );
  }

  const { baseline, blindturn, scenarios } = report;

  const chartItems = [
    {
      label: "Timely Rate (%)",
      baseVal: baseline.adequate_warning_rate_pct,
      btVal: blindturn.adequate_warning_rate_pct,
      max: 100,
      unit: "%",
    },
    {
      label: "Mean Lead Time (s)",
      baseVal: baseline.mean_lead_time_s ?? 0,
      btVal: blindturn.mean_lead_time_s ?? 0,
      max: Math.max(6, baseline.mean_lead_time_s ?? 0, blindturn.mean_lead_time_s ?? 0),
      unit: "s",
    },
    {
      label: "Missed Detections",
      baseVal: baseline.missed_detections,
      btVal: blindturn.missed_detections,
      max: Math.max(10, baseline.missed_detections),
      unit: "",
    },
    {
      label: "Unnecessary Alert (s)",
      baseVal: baseline.unnecessary_alert_seconds,
      btVal: blindturn.unnecessary_alert_seconds,
      max: Math.max(20, baseline.unnecessary_alert_seconds),
      unit: "s",
    },
    {
      label: "Silent Fault (s)",
      baseVal: baseline.silent_fault_seconds,
      btVal: blindturn.silent_fault_seconds,
      max: Math.max(20, baseline.silent_fault_seconds),
      unit: "s",
    },
  ];

  return (
    <div className="panel">
      <div className="panel-header">
        <div>
          <h2>Baseline (Fixed 3 s) vs BlindTurn (Speed-Aware)</h2>
          <p className="panel-subtitle">
            Evaluated on {blindturn.scenarios_evaluated} recorded scenarios ({blindturn.approaching_vehicles_total} approaching vehicles) · Profile: {report.profile_name}
          </p>
        </div>
        <button className="btn btn-primary" onClick={onRerun} disabled={loading}>
          <RefreshCw size={14} className={loading ? "spin" : ""} />
          <span>{loading ? "Running..." : "Run Comparison & Log"}</span>
        </button>
      </div>

      <div className="kpi-row">
        <div className="kpi-card">
          <div className="kpi-label">Timely Warning Rate</div>
          <div className="kpi-compare">
            <span className="kpi-bt">{blindturn.adequate_warning_rate_pct}%</span>
            <span className="kpi-vs">vs {baseline.adequate_warning_rate_pct}% baseline</span>
          </div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Mean Warning Lead Time</div>
          <div className="kpi-compare">
            <span className="kpi-bt">
              {blindturn.mean_lead_time_s !== null ? `${blindturn.mean_lead_time_s.toFixed(2)} s` : "—"}
            </span>
            <span className="kpi-vs">
              vs {baseline.mean_lead_time_s !== null ? `${baseline.mean_lead_time_s.toFixed(2)} s` : "—"}
            </span>
          </div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Missed Detections</div>
          <div className="kpi-compare">
            <span className="kpi-bt">{blindturn.missed_detections}</span>
            <span className="kpi-vs">vs {baseline.missed_detections} baseline</span>
          </div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">False Alerts / Unnecessary Time</div>
          <div className="kpi-compare">
            <span className="kpi-bt">
              {blindturn.false_alerts} ({blindturn.unnecessary_alert_seconds}s)
            </span>
            <span className="kpi-vs">
              vs {baseline.false_alerts} ({baseline.unnecessary_alert_seconds}s)
            </span>
          </div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Silent Fault Exposure</div>
          <div className="kpi-compare">
            <span className="kpi-bt">{blindturn.silent_fault_seconds} s</span>
            <span className="kpi-vs">vs {baseline.silent_fault_seconds} s baseline</span>
          </div>
        </div>
      </div>

      {/* Grouped Bar Chart SVG */}
      <div className="chart-wrap">
        <div className="chart-legend">
          <span className="legend-item">
            <i className="swatch swatch-base" /> Baseline (Fixed Threshold & 3 s)
          </span>
          <span className="legend-item">
            <i className="swatch swatch-bt" /> BlindTurn (Speed-Aware Engine)
          </span>
        </div>
        <svg viewBox="0 0 760 175" className="bar-chart-svg">
          {chartItems.map((item, idx) => {
            const xBase = 24 + idx * 148;
            const barMaxH = 105;
            const hBase = Math.max(3, (item.baseVal / item.max) * barMaxH);
            const hBt = Math.max(3, (item.btVal / item.max) * barMaxH);
            return (
              <g key={item.label} transform={`translate(${xBase}, 15)`}>
                <rect x="14" y={barMaxH - hBase} width="32" height={hBase} rx="4" fill="#64748b" />
                <text x="30" y={barMaxH - hBase - 5} textAnchor="middle" fill="#cbd5e1" fontSize="10.5">
                  {item.baseVal}
                  {item.unit}
                </text>
                <rect x="54" y={barMaxH - hBt} width="32" height={hBt} rx="4" fill="#38bdf8" />
                <text x="70" y={barMaxH - hBt - 5} textAnchor="middle" fill="#7dd3fc" fontSize="10.5" fontWeight="700">
                  {item.btVal}
                  {item.unit}
                </text>
                <text x="50" y={barMaxH + 20} textAnchor="middle" fill="#94a3b8" fontSize="10.5">
                  {item.label}
                </text>
              </g>
            );
          })}
        </svg>
      </div>

      {/* Per-scenario table */}
      <div className="table-scroll">
        <table className="data-table">
          <thead>
            <tr>
              <th>Scenario</th>
              <th>Req Lead</th>
              <th>Baseline Lead</th>
              <th>BlindTurn Lead</th>
              <th>Missed (Base / BT)</th>
              <th>False Alerts (Base / BT)</th>
              <th>Silent Fault (Base / BT)</th>
              <th>Replay</th>
            </tr>
          </thead>
          <tbody>
            {scenarios.map((row) => {
              const fmtLeads = (arr: Array<number | null>) =>
                arr.length === 0 ? "N/A" : arr.map((x) => (x === null ? "NONE" : `${x.toFixed(2)}s`)).join(", ");
              return (
                <tr key={row.scenario_id} className={row.blindturn_missed > 0 ? "row-warning" : ""}>
                  <td>
                    <div className="cell-title">{row.title}</div>
                    <div className="cell-note">{row.notes}</div>
                  </td>
                  <td className="mono">{row.expected_lead_min_s.toFixed(1)}s</td>
                  <td className="mono">{fmtLeads(row.baseline_lead_times_s)}</td>
                  <td className="mono bt-accent">{fmtLeads(row.blindturn_lead_times_s)}</td>
                  <td className="mono">
                    {row.baseline_missed} / {row.blindturn_missed}
                  </td>
                  <td className="mono">
                    {row.baseline_false_alerts} / {row.blindturn_false_alerts}
                  </td>
                  <td className="mono">
                    {row.baseline_silent_fault_s}s / {row.blindturn_silent_fault_s}s
                  </td>
                  <td>
                    <button
                      className="btn btn-sm"
                      onClick={() => onSelectScenario(row.scenario_id)}
                    >
                      Load
                    </button>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
};
