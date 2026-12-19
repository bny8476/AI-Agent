import { useEffect, useState } from "react";
import { LiquidToggle } from "../ui/LiquidToggle";
import { Bell, CreditCard, KeyRound, Palette, Settings, Shield } from "lucide-react";
import "./SettingsPage.css";
import { ThemeSelector } from "./ThemeSelector";
import { SUPPORTED_LANGUAGES, SupportedLanguage } from "../../i18n/languages";
import { useTranslation } from "../../i18n/useTranslation";

interface SettingsPageProps {
  userName: string;
  onUserNameChange?: (name: string) => void;
  showTimestamps?: boolean;
  onShowTimestampsChange?: (val: boolean) => void;
  reduceMotion?: boolean;
  onReduceMotionChange?: (val: boolean) => void;
  compactSidebar?: boolean;
  onCompactSidebarChange?: (val: boolean) => void;
  showSidebarLabels?: boolean;
  onShowSidebarLabelsChange?: (val: boolean) => void;
  onClose: () => void;
}

function readBoolPref(key: string, defaultValue: boolean): boolean {
  try {
    if (typeof localStorage === "undefined") return defaultValue;
    const raw = localStorage.getItem(key);
    if (raw === "true") return true;
    if (raw === "false") return false;
    return defaultValue;
  } catch {
    return defaultValue;
  }
}

function writeBoolPref(key: string, value: boolean): void {
  try {
    if (typeof localStorage !== "undefined") {
      localStorage.setItem(key, String(value));
    }
  } catch {
    // Ignore storage errors so in-memory UI state remains responsive
  }
}

