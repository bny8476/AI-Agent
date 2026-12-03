import { useState } from "react";
import { Bell, CreditCard, KeyRound, Palette, Settings, Shield } from "lucide-react";
import "./SettingsPage.css";
import { ThemeSelector } from "./ThemeSelector";

interface SettingsPageProps {
  userName: string;
  onClose: () => void;
}

const SETTINGS_TABS = [
  { id: "general", label: "General", icon: <Settings size={16} /> },
  { id: "appearance", label: "Appearance", icon: <Palette size={16} /> },
  { id: "notifications", label: "Notifications", icon: <Bell size={16} /> },
  { id: "privacy", label: "Privacy & Security", icon: <Shield size={16} /> },
  { id: "api", label: "API Keys", icon: <KeyRound size={16} /> },
  { id: "billing", label: "Billing & Plans", icon: <CreditCard size={16} /> },
];

export function SettingsPage({ userName, onClose }: SettingsPageProps) {
  const [activeTab, setActiveTab] = useState("general");
  const [defaultModel, setDefaultModel] = useState("Claude Sonnet 4");
  const [systemLang, setSystemLang] = useState("English");
  const [streaming, setStreaming] = useState(true);
  const [followUps, setFollowUps] = useState(true);
  const [saveHistory, setSaveHistory] = useState(true);
  const [citations, setCitations] = useState(false);
  const [fontSize, setFontSize] = useState<"Small" | "Default" | "Large" | "Extra Large">("Default");
  const [compactSidebar, setCompactSidebar] = useState(false);
  const [showSidebarLabels, setShowSidebarLabels] = useState(true);
  const [showTimestamps, setShowTimestamps] = useState(true);
  const [reduceMotion, setReduceMotion] = useState(false);
  const [emailComplete, setEmailComplete] = useState(true);
  const [weeklyDigest, setWeeklyDigest] = useState(true);
  const [productUpdates, setProductUpdates] = useState(true);
  const [agentUpdates, setAgentUpdates] = useState(true);
  const [connectorActivity, setConnectorActivity] = useState(false);
  const [quietHoursEnabled, setQuietHoursEnabled] = useState(false);
  const [googleLinked, setGoogleLinked] = useState(true);
  const [githubLinked, setGithubLinked] = useState(false);
  const [appleLinked, setAppleLinked] = useState(false);
  const [improveAi, setImproveAi] = useState(true);
  const [shareAnalytics, setShareAnalytics] = useState(false);
  const [apiKeys, setApiKeys] = useState([
    { id: "1", name: "Production API Key", masked: "sk-ag •••• 3kF9", lastUsed: "2 hours ago", status: "Active" },
    { id: "2", name: "Development Key", masked: "sk-ag •••• xN2m", lastUsed: "3 days ago", status: "Active" },
    { id: "3", name: "CI/CD Pipeline", masked: "sk-ag •••• pQ7z", lastUsed: "14 days ago", status: "Expiring soon" },
  ]);
  const [webhook1, setWebhook1] = useState(true);
  const [webhook2, setWebhook2] = useState(false);
  const [webhook3, setWebhook3] = useState(false);
  const [themeValue, setThemeValue] = useState<string>(() => {
    const saved = localStorage.getItem("myai-theme");
    return saved === "light" ? "light" : "dark";
  });

  function handleThemeChange(next: string) {
    const apply = () => {
      setThemeValue(next);
      document.documentElement.setAttribute("data-theme", next);
      localStorage.setItem("myai-theme", next);
    };

    const doc = document as Document & {
      startViewTransition?: (cb: () => void) => { ready: Promise<void> };
    };

    if (!doc.startViewTransition) {
      apply();
      return;
    }

    const activeEl = document.activeElement as HTMLElement | null;
    const rect = activeEl?.getBoundingClientRect();
    const x = rect ? rect.left + rect.width / 2 : window.innerWidth / 2;
    const y = rect ? rect.top + rect.height / 2 : window.innerHeight / 2;
    const maxRadius = Math.hypot(
      Math.max(x, window.innerWidth - x),
      Math.max(y, window.innerHeight - y)
    );

    const transition = doc.startViewTransition(apply);
    transition.ready
      .then(() => {
        document.documentElement.animate(
          {
            clipPath: [
              `circle(0px at ${x}px ${y}px)`,
              `circle(${maxRadius}px at ${x}px ${y}px)`,
            ],
          },
          {
            duration: 420,
            easing: "ease-in-out",
            pseudoElement: "::view-transition-new(root)",
          }
        );
      })
      .catch(() => {
        // Ignore if view transition is skipped
      });
  }

  function handleFontSizeChange(size: "Small" | "Default" | "Large" | "Extra Large") {
    setFontSize(size);
    const map = { Small: "14px", Default: "16px", Large: "17px", "Extra Large": "18px" };
    document.documentElement.style.fontSize = map[size];
  }

  return (
    <div className="settings-layout">
      <aside className="settings-nav">
        <div className="settings-nav-header">
          <span>Settings</span>
          <button type="button" className="settings-close-btn" onClick={onClose}>
            ✕
          </button>
        </div>
        <div className="settings-nav-list">
          {SETTINGS_TABS.map((tab) => (
            <button
              key={tab.id}
              type="button"
              className={`settings-nav-item ${activeTab === tab.id ? "settings-nav-active" : ""}`}
              onClick={() => setActiveTab(tab.id)}
            >
              <span>{tab.icon}</span>
              <span>{tab.label}</span>
            </button>
          ))}
        </div>
      </aside>

      <div className="settings-content">
        {activeTab === "appearance" ? (
          <div className="appearance-wrap">
            <section className="settings-section">
              <h2>Appearance</h2>
              <p className="settings-desc">Customise how Agentra looks and feels.</p>

              <div className="appearance-block">
                <div className="settings-row-title">Theme</div>
                <div className="settings-row-sub" style={{ marginBottom: "0.85rem" }}>
                  Choose your preferred colour theme.
                </div>
                <ThemeSelector value={themeValue} onChange={handleThemeChange} />
              </div>

              <div className="appearance-block">
                <div className="settings-row-title">Font Size</div>
                <div className="settings-row-sub" style={{ marginBottom: "0.75rem" }}>
                  Adjust the text size across the interface.
                </div>
                <div className="font-size-pills" role="radiogroup" aria-label="Font Size">
                  {(["Small", "Default", "Large", "Extra Large"] as const).map((size) => (
                    <button
                      key={size}
                      type="button"
                      role="radio"
                      aria-checked={fontSize === size}
                      className={fontSize === size ? "font-pill font-pill-active" : "font-pill"}
                      onClick={() => handleFontSizeChange(size)}
                    >
                      {size}
                    </button>
                  ))}
                </div>
              </div>
            </section>

            <section className="settings-section">
              <div className="settings-group-label">Sidebar</div>
              <div className="settings-rows">
                <div className="settings-row">
                  <div>
                    <div className="settings-row-title">Compact Sidebar</div>
                    <div className="settings-row-sub">
                      Reduce sidebar width for more content space.
                    </div>
                  </div>
                  <label className="toggle-switch">
                    <input
                      type="checkbox"
                      checked={compactSidebar}
                      onChange={(e) => setCompactSidebar(e.target.checked)}
                    />
                    <span className="toggle-slider" />
                  </label>
                </div>

                <div className="settings-row">
                  <div>
                    <div className="settings-row-title">Show Sidebar Labels</div>
                    <div className="settings-row-sub">
                      Display text labels alongside navigation icons.
                    </div>
                  </div>
                  <label className="toggle-switch">
                    <input
                      type="checkbox"
                      checked={showSidebarLabels}
                      onChange={(e) => setShowSidebarLabels(e.target.checked)}
                    />
                    <span className="toggle-slider" />
                  </label>
                </div>
              </div>
            </section>

            <section className="settings-section">
              <div className="settings-group-label">Chat</div>
              <div className="settings-rows">
                <div className="settings-row">
                  <div>
                    <div className="settings-row-title">Show Timestamps</div>
                    <div className="settings-row-sub">Display time on each message.</div>
                  </div>
                  <label className="toggle-switch">
                    <input
                      type="checkbox"
                      checked={showTimestamps}
                      onChange={(e) => setShowTimestamps(e.target.checked)}
                    />
                    <span className="toggle-slider" />
                  </label>
                </div>

                <div className="settings-row">
                  <div>
                    <div className="settings-row-title">Reduce Motion</div>
                    <div className="settings-row-sub">
                      Minimise animations across the interface.
                    </div>
                  </div>
                  <label className="toggle-switch">
                    <input
                      type="checkbox"
                      checked={reduceMotion}
                      onChange={(e) => setReduceMotion(e.target.checked)}
                    />
                    <span className="toggle-slider" />
                  </label>
                </div>
              </div>
            </section>
          </div>
        ) : activeTab === "notifications" ? (
          <div className="appearance-wrap">
            <section className="settings-section">
              <h2>Notifications</h2>
              <p className="settings-desc">Control when and how Agentra notifies you.</p>
            </section>

            <section className="settings-section">
              <div className="settings-group-label">Email notifications</div>
              <div className="settings-rows">
                <div className="settings-row">
                  <div>
                    <div className="settings-row-title">AI Response Complete</div>
                    <div className="settings-row-sub">
                      Get notified when a long-running task finishes.
                    </div>
                  </div>
                  <label className="toggle-switch">
                    <input
                      type="checkbox"
                      checked={emailComplete}
                      onChange={(e) => setEmailComplete(e.target.checked)}
                    />
                    <span className="toggle-slider" />
                  </label>
                </div>

                <div className="settings-row">
                  <div>
                    <div className="settings-row-title">Weekly Digest</div>
                    <div className="settings-row-sub">
                      A summary of your activity and usage each week.
                    </div>
                  </div>
                  <label className="toggle-switch">
                    <input
                      type="checkbox"
                      checked={weeklyDigest}
                      onChange={(e) => setWeeklyDigest(e.target.checked)}
                    />
                    <span className="toggle-slider" />
                  </label>
                </div>

                <div className="settings-row">
                  <div>
                    <div className="settings-row-title">Product Updates</div>
                    <div className="settings-row-sub">
                      New features, improvements, and announcements.
                    </div>
                  </div>
                  <label className="toggle-switch">
                    <input
                      type="checkbox"
                      checked={productUpdates}
                      onChange={(e) => setProductUpdates(e.target.checked)}
                    />
                    <span className="toggle-slider" />
                  </label>
                </div>
              </div>
            </section>

            <section className="settings-section">
              <div className="settings-group-label">In-app notifications</div>
              <div className="settings-rows">
                <div className="settings-row">
                  <div>
                    <div className="settings-row-title">Agent Task Updates</div>
                    <div className="settings-row-sub">
                      Progress and completion alerts from your AI agents.
                    </div>
                  </div>
                  <label className="toggle-switch">
                    <input
                      type="checkbox"
                      checked={agentUpdates}
                      onChange={(e) => setAgentUpdates(e.target.checked)}
                    />
                    <span className="toggle-slider" />
                  </label>
                </div>

                <div className="settings-row">
                  <div>
                    <div className="settings-row-title">Connector Activity</div>
                    <div className="settings-row-sub">
                      When connected apps perform or trigger actions.
                    </div>
                  </div>
                  <label className="toggle-switch">
                    <input
                      type="checkbox"
                      checked={connectorActivity}
                      onChange={(e) => setConnectorActivity(e.target.checked)}
                    />
                    <span className="toggle-slider" />
                  </label>
                </div>

                <div className="settings-row">
                  <div>
                    <div className="settings-row-title">Quiet Hours</div>
                    <div className="settings-row-sub">22:00</div>
                  </div>
                  <button
                    type="button"
                    className="settings-pill-btn"
                    onClick={() => setQuietHoursEnabled((q) => !q)}
                  >
                    {quietHoursEnabled ? "Enabled" : "Enable"}
                  </button>
                </div>
              </div>
            </section>
          </div>
        ) : activeTab === "privacy" ? (
          <div className="appearance-wrap">
            <section className="settings-section">
              <h2>Privacy &amp; Security</h2>
              <p className="settings-desc">Manage your account security and privacy preferences.</p>
            </section>

            <section className="settings-section">
              <div className="settings-group-label">Linked social accounts</div>
              <div className="settings-rows">
                <div className="settings-row">
                  <div className="settings-row-title">Google</div>
                  <div style={{ display: "flex", gap: "0.5rem", alignItems: "center" }}>
                    {googleLinked && <span className="badge-green">Linked</span>}
                    <button
                      type="button"
                      className={googleLinked ? "settings-pill-btn" : "privacy-link-btn"}
                      onClick={() => setGoogleLinked((v) => !v)}
                    >
                      {googleLinked ? "Unlink" : "Link"}
                    </button>
                  </div>
                </div>

                <div className="settings-row">
                  <div className="settings-row-title">GitHub</div>
                  <div style={{ display: "flex", gap: "0.5rem", alignItems: "center" }}>
                    {githubLinked && <span className="badge-green">Linked</span>}
                    <button
                      type="button"
                      className={githubLinked ? "settings-pill-btn" : "privacy-link-btn"}
                      onClick={() => setGithubLinked((v) => !v)}
                    >
                      {githubLinked ? "Unlink" : "Link"}
                    </button>
                  </div>
                </div>

                <div className="settings-row">
                  <div className="settings-row-title">Apple</div>
                  <div style={{ display: "flex", gap: "0.5rem", alignItems: "center" }}>
                    {appleLinked && <span className="badge-green">Linked</span>}
                    <button
                      type="button"
                      className={appleLinked ? "settings-pill-btn" : "privacy-link-btn"}
                      onClick={() => setAppleLinked((v) => !v)}
                    >
                      {appleLinked ? "Unlink" : "Link"}
                    </button>
                  </div>
                </div>
              </div>

              <div className="twofa-card">
                <div>
                  <div className="settings-row-title">Two-factor authentication</div>
                  <div className="settings-row-sub">
                    Add an extra layer of security to your account.
                  </div>
                </div>
                <span className="badge-green">Enabled</span>
              </div>
            </section>

            <section className="settings-section">
              <div className="settings-group-label">Active sessions</div>
              <div className="settings-rows">
                <div className="settings-row">
                  <div>
                    <div className="settings-row-title">MacBook Pro · Chrome</div>
                    <div className="settings-row-sub">Milan, Italy · Current session</div>
                  </div>
                  <span className="badge-green">Current session</span>
                </div>
                <div className="settings-row">
                  <div>
                    <div className="settings-row-title">iPhone 15 Pro · Safari</div>
                    <div className="settings-row-sub">Milan, Italy · 2 hours ago</div>
                  </div>
                  <span className="badge-red">Milan, Italy · 2 hours ago</span>
                </div>
                <div className="settings-row">
                  <div>
                    <div className="settings-row-title">iPad Air · Agentra App</div>
                    <div className="settings-row-sub">Rome, Italy · Yesterday</div>
                  </div>
                  <span className="badge-red">Rome, Italy · Yesterday</span>
                </div>
              </div>
            </section>

            <section className="settings-section">
              <div className="settings-group-label">Privacy</div>
              <div className="settings-rows">
                <div className="settings-row">
                  <div>
                    <div className="settings-row-title">Use conversation data to improve AI</div>
                    <div className="settings-row-sub">
                      Allow Agentra to learn from your conversations.
                    </div>
                  </div>
                  <label className="toggle-switch">
                    <input
                      type="checkbox"
                      checked={improveAi}
                      onChange={(e) => setImproveAi(e.target.checked)}
                    />
                    <span className="toggle-slider" />
                  </label>
                </div>

                <div className="settings-row">
                  <div>
                    <div className="settings-row-title">Share analytics</div>
                    <div className="settings-row-sub">
                      Help improve the product with anonymous usage data.
                    </div>
                  </div>
                  <label className="toggle-switch">
                    <input
                      type="checkbox"
                      checked={shareAnalytics}
                      onChange={(e) => setShareAnalytics(e.target.checked)}
                    />
                    <span className="toggle-slider" />
                  </label>
                </div>
              </div>

              <div className="danger-card">
                <div>
                  <div className="danger-title">Delete account</div>
                  <div className="danger-sub">
                    Permanently delete your account and all data. This cannot be undone.
                  </div>
                </div>
                <button type="button" className="danger-btn">
                  Delete account
                </button>
              </div>
            </section>
          </div>
        ) : activeTab === "billing" ? (
          <div className="appearance-wrap">
            <section className="settings-section">
              <h2>Billing &amp; Plans</h2>
              <p className="settings-desc">Manage your subscription and payment details.</p>

              <div className="billing-top-grid">
                <div className="billing-plan-card">
                  <div>
                    <div className="settings-row-sub">Current plan</div>
                    <div className="billing-plan-name">Agentra Pro</div>
                    <div className="settings-row-sub">$18/month · Renews on June 12, 2026</div>
                  </div>
                  <button type="button" className="privacy-link-btn">
                    ⚙ Manage plan
                  </button>
                </div>

                <div className="billing-usage-card">
                  <div className="settings-row-title" style={{ marginBottom: "0.75rem" }}>
                    Usage this month
                  </div>
                  <div className="usage-item">
                    <div className="usage-label-row">
                      <span>Tokens</span>
                      <span>9M / 100M</span>
                    </div>
                    <div className="usage-track">
                      <div className="usage-fill" style={{ width: "9%" }} />
                    </div>
                  </div>
                  <div className="usage-item">
                    <div className="usage-label-row">
                      <span>AI Agents</span>
                      <span>28 / 50</span>
                    </div>
                    <div className="usage-track">
                      <div className="usage-fill" style={{ width: "56%" }} />
                    </div>
                  </div>
                  <div className="usage-item">
                    <div className="usage-label-row">
                      <span>Storage</span>
                      <span>2.4GB / 10GB</span>
                    </div>
                    <div className="usage-track">
                      <div className="usage-fill" style={{ width: "24%" }} />
                    </div>
                  </div>
                </div>
              </div>
            </section>

            <section className="settings-section">
              <div className="settings-group-label">Payment method</div>
              <div className="twofa-card">
                <div style={{ display: "flex", alignItems: "center", gap: "0.75rem" }}>
                  <span className="visa-badge">VISA</span>
                  <div>
                    <div className="settings-row-title">•••• •••• •••• 4242</div>
                    <div className="settings-row-sub">Expires 09/27</div>
                  </div>
                </div>
                <button type="button" className="settings-pill-btn">
                  Replace
                </button>
              </div>
            </section>

            <section className="settings-section">
              <div className="settings-group-label">Billing history</div>
              <div className="settings-rows">
                {[1, 2, 3].map((row) => (
                  <div key={row} className="settings-row">
                    <span className="settings-row-sub">May 12, 2026</span>
                    <span className="settings-row-title">Agentra Pro</span>
                    <span className="settings-row-title">$18.00</span>
                    <div style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
                      <span className="badge-green">Paid</span>
                      <button type="button" className="settings-pill-btn">
                        ↓ Download PDF
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            </section>
          </div>
        ) : activeTab === "api" ? (
          <div className="appearance-wrap">
            <section className="settings-section">
              <h2>API Keys</h2>
              <p className="settings-desc">
                Manage API keys to connect Agentra to your tools and workflows.
              </p>

              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "0.75rem" }}>
                <div className="settings-group-label" style={{ marginBottom: 0 }}>Active keys</div>
                <button
                  type="button"
                  className="privacy-link-btn"
                  onClick={() =>
                    setApiKeys((prev) => [
                      ...prev,
                      {
                        id: String(Date.now()),
                        name: `API Key ${prev.length + 1}`,
                        masked: "sk-ag •••• 9kL2",
                        lastUsed: "Just now",
                        status: "Active",
                      },
                    ])
                  }
                >
                  + Create new key
                </button>
              </div>

              <div className="settings-rows">
                {apiKeys.map((k) => (
                  <div key={k.id} className="settings-row">
                    <div>
                      <div className="settings-row-title">{k.name}</div>
                      <div className="settings-row-sub">
                        {k.masked} · Last used {k.lastUsed}
                      </div>
                    </div>
                    <div style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
                      <span className={k.status === "Active" ? "badge-green" : "badge-red"}>
                        {k.status}
                      </span>
                      <button
                        type="button"
                        className="settings-pill-btn"
                        onClick={() => setApiKeys((prev) => prev.filter((item) => item.id !== k.id))}
                      >
                        Revoke
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            </section>

            <section className="settings-section">
              <div className="settings-group-label">Webhooks</div>
              <div className="settings-rows">
                <div className="settings-row">
                  <div>
                    <div className="settings-row-title">Streaming Responses</div>
                    <div className="settings-row-sub">
                      Show AI responses as they generate, word by word.
                    </div>
                  </div>
                  <label className="toggle-switch">
                    <input
                      type="checkbox"
                      checked={webhook1}
                      onChange={(e) => setWebhook1(e.target.checked)}
                    />
                    <span className="toggle-slider" />
                  </label>
                </div>
                <div className="settings-row">
                  <div>
                    <div className="settings-row-title">Task Completion Events</div>
                    <div className="settings-row-sub">
                      Trigger webhook when an agent task completes.
                    </div>
                  </div>
                  <label className="toggle-switch">
                    <input
                      type="checkbox"
                      checked={webhook2}
                      onChange={(e) => setWebhook2(e.target.checked)}
                    />
                    <span className="toggle-slider" />
                  </label>
                </div>
                <div className="settings-row">
                  <div>
                    <div className="settings-row-title">Error Alerts</div>
                    <div className="settings-row-sub">
                      Notify endpoint on failed API requests.
                    </div>
                  </div>
                  <label className="toggle-switch">
                    <input
                      type="checkbox"
                      checked={webhook3}
                      onChange={(e) => setWebhook3(e.target.checked)}
                    />
                    <span className="toggle-slider" />
                  </label>
                </div>
              </div>
            </section>

            <section className="settings-section">
              <div className="settings-group-label">Rate limits</div>
              <div className="settings-rows">
                <div className="settings-row">
                  <span className="settings-row-title">Requests per minute</span>
                  <span className="profile-badge">60 RPM</span>
                </div>
                <div className="settings-row">
                  <span className="settings-row-title">Requests per day</span>
                  <span className="profile-badge">10,000 RPD</span>
                </div>
                <div className="settings-row">
                  <span className="settings-row-title">Max tokens per request</span>
                  <span className="profile-badge">128,000 tokens</span>
                </div>
              </div>
            </section>
          </div>
        ) : (
        <>
        <section className="settings-section">
          <h2>Profile</h2>
          <p className="settings-desc">Manage your personal information and public profile.</p>

          <div className="profile-card">
            <div className="profile-info">
              <div className="profile-avatar">
                {userName.slice(0, 1).toUpperCase()}
              </div>
              <div>
                <span className="profile-badge">Free</span>
                <div className="profile-name">{userName}</div>
                <div className="profile-email">
                  {userName.includes("@") ? userName : "user@myai.dev"}
                </div>
              </div>
            </div>
            <button type="button" className="settings-pill-btn">
              ✎ Edit
            </button>
          </div>
        </section>

        <section className="settings-section">
          <h2>Default Behaviour</h2>
          <p className="settings-desc">
            Manage your assistant&apos;s default behaviour and display preferences.
          </p>

          <div className="settings-rows">
            <div className="settings-row">
              <div>
                <div className="settings-row-title">Default AI Model</div>
                <div className="settings-row-sub">
                  Model used for new conversations unless overridden.
                </div>
              </div>
              <select
                className="settings-select"
                value={defaultModel}
                onChange={(e) => setDefaultModel(e.target.value)}
              >
                <option value="Claude Sonnet 4">Claude Sonnet 4</option>
                <option value="GPT-4o">GPT-4o</option>
                <option value="Gemini 2.5 Pro">Gemini 2.5 Pro</option>
              </select>
            </div>

            <div className="settings-row">
              <div>
                <div className="settings-row-title">System Language</div>
                <div className="settings-row-sub">Language used in all AI responses.</div>
              </div>
              <select
                className="settings-select"
                value={systemLang}
                onChange={(e) => setSystemLang(e.target.value)}
              >
                <option value="English">English</option>
                <option value="Spanish">Spanish</option>
                <option value="French">French</option>
              </select>
            </div>

            <div className="settings-row">
              <div>
                <div className="settings-row-title">Streaming Responses</div>
                <div className="settings-row-sub">
                  Show AI responses as they generate, word by word.
                </div>
              </div>
              <label className="toggle-switch">
                <input
                  type="checkbox"
                  checked={streaming}
                  onChange={(e) => setStreaming(e.target.checked)}
                />
                <span className="toggle-slider" />
              </label>
            </div>

            <div className="settings-row">
              <div>
                <div className="settings-row-title">Auto-suggest Follow-ups</div>
                <div className="settings-row-sub">
                  Show suggested follow-up questions after each response.
                </div>
              </div>
              <label className="toggle-switch">
                <input
                  type="checkbox"
                  checked={followUps}
                  onChange={(e) => setFollowUps(e.target.checked)}
                />
                <span className="toggle-slider" />
              </label>
            </div>

            <div className="settings-row">
              <div>
                <div className="settings-row-title">Save Chat History</div>
                <div className="settings-row-sub">
                  Store your conversations for later reference.
                </div>
              </div>
              <label className="toggle-switch">
                <input
                  type="checkbox"
                  checked={saveHistory}
                  onChange={(e) => setSaveHistory(e.target.checked)}
                />
                <span className="toggle-slider" />
              </label>
            </div>

            <div className="settings-row">
              <div>
                <div className="settings-row-title">Show Source Citations</div>
                <div className="settings-row-sub">
                  Display sources when the AI searches the web.
                </div>
              </div>
              <label className="toggle-switch">
                <input
                  type="checkbox"
                  checked={citations}
                  onChange={(e) => setCitations(e.target.checked)}
                />
                <span className="toggle-slider" />
              </label>
            </div>
          </div>
        </section>
        </>
        )}
      </div>
    </div>
  );
}
