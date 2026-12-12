import { getAuthHeaders } from "./auth";

const RAW_BASE = (import.meta.env.VITE_API_BASE_URL ?? "").replace(/\/+$/, "");
const API_BASE = RAW_BASE
  ? RAW_BASE.endsWith("/api")
    ? RAW_BASE
    : `${RAW_BASE}/api`
  : "/api";

export interface TerminalSessionOut {
  session_id: string;
  project_id: string;
  status: string;
  command: string[];
  exit_code: number | null;
  created_at: string;
  updated_at: string;
}

export interface TerminalOutputResponse {
  session_id: string;
  status: string;
  exit_code: number | null;
  stdout: string;
  stderr: string;
  stdout_offset: number;
  stderr_offset: number;
}

async function parseError(res: Response, fallback: string): Promise<string> {
  const err = (await res.json().catch(() => ({}))) as { detail?: string };
  return err.detail ?? `${fallback} (${res.status})`;
}

export interface PickFolderResponse {
  cancelled: boolean;
  workspace_token: string | null;
  name: string | null;
}

export async function pickWorkspaceFolder(): Promise<PickFolderResponse> {
  const res = await fetch(`${API_BASE}/terminal/pick-folder`, {
    method: "POST",
    credentials: "include",
    headers: { "Content-Type": "application/json", ...getAuthHeaders() },
  });
  if (!res.ok) throw new Error(await parseError(res, "Failed to open folder picker"));
  return res.json() as Promise<PickFolderResponse>;
}

export async function openWorkspaceInExplorer(workspaceToken: string): Promise<void> {
  const res = await fetch(`${API_BASE}/terminal/open-explorer`, {
    method: "POST",
    credentials: "include",
    headers: { "Content-Type": "application/json", ...getAuthHeaders() },
    body: JSON.stringify({ workspace_token: workspaceToken }),
  });
  if (!res.ok) throw new Error(await parseError(res, "Failed to open in Explorer"));
}

export async function createTerminalSession(
  projectId?: string | null,
  workspaceToken?: string | null
): Promise<TerminalSessionOut> {
  const body: Record<string, string> = {};
  if (workspaceToken) {
    body.workspace_token = workspaceToken;
  } else if (projectId) {
    body.project_id = projectId;
  }
  const res = await fetch(`${API_BASE}/terminal/sessions`, {
    method: "POST",
    credentials: "include",
    headers: { "Content-Type": "application/json", ...getAuthHeaders() },
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new Error(await parseError(res, "Failed to create terminal session"));
  return res.json() as Promise<TerminalSessionOut>;
}

export async function listTerminalSessions(): Promise<TerminalSessionOut[]> {
  const res = await fetch(`${API_BASE}/terminal/sessions`, {
    credentials: "include",
    headers: getAuthHeaders(),
  });
  if (!res.ok) throw new Error(await parseError(res, "Failed to list terminal sessions"));
  return res.json() as Promise<TerminalSessionOut[]>;
}

export async function runTerminalCommand(
  sessionId: string,
  command: string
): Promise<TerminalSessionOut> {
  const res = await fetch(
    `${API_BASE}/terminal/sessions/${encodeURIComponent(sessionId)}/run`,
    {
      method: "POST",
      credentials: "include",
      headers: { "Content-Type": "application/json", ...getAuthHeaders() },
      body: JSON.stringify({ command }),
    }
  );
  if (!res.ok) throw new Error(await parseError(res, "Failed to run command"));
  return res.json() as Promise<TerminalSessionOut>;
}

export async function getTerminalOutput(
  sessionId: string,
  stdoutOffset = 0,
  stderrOffset = 0
): Promise<TerminalOutputResponse> {
  const params = new URLSearchParams({
    stdout_offset: String(stdoutOffset),
    stderr_offset: String(stderrOffset),
  });
  const res = await fetch(
    `${API_BASE}/terminal/sessions/${encodeURIComponent(sessionId)}/output?${params.toString()}`,
    {
      credentials: "include",
      headers: getAuthHeaders(),
    }
  );
  if (!res.ok) throw new Error(await parseError(res, "Failed to fetch terminal output"));
  return res.json() as Promise<TerminalOutputResponse>;
}

export async function stopTerminalSession(sessionId: string): Promise<TerminalSessionOut> {
  const res = await fetch(
    `${API_BASE}/terminal/sessions/${encodeURIComponent(sessionId)}/stop`,
    {
      method: "POST",
      credentials: "include",
      headers: getAuthHeaders(),
    }
  );
  if (!res.ok) throw new Error(await parseError(res, "Failed to stop terminal session"));
  return res.json() as Promise<TerminalSessionOut>;
}

export async function closeTerminalSession(sessionId: string): Promise<void> {
  const res = await fetch(
    `${API_BASE}/terminal/sessions/${encodeURIComponent(sessionId)}`,
    {
      method: "DELETE",
      credentials: "include",
      headers: getAuthHeaders(),
    }
  );
  if (!res.ok && res.status !== 204) {
    throw new Error(await parseError(res, "Failed to close terminal session"));
  }
}
