#pragma once

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstring>

namespace blindturn {

constexpr uint16_t PACKET_MAGIC = 0x4254;  // "BT"
constexpr uint8_t PROTOCOL_VERSION = 1;
constexpr uint8_t MAX_WINDOW_SAMPLES = 12;

enum QualityFlag : uint16_t {
    QF_OK = 0,
    QF_I2C_FAIL = 1 << 0,
    QF_OUT_OF_RANGE = 1 << 1,
    QF_LOW_FLUX = 1 << 2,
    QF_SATURATED_FLUX = 1 << 3,
    QF_IMPLAUSIBLE_JUMP = 1 << 4,
    QF_STALE_DATA = 1 << 5,
    QF_LINK_TIMEOUT = 1 << 6,
    QF_PEER_SENSOR_FAULT = 1 << 7,
};

enum WarningState : uint8_t {
    WS_NORMAL_CAUTION = 0,
    WS_ONCOMING_WARNING = 1,
    WS_HIGH_PRIORITY_DUAL = 2,
    WS_SYSTEM_FAULT = 3,
};

enum RelayPattern : uint8_t {
    RELAY_OFF_CAUTION = 0,     // Normal caution (idle standby / slow heartbeat pulse)
    RELAY_ON_WARNING = 1,      // Solid ON for oncoming warning
    RELAY_FAST_STROBE = 2,     // Rapid pulse for high-priority dual approach / fast threat
    RELAY_FAULT_BLINK = 3,     // Distinct 1 Hz fail-safe fault blink; never implies road clear
};

#pragma pack(push, 1)
struct EspNowPacket {
    uint16_t magic;
    uint8_t version;
    uint8_t node_id;            // 0 = Node A, 1 = Node B
    uint32_t seq_num;
    uint32_t timestamp_ms;
    float distance_m;           // -1.0f if no target / invalid
    float speed_mps;            // Positive approaching speed (m/s)
    float estimated_ttc_s;      // -1.0f if not approaching
    uint8_t vehicle_approaching;
    uint8_t sensor_healthy;
    uint16_t quality_flags;
    uint8_t local_warning_state;
    uint8_t reserved;
    uint16_t crc16;
};
#pragma pack(pop)

inline uint16_t computeCrc16(const uint8_t* data, size_t len) {
    uint16_t crc = 0xFFFF;
    for (size_t i = 0; i < len; ++i) {
        crc ^= static_cast<uint16_t>(data[i]) << 8;
        for (int b = 0; b < 8; ++b) {
            if (crc & 0x8000) {
                crc = static_cast<uint16_t>((crc << 1) ^ 0x1021);
            } else {
                crc = static_cast<uint16_t>(crc << 1);
            }
        }
    }
    return crc;
}

inline void finalizePacket(EspNowPacket& pkt) {
    pkt.magic = PACKET_MAGIC;
    pkt.version = PROTOCOL_VERSION;
    pkt.reserved = 0;
    pkt.crc16 = computeCrc16(reinterpret_cast<const uint8_t*>(&pkt), sizeof(EspNowPacket) - sizeof(pkt.crc16));
}

inline bool validatePacket(const EspNowPacket& pkt) {
    if (pkt.magic != PACKET_MAGIC || pkt.version != PROTOCOL_VERSION || pkt.node_id > 1) {
        return false;
    }
    const uint16_t expected =
        computeCrc16(reinterpret_cast<const uint8_t*>(&pkt), sizeof(EspNowPacket) - sizeof(pkt.crc16));
    return pkt.crc16 == expected;
}

struct TrackerConfig {
    float min_distance_m = 0.05f;
    float max_sensor_range_m = 1.0f;
    float sensor_offset_to_curve_m = 0.0f;
    uint16_t min_flux = 100;
    uint16_t max_flux = 65000;
    float max_plausible_speed_mps = 4.0f;     // Tabletop default; 45.0f for road scale
    float min_approach_speed_mps = 0.12f;     // Tabletop default; 0.8f for road scale
    uint8_t window_size = 6;
    uint8_t min_valid_samples = 3;
    uint8_t min_approach_confirm_count = 2;
    uint8_t max_consecutive_bad_reads = 6;
};

struct SamplePoint {
    uint32_t timestamp_ms = 0;
    float distance_m = 0.0f;
};

struct TrackerState {
    float distance_m = -1.0f;
    float speed_mps = 0.0f;
    float estimated_ttc_s = -1.0f;
    bool vehicle_approaching = false;
    bool sensor_healthy = true;
    uint16_t quality_flags = QF_OK;
    uint32_t last_valid_ms = 0;
    uint32_t rejected_readings = 0;
    uint32_t total_readings = 0;
};

class ApproachTracker {
public:
    explicit ApproachTracker(const TrackerConfig& cfg = TrackerConfig{}) : cfg_(cfg) {}