export function SettingsPage({
  userName,
  onUserNameChange,
  showTimestamps: showTimestampsProp,
  onShowTimestampsChange,
  reduceMotion: reduceMotionProp,
  onReduceMotionChange,
  compactSidebar: compactSidebarProp,
  onCompactSidebarChange,
  showSidebarLabels: showSidebarLabelsProp,
  onShowSidebarLabelsChange,
  onClose,
}: SettingsPageProps) {
  const [activeTab, setActiveTab] = useState("general");
  const [displayName, setDisplayName] = useState(userName);

  useEffect(() => {
    setDisplayName(userName);
  }, [userName]);
  const [isEditingProfile, setIsEditingProfile] = useState(false);
  const [editName, setEditName] = useState(userName);
  const [isSavingProfile, setIsSavingProfile] = useState(false);
  const [profileError, setProfileError] = useState<string | null>(null);
  const [defaultModel, setDefaultModel] = useState("Qwen3-0.6B");
  const { language: systemLang, setLanguage: setSystemLang, t } = useTranslation();
  const settingsTabs = [
    { id: "general", label: t("settings.tab.general"), icon: <Settings size={16} /> },
    { id: "appearance", label: t("settings.tab.appearance"), icon: <Palette size={16} /> },
    { id: "notifications", label: t("settings.tab.notifications"), icon: <Bell size={16} /> },
    { id: "privacy", label: t("settings.tab.privacy"), icon: <Shield size={16} /> },
    { id: "api", label: t("settings.tab.api"), icon: <KeyRound size={16} /> },
    { id: "billing", label: t("settings.tab.billing"), icon: <CreditCard size={16} /> },
  ];
  const [streaming, setStreaming] = useState(true);
  const [followUps, setFollowUps] = useState(true);
  const [saveHistory, setSaveHistory] = useState(() =>
    readBoolPref("myai-save-chat-history", true)
  );
  const [citations, setCitations] = useState(false);
  const [fontSize, setFontSize] = useState<"Small" | "Default" | "Large" | "Extra Large">("Default");
  const [compactSidebarState, setCompactSidebarState] = useState(() => {
    const raw = localStorage.getItem("myai-compact-sidebar");
    return raw === "true";
  });
  const compactSidebar = compactSidebarProp ?? compactSidebarState;

  const handleCompactSidebarChange = (next: boolean) => {
    setCompactSidebarState(next);
    writeBoolPref("myai-compact-sidebar", next);
    onCompactSidebarChange?.(next);
  };
  const [showSidebarLabelsState, setShowSidebarLabelsState] = useState(() => {
    const raw = localStorage.getItem("myai-show-sidebar-labels");
    return raw === "false" ? false : true;
  });
  const showSidebarLabels = showSidebarLabelsProp ?? showSidebarLabelsState;

  const handleShowSidebarLabelsChange = (next: boolean) => {
    setShowSidebarLabelsState(next);
    writeBoolPref("myai-show-sidebar-labels", next);
    onShowSidebarLabelsChange?.(next);
  };
  const [showTimestampsState, setShowTimestampsState] = useState(() => {
    const raw = localStorage.getItem("myai-show-timestamps");
    return raw === "false" ? false : true;
  });
  const [reduceMotionState, setReduceMotionState] = useState(() => {
    const raw = localStorage.getItem("myai-reduce-motion");
    return raw === "true";
  });

  const showTimestamps = showTimestampsProp ?? showTimestampsState;
  const reduceMotion = reduceMotionProp ?? reduceMotionState;

  const handleShowTimestampsChange = (next: boolean) => {
    setShowTimestampsState(next);
    writeBoolPref("myai-show-timestamps", next);
    onShowTimestampsChange?.(next);
  };

  const handleReduceMotionChange = (next: boolean) => {
    setReduceMotionState(next);
    writeBoolPref("myai-reduce-motion", next);
    document.documentElement.setAttribute("data-reduce-motion", String(next));
    onReduceMotionChange?.(next);
  };
  const [emailComplete, setEmailComplete] = useState(() =>
    readBoolPref("myai-notify-email-complete", true)
  );
  const [weeklyDigest, setWeeklyDigest] = useState(() =>
    readBoolPref("myai-notify-weekly-digest", true)
  );
  const [productUpdates, setProductUpdates] = useState(() =>
    readBoolPref("myai-notify-product-updates", true)
  );
  const [agentUpdates, setAgentUpdates] = useState(() =>
    readBoolPref("myai-notify-agent-updates", true)
  );
  const [connectorActivity, setConnectorActivity] = useState(() =>
    readBoolPref("myai-notify-connector-activity", false)
  );
  const [quietHoursEnabled, setQuietHoursEnabled] = useState(() =>
    readBoolPref("myai-notify-quiet-hours", false)
  );
  const [notifyStatusNote, setNotifyStatusNote] = useState<string | null>(null);
  const [improveAi, setImproveAi] = useState(() =>
    readBoolPref("myai-privacy-improve-ai", true)
  );
  const [shareAnalytics, setShareAnalytics] = useState(() =>
    readBoolPref("myai-privacy-share-analytics", false)
  );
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
    setThemeValue(next);
    document.documentElement.setAttribute("data-theme", next);
    localStorage.setItem("myai-theme", next);

    const doc = document as Document & {
      startViewTransition?: (cb: () => void) => { ready: Promise<void> };
    };

    if (!doc.startViewTransition) {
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

    const transition = doc.startViewTransition(() => {
      document.documentElement.setAttribute("data-theme", next);
    });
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
          <span>{t("settings.title")}</span>
          <button type="button" aria-label="Close" className="settings-close-btn" onClick={onClose}>
            ✕
          </button>
        </div>
        <div className="settings-nav-list">
          {settingsTabs.map((tab) => (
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
              <h2>{t("settings.appearance.title")}</h2>
              <p className="settings-desc">{t("settings.appearance.desc")}</p>

              <div className="appearance-block">
                <div className="settings-row-title">{t("settings.appearance.theme")}</div>
                <div className="settings-row-sub" style={{ marginBottom: "0.85rem" }}>
                  Choose your preferred colour theme.
                </div>
                <ThemeSelector value={themeValue} onChange={handleThemeChange} />
              </div>

              <div className="appearance-block">
                <div className="settings-row-title">{t("settings.appearance.fontSize")}</div>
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
                    <div className="settings-row-title">{t("settings.appearance.compactSidebar")}</div>
                    <div className="settings-row-sub">
                      Reduce sidebar width for more content space.
                    </div>
                  </div>
                  <LiquidToggle
                ariaLabel={t("settings.appearance.compactSidebar")}
                checked={compactSidebar}
                onChange={handleCompactSidebarChange}
              />
                </div>

                <div className="settings-row">
                  <div>
                    <div className="settings-row-title">{t("settings.appearance.showSidebarLabels")}</div>
                    <div className="settings-row-sub">
                      Display text labels alongside navigation icons.
                    </div>
                  </div>
                  <LiquidToggle
                ariaLabel={t("settings.appearance.showSidebarLabels")}
                checked={showSidebarLabels}
                onChange={handleShowSidebarLabelsChange}
              />
                </div>
              </div>
            </section>

            <section className="settings-section">
              <div className="settings-group-label">Chat</div>
              <div className="settings-rows">
                <div className="settings-row">
                  <div>
                    <div className="settings-row-title">{t("settings.appearance.showTimestamps")}</div>
                    <div className="settings-row-sub">{t("settings.appearance.showTimestampsDesc")}</div>
                  </div>
                  <LiquidToggle
                ariaLabel={t("settings.appearance.showTimestamps")}
                checked={showTimestamps}
                onChange={handleShowTimestampsChange}
              />
                </div>

                <div className="settings-row">
                  <div>
                    <div className="settings-row-title">{t("settings.appearance.reduceMotion")}</div>
                    <div className="settings-row-sub">
                      {t("settings.appearance.reduceMotionDesc")}
                    </div>
                  </div>
                  <LiquidToggle
                ariaLabel={t("settings.appearance.reduceMotion")}
                checked={reduceMotion}
                onChange={handleReduceMotionChange}
              />
                </div>
              </div>
            </section>
          </div>
        ) : activeTab === "notifications" ? (
          <div className="appearance-wrap">
            <section className="settings-section">
              <h2>{t("settings.notifications.title")}</h2>
              <p className="settings-desc">{t("settings.notifications.desc")}</p>
            </section>

            <section className="settings-section">
              <div className="settings-group-label">Email notifications</div>
              <div className="settings-rows">
                <div className="settings-row">
                  <div>
                    <div className="settings-row-title">{t("settings.notifications.emailComplete")}</div>
                    <div className="settings-row-sub">
                      Get notified when a long-running task finishes.
                    </div>
                  </div>
                  <LiquidToggle
                    ariaLabel={t("settings.notifications.emailComplete")}
                    checked={emailComplete}
                    onChange={(next) => {
                      setEmailComplete(next);
                      writeBoolPref("myai-notify-email-complete", next);
                      if (!next) {
                        setNotifyStatusNote(null);
                        return;
                      }
                      if (typeof Notification === "undefined") {
                        setNotifyStatusNote(t("settings.notifications.unsupported"));
                        return;
                      }
                      if (Notification.permission === "denied") {
                        setNotifyStatusNote(t("settings.notifications.blocked"));
                        return;
                      }
                      if (Notification.permission === "default") {
                        setNotifyStatusNote(null);
                        try {
                          Promise.resolve(Notification.requestPermission()).catch(() => {
                            setNotifyStatusNote(t("settings.notifications.permError"));
                          });
                        } catch {
                          setNotifyStatusNote(t("settings.notifications.permError"));
                        }
                        return;
                      }
                      setNotifyStatusNote(null);
                    }}
                  />
                </div>
                {notifyStatusNote && (
                  <div role="status" className="text-xs text-[#9ca3af] mt-1">
                    {notifyStatusNote}
                  </div>
                )}

                <div className="settings-row">
                  <div>
                    <div className="settings-row-title">{t("settings.notifications.weeklyDigest")}</div>
                    <div className="settings-row-sub">
                      A summary of your activity and usage each week.
                    </div>
                  </div>
                  <LiquidToggle
                ariaLabel={t("settings.notifications.weeklyDigest")}
                checked={weeklyDigest}
                onChange={(next) => {
                  setWeeklyDigest(next);
                  writeBoolPref("myai-notify-weekly-digest", next);
                }}
              />
                </div>

                <div className="settings-row">
                  <div>
                    <div className="settings-row-title">{t("settings.notifications.productUpdates")}</div>
                    <div className="settings-row-sub">
                      New features, improvements, and announcements.
                    </div>
                  </div>
                  <LiquidToggle
                ariaLabel={t("settings.notifications.productUpdates")}
                checked={productUpdates}
                onChange={(next) => {
                  setProductUpdates(next);
                  writeBoolPref("myai-notify-product-updates", next);
                }}
              />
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
                  <LiquidToggle
                ariaLabel={t("settings.notifications.agentUpdates")}
                checked={agentUpdates}
                onChange={(next) => {
                  setAgentUpdates(next);
                  writeBoolPref("myai-notify-agent-updates", next);
                }}
              />
                </div>

                <div className="settings-row">
                  <div>
                    <div className="settings-row-title">Connector Activity</div>
                    <div className="settings-row-sub">
                      When connected apps perform or trigger actions.
                    </div>
                  </div>
                  <LiquidToggle
                ariaLabel={t("settings.notifications.connectorActivity")}
                checked={connectorActivity}
                onChange={(next) => {
                  setConnectorActivity(next);
                  writeBoolPref("myai-notify-connector-activity", next);
                }}
              />
                </div>

                <div className="settings-row">
                  <div>
                    <div className="settings-row-title">Quiet Hours</div>
                    <div className="settings-row-sub">22:00</div>
                  </div>
                  <button
                    type="button"
                    className="settings-pill-btn"
                    onClick={() =>
                setQuietHoursEnabled((q) => {
                  const next = !q;
                  writeBoolPref("myai-notify-quiet-hours", next);
                  return next;
                })
              }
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
              <h2>{t("settings.privacy.title")}</h2>
              <p className="settings-desc">{t("settings.privacy.desc")}</p>
            </section>

            <section className="settings-section">
              <div className="settings-group-label">{t("settings.privacy.linkedAccounts")}</div>
              <div className="settings-rows">
                <div className="settings-row">
                  <div className="settings-row-title">Google</div>
                  <div style={{ display: "flex", gap: "0.5rem", alignItems: "center" }}>
                    <span className="text-xs text-[#9ca3af]">Not available</span>
                    <button
                      type="button"
                      disabled
                      aria-disabled="true"
                      className="settings-pill-btn opacity-50 cursor-not-allowed"
                    >
                      Not available
                    </button>
                  </div>
                </div>

                <div className="settings-row">
                  <div className="settings-row-title">GitHub</div>
                  <div style={{ display: "flex", gap: "0.5rem", alignItems: "center" }}>
                    <span className="text-xs text-[#9ca3af]">Not available</span>
                    <button
                      type="button"
                      disabled
                      aria-disabled="true"
                      className="settings-pill-btn opacity-50 cursor-not-allowed"
                    >
                      Not available
                    </button>
                  </div>
                </div>

                <div className="settings-row">
                  <div className="settings-row-title">Apple</div>
                  <div style={{ display: "flex", gap: "0.5rem", alignItems: "center" }}>
                    <span className="text-xs text-[#9ca3af]">Not available</span>
                    <button
                      type="button"
                      disabled
                      aria-disabled="true"
                      className="settings-pill-btn opacity-50 cursor-not-allowed"
                    >
                      Not available
                    </button>
                  </div>
                </div>
              </div>

              <div className="twofa-card">
                <div>
                  <div className="settings-row-title">{t("settings.privacy.twoFactor")}</div>
                  <div className="settings-row-sub">
                    {t("settings.privacy.twoFactorDesc")}
                  </div>
                </div>
                <span className="text-xs text-[#9ca3af]">{t("settings.privacy.notConfigured")}</span>
              </div>
            </section>

            <section className="settings-section">
              <div className="settings-group-label">{t("settings.privacy.activeSessions")}</div>
              <div className="settings-rows">
                <div className="settings-row">
                  <div className="settings-row-sub">
                    {t("settings.privacy.activeSessionsDesc")}
                  </div>
                </div>
              </div>
            </section>

            <section className="settings-section">
              <div className="settings-group-label">Privacy</div>
              <div className="settings-rows">
                <div className="settings-row">
                  <div>
                    <div className="settings-row-title">{t("settings.privacy.saveChatHistory")}</div>
                    <div className="settings-row-sub">
                      {t("settings.privacy.saveChatHistoryDesc")}
                    </div>
                  </div>
                  <LiquidToggle
                    ariaLabel={t("settings.privacy.saveChatHistory")}
                    checked={saveHistory}
                    onChange={(next) => {
                      setSaveHistory(next);
                      writeBoolPref("myai-save-chat-history", next);
                    }}
                  />
                </div>

                <div className="settings-row">
                  <div>
                    <div className="settings-row-title">{t("settings.privacy.improveAi")}</div>
                    <div className="settings-row-sub">
                      {t("settings.privacy.improveAiDesc")}
                    </div>
                  </div>
                  <LiquidToggle
                    ariaLabel={t("settings.privacy.improveAi")}
                    checked={improveAi}
                    onChange={(next) => {
                      setImproveAi(next);
                      writeBoolPref("myai-privacy-improve-ai", next);
                    }}
                  />
                </div>

                <div className="settings-row">
                  <div>
                    <div className="settings-row-title">{t("settings.privacy.shareAnalytics")}</div>
                    <div className="settings-row-sub">
                      {t("settings.privacy.shareAnalyticsDesc")}
                    </div>
                  </div>
                  <LiquidToggle
                    ariaLabel={t("settings.privacy.shareAnalytics")}
                    checked={shareAnalytics}
                    onChange={(next) => {
                      setShareAnalytics(next);
                      writeBoolPref("myai-privacy-share-analytics", next);
                    }}
                  />
                </div>
              </div>

              <div className="danger-card">
                <div>
                  <div className="danger-title">{t("settings.privacy.deleteAccount")}</div>
                  <div className="danger-sub">
                    {t("settings.privacy.deleteAccountDesc")}
                  </div>
                </div>
                <button
                  type="button"
                  disabled
                  aria-disabled="true"
                  className="danger-btn opacity-50 cursor-not-allowed"
                >
                  {t("settings.privacy.deleteAccount")}
                </button>
              </div>
            </section>
          </div>
        ) : activeTab === "billing" ? (
          <div className="appearance-wrap">
            <section className="settings-section">
              <h2>Billing &amp; Plans</h2>
              <p className="settings-desc">{t("settings.billing.desc")}</p>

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
                  <LiquidToggle ariaLabel="Webhook 1" checked={webhook1} onChange={setWebhook1} />
                </div>
                <div className="settings-row">
                  <div>
                    <div className="settings-row-title">Task Completion Events</div>
                    <div className="settings-row-sub">
                      Trigger webhook when an agent task completes.
                    </div>
                  </div>
                  <LiquidToggle ariaLabel="Webhook 2" checked={webhook2} onChange={setWebhook2} />
                </div>
                <div className="settings-row">
                  <div>
                    <div className="settings-row-title">Error Alerts</div>
                    <div className="settings-row-sub">
                      Notify endpoint on failed API requests.
                    </div>
                  </div>
                  <LiquidToggle ariaLabel="Webhook 3" checked={webhook3} onChange={setWebhook3} />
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
          <h2>{t("settings.profile.title")}</h2>
          <p className="settings-desc">Manage your personal information and public profile.</p>

          <div className="profile-card">
            <div className="profile-info">
              <div className="profile-avatar">
                {displayName.slice(0, 1).toUpperCase()}
              </div>
              <div>
                <span className="profile-badge">Free</span>
                <div className="profile-name">{displayName}</div>
                <div className="profile-email">
                  {displayName.includes("@") ? displayName : "user@myai.dev"}
                </div>
              </div>
            </div>
            {!isEditingProfile && (
              <button
                type="button"
                className="settings-pill-btn"
                onClick={() => {
                  setEditName(displayName);
                  setProfileError(null);
                  setIsEditingProfile(true);
                }}
              >
                ✎ {t("settings.profile.edit")}
              </button>
            )}
          </div>
          {isEditingProfile && (
            <form
              className="mt-3 flex flex-col gap-2"
              onSubmit={async (e) => {
                e.preventDefault();
                if (isSavingProfile) return;
                const trimmed = editName.trim();
                if (!trimmed) {
                  setProfileError("Name cannot be empty.");
                  return;
                }
                setIsSavingProfile(true);
                setProfileError(null);
                try {
                  const token =
                    typeof localStorage !== "undefined"
                      ? localStorage.getItem("mycodeai_token")
                      : null;
                  const res = await fetch("/api/auth/me", {
                    method: "PATCH",
                    credentials: "include",
                    headers: {
                      "Content-Type": "application/json",
                      ...(token ? { Authorization: `Bearer ${token}` } : {}),
                    },
                    body: JSON.stringify({ username: trimmed }),
                  });
                  if (!res.ok) {
                    const errBody = await res.json().catch(() => ({}));
                    throw new Error(
                      typeof errBody?.detail === "string"
                        ? errBody.detail
                        : `Failed to update profile (${res.status})`
                    );
                  }
                  const updated = await res.json();
                  const nextName = updated.username || trimmed;
                  setDisplayName(nextName);
                  onUserNameChange?.(nextName);
                  setIsEditingProfile(false);
                } catch (err) {
                  setProfileError(
                    err instanceof Error ? err.message : "Failed to update profile."
                  );
                } finally {
                  setIsSavingProfile(false);
                }
              }}
            >
              <div className="flex items-center gap-2">
                <input
                  type="text"
                  aria-label="Profile name"
                  value={editName}
                  disabled={isSavingProfile}
                  onChange={(e) => setEditName(e.target.value)}
                  className="settings-select flex-1"
                  maxLength={128}
                />
                <button
                  type="submit"
                  disabled={isSavingProfile}
                  className="settings-pill-btn"
                >
                  {isSavingProfile ? "Saving..." : t("settings.profile.save")}
                </button>
                <button
                  type="button"
                  disabled={isSavingProfile}
                  onClick={() => {
                    setIsEditingProfile(false);
                    setEditName(displayName);
                    setProfileError(null);
                  }}
                  className="settings-pill-btn"
                >
                  {t("settings.profile.cancel")}
                </button>
              </div>
              {profileError && (
                <div role="alert" className="text-xs text-red-500">
                  {profileError}
                </div>
              )}
            </form>
          )}
        </section>

        <section className="settings-section">
          <h2>{t("settings.behaviour.title")}</h2>
          <p className="settings-desc">
            Manage your assistant&apos;s default behaviour and display preferences.
          </p>

          <div className="settings-rows">
            <div className="settings-row">
              <div>
                <div className="settings-row-title">{t("settings.model.label")}</div>
                <div className="settings-row-sub">
                  Model used for new conversations unless overridden.
                </div>
              </div>
              <select
                className="settings-select"
                value={defaultModel}
                onChange={(e) => setDefaultModel(e.target.value)}
              >
                <option value="Qwen3-0.6B">Qwen3-0.6B</option>
              </select>
            </div>

            <div className="settings-row">
              <div>
                <div className="settings-row-title">{t("settings.language.label")}</div>
                <div className="settings-row-sub">{t("settings.language.description")}</div>
              </div>
              <select
                className="settings-select"
                aria-label={t("settings.language.label")}
                value={systemLang}
                onChange={(e) => {
                  setSystemLang(e.target.value as SupportedLanguage);
                }}
              >
                {SUPPORTED_LANGUAGES.map((lang) => (
                  <option key={lang} value={lang}>
                    {lang}
                  </option>
                ))}
              </select>
            </div>

            <div className="settings-row">
              <div>
                <div className="settings-row-title">Streaming Responses</div>
                <div className="settings-row-sub">
                  Show AI responses as they generate, word by word.
                </div>
              </div>
              <LiquidToggle
                ariaLabel={t("settings.streaming.label")}
                checked={streaming}
                onChange={setStreaming}
              />
            </div>

            <div className="settings-row">
              <div>
                <div className="settings-row-title">Auto-suggest Follow-ups</div>
                <div className="settings-row-sub">
                  Show suggested follow-up questions after each response.
                </div>
              </div>
              <LiquidToggle
                ariaLabel={t("settings.followUps.label")}
                checked={followUps}
                onChange={setFollowUps}
              />
            </div>

            <div className="settings-row">
              <div>
                <div className="settings-row-title">Show Source Citations</div>
                <div className="settings-row-sub">
                  Display sources when the AI searches the web.
                </div>
              </div>
              <LiquidToggle
                ariaLabel={t("settings.citations.label")}
                checked={citations}
                onChange={setCitations}
              />
            </div>
          </div>
        </section>
        </>
        )}
      </div>
    </div>
  );
}
