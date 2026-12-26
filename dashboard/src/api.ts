import type {
  ComparisonReport,
  EventRecord,
  IntersectionSnapshot,
  ReplayStatus,
  RoadProfile,
  ScenarioSummary,
} from "./types";

async function fetchJson<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, init);
  if (!res.ok) {
    const msg = await res.text();
    throw new Error(`HTTP ${res.status}: ${msg}`);
  }
  return res.json() as Promise<T>;
}

export const api = {
  getProfiles: () => fetchJson<RoadProfile[]>("/api/profiles"),
  getLiveState: () => fetchJson<IntersectionSnapshot>("/api/state"),
  getReplayStatus: () => fetchJson<ReplayStatus>("/api/replay/status"),
  getScenarios: (profile: string) =>
    fetchJson<ScenarioSummary[]>(`/api/scenarios?profile=${encodeURIComponent(profile)}`),
  getComparison: (profile: string) =>
    fetchJson<ComparisonReport>(`/api/comparison?profile=${encodeURIComponent(profile)}`),
  runSimulationSuite: (profile_name: string) =>
    fetchJson<ComparisonReport>("/api/simulation/run", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ profile_name }),
    }),
  getEvents: (limit = 120, eventType?: string) => {
    const params = new URLSearchParams({ limit: String(limit) });
    if (eventType && eventType !== "ALL") {
      params.set("event_type", eventType);
    }
    return fetchJson<EventRecord[]>(`/api/events?${params.toString()}`);
  },
  clearEvents: () =>
    fetchJson<{ status: string }>("/api/events/clear", { method: "POST" }),
  playReplay: () =>
    fetchJson<{ playing: boolean }>("/api/replay/play", { method: "POST" }),
  pauseReplay: () =>
    fetchJson<{ playing: boolean }>("/api/replay/pause", { method: "POST" }),
  resetReplay: () =>
    fetchJson<IntersectionSnapshot>("/api/replay/reset", { method: "POST" }),
  configureReplay: (body: {
    scenario_id?: string;
    profile_name?: string;
    playback_speed?: number;
  }) =>
    fetchJson<IntersectionSnapshot>("/api/replay/config", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  injectFault: (fault_type: "none" | "sensor_a" | "sensor_b" | "link_loss") =>
    fetchJson<IntersectionSnapshot>("/api/replay/fault", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ fault_type }),
    }),
};
