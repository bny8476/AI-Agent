import { SearchMode, SearchResponse } from "../types/search";
import { getAuthHeaders } from "./auth";

const RAW_BASE = (import.meta.env.VITE_API_BASE_URL ?? "").replace(/\/+$/, "");
const API_BASE = RAW_BASE
  ? RAW_BASE.endsWith("/api")
    ? RAW_BASE
    : `${RAW_BASE}/api`
  : "/api";

export async function searchWorkspace(
  projectId: string,
  query: string,
  mode: SearchMode
): Promise<SearchResponse> {
  const res = await fetch(`${API_BASE}/search`, {
    method: "POST",
    credentials: "include",
    headers: { "Content-Type": "application/json", ...getAuthHeaders() },
    body: JSON.stringify({ project_id: projectId, query, mode }),
  });

  if (!res.ok) {
    const err = (await res.json().catch(() => ({}))) as { detail?: string };
    throw new Error(err.detail ?? `Search failed (${res.status})`);
  }
  return res.json() as Promise<SearchResponse>;
}
