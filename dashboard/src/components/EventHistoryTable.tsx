import React from "react";
import { Trash2 } from "lucide-react";
import type { EventRecord } from "../types";

interface EventHistoryTableProps {
  events: EventRecord[];
  filterType: string;
  onFilterChange: (eventType: string) => void;
  onClear: () => void;
}

const EVENT_TYPES = [
  "ALL",
  "WARNING_TRIGGERED",
  "VEHICLE_DETECTED",
  "UNRELIABLE_READING",
  "SYSTEM_FAULT",
  "MISSED_DETECTION",
  "WARNING_CLEARED",
];

export const EventHistoryTable: React.FC<EventHistoryTableProps> = ({
  events,
  filterType,
  onFilterChange,
  onClear,
}) => {
  return (
    <div className="panel">
      <div className="panel-header">
        <div>
          <h2>Event History, Faults & Missed Detections</h2>
          <p className="panel-subtitle">
            SQLite-persisted log of state transitions, rejected LiDAR frames, faults, and evaluation misses.
          </p>
        </div>
        <div className="toolbar-group">
          <select
            className="select"
            value={filterType}
            onChange={(e) => onFilterChange(e.target.value)}
          >
            {EVENT_TYPES.map((t) => (
              <option key={t} value={t}>
                {t}
              </option>
            ))}
          </select>
          <button className="btn" onClick={onClear}>
            <Trash2 size={14} />
            <span>Clear</span>
          </button>
        </div>
      </div>

      <div className="table-scroll events-scroll">
        <table className="data-table">
          <thead>
            <tr>
              <th>Time (ms)</th>
              <th>Node</th>
              <th>Event</th>
              <th>Strategy</th>
              <th>Scenario</th>
              <th>Message</th>
            </tr>
          </thead>
          <tbody>
            {events.length === 0 ? (
              <tr>
                <td colSpan={6} className="empty-cell">
                  No logged events matching filter.
                </td>
              </tr>
            ) : (
              events.map((ev) => (
                <tr key={ev.id}>
                  <td className="mono">{ev.timestamp_ms}</td>
                  <td className="mono">{ev.node_id}</td>
                  <td>
                    <span className={`sev-pill sev-${ev.severity}`}>{ev.event_type}</span>
                  </td>
                  <td className="mono">{ev.strategy}</td>
                  <td className="mono">{ev.scenario_id ?? "live"}</td>
                  <td>{ev.message}</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
};
