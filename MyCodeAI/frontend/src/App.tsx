import { lazy, Suspense, useEffect, useRef, useState } from "react";
import { useChatTurn } from "./hooks/useChatTurn";
import { useAuthFlow } from "./hooks/useAuthFlow";
import { parseCodexDiffBlocks } from "./lib/codexDiffParser";
import { AssistantActionBar } from "./components/Chat/MessageActions";
import {
  Archive,
  ArrowDown,
  ArrowUpRight,
  Check,
  ChevronDown,
  ChevronRight,
  Clock,
  Copy,
  FileText,
  Folder,
  GraduationCap,
  Lightbulb,
  Lock,
  MoreHorizontal,
  Pencil,
  Pin,
  RefreshCw,
  Settings,
  Share,
  Trash2,
  X,
} from "lucide-react";
import { ASSETS } from "./assets";
import {
  DiffProposalRecord,
  proposeCodexDiff,
} from "./services/api";
import {
  CommandApprovalRecord,
  requestCommandApproval,
} from "./services/terminal";
import { RagMode, WebSearchSource } from "./types/chat";
import {
  deleteRagDocument,
  indexRagProject,
  listRagDocuments,
  RagDocumentMetadata,
  uploadRagDocument,
} from "./services/rag";
import { Project } from "./types/project";
import { MarkdownRenderer } from "./components/Chat/MarkdownRenderer";
import { MessageActions } from "./components/ui/message-actions";
import { SourcesPanel } from "./components/ui/sources-panel";
import { generateFollowUpSuggestions } from "./utils/followUpSuggestions";
import { StreamingText } from "./components/ui/streaming-text";
import { ThinkingIndicator } from "./components/ui/thinking-indicator";
import type { CodexMessage } from "./components/CodexIDE/CodexWorkspace";
const CodexWorkspace = lazy(() =>
  import("./components/CodexIDE/CodexWorkspace").then((m) => ({ default: m.CodexWorkspace }))
);
import { logout as logoutAccount } from "./services/auth";
import ProfileDropdown, {
  Avatar,
  AvatarImage,
  AvatarFallback,
} from "./components/ui/shadcn-studio-dashboard-dropdown-02";
import {
  ConversationRecord,
  createConversation,
  deleteConversation as deleteBackendConversation,
  listConversationMessages,
  deleteConversation,
  listConversations,
  updateConversation,
  saveConversationMessage,
  updateConversation as updateBackendConversation,
  updateMessageFeedback,
  editConversationMessage,
  regenerateAssistantMessage,
  selectMessageBranch,
} from "./services/conversations";
import {
  downloadConversation,
  sanitizeConversationFilename,
  serializeConversationToJson,
  serializeConversationToMarkdown,
} from "./utils/conversationExport";
import {
  applyCodexEdit,
  discoverCodexTests,
  FileChangeProposal,
  runCodexTests,
  sendChatMessage,
  TestDiscoveryResult,
  TestRunResult,
} from "./services/api";
import { createProject, listProjects } from "./services/projects";
import {
  LiquidMultimodalInput,
  LiquidInputErrorBoundary,
} from "./components/wensity/liquid-multimodal-input";
import type { DocumentArtifact } from "./components/DocumentPreview/DocumentPreview";
const DocumentPreview = lazy(() =>
  import("./components/DocumentPreview/DocumentPreview").then((m) => ({ default: m.DocumentPreview }))
);
const BusinessSetupPage = lazy(() =>
  import("./components/BusinessSetup/BusinessSetupPage").then((m) => ({ default: m.BusinessSetupPage }))
);
import { GridReveal } from "./components/ImageGen/GridReveal";
const ImageViewerModal = lazy(() =>
  import("./components/ImageGen/ImageViewerModal").then((m) => ({ default: m.ImageViewerModal }))
);
const OtpVerifyPage = lazy(() =>
  import("./components/OtpVerify/OtpVerifyPage").then((m) => ({ default: m.OtpVerifyPage }))
);
const ProjectDetailsPage = lazy(() =>
  import("./components/ProjectDetails/ProjectDetailsPage").then((m) => ({ default: m.ProjectDetailsPage }))
);
const SearchModal = lazy(() =>
  import("./components/SearchModal/SearchModal").then((m) => ({ default: m.SearchModal }))
);
const SettingsPage = lazy(() =>
  import("./components/Settings/SettingsPage").then((m) => ({ default: m.SettingsPage }))
);
const SignInPage = lazy(() =>
  import("./components/SignIn/SignInPage").then((m) => ({ default: m.SignInPage }))
);
const SignUpPage = lazy(() =>
  import("./components/SignUp/SignUpPage").then((m) => ({ default: m.SignUpPage }))
);
const ToolsPage = lazy(() =>
  import("./components/Tools/ToolsPage").then((m) => ({ default: m.ToolsPage }))
);
const VerifyEmailPage = lazy(() =>
  import("./components/VerifyEmail/VerifyEmailPage").then((m) => ({ default: m.VerifyEmailPage }))
);

interface Message {
  id: string;
  role: "user" | "assistant";
  content: string;
  model?: string;
  agent?: string;
  webSearch?: boolean;
  sources?: WebSearchSource[];
  webSearchError?: string | null;
  ragUsed?: boolean;
  rating?: "up" | "down" | null;
  createdAt?: string;
  ragError?: string | null;
  imageSrc?: string;
  document?: DocumentArtifact;
  reasoningSteps?: string[];
  editProposals?: FileChangeProposal[];
  editStatus?: "pending" | "applying" | "applied" | "rejected" | "error";
  editError?: string;
}

function formatMessageTime(iso?: string): string | null {
  if (!iso) return null;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return null;
  return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", hour12: false });
}

const NAV_ITEMS = [
  { id: "home", label: "Home", icon: ASSETS.folderRoot },
  { id: "new-chat", label: "New chat", icon: ASSETS.penLine, isVectorInset: true },
  { id: "search", label: "Search", icon: ASSETS.search },
  { id: "tools", label: "Tools", icon: ASSETS.toolCase },
  { id: "projects", label: "Projects", icon: ASSETS.folderOpen },
] as const;

const INITIAL_PROJECTS = ["AI Chatbot UI Kit", "E-Commerce Redesign"];

const RECENT_ITEMS = [
  "Review Q3 SaaS vendor contract",
  "Legal Review Automation",
  "Contract Abstraction Model",
  "Compliance Check System",
  "Due Diligence Platform",
  "Regulatory Updates Tracker",
  "Policy Generator Tool",
  "Risk Assessment Protocol",
  "Intellectual Property Audit",
  "Data Privacy Compliance",
  "Corporate Governance Module",
  "Litigation Prediction Engine",
  "E-Discovery Solution",
  "Arbitration Support System",
];

const MODELS = ["Claude Sonnet 4", "Claude Opus 4", "Claude Haiku 3.5"];
const AGENTS = ["Main Agent", "Research Agent", "Legal Analyst", "Code Assistant"];

