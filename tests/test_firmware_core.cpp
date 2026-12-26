#include "../firmware/common/blindturn_core.hpp"

#include <cassert>
#include <cmath>
#include <cstdio>

using namespace blindturn;

static void testPacketValidation() {
    EspNowPacket pkt{};
    pkt.node_id = 0;
    pkt.seq_num = 42;
    pkt.timestamp_ms = 12345;
    pkt.distance_m = 4.5f;
    pkt.speed_mps = 10.0f;
    pkt.estimated_ttc_s = 0.45f;
    pkt.vehicle_approaching = 1;
    pkt.sensor_healthy = 1;
    pkt.quality_flags = QF_OK;
    pkt.local_warning_state = WS_ONCOMING_WARNING;
    finalizePacket(pkt);

    assert(validatePacket(pkt));

    EspNowPacket corrupted = pkt;
    corrupted.speed_mps = 99.0f;
    assert(!validatePacket(corrupted));

    EspNowPacket badMagic = pkt;
    badMagic.magic = 0x1234;
    assert(!validatePacket(badMagic));
}

static void testApproachAndRecedingTracking() {
    TrackerConfig cfg;
    cfg.max_sensor_range_m = 8.0f;
    cfg.sensor_offset_to_curve_m = 2.0f;
    cfg.min_approach_speed_mps = 0.4f;
    cfg.max_plausible_speed_mps = 30.0f;

    ApproachTracker tracker(cfg);

    // Approaching at 4.0 m/s: distance drops by 0.20 m every 50 ms
    uint32_t t = 1000;
    float d = 7.0f;
    for (int i = 0; i < 6; ++i) {
        tracker.update(t, true, static_cast<int16_t>(d * 100.0f), 800);
        t += 50;
        d -= 0.20f;
    }
    assert(tracker.state().sensor_healthy);
    assert(tracker.state().vehicle_approaching);
    assert(std::fabs(tracker.state().speed_mps - 4.0f) < 0.25f);
    assert(tracker.state().estimated_ttc_s > 0.0f);

    // Receding vehicle (distance increasing) must NOT trigger approaching
    tracker.reset();
    t = 5000;
    d = 1.5f;
    for (int i = 0; i < 6; ++i) {
        tracker.update(t, true, static_cast<int16_t>(d * 100.0f), 800);
        t += 50;
        d += 0.20f;
    }
    assert(!tracker.state().vehicle_approaching);
}

static void testUnreliableReadingsAndFaults() {
    TrackerConfig cfg;
    cfg.max_sensor_range_m = 1.0f;
    cfg.max_plausible_speed_mps = 2.0f;
    cfg.min_approach_speed_mps = 0.12f;
    cfg.max_consecutive_bad_reads = 6;

    ApproachTracker tracker(cfg);

    // Steady background wall at 0.90 m, followed by a 1-frame spike to 0.15 m
    tracker.update(100, true, 90, 600);
    tracker.update(150, true, 90, 600);
    const auto& spike = tracker.update(200, true, 15, 600);
    assert((spike.quality_flags & QF_IMPLAUSIBLE_JUMP) != 0);
    assert(!spike.vehicle_approaching);
    // Return to 0.90 m
    tracker.update(250, true, 90, 600);
    assert(!tracker.state().vehicle_approaching);

    // Low flux sample should be flagged and rejected
    const auto& lowFlux = tracker.update(300, true, 40, 20);
    assert((lowFlux.quality_flags & QF_LOW_FLUX) != 0);
    assert(!lowFlux.vehicle_approaching);

    // Six consecutive I2C failures mark sensor unhealthy
    for (int i = 0; i < 6; ++i) {
        tracker.update(400 + i * 50, false, 0, 0);
    }
    assert(!tracker.state().sensor_healthy);
    assert((tracker.state().quality_flags & QF_I2C_FAIL) != 0);
}

static void testWarningEngineStateMachine() {
    WarningConfig wCfg;
    wCfg.sensor_range_m = 60.0f;
    wCfg.sensor_offset_to_curve_m = 0.0f;
    wCfg.reaction_time_s = 1.5f;
    wCfg.brake_decel_mps2 = 4.5f;
    wCfg.safety_buffer_s = 1.0f;
    wCfg.nominal_opposite_speed_mps = 11.1f;
    wCfg.fast_approach_speed_mps = 15.0f;
    wCfg.min_warning_hold_s = 2.0f;
    wCfg.max_warning_hold_s = 10.0f;
    wCfg.clearance_hold_s = 1.5f;
    wCfg.link_timeout_ms = 1200;

    WarningEngine engine(wCfg);
    TrackerState local{};
    local.sensor_healthy = true;

    PeerView peer{};
    peer.seen = true;
    peer.last_rx_ms = 1000;
    peer.sensor_healthy = true;

    // 1. Clear -> NORMAL_CAUTION
    auto dec = engine.evaluate(1100, local, peer);
    assert(dec.state == WS_NORMAL_CAUTION);
    assert(!dec.warning_active);

    // 2. Fast peer approaching at 20 m/s from 55 m (TTC 2.75 s) -> ONCOMING_WARNING + fast_approach
    peer.vehicle_approaching = true;
    peer.distance_m = 55.0f;
    peer.speed_mps = 20.0f;
    peer.estimated_ttc_s = 2.75f;
    dec = engine.evaluate(1200, local, peer);
    assert(dec.state == WS_ONCOMING_WARNING);
    assert(dec.fast_approach);
    assert(dec.warning_active);

    // 3. Local also approaching -> HIGH_PRIORITY_DUAL
    local.vehicle_approaching = true;
    local.distance_m = 30.0f;
    local.speed_mps = 12.0f;
    dec = engine.evaluate(1300, local, peer);
    assert(dec.state == WS_HIGH_PRIORITY_DUAL);
    assert(dec.relay_pattern == RELAY_FAST_STROBE);

    // 4. Link timeout -> SYSTEM_FAULT (never implies road clear)
    dec = engine.evaluate(3000, local, peer);
    assert(dec.state == WS_SYSTEM_FAULT);
    assert(!dec.link_healthy);
    assert(dec.relay_pattern == RELAY_FAULT_BLINK);
    assert(dec.warning_active);

    // 5. Link recovers, local sensor fails -> SYSTEM_FAULT
    peer.last_rx_ms = 3100;
    local.sensor_healthy = false;
    local.quality_flags = QF_I2C_FAIL;
    dec = engine.evaluate(3200, local, peer);
    assert(dec.state == WS_SYSTEM_FAULT);
    assert(dec.relay_pattern == RELAY_FAULT_BLINK);
}

int main() {
    testPacketValidation();
    testApproachAndRecedingTracking();
    testUnreliableReadingsAndFaults();
    testWarningEngineStateMachine();
    std::printf("All BlindTurn C++ firmware core unit tests passed.\n");
    return 0;
}
