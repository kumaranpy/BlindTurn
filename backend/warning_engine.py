from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from enum import IntFlag
from typing import Deque, Dict, List, Optional, Tuple

from backend.config import RoadProfile, get_profile
from backend.models import IntersectionSnapshot, NodeTelemetry, WarningStateStr


class QualityFlag(IntFlag):
    OK = 0
    I2C_FAIL = 1 << 0
    OUT_OF_RANGE = 1 << 1
    LOW_FLUX = 1 << 2
    SATURATED_FLUX = 1 << 3
    IMPLAUSIBLE_JUMP = 1 << 4
    STALE_DATA = 1 << 5
    LINK_TIMEOUT = 1 << 6
    PEER_SENSOR_FAULT = 1 << 7


def decode_quality_flags(flags: int) -> List[str]:
    if flags == 0:
        return ["OK"]
    names: List[str] = []
    for member in QualityFlag:
        if member != QualityFlag.OK and (flags & member):
            names.append(member.name or str(member.value))
    return names or ["OK"]


@dataclass
class TrackerState:
    distance_m: float = -1.0
    speed_mps: float = 0.0
    estimated_ttc_s: float = -1.0
    vehicle_approaching: bool = False
    sensor_healthy: bool = True
    quality_flags: int = int(QualityFlag.OK)
    last_valid_ms: int = 0
    rejected_readings: int = 0
    total_readings: int = 0


@dataclass
class PeerView:
    seen: bool = False
    last_rx_ms: int = 0
    distance_m: float = -1.0
    speed_mps: float = 0.0
    estimated_ttc_s: float = -1.0
    vehicle_approaching: bool = False
    sensor_healthy: bool = True
    quality_flags: int = int(QualityFlag.OK)


