import { ChatRequest, ChatResponse, HealthResponse } from "../types/chat";
import { getAuthHeaders } from "./auth";

const RAW_BASE = (import.meta.env.VITE_API_BASE_URL ?? "").replace(/\/+$/, "");
const API_BASE = RAW_BASE
  ? RAW_BASE.endsWith("/api")
    ? RAW_BASE
    : `${RAW_BASE}/api`
  : "/api";

export async function fetchHealth(): Promise<HealthResponse> {
  const res = await fetch(`${API_BASE}/health`);
  if (!res.ok) {
    throw new Error(`Health check failed (${res.status})`);
  }
  return res.json() as Promise<HealthResponse>;
}

export async function sendChatMessage(
  payload: ChatRequest,
  signal?: AbortSignal
): Promise<ChatResponse> {
  const endpoint = payload.mode === "codex" ? "/codex" : "/chat";
  const res = await fetch(`${API_BASE}${endpoint}`, {
    method: "POST",
    credentials: "include",
    headers: { "Content-Type": "application/json", ...getAuthHeaders() },
    body: JSON.stringify(payload),
    signal,
  });

  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try {
      const errBody = (await res.json()) as { detail?: string };
      if (errBody.detail) {
        detail = errBody.detail;
      }
    } catch {
      // Ignore JSON parse errors on non-JSON error responses
    }
    throw new Error(detail);
  }

  return res.json() as Promise<ChatResponse>;
}

export interface StreamMetaEvent {
  sources?: ChatResponse["sources"];
  rag_used?: boolean;
  rag_error?: string | null;
  web_search_error?: string | null;
  web_search_used?: boolean;
  rag_mode?: string;
  model?: string;
}

export interface StreamCallbacks {
  onMeta?: (meta: StreamMetaEvent) => void;
  onDelta?: (content: string) => void;
  onDone?: (info: { model?: string }) => void;
  onError?: (detail: string) => void;
}

export async function sendChatMessageStream(
  payload: ChatRequest,
  callbacks: StreamCallbacks,
  signal?: AbortSignal
): Promise<void> {
  const res = await fetch(`${API_BASE}/chat/stream`, {
    method: "POST",
    credentials: "include",
    headers: { "Content-Type": "application/json", ...getAuthHeaders() },
    body: JSON.stringify(payload),
    signal,
  });

  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try {
      const errBody = (await res.json()) as { detail?: string };
      if (errBody.detail) detail = errBody.detail;
    } catch {
      // Ignore JSON parse errors
    }
    throw new Error(detail);
  }

  if (!res.body) {
    throw new Error("Streaming response body is unavailable.");
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder("utf-8");
  let buffer = "";
  let receivedDone = false;

  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split("\n");
      buffer = lines.pop() ?? "";

      for (const rawLine of lines) {
        const line = rawLine.trim();
        if (!line.startsWith("data:")) continue;
        const jsonStr = line.slice(5).trim();
        if (!jsonStr) continue;
        let evt: Record<string, unknown>;
        try {
          evt = JSON.parse(jsonStr) as Record<string, unknown>;
        } catch {
          continue;
        }
        if (evt.type === "meta") {
          callbacks.onMeta?.(evt as unknown as StreamMetaEvent);
        } else if (evt.type === "delta" && typeof evt.content === "string") {
          callbacks.onDelta?.(evt.content);
        } else if (evt.type === "done") {
          receivedDone = true;
          callbacks.onDone?.({ model: typeof evt.model === "string" ? evt.model : undefined });
        } else if (evt.type === "error") {
          const detail = typeof evt.detail === "string" ? evt.detail : "Streaming failed.";
          callbacks.onError?.(detail);
          throw new Error(detail);
        }
      }
    }
    if (!receivedDone && !signal?.aborted) {
      throw new Error("Stream ended unexpectedly before completion.");
    }
  } finally {
    try {
      reader.releaseLock();
    } catch {
      // Ignore if already released
    }
  }
}

export interface FileChangeProposal {
  project_id: string;
  path: string;
  original_hash: string;
  proposed_content: string;
  summary: string;
  diff: string;
}

export interface ApplyEditResult {
  applied: string[];
  failed: string[];
}

export async function proposeCodexEdit(
  projectId: string,
  changes: { path: string; proposed_content: string; summary?: string }[]
): Promise<FileChangeProposal[]> {
  const res = await fetch(`${API_BASE}/codex/propose-edit`, {
    method: "POST",
    credentials: "include",
    headers: { "Content-Type": "application/json", ...getAuthHeaders() },
    body: JSON.stringify({ project_id: projectId, changes }),
  });
  if (!res.ok) throw new Error(`Failed to propose edit (${res.status})`);
  return res.json() as Promise<FileChangeProposal[]>;
}

export async function applyCodexEdit(
  projectId: string,
  changes: { path: string; original_hash: string; proposed_content: string }[]
): Promise<ApplyEditResult> {
  const res = await fetch(`${API_BASE}/codex/apply-edit`, {
    method: "POST",
    credentials: "include",
    headers: { "Content-Type": "application/json", ...getAuthHeaders() },
    body: JSON.stringify({ project_id: projectId, changes }),
  });
  if (!res.ok) throw new Error(`Failed to apply edit (${res.status})`);
  return res.json() as Promise<ApplyEditResult>;
}

