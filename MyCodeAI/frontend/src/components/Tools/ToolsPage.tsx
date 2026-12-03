import { useState, type ReactNode } from "react";
import "./ToolsPage.css";

interface ConnectorItem {
  id: string;
  name: string;
  category: string;
  description: string;
  connected: boolean;
  icon: ReactNode;
}

interface SkillItem {
  id: string;
  name: string;
  category: string;
  description: string;
  added: boolean;
}

const INITIAL_SKILLS: SkillItem[] = [
  {
    id: "doc-analysis",
    name: "Document Analysis",
    category: "Reading",
    description: "Extract key clauses, risks, and summaries from contracts, PDFs, and legal documents instantly.",
    added: true,
  },
  {
    id: "web-research",
    name: "Web Research",
    category: "Research",
    description: "Search the web in real time and synthesize information from multiple sources into one response.",
    added: false,
  },
  {
    id: "image-gen",
    name: "Image Generation",
    category: "Creative",
    description: "Generate product images, diagrams, and visual content directly inside your conversation.",
    added: true,
  },
];

const INITIAL_CONNECTORS: ConnectorItem[] = [
  {
    id: "github",
    name: "GitHub",
    category: "DevOps",
    description: "Read repos, open issues, review pull requests, and track code changes — all from the chat.",
    connected: true,
    icon: (
      <svg viewBox="0 0 24 24" width="22" height="22" fill="#181717">
        <path d="M12 0C5.37 0 0 5.37 0 12c0 5.31 3.435 9.795 8.205 11.385.6.105.825-.255.825-.57 0-.285-.015-1.23-.015-2.235-3.015.555-3.795-.735-4.035-1.41-.135-.345-.72-1.41-1.23-1.695-.42-.225-1.02-.78-.015-.795.945-.015 1.62.87 1.845 1.23 1.08 1.815 2.805 1.305 3.495.99.105-.78.42-1.305.765-1.605-2.67-.3-5.46-1.335-5.46-5.925 0-1.305.465-2.385 1.23-3.225-.12-.3-.54-1.53.12-3.18 0 0 1.005-.315 3.3 1.23.96-.27 1.98-.405 3-.405s2.04.135 3 .405c2.295-1.56 3.3-1.23 3.3-1.23.66 1.65.24 2.88.12 3.18.765.84 1.23 1.905 1.23 3.225 0 4.605-2.805 5.625-5.475 5.925.435.375.81 1.095.81 2.22 0 1.605-.015 2.895-.015 3.3 0 .315.225.69.825.57A12.02 12.02 0 0 0 24 12c0-6.63-5.37-12-12-12Z" />
      </svg>
    ),
  },
  {
    id: "slack",
    name: "Slack",
    category: "Comms",
    description: "Post summaries, send alerts, and query message history across your Slack workspaces.",
    connected: false,
    icon: (
      <svg viewBox="0 0 24 24" width="22" height="22">
        <path fill="#E01E5A" d="M5.042 15.165a2.528 2.528 0 0 1-2.52 2.523A2.528 2.528 0 0 1 0 15.165a2.527 2.527 0 0 1 2.522-2.52h2.52v2.52zm1.271 0a2.527 2.527 0 0 1 2.521-2.52 2.527 2.527 0 0 1 2.521 2.52v6.313A2.528 2.528 0 0 1 8.834 24a2.528 2.528 0 0 1-2.521-2.522v-6.313z" />
        <path fill="#36C5F0" d="M8.834 5.042a2.528 2.528 0 0 1-2.521-2.52A2.528 2.528 0 0 1 8.834 0a2.528 2.528 0 0 1 2.521 2.522v2.52H8.834zm0 1.271a2.528 2.528 0 0 1 2.521 2.521 2.528 2.528 0 0 1-2.521 2.521H2.522A2.528 2.528 0 0 1 0 8.834a2.528 2.528 0 0 1 2.522-2.521h6.312z" />
        <path fill="#2EB67D" d="M18.956 8.834a2.528 2.528 0 0 1 2.522-2.521A2.528 2.528 0 0 1 24 8.834a2.528 2.528 0 0 1-2.522 2.521h-2.522V8.834zm-1.268 0a2.528 2.528 0 0 1-2.523 2.521 2.527 2.527 0 0 1-2.52-2.521V2.522A2.527 2.527 0 0 1 15.165 0a2.528 2.528 0 0 1 2.523 2.522v6.312z" />
        <path fill="#ECB22E" d="M15.165 18.956a2.528 2.528 0 0 1 2.523 2.522A2.528 2.528 0 0 1 15.165 24a2.527 2.527 0 0 1-2.52-2.522v-2.522h2.52zm0-1.268a2.527 2.527 0 0 1-2.52-2.523 2.526 2.526 0 0 1 2.52-2.52h6.313A2.527 2.527 0 0 1 24 15.165a2.528 2.528 0 0 1-2.522 2.523h-6.313z" />
      </svg>
    ),
  },
  {
    id: "figma",
    name: "Figma",
    category: "Design",
    description: "Read design tokens, inspect components, and sync layout changes directly to your codebase.",
    connected: true,
    icon: (
      <svg viewBox="0 0 24 24" width="22" height="22">
        <path fill="#0ACF83" d="M8.5 24a3.5 3.5 0 0 0 3.5-3.5V17H8.5a3.5 3.5 0 0 0 0 7Z" />
        <path fill="#A259FF" d="M5 13.5A3.5 3.5 0 0 1 8.5 10H12v7H8.5A3.5 3.5 0 0 1 5 13.5Z" />
        <path fill="#F24E1E" d="M5 6.5A3.5 3.5 0 0 1 8.5 3H12v7H8.5A3.5 3.5 0 0 1 5 6.5Z" />
        <path fill="#FF7262" d="M12 3h3.5a3.5 3.5 0 1 1 0 7H12V3Z" />
        <path fill="#1ABCFE" d="M19 13.5a3.5 3.5 0 1 1-7 0 3.5 3.5 0 0 1 7 0Z" />
      </svg>
    ),
  },
  {
    id: "gcal",
    name: "Google Calendar",
    category: "Productivity",
    description: "Schedule meetings, set reminders, and get daily briefings based on your calendar.",
    connected: false,
    icon: (
      <svg viewBox="0 0 24 24" width="22" height="22">
        <rect x="2" y="3" width="20" height="19" rx="3" fill="#4285F4" />
        <rect x="5" y="7" width="14" height="12" rx="1.5" fill="#FFFFFF" />
        <text x="12" y="16" textAnchor="middle" fontSize="8.5" fontWeight="700" fill="#4285F4">
          31
        </text>
      </svg>
    ),
  },
  {
    id: "zendesk",
    name: "Zendesk",
    category: "Support",
    description: "Read, respond to, and auto-triage support tickets without leaving the conversation.",
    connected: true,
    icon: (
      <svg viewBox="0 0 24 24" width="22" height="22" fill="#03363D">
        <path d="M11 4.5v11.2L3 4.5h8Zm2 15V8.3l8 11.2h-8ZM3 19.5a4 4 0 0 1 8 0H3Zm18-15a4 4 0 0 1-8 0h8Z" />
      </svg>
    ),
  },
  {
    id: "stripe",
    name: "Stripe",
    category: "Finance",
    description: "Query payments, manage subscriptions, and get revenue insights through natural language.",
    connected: false,
    icon: (
      <svg viewBox="0 0 24 24" width="22" height="22">
        <rect width="24" height="24" rx="5" fill="#635BFF" />
        <path
          fill="#FFFFFF"
          d="M11.6 9.9c0-.7.6-1 1.5-1 1.3 0 2.9.4 4.2 1.1V6.3c-1.4-.5-2.8-.8-4.2-.8-3.4 0-5.7 1.8-5.7 4.8 0 4.7 6.4 3.9 6.4 5.9 0 .8-.7 1.1-1.7 1.1-1.5 0-3.4-.6-4.9-1.5v3.8c1.7.7 3.3 1 4.9 1 3.5 0 5.9-1.7 5.9-4.8-.1-5-6.4-4.1-6.4-5.9Z"
        />
      </svg>
    ),
  },
  {
    id: "notion",
    name: "Notion",
    category: "Productivity",
    description: "Read and write to your Notion workspace — sync databases, update docs, and create new pages.",
    connected: true,
    icon: (
      <svg viewBox="0 0 24 24" width="22" height="22">
        <rect x="2.5" y="2.5" width="19" height="19" rx="3" fill="#FFFFFF" stroke="#1F2937" strokeWidth="1.8" />
        <path fill="#1F2937" d="M8 17V7h2.1l4.1 6.3V7H16v10h-2l-4.2-6.5V17H8Z" />
      </svg>
    ),
  },
];

