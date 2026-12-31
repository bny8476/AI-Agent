import { FormEvent, useState } from "react";
import { sendChatMessage } from "../../services/api";
import { AppMode, ChatMessage } from "../../types/chat";
import "./ChatPanel.css";

const SUGGESTED_PROMPTS = [
  "Write a cold outreach email",
  "Research a competitor market",
  "Debug this Python error",
  "Analyse a CSV file",
  "Review a PDF contract",
  "Suggest a brand Color Palette",
];

interface ChatPanelProps {
  mode: AppMode;
  projectId?: string | null;
  modelLabel?: string;
}

export function ChatPanel({ mode, projectId, modelLabel = "Claude Sonnet 4" }: ChatPanelProps) {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submitPrompt(text: string) {
    const trimmed = text.trim();
    if (!trimmed || loading) return;

    const userMsg: ChatMessage = { role: "user", content: trimmed };
    const nextHistory = [...messages];
    setMessages((prev) => [...prev, userMsg]);
    setInput("");
    setError(null);
    setLoading(true);

    try {
      const res = await sendChatMessage({
        message: trimmed,
        history: nextHistory,
        mode,
        project_id: projectId,
      });
      setMessages((prev) => [...prev, { role: "assistant", content: res.reply, rag_error: res.rag_error }]);
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Failed to reach backend.";
      setError(msg);
    } finally {
      setLoading(false);
    }
  }

  function handleSubmit(e: FormEvent) {
    e.preventDefault();
    void submitPrompt(input);
  }

  return (
    <div className={`chat-canvas ${mode === "codex" ? "chat-canvas-compact" : ""}`}>
      {messages.length === 0 ? (
        <div className="chat-empty-hero">
          <div className="chat-orb-glow" aria-hidden="true">
            <div className="chat-orb-sphere" />
          </div>
          <h1 className="chat-empty-title">
            {mode === "chat" ? "Hello! What can I help you with?" : "💻 Codex"}
          </h1>
          <p className="chat-empty-sub">
            {mode === "chat"
              ? "Ask me anything, or pick a prompt to get started."
              : "What should I work on?"}
          </p>

          {mode === "chat" && (
            <div className="prompt-pills-grid">
              {SUGGESTED_PROMPTS.map((prompt) => (
                <button
                  key={prompt}
                  type="button"
                  className="prompt-pill"
                  onClick={() => void submitPrompt(prompt)}
                >
                  {prompt}
                </button>
              ))}
            </div>
          )}
        </div>
      ) : (
        <div className="chat-messages">
          {messages.map((msg, idx) => (
            <div key={idx} className={`message message-${msg.role}`}>
              <div className="message-role">{msg.role === "user" ? "You" : "MyAI"}</div>
              <pre className="message-content">{msg.content}</pre>
              {msg.role === "assistant" && typeof msg.rag_error === "string" && msg.rag_error.trim() !== "" && (
                <div className="rag-degraded-warning" role="status">
                  RAG retrieval was unavailable for this response. The answer may not include information from your documents or code.
                </div>
              )}
            </div>
          ))}
          {loading && (
            <div className="message message-assistant">
              <div className="message-role">MyAI</div>
              <div className="message-content">Thinking...</div>
            </div>
          )}
        </div>
      )}

      {error && <div className="error-banner">{error}</div>}

      <div className="composer-wrap">
        <form className="composer-box" onSubmit={handleSubmit}>
          <textarea
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder="Ask anything or drop a file..."
            rows={2}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                void submitPrompt(input);
              }
            }}
          />
          <div className="composer-toolbar">
            <div className="composer-left-pills">
              <span className="composer-chip">{modelLabel}</span>
              <span className="composer-chip">
                {mode === "chat" ? "Main Agent" : "Codex Agent"}
              </span>
            </div>
            <button
              type="submit"
              className="composer-send-btn"
              disabled={loading || !input.trim()}
              aria-label="Send message"
            >
              ↑
            </button>
          </div>
        </form>
        <div className="composer-disclaimer">
          AI can make mistakes. Always verify important information.
        </div>
      </div>
    </div>
  );
}
