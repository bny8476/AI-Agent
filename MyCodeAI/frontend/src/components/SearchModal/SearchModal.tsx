import { useEffect, useState } from "react";
import "./SearchModal.css";

interface SearchModalProps {
  isOpen: boolean;
  onClose: () => void;
  onSelect: (title: string) => void;
  recentItems: string[];
  projects: string[];
}

export function SearchModal({
  isOpen,
  onClose,
  onSelect,
  recentItems,
  projects,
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

  if (!isOpen) return null;

  const pool =
    filter === "Projects"
      ? projects
      : filter === "Chats"
      ? recentItems
      : filter === "Files"
      ? ["README.md", "backend/app/main.py", "frontend/src/App.tsx"]
      : [...recentItems.slice(0, 4), ...projects];

  const results = pool.filter((item) =>
    item.toLowerCase().includes(query.trim().toLowerCase())
  );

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

          <div className="search-modal-section-label">RECENT SEARCHES</div>

          <div className="search-modal-list">
            {results.length === 0 ? (
              <div className="search-modal-empty">No matching results.</div>
            ) : (
              results.map((item) => (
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
                      <div className="search-modal-item-sub">Yesterday · 12 messages</div>
                    </div>
                  </div>
                  <span className="search-modal-arrow">↗</span>
                </button>
              ))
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
