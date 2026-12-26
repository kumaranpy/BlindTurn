# BlindTurn: Speed-Aware Offline Curve Warning System

BlindTurn is an offline-capable two-sided roadside warning system for narrow rural blind curves. Each roadside unit senses approaching traffic locally, estimates speed and time-to-arrival, communicates over direct ESP-NOW peer-to-peer links, and warns oncoming drivers with speed-adaptive lead time. A React + FastAPI monitoring dashboard and simulation suite evaluate BlindTurn side by side against a fixed-distance, fixed-duration baseline.

> **Safety & Deployment Scope:** BlindTurn is a controlled prototype for tabletop and closed-track validation. A 1-metre LiDAR detection zone cannot provide meaningful advance warning at real highway speeds. Any roadside pilot requires longer-range sensing (50–80 m+), site-specific geometric placement, and formal traffic-engineering validation.

---

## System Architecture & Design Highlights

| Subsystem | BlindTurn Implementation |
| --- | --- |
| **Hardware topology** | Two ESP32 DevKit nodes, Benewake TF-Luna LiDAR on I2C (`0x10`, `SDA=21`, `SCL=22`, `CFG-IN=GND`), 128×64 I2C display (`SSD1306 @ 0x3C` or `ST7567 @ 0x3F`), and `GPIO 5` 5V relay module controlling amber warning lights (`docs/wiring.md`) |
| **Direct peer link** | Offline ESP-NOW peer-to-peer wireless link (no router or internet needed), non-blocking ISR receive queue (`portMUX_TYPE`), packed `EspNowPacket` with sequence numbers, millisecond timestamps, **CRC-16** validation, 200 ms heartbeats, and `800 ms` link-timeout detection |
| **Vehicle sensing** | 20 Hz non-blocking scheduler (`millis()`), sliding-window OLS approach velocity (`v = -d(distance)/dt`), receding-traffic rejection, and explicit quality flags (`I2C_FAIL`, `LOW_FLUX`, `SATURATED_FLUX`, `IMPLAUSIBLE_JUMP`, `OUT_OF_RANGE`) |
| **Warning timing logic** | On-device explainable physics engine (`blindturn_core.hpp` + `backend/warning_engine.py`) computing dynamic trigger distance and hold duration from ETA, reaction time, braking distance, dual-approach escalation (`HIGH_PRIORITY_DUAL`), and fail-safe `SYSTEM_FAULT` signaling |
| **Monitoring & evaluation** | FastAPI backend (`backend/`), SQLite event & fault logger, optional USB serial bridge, React + TypeScript live monitoring dashboard (`dashboard/`), deterministic scenario generator, and Baseline vs. BlindTurn comparator (`simulation/`, `docs/test_results.md`) |

---

## Repository Structure

```text
BlindTurn/
├── LICENSE
├── README.md
├── pyproject.toml
├── firmware/
│   ├── platformio.ini
│   ├── common/blindturn_core.hpp   # Portable C++17 tracker, CRC-16 packet & warning engine
│   ├── node_a/                     # Arduino IDE / PlatformIO sketch for Approach A
│   └── node_b/                     # Arduino IDE / PlatformIO sketch for Approach B
├── backend/
│   ├── main.py                     # FastAPI REST + WebSocket API & static dashboard host
│   ├── warning_engine.py           # BlindTurn speed-aware + Baseline fixed-threshold engines
│   ├── event_logger.py             # SQLite event, fault, unreliable-reading & missed-detection log
│   ├── config.py                   # Road profiles (rural_road, tfluna_corridor, tabletop_1m)
│   ├── models.py                   # Pydantic schemas
│   ├── replay_runner.py            # Live replay & fault-injection controller
│   └── serial_bridge.py            # Optional USB Serial JSON bridge for real ESP32 hardware
├── dashboard/                      # React + TypeScript + Vite monitoring & comparison UI
├── simulation/
│   ├── vehicle_generator.py        # 10 deterministic recorded scenarios (speeds, noise, faults)
│   └── compare_strategies.py       # Evaluates Baseline vs BlindTurn on identical recordings
├── tests/                          # Python pytest suite + native C++ firmware core unit tests
└── docs/
    ├── project_overview.md              # Full project idea, architecture & technical description
    ├── wiring.md                        # Complete BOM, cost note, pinouts & tabletop assembly
    ├── test_results.md                  # Recorded benchmark numbers & honest failure analysis
    ├── BlindTurn_Presentation.pptx      # Project slide deck
    └── BlindTurn_Project_Documentation.docx  # Printable Word project specification
```

