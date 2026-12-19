import { getAuthHeaders } from "./auth";
import { WebSearchSource } from "../types/chat";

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

export interface MessageBranchItem {
  branch_id: string;
  branch_index: number;
  content: string;
  model?: string | null;
  workspace_excerpts?: { path: string; excerpt: string; truncated: boolean }[] | null;
  created_at: string;
}

export interface PersistedMessage {
  message_id: string;
  conversation_id: string;
  role: "user" | "assistant";
  content: string;
  model: string | null;
  sources?: WebSearchSource[] | null;
  rag_used?: boolean | null;
  web_search_used?: boolean | null;
  rag_mode?: string | null;
  rating?: "up" | "down" | null;
  branch_index?: number | null;
  branch_count?: number | null;
  branches?: MessageBranchItem[] | null;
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

export const SAVE_CHAT_HISTORY_KEY = "myai-save-chat-history";

export function isSaveChatHistoryEnabled(): boolean {
  try {
    if (typeof localStorage === "undefined") return true;
    return localStorage.getItem(SAVE_CHAT_HISTORY_KEY) !== "false";
  } catch {
    return true;
  }
}

function makeLocalId(prefix: string): string {
  const rand =
    typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
      ? crypto.randomUUID()
      : `${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
  return `${prefix}${rand}`;
}

export async function createConversation(payload: {
  title?: string;
  mode?: "chat" | "codex";
  project_id?: string | null;
}): Promise<ConversationRecord> {
  if (!isSaveChatHistoryEnabled()) {
    const now = new Date().toISOString();
    return {
      conversation_id: makeLocalId("local-"),
      user_id: "local",
      title: payload.title || "New Chat",
      mode: payload.mode || "chat",
      project_id: payload.project_id ?? null,
      archived: false,
      pinned: false,
      created_at: now,
      updated_at: now,
    };
  }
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
  if (conversationId.startsWith("local-")) {
    const now = new Date().toISOString();
    return {
      conversation_id: conversationId,
      user_id: "local",
      title: payload.title || "New Chat",
      mode: "chat",
      project_id: null,
      archived: Boolean(payload.archived),
      pinned: Boolean(payload.pinned),
      created_at: now,
      updated_at: now,
    };
  }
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
  payload: {
    role: "user" | "assistant";
    content: string;
    model?: string;
    sources?: WebSearchSource[];
    rag_used?: boolean;
    web_search_used?: boolean;
    rag_mode?: string;
  }
): Promise<PersistedMessage> {
  if (!isSaveChatHistoryEnabled() || conversationId.startsWith("local-")) {
    return {
      message_id: makeLocalId("local-msg-"),
      conversation_id: conversationId,
      role: payload.role,
      content: payload.content,
      model: payload.model ?? null,
      sources: payload.sources,
      rag_used: payload.rag_used,
      web_search_used: payload.web_search_used,
      rag_mode: payload.rag_mode ?? null,
      created_at: new Date().toISOString(),
    };
  }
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

export async function updateMessageFeedback(
  conversationId: string,
  messageId: string,
  rating: "up" | "down" | null
): Promise<PersistedMessage> {
  const res = await fetch(
    `${API_BASE}/conversations/${encodeURIComponent(conversationId)}/messages/${encodeURIComponent(messageId)}/feedback`,
    {
      method: "PATCH",
      credentials: "include",
      headers: { "Content-Type": "application/json", ...getAuthHeaders() },
      body: JSON.stringify({ rating }),
    }
  );
  if (!res.ok) throw new Error(await parseError(res, "Failed to save feedback"));
  return res.json() as Promise<PersistedMessage>;
}

export async function regenerateAssistantMessage(
  conversationId: string,
  messageId: string,
  content: string,
  model?: string,
  workspaceExcerpts?: { path: string; excerpt: string; truncated: boolean }[] | null
): Promise<PersistedMessage> {
  const res = await fetch(
    `${API_BASE}/conversations/${encodeURIComponent(conversationId)}/messages/${encodeURIComponent(messageId)}/regenerate`,
    {
      method: "POST",
      credentials: "include",
      headers: { "Content-Type": "application/json", ...getAuthHeaders() },
      body: JSON.stringify({
        content,
        model: model ?? null,
        workspace_excerpts: workspaceExcerpts ?? null,
      }),
    }
  );
  if (!res.ok) {
    throw new Error(`Failed to regenerate assistant message (${res.status})`);
  }
  return res.json() as Promise<PersistedMessage>;
}

export async function selectMessageBranch(
  conversationId: string,
  messageId: string,
  branchIndex: number
): Promise<PersistedMessage> {
  const res = await fetch(
    `${API_BASE}/conversations/${encodeURIComponent(conversationId)}/messages/${encodeURIComponent(messageId)}/branches/${branchIndex}/select`,
    {
      method: "POST",
      credentials: "include",
      headers: getAuthHeaders(),
    }
  );
  if (!res.ok) {
    throw new Error(`Failed to select message branch (${res.status})`);
  }
  return res.json() as Promise<PersistedMessage>;
}

export async function editConversationMessage(
  conversationId: string,
  messageId: string,
  content: string
): Promise<PersistedMessage> {
  const res = await fetch(
    `${API_BASE}/conversations/${encodeURIComponent(conversationId)}/messages/${encodeURIComponent(messageId)}`,
    {
      method: "PATCH",
      credentials: "include",
      headers: { "Content-Type": "application/json", ...getAuthHeaders() },
      body: JSON.stringify({ content }),
    }
  );
  if (!res.ok) throw new Error(await parseError(res, "Failed to edit message"));
  return res.json() as Promise<PersistedMessage>;
}
