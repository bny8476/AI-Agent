const RAW_BASE = (import.meta.env.VITE_API_BASE_URL ?? "/api").replace(/\/+$/, "");
const API_BASE = RAW_BASE.endsWith("/api") ? RAW_BASE : `${RAW_BASE}/api`;

export type LivenessStatus = "ok" | "unavailable";
export type ReadinessStatus = "ready" | "degraded" | "not_ready" | "unavailable";

export interface SystemStatusResult {
  liveness: LivenessStatus;
  readiness: ReadinessStatus;
  checkedAt: string;
}

async function _fetchLiveness(): Promise<LivenessStatus> {
  try {
    const res = await fetch(`${API_BASE}/health`, {
      method: "GET",
      credentials: "include",
    });
    if (!res.ok) return "unavailable";
    const data: unknown = await res.json();
    if (
      typeof data === "object" &&
      data !== null &&
      "status" in data &&
      (data as { status: unknown }).status === "ok"
    ) {
      return "ok";
    }
    return "unavailable";
  } catch {
    return "unavailable";
  }
}

async function _fetchReadiness(): Promise<ReadinessStatus> {
  try {
    const res = await fetch(`${API_BASE}/ready`, {
      method: "GET",
      credentials: "include",
    });
    if (res.status === 503) {
      return "not_ready";
    }
    if (!res.ok) return "unavailable";
    const data: unknown = await res.json();
    if (
      typeof data === "object" &&
      data !== null &&
      "status" in data &&
      (data as { status: unknown }).status === "ready"
    ) {
      const degraded = (data as { degraded?: unknown }).degraded;
      if (degraded === true) return "degraded";
      if (degraded === false || degraded === undefined) return "ready";
    }
    return "unavailable";
  } catch {
    return "unavailable";
  }
}

export async function fetchSystemStatus(): Promise<SystemStatusResult> {
  const [liveness, readiness] = await Promise.all([
    _fetchLiveness(),
    _fetchReadiness(),
  ]);
  return {
    liveness,
    readiness,
    checkedAt: new Date().toLocaleTimeString(),
  };
}
