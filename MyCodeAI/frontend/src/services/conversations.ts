export interface ConversationRecord {
  conversation_id: string;
  project_id: string | null;
  user_id: string;
  mode: "chat" | "codex";
  title: string;
  archived: boolean;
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

export async function listConversations(): Promise<ConversationRecord[]> {
  const res = await fetch(`${API_BASE}/conversations`);
  if (!res.ok) throw new Error(`Failed to load conversations (${res.status})`);
  return res.json() as Promise<ConversationRecord[]>;
}

export async function createConversation(payload: {
  title?: string;
  mode?: "chat" | "codex";
  project_id?: string | null;
}): Promise<ConversationRecord> {
  const res = await fetch(`${API_BASE}/conversations`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) throw new Error(`Failed to create conversation (${res.status})`);
  return res.json() as Promise<ConversationRecord>;
}

export async function updateConversation(
  conversationId: string,
  payload: { title?: string; archived?: boolean }
): Promise<ConversationRecord> {
  const res = await fetch(`${API_BASE}/conversations/${conversationId}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) throw new Error(`Failed to update conversation (${res.status})`);
  return res.json() as Promise<ConversationRecord>;
}

export async function deleteConversation(conversationId: string): Promise<void> {
  const res = await fetch(`${API_BASE}/conversations/${conversationId}`, {
    method: "DELETE",
  });
  if (!res.ok) throw new Error(`Failed to delete conversation (${res.status})`);
}

export async function listConversationMessages(
  conversationId: string
): Promise<PersistedMessage[]> {
  const res = await fetch(`${API_BASE}/conversations/${conversationId}/messages`);
  if (!res.ok) throw new Error(`Failed to load messages (${res.status})`);
  return res.json() as Promise<PersistedMessage[]>;
}

export async function saveConversationMessage(
  conversationId: string,
  payload: { role: "user" | "assistant"; content: string; model?: string }
): Promise<PersistedMessage> {
  const res = await fetch(`${API_BASE}/conversations/${conversationId}/messages`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) throw new Error(`Failed to save message (${res.status})`);
  return res.json() as Promise<PersistedMessage>;
}