    void configure(const TrackerConfig& cfg) {
        cfg_ = cfg;
        reset();
    }

    void reset() {
        count_ = 0;
        consecutive_bad_ = 0;
        confirm_count_ = 0;
        has_pending_jump_ = false;
        pending_jump_ = SamplePoint{};
        state_ = TrackerState{};
    }

    const TrackerState& update(uint32_t now_ms, bool i2c_ok, int16_t distance_cm, int16_t flux) {
        state_.total_readings++;
        uint16_t flags = QF_OK;

        if (!i2c_ok) {
            flags |= QF_I2C_FAIL;
        }
        if (i2c_ok && flux >= 0 && static_cast<uint16_t>(flux) > cfg_.max_flux) {
            flags |= QF_SATURATED_FLUX;
        }

        const float dist_m = static_cast<float>(distance_cm) / 100.0f;
        // TF-Luna often reports distance_cm == 0 and low flux when aimed at open space beyond range.
        const bool out_of_range = (distance_cm <= 0) || (dist_m < cfg_.min_distance_m) ||
                                  (dist_m > cfg_.max_sensor_range_m);

        if (i2c_ok && flux >= 0 && static_cast<uint16_t>(flux) < cfg_.min_flux) {
            flags |= QF_LOW_FLUX;
        }
        if (i2c_ok && out_of_range) {
            flags |= QF_OUT_OF_RANGE;
        }

        // Hard fault conditions: I2C failure or saturated flux
        if (!i2c_ok || (flags & QF_SATURATED_FLUX)) {
            consecutive_bad_++;
            state_.rejected_readings++;
            state_.quality_flags = flags;
            if (consecutive_bad_ >= cfg_.max_consecutive_bad_reads) {
                state_.sensor_healthy = false;
                state_.vehicle_approaching = false;
                state_.speed_mps = 0.0f;
                state_.estimated_ttc_s = -1.0f;
            }
            return state_;
        }

        // Soft no-target condition (clear road / out of detection zone or weak stray return)
        if (out_of_range || (flags & QF_LOW_FLUX)) {
            consecutive_bad_ = 0;
            state_.sensor_healthy = true;
            state_.quality_flags = flags;
            if (flags & QF_LOW_FLUX) {
                state_.rejected_readings++;
            }
            // If road is clear, decay any active track cleanly
            clearTrack();
            state_.distance_m = out_of_range ? -1.0f : dist_m;
            return state_;
        }

        // Valid physical return inside detection range
        consecutive_bad_ = 0;
        state_.sensor_healthy = true;

        // Check continuity against latest accepted sample to reject 1-frame spikes
        // while allowing legitimate sudden entry of a vehicle in front of a background wall.
        if (count_ > 0) {
            const SamplePoint& last = window_[count_ - 1];
            const float dt_s = static_cast<float>(now_ms - last.timestamp_ms) / 1000.0f;
            const float max_step_m = std::max(0.15f, cfg_.max_plausible_speed_mps * std::max(dt_s, 0.05f) * 1.5f);
            const float delta_m = std::fabs(dist_m - last.distance_m);

            if (delta_m > max_step_m) {
                if (has_pending_jump_) {
                    const float dt_pending_s = static_cast<float>(now_ms - pending_jump_.timestamp_ms) / 1000.0f;
                    const float pending_max_step =
                        std::max(0.15f, cfg_.max_plausible_speed_mps * std::max(dt_pending_s, 0.05f) * 1.5f);
                    if (std::fabs(dist_m - pending_jump_.distance_m) <= pending_max_step) {
                        // Two consecutive coherent samples at new target range: re-anchor track!
                        count_ = 0;
                        confirm_count_ = 0;
                        pushSample(pending_jump_);
                        has_pending_jump_ = false;
                    } else {
                        // Still erratic; update pending candidate and flag jump
                        pending_jump_ = SamplePoint{now_ms, dist_m};
                        state_.rejected_readings++;
                        state_.quality_flags = flags | QF_IMPLAUSIBLE_JUMP;
                        return state_;
                    }
                } else {
                    has_pending_jump_ = true;
                    pending_jump_ = SamplePoint{now_ms, dist_m};
                    state_.rejected_readings++;
                    state_.quality_flags = flags | QF_IMPLAUSIBLE_JUMP;
                    return state_;
                }
            } else {
                has_pending_jump_ = false;
            }
        }

        pushSample(SamplePoint{now_ms, dist_m});
        state_.distance_m = dist_m;
        state_.last_valid_ms = now_ms;
        state_.quality_flags = flags;

        computeApproachMetrics();
        return state_;
    }

