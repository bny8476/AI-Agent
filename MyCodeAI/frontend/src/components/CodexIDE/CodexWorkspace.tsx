import { useEffect, useRef, useState } from "react";
import {
  DiffApplyResponse,
  DiffProposalRecord,
  DiffRollbackResponse,
  FileChangeProposal,
} from "../../services/api";
import { CodexDiffReview } from "./CodexDiffReview";
import { CodexCommandApproval } from "./CodexCommandApproval";
import {
  CommandApprovalRecord,
  WorkspaceExpiredError,
  closeTerminalSession,
  createTerminalSession,
  getTerminalOutput,
  handleWorkspaceStatusCheck,
  openWorkspaceInExplorer,
  pickWorkspaceFolder,
  runTerminalCommand,
} from "../../services/terminal";
import { MessageBranchItem } from "../../services/conversations";
import { MarkdownRenderer } from "../Chat/MarkdownRenderer";
import { MessageActions } from "../ui/message-actions";
import {
  Check,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  Code2,
  Copy,
  FileText,
  Folder,
  Globe,
  MessageSquare,
  MoreHorizontal,
  NotebookPen,
  PanelLeft,
  PanelRight,
  Paperclip,
  Pencil,
  Pin,
  Plus,
  RotateCcw,
  Search,
  Send,
  SlidersHorizontal,
  Square,
  SquarePen,
  Terminal,
  Trash2,
  X,
} from "lucide-react";

export interface IDEFileNode {
  name: string;
  path: string;
  type: "file" | "directory";
  children?: IDEFileNode[] | null;
}

export interface CodexMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  model?: string;
  rating?: "up" | "down" | null;
  workspace_excerpts?: { path: string; excerpt: string; truncated: boolean }[] | null;
  branch_index?: number | null;
  branch_count?: number | null;
  branches?: MessageBranchItem[] | null;
}

export interface CodexRecentChat {
  id: string;
  title: string;
  project_id: string | null;
  pinned?: boolean;
}

interface CodexAttachment {
  id: string;
  name: string;
  ext: string;
  size: number;
  fingerprint: string;
  content: string;
  truncated: boolean;
}

const SUPPORTED_ATTACHMENT_EXTS = new Set([
  ".txt", ".md", ".py", ".ts", ".tsx", ".js", ".jsx",
  ".json", ".yaml", ".yml", ".css", ".html", ".sql", ".csv",
]);
const MAX_CHARS_PER_FILE = 8000;
const MAX_TOTAL_ATTACHMENT_CHARS = 24000;

const SLASH_COMMANDS = [
  { id: "new", label: "/new", description: "Start a new Codex chat" },
  { id: "terminal", label: "/terminal", description: "Open Terminal sidebar" },
  { id: "notes", label: "/notes", description: "Open Notes scratchpad" },
  { id: "browser", label: "/browser", description: "Open Browser sidebar" },
  { id: "clear", label: "/clear", description: "Remove active workspace from sidebar (files stay on disk)" },
  { id: "shortcuts", label: "/shortcuts", description: "Show keyboard shortcuts" },
] as const;

const MENTION_ITEMS = [
  { id: "codex", label: "@codex", description: "Codex coding assistant", kind: "Agent" },
  { id: "assistant", label: "@assistant", description: "General assistant", kind: "Agent" },
] as const;

type PromptMenuState = {
  type: "slash" | "mention";
  query: string;
  start: number;
  end: number;
} | null;

function detectPromptTrigger(value: string, caret: number): PromptMenuState {
  const before = value.slice(0, caret);
  const lastWs = Math.max(before.lastIndexOf(" "), before.lastIndexOf("\n"), before.lastIndexOf("\t"));
  const start = lastWs + 1;
  const token = before.slice(start);
  if (token.startsWith("/") && !token.slice(1).includes("/")) {
    return { type: "slash", query: token.slice(1).toLowerCase(), start, end: caret };
  }
  if (token.startsWith("@") && !token.slice(1).includes("@")) {
    return { type: "mention", query: token.slice(1).toLowerCase(), start, end: caret };
  }
  return null;
}

interface CodexWorkspaceProps {
  projectId: string | null;
  projectName: string | null;
  files?: IDEFileNode[];
  messages?: CodexMessage[];
  recentConversations?: CodexRecentChat[];
  activeConversationId?: string | null;
  onSelectConversation?: (conversationId: string) => void;
  onRenameConversation?: (conversationId: string, title: string) => Promise<void> | void;
  onPinConversation?: (conversationId: string, pinned: boolean) => Promise<void> | void;
  onDeleteConversation?: (conversationId: string) => Promise<void> | void;
  onNewChat?: () => void;
  onOpenShortcuts?: () => void;
  chatStatus?: "idle" | "sending" | "receiving" | "completed" | "error";
  chatError?: string | null;
  onSendMessage?: (text: string, workspaceToken?: string | null) => void;
  onRetryMessage?: (messageId: string, content: string, workspaceToken?: string | null) => void;
  onEditMessage?: (
    messageId: string,
    newContent: string,
    workspaceToken?: string | null
  ) => Promise<void> | void;
  onRegenerateMessage?: (assistantMessageId: string, workspaceToken?: string | null) => void;
  onRateMessage?: (messageId: string, next: "up" | "down" | null) => Promise<void> | void;
  onStopGeneration?: () => void;
  onRegisterProject?: (name: string, workspacePath: string) => Promise<void>;
  onReadFile?: (projectId: string, path: string) => Promise<string>;
  activeProposals?: FileChangeProposal[];
  onApproveProposals?: (proposals: FileChangeProposal[]) => Promise<void>;
  onRejectProposals?: () => void;
  activeDiffProposal?: DiffProposalRecord | null;
  diffLoading?: boolean;
  diffError?: string | null;
  onDismissDiff?: () => void;
  onDiffApplied?: (result: DiffApplyResponse) => void;
  onDiffRolledBack?: (result: DiffRollbackResponse) => void;
  activeCommandApproval?: CommandApprovalRecord | null;
  onCommandApprovalUpdated?: (record: CommandApprovalRecord) => void;
  onDismissCommandApproval?: () => void;
  onSelectBranch?: (messageId: string, branchIndex: number) => Promise<void>;
  onSwitchToChat: () => void;
  logoSrc?: string;
}

