from __future__ import annotations

import asyncio
import contextlib
from typing import Dict, List, Optional, Set
from fastapi import WebSocket

from backend.config import get_profile
from backend.event_logger import EventLogger
from backend.models import IntersectionSnapshot, TelemetryPairInput
from backend.warning_engine import QualityFlag, SpeedAwareWarningEngine
from simulation.vehicle_generator import RecordedScenario, get_scenario_by_id


class LiveStateController:
    """Manages live replay/simulation playback, fault injection, event logging, and WebSocket broadcast."""

    def __init__(self, logger: EventLogger) -> None:
        self.logger = logger
        self.profile_name = "rural_road"
        self.scenario_id = "fast_motorcycle"
        self.playback_speed = 1.0
        self.playing = True
        self.injected_fault = "none"  # none | sensor_a | sensor_b | link_loss
        self.source_mode = "replay"

        self.engine = SpeedAwareWarningEngine(self.profile_name)
        self.scenario: RecordedScenario = get_scenario_by_id(self.scenario_id, self.profile_name)
        self.step_idx = 0
        self.latest_snapshot: IntersectionSnapshot = self._step_current_frame(log_events=False)

        self._prev_warn_state: Dict[str, str] = {
            "node_a": self.latest_snapshot.node_a.warning_state,
            "node_b": self.latest_snapshot.node_b.warning_state,
        }
        self._prev_approaching: Dict[str, bool] = {
            "node_a": self.latest_snapshot.node_a.vehicle_approaching,
            "node_b": self.latest_snapshot.node_b.vehicle_approaching,
        }
        self._prev_rejected: Dict[str, int] = {
            "node_a": self.latest_snapshot.node_a.rejected_readings,
            "node_b": self.latest_snapshot.node_b.rejected_readings,
        }

        self._clients: Set[WebSocket] = set()
        self._task: Optional[asyncio.Task[None]] = None

    def start_loop(self) -> None:
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._run_loop())

    async def stop_loop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    def register_ws(self, ws: WebSocket) -> None:
        self._clients.add(ws)

    def unregister_ws(self, ws: WebSocket) -> None:
        self._clients.discard(ws)

    async def _broadcast(self, snapshot: IntersectionSnapshot) -> None:
        if not self._clients:
            return
        payload = snapshot.model_dump()
        dead: List[WebSocket] = []
        for ws in list(self._clients):
            try:
                await ws.send_json(payload)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self._clients.discard(ws)

    def configure(
        self,
        scenario_id: Optional[str] = None,
        profile_name: Optional[str] = None,
        playback_speed: Optional[float] = None,
    ) -> IntersectionSnapshot:
        if profile_name is not None:
            get_profile(profile_name)
            self.profile_name = profile_name
        if scenario_id is not None:
            self.scenario_id = scenario_id
        if playback_speed is not None:
            self.playback_speed = playback_speed

        self.source_mode = "replay"
        self.engine.set_profile(self.profile_name)
        self.scenario = get_scenario_by_id(self.scenario_id, self.profile_name)
        self.step_idx = 0
        self.injected_fault = "none"
        self._reset_edge_memory()
        self.latest_snapshot = self._step_current_frame(log_events=True)
        return self.latest_snapshot

    def reset_replay(self) -> IntersectionSnapshot:
        self.source_mode = "replay"
        self.engine.reset()
        self.step_idx = 0
        self._reset_edge_memory()
        self.latest_snapshot = self._step_current_frame(log_events=False)
        return self.latest_snapshot

    def set_fault(self, fault_type: str) -> IntersectionSnapshot:
        self.injected_fault = fault_type
        self.logger.log(
            timestamp_ms=self.latest_snapshot.timestamp_ms,
            node_id="system",
            event_type="FAULT_INJECTED" if fault_type != "none" else "FAULT_CLEARED",
            severity="warning" if fault_type != "none" else "info",
            scenario_id=self.scenario_id,
            message=f"Manual fault injection changed to: {fault_type}",
            details={"fault_type": fault_type},
        )
        return self.latest_snapshot

    def ingest_telemetry(self, payload: TelemetryPairInput) -> IntersectionSnapshot:
        self.source_mode = "api_push"
        r_a = (
            (payload.node_a.i2c_ok, payload.node_a.distance_cm, payload.node_a.flux)
            if payload.node_a is not None
            else None
        )
        r_b = (
            (payload.node_b.i2c_ok, payload.node_b.distance_cm, payload.node_b.flux)
            if payload.node_b is not None
            else None
        )
        snap = self.engine.step_raw(
            now_ms=payload.timestamp_ms,
            reading_a=r_a,
            reading_b=r_b,
            link_up=payload.link_up,
            source_mode="api_push",
        )
        self.latest_snapshot = snap
        self._record_snapshot_events(snap)
        return snap

    def _reset_edge_memory(self) -> None:
        self._prev_warn_state = {"node_a": "NORMAL_CAUTION", "node_b": "NORMAL_CAUTION"}
        self._prev_approaching = {"node_a": False, "node_b": False}
        self._prev_rejected = {"node_a": 0, "node_b": 0}

    def _step_current_frame(self, log_events: bool = True) -> IntersectionSnapshot:
        frame = self.scenario.frames[self.step_idx]
        r_a = frame.reading_a
        r_b = frame.reading_b
        link_up = frame.link_up

        if self.injected_fault == "sensor_a":
            r_a = (False, 0, 0)
        elif self.injected_fault == "sensor_b":
            r_b = (False, 0, 0)
        elif self.injected_fault == "link_loss":
            link_up = False

        snap = self.engine.step_raw(
            now_ms=frame.timestamp_ms,
            reading_a=r_a,
            reading_b=r_b,
            link_up=link_up,
            source_mode=self.source_mode,
            scenario_id=self.scenario.scenario_id,
            scenario_title=self.scenario.title,
            step_index=self.step_idx,
            total_steps=len(self.scenario.frames),
        )
        if log_events:
            self._record_snapshot_events(snap)
        return snap

    def _record_snapshot_events(self, snap: IntersectionSnapshot) -> None:
        for node in (snap.node_a, snap.node_b):
            nid = node.node_id
            prev_ws = self._prev_warn_state[nid]
            if node.warning_state != prev_ws:
                sev = "critical" if node.warning_state in ("HIGH_PRIORITY_DUAL", "SYSTEM_FAULT") else (
                    "warning" if node.warning_state == "ONCOMING_WARNING" else "info"
                )
                ev_type = "SYSTEM_FAULT" if node.warning_state == "SYSTEM_FAULT" else (
                    "WARNING_CLEARED" if node.warning_state == "NORMAL_CAUTION" else "WARNING_TRIGGERED"
                )
                self.logger.log(
                    timestamp_ms=snap.timestamp_ms,
                    node_id=nid,
                    event_type=ev_type,
                    severity=sev,
                    scenario_id=snap.scenario_id,
                    message=f"{nid} transitioned {prev_ws} -> {node.warning_state}",
                    details={
                        "from_state": prev_ws,
                        "to_state": node.warning_state,
                        "oncoming_speed_mps": node.oncoming_speed_mps,
                        "oncoming_ttc_s": node.oncoming_ttc_s,
                        "required_lead_time_s": node.required_lead_time_s,
                        "fault_reasons": node.fault_reasons,
                    },
                )
                self._prev_warn_state[nid] = node.warning_state

            prev_app = self._prev_approaching[nid]
            if node.vehicle_approaching and not prev_app:
                self.logger.log(
                    timestamp_ms=snap.timestamp_ms,
                    node_id=nid,
                    event_type="VEHICLE_DETECTED",
                    severity="info",
                    scenario_id=snap.scenario_id,
                    message=f"Approaching vehicle detected on {nid} at {node.speed_kmh:.1f} km/h ({node.distance_m:.2f} m)",
                    details={"distance_m": node.distance_m, "speed_mps": node.speed_mps, "ttc_s": node.estimated_ttc_s},
                )
            self._prev_approaching[nid] = node.vehicle_approaching

            if node.rejected_readings > self._prev_rejected[nid]:
                if node.quality_flags & int(QualityFlag.IMPLAUSIBLE_JUMP | QualityFlag.LOW_FLUX | QualityFlag.SATURATED_FLUX):
                    self.logger.log(
                        timestamp_ms=snap.timestamp_ms,
                        node_id=nid,
                        event_type="UNRELIABLE_READING",
                        severity="warning",
                        scenario_id=snap.scenario_id,
                        message=f"Rejected unreliable LiDAR sample on {nid}: {', '.join(node.quality_flag_names)}",
                        details={"flags": node.quality_flag_names, "rejected_count": node.rejected_readings},
                    )
                self._prev_rejected[nid] = node.rejected_readings

    async def _run_loop(self) -> None:
        while True:
            sleep_s = max(0.02, (self.scenario.dt_ms / 1000.0) / self.playback_speed)
            if self.playing and self.source_mode == "replay":
                self.step_idx += 1
                if self.step_idx >= len(self.scenario.frames):
                    self.step_idx = 0
                    self.engine.reset()
                    self._reset_edge_memory()
                self.latest_snapshot = self._step_current_frame(log_events=True)
                await self._broadcast(self.latest_snapshot)
            await asyncio.sleep(sleep_s)