class ApproachTracker:
    """Sliding-window OLS approach velocity & quality validator matching firmware/common/blindturn_core.hpp."""

    def __init__(self, profile: RoadProfile, window_size: int = 6) -> None:
        self.profile = profile
        self.window_size = window_size
        self.min_valid_samples = 3
        self.min_approach_confirm_count = 2
        self.max_consecutive_bad_reads = 6
        self.min_distance_m = 0.05

        self._window: Deque[Tuple[int, float]] = deque(maxlen=window_size)
        self._consecutive_bad = 0
        self._confirm_count = 0
        self._pending_jump: Optional[Tuple[int, float]] = None
        self.state = TrackerState()

    def reset(self) -> None:
        self._window.clear()
        self._consecutive_bad = 0
        self._confirm_count = 0
        self._pending_jump = None
        self.state = TrackerState()

    def update(self, now_ms: int, i2c_ok: bool, distance_cm: int, flux: int) -> TrackerState:
        self.state.total_readings += 1
        flags = int(QualityFlag.OK)

        if not i2c_ok:
            flags |= int(QualityFlag.I2C_FAIL)
        if i2c_ok and flux > self.profile.max_flux:
            flags |= int(QualityFlag.SATURATED_FLUX)

        dist_m = distance_cm / 100.0
        out_of_range = (
            (distance_cm <= 0)
            or (dist_m < self.min_distance_m)
            or (dist_m > self.profile.sensor_range_m)
        )

        if i2c_ok and 0 <= flux < self.profile.min_flux:
            flags |= int(QualityFlag.LOW_FLUX)
        if i2c_ok and out_of_range:
            flags |= int(QualityFlag.OUT_OF_RANGE)

        if (not i2c_ok) or (flags & int(QualityFlag.SATURATED_FLUX)):
            self._consecutive_bad += 1
            self.state.rejected_readings += 1
            self.state.quality_flags = flags
            if self._consecutive_bad >= self.max_consecutive_bad_reads:
                self.state.sensor_healthy = False
                self.state.vehicle_approaching = False
                self.state.speed_mps = 0.0
                self.state.estimated_ttc_s = -1.0
            return self.state

        if out_of_range or (flags & int(QualityFlag.LOW_FLUX)):
            self._consecutive_bad = 0
            self.state.sensor_healthy = True
            self.state.quality_flags = flags
            if flags & int(QualityFlag.LOW_FLUX):
                self.state.rejected_readings += 1
            self._clear_track()
            self.state.distance_m = -1.0 if out_of_range else dist_m
            return self.state

        self._consecutive_bad = 0
        self.state.sensor_healthy = True

        if self._window:
            last_t, last_d = self._window[-1]
            dt_s = max((now_ms - last_t) / 1000.0, 0.05)
            max_step_m = max(0.15, self.profile.max_plausible_speed_mps * dt_s * 1.5)
            if abs(dist_m - last_d) > max_step_m:
                if self._pending_jump is not None:
                    p_t, p_d = self._pending_jump
                    p_dt = max((now_ms - p_t) / 1000.0, 0.05)
                    p_max_step = max(0.15, self.profile.max_plausible_speed_mps * p_dt * 1.5)
                    if abs(dist_m - p_d) <= p_max_step:
                        self._window.clear()
                        self._confirm_count = 0
                        self._window.append((p_t, p_d))
                        self._pending_jump = None
                    else:
                        self._pending_jump = (now_ms, dist_m)
                        self.state.rejected_readings += 1
                        self.state.quality_flags = flags | int(QualityFlag.IMPLAUSIBLE_JUMP)
                        return self.state
                else:
                    self._pending_jump = (now_ms, dist_m)
                    self.state.rejected_readings += 1
                    self.state.quality_flags = flags | int(QualityFlag.IMPLAUSIBLE_JUMP)
                    return self.state
            else:
                self._pending_jump = None

        self._window.append((now_ms, dist_m))
        self.state.distance_m = dist_m
        self.state.last_valid_ms = now_ms
        self.state.quality_flags = flags
        self._compute_metrics()
        return self.state

    def _clear_track(self) -> None:
        self._window.clear()
        self._confirm_count = 0
        self._pending_jump = None
        self.state.speed_mps = 0.0
        self.state.estimated_ttc_s = -1.0
        self.state.vehicle_approaching = False

    def _compute_metrics(self) -> None:
        if len(self._window) < self.min_valid_samples:
            self.state.speed_mps = 0.0
            self.state.estimated_ttc_s = -1.0
            self.state.vehicle_approaching = False
            return

        t0 = self._window[0][0]
        times = [(t - t0) / 1000.0 for t, _ in self._window]
        dists = [d for _, d in self._window]
        n = float(len(times))
        mean_t = sum(times) / n
        mean_d = sum(dists) / n

        num = sum((t - mean_t) * (d - mean_d) for t, d in zip(times, dists))
        den = sum((t - mean_t) ** 2 for t in times)

        if den <= 1e-6:
            self.state.speed_mps = 0.0
            self.state.estimated_ttc_s = -1.0
            self.state.vehicle_approaching = False
            return

        closing_speed = -(num / den)
        if self.profile.min_approach_speed_mps <= closing_speed <= self.profile.max_plausible_speed_mps:
            self._confirm_count += 1
            self.state.speed_mps = closing_speed
            if self._confirm_count >= self.min_approach_confirm_count:
                self.state.vehicle_approaching = True
                dist_to_curve = max(0.0, self.state.distance_m + self.profile.sensor_offset_to_curve_m)
                self.state.estimated_ttc_s = dist_to_curve / max(closing_speed, 0.05)
            else:
                self.state.vehicle_approaching = False
                self.state.estimated_ttc_s = -1.0
        else:
            self._confirm_count = 0
            self.state.vehicle_approaching = False
            self.state.speed_mps = (
                closing_speed
                if 0.0 < closing_speed <= self.profile.max_plausible_speed_mps
                else 0.0
            )
            self.state.estimated_ttc_s = -1.0


