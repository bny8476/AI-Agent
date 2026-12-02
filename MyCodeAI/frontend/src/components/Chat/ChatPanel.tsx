import { FormEvent, useState } from "react";
import { sendChatMessage } from "../../services/api";
import { AppMode, ChatMessage } from "../../types/chat";

interface ChatPanelProps {
  mode: AppMode;
  projectId?: string | null;
}

export function ChatPanel({ mode, projectId }: ChatPanelProps) {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    const trimmed = input.trim();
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
      setMessages((prev) => [...prev, { role: "assistant", content: res.reply }]);
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Failed to reach backend.";
      setError(msg);
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="chat-panel">
      <div className="chat-messages">
        {messages.length === 0 ? (
          <div className="empty-state">
            <h2>{mode === "chat" ? "🧠 ChatGPT" : "💻 Codex"}</h2>
            <p>
              {mode === "chat"
                ? "How can I help you today?"
                : "What should I work on?"}
            </p>
          </div>
        ) : (
          messages.map((msg, idx) => (
            <div key={idx} className={`message message-${msg.role}`}>
              <div className="message-role">{msg.role === "user" ? "You" : "MyCodeAI"}</div>
              <pre className="message-content">{msg.content}</pre>
            </div>
          ))
        )}
        {loading && (
          <div className="message message-assistant">
            <div className="message-role">MyCodeAI</div>
            <div className="message-content">Thinking...</div>
          </div>
        )}
      </div>

      {error && <div className="error-banner">{error}</div>}

      <form className="chat-input-form" onSubmit={handleSubmit}>
        <textarea
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder="Ask a programming question..."
          rows={3}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              void handleSubmit(e);
            }
          }}
        />
        <button type="submit" disabled={loading || !input.trim()}>
          {loading ? "Sending..." : "Send"}
        </button>
      </form>
    </div>
  );
}
