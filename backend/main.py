from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from backend.config import DEFAULT_DB_PATH, PROFILES, get_profile
from backend.event_logger import EventLogger
from backend.models import (
    ComparisonReport,
    EventRecord,
    FaultInjectionRequest,
    IntersectionSnapshot,
    ReplayControlRequest,
    SimulationRequest,
    TelemetryPairInput,
)
from backend.replay_runner import LiveStateController
from backend.serial_bridge import list_serial_ports
from simulation.compare_strategies import compare_scenario, run_comparison
from simulation.vehicle_generator import generate_scenarios, get_scenario_by_id


class _AppState:
    def __init__(self, db_path: Path | str = DEFAULT_DB_PATH) -> None:
        self.logger = EventLogger(db_path=db_path)
        self.controller = LiveStateController(self.logger)


def create_app(db_path: Path | str = DEFAULT_DB_PATH, start_background_loop: bool = True) -> FastAPI:
    state = _AppState(db_path=db_path)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if start_background_loop:
            state.controller.start_loop()
        try:
            yield
        finally:
            await state.controller.stop_loop()

    app = FastAPI(
        title="BlindTurn Monitoring & Evaluation API",
        version="0.1.0",
        description="Speed-aware roadside warning telemetry, strategy comparison, and event logging.",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.state.blindturn = state

    @app.get("/api/health")
    def get_health() -> Dict[str, Any]:
        return {
            "status": "ok",
            "profile": state.controller.profile_name,
            "scenario_id": state.controller.scenario_id,
            "playing": state.controller.playing,
            "source_mode": state.controller.source_mode,
        }

    @app.get("/api/profiles")
    def get_profiles() -> List[Dict[str, Any]]:
        return [p.model_dump() for p in PROFILES.values()]

    @app.get("/api/state", response_model=IntersectionSnapshot)
    def get_live_state() -> IntersectionSnapshot:
        return state.controller.latest_snapshot

    @app.post("/api/telemetry", response_model=IntersectionSnapshot)
    async def post_telemetry(payload: TelemetryPairInput) -> IntersectionSnapshot:
        snap = state.controller.ingest_telemetry(payload)
        await state.controller._broadcast(snap)
        return snap

    @app.get("/api/events", response_model=List[EventRecord])
    def get_events(
        limit: int = Query(default=100, ge=1, le=500),
        event_type: Optional[str] = None,
        node_id: Optional[str] = None,
        strategy: Optional[str] = None,
    ) -> List[EventRecord]:
        return state.logger.get_events(
            limit=limit,
            event_type=event_type,
            node_id=node_id,
            strategy=strategy,
        )

    @app.get("/api/events/summary")
    def get_event_summary() -> Dict[str, int]:
        return state.logger.get_summary()

    @app.post("/api/events/clear")
    def clear_events() -> Dict[str, str]:
        state.logger.clear()
        return {"status": "cleared"}

    @app.get("/api/scenarios")
    def list_scenarios(profile: str = Query(default="rural_road")) -> List[Dict[str, Any]]:
        try:
            scenarios = generate_scenarios(profile)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return [
            {
                "scenario_id": s.scenario_id,
                "title": s.title,
                "category": s.category,
                "description": s.description,
                "profile_name": s.profile_name,
                "duration_ms": s.duration_ms,
                "total_frames": len(s.frames),
                "expected_notes": s.expected_notes,
            }
            for s in scenarios
        ]

    @app.get("/api/scenarios/{scenario_id}")
    def get_scenario_detail(scenario_id: str, profile: str = Query(default="rural_road")) -> Dict[str, Any]:
        try:
            sc = get_scenario_by_id(scenario_id, profile)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        row, base_trace, bt_trace = compare_scenario(sc)
        return {
            "comparison": row.model_dump(),
            "trace": [
                {
                    "timestamp_ms": f.timestamp_ms,
                    "true_pos_a_m": f.true_pos_a_m,
                    "true_pos_b_m": f.true_pos_b_m,
                    "true_speed_a_mps": f.true_speed_a_mps,
                    "true_speed_b_mps": f.true_speed_b_mps,
                    "baseline_side_a_warn": base_trace[i].side_a_warn,
                    "baseline_side_b_warn": base_trace[i].side_b_warn,
                    "blindturn_side_a_warn": bt_trace[i].side_a_warn,
                    "blindturn_side_b_warn": bt_trace[i].side_b_warn,
                    "blindturn_fault": bt_trace[i].side_a_fault or bt_trace[i].side_b_fault,
                }
                for i, f in enumerate(sc.frames)
            ],
        }

    @app.get("/api/comparison", response_model=ComparisonReport)
    def get_comparison(profile: str = Query(default="rural_road"), scenario_id: Optional[str] = None) -> ComparisonReport:
        try:
            get_profile(profile)
            return run_comparison(profile_name=profile, scenario_id=scenario_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/simulation/run", response_model=ComparisonReport)
    def run_simulation(req: SimulationRequest) -> ComparisonReport:
        try:
            report = run_comparison(profile_name=req.profile_name, scenario_id=req.scenario_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        # Record any missed detections & faults observed in the benchmark run
        for row in report.scenarios:
            if row.blindturn_missed > 0:
                state.logger.log(
                    timestamp_ms=state.controller.latest_snapshot.timestamp_ms,
                    node_id="system",
                    event_type="MISSED_DETECTION",
                    severity="warning",
                    strategy="blindturn",
                    scenario_id=row.scenario_id,
                    message=(
                        f"BlindTurn missed timely threshold in '{row.title}' "
                        f"(achieved {row.blindturn_lead_times_s} s vs required {row.expected_lead_min_s} s)"
                    ),
                    details=row.model_dump(),
                )
            if row.baseline_missed > 0:
                state.logger.log(
                    timestamp_ms=state.controller.latest_snapshot.timestamp_ms,
                    node_id="system",
                    event_type="MISSED_DETECTION",
                    severity="critical",
                    strategy="baseline",
                    scenario_id=row.scenario_id,
                    message=(
                        f"Baseline missed timely warning in '{row.title}' "
                        f"(lead {row.baseline_lead_times_s} s vs required {row.expected_lead_min_s} s)"
                    ),
                    details=row.model_dump(),
                )
        return report

    @app.get("/api/replay/status")
    def get_replay_status() -> Dict[str, Any]:
        return {
            "playing": state.controller.playing,
            "profile_name": state.controller.profile_name,
            "scenario_id": state.controller.scenario_id,
            "playback_speed": state.controller.playback_speed,
            "injected_fault": state.controller.injected_fault,
            "step_index": state.controller.step_idx,
            "total_steps": len(state.controller.scenario.frames),
        }

    @app.post("/api/replay/play")
    def play_replay() -> Dict[str, Any]:
        state.controller.playing = True
        return {"playing": True}

    @app.post("/api/replay/pause")
    def pause_replay() -> Dict[str, Any]:
        state.controller.playing = False
        return {"playing": False}

    @app.post("/api/replay/reset", response_model=IntersectionSnapshot)
    async def reset_replay() -> IntersectionSnapshot:
        snap = state.controller.reset_replay()
        await state.controller._broadcast(snap)
        return snap

    @app.post("/api/replay/config", response_model=IntersectionSnapshot)
    async def configure_replay(req: ReplayControlRequest) -> IntersectionSnapshot:
        try:
            snap = state.controller.configure(
                scenario_id=req.scenario_id,
                profile_name=req.profile_name,
                playback_speed=req.playback_speed,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        await state.controller._broadcast(snap)
        return snap

    @app.post("/api/replay/fault", response_model=IntersectionSnapshot)
    async def inject_fault(req: FaultInjectionRequest) -> IntersectionSnapshot:
        snap = state.controller.set_fault(req.fault_type)
        await state.controller._broadcast(snap)
        return snap

    @app.get("/api/serial/ports")
    def get_serial_ports() -> List[Dict[str, str]]:
        return list_serial_ports()

    @app.websocket("/ws/live")
    async def ws_live(websocket: WebSocket) -> None:
        await websocket.accept()
        state.controller.register_ws(websocket)
        try:
            await websocket.send_json(state.controller.latest_snapshot.model_dump())
            while True:
                # Keep socket alive; ignore client pings/messages
                await websocket.receive_text()
        except WebSocketDisconnect:
            state.controller.unregister_ws(websocket)
        except Exception:
            state.controller.unregister_ws(websocket)

    dist_dir = Path(__file__).resolve().parent.parent / "dashboard" / "dist"
    if dist_dir.exists():
        app.mount("/", StaticFiles(directory=str(dist_dir), html=True), name="dashboard")

    return app


app = create_app()
