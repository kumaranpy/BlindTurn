# BlindTurn Hardware Wiring, BOM & Tabletop Setup Guide

BlindTurn reuses the baseline two-node hardware architecture from **SAFE-TURN** (`SAFE-TURN-main/device1/device1.ino`, `device2/device2.ino`, `docs/schematic-diagram.png`, and `docs/wiring-diagram.png`) and replaces the blocking threshold firmware with a speed-aware, fail-safe ESP32 warning engine.

---

## 1. Bill of Materials (BOM) & Cost Realism Check

| Qty | Component | Role in BlindTurn | Notes / Budget Check |
| --- | --- | --- | --- |
| 2 | ESP32 DevKit (30/38-pin) | Roadside compute + ESP-NOW peer radio | Node A (Approach A) and Node B (Approach B) |
| 2 | Benewake TF-Luna LiDAR | Distance & flux sensing over I2C (`0x10`) | **Budget warning:** Two genuine TF-Luna units typically cost ₹3,600–₹5,500+ total in India (~₹1,800–₹2,800 each), so an earlier ₹2,000–₹4,000 total project budget is likely too low unless components are already on hand. Verify unit pricing before purchasing. |
| 2 | 128×64 I2C Display (OLED SSD1306 `0x3C` or ST7567 LCD `0x3F`) | Displays oncoming speed, ETA, link & fault status | BlindTurn defaults to `DISPLAY_SSD1306_0X3C` (`0x3C`). Uncomment `DISPLAY_ST7567_0X3F` in `config.h` if using SAFE-TURN's ST7567 display. |
| 2 | 1-Channel 5V Relay Module (`SRD-05VDC-SL-C`) | Switches roadside amber warning beacon / LED strip | Driven by `GPIO 5` (`RELAY_ON_LEVEL HIGH` by default; check whether your relay board is active-HIGH or active-LOW). |
| 2 | Amber Warning LEDs / 12V Amber LED Strip | Roadside driver warning signal | Use 220 Ω current-limiting resistors for 5V discrete LEDs, or a 12V supply switched through Relay `COM`/`NO` for LED strips. |
| 2 | Breadboards + Male/Female Jumper Wires | Bench prototyping & I2C bus sharing | Keep I2C wires short (< 20 cm) for clean 100–400 kHz signal integrity. |
| 2 | 5V USB Power Supplies / Power Banks | Independent power per roadside node | Allows completely wireless ESP-NOW testing between Node A and Node B without a shared USB hub. |
| 1 set | Cardboard / Foam Board + Toy Vehicles | Curved-road tabletop demo track | Construct an obstructed hairpin/L-bend where Node A and Node B lack direct line of sight. |

---

## 2. Per-Node Pinout (Identical for Node A & Node B)

Both `firmware/node_a` and `firmware/node_b` use identical wiring, matching SAFE-TURN's GPIO assignment:

| Peripheral | Pin | ESP32 Pin | Notes |
| --- | --- | --- | --- |
| **TF-Luna LiDAR** | Pin 1 (`+5V`) | `5V` / `VIN` | TF-Luna requires 3.7–5.2 V supply |
| **TF-Luna LiDAR** | Pin 2 (`RXD / SDA`) | `GPIO 21` (`SDA`) | Shared I2C bus (`0x10`) |
| **TF-Luna LiDAR** | Pin 3 (`TXD / SCL`) | `GPIO 22` (`SCL`) | Shared I2C bus (`0x10`) |
| **TF-Luna LiDAR** | Pin 4 (`GND`) | `GND` | Common ground |
| **TF-Luna LiDAR** | Pin 5 (`CFG-IN`) | `GND` | **Critical:** Pulling Pin 5 to `GND` puts TF-Luna into I2C mode (`0x10`). Leaving it floating selects UART mode and `TFLI2C` will fail! |
| **TF-Luna LiDAR** | Pin 6 (`MUX-OUT`) | Unconnected | Leave floating |
| **128×64 I2C Display** | `VCC` / `VDD` | `3V3` (or `5V` if board has LDO) | Check silkscreen on your OLED module before connecting to `5V` |
| **128×64 I2C Display** | `GND` | `GND` | Common ground |
| **128×64 I2C Display** | `SDA` | `GPIO 21` (`SDA`) | Address `0x3C` (SSD1306) or `0x3F` (ST7567) |
| **128×64 I2C Display** | `SCL` | `GPIO 22` (`SCL`) | Shared with TF-Luna (`0x10` ≠ `0x3C`/`0x3F`, no address conflict) |
| **5V Relay Module** | `DC+` / `VCC` | `5V` / `VIN` | Relay coil needs 5 V |
| **5V Relay Module** | `DC-` / `GND` | `GND` | Common ground |
| **5V Relay Module** | `IN` | `GPIO 5` | Controlled by `RELAY_PIN` |
| **Amber Warning Light** | `+` / `-` | Relay `NO` & `COM` + LED Supply | Wire external LED supply `+` → `COM`, `NO` → LED `+`, LED `-` → external supply `-` |

> **I2C Pull-Up Note:** Many ESP32 dev boards + TF-Luna + OLED breakouts already include pull-up resistors on `SDA`/`SCL`. If you see `I2C_FAIL` errors at 400 kHz, add 4.7 kΩ pull-ups to `3.3V` or keep `Wire.begin(21, 22)` at standard 100 kHz.

---

## 3. Flashing & Pairing ESP-NOW MAC Addresses

1. Flash `firmware/node_a/node_a.ino` onto Board A and `firmware/node_b/node_b.ino` onto Board B via Arduino IDE (with `TFLI2C` and `U8g2` libraries installed) or PlatformIO (`firmware/platformio.ini`).
2. Open the Serial Monitor at **115200 baud** on each board to read its printed `Local MAC: XX:XX:XX:XX:XX:XX`.
3. Update `PEER_MAC_ADDR` in:
   - `firmware/node_a/config.h` with **Node B's** MAC address
   - `firmware/node_b/config.h` with **Node A's** MAC address
4. Set `#define BLINDTURN_PROFILE_TABLETOP 1` in both `config.h` files when running a **1 m tabletop demo** with toy cars, or `0` for an **8 m indoor corridor test**.
5. Re-flash both boards. Once powered, the OLED shows `LINK:OK` when heartbeats arrive over ESP-NOW and immediately switches to `SYS FAULT! / PEER LINK TIMEOUT` if you unplug one board.

---

## 4. Tabletop Limitation & Real-Road Pilot Requirements

- **1-metre detection zone limitation:** SAFE-TURN's default 1 m range works only for tabletop toy-car demonstrations (where speeds are ~0.2–0.8 m/s). At real rural road speeds (40–70 km/h = 11.1–19.4 m/s), a vehicle crosses 1 m in **50–90 milliseconds**, leaving zero physical time for human perception-reaction (1.5 s) or braking.
- **Real-road pilot requirements:** Before roadside deployment, replace the 1 m tabletop geometry with longer-range sensing (50–80 m radar or long-range outdoor LiDAR), site-specific sight-distance survey, IP65 weatherproof enclosures, solar battery sizing, and local traffic-engineering validation.
