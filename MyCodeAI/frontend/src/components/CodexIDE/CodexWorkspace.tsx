import { useEffect, useRef, useState } from "react";
import Editor, { DiffEditor } from "@monaco-editor/react";
import { FileChangeProposal } from "../../services/api";
import {
  closeTerminalSession,
  createTerminalSession,
  getTerminalOutput,
  listTerminalSessions,
  runTerminalCommand,
  stopTerminalSession,
  TerminalSessionOut,
} from "../../services/terminal";
import {
  ChevronDown,
  ChevronRight,
  Code2,
  FileCode,
  FileText,
  Folder,
  FolderOpen,
  FolderPlus,
  Globe,
  PanelBottom,
  PanelLeft,
  PanelRight,
  Paperclip,
  Plus,
  Search,
  Send,
  Terminal,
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
}

interface CodexWorkspaceProps {
  projectId: string | null;
  projectName: string | null;
  files?: IDEFileNode[];
  messages?: CodexMessage[];
  chatStatus?: "idle" | "sending" | "receiving" | "completed" | "error";
  chatError?: string | null;
  onSendMessage?: (text: string) => void;
  onRegisterProject?: (name: string, workspacePath: string) => Promise<void>;
  onReadFile?: (projectId: string, path: string) => Promise<string>;
  activeProposals?: FileChangeProposal[];
  onApproveProposals?: (proposals: FileChangeProposal[]) => Promise<void>;
  onRejectProposals?: () => void;
  onSwitchToChat: () => void;
  logoSrc?: string;
}

type BottomTab = "terminal" | "tests" | "problems" | "output";
type MobilePanel = "explorer" | "editor" | "assistant" | "bottom";

const DEFAULT_LEFT = 240;
const DEFAULT_RIGHT = 320;
const DEFAULT_BOTTOM = 190;

function detectLanguage(path: string): string {
  const ext = path.split(".").pop()?.toLowerCase() ?? "";
  const map: Record<string, string> = {
    py: "python",
    ts: "typescript",
    tsx: "typescript",
    js: "javascript",
    jsx: "javascript",
    java: "java",
    c: "c",
    cpp: "cpp",
    cs: "csharp",
    html: "html",
    css: "css",
    scss: "scss",
    json: "json",
    yaml: "yaml",
    yml: "yaml",
    md: "markdown",
    sql: "sql",
    sh: "shell",
  };
  return map[ext] ?? "plaintext";
}

