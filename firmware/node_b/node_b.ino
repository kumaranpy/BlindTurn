/*
 * BlindTurn Roadside Unit Firmware
 *
 * Adapted from SAFE-TURN (ESP32 + TF-Luna I2C + ESP-NOW + U8g2 + Relay)
 * under the MIT License.
 *
 * BlindTurn additions:
 *   - Non-blocking ESP-NOW ISR receive + CRC-16 validated timestamped telemetry
 *   - Sliding-window OLS speed & approach-direction estimator (ignores receding/noise)
 *   - Explicit sensor quality checks (I2C failure, low flux, saturation, jumps)
 *   - Speed-aware ETA + reaction/braking warning engine on-device (offline capable)
 *   - Fail-safe fault signaling (sensor or peer link loss never implies road clear)
 *   - Optional USB Serial JSON stream for the live monitoring dashboard
 */

#include <Arduino.h>
#include <Wire.h>
#include <U8g2lib.h>
#include <TFLI2C.h>
#include <WiFi.h>
#include <esp_now.h>

#include "config.h"
#include "blindturn_core.hpp"

// ========== DISPLAY DRIVER ==========
#ifdef DISPLAY_ST7567_0X3F
U8G2_ST7567_ENH_DG128064I_F_HW_I2C u8g2(U8G2_R0, SCL_PIN, SDA_PIN, U8X8_PIN_NONE);
#else
U8G2_SSD1306_128X64_NONAME_F_HW_I2C u8g2(U8G2_R0, U8X8_PIN_NONE, SCL_PIN, SDA_PIN);
#endif

TFLI2C tflI2C;

// ========== CORE ENGINES ==========
blindturn::ApproachTracker tracker;
blindturn::WarningEngine warningEngine;
blindturn::PeerView peerView;
blindturn::WarningDecision currentDecision;

// ========== ESP-NOW SYNCHRONIZATION ==========
portMUX_TYPE rxMux = portMUX_INITIALIZER_UNLOCKED;
blindturn::EspNowPacket rxBuffer;
volatile bool rxPending = false;
volatile bool espNowSendOk = true;
uint32_t txSeq = 0;

// ========== SCHEDULERS ==========
unsigned long lastSampleMs = 0;
unsigned long lastTelemetryMs = 0;
unsigned long lastDisplayMs = 0;
bool lastApproachingState = false;
blindturn::WarningState lastWarningState = blindturn::WS_NORMAL_CAUTION;

// ========== ESP-NOW CALLBACKS (NON-BLOCKING) ==========
void onEspNowSent(const uint8_t* mac_addr, esp_now_send_status_t status) {
    (void)mac_addr;
    espNowSendOk = (status == ESP_NOW_SEND_SUCCESS);
}

void onEspNowRecv(const esp_now_recv_info_t* info, const uint8_t* data, int dataLen) {
    (void)info;
    if (dataLen != static_cast<int>(sizeof(blindturn::EspNowPacket))) {
        return;
    }
    portENTER_CRITICAL_ISR(&rxMux);
    memcpy(&rxBuffer, data, sizeof(blindturn::EspNowPacket));
    rxPending = true;
    portEXIT_CRITICAL_ISR(&rxMux);
}

// ========== HARDWARE HELPERS ==========
const char* warningStateLabel(blindturn::WarningState st) {
    switch (st) {
        case blindturn::WS_NORMAL_CAUTION:    return "NORMAL_CAUTION";
        case blindturn::WS_ONCOMING_WARNING:  return "ONCOMING_WARNING";
        case blindturn::WS_HIGH_PRIORITY_DUAL: return "HIGH_PRIORITY_DUAL";
        case blindturn::WS_SYSTEM_FAULT:      return "SYSTEM_FAULT";
        default:                              return "SYSTEM_FAULT";
    }
}

