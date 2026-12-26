# BlindTurn — Complete Project Concept & Technical Documentation

**Theme:** Safer Speeds on Rural Roads and Highways  
**Category:** Offline Roadside V2I/I2I Safety Prototype, Embedded Control, Simulation & Telemetry Evaluation  

---

## 1. Executive Summary

**BlindTurn** is an offline-capable, two-sided roadside warning system engineered for narrow rural blind curves where drivers and two-wheeler riders have no direct line of sight to oncoming traffic. Two microcontroller units—placed on opposite approaches of a curve—continuously measure approaching vehicles using laser time-of-flight (LiDAR) sensors, compute vehicle speed and estimated time to the conflict zone, and exchange timestamped packets directly over a peer-to-peer wireless link (**ESP-NOW**) without requiring internet connectivity, cellular coverage, or an external server.

Unlike conventional curve-warning prototypes that flash for a fixed 3-second duration whenever a vehicle crosses a single fixed distance threshold, BlindTurn's core contribution is a **speed-aware warning engine** paired with **reading quality validation**, **fail-safe fault signaling**, and an **automated evaluation suite**. Faster oncoming vehicles trigger warnings earlier (up to the edge of sensor coverage), slower vehicles receive adaptive continuous coverage until curve clearance without triggering needlessly early alerts, dual opposing approaches escalate both signs to high-priority alerts, and sensor or radio failures trigger an explicit fault indication rather than leaving the road sign dark.

---

## 2. Problem Statement & Motivation

### 2.1 The Rural Blind-Curve Hazard
Narrow rural roads, hill bends, village approaches, and single-lane agricultural tracks frequently feature blind curves obstructed by foliage, embankments, buildings, or sharp terrain. On these bends:
- Two-wheeler riders and motorists entering from opposite directions cannot see each other until both are already committing to the shared conflict zone.
- Static metal warning signs ("Blind Curve Ahead") quickly suffer from **habituation** because they display the exact same message whether the curve is empty or occupied by a fast oncoming vehicle.
- Speed variance on rural roads is wide: slow agricultural tractors (10–15 km/h), bicycles, commuter motorcycles (35–45 km/h), and speeding vehicles (70+ km/h) share the same narrow lane.

### 2.2 Why Fixed-Distance, Fixed-Duration Alerts Fail
A conventional fixed-threshold system (triggering at one fixed distance for a fixed 3-second flash) suffers from four structural weaknesses:
1. **Insufficient lead time for fast approaches:** If the fixed trigger distance is 20 m, a motorcycle approaching at 72 km/h (20 m/s) reaches the curve in **1.0 second**—less than the ~1.5 s human perception-reaction time plus braking time needed by an opposing driver.
2. **Unnecessary early alerting on slow traffic & stopped vehicles:** Triggering at a fixed threshold fires long before slow vehicles actually near the bend, or fires unnecessarily when a slow vehicle parks short of the curve.
3. **False triggers from departing traffic and sensor noise:** Computing speed via unfiltered `|d - d_prev| / dt` treats vehicles moving *away* from the curve as oncoming threats and misclassifies single-frame LiDAR glitches or low-flux dust returns as vehicles.
4. **Dangerous silent failures:** If a sensor disconnects or a wireless packet link drops, a baseline relay simply remains OFF—falsely implying to approaching drivers that the blind curve is clear.

---

## 3. Core Project Idea & Design Principles

BlindTurn is structured around five engineering principles:

1. **Explainable Physics Over Black-Box Complexity:** Warning timing is computed directly from vehicle arrival time ($\text{TTC}$), configurable driver perception-reaction time, braking deceleration, and a clearance buffer. Every threshold is inspectable and tunable per site without requiring opaque ML models.
2. **Edge-First Offline Autonomy:** All vehicle tracking, quality checking, peer messaging, and relay/OLED control run directly on the two ESP32 roadside nodes. The React + FastAPI dashboard is strictly for monitoring, replay, and quantitative evaluation—unplugging the laptop or losing Wi-Fi has zero impact on roadside warnings.
3. **Honest Sensor Quality & Fail-Safe Design:** Unreliable readings (I2C errors, weak signal flux, optical saturation, or physically impossible distance jumps) are explicitly flagged and excluded from velocity estimation. Persistent sensor faults or wireless link timeouts immediately place roadside units into `SYSTEM_FAULT` mode.
4. **Multi-Scale Testability:** Because a 1-metre tabletop LiDAR range cannot physically warn highway traffic, the architecture separates **hardware bench validation** (`tabletop_1m`, `tfluna_corridor` 8 m) from **full-scale rural curve simulation** (`rural_road` 60 m) using identical core warning equations.
5. **Rigorous Strategy Comparison:** Rather than stopping at an LED-and-sensor demo, BlindTurn benchmarks itself against a fixed-threshold baseline across 10 deterministic recorded scenarios—explicitly reporting missed detections, false alerts, silent fault exposure, and honest physical failure cases.

