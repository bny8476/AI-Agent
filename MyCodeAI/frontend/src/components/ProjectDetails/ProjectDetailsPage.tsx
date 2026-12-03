import { useState } from "react";
import { FileText, Folder, Link as LinkIcon, MessageSquare, PlayCircle } from "lucide-react";
import { AIPrompt } from "../AIPrompt/AIPrompt";
import "./ProjectDetailsPage.css";

interface ProjectDetailsPageProps {
  projectName: string;
  onBack: () => void;
  onStartConversation: (message: string, model: string) => void;
}

const PROJECT_CHATS = [
  "Legal Review Automation",
  "Contract Abstraction Model",
  "Risk Assessment Protocol",
  "Regulatory Update Dashboard",
];

const PROJECT_SOURCES = [
  { id: "s1", icon: <PlayCircle size={16} color="#ef4444" />, url: "https://youtu.be/b8ZX0xjG2u4?si=WbJO83AuCPyLFUID" },
  { id: "s2", icon: <FileText size={16} color="#3b82f6" />, url: "https://docs.google.com/document/d/1tvhjz4KE2fJKUAMZIfFWanSK_JbrEThbt-F..." },
  { id: "s3", icon: <LinkIcon size={16} color="#6b7280" />, url: "https://shopify.dev/docs/storefronts" },
];

const PROJECT_ARTIFACTS = [
  { id: "a1", name: "vendor_agreement.ts", updated: "Edited 3 weeks ago", badge: "TS" },
  { id: "a2", name: "vendor_agreement.ts", updated: "Edited 3 weeks ago", badge: "TS" },
  { id: "a3", name: "schema_migration.sql", updated: "Edited 2 days ago", badge: "SQL" },
];

export function ProjectDetailsPage({
  projectName,
  onBack,
  onStartConversation,
}: ProjectDetailsPageProps) {
  const [tab, setTab] = useState<"chats" | "sources">("chats");
  const [search, setSearch] = useState("");
  const filteredChats = PROJECT_CHATS.filter((c) =>
    c.toLowerCase().includes(search.trim().toLowerCase())
  );

  return (
    <div className="project-details-page">
      <div className="project-details-top">
        <button
          type="button"
          className="project-back-btn"
          onClick={onBack}
          aria-label="Back"
        >
          ←
        </button>
        <span className="project-details-heading">Project Details</span>
      </div>

      <div className="project-title-bar">
        <div className="project-title-left">
          <Folder size={20} className="project-folder-icon" />
          <h2>{projectName}</h2>
        </div>
        <div className="project-title-actions">
          <button type="button" className="project-action-pill">
            ↗ Share
          </button>
          <button type="button" className="project-action-circle" aria-label="More">
            ⋯
          </button>
        </div>
      </div>

      <div className="project-composer-wrap">
        <AIPrompt
          headerText=""
          popoverSide="bottom"
          placeholder={`Start a new conversation in ${projectName}`}
          onSubmit={(val, model) => onStartConversation(val, model)}
        />
      </div>

      <div className="project-body-grid">
        <div className="project-left-col">
          <div className="project-search-box">
            <span>⌕</span>
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search conversations..."
            />
          </div>

          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: "1rem" }}>
            <div className="project-tabs" style={{ marginBottom: 0 }}>
              <button
                type="button"
                className={tab === "chats" ? "project-tab project-tab-active" : "project-tab"}
                onClick={() => setTab("chats")}
              >
                Chats
              </button>
              <button
                type="button"
                className={tab === "sources" ? "project-tab project-tab-active" : "project-tab"}
                onClick={() => setTab("sources")}
              >
                Sources
              </button>
            </div>
            {tab === "sources" && (
              <button type="button" className="privacy-link-btn">
                + Add more sources
              </button>
            )}
          </div>

          {tab === "chats" ? (
            <div className="project-chat-list">
              {filteredChats.map((title) => (
                <button
                  key={title}
                  type="button"
                  className="project-chat-row"
                  onClick={() => onStartConversation(title, "Claude Opus 5.5")}
                >
                  <div className="project-chat-row-left">
                    <MessageSquare size={16} className="project-chat-icon" />
                    <div>
                      <div className="project-chat-title">{title}</div>
                      <div className="project-chat-sub">Yesterday · 12 messages</div>
                    </div>
                  </div>
                  <span className="project-chat-arrow">↗</span>
                </button>
              ))}
            </div>
          ) : (
            <div className="project-chat-list">
              {PROJECT_SOURCES.map((src) => (
                <a
                  key={src.id}
                  href={src.url}
                  target="_blank"
                  rel="noreferrer"
                  className="project-chat-row"
                  style={{ textDecoration: "none" }}
                >
                  <div className="project-chat-row-left" style={{ minWidth: 0 }}>
                    {src.icon}
                    <span className="project-chat-title" style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                      {src.url}
                    </span>
                  </div>
                  <span className="project-chat-arrow">↗</span>
                </a>
              ))}
            </div>
          )}
        </div>

        <div className="project-artifacts-card">
          <div className="project-artifacts-header">
            <span>Artifacts</span>
            <span className="project-artifacts-count">{PROJECT_ARTIFACTS.length}</span>
          </div>
          <div className="project-artifacts-list">
            {PROJECT_ARTIFACTS.map((art) => (
              <div key={art.id} className="artifact-preview-card">
                <div className="artifact-preview-thumb">
                  <span className="artifact-ts-badge">{art.badge}</span>
                </div>
                <div className="artifact-preview-footer">
                  <div>
                    <div className="project-chat-title">{art.name}</div>
                    <div className="project-chat-sub">{art.updated}</div>
                  </div>
                  <span className="project-chat-arrow">↗</span>
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