void applyRelayPattern(blindturn::RelayPattern pattern, unsigned long nowMs) {
    bool relayOn = false;
    switch (pattern) {
        case blindturn::RELAY_OFF_CAUTION:
            // Slow 0.2 Hz brief caution blip (150ms every 5s) or steady standby off
            relayOn = false;
            break;
        case blindturn::RELAY_ON_WARNING:
            relayOn = true;
            break;
        case blindturn::RELAY_FAST_STROBE:
            // Rapid 4 Hz high-priority warning strobe
            relayOn = ((nowMs / 125UL) % 2UL) == 0UL;
            break;
        case blindturn::RELAY_FAULT_BLINK:
            // Distinct 1 Hz fail-safe fault blink; never implies road clear
            relayOn = ((nowMs / 500UL) % 2UL) == 0UL;
            break;
    }
    digitalWrite(RELAY_PIN, relayOn ? RELAY_ON_LEVEL : RELAY_OFF_LEVEL);
}

void renderDisplay(const blindturn::TrackerState& local, const blindturn::WarningDecision& dec) {
    u8g2.clearBuffer();
    u8g2.setFont(u8g2_font_6x10_tf);

    char header[32];
    snprintf(header, sizeof(header), "%s | %s",
             NODE_NAME,
             dec.link_healthy ? "LINK:OK" : "LINK:LOST");
    u8g2.drawStr(0, 10, header);
    u8g2.drawHLine(0, 13, 128);

    u8g2.setFont(u8g2_font_ncenB10_tr);
    switch (dec.state) {
        case blindturn::WS_SYSTEM_FAULT:
            u8g2.drawStr(0, 29, "SYS FAULT!");
            u8g2.setFont(u8g2_font_6x10_tf);
            if (!local.sensor_healthy) {
                u8g2.drawStr(0, 44, "LOCAL LIDAR FAULT");
            } else if (!dec.link_healthy) {
                u8g2.drawStr(0, 44, "PEER LINK TIMEOUT");
            } else {
                u8g2.drawStr(0, 44, "PEER LIDAR FAULT");
            }
            u8g2.drawStr(0, 58, "PROCEED WITH CAUTION");
            break;

        case blindturn::WS_HIGH_PRIORITY_DUAL:
            u8g2.drawStr(0, 29, "DUAL TRAFFIC!");
            u8g2.setFont(u8g2_font_6x10_tf);
            char dualBuf[32];
            snprintf(dualBuf, sizeof(dualBuf), "OPP: %.1f km/h", dec.oncoming_speed_mps * 3.6f);
            u8g2.drawStr(0, 44, dualBuf);
            snprintf(dualBuf, sizeof(dualBuf), "ETA:%.1fs LEAD:%.1fs", dec.oncoming_ttc_s, dec.required_lead_time_s);
            u8g2.drawStr(0, 58, dualBuf);
            break;

        case blindturn::WS_ONCOMING_WARNING:
            u8g2.drawStr(0, 29, dec.fast_approach ? "FAST ONCOMING!" : "ONCOMING!");
            u8g2.setFont(u8g2_font_6x10_tf);
            char warnBuf[32];
            snprintf(warnBuf, sizeof(warnBuf), "SPD:%.1fkm/h %.1fm/s",
                     dec.oncoming_speed_mps * 3.6f, dec.oncoming_speed_mps);
            u8g2.drawStr(0, 44, warnBuf);
            snprintf(warnBuf, sizeof(warnBuf), "ETA:%.1fs TRG:%.1fm",
                     dec.oncoming_ttc_s, dec.dynamic_trigger_distance_m);
            u8g2.drawStr(0, 58, warnBuf);
            break;

        case blindturn::WS_NORMAL_CAUTION:
        default:
            u8g2.drawStr(0, 29, "BLIND CURVE");
            u8g2.setFont(u8g2_font_6x10_tf);
            u8g2.drawStr(0, 44, "CAUTION - SLOW DOWN");
            char localBuf[32];
            if (local.vehicle_approaching) {
                snprintf(localBuf, sizeof(localBuf), "LOCAL: %.1f km/h", local.speed_mps * 3.6f);
            } else if (local.distance_m > 0.0f) {
                snprintf(localBuf, sizeof(localBuf), "SENS: %.2fm OK", local.distance_m);
            } else {
                snprintf(localBuf, sizeof(localBuf), "SENS: CLEAR  OK");
            }
            u8g2.drawStr(0, 58, localBuf);
            break;
    }

    u8g2.sendBuffer();
}

