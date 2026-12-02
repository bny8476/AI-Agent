export type ChatRole = "system" | "user" | "assistant";
export type AppMode = "chat" | "codex";

export interface ChatMessage {
  role: ChatRole;
  content: string;
}

export interface ChatRequest {
  message: string;
  history: ChatMessage[];
  mode?: AppMode;
  project_id?: string | null;
}

export interface ChatResponse {
  reply: string;
  model: string;
  provider: string;
  usage: Record<string, unknown>;
  request_id: string;
}

export interface HealthResponse {
  status: string;
  app_name: string;
  provider: string;
  model: string;
}