@dataclass
class _NodeLatchState:
    latched_until_ms: int = 0
    warning_started_ms: Optional[int] = None
    last_oncoming_speed_mps: float = 0.0
    last_oncoming_ttc_s: float = -1.0


class SpeedAwareWarningEngine:
    """BlindTurn speed-aware roadside warning engine evaluating both approaches."""

    def __init__(self, profile: RoadProfile | str = "rural_road") -> None:
        self.profile: RoadProfile = get_profile(profile) if isinstance(profile, str) else profile
        self.trackers: Dict[str, ApproachTracker] = {
            "node_a": ApproachTracker(self.profile),
            "node_b": ApproachTracker(self.profile),
        }
        self._peers: Dict[str, PeerView] = {
            "node_a": PeerView(),
            "node_b": PeerView(),
        }
        self._latches: Dict[str, _NodeLatchState] = {
            "node_a": _NodeLatchState(),
            "node_b": _NodeLatchState(),
        }

    def set_profile(self, profile: RoadProfile | str) -> None:
        self.profile = get_profile(profile) if isinstance(profile, str) else profile
        self.trackers = {
            "node_a": ApproachTracker(self.profile),
            "node_b": ApproachTracker(self.profile),
        }
        self.reset()

    def reset(self) -> None:
        for t in self.trackers.values():
            t.reset()
        self._peers = {"node_a": PeerView(), "node_b": PeerView()}
        self._latches = {"node_a": _NodeLatchState(), "node_b": _NodeLatchState()}

    def step_raw(
        self,
        now_ms: int,
        reading_a: Optional[Tuple[bool, int, int]] = None,
        reading_b: Optional[Tuple[bool, int, int]] = None,
        link_up: bool = True,
        source_mode: str = "replay",
        scenario_id: Optional[str] = None,
        scenario_title: Optional[str] = None,
        step_index: int = 0,
        total_steps: int = 0,
    ) -> IntersectionSnapshot:
        if reading_a is not None:
            self.trackers["node_a"].update(now_ms, *reading_a)
        if reading_b is not None:
            self.trackers["node_b"].update(now_ms, *reading_b)

        state_a = self.trackers["node_a"].state
        state_b = self.trackers["node_b"].state

        if link_up:
            self._peers["node_a"] = PeerView(
                seen=True,
                last_rx_ms=now_ms,
                distance_m=state_b.distance_m,
                speed_mps=state_b.speed_mps,
                estimated_ttc_s=state_b.estimated_ttc_s,
                vehicle_approaching=state_b.vehicle_approaching,
                sensor_healthy=state_b.sensor_healthy,
                quality_flags=state_b.quality_flags,
            )
            self._peers["node_b"] = PeerView(
                seen=True,
                last_rx_ms=now_ms,
                distance_m=state_a.distance_m,
                speed_mps=state_a.speed_mps,
                estimated_ttc_s=state_a.estimated_ttc_s,
                vehicle_approaching=state_a.vehicle_approaching,
                sensor_healthy=state_a.sensor_healthy,
                quality_flags=state_a.quality_flags,
            )

        dec_a = self._evaluate_side("node_a", now_ms, state_a, self._peers["node_a"])
        dec_b = self._evaluate_side("node_b", now_ms, state_b, self._peers["node_b"])

        # Overall intersection status prioritizes SYSTEM_FAULT > HIGH_PRIORITY_DUAL > ONCOMING_WARNING > NORMAL_CAUTION
        priority = {
            "NORMAL_CAUTION": 0,
            "ONCOMING_WARNING": 1,
            "HIGH_PRIORITY_DUAL": 2,
            "SYSTEM_FAULT": 3,
        }
        system_state: WarningStateStr = (
            dec_a.warning_state
            if priority[dec_a.warning_state] >= priority[dec_b.warning_state]
            else dec_b.warning_state
        )

        alerts: List[str] = []
        if dec_a.warning_state == "SYSTEM_FAULT" or dec_b.warning_state == "SYSTEM_FAULT":
            reasons = sorted(set(dec_a.fault_reasons + dec_b.fault_reasons))
            alerts.append(f"SYSTEM FAULT ({', '.join(reasons)}) - FAIL-SAFE CAUTION ACTIVE")
        if dec_a.warning_state == "HIGH_PRIORITY_DUAL" or dec_b.warning_state == "HIGH_PRIORITY_DUAL":
            alerts.append("HIGH PRIORITY: DUAL OPPOSITE APPROACHES DETECTED")
        else:
            if dec_b.warning_state == "ONCOMING_WARNING":
                alerts.append(
                    f"Side B Sign Warning: Traffic approaching from A at {dec_b.oncoming_speed_mps * 3.6:.1f} km/h "
                    f"(ETA {dec_b.oncoming_ttc_s:.1f} s)"
                )
            if dec_a.warning_state == "ONCOMING_WARNING":
                alerts.append(
                    f"Side A Sign Warning: Traffic approaching from B at {dec_a.oncoming_speed_mps * 3.6:.1f} km/h "
                    f"(ETA {dec_a.oncoming_ttc_s:.1f} s)"
                )
        if not alerts:
            alerts.append("No oncoming vehicles detected - Normal curve caution")

        return IntersectionSnapshot(
            timestamp_ms=now_ms,
            profile_name=self.profile.name,
            system_state=system_state,
            node_a=dec_a,
            node_b=dec_b,
            active_alerts=alerts,
            source_mode=source_mode,
            scenario_id=scenario_id,
            scenario_title=scenario_title,
            step_index=step_index,
            total_steps=total_steps,
        )

    def _evaluate_side(
        self,
        node_id: str,
        now_ms: int,
        local: TrackerState,
        peer: PeerView,
    ) -> NodeTelemetry:
        latch = self._latches[node_id]
        link_healthy = peer.seen and ((now_ms - peer.last_rx_ms) <= self.profile.link_timeout_ms)

        fault_flags = int(QualityFlag.OK)
        fault_reasons: List[str] = []
        if not local.sensor_healthy:
            fault_flags |= local.quality_flags if local.quality_flags != 0 else int(QualityFlag.I2C_FAIL)
            fault_reasons.append(f"{node_id}_sensor_fault")
        if not link_healthy:
            fault_flags |= int(QualityFlag.LINK_TIMEOUT)
            fault_reasons.append("esp_now_link_timeout")
        if peer.seen and not peer.sensor_healthy:
            fault_flags |= int(QualityFlag.PEER_SENSOR_FAULT)
            fault_reasons.append("peer_sensor_fault")

        system_healthy = fault_flags == 0

        opp_driver_speed = (
            max(local.speed_mps, self.profile.nominal_opposite_speed_mps)
            if local.vehicle_approaching
            else self.profile.nominal_opposite_speed_mps
        )
        oncoming_speed = peer.speed_mps if peer.vehicle_approaching else 0.0
        effective_speed = max(opp_driver_speed, oncoming_speed)

        raw_lead = (
            self.profile.reaction_time_s
            + (effective_speed / max(self.profile.brake_decel_mps2, 0.2))
            + self.profile.safety_buffer_s
        )
        required_lead_time_s = max(
            self.profile.min_warning_hold_s,
            min(self.profile.max_warning_hold_s, raw_lead),
        )
        max_reach = self.profile.sensor_range_m + self.profile.sensor_offset_to_curve_m
        dynamic_trigger_distance_m = min(max_reach, max(0.0, oncoming_speed) * required_lead_time_s)

        oncoming_triggered = False
        oncoming_ttc_s = -1.0
        fast_approach = False

        if link_healthy and peer.sensor_healthy and peer.vehicle_approaching and peer.distance_m >= 0.0:
            dist_to_curve = max(0.0, peer.distance_m + self.profile.sensor_offset_to_curve_m)
            ttc = (
                peer.estimated_ttc_s
                if peer.estimated_ttc_s >= 0.0
                else dist_to_curve / max(peer.speed_mps, 0.05)
            )
            if ttc <= required_lead_time_s or dist_to_curve <= dynamic_trigger_distance_m:
                oncoming_triggered = True
                oncoming_ttc_s = ttc
                fast_approach = peer.speed_mps >= self.profile.fast_approach_speed_mps
                latch.last_oncoming_speed_mps = peer.speed_mps
                latch.last_oncoming_ttc_s = ttc

                offset_clear = (
                    self.profile.sensor_offset_to_curve_m / max(peer.speed_mps, 0.1)
                    if self.profile.sensor_offset_to_curve_m > 0.0
                    else 0.0
                )
                hold_s = max(
                    self.profile.min_warning_hold_s,
                    min(self.profile.max_warning_hold_s, self.profile.clearance_hold_s + offset_clear),
                )
                latch.latched_until_ms = now_ms + int(hold_s * 1000)

        warning_latched = (not oncoming_triggered) and (latch.latched_until_ms > now_ms)
        if warning_latched and system_healthy:
            oncoming_speed = latch.last_oncoming_speed_mps
            oncoming_ttc_s = max(0.0, latch.last_oncoming_ttc_s)
            fast_approach = oncoming_speed >= self.profile.fast_approach_speed_mps

        oncoming_active = oncoming_triggered or (warning_latched and system_healthy)

        if not system_healthy:
            warning_state: WarningStateStr = "SYSTEM_FAULT"
            relay_pattern = "RELAY_FAULT_BLINK"
            warning_active = True
            latch.warning_started_ms = None
        elif oncoming_active and local.vehicle_approaching:
            warning_state = "HIGH_PRIORITY_DUAL"
            relay_pattern = "RELAY_FAST_STROBE"
            warning_active = True
            if latch.warning_started_ms is None:
                latch.warning_started_ms = now_ms
        elif oncoming_active:
            warning_state = "ONCOMING_WARNING"
            relay_pattern = "RELAY_FAST_STROBE" if fast_approach else "RELAY_ON_WARNING"
            warning_active = True
            if latch.warning_started_ms is None:
                latch.warning_started_ms = now_ms
        else:
            warning_state = "NORMAL_CAUTION"
            relay_pattern = "RELAY_OFF_CAUTION"
            warning_active = False
            latch.warning_started_ms = None

        active_lead: Optional[float] = None
        if warning_active and latch.warning_started_ms is not None and oncoming_ttc_s >= 0.0:
            active_lead = round(((now_ms - latch.warning_started_ms) / 1000.0) + oncoming_ttc_s, 3)

        return NodeTelemetry(
            node_id=node_id,  # type: ignore[arg-type]
            timestamp_ms=now_ms,
            distance_m=round(local.distance_m, 3),
            speed_mps=round(local.speed_mps, 3),
            speed_kmh=round(local.speed_mps * 3.6, 2),
            estimated_ttc_s=round(local.estimated_ttc_s, 3),
            vehicle_approaching=local.vehicle_approaching,
            sensor_healthy=local.sensor_healthy,
            link_healthy=link_healthy,
            quality_flags=local.quality_flags,
            quality_flag_names=decode_quality_flags(local.quality_flags),
            rejected_readings=local.rejected_readings,
            total_readings=local.total_readings,
            warning_state=warning_state,
            relay_pattern=relay_pattern,
            warning_active=warning_active,
            fast_approach=fast_approach,
            required_lead_time_s=round(required_lead_time_s, 3),
            dynamic_trigger_distance_m=round(dynamic_trigger_distance_m, 3),
            oncoming_speed_mps=round(oncoming_speed, 3),
            oncoming_ttc_s=round(oncoming_ttc_s, 3),
            active_warning_lead_time_s=active_lead,
            fault_reasons=fault_reasons,
        )


