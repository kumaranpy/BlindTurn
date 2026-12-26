from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from backend.config import DEFAULT_DB_PATH
from backend.models import EventRecord


class EventLogger:
    """Thread-safe SQLite logger for detections, alerts, unreliable readings, faults, and missed detections."""

    def __init__(self, db_path: Path | str = DEFAULT_DB_PATH) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp_ms INTEGER NOT NULL,
                    created_at TEXT NOT NULL,
                    node_id TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    severity TEXT NOT NULL,
                    strategy TEXT NOT NULL,
                    scenario_id TEXT,
                    message TEXT NOT NULL,
                    details_json TEXT NOT NULL
                )
                """
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_events_type ON events (event_type)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_events_ts ON events (timestamp_ms DESC)")
            conn.commit()

    def log_event(self, event: EventRecord) -> EventRecord:
        created_at = event.created_at or datetime.now(timezone.utc).isoformat()
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO events (
                    timestamp_ms, created_at, node_id, event_type,
                    severity, strategy, scenario_id, message, details_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event.timestamp_ms,
                    created_at,
                    event.node_id,
                    event.event_type,
                    event.severity,
                    event.strategy,
                    event.scenario_id,
                    event.message,
                    json.dumps(event.details),
                ),
            )
            conn.commit()
            return event.model_copy(update={"id": cur.lastrowid, "created_at": created_at})

    def log(
        self,
        timestamp_ms: int,
        node_id: str,
        event_type: str,
        message: str,
        severity: str = "info",
        strategy: str = "blindturn",
        scenario_id: Optional[str] = None,
        details: Optional[Dict[str, Any]] = None,
    ) -> EventRecord:
        return self.log_event(
            EventRecord(
                timestamp_ms=timestamp_ms,
                node_id=node_id,
                event_type=event_type,
                severity=severity,  # type: ignore[arg-type]
                strategy=strategy,
                scenario_id=scenario_id,
                message=message,
                details=details or {},
            )
        )

    def get_events(
        self,
        limit: int = 100,
        event_type: Optional[str] = None,
        node_id: Optional[str] = None,
        strategy: Optional[str] = None,
    ) -> List[EventRecord]:
        clauses: List[str] = []
        params: List[Any] = []
        if event_type:
            clauses.append("event_type = ?")
            params.append(event_type)
        if node_id:
            clauses.append("node_id = ?")
            params.append(node_id)
        if strategy:
            clauses.append("strategy = ?")
            params.append(strategy)

        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT * FROM events {where} ORDER BY id DESC LIMIT ?"
        params.append(limit)

        with self._lock, self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()

        return [
            EventRecord(
                id=row["id"],
                timestamp_ms=row["timestamp_ms"],
                created_at=row["created_at"],
                node_id=row["node_id"],
                event_type=row["event_type"],
                severity=row["severity"],
                strategy=row["strategy"],
                scenario_id=row["scenario_id"],
                message=row["message"],
                details=json.loads(row["details_json"]),
            )
            for row in rows
        ]

    def get_summary(self) -> Dict[str, int]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT event_type, COUNT(*) AS cnt FROM events GROUP BY event_type"
            ).fetchall()
        return {row["event_type"]: int(row["cnt"]) for row in rows}

    def clear(self) -> None:
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM events")
            conn.commit()