    const TrackerState& state() const { return state_; }

private:
    void clearTrack() {
        count_ = 0;
        confirm_count_ = 0;
        has_pending_jump_ = false;
        state_.speed_mps = 0.0f;
        state_.estimated_ttc_s = -1.0f;
        state_.vehicle_approaching = false;
    }

    void pushSample(const SamplePoint& sample) {
        const uint8_t cap = std::min<uint8_t>(cfg_.window_size, MAX_WINDOW_SAMPLES);
        if (count_ < cap) {
            window_[count_++] = sample;
        } else {
            for (uint8_t i = 1; i < cap; ++i) {
                window_[i - 1] = window_[i];
            }
            window_[cap - 1] = sample;
        }
    }

    void computeApproachMetrics() {
        if (count_ < cfg_.min_valid_samples) {
            state_.speed_mps = 0.0f;
            state_.estimated_ttc_s = -1.0f;
            state_.vehicle_approaching = false;
            return;
        }

        // Ordinary least squares slope of distance(t) over the recent window.
        // Positive approaching velocity means distance is decreasing: v = -d(distance)/dt.
        const uint32_t t0 = window_[0].timestamp_ms;
        double sum_t = 0.0;
        double sum_d = 0.0;
        for (uint8_t i = 0; i < count_; ++i) {
            const double t = static_cast<double>(window_[i].timestamp_ms - t0) / 1000.0;
            sum_t += t;
            sum_d += static_cast<double>(window_[i].distance_m);
        }
        const double n = static_cast<double>(count_);
        const double mean_t = sum_t / n;
        const double mean_d = sum_d / n;

        double num = 0.0;
        double den = 0.0;
        for (uint8_t i = 0; i < count_; ++i) {
            const double dt = (static_cast<double>(window_[i].timestamp_ms - t0) / 1000.0) - mean_t;
            const double dd = static_cast<double>(window_[i].distance_m) - mean_d;
            num += dt * dd;
            den += dt * dt;
        }

        if (den <= 1e-6) {
            state_.speed_mps = 0.0f;
            state_.estimated_ttc_s = -1.0f;
            state_.vehicle_approaching = false;
            return;
        }

        const double slope = num / den;
        const float closing_speed = static_cast<float>(-slope);

        if (closing_speed >= cfg_.min_approach_speed_mps && closing_speed <= cfg_.max_plausible_speed_mps) {
            if (confirm_count_ < 255) {
                confirm_count_++;
            }
            state_.speed_mps = closing_speed;
            if (confirm_count_ >= cfg_.min_approach_confirm_count) {
                state_.vehicle_approaching = true;
                const float dist_to_curve = std::max(0.0f, state_.distance_m + cfg_.sensor_offset_to_curve_m);
                state_.estimated_ttc_s = dist_to_curve / std::max(closing_speed, 0.05f);
            } else {
                state_.vehicle_approaching = false;
                state_.estimated_ttc_s = -1.0f;
            }
        } else {
            confirm_count_ = 0;
            state_.vehicle_approaching = false;
            state_.speed_mps = (closing_speed > 0.0f && closing_speed <= cfg_.max_plausible_speed_mps)
                                   ? closing_speed
                                   : 0.0f;
            state_.estimated_ttc_s = -1.0f;
        }
    }

