from __future__ import annotations

from pathlib import Path

from backend.event_logger import EventLogger


def test_event_logger_roundtrip_and_filtering(tmp_path: Path) -> None:
    db_file = tmp_path / "events.db"
    logger = EventLogger(db_path=db_file)

    logger.log(
        timestamp_ms=100,
        node_id="node_a",
        event_type="VEHICLE_DETECTED",
        severity="info",
        scenario_id="fast_motorcycle",
        message="Detected at 55 m",
        details={"speed_mps": 20.0},
    )
    logger.log(
        timestamp_ms=250,
        node_id="node_b",
        event_type="SYSTEM_FAULT",
        severity="critical",
        scenario_id="espnow_link_outage",
        message="Link timeout",
        details={"fault_reasons": ["esp_now_link_timeout"]},
    )
    logger.log(
        timestamp_ms=400,
        node_id="system",
        event_type="MISSED_DETECTION",
        severity="critical",
        strategy="baseline",
        scenario_id="fast_motorcycle",
        message="Baseline missed adequate lead time",
    )

    all_events = logger.get_events()
    assert len(all_events) == 3
    assert all_events[0].event_type == "MISSED_DETECTION"

    faults = logger.get_events(event_type="SYSTEM_FAULT")
    assert len(faults) == 1
    assert faults[0].details["fault_reasons"] == ["esp_now_link_timeout"]

    summary = logger.get_summary()
    assert summary["VEHICLE_DETECTED"] == 1
    assert summary["SYSTEM_FAULT"] == 1
    assert summary["MISSED_DETECTION"] == 1

    logger.clear()
    assert logger.get_events() == []
