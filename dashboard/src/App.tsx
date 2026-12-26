import React, { useCallback, useEffect, useMemo, useState } from "react";
import { ShieldAlert } from "lucide-react";
import { api } from "./api";
import { ComparisonPanel } from "./components/ComparisonPanel";
import { ControlBar } from "./components/ControlBar";
import { CurveVisualizer } from "./components/CurveVisualizer";
import { EventHistoryTable } from "./components/EventHistoryTable";
import { NodeStatusCards } from "./components/NodeStatusCards";
import type {
  ComparisonReport,
  EventRecord,
  IntersectionSnapshot,
  ReplayStatus,
  RoadProfile,
  ScenarioSummary,
} from "./types";

export const App: React.FC = () => {
  const [profiles, setProfiles] = useState<RoadProfile[]>([]);
  const [scenarios, setScenarios] = useState<ScenarioSummary[]>([]);
  const [snapshot, setSnapshot] = useState<IntersectionSnapshot | null>(null);
  const [status, setStatus] = useState<ReplayStatus>({
    playing: true,
    profile_name: "rural_road",
    scenario_id: "fast_motorcycle",
    playback_speed: 1,
    injected_fault: "none",
    step_index: 0,
    total_steps: 0,
  });
  const [comparison, setComparison] = useState<ComparisonReport | null>(null);
  const [comparisonLoading, setComparisonLoading] = useState(false);
  const [events, setEvents] = useState<EventRecord[]>([]);
  const [eventFilter, setEventFilter] = useState("ALL");
  const [wsConnected, setWsConnected] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const activeProfile = useMemo(
    () => profiles.find((p) => p.name === status.profile_name),
    [profiles, status.profile_name]
  );

  const loadComparisonAndScenarios = useCallback(async (profileName: string) => {
    const [scList, comp] = await Promise.all([
      api.getScenarios(profileName),
      api.getComparison(profileName),
    ]);
    setScenarios(scList);
    setComparison(comp);
  }, []);

  const refreshEvents = useCallback(async (filter: string) => {
    try {
      const ev = await api.getEvents(120, filter);
      setEvents(ev);
    } catch {
      // ignore transient polling failure
    }
  }, []);

  useEffect(() => {
    let mounted = true;
    (async () => {
      try {
        const [profList, repStatus, liveSnap] = await Promise.all([
          api.getProfiles(),
          api.getReplayStatus(),
          api.getLiveState(),
        ]);
        if (!mounted) return;
        setProfiles(profList);
        setStatus(repStatus);
        setSnapshot(liveSnap);
        await loadComparisonAndScenarios(repStatus.profile_name);
        await refreshEvents("ALL");
      } catch (err) {
        if (mounted) {
          setErrorMsg(err instanceof Error ? err.message : "Failed to connect to BlindTurn backend");
        }
      }
    })();
    return () => {
      mounted = false;
    };
  }, [loadComparisonAndScenarios, refreshEvents]);

  // WebSocket live feed + fallback polling
  useEffect(() => {
    let ws: WebSocket | null = null;
    let pollTimer: number | null = null;
    let reconnectTimer: number | null = null;
    let closed = false;

    const connectWs = () => {
      const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
      ws = new WebSocket(`${proto}//${window.location.host}/ws/live`);
      ws.onopen = () => {
        setWsConnected(true);
        setErrorMsg(null);
      };
      ws.onmessage = (evt) => {
        try {
          const data = JSON.parse(evt.data) as IntersectionSnapshot;
          setSnapshot(data);
          setStatus((prev) => ({
            ...prev,
            profile_name: data.profile_name,
            scenario_id: data.scenario_id ?? prev.scenario_id,
            step_index: data.step_index,
            total_steps: data.total_steps,
          }));
        } catch {
          // ignore malformed payload
        }
      };
      ws.onclose = () => {
        setWsConnected(false);
        if (!closed) {
          reconnectTimer = window.setTimeout(connectWs, 2000);
        }
      };
      ws.onerror = () => {
        ws?.close();
      };
    };

    connectWs();
    pollTimer = window.setInterval(() => {
      refreshEvents(eventFilter);
      if (!ws || ws.readyState !== WebSocket.OPEN) {
        api.getLiveState().then(setSnapshot).catch(() => undefined);
      }
    }, 1000);

    return () => {
      closed = true;
      if (pollTimer !== null) clearInterval(pollTimer);
      if (reconnectTimer !== null) clearTimeout(reconnectTimer);
      ws?.close();
    };
  }, [eventFilter, refreshEvents]);

  const handleProfileChange = async (profileName: string) => {
    const snap = await api.configureReplay({ profile_name: profileName });
    setSnapshot(snap);
    setStatus((s) => ({ ...s, profile_name: profileName, injected_fault: "none" }));
    await loadComparisonAndScenarios(profileName);
  };

  const handleScenarioChange = async (scenarioId: string) => {
    const snap = await api.configureReplay({ scenario_id: scenarioId });
    setSnapshot(snap);
    setStatus((s) => ({ ...s, scenario_id: scenarioId, injected_fault: "none" }));
    refreshEvents(eventFilter);
  };

  const handleTogglePlay = async () => {
    const res = status.playing ? await api.pauseReplay() : await api.playReplay();
    setStatus((s) => ({ ...s, playing: res.playing }));
  };

  const handleReset = async () => {
    const snap = await api.resetReplay();
    setSnapshot(snap);
  };

  const handleSpeedChange = async (playback_speed: number) => {
    const snap = await api.configureReplay({ playback_speed });
    setSnapshot(snap);
    setStatus((s) => ({ ...s, playback_speed }));
  };

  const handleInjectFault = async (fault: "none" | "sensor_a" | "sensor_b" | "link_loss") => {
    const snap = await api.injectFault(fault);
    setSnapshot(snap);
    setStatus((s) => ({ ...s, injected_fault: fault }));
    refreshEvents(eventFilter);
  };

  const handleRunSimulation = async () => {
    setComparisonLoading(true);
    try {
      const rep = await api.runSimulationSuite(status.profile_name);
      setComparison(rep);
      await refreshEvents(eventFilter);
    } finally {
      setComparisonLoading(false);
    }
  };

  const handleClearEvents = async () => {
    await api.clearEvents();
    setEvents([]);
  };

  return (
    <div className="app-shell">
      <header className="top-header">
        <div className="brand-row">
          <div className="brand-icon">
            <ShieldAlert size={22} />
          </div>
          <div>
            <h1>BlindTurn Operations & Evaluation Console</h1>
            <p>
              Offline-first ESP32 + TF-Luna speed-aware curve warning system · Hardware reference: SAFE-TURN (MIT)
            </p>
          </div>
        </div>
        {snapshot && (
          <div className={`system-pill state-${snapshot.system_state}`}>
            SYSTEM: {snapshot.system_state}
          </div>
        )}
      </header>

      {errorMsg && <div className="error-banner">{errorMsg}</div>}

      <ControlBar
        profiles={profiles}
        scenarios={scenarios}
        status={status}
        wsConnected={wsConnected}
        onProfileChange={handleProfileChange}
        onScenarioChange={handleScenarioChange}
        onTogglePlay={handleTogglePlay}
        onReset={handleReset}
        onSpeedChange={handleSpeedChange}
        onInjectFault={handleInjectFault}
      />

      {snapshot && (
        <>
          <CurveVisualizer snapshot={snapshot} profile={activeProfile} />
          <NodeStatusCards nodeA={snapshot.node_a} nodeB={snapshot.node_b} />
        </>
      )}

      <ComparisonPanel
        report={comparison}
        loading={comparisonLoading}
        onRerun={handleRunSimulation}
        onSelectScenario={handleScenarioChange}
      />

      <EventHistoryTable
        events={events}
        filterType={eventFilter}
        onFilterChange={(f) => {
          setEventFilter(f);
          refreshEvents(f);
        }}
        onClear={handleClearEvents}
      />
    </div>
  );
};

export default App;
