export type ChatRole = "system" | "user" | "assistant";
export type AppMode = "chat" | "codex";
export type RagMode = "off" | "documents" | "code" | "all";

export interface ChatMessage {
  role: ChatRole;
  content: string;
  rag_error?: string | null;
}

export interface ChatRequest {
  message: string;
  history: ChatMessage[];
  mode?: AppMode;
  project_id?: string | null;
  workspace_token?: string;
  web_search?: boolean;
  rag_mode?: RagMode;
  rag_document_id?: string | null;
}

export interface WebSearchSource {
  title: string;
  url: string;
  snippet?: string;
  source?: string;
}

export interface WorkspaceExcerptItem {
  path: string;
  excerpt: string;
  truncated: boolean;
}

export interface ChatResponse {
  reply: string;
  model: string;
  provider: string;
  usage: Record<string, unknown>;
  request_id: string;
  web_search_used?: boolean;
  sources?: WebSearchSource[];
  web_search_error?: string | null;
  rag_used?: boolean;
  rag_error?: string | null;
  workspace_excerpts?: WorkspaceExcerptItem[] | null;
}

export interface HealthResponse {
  status: string;
  app_name: string;
  provider: string;
  model: string;
}
