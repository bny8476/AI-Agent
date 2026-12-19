import "./ChatSidebar.css";

interface ChatSidebarProps {
  isOpen: boolean;
  compactSidebar?: boolean;
  showSidebarLabels?: boolean;
  onClose: () => void;
  onNewChat: () => void;
}

const NAV_ITEMS = [
  { id: "new", label: "New chat", icon: "✎" },
  { id: "search", label: "Search", icon: "⌕" },
  { id: "tools", label: "Tools", icon: "⊞" },
  { id: "projects", label: "Projects", icon: "◫" },
  { id: "agents", label: "Agents", icon: "◈" },
  { id: "more", label: "More", icon: "⋯" },
];

const RECENT_CHATS = [
  "Review Q3 SaaS vendor contract",
  "Legal Review Automation",
  "Contract Abstraction Model",
  "Compliance Check System",
  "Due Diligence Platform",
  "Regulatory Updates Tracker",
];

export function ChatSidebar({
  isOpen,
  compactSidebar = false,
  showSidebarLabels = true,
  onClose,
  onNewChat,
}: ChatSidebarProps) {
  return (
    <>
      {isOpen && <div className="chat-sidebar-backdrop" onClick={onClose} />}
      <aside
        className={`chat-sidebar ${isOpen ? "chat-sidebar-open" : ""} ${
          compactSidebar ? "chat-sidebar-compact" : ""
        } ${!showSidebarLabels ? "chat-sidebar-hide-labels" : ""}`.trim()}
      >
        <div className="chat-sidebar-header">
          <div className="chat-sidebar-brand">
            <span className="signin-orb" aria-hidden="true" />
            <span>MyAI</span>
          </div>
          <button
            type="button"
            className="chat-sidebar-collapse"
            onClick={onClose}
            aria-label="Toggle sidebar"
          >
            ◧
          </button>
        </div>

        <nav className="chat-sidebar-nav">
          {NAV_ITEMS.map((item) => (
            <button
              key={item.id}
              type="button"
              aria-label={item.label}
              title={item.label}
              className={`chat-nav-item ${item.id === "new" ? "chat-nav-active" : ""}`}
              onClick={() => {
                if (item.id === "new") onNewChat();
                onClose();
              }}
            >
              <span className="chat-nav-icon">{item.icon}</span>
              <span>{item.label}</span>
            </button>
          ))}
        </nav>

        <div className="chat-sidebar-section">
          <div className="chat-section-header">
            <span>Projects</span>
            <button type="button" className="chat-section-add" aria-label="Add project">
              +
            </button>
          </div>
          <div className="chat-section-list">
            <button type="button" className="chat-list-item">
              ◫ AI Chatbot UI Kit
            </button>
            <button type="button" className="chat-list-item">
              ◫ E-Commerce Redesign
            </button>
          </div>
        </div>

        <div className="chat-sidebar-section chat-recent-section">
          <div className="chat-section-header">
            <span>Recent</span>
          </div>
          <div className="chat-section-list">
            {RECENT_CHATS.map((title) => (
              <button key={title} type="button" className="chat-list-item">
                {title}
              </button>
            ))}
          </div>
        </div>
      </aside>
    </>
  );
}
