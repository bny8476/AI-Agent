import { useEffect, useMemo, useState } from "react";
import "./SearchModal.css";

export interface ConversationSearchItem {
  conversationId: string;
  title: string;
  mode: "chat" | "codex";
  matchType: "title" | "message";
  messageRole?: "user" | "assistant";
  preview?: string;
}

interface SearchModalProps {
  isOpen: boolean;
  onClose: () => void;
  onSelect: (title: string) => void;
  recentItems: string[];
  projects: string[];
  conversationItems?: ConversationSearchItem[];
  onSelectConversation?: (item: ConversationSearchItem) => void;
}

const MAX_RESULTS = 20;

export function SearchModal({
  isOpen,
  onClose,
  onSelect,
  recentItems,
  projects,
  conversationItems = [],
  onSelectConversation,
}: SearchModalProps) {
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState<"All" | "Chats" | "Files" | "Projects">("All");

  useEffect(() => {
    if (!isOpen) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [isOpen, onClose]);

  const trimmed = query.trim().toLowerCase();

  const matchedConversations = useMemo(() => {
    if (filter !== "All" && filter !== "Chats") return [];
    const seen = new Set<string>();
    const out: ConversationSearchItem[] = [];
    for (const item of conversationItems) {
      if (seen.has(item.conversationId)) continue;
      const titleMatch = item.title.toLowerCase().includes(trimmed);
      const previewMatch = Boolean(item.preview && item.preview.toLowerCase().includes(trimmed));
      if (!trimmed || titleMatch || previewMatch) {
        seen.add(item.conversationId);
        out.push(item);
        if (out.length >= MAX_RESULTS) break;
      }
    }
    return out;
  }, [conversationItems, filter, trimmed]);

  const legacyResults = useMemo(() => {
    if (conversationItems.length > 0 && (filter === "Chats" || filter === "All")) {
      if (filter === "Chats") return [];
      const extraPool = projects;
      return extraPool
        .filter((item) => item.toLowerCase().includes(trimmed))
        .slice(0, Math.max(0, MAX_RESULTS - matchedConversations.length));
    }
    const pool =
      filter === "Projects"
        ? projects
        : filter === "Chats"
        ? recentItems
        : filter === "Files"
        ? ["README.md", "backend/app/main.py", "frontend/src/App.tsx"]
        : [...recentItems.slice(0, 4), ...projects];
    return pool
      .filter((item) => item.toLowerCase().includes(trimmed))
      .slice(0, MAX_RESULTS);
  }, [conversationItems.length, filter, matchedConversations.length, projects, recentItems, trimmed]);

  if (!isOpen) return null;

  const hasAny = matchedConversations.length > 0 || legacyResults.length > 0;

  return (
    <div className="search-modal-backdrop" onClick={onClose}>
      <div
        className="search-modal-card"
        role="dialog"
        aria-modal="true"
        aria-label="Search conversations"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="search-modal-input-row">
          <span className="search-modal-icon">⌕</span>
          <input
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search conversations..."
            autoFocus
          />
        </div>

        <div className="search-modal-body">
          <div className="search-modal-tabs">
            {(["All", "Chats", "Files", "Projects"] as const).map((tab) => (
              <button
                key={tab}
                type="button"
                className={filter === tab ? "search-tab search-tab-active" : "search-tab"}
                onClick={() => setFilter(tab)}
              >
                {tab}
              </button>
            ))}
          </div>

          <div className="search-modal-section-label">
            {conversationItems.length > 0 ? "CONVERSATIONS & RESULTS" : "RECENT SEARCHES"}
          </div>

          <div className="search-modal-list">
            {!hasAny ? (
              <div className="search-modal-empty">No matching results.</div>
            ) : (
              <>
                {matchedConversations.map((item) => (
                  <button
                    key={`${item.mode}-${item.conversationId}`}
                    type="button"
                    className="search-modal-item"
                    onClick={() => {
                      if (onSelectConversation) {
                        onSelectConversation(item);
                      } else {
                        onSelect(item.title);
                      }
                      onClose();
                    }}
                  >
                    <div className="search-modal-item-left">
                      <span className="search-modal-item-icon">◯</span>
                      <div>
                        <div className="search-modal-item-title">{item.title || "Untitled"}</div>
                        <div className="search-modal-item-sub">
                          {item.mode === "codex" ? "Codex" : "Chat"}
                          {item.preview ? ` · ${item.preview}` : ""}
                        </div>
                      </div>
                    </div>
                    <span className="search-modal-arrow">↗</span>
                  </button>
                ))}
                {legacyResults.map((item) => (
                  <button
                    key={item}
                    type="button"
                    className="search-modal-item"
                    onClick={() => {
                      onSelect(item);
                      onClose();
                    }}
                  >
                    <div className="search-modal-item-left">
                      <span className="search-modal-item-icon">◯</span>
                      <div>
                        <div className="search-modal-item-title">{item}</div>
                        <div className="search-modal-item-sub">Project / File</div>
                      </div>
                    </div>
                    <span className="search-modal-arrow">↗</span>
                  </button>
                ))}
              </>
            )}
          </div>
        </div>

        <div className="search-modal-footer">
          <span>↑↓ Navigate</span>
          <span>Esc Close</span>
          <span>⌘ Open</span>
        </div>
      </div>
    </div>
  );
}