void sendEspNowTelemetry(unsigned long nowMs, const blindturn::TrackerState& local, const blindturn::WarningDecision& dec) {
    blindturn::EspNowPacket pkt{};
    pkt.node_id = NODE_ID;
    pkt.seq_num = ++txSeq;
    pkt.timestamp_ms = static_cast<uint32_t>(nowMs);
    pkt.distance_m = local.distance_m;
    pkt.speed_mps = local.speed_mps;
    pkt.estimated_ttc_s = local.estimated_ttc_s;
    pkt.vehicle_approaching = local.vehicle_approaching ? 1 : 0;
    pkt.sensor_healthy = local.sensor_healthy ? 1 : 0;
    pkt.quality_flags = local.quality_flags;
    pkt.local_warning_state = static_cast<uint8_t>(dec.state);
    blindturn::finalizePacket(pkt);

    esp_now_send(PEER_MAC_ADDR, reinterpret_cast<const uint8_t*>(&pkt), sizeof(pkt));
}

void emitSerialJson(unsigned long nowMs, const blindturn::TrackerState& local, const blindturn::WarningDecision& dec) {
    Serial.printf(
        "{\"node_id\":\"%s\",\"ts_ms\":%lu,\"distance_m\":%.3f,\"speed_mps\":%.3f,"
        "\"ttc_s\":%.3f,\"approaching\":%s,\"sensor_healthy\":%s,\"link_healthy\":%s,"
        "\"quality_flags\":%u,\"warning_state\":\"%s\",\"fast_approach\":%s,"
        "\"required_lead_time_s\":%.2f,\"trigger_distance_m\":%.2f}\n",
        (NODE_ID == 0 ? "node_a" : "node_b"),
        nowMs,
        local.distance_m,
        local.speed_mps,
        local.estimated_ttc_s,
        local.vehicle_approaching ? "true" : "false",
        local.sensor_healthy ? "true" : "false",
        dec.link_healthy ? "true" : "false",
        static_cast<unsigned int>(local.quality_flags),
        warningStateLabel(dec.state),
        dec.fast_approach ? "true" : "false",
        dec.required_lead_time_s,
        dec.dynamic_trigger_distance_m);
}

// ========== SETUP ==========
void setup() {
    Serial.begin(115200);
    pinMode(RELAY_PIN, OUTPUT);
    digitalWrite(RELAY_PIN, RELAY_OFF_LEVEL);

    Wire.begin(SDA_PIN, SCL_PIN);
    Wire.setTimeOut(25);

#ifdef DISPLAY_ST7567_0X3F
    u8g2.setI2CAddress(0x3F << 1);
#else
    u8g2.setI2CAddress(0x3C << 1);
#endif
    u8g2.begin();
    u8g2.clearBuffer();
    u8g2.setFont(u8g2_font_6x10_tf);
    u8g2.drawStr(0, 20, "BLINDTURN INIT...");
    u8g2.drawStr(0, 36, NODE_NAME);
    u8g2.sendBuffer();

    blindturn::TrackerConfig tCfg;
    tCfg.max_sensor_range_m = CFG_MAX_SENSOR_RANGE_M;
    tCfg.sensor_offset_to_curve_m = CFG_SENSOR_OFFSET_CURVE_M;
    tCfg.min_approach_speed_mps = CFG_MIN_APPROACH_SPEED_MPS;
    tCfg.max_plausible_speed_mps = CFG_MAX_PLAUSIBLE_SPEED_MPS;
    tracker.configure(tCfg);

    blindturn::WarningConfig wCfg;
    wCfg.sensor_range_m = CFG_MAX_SENSOR_RANGE_M;
    wCfg.sensor_offset_to_curve_m = CFG_SENSOR_OFFSET_CURVE_M;
    wCfg.reaction_time_s = CFG_REACTION_TIME_S;
    wCfg.brake_decel_mps2 = CFG_BRAKE_DECEL_MPS2;
    wCfg.safety_buffer_s = CFG_SAFETY_BUFFER_S;
    wCfg.nominal_opposite_speed_mps = CFG_NOMINAL_OPP_SPEED_MPS;
    wCfg.fast_approach_speed_mps = CFG_FAST_APPROACH_MPS;
    wCfg.min_warning_hold_s = CFG_MIN_WARNING_HOLD_S;
    wCfg.max_warning_hold_s = CFG_MAX_WARNING_HOLD_S;
    wCfg.clearance_hold_s = CFG_CLEARANCE_HOLD_S;
    wCfg.link_timeout_ms = LINK_TIMEOUT_MS;
    warningEngine.configure(wCfg);

    WiFi.mode(WIFI_STA);
    WiFi.setChannel(ESPNOW_CHANNEL);
    Serial.print("Local MAC: ");
    Serial.println(WiFi.macAddress());

    if (esp_now_init() != ESP_OK) {
        Serial.println("{\"event\":\"esp_now_init_failed\"}");
    } else {
        esp_now_register_send_cb(onEspNowSent);
        esp_now_register_recv_cb(onEspNowRecv);

        esp_now_peer_info_t peerInfo{};
        memcpy(peerInfo.peer_addr, PEER_MAC_ADDR, 6);
        peerInfo.channel = ESPNOW_CHANNEL;
        peerInfo.encrypt = false;
        if (esp_now_add_peer(&peerInfo) != ESP_OK) {
            Serial.println("{\"event\":\"esp_now_add_peer_failed\"}");
        }
    }

    lastSampleMs = millis();
    lastTelemetryMs = lastSampleMs;
    lastDisplayMs = lastSampleMs;
}