---

## 4. End-to-End System Architecture

```text
+-----------------------------------+          ESP-NOW (Offline P2P, Ch. 1)         +-----------------------------------+
|      ROADSIDE UNIT A (Node A)     |  <=========================================>  |      ROADSIDE UNIT B (Node B)     |
|                                   |     28-byte CRC-16 EspNowPacket + 200ms HB    |                                   |
|  TF-Luna LiDAR (I2C 0x10)         |                                               |  TF-Luna LiDAR (I2C 0x10)         |
|  -> 20 Hz ApproachTracker (OLS)   |                                               |  -> 20 Hz ApproachTracker (OLS)   |
|  -> Quality Bitmask Validation    |                                               |  -> Quality Bitmask Validation    |
|  -> On-device WarningEngine       |                                               |  -> On-device WarningEngine       |
|  -> 128x64 OLED + GPIO 5 Relay    |                                               |  -> 128x64 OLED + GPIO 5 Relay    |
+-----------------+-----------------+                                               +-----------------+-----------------+
                  | Optional USB Serial JSON (115200 baud)                                            |
                  +-------------------------------+   +-----------------------------------------------+
                                                  v   v
                              +-------------------------------------------+
                              |      FastAPI Backend (backend/main.py)    |
                              |  - Live State & Replay Controller         |
                              |  - SQLite EventLogger (events/faults)     |
                              |  - Scenario Generator & Comparator        |
                              +---------------------+---------------------+
                                                    | HTTP REST + WebSocket (/ws/live)
                                                    v
                              +-------------------------------------------+
                              |  React + TypeScript Monitoring Console    |
                              |  - Blind-Curve Geometry Visualizer (SVG)  |
                              |  - Node Speed, ETA, Lead Time & Health    |
                              |  - Fault Injection & Strategy Charts      |
                              +-------------------------------------------+
```

---

## 5. Detailed Description of Modules

