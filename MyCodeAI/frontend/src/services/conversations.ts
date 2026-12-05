import { getAuthHeaders } from "./auth";

export interface ConversationRecord {
  conversation_id: string;
  project_id: string | null;
  user_id: string;
  mode: "chat" | "codex";
  title: string;
  archived: boolean;
  pinned?: boolean;
  created_at: string;
  updated_at: string;
}

export interface PersistedMessage {
  message_id: string;
  conversation_id: string;
  role: "user" | "assistant";
  content: string;
  model: string | null;
  created_at: string;
}

const RAW_BASE = (import.meta.env.VITE_API_BASE_URL ?? "").replace(/\/+$/, "");
const API_BASE = RAW_BASE
  ? RAW_BASE.endsWith("/api")
    ? RAW_BASE
    : `${RAW_BASE}/api`
  : "/api";

async function parseError(res: Response, fallback: string): Promise<string> {
  const err = (await res.json().catch(() => ({}))) as { detail?: string };
  return err.detail ?? `${fallback} (${res.status})`;
}

export async function listConversations(): Promise<ConversationRecord[]> {
  const res = await fetch(`${API_BASE}/conversations`, {
    credentials: "include",
    headers: getAuthHeaders(),
  });
  if (!res.ok) throw new Error(await parseError(res, "Failed to load conversations"));
  return res.json() as Promise<ConversationRecord[]>;
}

export async function createConversation(payload: {
  title?: string;
  mode?: "chat" | "codex";
  project_id?: string | null;
}): Promise<ConversationRecord> {
  const res = await fetch(`${API_BASE}/conversations`, {
    method: "POST",
    credentials: "include",
    headers: { "Content-Type": "application/json", ...getAuthHeaders() },
    body: JSON.stringify(payload),
  });
  if (!res.ok) throw new Error(await parseError(res, "Failed to create conversation"));
  return res.json() as Promise<ConversationRecord>;
}

export async function updateConversation(
  conversationId: string,
  payload: { title?: string; archived?: boolean; pinned?: boolean }
): Promise<ConversationRecord> {
  const res = await fetch(`${API_BASE}/conversations/${encodeURIComponent(conversationId)}`, {
    method: "PATCH",
    credentials: "include",
    headers: { "Content-Type": "application/json", ...getAuthHeaders() },
    body: JSON.stringify(payload),
  });
  if (!res.ok) throw new Error(await parseError(res, "Failed to update conversation"));
  return res.json() as Promise<ConversationRecord>;
}

export async function deleteConversation(conversationId: string): Promise<void> {
  const res = await fetch(`${API_BASE}/conversations/${encodeURIComponent(conversationId)}`, {
    method: "DELETE",
    credentials: "include",
    headers: getAuthHeaders(),
  });
  if (!res.ok && res.status !== 204) {
    throw new Error(await parseError(res, "Failed to delete conversation"));
  }
}

export async function listConversationMessages(
  conversationId: string
): Promise<PersistedMessage[]> {
  const res = await fetch(
    `${API_BASE}/conversations/${encodeURIComponent(conversationId)}/messages`,
    {
      credentials: "include",
      headers: getAuthHeaders(),
    }
  );
  if (!res.ok) throw new Error(await parseError(res, "Failed to load messages"));
  return res.json() as Promise<PersistedMessage[]>;
}

export async function saveConversationMessage(
  conversationId: string,
  payload: { role: "user" | "assistant"; content: string; model?: string }
): Promise<PersistedMessage> {
  const res = await fetch(
    `${API_BASE}/conversations/${encodeURIComponent(conversationId)}/messages`,
    {
      method: "POST",
      credentials: "include",
      headers: { "Content-Type": "application/json", ...getAuthHeaders() },
      body: JSON.stringify(payload),
    }
  );
  if (!res.ok) throw new Error(await parseError(res, "Failed to save message"));
  return res.json() as Promise<PersistedMessage>;
}
