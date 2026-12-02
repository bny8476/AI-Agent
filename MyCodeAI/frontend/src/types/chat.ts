export type ChatRole = "system" | "user" | "assistant";

export interface ChatMessage {
  role: ChatRole;
  content: string;
}

export interface ChatRequest {
  message: string;
  history: ChatMessage[];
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
