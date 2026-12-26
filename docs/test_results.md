# BlindTurn Evaluation & Comparison Results

All numbers below were generated directly by running `simulation/compare_strategies.py` (using deterministic seeded sensor traces from `simulation/vehicle_generator.py`) through both warning strategies:

1. **Baseline (Fixed-Distance 3 s Model):** Unfiltered `|d - d_prev| / dt` speed estimate, fixed trigger distance (`baseline_trigger_distance_m`), fixed `3.0 s` warning duration, no direction/flux/jump filtering, and no fault state.
2. **BlindTurn (Speed-aware model):** Sliding-window OLS approach velocity (`ApproachTracker`), explicit reading quality validation (`I2C_FAIL`, `LOW_FLUX`, `SATURATED_FLUX`, `IMPLAUSIBLE_JUMP`, `OUT_OF_RANGE`), dynamic trigger horizon based on estimated arrival time + driver reaction time + braking distance, adaptive clearance hold, dual-approach priority escalation, and fail-safe `SYSTEM_FAULT` signaling.

Reproduce these exact figures at any time with:

```bash
python -m simulation.compare_strategies --profile rural_road
python -m simulation.compare_strategies --profile tfluna_corridor
python -m simulation.compare_strategies --profile tabletop_1m
```

---

## 1. Summary Comparison Across Road Profiles

### Profile A: `rural_road` (60 m Sensor Coverage, 20 m Baseline Fixed Trigger, 2.5 s Required Lead Time)

| Metric | Baseline (Fixed 3 s) | BlindTurn (Speed-Aware) |
| --- | --- | --- |
| Approaching vehicles evaluated | 10 | 10 |
| Timely warnings (`lead >= 2.5 s`) | **2 / 10 (20.0%)** | **9 / 10 (90.0%)** |
| Missed / late detections | 8 | 1 |
| False alert episodes | 6 | 0 |
| Unnecessary alert duration | 17.75 s | 0.0 s |
| Silent fault exposure (`fault active` while sign dark) | 26.6 s | 2.1 s |
| Mean warning lead time | 2.553 s | 4.263 s |
| Min / Max lead time | 0.726 s / 7.775 s | 1.726 s / 5.443 s |

### Profile B: `tfluna_corridor` (8 m Hardware TF-Luna Range, 3.5 m Baseline Trigger, 1.4 s Required Lead Time)

| Metric | Baseline (Fixed 3 s) | BlindTurn (Speed-Aware) |
| --- | --- | --- |
| Timely warnings (`lead >= 1.4 s`) | **4 / 10 (40.0%)** | **8 / 10 (80.0%)** |
| Missed / late detections | 6 | 2 |
| False alert episodes | 9 | 0 |
| Unnecessary alert duration | 20.7 s | 0.0 s |
| Silent fault exposure | 26.6 s | 2.1 s |
| Mean warning lead time | 1.595 s | 1.986 s |

### Profile C: `tabletop_1m` (1 m Tabletop Bench Scale, 1.0 m Baseline Trigger, 0.8 s Required Lead Time)

| Metric | Baseline (Fixed 3 s) | BlindTurn (Speed-Aware) |
| --- | --- | --- |
| Timely warnings (`lead >= 0.8 s`) | **8 / 10 (80.0%)** | **9 / 10 (90.0%)** |
| Missed / late detections | 2 | 1 |
| False alert episodes | 11 | 0 |
| Unnecessary alert duration | 30.1 s | 0.0 s |
| Silent fault exposure | 26.6 s | 2.1 s |
| Mean warning lead time | 2.667 s | 1.496 s |

---

## 2. Per-Scenario Breakdown (`rural_road`)