export default function App() {
  const [sidebarOpen, setSidebarOpen] = useState(true);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [activeNav, setActiveNav] = useState<string>("new-chat");
  const [projects, setProjects] = useState<string[]>(() => {
    try {
      const saved = localStorage.getItem("myai-projects");
      if (saved !== null) {
        const parsed = JSON.parse(saved);
        if (Array.isArray(parsed)) return parsed;
      }
    } catch {
      // ignore storage errors
    }
    return INITIAL_PROJECTS;
  });

  useEffect(() => {
    try {
      localStorage.setItem("myai-projects", JSON.stringify(projects));
    } catch {
      // ignore storage errors
    }
  }, [projects]);
  const [selectedRecent, setSelectedRecent] = useState<string | null>(null);
  const [chatTitle, setChatTitle] = useState("Title");
  const [showScrollDown, setShowScrollDown] = useState(false);
  const chatScrollRef = useRef<HTMLDivElement | null>(null);
  const abortControllerRef = useRef<AbortController | null>(null);
  const activeRequestIdRef = useRef(0);

  function handleStopGeneration() {
    activeRequestIdRef.current += 1;
    abortControllerRef.current?.abort();
    abortControllerRef.current = null;
    setChatStatus("idle");
  }
  const [inputValue, setInputValue] = useState("");
  const [isEditingPrompt, setIsEditingPrompt] = useState(false);
  const [editingMessageId, setEditingMessageId] = useState<string | null>(null);
  const [composerClearSignal, setComposerClearSignal] = useState(0);
  const [selectedModel] = useState(MODELS[0]);
  const [selectedAgent] = useState(AGENTS[0]);
  const [modelMenuOpen, setModelMenuOpen] = useState(false);
  const [agentMenuOpen, setAgentMenuOpen] = useState(false);
  const [messages, setMessages] = useState<Message[]>([]);
  const {
    authState,
    setAuthState,
    isAuthenticated,
    setupTokenRequired,
    authView,
    setAuthView,
    pendingEmail,
    setPendingEmail,
    authUserName,
    setAuthUserName,
  } = useAuthFlow();
  const [chatConversations, setChatConversations] = useState<ConversationRecord[]>([]);
  const [activeChatId, setActiveChatId] = useState<string | null>(() => {
    try {
      return localStorage.getItem("mycodeai_active_chat_id");
    } catch {
      return null;
    }
  });
  const [codexMessages, setCodexMessages] = useState<CodexMessage[]>([]);
  const [activeCodexId, setActiveCodexId] = useState<string | null>(() => {
    try {
      return localStorage.getItem("mycodeai_active_codex_id");
    } catch {
      return null;
    }
  });
  const [activeDiffProposal, setActiveDiffProposal] = useState<DiffProposalRecord | null>(null);
  const [diffLoading, setDiffLoading] = useState(false);
  const [diffError, setDiffError] = useState<string | null>(null);
  const [activeCommandApproval, setActiveCommandApproval] = useState<CommandApprovalRecord | null>(null);

  useEffect(() => {
    setActiveDiffProposal(null);
    setDiffError(null);
    setActiveCommandApproval(null);
  }, [activeCodexId]);

  const processCodexReplyProposals = async (replyText: string, wsToken?: string) => {
    if (!wsToken) return;
    for (const diffProp of parseCodexDiffBlocks(replyText)) {
      setDiffLoading(true);
      setDiffError(null);
      try {
        const prop = await proposeCodexDiff(wsToken, diffProp.changes);
        setActiveDiffProposal(prop);
      } catch (err) {
        setDiffError(err instanceof Error ? err.message : "Failed to load diff proposal");
      } finally {
        setDiffLoading(false);
      }
    }
    const cmdFenceRe = /```(?:codex-command|json)\s*\n([\s\S]*?)```/g;
    let match: RegExpExecArray | null;
    while ((match = cmdFenceRe.exec(replyText)) !== null) {
      let parsed: unknown;
      try {
        parsed = JSON.parse(match[1].trim());
      } catch {
        continue;
      }
      if (!parsed || typeof parsed !== "object") continue;
      const obj = parsed as Record<string, unknown>;
      if (
        obj.type === "codex_command_proposal" &&
        typeof obj.command === "string" &&
        obj.command.trim().length > 0
      ) {
        try {
          const rec = await requestCommandApproval(wsToken, obj.command.trim());
          setActiveCommandApproval(rec);
        } catch {
          // Ignore invalid/blocked command proposals
        }
      }
    }
  };

  useEffect(() => {
    try {
      if (activeCodexId) {
        localStorage.setItem("mycodeai_active_codex_id", activeCodexId);
      } else {
        localStorage.removeItem("mycodeai_active_codex_id");
      }
    } catch {
      // ignore storage errors
    }
  }, [activeCodexId]);

  useEffect(() => {
    if (!isAuthenticated || !activeCodexId) return;
    let cancelled = false;
    void listConversationMessages(activeCodexId)
      .then((rows) => {
        if (cancelled) return;
        setCodexMessages(
          rows.map((r) => ({
            id: r.message_id,
            role: r.role,
            content: r.content,
            model: r.model ?? undefined,
            rating: r.rating ?? null,
            branch_index: r.branch_index ?? null,
            branch_count: r.branch_count ?? null,
            branches: r.branches ?? null,
            workspace_excerpts:
              r.branches?.find((b) => b.branch_index === r.branch_index)
                ?.workspace_excerpts ?? null,
            createdAt: r.created_at,
          }))
        );
      })
      .catch(() => {
        if (!cancelled) {
          setActiveCodexId(null);
          setCodexMessages([]);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [activeCodexId, isAuthenticated]);

  useEffect(() => {
    try {
      if (activeChatId) {
        localStorage.setItem("mycodeai_active_chat_id", activeChatId);
      } else {
        localStorage.removeItem("mycodeai_active_chat_id");
      }
    } catch {
      // Ignore storage errors
    }
  }, [activeChatId]);
  const [showSettings, setShowSettings] = useState(false);
  const [showTimestamps, setShowTimestamps] = useState(() => {
    const raw = localStorage.getItem("myai-show-timestamps");
    return raw === "false" ? false : true;
  });
  const [reduceMotion, setReduceMotion] = useState(() => {
    const raw = localStorage.getItem("myai-reduce-motion");
    return raw === "true";
  });
  const [compactSidebar, setCompactSidebar] = useState(() => {
    const raw = localStorage.getItem("myai-compact-sidebar");
    return raw === "true";
  });
  const [showSidebarLabels, setShowSidebarLabels] = useState(() => {
    const raw = localStorage.getItem("myai-show-sidebar-labels");
    return raw === "false" ? false : true;
  });
  const [showCitations, setShowCitations] = useState(() => {
    try {
      return localStorage.getItem("myai-show-citations") === "true";
    } catch {
      return false;
    }
  });
  const [followUps, setFollowUps] = useState(() => {
    try {
      return localStorage.getItem("myai-follow-ups") !== "false";
    } catch {
      return true;
    }
  });

  useEffect(() => {
    document.documentElement.setAttribute("data-reduce-motion", String(reduceMotion));
  }, [reduceMotion]);
  const [searchOpen, setSearchOpen] = useState(false);
  const [projectMenuIdx, setProjectMenuIdx] = useState<number | null>(null);
  const [editingProjectIdx, setEditingProjectIdx] = useState<number | null>(null);
  const [editingProjectName, setEditingProjectName] = useState("");
  const [createProjectOpen, setCreateProjectOpen] = useState(false);
  const [newProjectTitle, setNewProjectTitle] = useState("");
  const [selectedProjectName, setSelectedProjectName] = useState<string | null>(null);
  const [selectedProjectId, setSelectedProjectId] = useState<string | null>(null);
  const [projectIdByName, setProjectIdByName] = useState<Record<string, string>>({});



  useEffect(() => {
    if (!isAuthenticated) return;
    listProjects()
      .then((items) => {
        const map: Record<string, string> = {};
        for (const p of items) {
          map[p.name] = p.project_id;
        }
        setProjectIdByName(map);
        setRagProjects(items);
        setRagProjectId((prev) =>
          prev && items.some((p) => p.project_id === prev) ? prev : null
        );
      })
      .catch(() => {
        setRagProjects([]);
      });

    listRagDocuments()
      .then((docs) => {
        setRagDocuments(docs);
        setRagDocumentId((prev) =>
          prev && docs.some((d) => d.document_id === prev) ? prev : null
        );
      })
      .catch(() => {
        setRagDocuments([]);
      });
  }, [isAuthenticated, authState]);

  const [ragMode, setRagMode] = useState<RagMode>("off");
  const [ragDocumentId, setRagDocumentId] = useState<string | null>(null);
  const [ragProjectId, setRagProjectId] = useState<string | null>(null);
  const [ragDocuments, setRagDocuments] = useState<RagDocumentMetadata[]>([]);
  const [ragProjects, setRagProjects] = useState<Project[]>([]);

  const handleUploadRagDocument = async (file: File) => {
    const uploaded = await uploadRagDocument(file);
    try {
      const docs = await listRagDocuments();
      setRagDocuments(docs);
    } catch {
      // Preserve chat experience if list refresh fails
    }
    setRagDocumentId(uploaded.document_id);
  };

  const handleIndexRagProject = async (projectId: string) => {
    if (!ragProjects.some((proj) => proj.project_id === projectId)) {
      throw new Error("Project not found.");
    }
    await indexRagProject(projectId);
  };

  const handleDeleteRagDocument = async (documentId: string) => {
    await deleteRagDocument(documentId);
    setRagDocumentId((prev) => (prev === documentId ? null : prev));
    try {
      const docs = await listRagDocuments();
      setRagDocuments(docs);
    } catch {
      setRagDocuments((prev) => prev.filter((d) => d.document_id !== documentId));
    }
  };

  const [promoDismissed, setPromoDismissed] = useState(false);

  const [appMode, setAppMode] = useState<"chat" | "codex">(() => {
    try {
      const saved = localStorage.getItem("mycodeai_app_mode");
      return saved === "codex" ? "codex" : "chat";
    } catch {
      return "chat";
    }
  });

  useEffect(() => {
    try {
      localStorage.setItem("mycodeai_app_mode", appMode);
    } catch {
      // ignore storage errors
    }
  }, [appMode]);
  const [shortcutsHelpOpen, setShortcutsHelpOpen] = useState(false);
  const [brandMenuOpen, setBrandMenuOpen] = useState(false);
  const [recentItems, setRecentItems] = useState<string[]>(RECENT_ITEMS);
  const [viewerImage, setViewerImage] = useState<string | null>(null);
  const [activeDocument, setActiveDocument] = useState<DocumentArtifact | null>(null);
  const [isDocExpanded, setIsDocExpanded] = useState(false);
  const [chatStatus, setChatStatus] = useState<
    "idle" | "sending" | "receiving" | "completed" | "error"
  >("idle");

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.defaultPrevented || e.isComposing) return;
      const target = e.target as HTMLElement | null;
      const isTyping =
        target instanceof HTMLInputElement ||
        target instanceof HTMLTextAreaElement ||
        target instanceof HTMLSelectElement ||
        Boolean(target?.isContentEditable || target?.closest?.("[contenteditable='true']")) ||
        Boolean(target?.closest?.(".monaco-editor, .xterm"));
      const mod = e.ctrlKey || e.metaKey;

      if (e.key === "Escape") {
        if (shortcutsHelpOpen) {
          e.preventDefault();
          setShortcutsHelpOpen(false);
          return;
        }
        if (searchOpen) {
          e.preventDefault();
          setSearchOpen(false);
          return;
        }
        if (chatStatus === "sending" || chatStatus === "receiving") {
          e.preventDefault();
          handleStopGeneration();
        }
        return;
      }

      if (mod && e.altKey && e.key === "/") {
        e.preventDefault();
        setShortcutsHelpOpen((v) => !v);
        return;
      }

      if (isTyping) return;

      if (mod && !e.altKey && !e.shiftKey && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setSearchOpen(true);
        return;
      }

      if (mod && e.altKey && e.key.toLowerCase() === "k") {
        e.preventDefault();
        if (appMode === "codex") {
          document.querySelector<HTMLInputElement>('[data-search-input="codex"]')?.focus();
        } else {
          setSearchOpen(true);
        }
        return;
      }

      if (mod && e.altKey && e.key.toLowerCase() === "n") {
        e.preventDefault();
        if (appMode === "codex") {
          setActiveCodexId(null);
          setCodexMessages([]);
          setChatError(null);
          setChatStatus("idle");
        } else {
          handleNewChat();
        }
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [appMode, chatStatus, searchOpen, shortcutsHelpOpen]);
  const [chatError, setChatError] = useState<string | null>(null);

  const { runChatTurn } = useChatTurn<Message>({
    activeRequestIdRef,
    abortControllerRef,
    ragMode,
    ragDocumentId,
    ragProjectId,
    setChatError,
    setChatStatus,
    setMessages,
  });
  const [testDiscovery, setTestDiscovery] = useState<TestDiscoveryResult | null>(null);
  const [testRunResult, setTestRunResult] = useState<TestRunResult | null>(null);
  const [testRunning, setTestRunning] = useState(false);

  useEffect(() => {
    setTestRunResult(null);
    if (appMode !== "codex" || !selectedProjectId) {
      setTestDiscovery(null);
      return;
    }
    let active = true;
    discoverCodexTests(selectedProjectId)
      .then((res) => {
        if (active) setTestDiscovery(res);
      })
      .catch(() => {
        if (active) setTestDiscovery(null);
      });
    return () => {
      active = false;
    };
  }, [appMode, selectedProjectId]);
  const [pinnedChats, setPinnedChats] = useState<string[]>([]);
  const [recentMenuItem, setRecentMenuItem] = useState<string | null>(null);
  const [editingRecentItem, setEditingRecentItem] = useState<string | null>(null);
  const [editingRecentName, setEditingRecentName] = useState("");

  const textareaRef = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    const handleClickOutside = () => {
      setModelMenuOpen(false);
      setAgentMenuOpen(false);
    };
    if (modelMenuOpen || agentMenuOpen) {
      window.addEventListener("click", handleClickOutside);
      return () => window.removeEventListener("click", handleClickOutside);
    }
  }, [modelMenuOpen, agentMenuOpen]);

  useEffect(() => {
    if (authState === "loading") return;
    if (!isAuthenticated) {
      setChatConversations([]);
      setActiveChatId(null);
      setMessages([]);
      return;
    }
    let active = true;
    listConversations()
      .then(async (convs) => {
        if (!active) return;
        const nonArchived = convs.filter((c) => !c.archived);
        setChatConversations(nonArchived);
        const chatOnly = nonArchived.filter((c) => c.mode === "chat");
        let savedId: string | null = null;
        try {
          savedId = localStorage.getItem("mycodeai_active_chat_id");
        } catch {
          savedId = null;
        }
        const target = savedId
          ? chatOnly.find((c) => c.conversation_id === savedId) ?? null
          : null;
        if (target) {
          setActiveChatId(target.conversation_id);
          setSelectedRecent(target.conversation_id);
          setChatTitle(target.title);
          const msgs = await listConversationMessages(target.conversation_id);
          if (!active) return;
          setMessages(
            msgs.map((m) => ({
              id: m.message_id,
              role: m.role,
              content: m.content,
              model: m.model ?? undefined,
              sources: m.sources ?? undefined,
              ragUsed: m.rag_used ?? undefined,
              rating: m.rating ?? undefined,
              createdAt: m.created_at ?? undefined,
            }))
          );
        } else if (savedId) {
          setActiveChatId(null);
          setSelectedRecent(null);
          setMessages([]);
        }
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [isAuthenticated, authState]);

  const handleNewChat = () => {
    setActiveNav("new-chat");
    setSelectedRecent(null);
    setActiveChatId(null);
    setChatTitle("New Chat");
    setMessages([]);
    setChatError(null);
    setChatStatus("idle");
    setInputValue("");
    if (isEditingPrompt) {
      setComposerClearSignal((n) => n + 1);
      setIsEditingPrompt(false);
    }
    setEditingMessageId(null);
    setMobileMenuOpen(false);
    setTimeout(() => textareaRef.current?.focus(), 0);
    if (isAuthenticated) {
      void createConversation({ title: "New Chat", mode: "chat" })
        .then((created) => {
          setActiveChatId(created.conversation_id);
          setSelectedRecent(created.conversation_id);
          setChatConversations((prev) => [created, ...prev]);
        })
        .catch((err: unknown) => {
          setChatError(err instanceof Error ? err.message : "Failed to create conversation.");
        });
    }
  };

  const conversationLoadIdRef = useRef(0);

  const handleSelectConversation = (conv: ConversationRecord) => {
    const loadId = ++conversationLoadIdRef.current;
    if (conv.conversation_id !== activeChatId) {
      setMessages([]);
    }
    setActiveChatId(conv.conversation_id);
    setSelectedRecent(conv.conversation_id);
    setActiveNav("");
    setChatTitle(conv.title);
    setChatError(null);
    if (isEditingPrompt) {
      setComposerClearSignal((n) => n + 1);
      setIsEditingPrompt(false);
    }
    setEditingMessageId(null);
    setMobileMenuOpen(false);
    void listConversationMessages(conv.conversation_id)
      .then((msgs) => {
        if (conversationLoadIdRef.current !== loadId) return;
        setMessages(
          msgs.map((m) => ({
            id: m.message_id,
            role: m.role,
            content: m.content,
            model: m.model ?? undefined,
            sources: m.sources ?? undefined,
            ragUsed: m.rag_used ?? undefined,
            rating: m.rating ?? undefined,
            createdAt: m.created_at ?? undefined,
          }))
        );
      })
      .catch((err: unknown) => {
        if (conversationLoadIdRef.current !== loadId) return;
        setChatError(err instanceof Error ? err.message : "Failed to load conversation messages.");
      });
  };

  const handleSelectRecent = (title: string) => {
    setSelectedRecent(title);
    setActiveNav("");
    setChatTitle(title);
    setMessages([
      {
        id: `u-${Date.now()}`,
        role: "user",
        content: `Open workspace context for "${title}"`,
      },
      {
        id: `a-${Date.now() + 1}`,
        role: "assistant",
        content: `Loaded "${title}" using ${selectedModel} (${selectedAgent}). How would you like to proceed?`,
        model: selectedModel,
        agent: selectedAgent,
      },
    ]);
    setMobileMenuOpen(false);
  };

  const handleAddProject = () => {
    setCreateProjectOpen(true);
    setNewProjectTitle("");
  };

  const handleConfirmCreateProject = (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = newProjectTitle.trim();
    if (!trimmed) return;
    setProjects((prev) => [...prev, trimmed]);
    setNewProjectTitle("");
    setCreateProjectOpen(false);
  };

  const sidebarContent = (
    <div
      className="flex flex-col gap-[10px] items-start w-full h-full min-h-0"
      data-node-id="2001:32513"
      data-name="Container"
    >
      {/* Sidebar Header */}
      <div
        className="relative flex h-[52px] items-center justify-between shrink-0 w-full"
        data-node-id="2001:32514"
        data-name="Container"
      >
        <button
          type="button"
          onClick={() => setBrandMenuOpen((p) => !p)}
          className="flex gap-[6px] h-[36px] items-center rounded-[8px] px-1 shrink-0 cursor-pointer text-left hover:bg-black/5 transition-colors"
          data-node-id="2001:32515"
          data-name="logo"
        >
          <div
            className="size-[32px] relative shrink-0 rounded-full overflow-hidden"
            data-node-id="2001:32575"
            data-name="Widget/App Icon"
          >
            <img
              alt="Agentra"
              className="size-full object-cover rounded-full"
              src={ASSETS.widgetAppIcon}
            />
          </div>
          <span
            className="font-['Manrope:SemiBold'] font-semibold text-[#0d0d0d] dark:text-white text-[15px] tracking-tight leading-normal whitespace-nowrap"
            data-node-id="2001:32517"
          >
            {appMode === "codex" ? "Codex" : "Agentra"}
          </span>
          <ChevronDown size={15} className="text-[#8a8a8a]" />
        </button>

        {brandMenuOpen && (
          <div
            data-name="Profile/Dropdown"
            className="absolute left-0 top-[50px] z-40 w-[230px] rounded-[14px] border border-[var(--border-subtle)] bg-white dark:bg-[#18181b] p-1.5 shadow-lg"
          >
            <button
              type="button"
              onClick={() => {
                setAppMode("chat");
                setBrandMenuOpen(false);
              }}
              className="flex w-full items-center justify-between rounded-[10px] px-3 py-2 text-left hover:bg-[#f5f5f5] dark:hover:bg-[#262626] cursor-pointer"
            >
              <div>
                <div className="text-[13px] font-semibold text-[#0d0d0d] dark:text-white">ChatGPT</div>
                <div className="text-[11px] text-[#6b7280] dark:text-[#a3a3a3]">Create, learn, and explore</div>
              </div>
              {appMode === "chat" && <Check size={14} className="text-[#0d0d0d] dark:text-white" />}
            </button>
            <button
              type="button"
              onClick={() => {
                setAppMode("codex");
                setBrandMenuOpen(false);
              }}
              className="flex w-full items-center justify-between rounded-[10px] px-3 py-2 text-left hover:bg-[#f5f5f5] dark:hover:bg-[#262626] cursor-pointer"
            >
              <div>
                <div className="text-[13px] font-semibold text-[#0d0d0d] dark:text-white">Codex</div>
                <div className="text-[11px] text-[#6b7280] dark:text-[#a3a3a3]">Build, debug, and ship</div>
              </div>
              {appMode === "codex" && <Check size={14} className="text-[#0d0d0d] dark:text-white" />}
            </button>
          </div>
        )}

        <button
          type="button"
          aria-label="Close sidebar"
          onClick={() => {
            setSidebarOpen(false);
            setMobileMenuOpen(false);
          }}
          className="flex items-center justify-center rounded-[8px] shrink-0 size-[36px] hover:bg-black/5 transition-colors cursor-pointer"
          data-node-id="2001:32519"
          data-name="Button - Close sidebar"
        >
          <div className="relative shrink-0 size-[20px]" data-node-id="2001:32520">
            <img alt="" className="block size-full" src={ASSETS.closeSidebar} />
          </div>
        </button>
      </div>

      {/* Navigation Tabs */}
      <nav
        className="flex flex-col items-start shrink-0 w-full"
        data-node-id="2001:32523"
        data-name="Layout Block"
      >
        {NAV_ITEMS.map((item) => {
          const isActive = activeNav === item.id;
          return (
            <button
              key={item.id}
              type="button"
              onClick={() => {
                if (item.id === "home" || item.id === "new-chat") {
                  setShowSettings(false);
                  setSelectedProjectName(null);
                  handleNewChat();
                  if (item.id === "home") setActiveNav("home");
                } else if (item.id === "search") {
                  setSearchOpen(true);
                  setMobileMenuOpen(false);
                } else if (item.id === "projects") {
                  setActiveNav("projects");
                  setCreateProjectOpen(true);
                  setMobileMenuOpen(false);
                } else {
                  setShowSettings(false);
                  setActiveNav(item.id);
                  setSelectedRecent(null);
                }
              }}
              className={`flex gap-[8px] items-center p-[8px] rounded-[8px] shrink-0 w-full text-left transition-colors cursor-pointer ${
                isActive ? "bg-white" : "hover:bg-white/60"
              }`}
              data-name="Sidebar/Navigation Tab"
            >
              <div className="flex items-center justify-center relative shrink-0 size-[20px]">
                {"isVectorInset" in item && item.isVectorInset ? (
                  <div className="relative size-[20px]">
                    <div className="absolute inset-[8.33%_8.33%_8.34%_8.33%]">
                      <div className="absolute inset-[-3%]">
                        <img alt="" className="block max-w-none size-full" src={item.icon} />
                      </div>
                    </div>
                  </div>
                ) : (
                  <img alt="" className="block size-[20px]" src={item.icon} />
                )}
              </div>
              <span
                className={`font-['Manrope:Medium'] font-medium text-[14px] leading-normal whitespace-nowrap ${
                  isActive ? "text-[#0d0d0d]" : "text-[#525252]"
                }`}
              >
                {item.label}
              </span>
            </button>
          );
        })}
      </nav>

      <div className="flex-1 min-h-0 w-full overflow-y-auto auto-hide-scrollbar flex flex-col gap-[10px]">
      {/* Projects Section */}
      <div
        className="flex flex-col items-center shrink-0 w-full"
        data-node-id="2001:32530"
        data-name="Container"
      >
        <div className="flex items-center justify-between w-full mb-1">
          <span
            className="font-['Manrope:Medium'] font-medium text-[#adadad] text-[12px] leading-[17px]"
            data-node-id="2001:32534"
          >
            Projects
          </span>
          <button
            type="button"
            aria-label="Add project"
            onClick={handleAddProject}
            className="bg-[#f0f0f0] hover:bg-[#e5e5e5] text-[#525252] transition-colors flex items-center justify-center size-[26px] rounded-full shrink-0 cursor-pointer"
            data-node-id="2001:32693"
            data-name="Action/Button"
          >
            <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round">
              <path d="M12 5v14M5 12h14" />
            </svg>
          </button>
        </div>

        {projects.map((project, idx) => (
          <div
            key={`${project}-${idx}`}
            className="relative flex items-center justify-between gap-1 rounded-[10px] w-full"
          >
            {editingProjectIdx === idx ? (
              <input
                type="text"
                value={editingProjectName}
                autoFocus
                onChange={(e) => setEditingProjectName(e.target.value)}
                onBlur={() => {
                  const trimmed = editingProjectName.trim();
                  if (trimmed) {
                    setProjects((prev) => prev.map((p, i) => (i === idx ? trimmed : p)));
                  }
                  setEditingProjectIdx(null);
                }}
                onKeyDown={(e) => {
                  if (e.key === "Enter") {
                    const trimmed = editingProjectName.trim();
                    if (trimmed) {
                      setProjects((prev) => prev.map((p, i) => (i === idx ? trimmed : p)));
                    }
                    setEditingProjectIdx(null);
                  } else if (e.key === "Escape") {
                    setEditingProjectIdx(null);
                  }
                }}
                className="w-full rounded-[8px] border border-blue-500/60 bg-white px-2 py-1.5 text-[13px] text-[#0d0d0d] outline-none"
              />
            ) : (
              <>
                <button
                  type="button"
                  onClick={() => {
                    setShowSettings(false);
                    setActiveNav("");
                    setSelectedProjectName(project);
setSelectedProjectId(projectIdByName[project] ?? null);
                    setMobileMenuOpen(false);
                  }}
                  className="flex flex-1 min-w-0 gap-[8px] items-center pb-[10px] pt-[9px] pl-[10px] pr-1 text-left cursor-pointer"
                >
                  <div className="relative shrink-0 size-[19px]">
                    <div className="absolute inset-[15.63%_9.38%]">
                      <div className="absolute inset-[-3.83%_-3.24%]">
                        <img alt="" className="block max-w-none size-full" src={ASSETS.folder} />
                      </div>
                    </div>
                  </div>
                  <span className="font-['Manrope:Medium'] font-medium text-[#525252] text-[14px] leading-normal truncate">
                    {project}
                  </span>
                </button>
                <button
                  type="button"
                  aria-label={`Project options for ${project}`}
                  onClick={(e) => {
                    e.stopPropagation();
                    setProjectMenuIdx((cur) => (cur === idx ? null : idx));
                  }}
                  className="flex size-7 shrink-0 items-center justify-center rounded-full text-[#8a8a8a] mr-1 cursor-pointer"
                >
                  ⋯
                </button>
              </>
            )}

            {projectMenuIdx === idx && (
              <div
                data-name="Profile/Dropdown"
                onClick={(e) => e.stopPropagation()}
                className="absolute right-1 top-9 z-30 w-36 rounded-[12px] border border-[#ececec] bg-white p-1 shadow-lg"
              >
                <button
                  type="button"
                  onClick={() => {
                    setProjectMenuIdx(null);
                    setEditingProjectIdx(idx);
                    setEditingProjectName(project);
                  }}
                  className="w-full rounded-[8px] px-2.5 py-1.5 text-left text-[12px] font-medium text-[#0d0d0d] hover:bg-[#f5f5f5] cursor-pointer"
                >
                  Rename folder
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setProjectMenuIdx(null);
                    setProjects((prev) => prev.filter((_, i) => i !== idx));
                  }}
                  className="w-full rounded-[8px] px-2.5 py-1.5 text-left text-[12px] font-medium text-[#ef4444] hover:bg-[#fef2f2] cursor-pointer"
                >
                  Delete folder
                </button>
              </div>
            )}
          </div>
        ))}
      </div>

      {/* Recent Section */}
      <div className="flex flex-col items-start shrink-0 w-full" data-node-id="2001:32546">
        <div
          className="flex h-[31px] items-center shrink-0 w-full"
          data-node-id="2001:32547"
          data-name="Section – History"
        >
          <span
            className="font-['Manrope:Medium'] font-medium text-[#8a8a8a] text-[12px] leading-[17px]"
            data-node-id="2001:32548"
          >
            Recent
          </span>
        </div>
        <div
          className="flex flex-col items-start shrink-0 w-full"
          data-node-id="2001:32549"
        >
          {isAuthenticated ? (
            chatConversations.filter((c) => c.mode === "chat").length === 0 ? (
              <div className="px-[12px] py-[6px] text-[13px] text-[#8a8a8a]">
                No conversations yet
              </div>
            ) : (
              chatConversations
                .filter((c) => c.mode === "chat")
                .map((conv) => {
                const isSelected = activeChatId === conv.conversation_id;
                const isPinned = Boolean(conv.pinned);
                const isEditing = editingRecentItem === conv.conversation_id;
                const isMenuOpen = recentMenuItem === conv.conversation_id;
                return (
                  <div
                    key={conv.conversation_id}
                    className={`group/recent relative flex items-center justify-between gap-1 rounded-[8px] w-full ${
                      isSelected
                        ? "bg-white dark:bg-[#1f1f1f] text-[#0d0d0d] dark:text-white"
                        : "text-[#525252] dark:text-[#a3a3a3]"
                    }`}
                  >
                    {isEditing ? (
                      <input
                        type="text"
                        value={editingRecentName}
                        autoFocus
                        onChange={(e) => setEditingRecentName(e.target.value)}
                        onBlur={() => {
                          const trimmed = editingRecentName.trim();
                          if (trimmed && trimmed !== conv.title) {
                            void updateBackendConversation(conv.conversation_id, {
                              title: trimmed,
                            })
                              .then((updated) => {
                                setChatConversations((prev) =>
                                  prev.map((c) =>
                                    c.conversation_id === updated.conversation_id ? updated : c
                                  )
                                );
                                if (activeChatId === updated.conversation_id) {
                                  setChatTitle(updated.title);
                                }
                              })
                              .catch(() => {});
                          }
                          setEditingRecentItem(null);
                        }}
                        onKeyDown={(e) => {
                          if (e.key === "Enter") (e.target as HTMLInputElement).blur();
                          if (e.key === "Escape") setEditingRecentItem(null);
                        }}
                        className="flex-1 min-w-0 mx-[8px] my-[4px] px-[6px] py-[2px] text-[14px] rounded border border-[#2563eb] bg-white dark:bg-[#1f1f1f] text-[#0d0d0d] dark:text-white outline-none"
                      />
                    ) : (
                      <button
                        type="button"
                        onClick={() => handleSelectConversation(conv)}
                        className="flex-1 min-w-0 flex items-center gap-[6px] text-left px-[12px] py-[6px] text-[14px] leading-[22px] tracking-[-0.004em] cursor-pointer"
                      >
                        {isPinned && (
                          <Pin size={12} className="shrink-0 text-[#8a8a8a]" />
                        )}
                        <span className="truncate">{conv.title}</span>
                      </button>
                    )}

                    {!isEditing && (
                      <button
                        type="button"
                        aria-label="Conversation actions"
                        onClick={(e) => {
                          e.stopPropagation();
                          setRecentMenuItem(isMenuOpen ? null : conv.conversation_id);
                        }}
                        className={`px-1.5 py-1 rounded-[6px] text-[#8a8a8a] hover:text-[#0d0d0d] dark:hover:text-white cursor-pointer transition-opacity ${
                          isMenuOpen
                            ? "opacity-100"
                            : "opacity-0 group-hover/recent:opacity-100"
                        }`}
                      >
                        <MoreHorizontal size={15} />
                      </button>
                    )}

                    {isMenuOpen && (
                      <div
                        onClick={(e) => e.stopPropagation()}
                        className="absolute right-1 top-[34px] z-30 w-[140px] rounded-[10px] border border-[#e5e5e8] dark:border-[#2a2a32] bg-white dark:bg-[#1f1f1f] p-1 shadow-lg"
                      >
                        <button
                          type="button"
                          onClick={() => {
                            setRecentMenuItem(null);
                            void updateBackendConversation(conv.conversation_id, {
                              pinned: !isPinned,
                            })
                              .then((updated) => {
                                setChatConversations((prev) =>
                                  prev
                                    .map((c) =>
                                      c.conversation_id === updated.conversation_id ? updated : c
                                    )
                                    .sort(
                                      (a, b) =>
                                        Number(Boolean(b.pinned)) - Number(Boolean(a.pinned))
                                    )
                                );
                              })
                              .catch(() => {});
                          }}
                          className="flex w-full items-center gap-2 rounded-[8px] px-2.5 py-1.5 text-[12px] font-medium text-[#374151] dark:text-[#e5e5e5] hover:bg-[#f3f4f6] dark:hover:bg-[#2a2a32] cursor-pointer"
                        >
                          <Pin size={14} />
                          <span>{isPinned ? "Unpin" : "Pin"}</span>
                        </button>
                        <button
                          type="button"
                          onClick={() => {
                            setRecentMenuItem(null);
                            setEditingRecentItem(conv.conversation_id);
                            setEditingRecentName(conv.title);
                          }}
                          className="flex w-full items-center gap-2 rounded-[8px] px-2.5 py-1.5 text-[12px] font-medium text-[#374151] dark:text-[#e5e5e5] hover:bg-[#f3f4f6] dark:hover:bg-[#2a2a32] cursor-pointer"
                        >
                          <Pencil size={14} />
                          <span>Rename</span>
                        </button>
                        <button
                          type="button"
                          onClick={() => {
                            setRecentMenuItem(null);
                            void deleteBackendConversation(conv.conversation_id)
                              .then(() => {
                                setChatConversations((prev) =>
                                  prev.filter((c) => c.conversation_id !== conv.conversation_id)
                                );
                                if (activeChatId === conv.conversation_id) {
                                  setActiveChatId(null);
                                  setSelectedRecent(null);
                                  setMessages([]);
                                  setChatTitle("New Chat");
                                }
                              })
                              .catch(() => {});
                          }}
                          className="flex w-full items-center gap-2 rounded-[8px] px-2.5 py-1.5 text-[12px] font-medium text-[#ef4444] hover:bg-[#fef2f2] dark:hover:bg-red-950/30 cursor-pointer"
                        >
                          <Trash2 size={14} />
                          <span>Delete</span>
                        </button>
                      </div>
                    )}
                  </div>
                );
              })
            )
          ) : (
            recentItems.map((item) => {
            const isSelected = selectedRecent === item;
            const isPinned = pinnedChats.includes(item);
            return (
              <div
                key={item}
                className={`group/recent relative flex items-center justify-between gap-1 rounded-[8px] w-full ${
                  isSelected
                    ? "bg-white dark:bg-[#1f1f1f] text-[#0d0d0d] dark:text-white"
                    : "text-[#525252] dark:text-[#a3a3a3]"
                }`}
              >
                {editingRecentItem === item ? (
                  <input
                    type="text"
                    value={editingRecentName}
                    autoFocus
                    onChange={(e) => setEditingRecentName(e.target.value)}
                    onBlur={() => {
                      const trimmed = editingRecentName.trim();
                      if (trimmed) {
                        setRecentItems((prev) => prev.map((r) => (r === item ? trimmed : r)));
                      }
                      setEditingRecentItem(null);
                    }}
                    onKeyDown={(e) => {
                      if (e.key === "Enter") {
                        const trimmed = editingRecentName.trim();
                        if (trimmed) {
                          setRecentItems((prev) => prev.map((r) => (r === item ? trimmed : r)));
                        }
                        setEditingRecentItem(null);
                      } else if (e.key === "Escape") {
                        setEditingRecentItem(null);
                      }
                    }}
                    className="w-full rounded-[6px] border border-blue-500/60 bg-white px-2 py-1 text-[13px] text-[#0d0d0d] outline-none"
                  />
                ) : (
                  <>
                    <button
                      type="button"
                      onClick={() => handleSelectRecent(item)}
                      className="flex flex-1 min-w-0 items-center px-[7px] py-[8px] text-left cursor-pointer"
                      data-name="Sidebar/Chat History Item"
                    >
                      <span className="font-['Manrope:Regular'] font-normal text-[14px] leading-[19px] truncate">
                        {item}
                      </span>
                    </button>

                    <div
                      className={`flex items-center gap-0.5 pr-1 shrink-0 transition-opacity ${
                        recentMenuItem === item || isPinned
                          ? "opacity-100"
                          : "opacity-0 group-hover/recent:opacity-100 focus-within:opacity-100"
                      }`}
                    >
                      <button
                        type="button"
                        aria-label={isPinned ? `Unpin ${item}` : `Pin ${item}`}
                        onClick={(e) => {
                          e.stopPropagation();
                          setPinnedChats((prev) =>
                            prev.includes(item) ? prev.filter((p) => p !== item) : [item, ...prev]
                          );
                        }}
                        className={`flex size-6 items-center justify-center rounded-full cursor-pointer ${
                          isPinned ? "text-[#0d0d0d]" : "text-[#8a8a8a]"
                        }`}
                      >
                        <Pin size={13} />
                      </button>
                      <button
                        type="button"
                        aria-label={`More options for ${item}`}
                        onClick={(e) => {
                          e.stopPropagation();
                          setRecentMenuItem((cur) => (cur === item ? null : item));
                        }}
                        className="flex size-6 items-center justify-center rounded-full text-[#8a8a8a] cursor-pointer"
                      >
                        <MoreHorizontal size={14} />
                      </button>
                    </div>
                  </>
                )}

                {recentMenuItem === item && (
                  <div
                    data-name="Profile/Dropdown"
                    onClick={(e) => e.stopPropagation()}
                    className="absolute right-1 top-9 z-40 w-[200px] rounded-[14px] border border-[#ececec] bg-white p-1.5 shadow-xl"
                  >
                    <button
                      type="button"
                      onClick={() => {
                        setPinnedChats((prev) =>
                          prev.includes(item) ? prev.filter((p) => p !== item) : [item, ...prev]
                        );
                        setRecentMenuItem(null);
                      }}
                      className="flex w-full items-center justify-between rounded-[8px] px-2.5 py-1.5 text-[12px] font-medium text-[#0d0d0d] hover:bg-[#f5f5f5] cursor-pointer"
                    >
                      <span className="flex items-center gap-2">
                        <Pin size={14} />
                        <span>{isPinned ? "Unpin" : "Pin"}</span>
                      </span>
                      <span className="text-[11px] text-[#9ca3af]">P</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        setRecentMenuItem(null);
                        setEditingRecentItem(item);
                        setEditingRecentName(item);
                      }}
                      className="flex w-full items-center justify-between rounded-[8px] px-2.5 py-1.5 text-[12px] font-medium text-[#0d0d0d] hover:bg-[#f5f5f5] cursor-pointer"
                    >
                      <span className="flex items-center gap-2">
                        <Pencil size={14} />
                        <span>Rename</span>
                      </span>
                      <span className="text-[11px] text-[#9ca3af]">R</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => setRecentMenuItem(null)}
                      className="flex w-full items-center gap-2 rounded-[8px] px-2.5 py-1.5 text-[12px] font-medium text-[#0d0d0d] hover:bg-[#f5f5f5] cursor-pointer"
                    >
                      <Share size={14} />
                      <span>Share</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => setRecentMenuItem(null)}
                      className="flex w-full items-center gap-2 rounded-[8px] px-2.5 py-1.5 text-[12px] font-medium text-[#0d0d0d] hover:bg-[#f5f5f5] cursor-pointer"
                    >
                      <Lock size={14} />
                      <span>Lock</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => setRecentMenuItem(null)}
                      className="flex w-full items-center justify-between rounded-[8px] px-2.5 py-1.5 text-[12px] font-medium text-[#0d0d0d] hover:bg-[#f5f5f5] cursor-pointer"
                    >
                      <span className="flex items-center gap-2">
                        <Folder size={14} />
                        <span>Move to project</span>
                      </span>
                      <ChevronRight size={13} className="text-[#9ca3af]" />
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        setRecentItems((prev) => prev.filter((r) => r !== item));
                        setRecentMenuItem(null);
                      }}
                      className="flex w-full items-center justify-between rounded-[8px] px-2.5 py-1.5 text-[12px] font-medium text-[#0d0d0d] hover:bg-[#f5f5f5] cursor-pointer"
                    >
                      <span className="flex items-center gap-2">
                        <Archive size={14} />
                        <span>Archive</span>
                      </span>
                      <span className="text-[11px] text-[#9ca3af]">A</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        setRecentItems((prev) => prev.filter((r) => r !== item));
                        setRecentMenuItem(null);
                      }}
                      className="flex w-full items-center gap-2 rounded-[8px] px-2.5 py-1.5 text-[12px] font-medium text-[#ef4444] hover:bg-[#fef2f2] cursor-pointer"
                    >
                      <Trash2 size={14} />
                      <span>Delete</span>
                    </button>
                  </div>
                )}
              </div>
            );
          }))}
        </div>
      </div>

      {/* Guest Auth Promo Card */}
      {!isAuthenticated && !promoDismissed && (
        <div
          data-name="ModelSelector/Popover"
          className="mt-auto w-full shrink-0 overflow-hidden rounded-[16px] border border-[#ececef] bg-white shadow-sm"
        >
          <div
            className="relative h-[58px] w-full"
            style={{
              background:
                "radial-gradient(circle at 20% 50%, #3b82f6, transparent 60%), radial-gradient(circle at 80% 40%, #ef4444, transparent 60%), linear-gradient(135deg, #dbeafe, #fee2e2)",
            }}
          >
            <button
              type="button"
              aria-label="Dismiss"
              onClick={() => setPromoDismissed(true)}
              className="absolute right-2 top-2 flex size-6 items-center justify-center rounded-full bg-black/25 text-white hover:bg-black/40 cursor-pointer"
            >
              <X size={13} />
            </button>
          </div>
          <div className="p-3">
            <h3 className="text-[13px] font-semibold text-[#0d0d0d] dark:text-white leading-snug mb-1">
              Try advanced features for free
            </h3>
            <p className="text-[11px] text-[#6b7280] dark:text-[#a3a3a3] leading-relaxed mb-3">
              Get smarter responses, upload files, create images, and more by logging in.
            </p>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => setAuthView("signin")}
                className="rounded-full bg-[#0d0d0f] dark:bg-white px-3.5 py-1.5 text-[12px] font-medium text-white dark:text-[#0d0d0f] hover:bg-[#262626] dark:hover:bg-[#e5e5e5] cursor-pointer"
              >
                Log in
              </button>
              <button
                type="button"
                onClick={() => setAuthView("signup")}
                className="rounded-full border border-[#e5e7eb] dark:border-[#333] bg-white dark:bg-[#1f1f1f] px-3.5 py-1.5 text-[12px] font-medium text-[#0d0d0d] dark:text-white hover:bg-[#f5f5f5] dark:hover:bg-[#2a2a2a] cursor-pointer"
              >
                Sign up
              </button>
            </div>
          </div>
        </div>
      )}

      </div>

      {isAuthenticated && (
        <div className="mt-auto w-full shrink-0 pt-2 border-t border-black/[0.06] dark:border-white/[0.08] flex flex-col gap-1.5">
          <button
            type="button"
            onClick={() => {
              setActiveNav("settings");
              setShowSettings(true);
              setMobileMenuOpen(false);
            }}
            className={`flex w-full items-center gap-2.5 px-2.5 py-2 rounded-lg text-[13.5px] font-medium transition-colors cursor-pointer ${
              showSettings || activeNav === "settings"
                ? "bg-black/[0.07] dark:bg-white/[0.1] text-[#0d0d0d] dark:text-white"
                : "text-[#0d0d0d]/80 dark:text-white/80 hover:bg-black/[0.04] dark:hover:bg-white/[0.06]"
            }`}
          >
            <Settings className="size-4 shrink-0" />
            <span>Settings</span>
          </button>
        </div>
      )}
    </div>
  );

  if (authState === "loading") {
    return (
      <div className="min-h-screen w-full flex items-center justify-center bg-[#f5f5f5] dark:bg-[#121212] text-sm text-[#6b7280] dark:text-[#9ca3af]">
        Checking session...
      </div>
    );
  }

  const authFallback = (
    <div className="flex h-screen items-center justify-center text-sm text-[#737373]">
      Loading...
    </div>
  );

  if (authState === "unauthenticated" && authView === "none") {
    return (
      <Suspense fallback={authFallback}>
        <SignInPage
          onSignIn={() => {
            setAuthState("authenticated");
            setAuthView("none");
          }}
          onSwitchToSignUp={() => setAuthView("signup")}
        />
      </Suspense>
    );
  }

  if (authView === "signin") {
    return (
      <Suspense fallback={authFallback}>
        <SignInPage
          onSignIn={() => {
            setAuthState("authenticated");
            setAuthView("none");
          }}
          onSwitchToSignUp={() => setAuthView("signup")}
        />
      </Suspense>
    );
  }
  if (authView === "signup") {
    return (
      <Suspense fallback={authFallback}>
        <SignUpPage
          setupTokenRequired={setupTokenRequired}
          onSignUp={(u) => {
            setPendingEmail(u.name);
            setAuthView("verify");
          }}
          onSwitchToSignIn={() => setAuthView("signin")}
        />
      </Suspense>
    );
  }
  if (authView === "verify") {
    return (
      <Suspense fallback={authFallback}>
        <VerifyEmailPage
          email={pendingEmail}
          onVerified={() => setAuthView("otp")}
          onBack={() => setAuthView("signup")}
        />
      </Suspense>
    );
  }
  if (authView === "otp") {
    return (
      <Suspense fallback={authFallback}>
        <OtpVerifyPage
          email={pendingEmail}
          onVerified={() => setAuthView("setup")}
          onBackToSignIn={() => setAuthView("signin")}
        />
      </Suspense>
    );
  }
  if (authView === "setup") {
    return (
      <Suspense fallback={null}>
        <BusinessSetupPage
          email={pendingEmail}
          onComplete={() => {
            setAuthState("authenticated");
            setAuthView("none");
          }}
          onBackToSignIn={() => setAuthView("signin")}
        />
      </Suspense>
    );
  }

  const shortcutsDialog = shortcutsHelpOpen ? (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4"
      onClick={() => setShortcutsHelpOpen(false)}
    >
      <div
        className="w-full max-w-md rounded-xl border border-[#262b36] bg-[#14171c] p-5 text-[#e5e7eb] shadow-xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="mb-3 flex items-center justify-between">
          <h2 className="text-sm font-semibold text-white">Keyboard Shortcuts</h2>
          <button
            type="button"
            onClick={() => setShortcutsHelpOpen(false)}
            className="rounded px-2 py-0.5 text-xs text-[#9ca3af] hover:bg-[#1f242d] hover:text-white"
          >
            Esc
          </button>
        </div>
        <div className="space-y-2 text-xs">
          <div className="flex justify-between py-1 border-b border-[#1f242d]">
            <span className="text-[#9ca3af]">Send message</span>
            <kbd className="rounded border border-[#262b36] bg-[#111317] px-1.5 py-0.5 text-[11px] text-white">Enter / Ctrl+Enter</kbd>
          </div>
          <div className="flex justify-between py-1 border-b border-[#1f242d]">
            <span className="text-[#9ca3af]">New line in composer</span>
            <kbd className="rounded border border-[#262b36] bg-[#111317] px-1.5 py-0.5 text-[11px] text-white">Shift+Enter</kbd>
          </div>
          <div className="flex justify-between py-1 border-b border-[#1f242d]">
            <span className="text-[#9ca3af]">Open search</span>
            <kbd className="rounded border border-[#262b36] bg-[#111317] px-1.5 py-0.5 text-[11px] text-white">Ctrl/Cmd+K</kbd>
          </div>
          <div className="flex justify-between py-1 border-b border-[#1f242d]">
            <span className="text-[#9ca3af]">Focus search</span>
            <kbd className="rounded border border-[#262b36] bg-[#111317] px-1.5 py-0.5 text-[11px] text-white">Ctrl+Alt+K</kbd>
          </div>
          <div className="flex justify-between py-1 border-b border-[#1f242d]">
            <span className="text-[#9ca3af]">New chat (active mode)</span>
            <kbd className="rounded border border-[#262b36] bg-[#111317] px-1.5 py-0.5 text-[11px] text-white">Ctrl+Alt+N</kbd>
          </div>
          <div className="flex justify-between py-1 border-b border-[#1f242d]">
            <span className="text-[#9ca3af]">Toggle shortcuts help</span>
            <kbd className="rounded border border-[#262b36] bg-[#111317] px-1.5 py-0.5 text-[11px] text-white">Ctrl+Alt+/</kbd>
          </div>
          <div className="flex justify-between py-1">
            <span className="text-[#9ca3af]">Close dialog / Stop generating</span>
            <kbd className="rounded border border-[#262b36] bg-[#111317] px-1.5 py-0.5 text-[11px] text-white">Esc</kbd>
          </div>
        </div>
      </div>
    </div>
  ) : null;

  if (appMode === "codex") {
    return (
      <>
        {shortcutsDialog}
        <Suspense
          fallback={
            <div className="flex h-screen w-screen items-center justify-center bg-[#0f1115] text-sm text-[#9ca3af]">
              Loading Codex...
            </div>
          }
        >
        <CodexWorkspace
        projectId={selectedProjectId}
        projectName={selectedProjectName}
        messages={codexMessages}
        activeDiffProposal={activeDiffProposal}
        diffLoading={diffLoading}
        diffError={diffError}
        onDismissDiff={() => {
          setActiveDiffProposal(null);
          setDiffError(null);
        }}
        onDiffApplied={() => {}}
        onDiffRolledBack={() => {}}
        activeCommandApproval={activeCommandApproval}
        onCommandApprovalUpdated={(updated) => setActiveCommandApproval(updated)}
        onDismissCommandApproval={() => setActiveCommandApproval(null)}
        onSelectBranch={async (msgId, branchIndex) => {
          if (!activeCodexId) return;
          const updated = await selectMessageBranch(activeCodexId, msgId, branchIndex);
          const activeBranch = updated.branches?.find(
            (b) => b.branch_index === updated.branch_index
          );
          setCodexMessages((prev) =>
            prev.map((m) =>
              m.id === msgId
                ? {
                    ...m,
                    content: updated.content,
                    model: updated.model ?? undefined,
                    branch_index: updated.branch_index ?? null,
                    branch_count: updated.branch_count ?? null,
                    branches: updated.branches ?? null,
                    workspace_excerpts: activeBranch?.workspace_excerpts ?? null,
                  }
                : m
            )
          );
        }}
        onRetryMessage={async (_msgId, content, workspaceToken) => {
          const trimmed = content.trim();
          if (!trimmed || !activeCodexId || chatStatus === "sending") return;
          const controller = new AbortController();
          abortControllerRef.current = controller;
          setChatStatus("sending");
          setChatError(null);
          try {
            const history = codexMessages.map((m) => ({ role: m.role, content: m.content }));
            const wsToken = workspaceToken || undefined;
            const res = await sendChatMessage(
              {
                message: trimmed,
                history,
                mode: "codex",
                project_id: selectedProjectId,
                workspace_token: wsToken,
              },
              controller.signal
            );
            setCodexMessages((prev) => [
              ...prev,
              {
                id: `codex-a-${Date.now()}`,
                role: "assistant",
                content: res.reply,
                model: res.model,
                workspace_excerpts: res.workspace_excerpts ?? null,
              },
            ]);
            setChatStatus("completed");
            void processCodexReplyProposals(res.reply, wsToken);
            await saveConversationMessage(activeCodexId, {
              role: "assistant",
              content: res.reply,
              model: res.model,
            });
          } catch (err: unknown) {
            if (err instanceof DOMException && err.name === "AbortError") {
              setChatStatus("idle");
              return;
            }
            setChatError(err instanceof Error ? err.message : "Codex retry failed.");
            setChatStatus("error");
          } finally {
            abortControllerRef.current = null;
          }
        }}
        onRegenerateMessage={async (msgId, workspaceToken) => {
          if (!activeCodexId || chatStatus === "sending") return;
          const idx = codexMessages.findIndex((m) => m.id === msgId);
          if (idx <= 0) return;
          let userIdx = -1;
          for (let i = idx - 1; i >= 0; i--) {
            if (codexMessages[i].role === "user") {
              userIdx = i;
              break;
            }
          }
          if (userIdx === -1) return;
          const promptText = codexMessages[userIdx].content.trim();
          if (!promptText) return;
          const controller = new AbortController();
          abortControllerRef.current = controller;
          setChatStatus("sending");
          setChatError(null);
          try {
            const history = codexMessages.slice(0, userIdx).map((m) => ({
              role: m.role,
              content: m.content,
            }));
            const wsToken = workspaceToken || undefined;
            const res = await sendChatMessage(
              {
                message: promptText,
                history,
                mode: "codex",
                project_id: selectedProjectId,
                workspace_token: wsToken,
              },
              controller.signal
            );
            setCodexMessages((prev) =>
              prev.map((m) =>
                m.id === msgId
                  ? {
                      ...m,
                      content: res.reply,
                      model: res.model,
                      workspace_excerpts: res.workspace_excerpts ?? null,
                    }
                  : m
              )
            );
            setChatStatus("completed");
            void processCodexReplyProposals(res.reply, wsToken);
            await regenerateAssistantMessage(
              activeCodexId,
              msgId,
              res.reply,
              res.model,
              res.workspace_excerpts ?? null
            );
            const refreshed = await listConversationMessages(activeCodexId);
            const updatedMsg = refreshed.find((m) => m.message_id === msgId);
            if (updatedMsg) {
              setCodexMessages((prev) =>
                prev.map((m) =>
                  m.id === msgId
                    ? {
                        ...m,
                        content: updatedMsg.content,
                        model: updatedMsg.model ?? m.model,
                        branch_index: updatedMsg.branch_index ?? null,
                        branch_count: updatedMsg.branch_count ?? null,
                        branches: updatedMsg.branches ?? null,
                        workspace_excerpts:
                          updatedMsg.branches?.[updatedMsg.branch_index ?? 0]
                            ?.workspace_excerpts ?? m.workspace_excerpts,
                      }
                    : m
                )
              );
            }
          } catch (err: unknown) {
            if (err instanceof DOMException && err.name === "AbortError") {
              setChatStatus("idle");
              return;
            }
            setChatError(err instanceof Error ? err.message : "Codex regenerate failed.");
            setChatStatus("error");
          } finally {
            abortControllerRef.current = null;
          }
        }}
        recentConversations={chatConversations
          .filter((c) => c.mode === "codex")
          .sort((a, b) => Number(Boolean(b.pinned)) - Number(Boolean(a.pinned)))
          .map((c) => ({
            id: c.conversation_id,
            title: c.title,
            project_id: c.project_id,
            pinned: Boolean(c.pinned),
          }))}
        activeConversationId={activeCodexId}
        onSelectConversation={(id) => {
          const conv = chatConversations.find(
            (c) => c.conversation_id === id && c.mode === "codex"
          );
          if (conv) setActiveCodexId(conv.conversation_id);
        }}
        onRenameConversation={async (id, newTitle) => {
          const updated = await updateConversation(id, { title: newTitle });
          setChatConversations((prev) =>
            prev.map((c) => (c.conversation_id === id ? updated : c))
          );
        }}
        onPinConversation={async (id, pinned) => {
          const updated = await updateConversation(id, { pinned });
          setChatConversations((prev) =>
            prev.map((c) => (c.conversation_id === id ? updated : c))
          );
        }}
        onDeleteConversation={async (id) => {
          await deleteConversation(id);
          setChatConversations((prev) => prev.filter((c) => c.conversation_id !== id));
          if (activeCodexId === id) {
            setActiveCodexId(null);
            setCodexMessages([]);
          }
        }}
        onNewChat={() => {
          setActiveCodexId(null);
          setCodexMessages([]);
          setChatError(null);
          setChatStatus("idle");
        }}
        onOpenShortcuts={() => setShortcutsHelpOpen(true)}
        onRegisterProject={async (name, workspacePath) => {
          const created = await createProject({ name, workspace_path: workspacePath });
          const updated = await listProjects();
          const map: Record<string, string> = {};
          updated.forEach((p) => {
            map[p.name] = p.project_id;
          });
          setProjectIdByName(map);
          setSelectedProjectId(created.project_id);
          setSelectedProjectName(created.name);
        }}
        chatStatus={chatStatus}
        chatError={chatError}
        onSwitchToChat={() => setAppMode("chat")}
        onStopGeneration={handleStopGeneration}
        onSendMessage={(text, workspaceToken) => {
          if (chatStatus === "sending" || chatStatus === "receiving") return;
          const trimmed = text.trim();
          if (!trimmed) return;
          const history = codexMessages.map((m) => ({ role: m.role, content: m.content }));
          setCodexMessages((prev) => [
            ...prev,
            { id: `codex-u-${Date.now()}`, role: "user", content: trimmed },
          ]);
          setChatError(null);
          setChatStatus("receiving");
          abortControllerRef.current?.abort();
          const controller = new AbortController();
          abortControllerRef.current = controller;
          void (async () => {
            try {
              let convId = activeCodexId;
              if (!convId) {
                const created = await createConversation({
                  title: trimmed.slice(0, 60) || "Codex Chat",
                  mode: "codex",
                  project_id: selectedProjectId,
                });
                convId = created.conversation_id;
                setActiveCodexId(convId);
                setChatConversations((prev) => [created, ...prev]);
              }
              await saveConversationMessage(convId, { role: "user", content: trimmed });
              const wsToken = workspaceToken || undefined;
              const res = await sendChatMessage(
                {
                  message: trimmed,
                  history,
                  mode: "codex",
                  project_id: selectedProjectId,
                  workspace_token: wsToken,
                },
                controller.signal
              );
              setCodexMessages((prev) => [
                ...prev,
                {
                  id: `codex-a-${Date.now()}`,
                  role: "assistant",
                  content: res.reply,
                  model: res.model,
                  workspace_excerpts: res.workspace_excerpts ?? null,
                },
              ]);
              setChatStatus("completed");
              void processCodexReplyProposals(res.reply, wsToken);
              await saveConversationMessage(convId, {
                role: "assistant",
                content: res.reply,
                model: res.model,
              });
            } catch (err: unknown) {
              if (err instanceof DOMException && err.name === "AbortError") {
                setChatStatus("idle");
                return;
              }
              setChatError(err instanceof Error ? err.message : "Codex request failed.");
              setChatStatus("error");
            } finally {
              if (abortControllerRef.current === controller) {
                abortControllerRef.current = null;
              }
            }
          })();
        }}
      />
      </Suspense>
      </>
    );
  }

  return (
    <div
      className="bg-[#f5f5f5] flex gap-[12px] items-stretch p-[12px] h-dvh overflow-hidden w-full relative"
      data-node-id="2001:30102"
      data-name="Screen/Chat – Empty State · Immersive · Light"
    >
      {shortcutsDialog}
      {/* Desktop Sidebar */}
      {sidebarOpen ? (
        <aside
          className="hidden md:flex bg-[#f7f7f8] dark:bg-[#0e0e11] border-r border-black/[0.06] dark:border-white/[0.08] flex-col items-start overflow-hidden min-h-0 px-2.5 py-2 shrink-0 w-[264px] h-[calc(100dvh-24px)]"
          data-node-id="2001:32512"
          data-name="Layout/Sidebar"
        >
          {sidebarContent}
        </aside>
      ) : (
        <aside
          className="hidden md:flex bg-[#f7f7f8] dark:bg-[#0e0e11] border-r border-black/[0.06] dark:border-white/[0.08] flex-col items-center gap-2.5 overflow-y-auto auto-hide-scrollbar py-2.5 px-1.5 shrink-0 w-[58px] h-[calc(100dvh-24px)]"
          data-name="Layout/Sidebar"
        >
          <button
            type="button"
            aria-label="Open sidebar"
            title="Expand sidebar"
            onClick={() => setSidebarOpen(true)}
            className="flex items-center justify-center rounded-[8px] size-[36px] hover:bg-black/5 transition-colors cursor-pointer mb-2"
          >
            <img alt="" className="size-[20px]" src={ASSETS.closeSidebar} />
          </button>

          <nav className="flex flex-col items-center gap-1.5 w-full">
            {NAV_ITEMS.map((item) => {
              const isActive = activeNav === item.id;
              return (
                <button
                  key={item.id}
                  type="button"
                  title={item.label}
                  aria-label={item.label}
                  onClick={() => {
                    if (item.id === "home" || item.id === "new-chat") {
                      setShowSettings(false);
                      setSelectedProjectName(null);
                      handleNewChat();
                      if (item.id === "home") setActiveNav("home");
                    } else if (item.id === "search") {
                      setSearchOpen(true);
                    } else if (item.id === "projects") {
                      setActiveNav("projects");
                      setCreateProjectOpen(true);
                    } else {
                      setShowSettings(false);
                      setSelectedProjectName(null);
                      setActiveNav(item.id);
                    }
                  }}
                  className={`flex items-center justify-center size-[36px] rounded-lg transition-colors cursor-pointer ${
                    isActive
                      ? "bg-black/[0.07] dark:bg-white/[0.1]"
                      : "hover:bg-black/[0.04] dark:hover:bg-white/[0.06]"
                  }`}
                >
                  <img alt={item.label} className="size-[20px]" src={item.icon} />
                </button>
              );
            })}
          </nav>

          <div className="my-1 h-px w-7 bg-black/10" />

          <div className="flex flex-col items-center gap-1.5 w-full">
            {projects.map((project, idx) => (
              <button
                key={`${project}-${idx}`}
                type="button"
                title={project}
                aria-label={project}
                onClick={() => {
                  setShowSettings(false);
                  setActiveNav("");
                  setSelectedProjectName(project);
setSelectedProjectId(projectIdByName[project] ?? null);
                }}
                className="flex items-center justify-center size-[38px] rounded-[10px] hover:bg-white/60 transition-colors cursor-pointer"
              >
                <img alt={project} className="size-[19px]" src={ASSETS.folder} />
              </button>
            ))}
          </div>

          <button
            type="button"
            title="Settings"
            aria-label="Settings"
            onClick={() => {
              setActiveNav("settings");
              setShowSettings(true);
            }}
            className={`mt-auto flex items-center justify-center size-[36px] rounded-lg transition-colors cursor-pointer shrink-0 ${
              showSettings || activeNav === "settings"
                ? "bg-black/[0.07] dark:bg-white/[0.1] text-[#0d0d0d] dark:text-white"
                : "text-[#0d0d0d]/75 dark:text-white/75 hover:bg-black/[0.04] dark:hover:bg-white/[0.06]"
            }`}
          >
            <Settings className="size-[18px]" />
          </button>
        </aside>
      )}

      {/* Mobile Sidebar Drawer */}
      {mobileMenuOpen && (
        <div className="fixed inset-0 z-50 flex md:hidden">
          <div
            className="fixed inset-0 bg-black/20 backdrop-blur-[2px]"
            onClick={() => setMobileMenuOpen(false)}
          />
          <aside className="relative z-10 bg-[var(--surface-nav)] flex flex-col items-start overflow-y-auto auto-hide-scrollbar p-[16px] w-[285px] max-w-[85vw] h-full shadow-xl">
            {sidebarContent}
          </aside>
        </div>
      )}

      {/* Main Content Area */}
      <main
        className={`bg-[var(--surface-main)] flex flex-1 flex-col items-center justify-between min-w-0 overflow-hidden relative ${
          activeDocument ? "p-0" : "p-[12px]"
        }`}
        data-node-id="2001:30104"
        data-name="Chat/Main Content Area"
      >

        {/* Top Toolbar (hidden on Settings, Tools, Project Details, or split-screen Document Preview) */}
        {!showSettings && activeNav !== "tools" && !selectedProjectName && !activeDocument && (
        <header
          className="flex flex-col items-start relative z-10 shrink-0 w-full"
          data-node-id="2001:33033"
          data-name="Input/Toolbar"
        >
          <div
            className="flex items-center justify-between p-[7px] relative shrink-0 w-full gap-[12px]"
            data-node-id="2001:33034"
            data-name="Inner/Wrapper"
          >
            <div
              className="flex items-center gap-[10px] min-w-0"
              data-node-id="2001:33035"
              data-name="_Container"
            >
              <button
                type="button"
                aria-label="Open menu"
                onClick={() => setMobileMenuOpen(true)}
                className="flex md:hidden items-center justify-center rounded-[8px] size-[36px] hover:bg-[#f5f5f5] transition-colors cursor-pointer shrink-0"
              >
                <img alt="" className="size-[20px]" src={ASSETS.closeSidebar} />
              </button>
              {!activeDocument && (
                <h1
                  className="font-['Manrope:Medium'] font-medium leading-[22px] text-[#0d0d0d] dark:text-[#e5e5e5] text-[15px] sm:text-[16px] truncate"
                  data-node-id="2001:33036"
                >
                  {chatTitle}
                </h1>
              )}
            </div>

            <div className="flex gap-[14px] items-center relative shrink-0">
              {activeChatId && (
                <>
                  <button
                    type="button"
                    onClick={() => {
                      const conv = chatConversations.find((c) => c.conversation_id === activeChatId);
                      if (!conv) return;
                      const persisted = messages.map((m) => ({
                        message_id: m.id,
                        conversation_id: activeChatId,
                        role: m.role,
                        content: m.content,
                        model: m.model ?? null,
                        sources: m.sources ?? null,
                        rag_used: m.ragUsed ?? null,
                        web_search_used: m.webSearch ?? null,
                        rating: m.rating ?? null,
                        created_at: conv.updated_at,
                      }));
                      const json = serializeConversationToJson(conv, persisted);
                      downloadConversation(
                        json,
                        sanitizeConversationFilename(conv.title, "json"),
                        "application/json;charset=utf-8",
                      );
                    }}
                    title="Export conversation as JSON"
                    className="hidden sm:inline-flex h-7 items-center px-2.5 rounded-full border border-[#e5e7eb] dark:border-[#2a2d36] text-[12px] font-medium text-[#6b7280] dark:text-[#9ca3af] hover:bg-[#f5f5f5] dark:hover:bg-[#1f242d] hover:text-[#0d0d0d] dark:hover:text-white cursor-pointer"
                  >
                    Export JSON
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      const conv = chatConversations.find((c) => c.conversation_id === activeChatId);
                      if (!conv) return;
                      const persisted = messages.map((m) => ({
                        message_id: m.id,
                        conversation_id: activeChatId,
                        role: m.role,
                        content: m.content,
                        model: m.model ?? null,
                        sources: m.sources ?? null,
                        rag_used: m.ragUsed ?? null,
                        web_search_used: m.webSearch ?? null,
                        rating: m.rating ?? null,
                        created_at: conv.updated_at,
                      }));
                      const md = serializeConversationToMarkdown(conv, persisted);
                      downloadConversation(
                        md,
                        sanitizeConversationFilename(conv.title, "md"),
                        "text/markdown;charset=utf-8",
                      );
                    }}
                    title="Export conversation as Markdown"
                    className="hidden sm:inline-flex h-7 items-center px-2.5 rounded-full border border-[#e5e7eb] dark:border-[#2a2d36] text-[12px] font-medium text-[#6b7280] dark:text-[#9ca3af] hover:bg-[#f5f5f5] dark:hover:bg-[#1f242d] hover:text-[#0d0d0d] dark:hover:text-white cursor-pointer"
                  >
                    Export MD
                  </button>
                </>
              )}
              <button
                type="button"
                onClick={() => setShortcutsHelpOpen(true)}
                title="Keyboard shortcuts (Ctrl+Alt+/)"
                className="flex h-7 w-7 items-center justify-center rounded-full border border-[#e5e7eb] dark:border-[#2a2d36] text-[12px] font-medium text-[#6b7280] dark:text-[#9ca3af] hover:bg-[#f5f5f5] dark:hover:bg-[#1f242d] hover:text-[#0d0d0d] dark:hover:text-white cursor-pointer"
              >
                ?
              </button>
              {messages.length === 0 && (
                <div
                  className="flex gap-[14px] items-center relative shrink-0"
                  data-node-id="2001:33037"
                  data-name="Inner/Wrapper"
                >
              {messages.length === 0 && !activeDocument && (
                <ProfileDropdown
                  align="end"
                  onOpenSettings={() => setShowSettings(true)}
                  onLogout={() => {
                    setShowSettings(false);
                    setChatConversations([]);
                    setActiveChatId(null);
                    setSelectedRecent(null);
                    setMessages([]);
                    setChatTitle("New Chat");
                    setAuthView("signin");
                    setAuthState("unauthenticated");
                    void logoutAccount().catch(() => {});
                  }}
                  trigger={
                    <button type="button" className="rounded-full cursor-pointer">
                      <Avatar size="lg" className="cursor-pointer">
                        <AvatarImage
                          src="https://cdn.21st.dev/assets/mirror/03/03a7fd80e48b0c266374a64bc634dbbb85582fd0dd77c1a27ecff4bb5406ff81.png"
                          alt="User"
                        />
                        <AvatarFallback>U</AvatarFallback>
                      </Avatar>
                    </button>
                  }
                />
              )}
            </div>
            )}
            </div>
          </div>

        </header>
        )}

        {/* Center Content: Settings, Tools, Empty State, or Active Chat */}
        {showSettings ? (
          <div className="relative z-10 w-full flex-1 overflow-hidden flex">
            <Suspense fallback={null}>
              <SettingsPage
          userName={authUserName}
          onUserNameChange={setAuthUserName}
          showTimestamps={showTimestamps}
          onShowTimestampsChange={setShowTimestamps}
          reduceMotion={reduceMotion}
          onReduceMotionChange={setReduceMotion}
          compactSidebar={compactSidebar}
          onCompactSidebarChange={setCompactSidebar}
          showSidebarLabels={showSidebarLabels}
          onShowSidebarLabelsChange={setShowSidebarLabels}
          showCitations={showCitations}
          onShowCitationsChange={setShowCitations}
          followUps={followUps}
          onFollowUpsChange={setFollowUps}
          onClose={() => setShowSettings(false)}
        />
            </Suspense>
          </div>
        ) : activeNav === "tools" ? (
          <div className="relative z-10 w-full flex-1 overflow-hidden flex">
            <Suspense fallback={null}>
              <ToolsPage />
            </Suspense>
          </div>
        ) : selectedProjectName ? (
          <div className="relative z-10 w-full flex-1 overflow-hidden flex">
            <Suspense fallback={null}>
              <ProjectDetailsPage
              projectName={selectedProjectName}
              onBack={() => setSelectedProjectName(null)}
              onStartConversation={(val, model) => {
                setChatTitle(selectedProjectName);
                setSelectedProjectName(null);
                setMessages([
                  { id: `user-${Date.now()}`, role: "user", content: val },
                  {
                    id: `assistant-${Date.now() + 1}`,
                    role: "assistant",
                    content: `Started conversation in ${selectedProjectName} using ${model}.`,
                    model,
                  },
                ]);
              }}
            />
            </Suspense>
          </div>
        ) : (
        <div
          className="flex flex-col gap-2 items-center justify-between relative z-10 w-full flex-1 min-h-0 overflow-hidden pt-0 pb-1.5"
          data-node-id="2001:30107"
          data-name="Chat/Welcome + Input Group"
        >
          {messages.length === 0 ? (
            <>
              {/* Greeting */}
              <div
                className="flex-1 flex flex-col items-center justify-center relative shrink-0 px-[12px]"
                data-node-id="2001:30110"
                data-name="Chat/Welcome Illustration"
              >
                <div
                  className="flex flex-col gap-[6px] items-center relative shrink-0"
                  data-node-id="2001:30111"
                  data-name="Chat/AI Avatar + Greeting"
                >
                  <h2
                    className="font-['Manrope:Bold'] font-bold text-[#0d0d0d] text-[34px] sm:text-[48px] leading-[42px] sm:leading-[57px] text-center max-w-[510px]"
                    data-node-id="2001:30112"
                  >
                    How can I help?
                  </h2>
                  <p
                    className="font-['Manrope:SemiBold'] font-semibold text-[#8a8a8a] text-[16px] sm:text-[20px] leading-[22px] sm:leading-[25px] text-center"
                    data-node-id="2001:30113"
                  >
                    Ask a question or choose a prompt below.
                  </p>
                </div>
              </div>
            </>
          ) : (
            /* Active Conversation View (splits when a document is previewed) */
            <div
              className={`flex-1 w-full min-h-0 flex ${
                activeDocument
                  ? "max-w-full flex-col lg:flex-row items-stretch gap-0"
                  : "max-w-full flex-col gap-4"
              }`}
            >
              {!(activeDocument && isDocExpanded) && (
              <div
                className={`relative flex flex-col min-h-0 ${
                  activeDocument
                    ? "w-full lg:w-[46%] lg:max-w-[560px] shrink-0 bg-[#f5f5f5] dark:bg-[#0b0b0d] rounded-none border-b lg:border-b-0 lg:border-r border-[#e5e5e5] dark:border-[#262626] shadow-none p-4 gap-3"
                    : "w-full flex-1 min-h-0"
                }`}
              >
                <div
                  ref={chatScrollRef}
                  onScroll={(e) => {
                    const el = e.currentTarget;
                    const distFromBottom = el.scrollHeight - el.scrollTop - el.clientHeight;
                    setShowScrollDown(distFromBottom > 120);
                  }}
                  className="flex flex-col gap-[16px] flex-1 min-h-0 overflow-y-auto auto-hide-scrollbar px-2 sm:px-4 pt-1 pb-4"
                >
                {messages.map((msg) => (
                  <div
                    key={msg.id}
                    className={`flex gap-[12px] ${
                      msg.role === "user" ? "justify-end" : "justify-start"
                    }`}
                  >
                    {msg.role === "assistant" && (
                      <div className="relative shrink-0 size-[32px] mt-[2px] rounded-full overflow-hidden">
                        <img
                          alt=""
                          className="size-full object-cover rounded-full"
                          src={ASSETS.widgetAppIcon}
                        />
                      </div>
                    )}
                    {msg.imageSrc ? (
                      <div className="flex flex-col gap-2">
                        <span className="text-[12px] font-medium text-[#6b7280]">
                          {msg.role === "assistant" ? (
                            <MarkdownRenderer content={msg.content} />
                          ) : (
                            msg.content
                          )}
                        </span>
                        <button
                          type="button"
                          onClick={() => setViewerImage(msg.imageSrc ?? null)}
                          className="cursor-pointer text-left focus:outline-none"
                        >
                          <GridReveal src={msg.imageSrc} alt={msg.content} />
                        </button>
                      </div>
                    ) : msg.role === "assistant" && msg.document ? (
                      <div className="flex flex-col gap-2.5 max-w-[92%] w-full">
                        <div className="flex items-center gap-1.5 text-[12px] font-medium text-[#6b7280] dark:text-[#a3a3a3]">
                          <span className="font-semibold text-[#0d0d0d] dark:text-white">Agentra</span>
                          <span>·</span>
                          <span>Main Agent</span>
                        </div>

                        {msg.reasoningSteps && msg.reasoningSteps.length > 0 && (
                          <div className="flex flex-col gap-1 text-[12px] text-[#8a8a8a]">
                            {msg.reasoningSteps.map((step, sIdx) => (
                              <div key={sIdx} className="flex items-center gap-1.5">
                                {sIdx === 0 ? (
                                  <Clock className="size-3.5 text-[#8a8a8a]" />
                                ) : (
                                  <Lightbulb className="size-3.5 text-[#8a8a8a]" />
                                )}
                                <span>{step}</span>
                                <ChevronRight className="size-3 text-[#b0b0b0]" />
                              </div>
                            ))}
                          </div>
                        )}

                        <p className="font-['Manrope:Regular'] text-[14px] leading-[21px] text-[#0d0d0d] dark:text-[#e5e5e5] whitespace-pre-wrap">
                          {msg.role === "assistant" ? (
                            <MarkdownRenderer content={msg.content} />
                          ) : (
                            msg.content
                          )}
                        </p>

                        {/* Clickable Document Card */}
                        <button
                          type="button"
                          onClick={() => setActiveDocument(msg.document ?? null)}
                          className={`flex items-center justify-between gap-3 p-3.5 rounded-[14px] border text-left transition-all cursor-pointer group ${
                            activeDocument?.id === msg.document.id
                              ? "border-[#0d0d0d] dark:border-[#525252] bg-[#f9f9f9] dark:bg-[#1f1f1f]"
                              : "border-[#e5e5e5] dark:border-[#2e2e2e] bg-white dark:bg-[#1a1a1a]"
                          }`}
                        >
                          <div className="flex items-center gap-3 min-w-0">
                            <div className="size-10 rounded-[10px] bg-[#f5f5f5] dark:bg-[#262626] border border-[#ebebeb] dark:border-[#333] flex items-center justify-center shrink-0 text-[#555] dark:text-[#d4d4d4]">
                              <FileText className="size-5" />
                            </div>
                            <div className="min-w-0">
                              <div className="font-['Manrope:SemiBold'] font-semibold text-[13.5px] text-[#0d0d0d] dark:text-white truncate">
                                {msg.document.filename}
                              </div>
                              <div className="text-[11.5px] text-[#8a8a8a] dark:text-[#a3a3a3]">
                                {msg.document.sizeLabel}
                              </div>
                            </div>
                          </div>
                          <ArrowUpRight className="size-4 text-[#8a8a8a] group-hover:text-[#0d0d0d] dark:group-hover:text-white shrink-0 transition-colors" />
                        </button>

                        {/* Action Bar */}
                        <AssistantActionBar
                          disabled={chatStatus === "sending" || chatStatus === "receiving"}
                          onFeedback={async (type) => {
                            if (!activeChatId || msg.id.startsWith("assistant-")) return;
                            const next = type === "good" ? "up" : "down";
                            await updateMessageFeedback(activeChatId, msg.id, next);
                            setMessages((prev) =>
                              prev.map((m) => (m.id === msg.id ? { ...m, rating: next } : m))
                            );
                          }}
                          onCopy={() => navigator.clipboard?.writeText(msg.content || "")}
                          onShare={() => navigator.clipboard?.writeText(window.location.href)}
                          onRegenerate={() => {
                            if (chatStatus === "sending" || chatStatus === "receiving") return;
                            const msgIdx = messages.findIndex((m) => m.id === msg.id);
                            if (msgIdx === -1) return;
                            let userIdx = -1;
                            for (let j = msgIdx - 1; j >= 0; j--) {
                              if (messages[j].role === "user") {
                                userIdx = j;
                                break;
                              }
                            }
                            if (userIdx === -1) return;
                            const targetPrompt = messages[userIdx].content;
                            const priorHistory = messages
                              .slice(0, userIdx)
                              .map((m) => ({ role: m.role, content: m.content }));
                            setMessages((prev) => prev.slice(0, userIdx + 1));
                            void runChatTurn({
                              convId: activeChatId,
                              prompt: targetPrompt,
                              history: priorHistory,
                              model: msg.model,
                            });
                          }}
                        />
                      </div>
                    ) : (
                      <div className={`flex flex-col gap-1.5 max-w-[92%] ${msg.role === "user" ? "items-end group" : ""}`}>
                        <div
                          className={`rounded-[18px] px-[16px] py-[11px] text-[14.5px] leading-[1.6] whitespace-pre-wrap ${
                            msg.role === "user"
                              ? "bg-[#e9e7df] text-[#141413] dark:bg-[#242429] dark:text-[#f5f5f5]"
                              : "bg-transparent text-[#141413] dark:text-[#ececec] px-0 py-1"
                          }`}
                        >
                          {msg.role === "assistant" ? (
                            <StreamingText
                              content={msg.content}
                              isStreaming={
                                chatStatus === "receiving" &&
                                msg.id === messages[messages.length - 1]?.id
                              }
                              animateOnMount={
                                msg.id === messages[messages.length - 1]?.id &&
                                msg.id.startsWith("assistant-")
                              }
                            />
                          ) : (
                            msg.content
                          )}
                        </div>

                        {msg.role === "assistant" &&
                          !(
                            chatStatus === "receiving" &&
                            msg.id === messages[messages.length - 1]?.id
                          ) && (
                            <div className="flex items-center gap-2">
                              <MessageActions
                              content={msg.content}
                              initialRating={msg.rating ?? null}
                              onRate={async (next) => {
                                if (!activeChatId || msg.id.startsWith("assistant-")) return;
                                await updateMessageFeedback(activeChatId, msg.id, next);
                                setMessages((prev) =>
                                  prev.map((m) => (m.id === msg.id ? { ...m, rating: next } : m))
                                );
                              }}
                              onRegenerate={() => {
                                if (chatStatus === "sending" || chatStatus === "receiving") return;
                                const msgIdx = messages.findIndex((m) => m.id === msg.id);
                                if (msgIdx === -1) return;
                                let userIdx = -1;
                                for (let j = msgIdx - 1; j >= 0; j--) {
                                  if (messages[j].role === "user") {
                                    userIdx = j;
                                    break;
                                  }
                                }
                                if (userIdx === -1) return;
                                const targetPrompt = messages[userIdx].content;
                                const priorHistory = messages
                                  .slice(0, userIdx)
                                  .map((m) => ({ role: m.role, content: m.content }));
                                setMessages((prev) => prev.slice(0, userIdx + 1));
                                void runChatTurn({
                                  convId: activeChatId,
                                  prompt: targetPrompt,
                                  history: priorHistory,
                                  model: msg.model,
                                });
                              }}
                            />
                              {showTimestamps && formatMessageTime(msg.createdAt) && (
                                <span className="text-[11px] tabular-nums text-[#9ca3af] dark:text-white/40 select-none pt-1">
                                  {formatMessageTime(msg.createdAt)}
                                </span>
                              )}
                            </div>
                          )}

                        {msg.role === "user" && (
                          <div className="flex items-center justify-end gap-2 pr-1">
                            {showTimestamps && formatMessageTime(msg.createdAt) && (
                              <span className="text-[11px] tabular-nums text-[#9ca3af] dark:text-white/40 select-none">
                                {formatMessageTime(msg.createdAt)}
                              </span>
                            )}
                            <div className="flex items-center gap-1 text-[#8a8a8a] opacity-100 sm:opacity-0 sm:group-hover:opacity-100 sm:focus-within:opacity-100 transition-opacity">
                            <button
                              type="button"
                              title="Retry"
                              aria-label="Retry prompt"
                              onClick={() => {
                                if (chatStatus === "sending" || chatStatus === "receiving") return;
                                const idx = messages.findIndex((m) => m.id === msg.id);
                                const priorHistory = (idx !== -1 ? messages.slice(0, idx) : []).map(
                                  (m) => ({ role: m.role, content: m.content })
                                );
                                setMessages((prev) => {
                                  const pos = prev.findIndex((m) => m.id === msg.id);
                                  return pos !== -1 ? prev.slice(0, pos + 1) : prev;
                                });
                                void runChatTurn({
                                  convId: activeChatId,
                                  prompt: msg.content,
                                  history: priorHistory,
                                });
                              }}
                              className="p-1.5 rounded-full hover:bg-black/5 dark:hover:bg-white/10 hover:text-[#0d0d0d] dark:hover:text-white transition-colors cursor-pointer"
                            >
                              <RefreshCw className="size-3.5" />
                            </button>
                            <button
                              type="button"
                              title="Copy"
                              aria-label="Copy prompt"
                              onClick={() => navigator.clipboard?.writeText(msg.content)}
                              className="p-1.5 rounded-full hover:bg-black/5 dark:hover:bg-white/10 hover:text-[#0d0d0d] dark:hover:text-white transition-colors cursor-pointer"
                            >
                              <Copy className="size-3.5" />
                            </button>
                            <button
                              type="button"
                              title="Edit"
                              aria-label="Edit prompt"
                              onClick={() => {
                                setIsEditingPrompt(true);
                                setEditingMessageId(msg.id);
                                setInputValue(msg.content);
                              }}
                              className="p-1.5 rounded-full hover:bg-black/5 dark:hover:bg-white/10 hover:text-[#0d0d0d] dark:hover:text-white transition-colors cursor-pointer"
                            >
                              <Pencil className="size-3.5" />
                            </button>
                            </div>
                          </div>
                        )}

                        {msg.webSearchError && (
                          <div className="rounded-[10px] border border-amber-500/30 bg-amber-500/10 px-3 py-1.5 text-[12px] text-amber-700 dark:text-amber-300">
                            Web search unavailable: {msg.webSearchError}
                          </div>
                        )}

                        {showCitations && (
                          <SourcesPanel
                            sources={msg.sources}
                            ragUsed={msg.ragUsed}
                            ragError={msg.ragError}
                          />
                        )}

                        {followUps &&
                          msg.id === messages[messages.length - 1]?.id &&
                          chatStatus !== "sending" &&
                          chatStatus !== "receiving" &&
                          (() => {
                            const followUpList = generateFollowUpSuggestions({
                              content: msg.content,
                              ragUsed: msg.ragUsed,
                              sources: msg.sources,
                            });
                            if (followUpList.length === 0) return null;
                            return (
                              <div className="flex flex-wrap gap-2 pt-2" aria-label="Suggested follow-ups">
                                {followUpList.map((suggestion) => (
                                  <button
                                    key={suggestion}
                                    type="button"
                                    onClick={() => setInputValue(suggestion)}
                                    className="rounded-lg border border-black/[0.08] dark:border-white/[0.1] bg-black/[0.02] dark:bg-white/[0.04] px-3 py-1.5 text-[12px] font-medium text-[#374151] dark:text-[#d4d4d8] hover:bg-black/[0.06] dark:hover:bg-white/[0.08] hover:text-[#0d0d0d] dark:hover:text-white transition-colors cursor-pointer text-left"
                                  >
                                    {suggestion}
                                  </button>
                                ))}
                              </div>
                            );
                          })()}

                        {msg.editProposals && msg.editProposals.length > 0 && (
                          <div className="rounded-[12px] border border-[#e5e5e5] dark:border-[#2e2e36] bg-white dark:bg-[#16161a] p-3 space-y-2.5 text-[12.5px]">
                            {msg.editProposals.map((prop) => (
                              <div key={prop.path} className="space-y-1">
                                <div className="font-semibold text-[#0d0d0d] dark:text-white flex items-center justify-between">
                                  <span>{prop.path}</span>
                                  <span className="text-[11px] font-normal text-[#6b7280] dark:text-[#a3a3a3]">
                                    {prop.summary}
                                  </span>
                                </div>
                                <pre className="overflow-x-auto rounded-[8px] bg-[#f8f8f8] dark:bg-[#0b0b0d] p-2.5 text-[11.5px] leading-[1.45] font-mono text-[#1a1a1a] dark:text-[#d4d4d4] border border-[#ebebeb] dark:border-[#262626]">
                                  {prop.diff || "(No diff)"}
                                </pre>
                              </div>
                            ))}

                            {msg.editError && (
                              <p className="text-[12px] text-red-500">{msg.editError}</p>
                            )}

                            <div className="flex items-center gap-2 pt-1">
                              {(!msg.editStatus || msg.editStatus === "pending" || msg.editStatus === "error") && (
                                <>
                                  <button
                                    type="button"
                                    onClick={() => {
                                      const pid = msg.editProposals![0].project_id;
                                      if (selectedProjectId && selectedProjectId !== pid) {
                                        setMessages((prev) =>
                                          prev.map((m) =>
                                            m.id === msg.id
                                              ? {
                                                  ...m,
                                                  editStatus: "error",
                                                  editError: "Selected project changed; cannot apply stale proposal.",
                                                }
                                              : m
                                          )
                                        );
                                        return;
                                      }
                                      setMessages((prev) =>
                                        prev.map((m) =>
                                          m.id === msg.id ? { ...m, editStatus: "applying", editError: undefined } : m
                                        )
                                      );
                                      void (async () => {
                                        try {
                                          const res = await applyCodexEdit(
                                            pid,
                                            msg.editProposals!.map((p) => ({
                                              path: p.path,
                                              original_hash: p.original_hash,
                                              proposed_content: p.proposed_content,
                                            }))
                                          );
                                          if (res.failed.length > 0) {
                                            setMessages((prev) =>
                                              prev.map((m) =>
                                                m.id === msg.id
                                                  ? {
                                                      ...m,
                                                      editStatus: "error",
                                                      editError: `Failed to apply: ${res.failed.join(", ")}`,
                                                    }
                                                  : m
                                              )
                                            );
                                          } else {
                                            setMessages((prev) =>
                                              prev.map((m) =>
                                                m.id === msg.id ? { ...m, editStatus: "applied" } : m
                                              )
                                            );
                                          }
                                        } catch (err) {
                                          setMessages((prev) =>
                                            prev.map((m) =>
                                              m.id === msg.id
                                                ? {
                                                    ...m,
                                                    editStatus: "error",
                                                    editError: err instanceof Error ? err.message : "Failed to apply edits.",
                                                  }
                                                : m
                                            )
                                          );
                                        }
                                      })();
                                    }}
                                    className="px-3 py-1 rounded-full bg-[#0d0d0d] dark:bg-white text-white dark:text-[#0d0d0d] text-[12px] font-medium cursor-pointer"
                                  >
                                    Approve
                                  </button>
                                  <button
                                    type="button"
                                    onClick={() =>
                                      setMessages((prev) =>
                                        prev.map((m) =>
                                          m.id === msg.id ? { ...m, editStatus: "rejected" } : m
                                        )
                                      )
                                    }
                                    className="px-3 py-1 rounded-full border border-[#d4d4d4] dark:border-[#333] text-[#333] dark:text-[#d4d4d4] text-[12px] font-medium cursor-pointer"
                                  >
                                    Reject
                                  </button>
                                </>
                              )}
                              {msg.editStatus === "applying" && (
                                <span className="text-[12px] text-[#6b7280]">Applying changes...</span>
                              )}
                              {msg.editStatus === "applied" && (
                                <span className="text-[12px] text-emerald-600 dark:text-emerald-400 font-medium">
                                  Changes applied
                                </span>
                              )}
                              {msg.editStatus === "rejected" && (
                                <span className="text-[12px] text-[#6b7280] font-medium">
                                  Changes rejected
                                </span>
                              )}
                            </div>
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                ))}
                {chatStatus === "sending" && (
                  <div className="flex gap-[12px] justify-start items-center">
                    <div className="relative shrink-0 size-[32px] rounded-full overflow-hidden">
                      <img
                        alt=""
                        className="size-full object-cover rounded-full"
                        src={ASSETS.widgetAppIcon}
                      />
                    </div>
                    <ThinkingIndicator
                      label={
                        messages[messages.length - 1]?.webSearch && ragMode !== "off"
                          ? "Searching the web & local context"
                          : messages[messages.length - 1]?.webSearch
                            ? "Searching the web & thinking"
                            : ragMode !== "off"
                              ? "Searching context & thinking"
                              : "Thinking"
                      }
                    />
                  </div>
                )}
                </div>

                {showScrollDown && (
                  <button
                    type="button"
                    aria-label="Scroll to bottom"
                    title="Scroll to bottom"
                    onClick={() => {
                      const el = chatScrollRef.current;
                      if (el) {
                        el.scrollTo({ top: el.scrollHeight, behavior: "smooth" });
                      }
                    }}
                    className="absolute bottom-3 left-1/2 -translate-x-1/2 z-20 grid size-8 place-items-center rounded-full border border-black/10 dark:border-white/15 bg-white/95 dark:bg-[#1e1e24]/95 text-[#0d0d0d] dark:text-white shadow-md hover:bg-white dark:hover:bg-[#2a2a32] transition-all cursor-pointer"
                  >
                    <ArrowDown className="size-4" />
                  </button>
                )}

                {activeDocument && (
                  <div className="shrink-0 pt-2">
                    {editingMessageId && (
                      <div className="mb-1.5 flex items-center justify-between px-3 py-1 rounded-lg bg-black/5 dark:bg-white/5 text-[12px] text-[#6b7280] dark:text-white/65">
                        <span>Editing message</span>
                        <button
                          type="button"
                          onClick={() => {
                            setEditingMessageId(null);
                            setIsEditingPrompt(false);
                            setInputValue("");
                            setComposerClearSignal((n) => n + 1);
                          }}
                          className="font-medium text-[#0d0d0d] dark:text-white hover:underline cursor-pointer"
                        >
                          Cancel edit
                        </button>
                      </div>
                    )}
                    {editingMessageId && (
                <div className="w-full max-w-3xl mb-1.5 flex items-center justify-between px-3 py-1 rounded-lg bg-black/5 dark:bg-white/5 text-[12px] text-[#6b7280] dark:text-white/65">
                  <span>Editing message</span>
                  <button
                    type="button"
                    onClick={() => {
                      setEditingMessageId(null);
                      setIsEditingPrompt(false);
                      setInputValue("");
                      setComposerClearSignal((n) => n + 1);
                    }}
                    className="font-medium text-[#0d0d0d] dark:text-white hover:underline cursor-pointer"
                  >
                    Cancel edit
                  </button>
                </div>
              )}
              <LiquidInputErrorBoundary>
                      <LiquidMultimodalInput
                      isGenerating={chatStatus === "sending" || chatStatus === "receiving"}
                      onStop={handleStopGeneration}
                      ragMode={ragMode}
                      onRagModeChange={setRagMode}
                      ragDocumentId={ragDocumentId}
                      onRagDocumentIdChange={setRagDocumentId}
                      ragProjectId={ragProjectId}
                      onRagProjectIdChange={setRagProjectId}
                      ragDocuments={ragDocuments}
                      ragProjects={ragProjects}
                      onUploadRagDocument={handleUploadRagDocument}
                      onIndexRagProject={handleIndexRagProject}
                      onDeleteRagDocument={handleDeleteRagDocument}
                      externalValue={inputValue}
                      onExternalValueConsumed={() => setInputValue("")}
                      clearSignal={composerClearSignal}
                      onSubmit={(val, model, opts) => {
                        setIsEditingPrompt(false);
                        if (chatStatus === "sending" || chatStatus === "receiving") return;
                        const trimmed = val.trim();
                        if (!trimmed && opts.files.length === 0) return;

                        const userText = opts.files.length
                          ? `${val ? val + "\n" : ""}[Attached: ${opts.files.map((f) => f.name).join(", ")}]`
                          : val;

                        if (editingMessageId) {
                          const editIdx = messages.findIndex((m) => m.id === editingMessageId);
                          if (editIdx !== -1) {
                            const priorHistory = messages.slice(0, editIdx).map((m) => ({
                              role: m.role,
                              content: m.content,
                            }));
                            void (async () => {
                              if (activeChatId && !editingMessageId.startsWith("user-")) {
                                try {
                                  await editConversationMessage(activeChatId, editingMessageId, userText);
                                } catch (err: unknown) {
                                  setChatError(
                                    err instanceof Error ? err.message : "Failed to edit message."
                                  );
                                  return;
                                }
                              }
                              setEditingMessageId(null);
                              setIsEditingPrompt(false);
                              setMessages((prev) =>
                                prev.slice(0, editIdx + 1).map((m, i) =>
                                  i === editIdx
                                    ? { ...m, content: userText, webSearch: Boolean(opts.webSearch) }
                                    : m
                                )
                              );
                              void runChatTurn({
                                convId: activeChatId,
                                prompt: userText,
                                history: priorHistory,
                                model,
                                webSearch: opts.webSearch,
                              });
                            })();
                            return;
                          }
                          setEditingMessageId(null);
                        }
                        const history = messages.map((m) => ({
                          role: m.role,
                          content: m.content,
                        }));

                        setMessages((prev) => {
                          const lastUserIdx = [...prev].reverse().findIndex((m) => m.role === "user");
                          if (lastUserIdx !== -1) {
                            const idx = prev.length - 1 - lastUserIdx;
                            if (prev[idx].content.trim() === userText.trim()) {
                              return prev.slice(0, idx + 1).map((m, i) =>
                                i === idx ? { ...m, webSearch: Boolean(opts.webSearch) } : m
                              );
                            }
                          }
                          return [
                            ...prev,
                            {
                              id: `user-${Date.now()}`,
                              role: "user",
                              content: userText,
                              webSearch: Boolean(opts.webSearch),
                              createdAt: new Date().toISOString(),
                            },
                          ];
                        });
                        setChatError(null);
                        setChatStatus("sending");

                        void (async () => {
                          try {
                            let convId = activeChatId;
                            if (!convId) {
                              const initialTitle = userText.slice(0, 48) || "New Chat";
                              const created = await createConversation({
                                title: initialTitle,
                                mode: "chat",
                              });
                              convId = created.conversation_id;
                              setActiveChatId(convId);
                              setSelectedRecent(convId);
                              setChatTitle(created.title);
                              setChatConversations((prev) => [created, ...prev]);
                            } else {
                              const currentConv = chatConversations.find(
                                (c) => c.conversation_id === convId
                              );
                              if (currentConv && currentConv.title === "New Chat") {
                                const newTitle = userText.slice(0, 48) || "New Chat";
                                void updateBackendConversation(convId, { title: newTitle })
                                  .then((updated) => {
                                    setChatTitle(updated.title);
                                    setChatConversations((prev) =>
                                      prev.map((c) =>
                                        c.conversation_id === updated.conversation_id ? updated : c
                                      )
                                    );
                                  })
                                  .catch(() => {});
                              }
                            }

                            await saveConversationMessage(convId, {
                              role: "user",
                              content: userText,
                            });

                            await runChatTurn({
                              convId,
                              prompt: userText,
                              history,
                              model,
                              webSearch: opts.webSearch,
                            });
                          } catch (err) {
                            const raw =
                              err instanceof Error ? err.message : "Failed to reach backend.";
                            const friendly =
                              raw === "Failed to fetch"
                                ? "Backend offline or unreachable at http://127.0.0.1:8000."
                                : raw;
                            setChatError(friendly);
                            setChatStatus("error");
                          }
                        })();
                      }}
                      />
                    </LiquidInputErrorBoundary>
                  </div>
                )}
              </div>
              )}

              {activeDocument && (
                <div className="flex-1 min-w-0 h-full">
                  <Suspense fallback={null}>
                    <DocumentPreview
                      doc={activeDocument}
                      isExpanded={isDocExpanded}
                      onToggleExpand={() => setIsDocExpanded((v) => !v)}
                      onClose={() => {
                        setActiveDocument(null);
                        setIsDocExpanded(false);
                      }}
                      onAskToEdit={(selected) =>
                        setInputValue(`Edit this section: "${selected}"`)
                      }
                    />
                  </Suspense>
                </div>
              )}
            </div>
          )}

          {/* Codex Test Runner Bar */}
          {(appMode as string) === "codex" && selectedProjectId && testDiscovery && (
            <div className="w-full max-w-[960px] rounded-[12px] border border-[#e5e5e5] dark:border-[#262626] bg-white dark:bg-[#141418] px-3 py-2 text-[12.5px] space-y-1.5">
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-2 text-[#555] dark:text-[#a3a3a3]">
                  <span className="font-semibold text-[#0d0d0d] dark:text-white">
                    Tests ({testDiscovery.framework})
                  </span>
                  {testDiscovery.command.length > 0 && (
                    <code className="px-1.5 py-0.5 rounded bg-[#f5f5f5] dark:bg-[#1f1f24] text-[11.5px]">
                      {testDiscovery.command.join(" ")}
                    </code>
                  )}
                </div>
                {testDiscovery.command.length > 0 && (
                  <button
                    type="button"
                    disabled={testRunning}
                    onClick={() => {
                      if (testRunning || !selectedProjectId) return;
                      setTestRunning(true);
                      void (async () => {
                        try {
                          const res = await runCodexTests(selectedProjectId, testDiscovery.command);
                          setTestRunResult(res);
                        } catch (err) {
                          setTestRunResult({
                            project_id: selectedProjectId,
                            command: testDiscovery.command,
                            working_dir: ".",
                            exit_code: -1,
                            duration_seconds: 0,
                            status: "error",
                            output: "",
                            error: err instanceof Error ? err.message : "Failed to run tests.",
                          });
                        } finally {
                          setTestRunning(false);
                        }
                      })();
                    }}
                    className="px-3 py-1 rounded-full bg-[#0d0d0d] dark:bg-white text-white dark:text-[#0d0d0d] text-[12px] font-medium disabled:opacity-50 cursor-pointer"
                  >
                    {testRunning ? "Running..." : "Run Tests"}
                  </button>
                )}
              </div>
              {testRunResult && (
                <div className="pt-1 border-t border-[#f0f0f0] dark:border-[#262626] space-y-1">
                  <div className="flex items-center gap-3 text-[11.5px]">
                    <span
                      className={
                        testRunResult.status === "passed"
                          ? "text-emerald-600 dark:text-emerald-400 font-semibold"
                          : "text-red-500 font-semibold"
                      }
                    >
                      {testRunResult.status.toUpperCase()} (exit {testRunResult.exit_code})
                    </span>
                    <span className="text-[#8a8a8a]">{testRunResult.duration_seconds}s</span>
                  </div>
                  {(testRunResult.error || testRunResult.output) && (
                    <pre className="max-h-[140px] overflow-auto rounded bg-[#f8f8f8] dark:bg-[#0b0b0d] p-2 text-[11px] font-mono text-[#1a1a1a] dark:text-[#d4d4d4]">
                      {testRunResult.error || testRunResult.output}
                    </pre>
                  )}
                </div>
              )}
            </div>
          )}

          {chatError && (
            <div className="w-full max-w-[960px] px-3 py-2 rounded-[10px] bg-red-500/10 border border-red-500/30 text-red-600 dark:text-red-400 text-[13px]">
              {chatError}
            </div>
          )}

          {/* Chat Input Box (hidden here when split-screen document preview is open, since it's inside the left panel) */}
          {!activeDocument && (
            <div className="shrink-0 w-full flex flex-col items-center gap-2">
              {editingMessageId && (
                <div className="w-full max-w-3xl mb-1.5 flex items-center justify-between px-3 py-1 rounded-lg bg-black/5 dark:bg-white/5 text-[12px] text-[#6b7280] dark:text-white/65">
                  <span>Editing message</span>
                  <button
                    type="button"
                    onClick={() => {
                      setEditingMessageId(null);
                      setIsEditingPrompt(false);
                      setInputValue("");
                      setComposerClearSignal((n) => n + 1);
                    }}
                    className="font-medium text-[#0d0d0d] dark:text-white hover:underline cursor-pointer"
                  >
                    Cancel edit
                  </button>
                </div>
              )}
              <LiquidInputErrorBoundary>
                <LiquidMultimodalInput
            isGenerating={chatStatus === "sending" || chatStatus === "receiving"}
            onStop={handleStopGeneration}
            ragMode={ragMode}
            onRagModeChange={setRagMode}
            ragDocumentId={ragDocumentId}
            onRagDocumentIdChange={setRagDocumentId}
            ragProjectId={ragProjectId}
            onRagProjectIdChange={setRagProjectId}
            ragDocuments={ragDocuments}
            ragProjects={ragProjects}
            onUploadRagDocument={handleUploadRagDocument}
                      onIndexRagProject={handleIndexRagProject}
            onDeleteRagDocument={handleDeleteRagDocument}
            externalValue={inputValue}
            onExternalValueConsumed={() => setInputValue("")}
            clearSignal={composerClearSignal}
            onSubmit={(val, model, opts) => {
              setIsEditingPrompt(false);
              if (chatStatus === "sending" || chatStatus === "receiving") return;
              const trimmed = val.trim();
              if (!trimmed && opts.files.length === 0) return;

              const userText = opts.files.length
                ? `${val ? val + "\n" : ""}[Attached: ${opts.files.map((f) => f.name).join(", ")}]`
                : val;

              if (editingMessageId) {
                const editIdx = messages.findIndex((m) => m.id === editingMessageId);
                if (editIdx !== -1) {
                  const priorHistory = messages.slice(0, editIdx).map((m) => ({
                    role: m.role,
                    content: m.content,
                  }));
                  void (async () => {
                    if (activeChatId && !editingMessageId.startsWith("user-")) {
                      try {
                        await editConversationMessage(activeChatId, editingMessageId, userText);
                      } catch (err: unknown) {
                        setChatError(
                          err instanceof Error ? err.message : "Failed to edit message."
                        );
                        return;
                      }
                    }
                    setEditingMessageId(null);
                    setIsEditingPrompt(false);
                    setMessages((prev) =>
                      prev.slice(0, editIdx + 1).map((m, i) =>
                        i === editIdx
                          ? { ...m, content: userText, webSearch: Boolean(opts.webSearch) }
                          : m
                      )
                    );
                    void runChatTurn({
                      convId: activeChatId,
                      prompt: userText,
                      history: priorHistory,
                      model,
                      webSearch: opts.webSearch,
                    });
                  })();
                  return;
                }
                setEditingMessageId(null);
              }
              const title = trimmed
                ? trimmed.length > 36
                  ? `${trimmed.slice(0, 36)}…`
                  : trimmed
                : opts.files[0]?.name ?? "New Chat";

              if (messages.length === 0) {
                setChatTitle(title);
                setRecentItems((prev) => [title, ...prev.filter((r) => r !== title)]);
                setSelectedRecent(title);
              }

              const history = messages.map((m) => ({
                role: m.role,
                content: m.content,
              }));

              setMessages((prev) => {
                const lastUserIdx = [...prev].reverse().findIndex((m) => m.role === "user");
                if (lastUserIdx !== -1) {
                  const idx = prev.length - 1 - lastUserIdx;
                  if (prev[idx].content.trim() === userText.trim()) {
                    return prev.slice(0, idx + 1).map((m, i) =>
                      i === idx ? { ...m, webSearch: Boolean(opts.webSearch) } : m
                    );
                  }
                }
                return [
                  ...prev,
                  {
                    id: `user-${Date.now()}`,
                    role: "user",
                    content: userText,
                    webSearch: Boolean(opts.webSearch),
                    createdAt: new Date().toISOString(),
                  },
                ];
              });
              setChatError(null);
              setChatStatus("sending");

              void (async () => {
                try {
                  let convId = activeChatId;
                  if (!convId) {
                    const initialTitle = userText.slice(0, 48) || "New Chat";
                    const created = await createConversation({
                      title: initialTitle,
                      mode: "chat",
                    });
                    convId = created.conversation_id;
                    setActiveChatId(convId);
                    setSelectedRecent(convId);
                    setChatTitle(created.title);
                    setChatConversations((prev) => [created, ...prev]);
                  } else {
                    const currentConv = chatConversations.find(
                      (c) => c.conversation_id === convId
                    );
                    if (currentConv && currentConv.title === "New Chat") {
                      const newTitle = userText.slice(0, 48) || "New Chat";
                      void updateBackendConversation(convId, { title: newTitle })
                        .then((updated) => {
                          setChatTitle(updated.title);
                          setChatConversations((prev) =>
                            prev.map((c) =>
                              c.conversation_id === updated.conversation_id ? updated : c
                            )
                          );
                        })
                        .catch(() => {});
                    }
                  }

                  await saveConversationMessage(convId, {
                    role: "user",
                    content: userText,
                  });

                  await runChatTurn({
                    convId,
                    prompt: userText,
                    history,
                    model,
                    webSearch: opts.webSearch,
                  });
                } catch (err) {
                  const raw =
                    err instanceof Error ? err.message : "Failed to reach backend.";
                  const friendly =
                    raw === "Failed to fetch"
                      ? "Backend offline or unreachable at http://127.0.0.1:8000."
                      : raw;
                  setChatError(friendly);
                  setChatStatus("error");
                }
              })();
            }}
          />
            </LiquidInputErrorBoundary>
            </div>
          )}
        </div>
        )}

        {/* Disclaimer (hidden on Settings, Tools, Project Details, or split-screen Document Preview) */}
      </main>
      {searchOpen && (
        <Suspense fallback={null}>
          <SearchModal
            isOpen={searchOpen}
            onClose={() => setSearchOpen(false)}
            onSelect={handleSelectRecent}
            recentItems={recentItems}
            projects={projects}
            conversationItems={chatConversations.map((c) => {
              const isCodex = c.mode === "codex";
              const activeMatch = isCodex
                ? c.conversation_id === activeCodexId
                  ? codexMessages.find((m) => m.content.trim().length > 0)
                  : undefined
                : c.conversation_id === activeChatId
                ? messages.find((m) => m.content.trim().length > 0)
                : undefined;
              return {
                conversationId: c.conversation_id,
                title: c.title,
                mode: c.mode,
                matchType: (activeMatch ? "message" : "title") as "title" | "message",
                messageRole: activeMatch?.role,
                preview: activeMatch ? activeMatch.content.slice(0, 120) : undefined,
              };
            })}
            onSelectConversation={(item) => {
              if (item.mode === "codex") {
                setAppMode("codex");
                setActiveCodexId(item.conversationId);
              } else {
                setAppMode("chat");
                setActiveChatId(item.conversationId);
              }
            }}
          />
        </Suspense>
      )}

      {viewerImage && (
        <Suspense fallback={null}>
          <ImageViewerModal
            src={viewerImage}
            onClose={() => setViewerImage(null)}
            onApplyEdit={(instruction) => {
              setMessages((prev) => [
                ...prev,
                { id: `user-${Date.now()}`, role: "user", content: instruction },
                {
                  id: `assistant-${Date.now() + 1}`,
                  role: "assistant",
                  content: `Updated image (${instruction})`,
                  imageSrc: viewerImage,
                },
              ]);
            }}
          />
        </Suspense>
      )}

      {createProjectOpen && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/25 backdrop-blur-[2px] p-4"
          onClick={() => setCreateProjectOpen(false)}
        >
          <form
            data-name="ModelSelector/Popover"
            onSubmit={handleConfirmCreateProject}
            onClick={(e) => e.stopPropagation()}
            className="w-full max-w-[300px] rounded-[20px] bg-white p-4 shadow-2xl ring-1 ring-black/10"
          >
            <div className="flex items-center justify-between mb-2">
              <h3 className="text-[15px] font-semibold text-[#0d0d0d]">Create new project</h3>
              <button
                type="button"
                aria-label="Close"
                onClick={() => setCreateProjectOpen(false)}
                className="inline-flex h-7 w-7 items-center justify-center rounded-lg bg-transparent text-[#6b7280] hover:bg-black/[0.06] hover:text-[#0d0d0d] dark:text-[#d4d4d8] dark:hover:bg-white/[0.1] dark:hover:text-white transition-colors cursor-pointer text-sm leading-none"
              >
                ✕
              </button>
            </div>
            <p className="text-[12px] leading-relaxed text-[#8a8a8a] mb-3.5">
              Projects give Agentra shared context across chats and files, all in one place.
            </p>
            <div className="flex items-center gap-2 mb-3.5">
              <span className="flex h-9 items-center gap-1 rounded-[10px] bg-[#f4f4f6] px-2.5 text-sm">
                <GraduationCap size={16} />
                <span className="text-[10px] text-[#8a8a8a]">▾</span>
              </span>
              <input
                type="text"
                value={newProjectTitle}
                onChange={(e) => setNewProjectTitle(e.target.value)}
                placeholder="Project Title"
                autoFocus
                required
                className="h-9 flex-1 min-w-0 rounded-[10px] bg-[#f4f4f6] px-3 text-[13px] text-[#0d0d0d] placeholder:text-[#9ca3af] outline-none"
              />
            </div>
            <button
              type="submit"
              className="w-full rounded-full bg-[#0d0d0f] py-2.5 text-[13px] font-medium text-white hover:bg-[#262626] transition-colors cursor-pointer"
            >
              Create →
            </button>
          </form>
        </div>
      )}

    </div>
  );
}
