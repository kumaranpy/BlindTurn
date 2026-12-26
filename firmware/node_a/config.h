#pragma once

// ============================================================================
// BlindTurn Node A Configuration (Approach A roadside unit)
// Hardware baseline adapted from SAFE-TURN (ESP32 + TF-Luna I2C + Relay + OLED)
// ============================================================================

#define NODE_ID 0
#define NODE_NAME "NODE A"

// Peer ESP32 MAC address (Node B). Replace with your second ESP32's WiFi.macAddress().
// Default placeholder inherited from SAFE-TURN reference device2 MAC:
static const uint8_t PEER_MAC_ADDR[6] = {0xF4, 0x65, 0x0B, 0x48, 0x85, 0xB0};

// I2C Bus & Sensor Hardware
#define SDA_PIN 21
#define SCL_PIN 22
#define LIDAR_I2C_ADDR 0x10

// Display Selection: uncomment ONE matching your 128x64 I2C display
#define DISPLAY_SSD1306_0X3C
// #define DISPLAY_ST7567_0X3F  // SAFE-TURN reference ST7567 LCD @ 0x3F

// Relay / Amber Warning Light Control
#define RELAY_PIN 5
#define RELAY_ON_LEVEL HIGH
#define RELAY_OFF_LEVEL LOW

// ESP-NOW Radio & Timing
#define ESPNOW_CHANNEL 1
#define SAMPLE_INTERVAL_MS 50       // 20 Hz LiDAR polling
#define TELEMETRY_INTERVAL_MS 200   // 5 Hz heartbeat & USB Serial JSON output
#define DISPLAY_REFRESH_MS 150
#define LINK_TIMEOUT_MS 800

// Operating Profile:
//   0 = Tabletop 1m Demo (matches SAFE-TURN 1m bench range with toy vehicles)
//   1 = Corridor / Bench 8m (full TF-Luna indoor range)
#define BLINDTURN_PROFILE_TABLETOP 0

#if BLINDTURN_PROFILE_TABLETOP == 1
  #define CFG_MAX_SENSOR_RANGE_M       1.0f
  #define CFG_SENSOR_OFFSET_CURVE_M    0.0f
  #define CFG_MIN_APPROACH_SPEED_MPS   0.12f
  #define CFG_MAX_PLAUSIBLE_SPEED_MPS  4.0f
  #define CFG_REACTION_TIME_S          0.5f
  #define CFG_BRAKE_DECEL_MPS2         0.8f
  #define CFG_SAFETY_BUFFER_S          0.3f
  #define CFG_NOMINAL_OPP_SPEED_MPS    0.4f
  #define CFG_FAST_APPROACH_MPS        0.55f
  #define CFG_MIN_WARNING_HOLD_S       1.0f
  #define CFG_MAX_WARNING_HOLD_S       6.0f
  #define CFG_CLEARANCE_HOLD_S         0.8f
#else
  #define CFG_MAX_SENSOR_RANGE_M       8.0f
  #define CFG_SENSOR_OFFSET_CURVE_M    2.0f
  #define CFG_MIN_APPROACH_SPEED_MPS   0.40f
  #define CFG_MAX_PLAUSIBLE_SPEED_MPS  25.0f
  #define CFG_REACTION_TIME_S          1.0f
  #define CFG_BRAKE_DECEL_MPS2         3.5f
  #define CFG_SAFETY_BUFFER_S          0.6f
  #define CFG_NOMINAL_OPP_SPEED_MPS    4.0f
  #define CFG_FAST_APPROACH_MPS        6.0f
  #define CFG_MIN_WARNING_HOLD_S       1.5f
  #define CFG_MAX_WARNING_HOLD_S       10.0f
  #define CFG_CLEARANCE_HOLD_S         1.2f
#endif