export function CodexWorkspace({
  projectId,
  projectName,
  messages = [],
  recentConversations = [],
  activeConversationId = null,
  onSelectConversation,
  onRenameConversation,
  onPinConversation,
  onDeleteConversation,
  onNewChat,
  onOpenShortcuts,
  chatStatus = "idle",
  chatError = null,
  onSendMessage,
  onRetryMessage,
  onEditMessage,
  onRegenerateMessage,
  onRateMessage,
  onStopGeneration,
  activeProposals = [],
  onApproveProposals,
  onRejectProposals,
  activeDiffProposal = null,
  diffLoading = false,
  diffError = null,
  onDismissDiff,
  onDiffApplied,
  onDiffRolledBack,
  activeCommandApproval = null,
  onCommandApprovalUpdated,
  onDismissCommandApproval,
  onSelectBranch,
  onSwitchToChat,
  logoSrc,
}: CodexWorkspaceProps) {
  const [sidebarOpen, setSidebarOpen] = useState(true);
  const [rightSidebarOpen, setRightSidebarOpen] = useState(true);
  const [rightTabs, setRightTabs] = useState<
    Array<{ id: string; title: string; view: "tools" | "terminal" | "notes" | "browser" }>
  >([{ id: "tab-1", title: "New tab", view: "tools" }]);
  const [activeRightTabId, setActiveRightTabId] = useState("tab-1");
  const [urlInput, setUrlInput] = useState("");
  const [urlError, setUrlError] = useState<string | null>(null);
  const [termSessionId, setTermSessionId] = useState<string | null>(null);
  const termSessionIdRef = useRef<string | null>(null);
  const workspaceGenRef = useRef(0);
  const unmountCleanupTimerRef = useRef<number | null>(null);
  const [termCmd, setTermCmd] = useState("");
  const [termOutput, setTermOutput] = useState<string | null>(null);
  const [termBusy, setTermBusy] = useState(false);
  const [notesText, setNotesText] = useState(() => {
    try {
      return localStorage.getItem("mycodeai_codex_notes") ?? "";
    } catch {
      return "";
    }
  });
  const [confirmClearNotes, setConfirmClearNotes] = useState(false);
  const [modeMenuOpen, setModeMenuOpen] = useState(false);
  const [sidebarSearch, setSidebarSearch] = useState("");
  const [projectsExpanded, setProjectsExpanded] = useState(true);
  const [recentExpanded, setRecentExpanded] = useState(true);
  const [recentMenuId, setRecentMenuId] = useState<string | null>(null);
  const [renamingChatId, setRenamingChatId] = useState<string | null>(null);
  const [renameValue, setRenameValue] = useState("");
  const [input, setInput] = useState("");
  const [editingCodexMsgId, setEditingCodexMsgId] = useState<string | null>(null);
  const [copiedUserMsgId, setCopiedUserMsgId] = useState<string | null>(null);
  const [branchBusyMsgId, setBranchBusyMsgId] = useState<string | null>(null);
  const composerRef = useRef<HTMLTextAreaElement | null>(null);
  const [promptMenu, setPromptMenu] = useState<PromptMenuState>(null);
  const [menuIndex, setMenuIndex] = useState(0);
  const [attachments, setAttachments] = useState<CodexAttachment[]>([]);
  const [attachError, setAttachError] = useState<string | null>(null);
  const attachInputRef = useRef<HTMLInputElement | null>(null);
  const [activeWorkspaceToken, setActiveWorkspaceToken] = useState<string | null>(() => {
    try {
      return sessionStorage.getItem("mycodeai_codex_ws_token");
    } catch {
      return null;
    }
  });
  const [activeWorkspaceName, setActiveWorkspaceName] = useState<string | null>(() => {
    try {
      return sessionStorage.getItem("mycodeai_codex_ws_name");
    } catch {
      return null;
    }
  });
  const [wsError, setWsError] = useState<string | null>(null);
  const activeWorkspaceTokenRef = useRef<string | null>(activeWorkspaceToken);
  activeWorkspaceTokenRef.current = activeWorkspaceToken;

  useEffect(() => {
    const token = activeWorkspaceToken;
    if (!token) return;
    let cancelled = false;
    void handleWorkspaceStatusCheck(
      token,
      () => activeWorkspaceTokenRef.current,
      "mycodeai_codex_ws_token",
      (message) => {
        if (cancelled) return;
        try {
          sessionStorage.removeItem("mycodeai_codex_ws_name");
        } catch {
          // ignore storage errors
        }
        setActiveWorkspaceToken(null);
        setActiveWorkspaceName(null);
        setWsError(message);
      },
      sessionStorage
    ).catch((err) => {
      if (cancelled) return;
      if (err instanceof WorkspaceExpiredError) return;
      if (activeWorkspaceTokenRef.current !== token) return;
      setWsError(err instanceof Error ? err.message : "Unable to verify workspace session.");
    });
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    if (chatError && chatError.toLowerCase().includes("workspace session not found or expired")) {
      setActiveWorkspaceToken(null);
      setActiveWorkspaceName(null);
      setWsError("Workspace session expired or was reset. Click Projects (+) to reopen your folder.");
    }
  }, [chatError]);
  const [wsPicking, setWsPicking] = useState(false);
  const [wsMenuOpen, setWsMenuOpen] = useState(false);
  const [pinnedWorkspaceName, setPinnedWorkspaceName] = useState<string | null>(() => {
    try {
      return localStorage.getItem("mycodeai_codex_pinned_ws");
    } catch {
      return null;
    }
  });
  const [proposalBusy, setProposalBusy] = useState(false);

  const messagesEndRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages.length, chatStatus]);

  useEffect(() => {
    setAttachments([]);
    setAttachError(null);
    setEditingCodexMsgId(null);
  }, [activeConversationId]);

  useEffect(() => {
    if (chatStatus === "completed") {
      setAttachments([]);
    }
  }, [chatStatus]);

  useEffect(() => {
    try {
      localStorage.setItem("mycodeai_codex_notes", notesText);
    } catch {
      // ignore storage errors
    }
  }, [notesText]);

  useEffect(() => {
    if (!wsMenuOpen) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setWsMenuOpen(false);
    };
    const onClick = () => setWsMenuOpen(false);
    window.addEventListener("keydown", onKey);
    window.addEventListener("click", onClick);
    return () => {
      window.removeEventListener("keydown", onKey);
      window.removeEventListener("click", onClick);
    };
  }, [wsMenuOpen]);

  useEffect(() => {
    if (!promptMenu) return;
    const onClick = () => setPromptMenu(null);
    window.addEventListener("click", onClick);
    return () => window.removeEventListener("click", onClick);
  }, [promptMenu]);

  const filteredSlash =
    promptMenu?.type === "slash"
      ? SLASH_COMMANDS.filter((c) => c.label.slice(1).includes(promptMenu.query))
      : [];
  const filteredMentions =
    promptMenu?.type === "mention"
      ? MENTION_ITEMS.filter((m) => m.label.slice(1).includes(promptMenu.query))
      : [];

  const executeSlashCommand = (cmdId: string) => {
    if (promptMenu) {
      const nextVal = input.slice(0, promptMenu.start) + input.slice(promptMenu.end);
      setInput(nextVal);
    }
    setPromptMenu(null);
    setMenuIndex(0);
    if (cmdId === "new") (onNewChat ?? onSwitchToChat)();
    else if (cmdId === "terminal") setActiveTabView("terminal", "Terminal");
    else if (cmdId === "notes") setActiveTabView("notes", "Notes");
    else if (cmdId === "browser") setActiveTabView("browser", "Browser");
    else if (cmdId === "clear") handleClearFolder();
    else if (cmdId === "shortcuts") onOpenShortcuts?.();
  };

  const insertMention = (label: string) => {
    if (!promptMenu) return;
    const before = input.slice(0, promptMenu.start);
    const after = input.slice(promptMenu.end);
    const inserted = `${label} `;
    const nextVal = `${before}${inserted}${after}`;
    const nextCaret = before.length + inserted.length;
    setInput(nextVal);
    setPromptMenu(null);
    setMenuIndex(0);
    requestAnimationFrame(() => {
      composerRef.current?.focus();
      composerRef.current?.setSelectionRange(nextCaret, nextCaret);
    });
  };

  const activeRightTab =
    rightTabs.find((t) => t.id === activeRightTabId) ?? rightTabs[0];

  const setActiveTabView = (
    view: "tools" | "terminal" | "notes" | "browser",
    title?: string
  ) => {
    setRightTabs((prev) =>
      prev.map((t) =>
        t.id === activeRightTab.id
          ? { ...t, view, title: title ?? t.title }
          : t
      )
    );
  };

  const handleAddRightTab = () => {
    const id = `tab-${Date.now()}`;
    setRightTabs((prev) => [...prev, { id, title: "New tab", view: "tools" }]);
    setActiveRightTabId(id);
  };

  const handleCloseRightTab = (id: string) => {
    setRightTabs((prev) => {
      if (prev.length <= 1) {
        return [{ id: "tab-1", title: "New tab", view: "tools" }];
      }
      const next = prev.filter((t) => t.id !== id);
      if (activeRightTabId === id && next.length > 0) {
        setActiveRightTabId(next[0].id);
      }
      return next;
    });
  };

  const handleUrlSubmit = () => {
    const raw = urlInput.trim();
    if (!raw) {
      setUrlError("Enter an http:// or https:// URL.");
      return;
    }
    try {
      const parsed = new URL(raw);
      if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
        setUrlError("Only http:// and https:// URLs are supported.");
        return;
      }
      setUrlError(null);
      window.open(parsed.toString(), "_blank", "noopener,noreferrer");
    } catch {
      setUrlError("Invalid URL. Include http:// or https://.");
    }
  };

  useEffect(() => {
    termSessionIdRef.current = termSessionId;
  }, [termSessionId]);

  useEffect(() => {
    if (unmountCleanupTimerRef.current !== null) {
      window.clearTimeout(unmountCleanupTimerRef.current);
      unmountCleanupTimerRef.current = null;
    }
    return () => {
      unmountCleanupTimerRef.current = window.setTimeout(() => {
        workspaceGenRef.current += 1;
        const sid = termSessionIdRef.current;
        termSessionIdRef.current = null;
        if (sid) {
          void closeTerminalSession(sid).catch(() => {});
        }
      }, 0);
    };
  }, []);

  const closeCurrentTerminalSession = () => {
    const sid = termSessionIdRef.current;
    termSessionIdRef.current = null;
    setTermSessionId(null);
    if (sid) {
      void closeTerminalSession(sid).catch(() => {});
    }
  };

  const handleRunTerminal = async () => {
    const cmd = termCmd.trim();
    if (!cmd || termBusy) return;
    if (!activeWorkspaceToken && !projectId) {
      setTermOutput("Open a folder first to run terminal commands.");
      return;
    }
    setTermBusy(true);
    const gen = workspaceGenRef.current;
    try {
      let sid = termSessionIdRef.current;
      if (!sid) {
        const created = await createTerminalSession(projectId, activeWorkspaceToken);
        if (gen !== workspaceGenRef.current) {
          void closeTerminalSession(created.session_id).catch(() => {});
          return;
        }
        sid = created.session_id;
        termSessionIdRef.current = sid;
        setTermSessionId(sid);
      }
      const res = await runTerminalCommand(sid, cmd);
      if (gen !== workspaceGenRef.current) return;
      const outRes = await getTerminalOutput(sid);
      if (gen !== workspaceGenRef.current) return;
      const combined = [outRes.stdout, outRes.stderr].filter(Boolean).join("\n");
      setTermOutput(combined || `(exit ${res.exit_code ?? 0})`);
    } catch (err) {
      if (gen === workspaceGenRef.current) {
        setTermOutput(err instanceof Error ? err.message : "Command failed.");
      }
    } finally {
      if (gen === workspaceGenRef.current) {
        setTermBusy(false);
      }
    }
  };

  const handleAttachFiles = async (selected: File[]) => {
    if (selected.length === 0) return;
    setAttachError(null);
    const next: CodexAttachment[] = [...attachments];
    let totalChars = next.reduce((sum, a) => sum + a.content.length, 0);

    for (const file of selected) {
      const dotIdx = file.name.lastIndexOf(".");
      const ext = dotIdx >= 0 ? file.name.slice(dotIdx).toLowerCase() : "";
      if (!SUPPORTED_ATTACHMENT_EXTS.has(ext)) {
        setAttachError(`Unsupported file type: ${file.name}`);
        continue;
      }
      let raw = "";
      try {
        raw = await file.text();
      } catch {
        setAttachError(`Failed to read file: ${file.name}`);
        continue;
      }
      if (!raw.trim()) {
        setAttachError(`File is empty: ${file.name}`);
        continue;
      }
      const fingerprint = `${file.name}:${file.size}:${file.lastModified}:${raw.slice(0, 64)}`;
      if (next.some((a) => a.fingerprint === fingerprint)) {
        setAttachError(`Already attached: ${file.name}`);
        continue;
      }
      const truncated = raw.length > MAX_CHARS_PER_FILE;
      const content = truncated ? raw.slice(0, MAX_CHARS_PER_FILE) : raw;
      if (totalChars + content.length > MAX_TOTAL_ATTACHMENT_CHARS) {
        setAttachError(
          `Total attachment limit (${MAX_TOTAL_ATTACHMENT_CHARS.toLocaleString()} chars) exceeded.`
        );
        break;
      }
      totalChars += content.length;
      next.push({
        id: `${file.name}-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
        name: file.name,
        ext: ext.replace(".", "").toUpperCase(),
        size: file.size,
        fingerprint,
        content,
        truncated,
      });
    }
    setAttachments(next);
  };

  const handleSubmit = () => {
    const trimmed = input.trim();
    if ((!trimmed && attachments.length === 0) || !onSendMessage || isBusy) {
      return;
    }
    setAttachError(null);
    let finalPrompt = trimmed;
    if (attachments.length > 0) {
      const blocks = attachments.map((att) => {
        const notice = att.truncated
          ? ` (truncated to ${MAX_CHARS_PER_FILE.toLocaleString()} chars)`
          : "";
        return `[Attached file: ${att.name}${notice}]\n\`\`\`\n${att.content}\n\`\`\``;
      });
      finalPrompt = [trimmed, ...blocks].filter(Boolean).join("\n\n");
    }
    if (editingCodexMsgId && onEditMessage) {
      const targetId = editingCodexMsgId;
      setEditingCodexMsgId(null);
      setInput("");
      void onEditMessage(targetId, finalPrompt, activeWorkspaceToken);
      return;
    }
    onSendMessage(finalPrompt, activeWorkspaceToken);
    setInput("");
  };

  const handleApprove = async () => {
    if (!onApproveProposals || activeProposals.length === 0) return;
    setProposalBusy(true);
    try {
      await onApproveProposals(activeProposals);
    } finally {
      setProposalBusy(false);
    }
  };

  const isBusy = chatStatus === "sending" || chatStatus === "receiving";

  const projectRecentChats = recentConversations.filter(
    (c) =>
      !sidebarSearch.trim() ||
      c.title.toLowerCase().includes(sidebarSearch.trim().toLowerCase())
  );

  const handleOpenFolder = async () => {
    if (wsPicking) return;
    setWsError(null);
    setWsPicking(true);
    try {
      const res = await pickWorkspaceFolder();
      if (res.cancelled || !res.workspace_token) {
        return;
      }
      workspaceGenRef.current += 1;
      closeCurrentTerminalSession();
      setActiveWorkspaceToken(res.workspace_token);
      setActiveWorkspaceName(res.name ?? "Workspace");
      setTermOutput(null);
      try {
        sessionStorage.setItem("mycodeai_codex_ws_token", res.workspace_token);
        sessionStorage.setItem("mycodeai_codex_ws_name", res.name ?? "Workspace");
      } catch {
        // ignore storage errors
      }
    } catch (err) {
      setWsError(err instanceof Error ? err.message : "Failed to open folder.");
    } finally {
      setWsPicking(false);
    }
  };

  const handleClearFolder = () => {
    workspaceGenRef.current += 1;
    closeCurrentTerminalSession();
    setActiveWorkspaceToken(null);
    setActiveWorkspaceName(null);
    setTermOutput(null);
    setWsError(null);
    try {
      sessionStorage.removeItem("mycodeai_codex_ws_token");
      sessionStorage.removeItem("mycodeai_codex_ws_name");
    } catch {
      // ignore storage errors
    }
  };

  return (
    <div className="flex h-screen w-screen overflow-hidden bg-[#0f1115] text-[#e5e7eb] select-none">
      {/* Mobile backdrop */}
      {sidebarOpen && (
        <div
          className="fixed inset-0 z-20 bg-black/50 md:hidden"
          onClick={() => setSidebarOpen(false)}
        />
      )}

      {/* Compact Dark Left Sidebar */}
      <aside
        className={`${
          sidebarOpen ? "translate-x-0 w-64" : "-translate-x-full w-0 md:w-0"
        } fixed md:static inset-y-0 left-0 z-30 flex flex-col border-r border-[#1e222a] bg-[#111317] transition-all duration-200 overflow-hidden shrink-0`}
      >
        {/* Top Workspace Header */}
        <div className="relative flex h-12 items-center justify-between px-3.5 pt-1">
          <button
            type="button"
            onClick={() => setModeMenuOpen((v) => !v)}
            className="flex items-center gap-2 min-w-0 rounded-lg px-1.5 py-1 hover:bg-[#1c2028] transition-colors"
          >
            {logoSrc ? (
              <img src={logoSrc} alt="Codex" className="h-5 w-5 rounded object-contain shrink-0" />
            ) : (
              <div className="flex h-5 w-5 items-center justify-center rounded bg-[#222732] text-[11px] font-semibold text-white shrink-0">
                C
              </div>
            )}
            <span className="truncate text-[13px] font-semibold text-white">Codex</span>
            <ChevronDown size={13} className="text-[#6b7280] shrink-0" />
          </button>
          <button
            type="button"
            onClick={() => setSidebarOpen(false)}
            className="rounded-md p-1.5 text-[#9ca3af] hover:bg-[#1c2028] hover:text-white"
            title="Collapse sidebar"
          >
            <PanelLeft size={15} />
          </button>

          {modeMenuOpen && (
            <div className="absolute left-3 top-12 z-40 w-48 rounded-lg border border-[#262b36] bg-[#161920] p-1 shadow-lg">
              <button
                type="button"
                onClick={() => {
                  setModeMenuOpen(false);
                  onSwitchToChat();
                }}
                className="flex w-full items-center gap-2 rounded-md px-2.5 py-1.5 text-xs font-medium text-[#e5e7eb] hover:bg-[#222732]"
              >
                <MessageSquare size={14} className="text-[#9ca3af]" />
                <span>ChatGPT Mode</span>
              </button>
            </div>
          )}
        </div>

        {/* Search Bar */}
        <div className="px-3 py-2">
          <div className="flex items-center gap-2 rounded-lg border border-[#222730] bg-[#161920] px-2.5 py-1.5">
            <Search size={13} className="text-[#6b7280] shrink-0" />
            <input
              type="text"
              data-search-input="codex"
              value={sidebarSearch}
              onChange={(e) => setSidebarSearch(e.target.value)}
              placeholder="Search..."
              className="w-full bg-transparent text-xs text-[#e5e7eb] placeholder-[#6b7280] focus:outline-none select-text"
            />
          </div>
        </div>

        {/* Primary Navigation */}
        <nav className="px-2.5 space-y-0.5">
          <button
            type="button"
            onClick={() => (onNewChat ? onNewChat() : onSwitchToChat())}
            className="flex w-full items-center gap-2.5 rounded-lg bg-[#1d212a] px-2.5 py-1.5 text-xs font-medium text-white hover:bg-[#242934] transition-colors"
          >
            <SquarePen size={14} className="text-[#d1d5db]" />
            <span>New chat</span>
          </button>

          <button
            type="button"
            onClick={() => setSidebarSearch("")}
            className="flex w-full items-center gap-2.5 rounded-lg px-2.5 py-1.5 text-xs font-medium text-[#9ca3af] hover:bg-[#181b22] hover:text-white transition-colors"
          >
            <Folder size={14} />
            <span>Folders</span>
          </button>
        </nav>

        {/* Projects Section */}
        <div className="mt-4 px-3 space-y-2">
          <div className="flex items-center justify-between px-1">
            <button
              type="button"
              onClick={() => setProjectsExpanded((v) => !v)}
              className="flex items-center gap-1 rounded-md px-1 py-0.5 text-xs font-medium text-[#d1d5db] hover:bg-[#1c2028] hover:text-white"
            >
              <span>Projects</span>
              <ChevronDown
                size={12}
                className={`text-[#6b7280] transition-transform ${projectsExpanded ? "" : "-rotate-90"}`}
              />
            </button>
            <div className="flex items-center gap-1">
              <button
                type="button"
                onClick={() => setProjectsExpanded((v) => !v)}
                className="rounded p-1 text-[#6b7280] hover:bg-[#1c2028] hover:text-white"
                title="Project options"
              >
                <SlidersHorizontal size={13} />
              </button>
              <button
                type="button"
                onClick={() => void handleOpenFolder()}
                disabled={wsPicking}
                className="rounded p-1 text-[#6b7280] hover:bg-[#1c2028] hover:text-white disabled:opacity-40"
                title="Open Folder"
              >
                <Plus size={14} />
              </button>
            </div>
          </div>

          {projectsExpanded && (
            <>
              {activeWorkspaceName || projectName || projectId ? (
                <div className="group relative flex items-center justify-between gap-2 rounded-lg bg-[#181b22] px-2.5 py-1.5 text-xs text-white">
                  <div className="flex items-center gap-2 min-w-0">
                    <Folder size={14} className="text-[#9ca3af] shrink-0" />
                    <span className="truncate font-medium">
                      {activeWorkspaceName || projectName || `Project ${projectId}`}
                    </span>
                    {pinnedWorkspaceName &&
                      pinnedWorkspaceName ===
                        (activeWorkspaceName || projectName || `Project ${projectId}`) && (
                        <Pin size={11} className="shrink-0 text-[#9ca3af]" />
                      )}
                  </div>
                  <button
                    type="button"
                    onClick={(e) => {
                      e.stopPropagation();
                      setWsMenuOpen((v) => !v);
                    }}
                    className={`rounded p-0.5 text-[#6b7280] hover:bg-[#262b36] hover:text-white shrink-0 ${
                      wsMenuOpen ? "opacity-100" : "opacity-0 group-hover:opacity-100"
                    }`}
                    title="Workspace options"
                  >
                    <MoreHorizontal size={13} />
                  </button>

                  {wsMenuOpen && (
                    <div
                      onClick={(e) => e.stopPropagation()}
                      className="absolute right-1 top-8 z-40 w-40 rounded-lg border border-[#262b36] bg-[#161920] p-1 shadow-lg"
                    >
                      <button
                        type="button"
                        onClick={() => {
                          const label =
                            activeWorkspaceName || projectName || `Project ${projectId}`;
                          const next = pinnedWorkspaceName === label ? null : label;
                          setPinnedWorkspaceName(next);
                          try {
                            if (next) {
                              localStorage.setItem("mycodeai_codex_pinned_ws", next);
                            } else {
                              localStorage.removeItem("mycodeai_codex_pinned_ws");
                            }
                          } catch {
                            // ignore storage errors
                          }
                          setWsMenuOpen(false);
                        }}
                        className="flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-xs text-[#e5e7eb] hover:bg-[#222732]"
                      >
                        <Pin size={12} className="text-[#9ca3af]" />
                        <span>
                          {pinnedWorkspaceName ===
                          (activeWorkspaceName || projectName || `Project ${projectId}`)
                            ? "Unpin"
                            : "Pin"}
                        </span>
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          setWsMenuOpen(false);
                          if (!activeWorkspaceToken) {
                            setWsError("Open a folder first to open in Explorer.");
                            return;
                          }
                          void openWorkspaceInExplorer(activeWorkspaceToken).catch((err) => {
                            setWsError(
                              err instanceof Error ? err.message : "Failed to open Explorer."
                            );
                          });
                        }}
                        className="flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-xs text-[#e5e7eb] hover:bg-[#222732]"
                      >
                        <Folder size={12} className="text-[#9ca3af]" />
                        <span>Open in Explorer</span>
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          setWsMenuOpen(false);
                          handleClearFolder();
                        }}
                        className="flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-xs text-red-400 hover:bg-[#222732]"
                      >
                        <Trash2 size={12} />
                        <span>Remove project</span>
                      </button>
                    </div>
                  )}
                </div>
              ) : (
                <p className="px-2 text-xs text-[#6b7280]">No folder opened</p>
              )}
              {wsError && <p className="px-2 text-[11px] text-red-400">{wsError}</p>}
            </>
          )}
        </div>

        {/* Recent Dropdown */}
        <div className="mt-4 flex-1 overflow-y-auto px-3 pb-3 space-y-2">
          <div className="flex items-center px-1">
            <button
              type="button"
              onClick={() => setRecentExpanded((v) => !v)}
              className="flex items-center gap-1 rounded-md px-1 py-0.5 text-xs font-medium text-[#d1d5db] hover:bg-[#1c2028] hover:text-white"
            >
              <span>Recent</span>
              <ChevronDown
                size={12}
                className={`text-[#6b7280] transition-transform ${recentExpanded ? "" : "-rotate-90"}`}
              />
            </button>
          </div>

          {recentExpanded && (
            <>
              {projectRecentChats.length === 0 ? (
                <p className="px-2 text-xs text-[#6b7280]">No recent chats</p>
              ) : (
                <ul className="space-y-0.5">
                  {projectRecentChats.map((chat) => {
                    const isActive = chat.id === activeConversationId;
                    const isMenuOpen = recentMenuId === chat.id;
                    const isRenaming = renamingChatId === chat.id;
                    return (
                      <li key={chat.id} className="group relative">
                        {isRenaming ? (
                          <form
                            onSubmit={(e) => {
                              e.preventDefault();
                              const trimmed = renameValue.trim();
                              if (trimmed && onRenameConversation) {
                                void onRenameConversation(chat.id, trimmed);
                              }
                              setRenamingChatId(null);
                            }}
                            className="px-1 py-0.5"
                          >
                            <input
                              type="text"
                              autoFocus
                              value={renameValue}
                              onChange={(e) => setRenameValue(e.target.value)}
                              onKeyDown={(e) => {
                                if (e.key === "Escape") {
                                  setRenamingChatId(null);
                                }
                              }}
                              onBlur={() => setRenamingChatId(null)}
                              className="w-full rounded border border-[#3b4252] bg-[#161920] px-2 py-1 text-xs text-white focus:outline-none select-text"
                            />
                          </form>
                        ) : (
                          <div
                            className={`flex items-center justify-between gap-1 rounded-md px-2 py-1.5 text-xs transition-colors ${
                              isActive
                                ? "bg-[#1d212a] text-white font-medium"
                                : "text-[#9ca3af] hover:bg-[#181b22] hover:text-[#e5e7eb]"
                            }`}
                          >
                            <button
                              type="button"
                              onClick={() => onSelectConversation?.(chat.id)}
                              className="flex flex-1 items-center gap-2 min-w-0 text-left"
                              title={chat.title}
                            >
                              <MessageSquare size={13} className="shrink-0 text-[#6b7280]" />
                              <span className="truncate">{chat.title}</span>
                              {chat.pinned && (
                                <Pin size={11} className="shrink-0 text-[#9ca3af]" />
                              )}
                            </button>
                            <button
                              type="button"
                              onClick={(e) => {
                                e.stopPropagation();
                                setRecentMenuId(isMenuOpen ? null : chat.id);
                              }}
                              className={`rounded p-0.5 text-[#6b7280] hover:bg-[#262b36] hover:text-white shrink-0 ${
                                isMenuOpen ? "opacity-100" : "opacity-0 group-hover:opacity-100"
                              }`}
                              title="More options"
                            >
                              <MoreHorizontal size={13} />
                            </button>
                          </div>
                        )}

                        {isMenuOpen && (
                          <div className="absolute right-1 top-8 z-40 w-32 rounded-lg border border-[#262b36] bg-[#161920] p-1 shadow-lg">
                            <button
                              type="button"
                              onClick={() => {
                                setRecentMenuId(null);
                                setRenameValue(chat.title);
                                setRenamingChatId(chat.id);
                              }}
                              className="flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-xs text-[#e5e7eb] hover:bg-[#222732]"
                            >
                              <Pencil size={12} className="text-[#9ca3af]" />
                              <span>Rename</span>
                            </button>
                            <button
                              type="button"
                              onClick={() => {
                                setRecentMenuId(null);
                                void onPinConversation?.(chat.id, !chat.pinned);
                              }}
                              className="flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-xs text-[#e5e7eb] hover:bg-[#222732]"
                            >
                              <Pin size={12} className="text-[#9ca3af]" />
                              <span>{chat.pinned ? "Unpin" : "Pin"}</span>
                            </button>
                            <button
                              type="button"
                              onClick={() => {
                                setRecentMenuId(null);
                                void onDeleteConversation?.(chat.id);
                              }}
                              className="flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-xs text-red-400 hover:bg-[#222732]"
                            >
                              <Trash2 size={12} />
                              <span>Delete</span>
                            </button>
                          </div>
                        )}
                      </li>
                    );
                  })}
                </ul>
              )}
            </>
          )}
        </div>
      </aside>

      {/* Main Central Conversation Workspace */}
      <main className="flex flex-1 flex-col min-w-0 bg-[#0f1115]">
        {/* Top Bar */}
        <header className="flex h-12 items-center justify-between border-b border-[#1f242d] px-4 shrink-0">
          <div className="flex items-center gap-2.5 min-w-0">
            {!sidebarOpen && (
              <button
                type="button"
                onClick={() => setSidebarOpen(true)}
                className="rounded-md p-1.5 text-[#9ca3af] hover:bg-[#1f242d] hover:text-white"
                title="Expand sidebar"
              >
                <PanelLeft size={16} />
              </button>
            )}
            <span className="truncate text-sm font-medium text-white">
              {projectName || "Codex Workspace"}
            </span>
          </div>
          <div className="flex items-center gap-1.5">
            {onOpenShortcuts && (
              <button
                type="button"
                onClick={onOpenShortcuts}
                className="flex h-6 w-6 items-center justify-center rounded-md border border-[#262b36] bg-[#161920] text-xs font-medium text-[#9ca3af] hover:bg-[#1f242d] hover:text-white"
                title="Keyboard shortcuts (Ctrl+Alt+/)"
              >
                ?
              </button>
            )}
            {!rightSidebarOpen && (
              <button
                type="button"
                onClick={() => setRightSidebarOpen(true)}
                className="rounded-md p-1.5 text-[#9ca3af] hover:bg-[#1f242d] hover:text-white"
                title="Expand right sidebar"
              >
                <PanelRight size={16} />
              </button>
            )}
          </div>
        </header>

        {/* Scrollable Conversation Area */}
        <div className="flex-1 overflow-y-auto px-4 py-6">
          <div className="mx-auto flex w-full max-w-3xl flex-col gap-5">
            {messages.length === 0 ? (
              <div className="flex min-h-[52vh] flex-col items-center justify-center text-center px-4">
                <div className="mb-4 flex h-11 w-11 items-center justify-center rounded-xl border border-[#262b36] bg-[#161920] text-[#e5e7eb]">
                  <Code2 size={20} />
                </div>
                <h1 className="text-xl font-semibold tracking-tight text-white">
                  What are we building?
                </h1>
                <p className="mt-2 max-w-md text-sm text-[#9ca3af]">
                  Ask Codex to inspect your project, explain code, or propose changes.
                </p>
              </div>
            ) : (
              messages.map((msg) => (
                <div
                  key={msg.id}
                  className={`group flex flex-col gap-1 ${
                    msg.role === "user" ? "items-end" : "items-start"
                  }`}
                >
                  <div
                    className={`max-w-[85%] rounded-xl px-4 py-3 text-sm leading-relaxed break-words overflow-x-auto ${
                      msg.role === "user"
                        ? "bg-[#1f242d] text-white border border-[#2b313d] whitespace-pre-wrap"
                        : "bg-[#14171c] text-[#e5e7eb] border border-[#1f242d]"
                    }`}
                  >
                    {msg.role === "assistant" ? (
                      <MarkdownRenderer content={msg.content} />
                    ) : (
                      msg.content
                    )}
                  </div>
                  {msg.role === "assistant" &&
                    Array.isArray(msg.workspace_excerpts) &&
                    msg.workspace_excerpts.length > 0 && (
                      <details className="w-full rounded-md border border-zinc-800 bg-[#0d1117] text-xs text-zinc-300">
                        <summary className="cursor-pointer select-none px-3 py-1.5 text-[11px] font-medium text-zinc-400 hover:text-zinc-200">
                          Retrieved Source Excerpt ({msg.workspace_excerpts.length})
                        </summary>
                        <div className="border-t border-zinc-800 divide-y divide-zinc-800/80 max-h-72 overflow-y-auto">
                          {msg.workspace_excerpts.map((item, idx) => (
                            <div key={`${item.path}-${idx}`} className="p-2.5 space-y-1.5">
                              <div className="flex items-center justify-between gap-2 text-[11px]">
                                <span className="font-mono text-zinc-200 truncate">
                                  {item.path}
                                </span>
                                {item.truncated && (
                                  <span className="shrink-0 rounded border border-zinc-700 px-1.5 py-0.5 text-[10px] text-zinc-400">
                                    Truncated
                                  </span>
                                )}
                              </div>
                              <pre className="font-mono text-[11px] leading-5 bg-[#161b22] border border-zinc-800/80 rounded p-2 max-h-48 overflow-auto text-zinc-300 whitespace-pre">
                                {item.excerpt}
                              </pre>
                            </div>
                          ))}
                        </div>
                      </details>
                    )}
                  {msg.role === "user" ? (
                    <div className="flex items-center gap-1 opacity-0 group-hover:opacity-100 transition-opacity px-1">
                      <button
                        type="button"
                        disabled={isBusy}
                        onClick={() => onRetryMessage?.(msg.id, msg.content, activeWorkspaceToken)}
                        className="rounded p-1 text-[#6b7280] hover:bg-[#1a1e25] hover:text-white disabled:opacity-40"
                        title="Retry prompt"
                      >
                        <RotateCcw size={12} />
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          void navigator.clipboard?.writeText(msg.content);
                          setCopiedUserMsgId(msg.id);
                          window.setTimeout(() => setCopiedUserMsgId(null), 1500);
                        }}
                        className="rounded p-1 text-[#6b7280] hover:bg-[#1a1e25] hover:text-white"
                        title="Copy prompt"
                      >
                        {copiedUserMsgId === msg.id ? <Check size={12} /> : <Copy size={12} />}
                      </button>
                      <button
                        type="button"
                        disabled={isBusy}
                        onClick={() => {
                          setEditingCodexMsgId(msg.id);
                          setInput(msg.content);
                          composerRef.current?.focus();
                        }}
                        className="rounded p-1 text-[#6b7280] hover:bg-[#1a1e25] hover:text-white disabled:opacity-40"
                        title="Edit prompt"
                      >
                        <Pencil size={12} />
                      </button>
                    </div>
                  ) : (
                    <>
                    <MessageActions
                      content={msg.content}
                      initialRating={msg.rating ?? null}
                      onRate={(next) => onRateMessage?.(msg.id, next)}
                      onRegenerate={
                        isBusy
                          ? undefined
                          : () => onRegenerateMessage?.(msg.id, activeWorkspaceToken)
                      }
                    />
                    {msg.role === "assistant" &&
                      (msg.branch_count ?? 0) > 1 &&
                      typeof msg.branch_index === "number" && (
                        <div className="inline-flex items-center gap-1 text-[11px] text-zinc-400 select-none">
                          <button
                            type="button"
                            disabled={
                              branchBusyMsgId === msg.id || msg.branch_index <= 0
                            }
                            onClick={async () => {
                              if (!onSelectBranch || msg.branch_index == null) return;
                              setBranchBusyMsgId(msg.id);
                              try {
                                await onSelectBranch(msg.id, msg.branch_index - 1);
                              } finally {
                                setBranchBusyMsgId(null);
                              }
                            }}
                            className="p-0.5 rounded hover:bg-[#1a1e25] hover:text-white disabled:opacity-35 disabled:cursor-not-allowed"
                            title="Previous branch"
                            aria-label="Previous branch"
                          >
                            <ChevronLeft size={13} />
                          </button>
                          <span className="font-mono text-[11px] tabular-nums">
                            {msg.branch_index + 1} / {msg.branch_count}
                          </span>
                          <button
                            type="button"
                            disabled={
                              branchBusyMsgId === msg.id ||
                              msg.branch_index >= (msg.branch_count ?? 1) - 1
                            }
                            onClick={async () => {
                              if (!onSelectBranch || msg.branch_index == null) return;
                              setBranchBusyMsgId(msg.id);
                              try {
                                await onSelectBranch(msg.id, msg.branch_index + 1);
                              } finally {
                                setBranchBusyMsgId(null);
                              }
                            }}
                            className="p-0.5 rounded hover:bg-[#1a1e25] hover:text-white disabled:opacity-35 disabled:cursor-not-allowed"
                            title="Next branch"
                            aria-label="Next branch"
                          >
                            <ChevronRight size={13} />
                          </button>
                        </div>
                      )}
                    </>
                  )}
                </div>
              ))
            )}

            {isBusy && (
              <div className="flex justify-start">
                <div className="rounded-xl border border-[#1f242d] bg-[#14171c] px-4 py-2.5 text-xs text-[#9ca3af]">
                  Thinking...
                </div>
              </div>
            )}

            {chatError && (
              <div className="rounded-lg border border-red-900/60 bg-red-950/40 px-4 py-2.5 text-xs text-red-300">
                {chatError}
              </div>
            )}

            {(activeDiffProposal || diffLoading || diffError) && (
              <CodexDiffReview
                proposal={activeDiffProposal}
                loading={diffLoading}
                error={diffError}
                onDismiss={onDismissDiff}
                onApplied={(res) => {
                  onDiffApplied?.(res);
                }}
                onRolledBack={(res) => {
                  onDiffRolledBack?.(res);
                }}
              />
            )}

            {activeCommandApproval && (
              <CodexCommandApproval
                record={activeCommandApproval}
                workspaceLabel={activeWorkspaceName}
                onUpdated={onCommandApprovalUpdated}
                onDismiss={onDismissCommandApproval}
              />
            )}

            {/* Proposal Summary Card (without Editor panel) */}
            {activeProposals.length > 0 && (
              <div className="rounded-xl border border-[#262b36] bg-[#14171c] p-4 space-y-3">
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-2 text-xs font-medium text-white">
                    <FileText size={14} className="text-[#9ca3af]" />
                    <span>Proposed Changes ({activeProposals.length})</span>
                  </div>
                  <div className="flex items-center gap-2">
                    {onRejectProposals && (
                      <button
                        type="button"
                        onClick={onRejectProposals}
                        disabled={proposalBusy}
                        className="flex items-center gap-1 rounded-md border border-[#262b36] px-2.5 py-1 text-xs text-[#9ca3af] hover:bg-[#1f242d] hover:text-white"
                      >
                        <X size={12} />
                        <span>Reject</span>
                      </button>
                    )}
                    {onApproveProposals && (
                      <button
                        type="button"
                        onClick={handleApprove}
                        disabled={proposalBusy}
                        className="flex items-center gap-1 rounded-md bg-[#262b36] px-2.5 py-1 text-xs font-medium text-white hover:bg-[#323846] disabled:opacity-50"
                      >
                        <Check size={12} />
                        <span>{proposalBusy ? "Applying..." : "Approve"}</span>
                      </button>
                    )}
                  </div>
                </div>
                <ul className="space-y-1 text-xs text-[#9ca3af]">
                  {activeProposals.map((p, idx) => (
                    <li key={`${p.path}-${idx}`} className="truncate font-mono">
                      • {p.path}
                    </li>
                  ))}
                </ul>
              </div>
            )}

            <div ref={messagesEndRef} />
          </div>
        </div>

        {/* Bottom Prompt Composer */}
        <div className="border-t border-[#1f242d] bg-[#0f1115] px-4 py-3 shrink-0">
          <div className="relative mx-auto w-full max-w-3xl">
            {promptMenu && (filteredSlash.length > 0 || filteredMentions.length > 0) && (
              <div
                role="listbox"
                aria-label={promptMenu.type === "slash" ? "Slash commands" : "Mentions"}
                onClick={(e) => e.stopPropagation()}
                className="absolute bottom-full left-0 right-0 z-30 mb-2 max-h-56 overflow-y-auto rounded-xl border border-[#262b36] bg-[#14171c] p-1 shadow-lg"
              >
                {promptMenu.type === "slash"
                  ? filteredSlash.map((cmd, idx) => (
                      <button
                        key={cmd.id}
                        type="button"
                        role="option"
                        aria-selected={idx === menuIndex}
                        onClick={() => executeSlashCommand(cmd.id)}
                        className={`flex w-full items-center justify-between gap-3 rounded-lg px-2.5 py-1.5 text-left text-xs transition-colors ${
                          idx === menuIndex
                            ? "bg-[#1d212a] text-white"
                            : "text-[#d1d5db] hover:bg-[#1a1e25]"
                        }`}
                      >
                        <span className="font-mono font-medium text-white">{cmd.label}</span>
                        <span className="truncate text-[11px] text-[#9ca3af]">
                          {cmd.description}
                        </span>
                      </button>
                    ))
                  : filteredMentions.map((item, idx) => (
                      <button
                        key={item.id}
                        type="button"
                        role="option"
                        aria-selected={idx === menuIndex}
                        onClick={() => insertMention(item.label)}
                        className={`flex w-full items-center justify-between gap-3 rounded-lg px-2.5 py-1.5 text-left text-xs transition-colors ${
                          idx === menuIndex
                            ? "bg-[#1d212a] text-white"
                            : "text-[#d1d5db] hover:bg-[#1a1e25]"
                        }`}
                      >
                        <span className="flex items-center gap-2">
                          <span className="font-mono font-medium text-white">{item.label}</span>
                          <span className="rounded border border-[#262b36] bg-[#111317] px-1.5 py-0.5 text-[10px] text-[#9ca3af]">
                            {item.kind}
                          </span>
                        </span>
                        <span className="truncate text-[11px] text-[#9ca3af]">
                          {item.description}
                        </span>
                      </button>
                    ))}
              </div>
            )}
            <div className="flex flex-col gap-2 rounded-xl border border-[#262b36] bg-[#14171c] p-2.5 focus-within:border-[#3b4252]">
              {editingCodexMsgId && (
                <div className="flex items-center justify-between rounded-md border border-[#262b36] bg-[#1a1e25] px-2.5 py-1 text-[11px] text-[#d1d5db]">
                  <span>Editing prompt</span>
                  <button
                    type="button"
                    onClick={() => {
                      setEditingCodexMsgId(null);
                      setInput("");
                    }}
                    className="text-[#9ca3af] hover:text-white"
                  >
                    Cancel edit
                  </button>
                </div>
              )}
              {attachments.length > 0 && (
                <div className="flex flex-wrap gap-1.5 px-1">
                  {attachments.map((att, idx) => {
                    const hasSameName =
                      attachments.filter((other) => other.name === att.name).length > 1;
                    return (
                      <span
                        key={att.id}
                        className="inline-flex items-center gap-1.5 rounded-md border border-[#262b36] bg-[#1a1e25] px-2 py-0.5 text-[11px] text-[#e5e7eb]"
                        title={`${att.name} (${att.size} bytes)`}
                      >
                        <Paperclip size={11} className="text-[#9ca3af] shrink-0" />
                        <span className="max-w-[140px] truncate">{att.name}</span>
                        <span className="rounded bg-[#111317] px-1 py-0.2 text-[9px] font-medium text-[#9ca3af]">
                          {att.ext}
                        </span>
                        {hasSameName && (
                          <span className="text-[9px] text-[#9ca3af]">
                            #{idx + 1} · {Math.max(1, Math.round(att.size / 1024))}KB
                          </span>
                        )}
                        {att.truncated && (
                          <span className="rounded bg-[#262b36] px-1 py-0.2 text-[9px] font-medium text-[#d1d5db]">
                            Truncated
                          </span>
                        )}
                        <button
                          type="button"
                          onClick={() =>
                            setAttachments((prev) => prev.filter((a) => a.id !== att.id))
                          }
                          aria-label={`Remove ${att.name}`}
                          className="text-[#6b7280] hover:text-white"
                          title={`Remove ${att.name}`}
                        >
                          <X size={11} />
                        </button>
                      </span>
                    );
                  })}
                </div>
              )}

              {attachError && (
                <p className="px-1.5 text-[11px] text-red-400">{attachError}</p>
              )}

              <textarea
                ref={composerRef}
                rows={1}
                value={input}
                onChange={(e) => {
                  const val = e.target.value;
                  setInput(val);
                  const caret = e.target.selectionStart ?? val.length;
                  const nextMenu = detectPromptTrigger(val, caret);
                  setPromptMenu(nextMenu);
                  setMenuIndex(0);
                }}
                onKeyDown={(e) => {
                  const items =
                    promptMenu?.type === "slash"
                      ? filteredSlash
                      : promptMenu?.type === "mention"
                        ? filteredMentions
                        : [];
                  if (promptMenu && items.length > 0) {
                    if (e.key === "ArrowDown") {
                      e.preventDefault();
                      setMenuIndex((i) => (i + 1) % items.length);
                      return;
                    }
                    if (e.key === "ArrowUp") {
                      e.preventDefault();
                      setMenuIndex((i) => (i - 1 + items.length) % items.length);
                      return;
                    }
                    if (e.key === "Enter" && !e.shiftKey) {
                      e.preventDefault();
                      const chosen = items[menuIndex];
                      if (chosen) {
                        if (promptMenu.type === "slash") executeSlashCommand(chosen.id);
                        else insertMention(chosen.label);
                      }
                      return;
                    }
                    if (e.key === "Escape") {
                      e.preventDefault();
                      e.stopPropagation();
                      setPromptMenu(null);
                      return;
                    }
                  }
                  if ((e.key === "Enter" && !e.shiftKey) || (e.key === "Enter" && (e.ctrlKey || e.metaKey))) {
                    e.preventDefault();
                    void handleSubmit();
                  }
                }}
                placeholder={
                  projectName
                    ? `Ask Codex about ${projectName}...`
                    : "Ask Codex anything about your code..."
                }
                className="max-h-40 w-full resize-none bg-transparent px-1.5 py-1 text-sm text-white placeholder-[#6b7280] focus:outline-none select-text"
              />
              <div className="flex items-center justify-between px-1">
                <div className="flex items-center gap-2 min-w-0">
                  <input
                    ref={attachInputRef}
                    type="file"
                    multiple
                    accept=".txt,.md,.py,.ts,.tsx,.js,.jsx,.json,.yaml,.yml,.css,.html,.sql,.csv"
                    className="hidden"
                    onChange={(e) => {
                      const files = Array.from(e.target.files ?? []);
                      e.target.value = "";
                      void handleAttachFiles(files);
                    }}
                  />
                  <button
                    type="button"
                    onClick={() => attachInputRef.current?.click()}
                    disabled={isBusy}
                    className="flex h-7 w-7 items-center justify-center rounded-md border border-[#262b36] bg-[#1a1e25] text-[#9ca3af] hover:bg-[#222732] hover:text-white disabled:opacity-40 shrink-0"
                    title="Attach file"
                  >
                    <Paperclip size={13} />
                  </button>
                  <span className="inline-flex items-center gap-1.5 rounded-md border border-[#262b36] bg-[#1a1e25] px-2 py-0.5 text-[11px] font-medium text-[#9ca3af]">
                    Model: Qwen3-0.6B
                  </span>
                  {(activeWorkspaceName || projectName) && (
                    <span className="inline-flex items-center gap-1 rounded-md border border-[#262b36] bg-[#161920] px-2 py-0.5 text-[11px] text-[#9ca3af] truncate max-w-[180px]">
                      <Folder size={11} className="shrink-0" />
                      <span className="truncate">{activeWorkspaceName || projectName}</span>
                    </span>
                  )}
                </div>
                {isBusy ? (
                  <button
                    type="button"
                    onClick={onStopGeneration}
                    className="flex h-8 w-8 items-center justify-center rounded-lg border border-[#3b4252] bg-[#262b36] text-white hover:bg-[#323846] shrink-0"
                    title="Stop generating"
                  >
                    <Square size={12} className="fill-current" />
                  </button>
                ) : (
                  <button
                    type="button"
                    onClick={() => void handleSubmit()}
                    disabled={!input.trim() && attachments.length === 0}
                    className="flex h-8 w-8 items-center justify-center rounded-lg bg-[#262b36] text-white hover:bg-[#323846] disabled:opacity-40 shrink-0"
                    title="Send message"
                  >
                    <Send size={14} />
                  </button>
                )}
              </div>
            </div>
          </div>
        </div>
      </main>

      {/* Right Side Nav Bar */}
      <aside
        className={`${
          rightSidebarOpen ? "w-72 border-l border-[#1e222a]" : "w-0"
        } hidden lg:flex flex-col bg-[#111317] transition-all duration-200 overflow-hidden shrink-0`}
      >
        <div className="flex h-12 items-center justify-between px-3 pt-1">
          <div className="flex items-center gap-1 min-w-0 overflow-x-auto">
            {rightTabs.map((tab) => (
              <div
                key={tab.id}
                onClick={() => setActiveRightTabId(tab.id)}
                className={`flex items-center gap-1.5 rounded-md border px-2 py-1 text-xs font-medium cursor-pointer shrink-0 ${
                  tab.id === activeRightTab.id
                    ? "border-[#2a303c] bg-[#181b22] text-white"
                    : "border-transparent text-[#9ca3af] hover:bg-[#161920] hover:text-white"
                }`}
              >
                <Globe size={12} className="text-[#9ca3af] shrink-0" />
                <span className="max-w-[80px] truncate">{tab.title}</span>
                <button
                  type="button"
                  onClick={(e) => {
                    e.stopPropagation();
                    handleCloseRightTab(tab.id);
                  }}
                  className="text-[#6b7280] hover:text-white"
                  title="Close tab"
                >
                  <X size={11} />
                </button>
              </div>
            ))}
            <button
              type="button"
              onClick={handleAddRightTab}
              className="rounded-md p-1 text-[#6b7280] hover:bg-[#1c2028] hover:text-white shrink-0"
              title="New tab"
            >
              <Plus size={14} />
            </button>
          </div>
          <button
            type="button"
            onClick={() => setRightSidebarOpen(false)}
            className="rounded-md p-1.5 text-[#9ca3af] hover:bg-[#1c2028] hover:text-white shrink-0"
            title="Collapse right sidebar"
          >
            <PanelRight size={15} />
          </button>
        </div>

        <div className="px-3 py-2">
          <div className="flex items-center gap-2 rounded-lg border border-[#222730] bg-[#161920] px-2.5 py-1.5">
            <Search size={13} className="text-[#6b7280] shrink-0" />
            <input
              type="text"
              value={urlInput}
              onChange={(e) => {
                setUrlInput(e.target.value);
                if (urlError) setUrlError(null);
              }}
              onKeyDown={(e) => {
                if (e.key === "Enter") {
                  e.preventDefault();
                  handleUrlSubmit();
                }
              }}
              placeholder="Search or enter URL"
              className="w-full bg-transparent text-xs text-[#e5e7eb] placeholder-[#6b7280] focus:outline-none select-text"
            />
          </div>
          {urlError && <p className="mt-1 px-1 text-[11px] text-red-400">{urlError}</p>}
        </div>

        <div className="px-3 pt-2 pb-3 space-y-4 overflow-y-auto flex-1">
          {activeRightTab.view === "tools" && (
            <div>
              <div className="mb-1.5 px-1 text-[11px] font-medium text-[#6b7280]">Tools</div>
              <div className="rounded-xl border border-[#1e222a] bg-[#14171c] p-1 space-y-0.5">
                <button
                  type="button"
                  onClick={() => setActiveTabView("terminal", "Terminal")}
                  className="flex w-full items-center justify-between rounded-lg px-2.5 py-2 text-xs text-[#e5e7eb] hover:bg-[#1c2028] transition-colors"
                >
                  <span className="flex items-center gap-2.5">
                    <Terminal size={14} className="text-[#9ca3af]" />
                    <span>Terminal</span>
                  </span>
                </button>
                <button
                  type="button"
                  onClick={() => setActiveTabView("browser", "Browser")}
                  className="flex w-full items-center justify-between rounded-lg px-2.5 py-2 text-xs text-[#e5e7eb] hover:bg-[#1c2028] transition-colors"
                >
                  <span className="flex items-center gap-2.5">
                    <Globe size={14} className="text-[#9ca3af]" />
                    <span>Browser</span>
                  </span>
                </button>
                <button
                  type="button"
                  onClick={() => setActiveTabView("notes", "Notes")}
                  className="flex w-full items-center justify-between rounded-lg px-2.5 py-2 text-xs text-[#e5e7eb] hover:bg-[#1c2028] transition-colors"
                >
                  <span className="flex items-center gap-2.5">
                    <NotebookPen size={14} className="text-[#9ca3af]" />
                    <span>Notes</span>
                  </span>
                </button>
              </div>
            </div>
          )}

          {activeRightTab.view === "terminal" && (
            <div className="space-y-2.5">
              <div className="flex items-center justify-between px-1">
                <span className="text-xs font-medium text-white">Terminal</span>
                <button
                  type="button"
                  onClick={() => setActiveTabView("tools", "New tab")}
                  className="text-[11px] text-[#9ca3af] hover:text-white"
                >
                  Back
                </button>
              </div>
              <div className="flex gap-1.5">
                <input
                  type="text"
                  value={termCmd}
                  onChange={(e) => setTermCmd(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") {
                      e.preventDefault();
                      void handleRunTerminal();
                    }
                  }}
                  placeholder="Enter command..."
                  className="flex-1 rounded-lg border border-[#262b36] bg-[#161920] px-2.5 py-1.5 text-xs text-white placeholder-[#6b7280] focus:outline-none select-text"
                />
                <button
                  type="button"
                  onClick={() => void handleRunTerminal()}
                  disabled={termBusy || !termCmd.trim()}
                  className="rounded-lg bg-[#262b36] px-2.5 py-1.5 text-xs font-medium text-white hover:bg-[#323846] disabled:opacity-40"
                >
                  {termBusy ? "..." : "Run"}
                </button>
              </div>
              {termOutput !== null && (
                <pre className="max-h-64 overflow-auto rounded-lg border border-[#1e222a] bg-[#0b0d10] p-2.5 text-[11px] text-[#d1d5db] whitespace-pre-wrap break-words select-text">
                  {termOutput}
                </pre>
              )}
            </div>
          )}

          {activeRightTab.view === "browser" && (
            <div className="space-y-2.5">
              <div className="flex items-center justify-between px-1">
                <span className="text-xs font-medium text-white">Browser</span>
                <button
                  type="button"
                  onClick={() => setActiveTabView("tools", "New tab")}
                  className="text-[11px] text-[#9ca3af] hover:text-white"
                >
                  Back
                </button>
              </div>
              <p className="px-1 text-xs text-[#9ca3af]">
                Enter an <code className="text-[#e5e7eb]">http://</code> or{" "}
                <code className="text-[#e5e7eb]">https://</code> URL above and press Enter to open it safely in a new browser tab.
              </p>
              <button
                type="button"
                onClick={handleUrlSubmit}
                className="w-full rounded-lg border border-[#262b36] bg-[#1a1e25] px-3 py-1.5 text-xs font-medium text-white hover:bg-[#222732]"
              >
                Open URL in New Tab
              </button>
            </div>
          )}

          {activeRightTab.view === "notes" && (
            <div className="space-y-2.5">
              <div className="flex items-center justify-between px-1">
                <span className="text-xs font-medium text-white">Notes</span>
                <div className="flex items-center gap-2">
                  {confirmClearNotes ? (
                    <>
                      <button
                        type="button"
                        onClick={() => {
                          setNotesText("");
                          setConfirmClearNotes(false);
                        }}
                        className="text-[11px] text-red-400 hover:text-red-300"
                      >
                        Confirm
                      </button>
                      <button
                        type="button"
                        onClick={() => setConfirmClearNotes(false)}
                        className="text-[11px] text-[#9ca3af] hover:text-white"
                      >
                        Cancel
                      </button>
                    </>
                  ) : (
                    <button
                      type="button"
                      onClick={() => setConfirmClearNotes(true)}
                      className="text-[11px] text-[#9ca3af] hover:text-white"
                    >
                      Clear
                    </button>
                  )}
                  <button
                    type="button"
                    onClick={() => setActiveTabView("tools", "New tab")}
                    className="text-[11px] text-[#9ca3af] hover:text-white"
                  >
                    Back
                  </button>
                </div>
              </div>
              <textarea
                rows={10}
                value={notesText}
                onChange={(e) => setNotesText(e.target.value)}
                placeholder="Write local notes..."
                className="w-full resize-y rounded-lg border border-[#222730] bg-[#14171c] p-2.5 text-xs text-[#e5e7eb] placeholder-[#6b7280] focus:border-[#3b4252] focus:outline-none select-text"
              />
            </div>
          )}
        </div>
      </aside>
    </div>
  );
}