    TrackerConfig cfg_;
    SamplePoint window_[MAX_WINDOW_SAMPLES]{};
    uint8_t count_ = 0;
    uint8_t consecutive_bad_ = 0;
    uint8_t confirm_count_ = 0;
    bool has_pending_jump_ = false;
    SamplePoint pending_jump_{};
    TrackerState state_{};
};

struct WarningConfig {
    float sensor_range_m = 1.0f;
    float sensor_offset_to_curve_m = 0.0f;
    float reaction_time_s = 0.5f;
    float brake_decel_mps2 = 0.8f;
    float safety_buffer_s = 0.3f;
    float nominal_opposite_speed_mps = 0.4f;
    float fast_approach_speed_mps = 0.55f;
    float min_warning_hold_s = 1.0f;
    float max_warning_hold_s = 6.0f;
    float clearance_hold_s = 0.8f;
    uint32_t link_timeout_ms = 1200;
};

struct PeerView {
    bool seen = false;
    uint32_t last_rx_ms = 0;
    float distance_m = -1.0f;
    float speed_mps = 0.0f;
    float estimated_ttc_s = -1.0f;
    bool vehicle_approaching = false;
    bool sensor_healthy = true;
    uint16_t quality_flags = QF_OK;
};

struct WarningDecision {
    WarningState state = WS_NORMAL_CAUTION;
    RelayPattern relay_pattern = RELAY_OFF_CAUTION;
    bool warning_active = false;
    bool fast_approach = false;
    bool link_healthy = false;
    bool system_healthy = false;
    float required_lead_time_s = 0.0f;
    float dynamic_trigger_distance_m = 0.0f;
    float oncoming_speed_mps = 0.0f;
    float oncoming_ttc_s = -1.0f;
    uint16_t fault_flags = QF_OK;
};

class WarningEngine {
public:
    explicit WarningEngine(const WarningConfig& cfg = WarningConfig{}) : cfg_(cfg) {}

    void configure(const WarningConfig& cfg) {
        cfg_ = cfg;
        reset();
    }

    void reset() {
        latched_until_ms_ = 0;
        last_oncoming_speed_mps_ = 0.0f;
        last_oncoming_ttc_s_ = -1.0f;
    }