export interface TestDiscoveryResult {
  project_id: string;
  framework: string;
  command: string[];
  test_files: string[];
}

export async function discoverCodexTests(
  projectId: string
): Promise<TestDiscoveryResult> {
  const res = await fetch(
    `${API_BASE}/codex/discover-tests/${encodeURIComponent(projectId)}`,
    {
      credentials: "include",
      headers: getAuthHeaders(),
    }
  );
  if (!res.ok) throw new Error(`Failed to discover tests (${res.status})`);
  return res.json() as Promise<TestDiscoveryResult>;
}

export interface TestRunResult {
  project_id: string;
  command: string[];
  working_dir: string;
  exit_code: number;
  duration_seconds: number;
  status: "passed" | "failed" | "timeout" | "error";
  output: string;
  error?: string | null;
}

export async function runCodexTests(
  projectId: string,
  command?: string[]
): Promise<TestRunResult> {
  const res = await fetch(`${API_BASE}/codex/run-tests`, {
    method: "POST",
    credentials: "include",
    headers: { "Content-Type": "application/json", ...getAuthHeaders() },
    body: JSON.stringify({ project_id: projectId, command }),
  });
  if (!res.ok) throw new Error(`Failed to run tests (${res.status})`);
  return res.json() as Promise<TestRunResult>;
}

export interface DiffHunk {
  hunk_id: string;
  old_start: number;
  old_count: number;
  new_start: number;
  new_count: number;
  lines: string[];
  additions: number;
  removals: number;
}

export interface FileDiffProposal {
  path: string;
  original_hash: string;
  proposed_hash: string;
  unified_diff: string;
  hunks: DiffHunk[];
  additions: number;
  removals: number;
  status: "modified" | "added" | "deleted";
}

export interface DiffProposalRecord {
  proposal_id: string;
  owner_id: string;
  workspace_token: string;
  workspace_root: string;
  files: FileDiffProposal[];
  total_additions: number;
  total_removals: number;
  status: string;
  created_at: number;
}

export interface DiffApplyResponse {
  proposal_id: string;
  snapshot_id: string;
  applied_files: string[];
  applied_hunk_ids: string[];
}

export interface DiffRollbackResponse {
  snapshot_id: string;
  restored_files: string[];
}

async function extractErrorDetail(res: Response, fallback: string): Promise<string> {
  try {
    const data = await res.json();
    if (data && typeof data.detail === "string") return data.detail;
  } catch {
    // ignore parse errors
  }
  return `${fallback} (${res.status})`;
}

export interface LineRangePatch {
  start_line?: number;
  original_text: string;
  replacement_text: string;
}

export interface FileChangeInput {
  path: string;
  proposed_content?: string;
  patches?: LineRangePatch[];
  summary?: string;
}

export async function proposeCodexDiff(
  workspaceToken: string,
  changes: FileChangeInput[]
): Promise<DiffProposalRecord> {
  const res = await fetch(`${API_BASE}/codex/diff/propose`, {
    method: "POST",
    credentials: "include",
    headers: { "Content-Type": "application/json", ...getAuthHeaders() },
    body: JSON.stringify({ workspace_token: workspaceToken, changes }),
  });
  if (!res.ok) throw new Error(await extractErrorDetail(res, "Failed to propose diff"));
  return res.json() as Promise<DiffProposalRecord>;
}

export async function getCodexDiff(proposalId: string): Promise<DiffProposalRecord> {
  const res = await fetch(`${API_BASE}/codex/diff/${encodeURIComponent(proposalId)}`, {
    credentials: "include",
    headers: getAuthHeaders(),
  });
  if (!res.ok) throw new Error(await extractErrorDetail(res, "Failed to load diff proposal"));
  return res.json() as Promise<DiffProposalRecord>;
}

export async function applyCodexDiff(
  proposalId: string,
  approved: boolean,
  selectedHunkIds: string[]
): Promise<DiffApplyResponse> {
  const res = await fetch(`${API_BASE}/codex/diff/${encodeURIComponent(proposalId)}/apply`, {
    method: "POST",
    credentials: "include",
    headers: { "Content-Type": "application/json", ...getAuthHeaders() },
    body: JSON.stringify({ approved, selected_hunk_ids: selectedHunkIds }),
  });
  if (!res.ok) throw new Error(await extractErrorDetail(res, "Failed to apply diff"));
  return res.json() as Promise<DiffApplyResponse>;
}

export async function rollbackCodexDiff(snapshotId: string): Promise<DiffRollbackResponse> {
  const res = await fetch(`${API_BASE}/codex/diff/${encodeURIComponent(snapshotId)}/rollback`, {
    method: "POST",
    credentials: "include",
    headers: { "Content-Type": "application/json", ...getAuthHeaders() },
  });
  if (!res.ok) throw new Error(await extractErrorDetail(res, "Failed to rollback changes"));
  return res.json() as Promise<DiffRollbackResponse>;
}
