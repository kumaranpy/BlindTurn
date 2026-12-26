from __future__ import annotations

import json
import threading
from typing import Any, Callable, Dict, List, Optional

try:
    import serial
    import serial.tools.list_ports
except ImportError:  # pragma: no cover
    serial = None  # type: ignore[assignment]


def list_serial_ports() -> List[Dict[str, str]]:
    if serial is None:
        return []
    ports = serial.tools.list_ports.comports()
    return [
        {
            "device": p.device,
            "description": p.description or "",
            "hwid": p.hwid or "",
        }
        for p in ports
    ]


class SerialNodeReader:
    """Optional USB-Serial JSON-line telemetry reader for a connected BlindTurn ESP32 node."""

    def __init__(
        self,
        port: str,
        baudrate: int = 115200,
        on_packet: Optional[Callable[[Dict[str, Any]], None]] = None,
    ) -> None:
        self.port = port
        self.baudrate = baudrate
        self.on_packet = on_packet
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self.connected = False
        self.last_error: Optional[str] = None

    def start(self) -> None:
        if serial is None:
            self.last_error = "pyserial not installed"
            return
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread:
            self._thread.join(timeout=1.5)
        self.connected = False

    def _run(self) -> None:
        try:
            with serial.Serial(self.port, self.baudrate, timeout=0.5) as ser:  # type: ignore[union-attr]
                self.connected = True
                self.last_error = None
                while not self._stop_event.is_set():
                    raw = ser.readline().decode("utf-8", errors="ignore").strip()
                    if not raw or not raw.startswith("{"):
                        continue
                    try:
                        payload = json.loads(raw)
                        if self.on_packet:
                            self.on_packet(payload)
                    except json.JSONDecodeError:
                        continue
        except Exception as exc:  # pragma: no cover
            self.last_error = str(exc)
            self.connected = False
