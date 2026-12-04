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

export async function sendChatMessage(payload: ChatRequest): Promise<ChatResponse> {
  const endpoint = payload.mode === "codex" ? "/codex" : "/chat";
  const res = await fetch(`${API_BASE}${endpoint}`, {
    method: "POST",
    credentials: "include",
    headers: { "Content-Type": "application/json", ...getAuthHeaders() },
    body: JSON.stringify(payload),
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