export function ToolsPage() {
  const [tab, setTab] = useState<"skills" | "connectors">("connectors");
  const [query, setQuery] = useState("");
  const [items, setItems] = useState<ConnectorItem[]>(INITIAL_CONNECTORS);
  const [skills, setSkills] = useState<SkillItem[]>(INITIAL_SKILLS);

  const filtered = items.filter(
    (item) =>
      item.name.toLowerCase().includes(query.toLowerCase()) ||
      item.category.toLowerCase().includes(query.toLowerCase())
  );

  const filteredSkills = skills.filter(
    (skill) =>
      skill.name.toLowerCase().includes(query.toLowerCase()) ||
      skill.category.toLowerCase().includes(query.toLowerCase())
  );

  function toggleConnect(id: string) {
    setItems((prev) =>
      prev.map((item) => (item.id === id ? { ...item, connected: !item.connected } : item))
    );
  }

  function toggleSkill(id: string) {
    setSkills((prev) =>
      prev.map((s) => (s.id === id ? { ...s, added: !s.added } : s))
    );
  }

  return (
    <div className="tools-page">
      <div className="tools-header">
        <div>
          <h1>Skills &amp; Connectors</h1>
          <p>Connect your AI assistant to the tools your team already uses.</p>
        </div>
        <button type="button" className="tools-marketplace-btn">
          Browse Marketplace
        </button>
      </div>

      <div className="tools-controls">
        <div className="tools-tab-group" role="tablist">
          <button
            type="button"
            role="tab"
            aria-selected={tab === "skills"}
            className={tab === "skills" ? "tools-tab tools-tab-active" : "tools-tab"}
            onClick={() => setTab("skills")}
          >
            Skills
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === "connectors"}
            className={tab === "connectors" ? "tools-tab tools-tab-active" : "tools-tab"}
            onClick={() => setTab("connectors")}
          >
            Connectors
          </button>
        </div>

        <div className="tools-search-wrap">
          <span className="tools-search-icon">⌕</span>
          <input
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder={tab === "connectors" ? "Search connectors..." : "Search skills..."}
          />
        </div>
      </div>

      <div className="tools-list">
        {tab === "skills"
          ? filteredSkills.map((skill) => (
              <div key={skill.id} className="tools-row">
                <div className="tools-row-left">
                  <div className="tools-icon-box">
                    <svg
                      viewBox="0 0 24 24"
                      width="18"
                      height="18"
                      fill="none"
                      stroke="#6b7280"
                      strokeWidth="1.8"
                      strokeLinecap="round"
                      strokeLinejoin="round"
                    >
                      <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8Z" />
                      <path d="M14 2v6h6" />
                    </svg>
                  </div>
                  <div>
                    <div className="tools-name-row">
                      <span className="tools-name">{skill.name}</span>
                      <span className="tools-category">{skill.category}</span>
                    </div>
                    <p className="tools-desc">{skill.description}</p>
                  </div>
                </div>

                <button
                  type="button"
                  onClick={() => toggleSkill(skill.id)}
                  className={skill.added ? "tools-status-connected" : "tools-status-connect"}
                >
                  {skill.added ? "● Added" : "Add →"}
                </button>
              </div>
            ))
          : filtered.map((item) => (
              <div key={item.id} className="tools-row">
                <div className="tools-row-left">
                  <div className="tools-icon-box">{item.icon}</div>
                  <div>
                    <div className="tools-name-row">
                      <span className="tools-name">{item.name}</span>
                      <span className="tools-category">{item.category}</span>
                    </div>
                    <p className="tools-desc">{item.description}</p>
                  </div>
                </div>

                <button
                  type="button"
                  onClick={() => toggleConnect(item.id)}
                  className={item.connected ? "tools-status-connected" : "tools-status-connect"}
                >
                  {item.connected ? "● Connected" : "Connect →"}
                </button>
              </div>
            ))}
      </div>
    </div>
  );
}