    WarningDecision evaluate(uint32_t now_ms, const TrackerState& local, const PeerView& peer) {
        WarningDecision out{};

        const bool link_healthy = peer.seen && ((now_ms - peer.last_rx_ms) <= cfg_.link_timeout_ms);
        out.link_healthy = link_healthy;

        uint16_t fault_flags = QF_OK;
        if (!local.sensor_healthy) {
            fault_flags |= (local.quality_flags != QF_OK)
                               ? local.quality_flags
                               : static_cast<uint16_t>(QF_I2C_FAIL);
        }
        if (!link_healthy) {
            fault_flags |= QF_LINK_TIMEOUT;
        }
        if (peer.seen && !peer.sensor_healthy) {
            fault_flags |= QF_PEER_SENSOR_FAULT;
        }
        out.fault_flags = fault_flags;
        out.system_healthy = (fault_flags == QF_OK);

        // Compute speed-aware trigger lead time based on driver reaction + braking time + safety buffer
        const float opp_driver_speed =
            local.vehicle_approaching ? std::max(local.speed_mps, cfg_.nominal_opposite_speed_mps)
                                      : cfg_.nominal_opposite_speed_mps;
        const float oncoming_speed = peer.vehicle_approaching ? peer.speed_mps : 0.0f;
        const float effective_speed = std::max(opp_driver_speed, oncoming_speed);

        const float raw_lead_s =
            cfg_.reaction_time_s + (effective_speed / std::max(cfg_.brake_decel_mps2, 0.2f)) + cfg_.safety_buffer_s;
        out.required_lead_time_s = std::clamp(raw_lead_s, cfg_.min_warning_hold_s, cfg_.max_warning_hold_s);

        const float max_reachable_dist = cfg_.sensor_range_m + cfg_.sensor_offset_to_curve_m;
        out.dynamic_trigger_distance_m =
            std::min(max_reachable_dist, std::max(0.0f, oncoming_speed) * out.required_lead_time_s);

        bool oncoming_triggered = false;
        if (link_healthy && peer.sensor_healthy && peer.vehicle_approaching && peer.distance_m >= 0.0f) {
            const float dist_to_curve = std::max(0.0f, peer.distance_m + cfg_.sensor_offset_to_curve_m);
            const float ttc = (peer.estimated_ttc_s >= 0.0f)
                                  ? peer.estimated_ttc_s
                                  : (dist_to_curve / std::max(peer.speed_mps, 0.05f));

            if (ttc <= out.required_lead_time_s || dist_to_curve <= out.dynamic_trigger_distance_m) {
                oncoming_triggered = true;
                out.oncoming_speed_mps = peer.speed_mps;
                out.oncoming_ttc_s = ttc;
                out.fast_approach = peer.speed_mps >= cfg_.fast_approach_speed_mps;
                last_oncoming_speed_mps_ = peer.speed_mps;
                last_oncoming_ttc_s_ = ttc;

                const float offset_clear_s =
                    (cfg_.sensor_offset_to_curve_m > 0.0f)
                        ? (cfg_.sensor_offset_to_curve_m / std::max(peer.speed_mps, 0.1f))
                        : 0.0f;
                const float hold_s = std::clamp(cfg_.clearance_hold_s + offset_clear_s,
                                                cfg_.min_warning_hold_s,
                                                cfg_.max_warning_hold_s);
                latched_until_ms_ = now_ms + static_cast<uint32_t>(hold_s * 1000.0f);
            }
        }

        const bool warning_latched = !oncoming_triggered && (latched_until_ms_ > now_ms);
        if (warning_latched && out.system_healthy) {
            out.oncoming_speed_mps = last_oncoming_speed_mps_;
            out.oncoming_ttc_s = std::max(0.0f, last_oncoming_ttc_s_);
            out.fast_approach = last_oncoming_speed_mps_ >= cfg_.fast_approach_speed_mps;
        }

        const bool oncoming_active = oncoming_triggered || (warning_latched && out.system_healthy);

        // Fail-safe fault handling: never imply road is clear if sensor or link failed
        if (!out.system_healthy) {
            out.state = WS_SYSTEM_FAULT;
            out.relay_pattern = RELAY_FAULT_BLINK;
            out.warning_active = true;
            return out;
        }

        if (oncoming_active && local.vehicle_approaching) {
            out.state = WS_HIGH_PRIORITY_DUAL;
            out.relay_pattern = RELAY_FAST_STROBE;
            out.warning_active = true;
        } else if (oncoming_active) {
            out.state = WS_ONCOMING_WARNING;
            out.relay_pattern = out.fast_approach ? RELAY_FAST_STROBE : RELAY_ON_WARNING;
            out.warning_active = true;
        } else {
            out.state = WS_NORMAL_CAUTION;
            out.relay_pattern = RELAY_OFF_CAUTION;
            out.warning_active = false;
        }

        return out;
    }

private:
    WarningConfig cfg_;
    uint32_t latched_until_ms_ = 0;
    float last_oncoming_speed_mps_ = 0.0f;
    float last_oncoming_ttc_s_ = -1.0f;
};

}  // namespace blindturn
