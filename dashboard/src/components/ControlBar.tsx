import React from "react";
import { Pause, Play, RotateCcw, WifiOff } from "lucide-react";
import type { ReplayStatus, RoadProfile, ScenarioSummary } from "../types";

interface ControlBarProps {
  profiles: RoadProfile[];
  scenarios: ScenarioSummary[];
  status: ReplayStatus;
  wsConnected: boolean;
  onProfileChange: (profile: string) => void;
  onScenarioChange: (scenarioId: string) => void;
  onTogglePlay: () => void;
  onReset: () => void;
  onSpeedChange: (speed: number) => void;
  onInjectFault: (fault: "none" | "sensor_a" | "sensor_b" | "link_loss") => void;
}

export const ControlBar: React.FC<ControlBarProps> = ({
  profiles,
  scenarios,
  status,
  wsConnected,
  onProfileChange,
  onScenarioChange,
  onTogglePlay,
  onReset,
  onSpeedChange,
  onInjectFault,
}) => {
  return (
    <div className="panel control-bar">
      <div className="control-group">
        <label className="ctrl-label">
          Road Scale Profile
          <select
            className="select"
            value={status.profile_name}
            onChange={(e) => onProfileChange(e.target.value)}
          >
            {profiles.map((p) => (
              <option key={p.name} value={p.name}>
                {p.label}
              </option>
            ))}
          </select>
        </label>

        <label className="ctrl-label">
          Recorded Scenario
          <select
            className="select"
            value={status.scenario_id}
            onChange={(e) => onScenarioChange(e.target.value)}
          >
            {scenarios.map((s) => (
              <option key={s.scenario_id} value={s.scenario_id}>
                {s.title}
              </option>
            ))}
          </select>
        </label>

        <label className="ctrl-label">
          Speed
          <select
            className="select select-narrow"
            value={status.playback_speed}
            onChange={(e) => onSpeedChange(Number(e.target.value))}
          >
            <option value={0.5}>0.5x</option>
            <option value={1}>1x</option>
            <option value={2}>2x</option>
            <option value={4}>4x</option>
          </select>
        </label>
      </div>

      <div className="control-group">
        <button className="btn btn-primary" onClick={onTogglePlay}>
          {status.playing ? <Pause size={14} /> : <Play size={14} />}
          <span>{status.playing ? "Pause" : "Play"}</span>
        </button>
        <button className="btn" onClick={onReset}>
          <RotateCcw size={14} />
          <span>Restart</span>
        </button>

        <div className="fault-buttons" title="Test fail-safe behavior">
          <WifiOff size={14} className="muted-icon" />
          {(["none", "sensor_a", "sensor_b", "link_loss"] as const).map((ft) => (
            <button
              key={ft}
              className={`btn btn-sm ${status.injected_fault === ft ? "btn-fault-active" : ""}`}
              onClick={() => onInjectFault(ft)}
            >
              {ft === "none"
                ? "Healthy"
                : ft === "sensor_a"
                ? "Fail LiDAR A"
                : ft === "sensor_b"
                ? "Fail LiDAR B"
                : "Drop ESP-NOW"}
            </button>
          ))}
        </div>

        <span className={`ws-pill ${wsConnected ? "ok" : "warn"}`}>
          {wsConnected ? "WS Live" : "Polling"}
        </span>
      </div>
    </div>
  );
};