### 5.1 Module A — Vehicle Detection & Peer Telemetry (`firmware/`)
Implemented in portable C++17 inside [blindturn_core.hpp](file:///C:/Users/kumara/downloads/cornercutting/BlindTurn/firmware/common/blindturn_core.hpp) and deployed on both [node_a](file:///C:/Users/kumara/downloads/cornercutting/BlindTurn/firmware/node_a/node_a.ino) and [node_b](file:///C:/Users/kumara/downloads/cornercutting/BlindTurn/firmware/node_b/node_b.ino):

- **Non-blocking Execution:** Uses `millis()` scheduling (50 ms LiDAR sampling, 200 ms ESP-NOW heartbeats, 150 ms OLED refresh) and a `portMUX_TYPE` spinlock inside `onEspNowRecv()` so wireless interrupts never block sensor sampling or watchdog timers.
- **Signed Closing Velocity (`ApproachTracker`):** Fits an Ordinary Least Squares (OLS) linear slope across the last 6 valid samples (`v = -d(distance)/dt`). Only sustained positive closing velocities above `min_approach_speed_mps` for `>= 2` confirmed samples mark `vehicle_approaching = true`. Departing/receding vehicles yield negative closing velocity and are safely ignored.
- **Reading Quality Bitmask (`QualityFlag`):**
  - `QF_I2C_FAIL`: Raised when `TFLI2C::getData()` fails; 6 consecutive failures (300 ms) set `sensor_healthy = false`.
  - `QF_OUT_OF_RANGE`: Flags distances `<= 0`, `< 0.05 m`, or `> max_sensor_range_m` as clear/no-target without polluting velocity regression.
  - `QF_LOW_FLUX` & `QF_SATURATED_FLUX`: Filters weak returns (`flux < 100`) and optical saturation (`flux > 65000`).
  - `QF_IMPLAUSIBLE_JUMP`: Two-stage continuity check discards single-frame distance spikes while cleanly resetting the regression window if two consecutive coherent frames confirm a new vehicle entering in front of a fixed background target.
- **ESP-NOW Packet Protocol (`EspNowPacket`):** Packed 28-byte structure containing `magic` (`0x4254`), `version`, `node_id`, monotonic `seq_num`, `timestamp_ms`, `distance_m`, `speed_mps`, `estimated_ttc_s`, `vehicle_approaching`, `sensor_healthy`, `quality_flags`, `local_warning_state`, and CCITT **CRC-16** (`0x1021`). Packets are sent on every state change and every 200 ms as heartbeats; missing peer packets for `> 800 ms` triggers `QF_LINK_TIMEOUT`.

### 5.2 Module B — Speed-Aware Warning Engine (`blindturn_core.hpp` & `backend/warning_engine.py`)
Both the embedded C++ engine and Python evaluation engine ([warning_engine.py](file:///C:/Users/kumara/downloads/cornercutting/BlindTurn/backend/warning_engine.py)) execute the exact same model:

1. **Estimated Arrival Time (`TTC`):**
   $$\text{TTC} = \frac{d_{\text{sensor}} + d_{\text{offset\_to\_curve}}}{\max(v_{\text{approach}},\, v_{\min})}$$
2. **Required Driver Lead Time ($T_{\text{required}}$):**
   $$T_{\text{required}} = \text{clamp}\!\left(t_{\text{reaction}} + \frac{\max(v_{\text{opp\_eff}},\, v_{\text{approach}})}{a_{\text{brake}}} + t_{\text{buffer}},\; T_{\min},\; T_{\max}\right)$$
   where $v_{\text{opp\_eff}}$ uses the opposite unit's live measured speed if an opposite vehicle is also approaching, or the road's nominal design speed otherwise.
3. **Dynamic Trigger & Adaptive Hold:**
   $$d_{\text{trigger}}(v_{\text{approach}}) = \min\!\left(R_{\text{sensor}} + d_{\text{offset}},\; v_{\text{approach}} \cdot T_{\text{required}}\right)$$
   When $\text{TTC} \le T_{\text{required}}$ (or $d_{\text{curve}} \le d_{\text{trigger}}$), the opposite unit's warning activates immediately and remains latched throughout approach plus `clearance_hold_s` after the vehicle exits detection coverage.

4. **System Decision Matrix:**

| Situation | State | Relay Output | Roadside Driver Behavior |
| --- | --- | --- | --- |
| No vehicle approaching | `NORMAL_CAUTION` | `RELAY_OFF_CAUTION` | Standard curve caution; OLED shows sensor & link OK |
| One vehicle approaching | `ONCOMING_WARNING` | `RELAY_ON_WARNING` | Opposite unit alerts drivers with oncoming speed (`km/h`) and ETA (`s`) |
| Fast approach (`v >= fast_threshold`) | `ONCOMING_WARNING` | `RELAY_FAST_STROBE` | Triggers at outer edge of sensor coverage with `FAST ONCOMING!` alert |
| Both vehicles approaching | `HIGH_PRIORITY_DUAL` | `RELAY_FAST_STROBE` | Escalates both sides simultaneously to rapid strobe warning |
| Sensor or ESP-NOW link failure | `SYSTEM_FAULT` | `RELAY_FAULT_BLINK` | 1 Hz fail-safe fault blink + diagnostic message; never implies road clear |

5. **Operating Profiles (`backend/config.py`):**

| Profile | Sensor Range | Curve Offset | Reaction / Braking | Min Adequate Lead | Baseline Fixed Trigger / Duration | Intended Use |
| --- | --- | --- | --- | --- | --- | --- |
| `rural_road` | 60.0 m | 5.0 m | 1.5 s / 4.5 m/s² | 2.5 s | 20.0 m / 3.0 s | Full-scale rural blind-curve simulation |
| `tfluna_corridor` | 8.0 m | 2.0 m | 1.0 s / 3.5 m/s² | 1.4 s | 3.5 m / 3.0 s | Bench/corridor testing at TF-Luna max range |
| `tabletop_1m` | 1.0 m | 0.0 m | 0.5 s / 0.8 m/s² | 0.8 s | 1.0 m / 3.0 s | Tabletop toy-vehicle demonstration |

### 5.3 Module C — Live Monitoring & Evaluation Dashboard (`backend/`, `dashboard/`)
- **FastAPI Backend ([main.py](file:///C:/Users/kumara/downloads/cornercutting/BlindTurn/backend/main.py)):** Exposes REST endpoints (`/api/state`, `/api/profiles`, `/api/scenarios`, `/api/comparison`, `/api/simulation/run`, `/api/events`, `/api/telemetry`, `/api/replay/*`, `/api/serial/ports`), streams live snapshots over WebSocket (`/ws/live`), and serves the compiled React UI.
- **SQLite Event Logger ([event_logger.py](file:///C:/Users/kumara/downloads/cornercutting/BlindTurn/backend/event_logger.py)):** Records timestamped `VEHICLE_DETECTED`, `WARNING_TRIGGERED`, `WARNING_CLEARED`, `UNRELIABLE_READING`, `SYSTEM_FAULT`, and `MISSED_DETECTION` events with structured JSON metadata.
- **React + TypeScript Console (`dashboard/src/`):**
  - [CurveVisualizer.tsx](file:///C:/Users/kumara/downloads/cornercutting/BlindTurn/dashboard/src/components/CurveVisualizer.tsx): Real-time SVG geometry displaying vehicle positions, dynamic trigger distances, oncoming speeds, ETAs, sign states, and ESP-NOW RF link health.
  - [NodeStatusCards.tsx](file:///C:/Users/kumara/downloads/cornercutting/BlindTurn/dashboard/src/components/NodeStatusCards.tsx): Per-node distance, speed, ETA, required vs. active lead time, sensor health, and rejected reading ratios.
  - [ControlBar.tsx](file:///C:/Users/kumara/downloads/cornercutting/BlindTurn/dashboard/src/components/ControlBar.tsx): Profile switcher, scenario selector, playback speed (`0.5x–4x`), and interactive fault injection (`Fail LiDAR A`, `Fail LiDAR B`, `Drop ESP-NOW`).
  - [ComparisonPanel.tsx](file:///C:/Users/kumara/downloads/cornercutting/BlindTurn/dashboard/src/components/ComparisonPanel.tsx) & [EventHistoryTable.tsx](file:///C:/Users/kumara/downloads/cornercutting/BlindTurn/dashboard/src/components/EventHistoryTable.tsx): Baseline vs. BlindTurn charts, scenario table, and filterable log viewer.

### 5.4 Module D — Deterministic Simulation & Strategy Comparison (`simulation/`)
[vehicle_generator.py](file:///C:/Users/kumara/downloads/cornercutting/BlindTurn/simulation/vehicle_generator.py) generates 10 seeded deterministic recordings at 50 ms cadence (20 Hz) scaled to each profile:
1. `moderate_two_wheeler` — Single ~38 km/h two-wheeler approach
2. `fast_motorcycle` — High-speed 72 km/h approach testing early outer-edge triggering
3. `extreme_speed_limit` — Extreme 122 km/h approach testing physical sensor horizon limits
4. `slow_tractor` — 11.5 km/h agricultural tractor testing selective trigger delay and continuous hold
5. `dual_opposite_approach` — Simultaneous vehicles on both approaches
6. `receding_and_noise` — Departing traffic combined with single-frame LiDAR distance spikes and low-flux dust returns
7. `stopped_before_curve` — Slow vehicle pulling up and parking safely outside BlindTurn's dynamic trigger zone
8. `sensor_i2c_fault` — Node A TF-Luna I2C disconnect during an active approach
9. `espnow_link_outage` — ESP-NOW link outage during an active approach on Side B
10. `platoon_back_to_back` — Slow lead two-wheeler followed closely by a faster vehicle

[compare_strategies.py](file:///C:/Users/kumara/downloads/cornercutting/BlindTurn/simulation/compare_strategies.py) executes every frame identically through `BaselineFixedWarningEngine` and `SpeedAwareWarningEngine`, measuring timely warning rate, achieved lead times, missed detections, premature expirations, false alerts, unnecessary alert duration, and silent fault exposure.

---

## 6. Verified Benchmark Results & Limitations

### 6.1 Summary Metrics (`rural_road`, 60 m coverage, 2.5 s target lead time)

| Metric | Baseline (Fixed 20 m / 3 s) | BlindTurn (Speed-Aware) |
| --- | --- | --- |
| Timely warning rate | 20.0% (2 / 10) | **90.0% (9 / 10)** |
| Missed / late detections | 8 | **1** |
| False alert episodes | 6 | **0** |
| Unnecessary alert duration | 17.75 s | **0.0 s** |
| Silent fault exposure | 26.6 s | **2.1 s** |
| Mean warning lead time | 2.553 s | **4.263 s** |

### 6.2 Cross-Profile Summary

| Profile | Timely Rate (Base / BT) | Missed (Base / BT) | False Alerts (Base / BT) | Silent Fault s (Base / BT) |
| --- | --- | --- | --- | --- |
| `rural_road` (60 m) | 20.0% / **90.0%** | 8 / **1** | 6 / **0** | 26.6 s / **2.1 s** |
| `tfluna_corridor` (8 m) | 40.0% / **80.0%** | 6 / **2** | 9 / **0** | 26.6 s / **2.1 s** |
| `tabletop_1m` (1 m) | 80.0% / **90.0%** | 2 / **1** | 11 / **0** | 26.6 s / **2.1 s** |

### 6.3 Documented Failure Modes & Physical Boundaries
- **Physical Sensor Horizon Limit (`extreme_speed_limit`):** At 122 km/h (34 m/s), a vehicle traverses 60 m in 1.76 s. Even triggering immediately at the outer sensor boundary (1.726 s vs Baseline 0.726 s) cannot achieve a 2.5 s warning without longer-range sensing.
- **Short-Range TF-Luna Boundary:** At 8 m (`tfluna_corridor`), fast approaches cross the covered distance too quickly for 1.4 s lead time (2 missed out of 10). A 1 m zone (`tabletop_1m`) is strictly a tabletop demo scale—real roads require 50–80 m+ sensors.
- **Velocity Confirmation Latency vs. False-Alert Suppression:** Requiring 3+ samples (~150 ms) for OLS velocity eliminates all 11 false noise/receding alerts seen in Baseline on `tabletop_1m`, at the cost of 150 ms additional startup latency (`0.65 s` vs `0.80 s`) on extreme-speed tabletop runs.
- **Fault Debounce Window (`2.1 s` total):** Waiting for 6 bad I2C reads (`0.3 s`) and `0.8 s` link timeout prevents spurious fault flicker while reducing silent fault exposure by 92% relative to Baseline (`26.6 s`).

Full scenario tables are recorded in [test_results.md](file:///C:/Users/kumara/downloads/cornercutting/BlindTurn/docs/test_results.md).

---

## 7. Hardware Prototype, Budgeting & Deployment Roadmap

### 7.1 Hardware Stack ([wiring.md](file:///C:/Users/kumara/downloads/cornercutting/BlindTurn/docs/wiring.md))
- **Compute & Radio:** 2× ESP32 DevKit boards running peer-to-peer ESP-NOW (Channel 1)
- **Sensing:** 2× Benewake TF-Luna LiDAR modules wired in I2C mode (`0x10`, `SDA=GPIO 21`, `SCL=GPIO 22`, Pin 5 `CFG-IN` grounded)
- **Roadside Sign & Status:** 2× 128×64 I2C OLED displays (`SSD1306 @ 0x3C` or `ST7567 @ 0x3F`) + 2× 5V single-channel relay modules (`GPIO 5`) switching amber LED warning beacons
- **Budget Reality Check:** Two genuine TF-Luna sensors alone typically cost ₹3,600–₹5,500+ in India, meaning an earlier ₹2,000–₹4,000 total budget estimate is too low unless sensors are already available.

### 7.2 Staged Validation Path
1. **Phase 1 — 1 m Tabletop Demo:** Verify MAC pairing, CRC-16 heartbeats, OLS approach vs. receding discrimination, and `SYSTEM_FAULT` unplug tests with toy vehicles.
2. **Phase 2 — 8 m Corridor Bench Test:** Test full TF-Luna range with bicycles/two-wheelers in a closed lane and log telemetry over USB Serial to FastAPI.
3. **Phase 3 — Real-Road Rural Pilot:** Replace short-range tabletop sensors with 50–80 m+ outdoor radar or long-range LiDAR, weatherproof solar enclosures, and site-specific traffic-engineering validation.
