import { useEffect, useState } from "react";
import { LiquidToggle } from "../ui/LiquidToggle";
import { Bell, CreditCard, KeyRound, Palette, Settings, Shield } from "lucide-react";
import "./SettingsPage.css";
import { ThemeSelector } from "./ThemeSelector";
import { SUPPORTED_LANGUAGES, SupportedLanguage } from "../../i18n/languages";
import { useTranslation } from "../../i18n/useTranslation";
import { changePassword, deleteAccount } from "../../services/auth";
import { safeGetItem, safeSetItem } from "../../utils/safeStorage";
import { fetchSystemStatus, SystemStatusResult } from "../../services/systemStatus";
import { listAdminUsers, updateUserActiveStatus, type AdminUserSummary } from "../../services/admin";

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
  showCitations?: boolean;
  onShowCitationsChange?: (val: boolean) => void;
  followUps?: boolean;
  onFollowUpsChange?: (val: boolean) => void;
  onAccountDeleted?: () => void;
  onClose: () => void;
  currentUser?: { user_id: string; username?: string; email?: string | null; role: string } | null;
}

const ALLOWED_DEFAULT_MODELS = ["Qwen3-0.6B"] as const;
const DEFAULT_MODEL_KEY = "myai-default-model";

function readDefaultModelPref(): string {
  try {
    const raw = safeGetItem(DEFAULT_MODEL_KEY);
    if (raw && (ALLOWED_DEFAULT_MODELS as readonly string[]).includes(raw)) {
      return raw;
    }
    return "Qwen3-0.6B";
  } catch {
    return "Qwen3-0.6B";
  }
}

function readBoolPref(key: string, defaultValue: boolean): boolean {
  try {
    const raw = safeGetItem(key);
    if (raw === "true") return true;
    if (raw === "false") return false;
    return defaultValue;
  } catch {
    return defaultValue;
  }
}

function writeBoolPref(key: string, value: boolean): void {
  try {
    safeSetItem(key, String(value));
  } catch {
    // Ignore storage errors so in-memory UI state remains responsive
  }
}