export function CodexWorkspace({
  projectId,
  projectName,
  files = [],
  messages = [],
  chatStatus = "idle",
  chatError = null,
  onSendMessage,
  onRegisterProject,
  onReadFile,
  activeProposals = [],
  onApproveProposals,
  onRejectProposals,
  onSwitchToChat,
  logoSrc,
}: CodexWorkspaceProps) {
  const [leftWidth, setLeftWidth] = useState(DEFAULT_LEFT);
  const [rightWidth, setRightWidth] = useState(DEFAULT_RIGHT);
  const [bottomHeight, setBottomHeight] = useState(DEFAULT_BOTTOM);

  const [showLeft, setShowLeft] = useState(true);
  const [showRight, setShowRight] = useState(true);
  const [showBottom, setShowBottom] = useState(true);
  const [editorNotice, setEditorNotice] = useState<string | null>(null);
  const editorRef = useRef<{ getAction: (id: string) => { run: () => Promise<void> } | null } | null>(null);

  const [filterQuery, setFilterQuery] = useState("");
  const [expandedDirs, setExpandedDirs] = useState<Record<string, boolean>>({});
  const [openTabs, setOpenTabs] = useState<string[]>([]);
  const [activeTab, setActiveTab] = useState<string | null>(null);
  const [fileContents, setFileContents] = useState<Record<string, string>>({});
  const [fileLoading, setFileLoading] = useState(false);
  const [fileError, setFileError] = useState<string | null>(null);
  const [selectedProposalIdx, setSelectedProposalIdx] = useState(0);
  const [proposalApplying, setProposalApplying] = useState(false);
  const [proposalError, setProposalError] = useState<string | null>(null);
  const [bottomTab, setBottomTab] = useState<BottomTab>("terminal");
  const [terminalInput, setTerminalInput] = useState("");
  const [terminalLines, setTerminalLines] = useState<
    { id: string; stream: "stdout" | "stderr" | "info"; text: string }[]
  >([]);
  const [terminalSessions, setTerminalSessions] = useState<TerminalSessionOut[]>([]);
  const [activeTerminalId, setActiveTerminalId] = useState<string | null>(null);
  const [terminalError, setTerminalError] = useState<string | null>(null);
  const [terminalBusy, setTerminalBusy] = useState(false);
  const terminalOffsetsRef = useRef<Record<string, { stdout: number; stderr: number }>>({});
  const terminalEndRef = useRef<HTMLDivElement | null>(null);

  const activeTerminalSession =
    terminalSessions.find((s) => s.session_id === activeTerminalId) ?? null;

  useEffect(() => {
    setOpenTabs([]);
    setActiveTab(null);
    setFileContents({});
    setFileError(null);
    setExpandedDirs({});
    setTerminalSessions([]);
    setActiveTerminalId(null);
    setTerminalLines([]);
    setTerminalError(null);
    terminalOffsetsRef.current = {};

    if (!projectId) return;
    let cancelled = false;
    listTerminalSessions()
      .then((sessions) => {
        if (cancelled) return;
        const scoped = sessions.filter((s) => s.project_id === projectId);
        setTerminalSessions(scoped);
        setActiveTerminalId(scoped[0]?.session_id ?? null);
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        setTerminalError(err instanceof Error ? err.message : "Failed to load terminal sessions.");
      });
    return () => {
      cancelled = true;
    };
  }, [projectId]);

  useEffect(() => {
    if (
      !projectId ||
      !activeTerminalId ||
      !activeTerminalSession ||
      activeTerminalSession.project_id !== projectId ||
      activeTerminalSession.status !== "running"
    ) {
      return;
    }

    let cancelled = false;
    const poll = async () => {
      const offsets = terminalOffsetsRef.current[activeTerminalId] ?? { stdout: 0, stderr: 0 };
      try {
        const res = await getTerminalOutput(activeTerminalId, offsets.stdout, offsets.stderr);
        if (cancelled) return;
        terminalOffsetsRef.current[activeTerminalId] = {
          stdout: res.stdout_offset,
          stderr: res.stderr_offset,
        };
        const appended: { id: string; stream: "stdout" | "stderr" | "info"; text: string }[] = [];
        if (res.stdout) {
          appended.push({
            id: `${activeTerminalId}-out-${res.stdout_offset}`,
            stream: "stdout",
            text: res.stdout,
          });
        }
        if (res.stderr) {
          appended.push({
            id: `${activeTerminalId}-err-${res.stderr_offset}`,
            stream: "stderr",
            text: res.stderr,
          });
        }
        if (res.status !== "running") {
          appended.push({
            id: `${activeTerminalId}-done-${Date.now()}`,
            stream: "info",
            text: `[Process ${res.status}${res.exit_code !== null ? ` (exit ${res.exit_code})` : ""}]`,
          });
        }
        if (appended.length > 0) {
          setTerminalLines((prev) => [...prev, ...appended]);
        }
        setTerminalSessions((prev) =>
          prev.map((s) =>
            s.session_id === activeTerminalId
              ? { ...s, status: res.status, exit_code: res.exit_code }
              : s
          )
        );
      } catch (err: unknown) {
        if (cancelled) return;
        setTerminalError(err instanceof Error ? err.message : "Failed to poll terminal output.");
      }
    };

    const timer = window.setInterval(poll, 800);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [projectId, activeTerminalId, activeTerminalSession?.status, activeTerminalSession?.project_id]);

  useEffect(() => {
    terminalEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [terminalLines]);

  const handleNewTerminalSession = async () => {
    if (!projectId || terminalBusy) return;
    setTerminalBusy(true);
    setTerminalError(null);
    try {
      const created = await createTerminalSession(projectId);
      setTerminalSessions((prev) => [...prev, created]);
      setActiveTerminalId(created.session_id);
      setTerminalLines((prev) => [
        ...prev,
        { id: `new-${created.session_id}`, stream: "info", text: `Started session ${created.session_id}` },
      ]);
    } catch (err: unknown) {
      setTerminalError(err instanceof Error ? err.message : "Failed to create terminal session.");
    } finally {
      setTerminalBusy(false);
    }
  };

  const handleStopTerminalSession = async () => {
    if (!activeTerminalId || terminalBusy) return;
    setTerminalBusy(true);
    setTerminalError(null);
    try {
      const updated = await stopTerminalSession(activeTerminalId);
      setTerminalSessions((prev) =>
        prev.map((s) => (s.session_id === updated.session_id ? updated : s))
      );
    } catch (err: unknown) {
      setTerminalError(err instanceof Error ? err.message : "Failed to stop terminal session.");
    } finally {
      setTerminalBusy(false);
    }
  };

  const handleCloseTerminalSession = async (sessionId: string) => {
    if (terminalBusy) return;
    setTerminalBusy(true);
    setTerminalError(null);
    try {
      await closeTerminalSession(sessionId);
      setTerminalSessions((prev) => {
        const next = prev.filter((s) => s.session_id !== sessionId);
        if (activeTerminalId === sessionId) {
          setActiveTerminalId(next[0]?.session_id ?? null);
        }
        return next;
      });
    } catch (err: unknown) {
      setTerminalError(err instanceof Error ? err.message : "Failed to close terminal session.");
    } finally {
      setTerminalBusy(false);
    }
  };

  const handleRunTerminalCommand = async () => {
    const cmd = terminalInput.trim();
    if (!cmd || !projectId || !activeTerminalId || terminalBusy) return;
    if (!activeTerminalSession || activeTerminalSession.project_id !== projectId) {
      setTerminalError("Active terminal session does not belong to the selected project.");
      return;
    }
    setTerminalBusy(true);
    setTerminalError(null);
    try {
      const updated = await runTerminalCommand(activeTerminalId, cmd);
      setTerminalInput("");
      setTerminalLines((prev) => [
        ...prev,
        { id: `cmd-${Date.now()}`, stream: "info", text: `> ${cmd}` },
      ]);
      setTerminalSessions((prev) =>
        prev.map((s) => (s.session_id === updated.session_id ? updated : s))
      );
    } catch (err: unknown) {
      setTerminalError(err instanceof Error ? err.message : "Failed to run command.");
    } finally {
      setTerminalBusy(false);
    }
  };
  const [mobilePanel, setMobilePanel] = useState<MobilePanel>("editor");
  const [assistantInput, setAssistantInput] = useState("");
  const [registerOpen, setRegisterOpen] = useState(false);
  const [regName, setRegName] = useState("");
  const [regPath, setRegPath] = useState("");
  const [regLoading, setRegLoading] = useState(false);
  const [regError, setRegError] = useState<string | null>(null);

  const containerRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      const tag = target?.tagName;
      if (tag === "INPUT" || (tag === "TEXTAREA" && !target?.classList.contains("inputarea"))) {
        return;
      }
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") {
        e.preventDefault();
        setEditorNotice(
          activeProposals.length > 0
            ? "Pending Codex proposal: use Approve or Reject above."
            : "Editor is read-only. Use Codex to propose and approve file changes."
        );
      } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "w") {
        if (activeTab) {
          e.preventDefault();
          closeTab(activeTab);
        }
      } else if (e.ctrlKey && e.key === "Tab" && openTabs.length > 1 && activeTab) {
        e.preventDefault();
        const idx = openTabs.indexOf(activeTab);
        setActiveTab(openTabs[(idx + 1) % openTabs.length]);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [activeTab, openTabs, activeProposals.length]);

  const startResize = (
    axis: "left" | "right" | "bottom",
    e: React.MouseEvent
  ) => {
    e.preventDefault();
    const startX = e.clientX;
    const startY = e.clientY;
    const initLeft = leftWidth;
    const initRight = rightWidth;
    const initBottom = bottomHeight;

    const onMove = (ev: MouseEvent) => {
      if (axis === "left") {
        setLeftWidth(Math.max(170, Math.min(420, initLeft + (ev.clientX - startX))));
      } else if (axis === "right") {
        setRightWidth(Math.max(220, Math.min(520, initRight - (ev.clientX - startX))));
      } else {
        setBottomHeight(Math.max(110, Math.min(420, initBottom - (ev.clientY - startY))));
      }
    };

    const onUp = () => {
      window.removeEventListener("mousemove", onMove);
      window.removeEventListener("mouseup", onUp);
    };

    window.addEventListener("mousemove", onMove);
    window.addEventListener("mouseup", onUp);
  };

  const openFile = (path: string) => {
    if (!openTabs.includes(path)) {
      setOpenTabs((prev) => [...prev, path]);
    }
    setActiveTab(path);
    setFileError(null);
    if (fileContents[path] !== undefined || !projectId || !onReadFile) return;
    setFileLoading(true);
    void onReadFile(projectId, path)
      .then((content) => {
        setFileContents((prev) => ({ ...prev, [path]: content }));
      })
      .catch((err) => {
        setFileError(err instanceof Error ? err.message : "Failed to read file.");
      })
      .finally(() => setFileLoading(false));
  };

  const closeTab = (path: string) => {
    const next = openTabs.filter((t) => t !== path);
    setOpenTabs(next);
    if (activeTab === path) {
      setActiveTab(next[next.length - 1] ?? null);
    }
  };

  const renderTree = (nodes: IDEFileNode[], depth = 0) =>
    nodes
      .filter(
        (n) =>
          !filterQuery.trim() ||
          n.name.toLowerCase().includes(filterQuery.trim().toLowerCase()) ||
          n.type === "directory"
      )
      .map((node) => {
        const isDir = node.type === "directory";
        const isOpen = !!expandedDirs[node.path];
        return (
          <div key={node.path}>
            <button
              type="button"
              onClick={() => {
                if (isDir) {
                  setExpandedDirs((prev) => ({ ...prev, [node.path]: !isOpen }));
                } else {
                  openFile(node.path);
                }
              }}
              style={{ paddingLeft: `${8 + depth * 12}px` }}
              className={`w-full flex items-center gap-1.5 py-1 pr-2 text-left text-[12.5px] hover:bg-[#ececef] dark:hover:bg-[#1e1e24] cursor-pointer ${
                activeTab === node.path
                  ? "bg-[#e5e5ea] dark:bg-[#25252c] text-[#0d0d0d] dark:text-white font-medium"
                  : "text-[#404040] dark:text-[#b4b4bc]"
              }`}
            >
              {isDir ? (
                <>
                  {isOpen ? <ChevronDown className="size-3.5 shrink-0" /> : <ChevronRight className="size-3.5 shrink-0" />}
                  {isOpen ? <FolderOpen className="size-3.5 shrink-0 text-[#6b7280]" /> : <Folder className="size-3.5 shrink-0 text-[#6b7280]" />}
                </>
              ) : (
                <>
                  <span className="w-3.5 shrink-0" />
                  {/\.(py|ts|tsx|js|jsx|json|css)$/i.test(node.name) ? (
                    <FileCode className="size-3.5 shrink-0 text-[#3b82f6]" />
                  ) : (
                    <FileText className="size-3.5 shrink-0 text-[#6b7280]" />
                  )}
                </>
              )}
              <span className="truncate">{node.name}</span>
            </button>
            {isDir && isOpen && node.children && renderTree(node.children, depth + 1)}
          </div>
        );
      });

  return (
    <div
      ref={containerRef}
      className="flex flex-col h-screen w-screen overflow-hidden bg-[#f5f5f5] dark:bg-[#0b0b0d] text-[#141413] dark:text-[#e5e5e5] select-none"
    >
      {/* Top Toolbar */}
      <header className="h-[42px] shrink-0 flex items-center justify-between px-3 border-b border-[#e2e2e6] dark:border-[#222228] bg-[#fafafa] dark:bg-[#111115]">
        <div className="flex items-center gap-3 min-w-0">
          <div className="flex items-center gap-2">
            {logoSrc && (
              <img src={logoSrc} alt="Agentra" className="size-5 rounded-full object-cover" />
            )}
            <span className="text-[13px] font-semibold tracking-tight">Agentra</span>
          </div>

          <div className="flex items-center border border-[#dcdce0] dark:border-[#2a2a32] rounded-[6px] overflow-hidden text-[12px]">
            <button
              type="button"
              onClick={onSwitchToChat}
              className="px-2.5 py-1 hover:bg-[#ececef] dark:hover:bg-[#1e1e24] text-[#555] dark:text-[#a3a3a3] cursor-pointer"
            >
              ChatGPT
            </button>
            <button
              type="button"
              className="px-2.5 py-1 bg-[#0d0d0d] dark:bg-white text-white dark:text-[#0d0d0d] font-medium cursor-default"
            >
              Codex
            </button>
          </div>

          <span className="text-[12px] text-[#6b7280] dark:text-[#9ca3af] truncate">
            {projectName ? `Project: ${projectName}` : "No project selected"}
          </span>
        </div>

        <div className="flex items-center gap-1">
          <button
            type="button"
            title="Toggle Explorer"
            onClick={() => setShowLeft((v) => !v)}
            className={`p-1.5 rounded-[6px] cursor-pointer ${
              showLeft ? "bg-[#e5e5ea] dark:bg-[#25252c]" : "hover:bg-[#ececef] dark:hover:bg-[#1e1e24]"
            }`}
          >
            <PanelLeft className="size-4" />
          </button>
          <button
            type="button"
            title="Toggle Bottom Panel"
            onClick={() => setShowBottom((v) => !v)}
            className={`p-1.5 rounded-[6px] cursor-pointer ${
              showBottom ? "bg-[#e5e5ea] dark:bg-[#25252c]" : "hover:bg-[#ececef] dark:hover:bg-[#1e1e24]"
            }`}
          >
            <PanelBottom className="size-4" />
          </button>
          <button
            type="button"
            title="Toggle Codex Assistant"
            onClick={() => setShowRight((v) => !v)}
            className={`p-1.5 rounded-[6px] cursor-pointer ${
              showRight ? "bg-[#e5e5ea] dark:bg-[#25252c]" : "hover:bg-[#ececef] dark:hover:bg-[#1e1e24]"
            }`}
          >
            <PanelRight className="size-4" />
          </button>
        </div>
      </header>

      {/* Mobile Panel Switcher */}
      <div className="flex md:hidden items-center gap-1 px-2 py-1.5 border-b border-[#e2e2e6] dark:border-[#222228] bg-[#fafafa] dark:bg-[#111115] text-[12px] shrink-0">
        {(
          [
            ["explorer", "Explorer"],
            ["editor", "Editor"],
            ["assistant", "Codex"],
            ["bottom", "Panel"],
          ] as const
        ).map(([id, label]) => (
          <button
            key={id}
            type="button"
            onClick={() => setMobilePanel(id)}
            className={`flex-1 py-1 rounded-[5px] text-center cursor-pointer ${
              mobilePanel === id
                ? "bg-[#0d0d0d] dark:bg-white text-white dark:text-[#0d0d0d] font-medium"
                : "text-[#6b7280] dark:text-[#9ca3af]"
            }`}
          >
            {label}
          </button>
        ))}
      </div>

      {/* Main IDE Body */}
      <div className="flex-1 flex min-h-0 overflow-hidden">
        {/* Left Sidebar — Explorer */}
        {showLeft && (
          <>
            <aside
              style={{ width: `${leftWidth}px` }}
              className={`${
                mobilePanel === "explorer" ? "flex !w-full" : "hidden"
              } md:flex flex-col shrink-0 border-r border-[#e2e2e6] dark:border-[#222228] bg-[#f5f5f5] dark:bg-[#111115] min-h-0`}
            >
              <div className="px-3 py-2 flex items-center justify-between text-[11px] font-semibold uppercase tracking-wider text-[#6b7280] dark:text-[#9ca3af] border-b border-[#e8e8ec] dark:border-[#1e1e24]">
                <span className="truncate">
                  {projectName ? projectName : "Project Explorer"}
                </span>
                <button
                  type="button"
                  title="Open Project Folder"
                  onClick={() => {
                    setRegError(null);
                    setRegisterOpen(true);
                  }}
                  className="p-1 rounded hover:bg-[#e5e5ea] dark:hover:bg-[#25252c] text-[#555] dark:text-[#a3a3a3] cursor-pointer"
                >
                  <FolderPlus className="size-3.5" />
                </button>
              </div>
              <div className="p-2 border-b border-[#e8e8ec] dark:border-[#1e1e24]">
                <div className="flex items-center gap-1.5 px-2 py-1 rounded-[6px] border border-[#dcdce0] dark:border-[#2a2a32] bg-white dark:bg-[#18181d]">
                  <Search className="size-3.5 text-[#8a8a8a]" />
                  <input
                    type="text"
                    value={filterQuery}
                    onChange={(e) => setFilterQuery(e.target.value)}
                    placeholder="Filter files..."
                    className="w-full bg-transparent text-[12px] outline-none"
                  />
                </div>
              </div>
              <div className="flex-1 overflow-y-auto py-1">
                {files.length > 0 ? (
                  renderTree(files)
                ) : (
                  <div className="px-3 py-6 text-[12px] text-[#8a8a8a] text-center">
                    No project files loaded. Select a registered project to browse files.
                  </div>
                )}
              </div>
            </aside>
            <div
              onMouseDown={(e) => startResize("left", e)}
              className="hidden md:block w-[3px] cursor-col-resize hover:bg-[#3b82f6]/50 transition-colors shrink-0"
            />
          </>
        )}

        {/* Center — Editor + Bottom Panel */}
        <div
          className={`${
            mobilePanel === "editor" || mobilePanel === "bottom" ? "flex" : "hidden"
          } md:flex flex-1 flex-col min-w-0 min-h-0`}
        >
          {/* File Tabs */}
          <div className="h-[34px] shrink-0 flex items-center justify-between border-b border-[#e2e2e6] dark:border-[#222228] bg-[#f5f5f5] dark:bg-[#111115]">
            <div className="flex items-center overflow-x-auto h-full">
              {openTabs.map((tab) => (
                <div
                  key={tab}
                  onClick={() => {
                    setActiveTab(tab);
                    setEditorNotice(null);
                  }}
                  className={`flex items-center gap-2 px-3 h-full text-[12px] border-r border-[#e2e2e6] dark:border-[#222228] cursor-pointer shrink-0 ${
                    activeTab === tab
                      ? "bg-white dark:bg-[#0b0b0d] text-[#0d0d0d] dark:text-white font-medium"
                      : "text-[#6b7280] dark:text-[#9ca3af] hover:bg-[#ececef] dark:hover:bg-[#18181d]"
                  }`}
                >
                  <span>{tab.split("/").pop()}</span>
                  <button
                    type="button"
                    onClick={(e) => {
                      e.stopPropagation();
                      closeTab(tab);
                    }}
                    className="hover:text-[#0d0d0d] dark:hover:text-white cursor-pointer"
                  >
                    <X className="size-3" />
                  </button>
                </div>
              ))}
            </div>
            {activeTab && activeProposals.length === 0 && (
              <div className="flex items-center gap-2 px-2 shrink-0">
                {editorNotice && (
                  <span className="text-[11px] text-[#6b7280] dark:text-[#9ca3af] truncate max-w-[260px]">
                    {editorNotice}
                  </span>
                )}
                <button
                  type="button"
                  onClick={() => {
                    const action = editorRef.current?.getAction("editor.action.formatDocument");
                    if (!action) {
                      setEditorNotice("Formatting is not available for this language.");
                      return;
                    }
                    void action.run().catch(() => {
                      setEditorNotice("Formatting is not available for this language.");
                    });
                  }}
                  className="px-2 py-0.5 rounded border border-[#dcdce0] dark:border-[#2a2a32] text-[11px] hover:bg-[#ececef] dark:hover:bg-[#1e1e24] cursor-pointer"
                >
                  Format
                </button>
              </div>
            )}
          </div>

          {/* Diff Approval Bar (when proposals are active) */}
          {activeProposals.length > 0 && (
            <div className="shrink-0 flex flex-wrap items-center justify-between gap-2 px-3 py-1.5 border-b border-[#e2e2e6] dark:border-[#222228] bg-[#fafafa] dark:bg-[#141418] text-[12px]">
              <div className="flex items-center gap-2 min-w-0">
                <span className="font-semibold text-[#0d0d0d] dark:text-white">
                  Diff Preview:
                </span>
                <select
                  value={selectedProposalIdx}
                  onChange={(e) => setSelectedProposalIdx(Number(e.target.value))}
                  className="rounded border border-[#dcdce0] dark:border-[#2a2a32] bg-white dark:bg-[#18181d] px-2 py-0.5 text-[12px]"
                >
                  {activeProposals.map((p, i) => (
                    <option key={p.path} value={i}>
                      {p.path}
                    </option>
                  ))}
                </select>
                <span className="text-[#6b7280] dark:text-[#9ca3af] truncate">
                  {activeProposals[selectedProposalIdx]?.summary}
                </span>
              </div>
              <div className="flex items-center gap-2">
                {proposalError && <span className="text-red-500 text-[11.5px]">{proposalError}</span>}
                <button
                  type="button"
                  disabled={proposalApplying}
                  onClick={() => {
                    if (proposalApplying || !onApproveProposals) return;
                    setProposalApplying(true);
                    setProposalError(null);
                    void onApproveProposals(activeProposals)
                      .then(async () => {
                        if (projectId && onReadFile) {
                          const p = activeProposals[selectedProposalIdx];
                          if (p) {
                            const updated = await onReadFile(projectId, p.path).catch(() => null);
                            if (updated !== null) {
                              setFileContents((prev) => ({ ...prev, [p.path]: updated }));
                            }
                          }
                        }
                      })
                      .catch((err) => {
                        setProposalError(err instanceof Error ? err.message : "Failed to apply.");
                      })
                      .finally(() => setProposalApplying(false));
                  }}
                  className="px-2.5 py-1 rounded bg-[#0d0d0d] dark:bg-white text-white dark:text-[#0d0d0d] text-[11.5px] font-medium disabled:opacity-50 cursor-pointer"
                >
                  {proposalApplying ? "Applying..." : "Approve"}
                </button>
                <button
                  type="button"
                  disabled={proposalApplying}
                  onClick={() => {
                    setProposalError(null);
                    onRejectProposals?.();
                  }}
                  className="px-2.5 py-1 rounded border border-[#dcdce0] dark:border-[#2a2a32] text-[11.5px] cursor-pointer"
                >
                  Reject
                </button>
              </div>
            </div>
          )}

          {/* Code Editor Canvas */}
          <div className="flex-1 min-h-0 overflow-hidden bg-[#1e1e1e] select-text">
            {activeProposals.length > 0 && activeProposals[selectedProposalIdx] ? (
              <DiffEditor
                height="100%"
                width="100%"
                language={detectLanguage(activeProposals[selectedProposalIdx].path)}
                original={fileContents[activeProposals[selectedProposalIdx].path] ?? ""}
                modified={activeProposals[selectedProposalIdx].proposed_content}
                theme="vs-dark"
                options={{
                  readOnly: true,
                  renderSideBySide: true,
                  automaticLayout: true,
                  scrollBeyondLastLine: false,
                  fontSize: 13,
                }}
              />
            ) : activeTab ? (
              fileLoading && fileContents[activeTab] === undefined ? (
                <div className="p-4 text-[12.5px] text-[#9ca3af]">Loading {activeTab}...</div>
              ) : fileError && fileContents[activeTab] === undefined ? (
                <div className="p-4 text-[12.5px] text-red-400">{fileError}</div>
              ) : (
                <Editor
                  height="100%"
                  width="100%"
                  path={activeTab}
                  language={detectLanguage(activeTab)}
                  value={fileContents[activeTab] ?? ""}
                  theme="vs-dark"
                  onMount={(editor) => {
                    editorRef.current = editor;
                  }}
                  options={{
                    readOnly: true,
                    domReadOnly: true,
                    automaticLayout: true,
                    minimap: { enabled: true },
                    folding: true,
                    lineNumbers: "on",
                    scrollBeyondLastLine: false,
                    fontSize: 13,
                    wordWrap: "off",
                  }}
                />
              )
            ) : (
              <div className="h-full flex flex-col items-center justify-center text-center text-[#8a8a8a] gap-2">
                <Code2 className="size-8 opacity-40" />
                <p className="text-[13px] font-medium">No file selected</p>
                <p className="text-[12px] max-w-[320px]">
                  Select a file from Project Explorer or ask Codex Assistant on the right.
                </p>
              </div>
            )}
          </div>

          {/* Bottom Panel */}
          {showBottom && (
            <>
              <div
                onMouseDown={(e) => startResize("bottom", e)}
                className="h-[3px] cursor-row-resize hover:bg-[#3b82f6]/50 transition-colors shrink-0 border-t border-[#e2e2e6] dark:border-[#222228]"
              />
              <section
                style={{ height: `${bottomHeight}px` }}
                className="shrink-0 flex flex-col bg-[#fafafa] dark:bg-[#111115] min-h-0"
              >
                <div className="h-[32px] shrink-0 flex items-center gap-1 px-2 border-b border-[#e8e8ec] dark:border-[#1e1e24] text-[12px]">
                  {(
                    [
                      ["terminal", "Terminal"],
                      ["tests", "Test Results"],
                      ["problems", "Problems"],
                      ["output", "Output"],
                    ] as const
                  ).map(([id, label]) => (
                    <button
                      key={id}
                      type="button"
                      onClick={() => setBottomTab(id)}
                      className={`px-2.5 py-1 rounded-[4px] cursor-pointer ${
                        bottomTab === id
                          ? "bg-[#e5e5ea] dark:bg-[#25252c] text-[#0d0d0d] dark:text-white font-medium"
                          : "text-[#6b7280] dark:text-[#9ca3af] hover:text-[#0d0d0d] dark:hover:text-white"
                      }`}
                    >
                      {label}
                    </button>
                  ))}
                </div>
                <div className="flex-1 overflow-hidden flex flex-col font-mono text-[12px] text-[#6b7280] dark:text-[#9ca3af] select-text">
                  {bottomTab === "terminal" && (
                    <div className="flex-1 flex flex-col min-h-0">
                      <div className="flex items-center justify-between gap-2 px-3 py-1 border-b border-[#ececef] dark:border-[#1e1e24] text-[11px] shrink-0">
                        <div className="flex items-center gap-2 min-w-0">
                          {terminalSessions.length > 0 ? (
                            <select
                              value={activeTerminalId ?? ""}
                              onChange={(e) => {
                                setActiveTerminalId(e.target.value || null);
                                setTerminalError(null);
                              }}
                              className="bg-transparent font-semibold text-[#0d0d0d] dark:text-white outline-none cursor-pointer"
                            >
                              {terminalSessions.map((s, idx) => (
                                <option
                                  key={s.session_id}
                                  value={s.session_id}
                                  className="bg-white dark:bg-[#141418]"
                                >
                                  Session {idx + 1} ({s.session_id})
                                </option>
                              ))}
                            </select>
                          ) : (
                            <span className="font-semibold text-[#0d0d0d] dark:text-white">
                              No Session
                            </span>
                          )}
                          <span
                            className={`px-1.5 py-0.5 rounded text-[10px] ${
                              activeTerminalSession?.status === "running"
                                ? "bg-blue-500/15 text-blue-500"
                                : activeTerminalSession?.status === "failed" ||
                                    activeTerminalSession?.status === "timed_out"
                                  ? "bg-red-500/15 text-red-500"
                                  : "bg-[#ececef] dark:bg-[#222228]"
                            }`}
                          >
                            {activeTerminalSession?.status ?? "idle"}
                          </span>
                        </div>
                        <div className="flex items-center gap-1.5">
                          <button
                            type="button"
                            disabled={!projectId || terminalBusy}
                            onClick={handleNewTerminalSession}
                            title="New terminal session"
                            className="px-2 py-0.5 rounded border border-[#dcdce0] dark:border-[#2a2a32] hover:bg-[#ececef] dark:hover:bg-[#1e1e24] disabled:opacity-40 disabled:cursor-not-allowed cursor-pointer"
                          >
                            + New
                          </button>
                          <button
                            type="button"
                            disabled={
                              !activeTerminalSession ||
                              activeTerminalSession.status !== "running" ||
                              terminalBusy
                            }
                            onClick={handleStopTerminalSession}
                            title="Stop running process"
                            className="px-2 py-0.5 rounded border border-[#dcdce0] dark:border-[#2a2a32] hover:bg-[#ececef] dark:hover:bg-[#1e1e24] disabled:opacity-40 disabled:cursor-not-allowed cursor-pointer"
                          >
                            Stop
                          </button>
                          {activeTerminalId && (
                            <button
                              type="button"
                              disabled={terminalBusy}
                              onClick={() => handleCloseTerminalSession(activeTerminalId)}
                              title="Close terminal session"
                              className="px-2 py-0.5 rounded border border-[#dcdce0] dark:border-[#2a2a32] hover:bg-[#ececef] dark:hover:bg-[#1e1e24] disabled:opacity-40 disabled:cursor-not-allowed cursor-pointer"
                            >
                              Close
                            </button>
                          )}
                          <button
                            type="button"
                            onClick={() => setTerminalLines([])}
                            className="px-2 py-0.5 rounded border border-[#dcdce0] dark:border-[#2a2a32] hover:bg-[#ececef] dark:hover:bg-[#1e1e24] cursor-pointer"
                          >
                            Clear
                          </button>
                        </div>
                      </div>
                      {terminalError && (
                        <div className="px-3 py-1 bg-red-500/10 text-red-500 text-[11px] border-b border-red-500/20 shrink-0">
                          {terminalError}
                        </div>
                      )}
                      <div className="flex-1 overflow-y-auto p-3 space-y-1 whitespace-pre-wrap">
                        {terminalLines.length === 0 ? (
                          <div className="flex items-center gap-2 text-[#8a8a8a]">
                            <Terminal className="size-3.5" />
                            <span>
                              {!projectId
                                ? "Select or register a project to enable the terminal."
                                : !activeTerminalId
                                  ? "Click '+ New' to start a terminal session."
                                  : "Terminal ready. Enter an allowed command below."}
                            </span>
                          </div>
                        ) : (
                          terminalLines.map((line) => (
                            <div
                              key={line.id}
                              className={
                                line.stream === "stderr"
                                  ? "text-red-500"
                                  : line.stream === "info"
                                    ? "text-[#8a8a8a]"
                                    : "text-[#1a1a1a] dark:text-[#e5e5e5]"
                              }
                            >
                              {line.text}
                            </div>
                          ))
                        )}
                        <div ref={terminalEndRef} />
                      </div>
                      <div className="flex items-center gap-2 px-3 py-1.5 border-t border-[#ececef] dark:border-[#1e1e24] bg-white dark:bg-[#141418] shrink-0">
                        <span className="text-[#3b82f6] shrink-0">
                          {projectName ? `${projectName}>` : "no-project>"}
                        </span>
                        <input
                          type="text"
                          disabled={
                            !projectId ||
                            !activeTerminalId ||
                            activeTerminalSession?.status === "running" ||
                            terminalBusy
                          }
                          value={terminalInput}
                          onChange={(e) => setTerminalInput(e.target.value)}
                          onKeyDown={(e) => {
                            if (e.key === "Enter") {
                              e.preventDefault();
                              void handleRunTerminalCommand();
                            }
                          }}
                          placeholder={
                            !projectId
                              ? "Select a project first..."
                              : !activeTerminalId
                                ? "Create a session (+ New) first..."
                                : "Enter command (e.g. pytest, git status)..."
                          }
                          className="flex-1 bg-transparent outline-none text-[#1a1a1a] dark:text-[#e5e5e5] disabled:opacity-50"
                        />
                        <button
                          type="button"
                          disabled={
                            !projectId ||
                            !activeTerminalId ||
                            !terminalInput.trim() ||
                            activeTerminalSession?.status === "running" ||
                            terminalBusy
                          }
                          onClick={() => void handleRunTerminalCommand()}
                          title="Run command"
                          className="px-2.5 py-0.5 rounded bg-[#0d0d0d] dark:bg-white text-white dark:text-[#0d0d0d] text-[11px] disabled:opacity-40 disabled:cursor-not-allowed cursor-pointer"
                        >
                          Run
                        </button>
                      </div>
                    </div>
                  )}
                  {bottomTab === "tests" && <div className="p-3">No test runs yet.</div>}
                  {bottomTab === "problems" && <div className="p-3">No problems detected.</div>}
                  {bottomTab === "output" && <div className="p-3">No output logs yet.</div>}
                </div>
              </section>
            </>
          )}
        </div>

        {/* Right Sidebar — Codex Assistant */}
        {showRight && (
          <>
            <div
              onMouseDown={(e) => startResize("right", e)}
              className="hidden md:block w-[3px] cursor-col-resize hover:bg-[#3b82f6]/50 transition-colors shrink-0"
            />
            <aside
              style={{ width: `${rightWidth}px` }}
              className={`${
                mobilePanel === "assistant" ? "flex !w-full" : "hidden"
              } md:flex flex-col shrink-0 border-l border-[#e2e2e6] dark:border-[#222228] bg-[#f5f5f5] dark:bg-[#111115] min-h-0`}
            >
              <div className="px-3 py-2 text-[12px] font-semibold border-b border-[#e8e8ec] dark:border-[#1e1e24] flex items-center justify-between">
                <span>Codex</span>
                <span className="text-[11px] font-normal text-[#8a8a8a]">Assistant</span>
              </div>

              <div className="flex-1 overflow-y-auto p-3 space-y-3 text-[12.5px] select-text">
                {messages.length === 0 ? (
                  <p className="text-[#6b7280] dark:text-[#9ca3af]">
                    Ask Codex to explain code, search symbols, propose edits, or run tests.
                  </p>
                ) : (
                  messages.map((m) => (
                    <div
                      key={m.id}
                      className={`rounded-[10px] px-3 py-2 whitespace-pre-wrap leading-relaxed ${
                        m.role === "user"
                          ? "bg-[#e9e7df] dark:bg-[#242429] text-[#141413] dark:text-[#f5f5f5] ml-4"
                          : "bg-white dark:bg-[#18181d] border border-[#e5e5e5] dark:border-[#26262e] text-[#141413] dark:text-[#e5e5e5] mr-2"
                      }`}
                    >
                      {m.content}
                    </div>
                  ))
                )}
                {(chatStatus === "sending" || chatStatus === "receiving") && (
                  <div className="text-[11.5px] text-[#6b7280] dark:text-[#9ca3af] flex items-center gap-1.5">
                    <span className="inline-block size-2 rounded-full bg-blue-500 animate-pulse" />
                    <span>{chatStatus === "sending" ? "Sending..." : "Thinking..."}</span>
                  </div>
                )}
                {chatError && (
                  <div className="rounded-[8px] bg-red-500/10 border border-red-500/30 px-2.5 py-1.5 text-[11.5px] text-red-500">
                    {chatError}
                  </div>
                )}
              </div>

              <div className="p-2.5 border-t border-[#e8e8ec] dark:border-[#1e1e24] shrink-0">
                <div className="rounded-[10px] border border-[#dcdce0] dark:border-[#2a2a32] bg-white dark:bg-[#18181d] p-2 space-y-2">
                  <textarea
                    rows={2}
                    value={assistantInput}
                    onChange={(e) => setAssistantInput(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" && !e.shiftKey) {
                        e.preventDefault();
                        const trimmed = assistantInput.trim();
                        if (!trimmed || chatStatus === "sending" || chatStatus === "receiving") return;
                        onSendMessage?.(trimmed);
                        setAssistantInput("");
                      }
                    }}
                    placeholder="Ask Codex anything..."
                    className="w-full resize-none bg-transparent text-[12.5px] leading-relaxed outline-none select-text placeholder:text-[#8a8a8a]"
                  />
                  <div className="flex items-center justify-between pt-1 border-t border-[#f0f0f2] dark:border-[#24242b]">
                    <div className="flex items-center gap-1 text-[#6b7280] dark:text-[#9ca3af]">
                      <button
                        type="button"
                        disabled
                        title="Attach (not implemented yet)"
                        className="p-1 rounded opacity-40 cursor-not-allowed"
                      >
                        <Paperclip className="size-3.5" />
                      </button>
                      <button
                        type="button"
                        disabled
                        title="Search (not implemented yet)"
                        className="p-1 rounded opacity-40 cursor-not-allowed"
                      >
                        <Globe className="size-3.5" />
                      </button>
                      <button
                        type="button"
                        disabled
                        title="Create (not implemented yet)"
                        className="p-1 rounded opacity-40 cursor-not-allowed"
                      >
                        <Plus className="size-3.5" />
                      </button>
                    </div>
                    <button
                      type="button"
                      title="Send message"
                      disabled={
                        !assistantInput.trim() ||
                        chatStatus === "sending" ||
                        chatStatus === "receiving"
                      }
                      onClick={() => {
                        const trimmed = assistantInput.trim();
                        if (!trimmed || chatStatus === "sending" || chatStatus === "receiving") return;
                        onSendMessage?.(trimmed);
                        setAssistantInput("");
                      }}
                      className="p-1.5 rounded-[6px] bg-[#0d0d0d] dark:bg-white text-white dark:text-[#0d0d0d] disabled:opacity-40 cursor-pointer"
                    >
                      <Send className="size-3.5" />
                    </button>
                  </div>
                </div>
              </div>
            </aside>
          </>
        )}
      </div>

      {/* Open / Register Project Dialog */}
      {registerOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4">
          <div className="w-full max-w-[420px] rounded-[12px] border border-[#dcdce0] dark:border-[#2a2a32] bg-white dark:bg-[#141418] p-4 shadow-xl space-y-3 select-text">
            <div className="flex items-center justify-between">
              <h2 className="text-[14px] font-semibold">Open / Register Project</h2>
              <button
                type="button"
                onClick={() => setRegisterOpen(false)}
                className="p-1 rounded hover:bg-[#f0f0f2] dark:hover:bg-[#25252c] cursor-pointer"
              >
                <X className="size-4" />
              </button>
            </div>
            {regError && (
              <p className="text-[12px] text-red-500 bg-red-500/10 border border-red-500/30 rounded px-2.5 py-1.5">
                {regError}
              </p>
            )}
            <div className="space-y-2">
              <div>
                <label className="block text-[11.5px] font-medium text-[#6b7280] dark:text-[#9ca3af] mb-1">
                  Project Name
                </label>
                <input
                  type="text"
                  value={regName}
                  onChange={(e) => setRegName(e.target.value)}
                  placeholder="MyProject"
                  className="w-full rounded-[6px] border border-[#dcdce0] dark:border-[#2a2a32] bg-transparent px-2.5 py-1.5 text-[12.5px] outline-none"
                />
              </div>
              <div>
                <label className="block text-[11.5px] font-medium text-[#6b7280] dark:text-[#9ca3af] mb-1">
                  Absolute Workspace Folder Path
                </label>
                <input
                  type="text"
                  value={regPath}
                  onChange={(e) => setRegPath(e.target.value)}
                  placeholder="C:\Users\user\Documents\MyProject"
                  className="w-full rounded-[6px] border border-[#dcdce0] dark:border-[#2a2a32] bg-transparent px-2.5 py-1.5 text-[12.5px] font-mono outline-none"
                />
              </div>
            </div>
            <div className="flex justify-end gap-2 pt-1">
              <button
                type="button"
                onClick={() => setRegisterOpen(false)}
                className="px-3 py-1.5 rounded-[6px] border border-[#dcdce0] dark:border-[#2a2a32] text-[12px] cursor-pointer"
              >
                Cancel
              </button>
              <button
                type="button"
                disabled={regLoading}
                onClick={() => {
                  if (regLoading) return;
                  const name = regName.trim();
                  const path = regPath.trim();
                  if (!name || !path) {
                    setRegError("Both Project Name and Absolute Workspace Folder Path are required.");
                    return;
                  }
                  if (!onRegisterProject) return;
                  setRegLoading(true);
                  setRegError(null);
                  void onRegisterProject(name, path)
                    .then(() => {
                      setRegName("");
                      setRegPath("");
                      setRegisterOpen(false);
                    })
                    .catch((err) => {
                      setRegError(err instanceof Error ? err.message : "Failed to register project.");
                    })
                    .finally(() => setRegLoading(false));
                }}
                className="px-3 py-1.5 rounded-[6px] bg-[#0d0d0d] dark:bg-white text-white dark:text-[#0d0d0d] text-[12px] font-medium disabled:opacity-50 cursor-pointer"
              >
                {regLoading ? "Registering..." : "Register Project"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