---

## Warning Engine Model (Explainable Physics)

BlindTurn runs the same transparent model on the ESP32 nodes (offline, zero backend needed) and in `backend/warning_engine.py`:

1. **Estimated Arrival Time (`TTC`):**
   $$\text{TTC} = \frac{d_{\text{sensor}} + d_{\text{offset\_to\_curve}}}{\max(v_{\text{approach}}, v_{\min})}$$
2. **Required Driver Lead Time:**
   $$T_{\text{required}} = \text{clamp}\!\left(t_{\text{reaction}} + \frac{\max(v_{\text{opp}}, v_{\text{approach}})}{a_{\text{brake}}} + t_{\text{buffer}},\; T_{\min},\; T_{\max}\right)$$
3. **Speed-Aware Trigger & Adaptive Hold:**
   Triggers when $\text{TTC} \le T_{\text{required}}$ (equivalently $d_{\text{curve}} \le \min(R_{\text{sensor}} + d_{\text{offset}},\, v_{\text{approach}} \cdot T_{\text{required}})$) and holds dynamically through approach and bend clearance (`clearance_hold_s`).
4. **System State Matrix:**
   - **No vehicle detected:** `NORMAL_CAUTION`
   - **One vehicle approaching:** `ONCOMING_WARNING` on the opposite approach (`FAST ONCOMING!` alert when `speed >= fast_approach_speed_mps`)
   - **Both vehicles approaching:** `HIGH_PRIORITY_DUAL` on both sides (`RELAY_FAST_STROBE`)
   - **Sensor or ESP-NOW link failure:** `SYSTEM_FAULT` (`RELAY_FAULT_BLINK`) — never implies the road is clear

---

## Measured Comparison Summary (`rural_road`, 60 m coverage)

| Metric | Baseline (Fixed 20 m / 3 s) | BlindTurn (Speed-Aware) |
| --- | --- | --- |
| Timely warning rate | 20.0% (2 / 10) | **90.0% (9 / 10)** |
| Missed / late detections | 8 | **1** (122 km/h physical horizon limit) |
| False alerts / unnecessary time | 6 alerts (17.75 s) | **0 alerts (0.0 s)** |
| Silent fault exposure | 26.6 s | **2.1 s** (debounce/timeout window) |
| Mean warning lead time | 2.553 s | **4.263 s** |

See [`docs/test_results.md`](docs/test_results.md) for all three profiles (`rural_road`, `tfluna_corridor`, `tabletop_1m`), per-scenario results, and limitations.

---

## Running Locally

### 1. Run Simulation Comparison

```bash
cd BlindTurn
.venv\Scripts\python.exe -m simulation.compare_strategies --profile rural_road
.venv\Scripts\python.exe -m simulation.compare_strategies --profile tabletop_1m
```

### 2. Run Automated Tests (Python + Native C++ Firmware Core)

```bash
cd BlindTurn
.venv\Scripts\pytest.exe -v
g++ -std=c++17 -Wall -Wextra -Werror tests/test_firmware_core.cpp -o tests/test_firmware_core.exe
.\tests\test_firmware_core.exe
```

### 3. Build & Start Live Monitoring Dashboard + FastAPI Backend

```bash
cd BlindTurn
npm.cmd --prefix dashboard run build
.venv\Scripts\uvicorn.exe backend.main:app --host 127.0.0.1 --port 8000
```

Then open `http://127.0.0.1:8000` in your browser (or run `npm.cmd --prefix dashboard run dev` on port `5173` during frontend development).

### 4. Flash Hardware ESP32 Units

See [`docs/wiring.md`](docs/wiring.md) for the complete BOM, TF-Luna I2C pinout (`CFG-IN` grounded), MAC pairing steps, and Arduino IDE / PlatformIO flashing instructions.