export function SettingsPage({
  currentUser,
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
  showCitations: showCitationsProp,
  onShowCitationsChange,
  followUps: followUpsProp,
  onFollowUpsChange,
  onAccountDeleted,
  onClose,
}: SettingsPageProps) {
  const [activeTab, setActiveTab] = useState("general");
  const [displayName, setDisplayName] = useState(userName);

  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [showCurrentPassword, setShowCurrentPassword] = useState(false);
  const [showNewPassword, setShowNewPassword] = useState(false);
  const [showConfirmPassword, setShowConfirmPassword] = useState(false);
  const [passwordError, setPasswordError] = useState<string | null>(null);
  const [passwordSuccess, setPasswordSuccess] = useState<string | null>(null);
  const [isSavingPassword, setIsSavingPassword] = useState(false);

  const [showDeleteConfirm, setShowDeleteConfirm] = useState(false);
  const [deletePassword, setDeletePassword] = useState("");
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const [deleteStatus, setDeleteStatus] = useState<string | null>(null);
  const [isDeletingAccount, setIsDeletingAccount] = useState(false);

  const handleDeleteAccountSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (isDeletingAccount) return;
    setDeleteError(null);
    setDeleteStatus(null);
    if (!deletePassword) {
      setDeleteError(t("settings.security.passwordRequired"));
      return;
    }
    setIsDeletingAccount(true);
    try {
      const res = await deleteAccount(deletePassword);
      setDeletePassword("");
      if (res.status === "deletion_pending") {
        setDeleteStatus(t("settings.security.deletePending"));
      }
      onAccountDeleted?.();
    } catch (err) {
      setDeleteError(
        err instanceof Error && err.message ? err.message : t("settings.security.deleteFailed")
      );
    } finally {
      setIsDeletingAccount(false);
    }
  };

  const handlePasswordSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (isSavingPassword) return;
    setPasswordError(null);
    setPasswordSuccess(null);

    if (!currentPassword || !newPassword || !confirmPassword) {
      setPasswordError(t("settings.security.passwordRequired"));
      return;
    }
    if (newPassword.length < 8) {
      setPasswordError(t("settings.security.passwordMinLength"));
      return;
    }
    if (newPassword.length > 128) {
      setPasswordError(t("settings.security.passwordMaxLength"));
      return;
    }
    if (newPassword !== confirmPassword) {
      setPasswordError(t("settings.security.passwordMismatch"));
      return;
    }
    if (newPassword === currentPassword) {
      setPasswordError(t("settings.security.passwordReuse"));
      return;
    }

    setIsSavingPassword(true);
    try {
      await changePassword(currentPassword, newPassword);
      setCurrentPassword("");
      setNewPassword("");
      setConfirmPassword("");
      setPasswordSuccess(t("settings.security.passwordChanged"));
    } catch (err) {
      setPasswordError(
        err instanceof Error && err.message ? err.message : t("settings.security.passwordChangeFailed")
      );
    } finally {
      setIsSavingPassword(false);
    }
  };

  const [systemStatus, setSystemStatus] = useState<SystemStatusResult | null>(null);
  const [systemStatusLoading, setSystemStatusLoading] = useState(false);

  const [adminUsers, setAdminUsers] = useState<AdminUserSummary[]>([]);
  const [adminLoading, setAdminLoading] = useState(false);
  const [adminUpdatingId, setAdminUpdatingId] = useState<string | null>(null);
  const [adminError, setAdminError] = useState<string | null>(null);
  const [adminSuccess, setAdminSuccess] = useState<string | null>(null);

  const loadAdminUsers = async () => {
    if (adminLoading || currentUser?.role !== "admin") return;
    setAdminLoading(true);
    setAdminError(null);
    try {
      const users = await listAdminUsers();
      setAdminUsers(users);
    } catch (err) {
      setAdminError(err instanceof Error ? err.message : "Failed to load users.");
    } finally {
      setAdminLoading(false);
    }
  };

  useEffect(() => {
    if (currentUser?.role === "admin") {
      void loadAdminUsers();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [currentUser?.role]);

  const handleToggleUserStatus = async (target: AdminUserSummary) => {
    if (adminUpdatingId || target.user_id === currentUser?.user_id) return;
    setAdminUpdatingId(target.user_id);
    setAdminError(null);
    setAdminSuccess(null);
    try {
      const nextActive = !target.is_active;
      await updateUserActiveStatus(target.user_id, nextActive);
      setAdminSuccess(
        `User ${target.email || target.user_id} ${nextActive ? "reactivated" : "suspended"}.`
      );
      const refreshed = await listAdminUsers();
      setAdminUsers(refreshed);
    } catch (err) {
      setAdminError(err instanceof Error ? err.message : "Failed to update user status.");
    } finally {
      setAdminUpdatingId(null);
    }
  };

  const handleRefreshSystemStatus = async () => {
    if (systemStatusLoading) return;
    setSystemStatusLoading(true);
    try {
      const next = await fetchSystemStatus();
      setSystemStatus(next);
    } finally {
      setSystemStatusLoading(false);
    }
  };

  useEffect(() => {
    setDisplayName(userName);
  }, [userName]);
  const [isEditingProfile, setIsEditingProfile] = useState(false);
  const [editName, setEditName] = useState(userName);
  const [isSavingProfile, setIsSavingProfile] = useState(false);
  const [profileError, setProfileError] = useState<string | null>(null);
  const [defaultModel, setDefaultModel] = useState(() => readDefaultModelPref());
  const { language: systemLang, setLanguage: setSystemLang, t } = useTranslation();
  const settingsTabs = [
    { id: "general", label: t("settings.tab.general"), icon: <Settings size={16} /> },
    { id: "appearance", label: t("settings.tab.appearance"), icon: <Palette size={16} /> },
    { id: "notifications", label: t("settings.tab.notifications"), icon: <Bell size={16} /> },
    { id: "privacy", label: t("settings.tab.privacy"), icon: <Shield size={16} /> },
    { id: "api", label: t("settings.tab.api"), icon: <KeyRound size={16} /> },
    { id: "billing", label: t("settings.tab.billing"), icon: <CreditCard size={16} /> },
  ];
  const [followUpsState, setFollowUpsState] = useState(() =>
    readBoolPref("myai-follow-ups", true)
  );
  const followUps = followUpsProp ?? followUpsState;

  const handleFollowUpsChange = (next: boolean) => {
    setFollowUpsState(next);
    writeBoolPref("myai-follow-ups", next);
    onFollowUpsChange?.(next);
  };
  const [saveHistory, setSaveHistory] = useState(() =>
    readBoolPref("myai-save-chat-history", true)
  );
  const [citationsState, setCitationsState] = useState(() =>
    readBoolPref("myai-show-citations", false)
  );
  const citations = showCitationsProp ?? citationsState;

  const handleCitationsChange = (next: boolean) => {
    setCitationsState(next);
    writeBoolPref("myai-show-citations", next);
    onShowCitationsChange?.(next);
  };
  const [fontSize, setFontSize] = useState<"Small" | "Default" | "Large" | "Extra Large">("Default");
  const [compactSidebarState, setCompactSidebarState] = useState(() => {
    const raw = safeGetItem("myai-compact-sidebar");
    return raw === "true";
  });
  const compactSidebar = compactSidebarProp ?? compactSidebarState;

  const handleCompactSidebarChange = (next: boolean) => {
    setCompactSidebarState(next);
    writeBoolPref("myai-compact-sidebar", next);
    onCompactSidebarChange?.(next);
  };
  const [showSidebarLabelsState, setShowSidebarLabelsState] = useState(() => {
    const raw = safeGetItem("myai-show-sidebar-labels");
    return raw === "false" ? false : true;
  });
  const showSidebarLabels = showSidebarLabelsProp ?? showSidebarLabelsState;

  const handleShowSidebarLabelsChange = (next: boolean) => {
    setShowSidebarLabelsState(next);
    writeBoolPref("myai-show-sidebar-labels", next);
    onShowSidebarLabelsChange?.(next);
  };
  const [showTimestampsState, setShowTimestampsState] = useState(() => {
    const raw = safeGetItem("myai-show-timestamps");
    return raw === "false" ? false : true;
  });
  const [reduceMotionState, setReduceMotionState] = useState(() => {
    const raw = safeGetItem("myai-reduce-motion");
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
  const [themeValue, setThemeValue] = useState<string>(() => {
    const saved = safeGetItem("myai-theme");
    return saved === "light" ? "light" : "dark";
  });

  function handleThemeChange(next: string) {
    setThemeValue(next);
    document.documentElement.setAttribute("data-theme", next);
    safeSetItem("myai-theme", next);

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
            <section className="settings-section" aria-label="System Status">
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                <h2>System Status</h2>
                <button
                  type="button"
                  aria-label="Refresh system status"
                  disabled={systemStatusLoading}
                  onClick={() => void handleRefreshSystemStatus()}
                  className="settings-secondary-btn"
                >
                  {systemStatusLoading ? "Checking..." : "Refresh"}
                </button>
              </div>
              {systemStatus === null ? (
                <p className="settings-desc">Not checked yet.</p>
              ) : (
                <div className="settings-desc" style={{ display: "flex", gap: "1.25rem", flexWrap: "wrap" }}>
                  <span>Liveness: <strong>{systemStatus.liveness}</strong></span>
                  <span>Readiness: <strong>{systemStatus.readiness}</strong></span>
                  <span>Last checked: <span>{systemStatus.checkedAt}</span></span>
                </div>
              )}
            </section>
            {currentUser?.role === "admin" && (
              <section className="settings-section" aria-label="Administration">
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                  <h2>Administration</h2>
                  <button
                    type="button"
                    disabled={adminLoading}
                    onClick={() => void loadAdminUsers()}
                    className="settings-secondary-btn"
                  >
                    {adminLoading ? "Loading..." : "Refresh Users"}
                  </button>
                </div>
                {adminError && <p className="settings-desc" role="alert">{adminError}</p>}
                {adminSuccess && <p className="settings-desc" role="status">{adminSuccess}</p>}
                {adminLoading && adminUsers.length === 0 ? (
                  <p className="settings-desc">Loading users...</p>
                ) : (
                  <div style={{ display: "flex", flexDirection: "column", gap: "0.5rem", marginTop: "0.5rem" }}>
                    {adminUsers.map((u) => {
                      const isSelf = u.user_id === currentUser?.user_id;
                      const isBusy = adminUpdatingId === u.user_id;
                      return (
                        <div
                          key={u.user_id}
                          style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "0.75rem" }}
                        >
                          <span>
                            <strong>{u.email || u.user_id}</strong> ({u.role}) —{" "}
                            <span>{u.is_active ? "Active" : "Suspended"}</span>
                          </span>
                          <button
                            type="button"
                            disabled={isSelf || isBusy}
                            onClick={() => void handleToggleUserStatus(u)}
                            className="settings-secondary-btn"
                          >
                            {isBusy ? "Updating..." : u.is_active ? "Suspend" : "Reactivate"}
                          </button>
                        </div>
                      );
                    })}
                  </div>
                )}
              </section>
            )}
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
              <div className="settings-group-label">{t("settings.security.changePassword")}</div>
              <form className="settings-rows" onSubmit={handlePasswordSubmit} style={{ display: "flex", flexDirection: "column", gap: "0.75rem", padding: "1rem" }}>
                <div>
                  <label htmlFor="settings-current-password" className="settings-row-title" style={{ display: "block", marginBottom: "0.25rem" }}>
                    {t("settings.security.currentPassword")}
                  </label>
                  <div style={{ position: "relative" }}>
                    <input
                      id="settings-current-password"
                      type={showCurrentPassword ? "text" : "password"}
                      autoComplete="current-password"
                      value={currentPassword}
                      onChange={(e) => setCurrentPassword(e.target.value)}
                      className="settings-input"
                      style={{ width: "100%", paddingRight: "2.25rem" }}
                    />
                    <button
                      type="button"
                      aria-label={showCurrentPassword ? "Hide password" : "Show password"}
                      onClick={() => setShowCurrentPassword((v) => !v)}
                      style={{ position: "absolute", right: "0.6rem", top: "50%", transform: "translateY(-50%)", background: "none", border: "none", color: "inherit", opacity: 0.7, cursor: "pointer", padding: 0, display: "flex", alignItems: "center" }}
                    >
                      {showCurrentPassword ? (
                        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94"/><path d="M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19"/><line x1="1" y1="1" x2="23" y2="23"/></svg>
                      ) : (
                        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"/><circle cx="12" cy="12" r="3"/></svg>
                      )}
                    </button>
                  </div>
                </div>
                <div>
                  <label htmlFor="settings-new-password" className="settings-row-title" style={{ display: "block", marginBottom: "0.25rem" }}>
                    {t("settings.security.newPassword")}
                  </label>
                  <div style={{ position: "relative" }}>
                    <input
                      id="settings-new-password"
                      type={showNewPassword ? "text" : "password"}
                      autoComplete="new-password"
                      value={newPassword}
                      onChange={(e) => setNewPassword(e.target.value)}
                      className="settings-input"
                      style={{ width: "100%", paddingRight: "2.25rem" }}
                    />
                    <button
                      type="button"
                      aria-label={showNewPassword ? "Hide password" : "Show password"}
                      onClick={() => setShowNewPassword((v) => !v)}
                      style={{ position: "absolute", right: "0.6rem", top: "50%", transform: "translateY(-50%)", background: "none", border: "none", color: "inherit", opacity: 0.7, cursor: "pointer", padding: 0, display: "flex", alignItems: "center" }}
                    >
                      {showNewPassword ? (
                        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94"/><path d="M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19"/><line x1="1" y1="1" x2="23" y2="23"/></svg>
                      ) : (
                        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"/><circle cx="12" cy="12" r="3"/></svg>
                      )}
                    </button>
                  </div>
                </div>
                <div>
                  <label htmlFor="settings-confirm-password" className="settings-row-title" style={{ display: "block", marginBottom: "0.25rem" }}>
                    {t("settings.security.confirmNewPassword")}
                  </label>
                  <div style={{ position: "relative" }}>
                    <input
                      id="settings-confirm-password"
                      type={showConfirmPassword ? "text" : "password"}
                      autoComplete="new-password"
                      value={confirmPassword}
                      onChange={(e) => setConfirmPassword(e.target.value)}
                      className="settings-input"
                      style={{ width: "100%", paddingRight: "2.25rem" }}
                    />
                    <button
                      type="button"
                      aria-label={showConfirmPassword ? "Hide password" : "Show password"}
                      onClick={() => setShowConfirmPassword((v) => !v)}
                      style={{ position: "absolute", right: "0.6rem", top: "50%", transform: "translateY(-50%)", background: "none", border: "none", color: "inherit", opacity: 0.7, cursor: "pointer", padding: 0, display: "flex", alignItems: "center" }}
                    >
                      {showConfirmPassword ? (
                        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94"/><path d="M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19"/><line x1="1" y1="1" x2="23" y2="23"/></svg>
                      ) : (
                        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"/><circle cx="12" cy="12" r="3"/></svg>
                      )}
                    </button>
                  </div>
                </div>
                {passwordError && (
                  <div role="alert" className="text-xs text-red-400">
                    {passwordError}
                  </div>
                )}
                {passwordSuccess && (
                  <div role="status" className="text-xs text-emerald-400">
                    {passwordSuccess}
                  </div>
                )}
                <div>
                  <button
                    type="submit"
                    disabled={isSavingPassword}
                    className="settings-pill-btn"
                  >
                    {isSavingPassword ? t("settings.security.updatingPassword") : t("settings.security.changePassword")}
                  </button>
                </div>
              </form>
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

              <div className="danger-card" style={{ flexDirection: "column", alignItems: "stretch", gap: "0.75rem" }}>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "1rem" }}>
                  <div>
                    <div className="danger-title">{t("settings.security.deleteAccount")}</div>
                    <div className="danger-sub">
                      {t("settings.security.deleteWarning")}
                    </div>
                  </div>
                  {!showDeleteConfirm && (
                    <button
                      type="button"
                      className="danger-btn"
                      onClick={() => {
                        setShowDeleteConfirm(true);
                        setDeleteError(null);
                        setDeleteStatus(null);
                      }}
                    >
                      {t("settings.security.deleteAccount")}
                    </button>
                  )}
                </div>
                {showDeleteConfirm && (
                  <form onSubmit={handleDeleteAccountSubmit} style={{ display: "flex", flexDirection: "column", gap: "0.5rem" }}>
                    <label htmlFor="settings-delete-password" className="settings-row-title">
                      {t("settings.security.currentPassword")}
                    </label>
                    <input
                      id="settings-delete-password"
                      type="password"
                      autoComplete="current-password"
                      value={deletePassword}
                      onChange={(e) => setDeletePassword(e.target.value)}
                      className="settings-input"
                      style={{ width: "100%" }}
                    />
                    {deleteError && (
                      <div role="alert" className="text-xs text-red-400">
                        {deleteError}
                      </div>
                    )}
                    {deleteStatus && (
                      <div role="status" className="text-xs text-amber-400">
                        {deleteStatus}
                      </div>
                    )}
                    <div style={{ display: "flex", gap: "0.5rem" }}>
                      <button
                        type="submit"
                        disabled={isDeletingAccount}
                        className="danger-btn"
                      >
                        {isDeletingAccount ? t("settings.security.deletingAccount") : t("settings.security.deleteConfirm")}
                      </button>
                      <button
                        type="button"
                        disabled={isDeletingAccount}
                        className="settings-pill-btn"
                        onClick={() => {
                          setShowDeleteConfirm(false);
                          setDeletePassword("");
                          setDeleteError(null);
                        }}
                      >
                        {t("settings.profile.cancel")}
                      </button>
                    </div>
                  </form>
                )}
              </div>
            </section>
          </div>
        ) : activeTab === "billing" ? (
          <div className="appearance-wrap">
            <section className="settings-section">
              <h2>{t("settings.billing.title")}</h2>
              <p className="settings-desc">{t("settings.billing.desc")}</p>
              <div className="settings-rows">
                <div className="settings-row">
                  <div className="settings-row-sub">{t("settings.billing.unavailable")}</div>
                </div>
              </div>
            </section>
          </div>
        ) : activeTab === "api" ? (
          <div className="appearance-wrap">
            <section className="settings-section">
              <h2>{t("settings.api.title")}</h2>
              <div className="settings-rows">
                <div className="settings-row">
                  <div className="settings-row-sub">{t("settings.api.unavailable")}</div>
                </div>
              </div>
            </section>
            <section className="settings-section">
              <div className="settings-group-label">{t("settings.webhooks.title")}</div>
              <div className="settings-rows">
                <div className="settings-row">
                  <div className="settings-row-sub">{t("settings.webhooks.unavailable")}</div>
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
                    safeGetItem("mycodeai_token");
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
                aria-label={t("settings.model.label")}
                value={defaultModel}
                onChange={(e) => {
                  const next = (ALLOWED_DEFAULT_MODELS as readonly string[]).includes(
                    e.target.value
                  )
                    ? e.target.value
                    : "Qwen3-0.6B";
                  setDefaultModel(next);
                  try {
                    safeSetItem(DEFAULT_MODEL_KEY, next);
                  } catch {
                    // Ignore storage errors so in-memory state remains responsive
                  }
                }}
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
                <div className="settings-row-title">Auto-suggest Follow-ups</div>
                <div className="settings-row-sub">
                  Show suggested follow-up questions after each response.
                </div>
              </div>
              <LiquidToggle
                ariaLabel={t("settings.followUps.label")}
                checked={followUps}
                onChange={handleFollowUpsChange}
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
                onChange={handleCitationsChange}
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