| Scenario | Req Lead | Baseline Lead | BlindTurn Lead | Missed (Base / BT) | False Alerts (Base / BT) | Silent Fault (Base / BT) | Key Finding |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `moderate_two_wheeler` (~38 km/h) | 2.5 s | 2.318 s | **5.018 s** | 1 / 0 | 0 / 0 | 0.0 s / 0.0 s | BlindTurn provides +2.70 s extra warning time. |
| `fast_motorcycle` (72 km/h) | 2.5 s | 1.240 s | **3.040 s** | 1 / 0 | 0 / 0 | 0.0 s / 0.0 s | Baseline fixed 20 m trigger is too late; BlindTurn triggers at outer sensor edge. |
| `extreme_speed_limit` (122 km/h) | 2.5 s | 0.726 s | **1.726 s** | 1 / **1** | 1 / 0 | 0.0 s / 0.0 s | **Failure case:** 60 m range divided by 34 m/s gives only ~1.76 s physical transit time. |
| `slow_tractor` (11.5 km/h) | 2.5 s | 7.775 s | **5.175 s** | 0 / 0 | 1 / 0 | 0.0 s / 0.0 s | Baseline triggers 7.8 s early (1.35 s unnecessary); BlindTurn waits until 5.2 s needed. |
| `dual_opposite_approach` | 2.5 s | 1.771 s, 1.962 s | **4.321 s, 4.762 s** | 2 / 0 | 0 / 0 | 0.0 s / 0.0 s | BlindTurn escalates both signs to `HIGH_PRIORITY_DUAL` strobe. |
| `receding_and_noise` | 2.5 s | N/A | N/A | 0 / 0 | 3 / **0** | 0.0 s / 0.0 s | Baseline false-triggers for 10.85 s on departing traffic and spikes; BlindTurn rejects all. |
| `stopped_before_curve` | 2.5 s | N/A | N/A | 0 / 0 | 1 / **0** | 0.0 s / 0.0 s | Baseline triggers 5.40 s needlessly on parked/slow vehicle outside BlindTurn trigger zone. |
| `sensor_i2c_fault` | 2.5 s | `None` | **5.443 s** (Fault) | 1 / 0 | 0 / 0 | 13.7 s / **0.5 s** | Baseline stays dark (implies clear road); BlindTurn raises `SYSTEM_FAULT` in 300 ms. |
| `espnow_link_outage` | 2.5 s | `None` | **4.615 s** (Fault) | 1 / 0 | 0 / 0 | 12.9 s / **1.6 s** | Baseline misses oncoming car silently; BlindTurn raises `SYSTEM_FAULT` after 0.8 s timeout. |
| `platoon_back_to_back` | 2.5 s | 2.589 s, 2.045 s | **4.889 s, 3.645 s** | 1 / 0 | 0 / 0 | 0.0 s / 0.0 s | Baseline misses timely warning on fast trailing car; BlindTurn protects both. |

---

## 3. Observed Limitations & Honest Failure Cases

1. **Physical Sensor Horizon Failure (`extreme_speed_limit`):**
   At 122 km/h (34 m/s) within a 60 m detection zone, the vehicle physically crosses the entire covered approach in `1.76 s`. After 3-sample velocity confirmation, BlindTurn triggers at `1.726 s` prior to curve entry — substantially better than Baseline's `0.726 s`, yet still below the `2.5 s` minimum adequate reaction-plus-braking lead time. On `tfluna_corridor` (8 m range), both `fast_motorcycle` (`1.216 s < 1.4 s`) and `extreme_speed_limit` (`0.653 s < 1.4 s`) miss the target lead time for the exact same physical reason.
2. **Velocity Confirmation vs. Raw Latency Trade-off (`tabletop_1m`):**
   Because BlindTurn requires 3+ consecutive coherent samples (~150–200 ms at 20 Hz) to fit OLS velocity and reject 1-frame spikes, on a tiny `1.0 m` tabletop zone with an extreme-speed toy car, raw 2-sample Baseline fires 150 ms earlier (`0.80 s` vs `0.65 s`) — at the cost of **11 false alerts (30.1 s)** on receding motion, spikes, and stationary/slow targets, whereas BlindTurn has **0 false alerts**.
3. **Fault Detection Window (`2.1 s` across two fault scenarios):**
   BlindTurn avoids flickering into `SYSTEM_FAULT` on a single dropped I2C read or single RF packet loss by requiring 6 consecutive bad reads (`0.3 s`) for `I2C_FAIL` and `0.8 s` without a heartbeat for `LINK_TIMEOUT`. This leaves a brief bounded detection window (`0.5 s` in `sensor_i2c_fault` and `1.6 s` across both nodes in `espnow_link_outage`) compared to `13.7 s` and `12.9 s` of completely silent failure in Baseline.
4. **1-Metre Tabletop Hardware Boundary:**
   The 1 m TF-Luna configuration is strictly a controlled bench demonstration. A real-road pilot requires longer-range sensing (50–80 m), site-specific sight-distance geometry, weatherproofing, and traffic-engineering validation.