// ========== MAIN LOOP (NON-BLOCKING) ==========
void loop() {
    const unsigned long nowMs = millis();

    // 1. Drain any pending ESP-NOW packet received in ISR context
    if (rxPending) {
        blindturn::EspNowPacket pkt{};
        portENTER_CRITICAL(&rxMux);
        pkt = rxBuffer;
        rxPending = false;
        portEXIT_CRITICAL(&rxMux);

        if (blindturn::validatePacket(pkt) && pkt.node_id != NODE_ID) {
            peerView.seen = true;
            peerView.last_rx_ms = static_cast<uint32_t>(nowMs);
            peerView.distance_m = pkt.distance_m;
            peerView.speed_mps = pkt.speed_mps;
            peerView.estimated_ttc_s = pkt.estimated_ttc_s;
            peerView.vehicle_approaching = (pkt.vehicle_approaching != 0);
            peerView.sensor_healthy = (pkt.sensor_healthy != 0);
            peerView.quality_flags = pkt.quality_flags;
        }
    }

    // 2. Sample TF-Luna at fixed 20 Hz cadence and run local warning engine
    if (nowMs - lastSampleMs >= SAMPLE_INTERVAL_MS) {
        lastSampleMs = nowMs;

        int16_t distCm = 0;
        int16_t flux = 0;
        int16_t temp = 0;
        const bool i2cOk = tflI2C.getData(distCm, flux, temp, LIDAR_I2C_ADDR);

        const blindturn::TrackerState& local =
            tracker.update(static_cast<uint32_t>(nowMs), i2cOk, distCm, flux);

        currentDecision =
            warningEngine.evaluate(static_cast<uint32_t>(nowMs), local, peerView);

        const bool stateChanged =
            (local.vehicle_approaching != lastApproachingState) ||
            (currentDecision.state != lastWarningState);

        if (stateChanged || (nowMs - lastTelemetryMs >= TELEMETRY_INTERVAL_MS)) {
            lastTelemetryMs = nowMs;
            sendEspNowTelemetry(nowMs, local, currentDecision);
            emitSerialJson(nowMs, local, currentDecision);
        }

        lastApproachingState = local.vehicle_approaching;
        lastWarningState = currentDecision.state;
    }

    // 3. Drive relay pattern continuously without blocking
    applyRelayPattern(currentDecision.relay_pattern, nowMs);

    // 4. Refresh OLED/LCD display periodically
    if (nowMs - lastDisplayMs >= DISPLAY_REFRESH_MS) {
        lastDisplayMs = nowMs;
        renderDisplay(tracker.state(), currentDecision);
    }
}
