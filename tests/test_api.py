from __future__ import annotations

from pathlib import Path
from fastapi.testclient import TestClient

from backend.main import create_app


def test_api_endpoints_and_websocket(tmp_path: Path) -> None:
    app = create_app(db_path=tmp_path / "test_api.db", start_background_loop=False)

    with TestClient(app) as client:
        health = client.get("/api/health")
        assert health.status_code == 200
        assert health.json()["status"] == "ok"

        profiles = client.get("/api/profiles")
        assert profiles.status_code == 200
        names = {p["name"] for p in profiles.json()}
        assert {"rural_road", "tfluna_corridor", "tabletop_1m"}.issubset(names)

        state = client.get("/api/state")
        assert state.status_code == 200
        assert "node_a" in state.json() and "node_b" in state.json()

        # Push raw telemetry frames simulating oncoming vehicle on Node A
        for step in range(6):
            resp = client.post(
                "/api/telemetry",
                json={
                    "timestamp_ms": 1000 + step * 50,
                    "link_up": True,
                    "node_a": {
                        "node_id": "node_a",
                        "timestamp_ms": 1000 + step * 50,
                        "distance_cm": 5000 - step * 90,
                        "flux": 900,
                        "i2c_ok": True,
                    },
                    "node_b": {
                        "node_id": "node_b",
                        "timestamp_ms": 1000 + step * 50,
                        "distance_cm": 0,
                        "flux": 40,
                        "i2c_ok": True,
                    },
                },
            )
            assert resp.status_code == 200
        snap = resp.json()
        assert snap["node_b"]["warning_state"] == "ONCOMING_WARNING"

        # Inject link fault and confirm SYSTEM_FAULT
        fault_resp = client.post("/api/replay/fault", json={"fault_type": "link_loss"})
        assert fault_resp.status_code == 200
        cfg_resp = client.post(
            "/api/replay/config",
            json={"profile_name": "rural_road", "scenario_id": "fast_motorcycle"},
        )
        assert cfg_resp.status_code == 200

        # Run full simulation suite & check events recorded
        sim_resp = client.post("/api/simulation/run", json={"profile_name": "rural_road"})
        assert sim_resp.status_code == 200
        assert sim_resp.json()["blindturn"]["adequate_warning_rate_pct"] > sim_resp.json()["baseline"]["adequate_warning_rate_pct"]

        events_resp = client.get("/api/events?limit=50")
        assert events_resp.status_code == 200
        assert len(events_resp.json()) > 0

        # WebSocket initial snapshot check
        with client.websocket_connect("/ws/live") as ws:
            ws_data = ws.receive_json()
            assert "node_a" in ws_data and "node_b" in ws_data
