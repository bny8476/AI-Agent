import { SearchMode, SearchResponse } from "../types/search";

const API_BASE = import.meta.env.VITE_API_BASE_URL ?? "/api";

export async function searchWorkspace(
  projectId: string,
  query: string,
  mode: SearchMode
): Promise<SearchResponse> {
  const res = await fetch(`${API_BASE}/search`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ project_id: projectId, query, mode }),
  });

  if (!res.ok) {
    const err = (await res.json().catch(() => ({}))) as { detail?: string };
    throw new Error(err.detail ?? `Search failed (${res.status})`);
  }
  return res.json() as Promise<SearchResponse>;
}