@dataclass
class _BaselineNodeMem:
    prev_distance_m: Optional[float] = None
    prev_time_ms: Optional[int] = None
    relay_until_ms: int = 0
    last_trigger_speed_mps: float = 0.0


@dataclass
class BaselineOutput:
    timestamp_ms: int
    side_a_warning: bool
    side_b_warning: bool
    side_a_speed_mps: float
    side_b_speed_mps: float


class BaselineFixedWarningEngine:
    """
    Faithful software model of SAFE-TURN's baseline logic:
      - Unfiltered single-pair abs(distance - prev_distance) / dt speed calculation
      - Does not filter flux, spikes, or receding motion
      - Fixed distance trigger threshold (profile.baseline_trigger_distance_m)
      - Fixed warning duration (profile.baseline_fixed_duration_s = 3.0 s)
      - No sensor or link fault indication (remains OFF on failure, implying road clear)
    """

    def __init__(self, profile: RoadProfile | str = "rural_road") -> None:
        self.profile = get_profile(profile) if isinstance(profile, str) else profile
        self._mem: Dict[str, _BaselineNodeMem] = {
            "node_a": _BaselineNodeMem(),
            "node_b": _BaselineNodeMem(),
        }

    def reset(self) -> None:
        self._mem = {"node_a": _BaselineNodeMem(), "node_b": _BaselineNodeMem()}

    def step_raw(
        self,
        now_ms: int,
        reading_a: Optional[Tuple[bool, int, int]] = None,
        reading_b: Optional[Tuple[bool, int, int]] = None,
        link_up: bool = True,
    ) -> BaselineOutput:
        speed_a, trig_a = self._process_sensor("node_a", now_ms, reading_a)
        speed_b, trig_b = self._process_sensor("node_b", now_ms, reading_b)

        duration_ms = int(self.profile.baseline_fixed_duration_s * 1000)

        # Node A sends to Node B; Node B sends to Node A
        if link_up and trig_a:
            self._mem["node_b"].relay_until_ms = now_ms + duration_ms
            self._mem["node_b"].last_trigger_speed_mps = speed_a
        if link_up and trig_b:
            self._mem["node_a"].relay_until_ms = now_ms + duration_ms
            self._mem["node_a"].last_trigger_speed_mps = speed_b

        return BaselineOutput(
            timestamp_ms=now_ms,
            side_a_warning=self._mem["node_a"].relay_until_ms > now_ms,
            side_b_warning=self._mem["node_b"].relay_until_ms > now_ms,
            side_a_speed_mps=speed_a,
            side_b_speed_mps=speed_b,
        )

    def _process_sensor(
        self,
        node_id: str,
        now_ms: int,
        reading: Optional[Tuple[bool, int, int]],
    ) -> Tuple[float, bool]:
        if reading is None:
            return 0.0, False
        i2c_ok, distance_cm, _flux = reading
        if not i2c_ok:
            return 0.0, False

        dist_m = distance_cm / 100.0
        mem = self._mem[node_id]
        speed_mps = 0.0
        triggered = False

        # Matches SAFE-TURN loop(): accepts [0, max_range], uses abs(d - prev)/dt, ignores direction & flux
        if 0.0 <= dist_m <= self.profile.sensor_range_m:
            if mem.prev_time_ms is not None and mem.prev_distance_m is not None:
                dt_s = (now_ms - mem.prev_time_ms) / 1000.0
                if dt_s > 0.01:
                    speed_mps = abs(dist_m - mem.prev_distance_m) / dt_s
                    speed_kmh = speed_mps * 3.6
                    # SAFE-TURN requires speed >= 1.0 km/h (0.278 m/s) in tabletop or min_approach_speed
                    min_kmh = max(1.0, self.profile.min_approach_speed_mps * 3.6) if self.profile.name != "tabletop_1m" else 0.4
                    if speed_kmh >= min_kmh and dist_m < self.profile.baseline_trigger_distance_m:
                        triggered = True
            mem.prev_distance_m = dist_m
            mem.prev_time_ms = now_ms

        return speed_mps, triggered
