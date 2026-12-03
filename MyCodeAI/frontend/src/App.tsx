import { useEffect, useRef, useState } from "react";
import {
  Archive,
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
  Share,
  ThumbsDown,
  ThumbsUp,
  Trash2,
  X,
} from "lucide-react";
import { ASSETS } from "./assets";
import { AIPrompt } from "./components/AIPrompt/AIPrompt";
import {
  DocumentArtifact,
  DocumentPreview,
} from "./components/DocumentPreview/DocumentPreview";
import { BusinessSetupPage } from "./components/BusinessSetup/BusinessSetupPage";
import { GridReveal } from "./components/ImageGen/GridReveal";
import { ImageViewerModal } from "./components/ImageGen/ImageViewerModal";
import { OtpVerifyPage } from "./components/OtpVerify/OtpVerifyPage";
import { ProfileMenu } from "./components/ProfileMenu/ProfileMenu";
import { ProjectDetailsPage } from "./components/ProjectDetails/ProjectDetailsPage";
import { SearchModal } from "./components/SearchModal/SearchModal";
import { SettingsPage } from "./components/Settings/SettingsPage";
import { SignInPage } from "./components/SignIn/SignInPage";
import { SignUpPage } from "./components/SignUp/SignUpPage";
import { ToolsPage } from "./components/Tools/ToolsPage";
import { VerifyEmailPage } from "./components/VerifyEmail/VerifyEmailPage";

interface Message {
  id: string;
  role: "user" | "assistant";
  content: string;
  model?: string;
  agent?: string;
  webSearch?: boolean;
  imageSrc?: string;
  document?: DocumentArtifact;
  reasoningSteps?: string[];
}

const NAV_ITEMS = [
  { id: "new-chat", label: "New chat", icon: ASSETS.penLine, isVectorInset: true },
  { id: "search", label: "Search", icon: ASSETS.search },
  { id: "tools", label: "Tools", icon: ASSETS.toolCase },
  { id: "projects", label: "Projects", icon: ASSETS.folderOpen },
  { id: "agents", label: "Agents", icon: ASSETS.folderRoot },
  { id: "more", label: "More", icon: ASSETS.moreCircle },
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
  const [projects, setProjects] = useState<string[]>(INITIAL_PROJECTS);
  const [selectedRecent, setSelectedRecent] = useState<string | null>(null);
  const [chatTitle, setChatTitle] = useState("Title");
  const [inputValue, setInputValue] = useState("");
  const [selectedModel] = useState(MODELS[0]);
  const [selectedAgent] = useState(AGENTS[0]);
  const [modelMenuOpen, setModelMenuOpen] = useState(false);
  const [agentMenuOpen, setAgentMenuOpen] = useState(false);
  const [messages, setMessages] = useState<Message[]>([]);
  const [upgradeNotice, setUpgradeNotice] = useState(false);
  const [showSettings, setShowSettings] = useState(false);
  const [searchOpen, setSearchOpen] = useState(false);
  const [projectMenuIdx, setProjectMenuIdx] = useState<number | null>(null);
  const [editingProjectIdx, setEditingProjectIdx] = useState<number | null>(null);
  const [editingProjectName, setEditingProjectName] = useState("");
  const [createProjectOpen, setCreateProjectOpen] = useState(false);
  const [newProjectTitle, setNewProjectTitle] = useState("");
  const [selectedProjectName, setSelectedProjectName] = useState<string | null>(null);
  const [isAuthenticated, setIsAuthenticated] = useState(false);
  const [promoDismissed, setPromoDismissed] = useState(false);
  const [authView, setAuthView] = useState<"none" | "signin" | "signup" | "verify" | "otp" | "setup">("none");
  const [pendingEmail, setPendingEmail] = useState("");
  const [appMode, setAppMode] = useState<"chat" | "codex">("chat");
  const [brandMenuOpen, setBrandMenuOpen] = useState(false);
  const [recentItems, setRecentItems] = useState<string[]>(RECENT_ITEMS);
  const [viewerImage, setViewerImage] = useState<string | null>(null);
  const [activeDocument, setActiveDocument] = useState<DocumentArtifact | null>(null);
  const [isDocExpanded, setIsDocExpanded] = useState(false);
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

  const handleNewChat = () => {
    setActiveNav("new-chat");
    setSelectedRecent(null);
    setChatTitle("Title");
    setMessages([]);
    setInputValue("");
    setMobileMenuOpen(false);
    setTimeout(() => textareaRef.current?.focus(), 0);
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
      className="flex flex-col gap-[10px] items-start w-full"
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
            className="font-['Manrope:SemiBold'] font-semibold text-[#0d0d0d] text-[17px] leading-normal whitespace-nowrap"
            data-node-id="2001:32517"
          >
            {appMode === "codex" ? "Codex" : "Agentra"}
          </span>
          <ChevronDown size={15} className="text-[#8a8a8a]" />
        </button>

        {brandMenuOpen && (
          <div
            data-name="Profile/Dropdown"
            className="absolute left-0 top-[50px] z-40 w-[230px] rounded-[14px] border border-[#ececec] bg-white p-1.5 shadow-lg"
          >
            <button
              type="button"
              onClick={() => {
                setAppMode("chat");
                setBrandMenuOpen(false);
              }}
              className="flex w-full items-center justify-between rounded-[10px] px-3 py-2 text-left hover:bg-[#f5f5f5] cursor-pointer"
            >
              <div>
                <div className="text-[13px] font-semibold text-[#0d0d0d]">ChatGPT</div>
                <div className="text-[11px] text-[#6b7280]">Create, learn, and explore</div>
              </div>
              {appMode === "chat" && <Check size={14} />}
            </button>
            <button
              type="button"
              onClick={() => {
                setAppMode("codex");
                setBrandMenuOpen(false);
              }}
              className="flex w-full items-center justify-between rounded-[10px] px-3 py-2 text-left hover:bg-[#f5f5f5] cursor-pointer"
            >
              <div>
                <div className="text-[13px] font-semibold text-[#0d0d0d]">Codex</div>
                <div className="text-[11px] text-[#6b7280]">Build, debug, and ship</div>
              </div>
              {appMode === "codex" && <Check size={14} />}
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
                if (item.id === "new-chat") {
                  setShowSettings(false);
                  handleNewChat();
                } else if (item.id === "search") {
                  setSearchOpen(true);
                  setMobileMenuOpen(false);
                } else if (item.id === "projects") {
                  setActiveNav("projects");
                  setCreateProjectOpen(true);
                  setMobileMenuOpen(false);
                } else if (item.id === "more") {
                  setActiveNav("more");
                  setShowSettings(true);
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
          {recentItems.map((item) => {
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
          })}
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
            <h3 className="text-[13px] font-semibold text-[#0d0d0d] leading-snug mb-1">
              Try advanced features for free
            </h3>
            <p className="text-[11px] text-[#6b7280] leading-relaxed mb-3">
              Get smarter responses, upload files, create images, and more by logging in.
            </p>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => setAuthView("signin")}
                className="rounded-full bg-[#0d0d0f] px-3.5 py-1.5 text-[12px] font-medium text-white hover:bg-[#262626] cursor-pointer"
              >
                Log in
              </button>
              <button
                type="button"
                onClick={() => setAuthView("signup")}
                className="rounded-full border border-[#e5e7eb] bg-white px-3.5 py-1.5 text-[12px] font-medium text-[#0d0d0d] hover:bg-[#f5f5f5] cursor-pointer"
              >
                Sign up
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );

  if (authView === "signin") {
    return (
      <SignInPage
        onSignIn={() => {
          setIsAuthenticated(true);
          setAuthView("none");
        }}
        onSwitchToSignUp={() => setAuthView("signup")}
      />
    );
  }
  if (authView === "signup") {
    return (
      <SignUpPage
        onSignUp={(u) => {
          setPendingEmail(u.name);
          setAuthView("verify");
        }}
        onSwitchToSignIn={() => setAuthView("signin")}
      />
    );
  }
  if (authView === "verify") {
    return (
      <VerifyEmailPage
        email={pendingEmail}
        onVerified={() => setAuthView("otp")}
        onBack={() => setAuthView("signup")}
      />
    );
  }
  if (authView === "otp") {
    return (
      <OtpVerifyPage
        email={pendingEmail}
        onVerified={() => setAuthView("setup")}
        onBackToSignIn={() => setAuthView("signin")}
      />
    );
  }
  if (authView === "setup") {
    return (
      <BusinessSetupPage
        email={pendingEmail}
        onComplete={() => {
          setIsAuthenticated(true);
          setAuthView("none");
        }}
        onBackToSignIn={() => setAuthView("signin")}
      />
    );
  }

  return (
    <div
      className="bg-[#f5f5f5] flex gap-[12px] items-stretch p-[12px] h-dvh overflow-hidden w-full relative"
      data-node-id="2001:30102"
      data-name="Screen/Chat – Empty State · Immersive · Light"
    >
      {/* Desktop Sidebar */}
      {sidebarOpen ? (
        <aside
          className="hidden md:flex bg-[#f5f5f5] flex-col items-start overflow-x-hidden overflow-y-auto p-[8px] shrink-0 w-[285px] h-[calc(100dvh-24px)]"
          data-node-id="2001:32512"
          data-name="Layout/Sidebar"
        >
          {sidebarContent}
        </aside>
      ) : (
        <aside
          className="hidden md:flex bg-[#f5f5f5] flex-col items-center gap-3 overflow-y-auto py-3 px-1.5 shrink-0 w-[60px] h-[calc(100dvh-24px)]"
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
                    if (item.id === "new-chat") {
                      setShowSettings(false);
                      setSelectedProjectName(null);
                      handleNewChat();
                    } else if (item.id === "search") {
                      setSearchOpen(true);
                    } else if (item.id === "projects") {
                      setActiveNav("projects");
                      setCreateProjectOpen(true);
                    } else if (item.id === "more") {
                      setActiveNav("more");
                      setShowSettings(true);
                    } else {
                      setShowSettings(false);
                      setSelectedProjectName(null);
                      setActiveNav(item.id);
                    }
                  }}
                  className={`flex items-center justify-center size-[38px] rounded-[10px] transition-colors cursor-pointer ${
                    isActive ? "bg-white shadow-xs" : "hover:bg-white/60"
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
                }}
                className="flex items-center justify-center size-[38px] rounded-[10px] hover:bg-white/60 transition-colors cursor-pointer"
              >
                <img alt={project} className="size-[19px]" src={ASSETS.folder} />
              </button>
            ))}
          </div>
        </aside>
      )}

      {/* Mobile Sidebar Drawer */}
      {mobileMenuOpen && (
        <div className="fixed inset-0 z-50 flex md:hidden">
          <div
            className="fixed inset-0 bg-black/20 backdrop-blur-[2px]"
            onClick={() => setMobileMenuOpen(false)}
          />
          <aside className="relative z-10 bg-[#f5f5f5] flex flex-col items-start overflow-y-auto p-[16px] w-[285px] max-w-[85vw] h-full shadow-xl">
            {sidebarContent}
          </aside>
        </div>
      )}

      {/* Main Content Area */}
      <main
        className="bg-white flex flex-1 flex-col items-center justify-between min-w-0 overflow-hidden p-[12px] relative rounded-[24px]"
        data-node-id="2001:30104"
        data-name="Chat/Main Content Area"
      >
        {/* Ambient Bottom Glow */}
        <div
          className="absolute blur-[87px] h-[1150.103px] left-[31px] opacity-50 top-[380px] w-[1129px] pointer-events-none select-none"
          data-node-id="2001:33029"
          data-name="Widget/App Icon"
        >
          <div className="absolute inset-0 overflow-hidden pointer-events-none">
            <img
              alt=""
              className="absolute h-[158.72%] left-[-30.84%] max-w-none top-[-25.69%] w-[161.68%]"
              src={ASSETS.widgetAppIcon}
            />
          </div>
        </div>

        {/* Top Toolbar (hidden on Settings, Tools, or Project Details page) */}
        {!showSettings && activeNav !== "tools" && !selectedProjectName && (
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
                  className="font-['Manrope:SemiBold'] font-semibold leading-[25px] text-[#0d0d0d] text-[20px] truncate"
                  data-node-id="2001:33036"
                >
                  {chatTitle}
                </h1>
              )}
            </div>

            {messages.length === 0 && (
              <div
                className="flex gap-[14px] items-center relative shrink-0"
                data-node-id="2001:33037"
                data-name="Inner/Wrapper"
              >
              <button
                type="button"
                onClick={() => setUpgradeNotice((prev) => !prev)}
                className="bg-[#010101] hover:bg-[#1a1a1a] transition-colors flex gap-[8px] items-center justify-center px-[12px] py-[8px] rounded-[9999px] shrink-0 cursor-pointer"
                data-node-id="2001:33038"
                data-name="_Container"
              >
                <div className="relative shrink-0 size-[21px]" data-node-id="2001:33047">
                  <img alt="" className="block size-full" src={ASSETS.crown} />
                </div>
                <span
                  className="font-['Manrope:Medium'] font-medium text-[14px] text-white leading-normal whitespace-nowrap"
                  data-node-id="2001:33040"
                >
                  Upgrade plan
                </span>
              </button>

              <ProfileMenu
                onOpenSettings={() => setShowSettings(true)}
                onLogout={() => {
                  setShowSettings(false);
                  handleNewChat();
                }}
              />
            </div>
            )}
          </div>

          {upgradeNotice && (
            <div className="self-end mr-[7px] mt-[4px] bg-[#0d0d0d] text-white text-[12px] font-['Manrope:Medium'] px-[12px] py-[6px] rounded-[12px] shadow-md">
              Agentra Pro unlocks unlimited agents & priority Claude Opus 4 access.
            </div>
          )}
        </header>
        )}

        {/* Center Content: Settings, Tools, Empty State, or Active Chat */}
        {showSettings ? (
          <div className="relative z-10 w-full flex-1 overflow-hidden flex">
            <SettingsPage userName="George Aziz" onClose={() => setShowSettings(false)} />
          </div>
        ) : activeNav === "tools" ? (
          <div className="relative z-10 w-full flex-1 overflow-hidden flex">
            <ToolsPage />
          </div>
        ) : selectedProjectName ? (
          <div className="relative z-10 w-full flex-1 overflow-hidden flex">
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
          </div>
        ) : (
        <div
          className="flex flex-col gap-[24px] items-center justify-center relative z-10 w-full flex-1 min-h-0 overflow-hidden py-[8px]"
          data-node-id="2001:30107"
          data-name="Chat/Welcome + Input Group"
        >
          {messages.length === 0 ? (
            <>
              {/* Greeting */}
              <div
                className="flex flex-col items-center relative shrink-0 px-[12px]"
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
                    Hello! What can I help you with?
                  </h2>
                  <p
                    className="font-['Manrope:SemiBold'] font-semibold text-[#8a8a8a] text-[16px] sm:text-[20px] leading-[22px] sm:leading-[25px] text-center"
                    data-node-id="2001:30113"
                  >
                    Ask me anything, or pick a prompt to get started.
                  </p>
                </div>
              </div>
            </>
          ) : (
            /* Active Conversation View (splits when a document is previewed) */
            <div
              className={`flex-1 w-full min-h-0 flex gap-4 ${
                activeDocument ? "max-w-[1440px] items-stretch" : "max-w-[700px] flex-col"
              }`}
            >
              {!(activeDocument && isDocExpanded) && (
              <div
                className={`flex flex-col min-h-0 ${
                  activeDocument
                    ? "w-[440px] shrink-0 bg-white dark:bg-[#141414] rounded-[20px] border border-[#ebebeb] dark:border-[#262626] p-4 gap-3"
                    : "w-full flex-1"
                }`}
              >
                <div className="flex flex-col gap-[16px] flex-1 overflow-y-auto px-[4px] py-[4px]">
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
                          {msg.content}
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
                          {msg.content}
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
                        <div className="flex items-center gap-1 text-[#8a8a8a] pt-0.5">
                          <button type="button" title="Good response" className="p-1.5 rounded-full hover:bg-[#f5f5f5] hover:text-[#0d0d0d] cursor-pointer">
                            <ThumbsUp className="size-3.5" />
                          </button>
                          <button type="button" title="Bad response" className="p-1.5 rounded-full hover:bg-[#f5f5f5] hover:text-[#0d0d0d] cursor-pointer">
                            <ThumbsDown className="size-3.5" />
                          </button>
                          <button type="button" title="Copy" className="p-1.5 rounded-full hover:bg-[#f5f5f5] hover:text-[#0d0d0d] cursor-pointer">
                            <Copy className="size-3.5" />
                          </button>
                          <button
                            type="button"
                            title="Share"
                            onClick={() => navigator.clipboard?.writeText(window.location.href)}
                            className="p-1.5 rounded-full hover:bg-[#f5f5f5] hover:text-[#0d0d0d] cursor-pointer"
                          >
                            <Share className="size-3.5" />
                          </button>
                          <button type="button" title="Regenerate" className="p-1.5 rounded-full hover:bg-[#f5f5f5] hover:text-[#0d0d0d] cursor-pointer">
                            <RefreshCw className="size-3.5" />
                          </button>
                          <button type="button" title="More" className="p-1.5 rounded-full hover:bg-[#f5f5f5] hover:text-[#0d0d0d] cursor-pointer">
                            <MoreHorizontal className="size-3.5" />
                          </button>
                        </div>
                      </div>
                    ) : (
                      <div
                        className={`rounded-[18px] px-[16px] py-[12px] max-w-[80%] font-['Manrope:Regular'] text-[14px] leading-[21px] whitespace-pre-wrap ${
                          msg.role === "user"
                            ? "bg-[#0d0d0d] text-white"
                            : "bg-[#f9f9f9] text-[#0d0d0d]"
                        }`}
                      >
                        {msg.content}
                      </div>
                    )}
                  </div>
                ))}
                </div>

                {activeDocument && (
                  <div className="shrink-0 pt-2">
                    <AIPrompt
                      externalValue={inputValue}
                      onExternalValueConsumed={() => setInputValue("")}
                      onSubmit={(val, model, opts) => {
                        const userText = opts.files.length
                          ? `${val ? val + "\n" : ""}[Attached: ${opts.files.map((f) => f.name).join(", ")}]`
                          : val;
                        setMessages((prev) => [
                          ...prev,
                          { id: `user-${Date.now()}`, role: "user", content: userText },
                          {
                            id: `assistant-${Date.now() + 1}`,
                            role: "assistant",
                            content: `Updated "${activeDocument.filename}" based on your request: "${val || opts.files[0]?.name}".`,
                            model,
                          },
                        ]);
                      }}
                    />
                  </div>
                )}
              </div>
              )}

              {activeDocument && (
                <div className="flex-1 min-w-0 h-full">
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
                </div>
              )}
            </div>
          )}

          {/* Chat Input Box (hidden here when split-screen document preview is open, since it's inside the left panel) */}
          {!activeDocument && (
            <AIPrompt
            externalValue={inputValue}
            onExternalValueConsumed={() => setInputValue("")}
            onSubmit={(val, model, opts) => {
              const userText = opts.files.length
                ? `${val ? val + "\n" : ""}[Attached: ${opts.files.map((f) => f.name).join(", ")}]`
                : val;
              const title = val.trim()
                ? val.trim().length > 36
                  ? `${val.trim().slice(0, 36)}…`
                  : val.trim()
                : opts.files[0]?.name ?? "New Chat";

              if (messages.length === 0) {
                setChatTitle(title);
                setRecentItems((prev) => [title, ...prev.filter((r) => r !== title)]);
                setSelectedRecent(title);
              }

              const hasDocAttachment = opts.files.some((f) =>
                /\.(pdf|docx?|txt|md|sql|pptx?|csv|json)$/i.test(f.name)
              );
              const isSlidePrompt =
                /presentation|slide|deck|pptx|outline/i.test(val) ||
                opts.files.some((f) => /\.pptx?$/i.test(f.name));
              const isDocPrompt =
                hasDocAttachment ||
                isSlidePrompt ||
                /document|contract|schema|report|draft|edit|write a/i.test(val);
              const isImagePrompt =
                !isDocPrompt &&
                (/image|generate|diagram|draw|logo|color|picture|photo/i.test(val) ||
                  opts.files.some((f) => f.type.startsWith("image/")));

              const attachedName = opts.files[0]?.name;
              const docArtifact: DocumentArtifact | undefined = isDocPrompt
                ? isSlidePrompt
                  ? {
                      id: `doc-${Date.now()}`,
                      filename: attachedName || "Brand-guideline-outline.pptx",
                      sizeLabel: "22.1 MB · Presentation",
                      kind: "slides",
                      title: val.trim() || "Brand Guideline Presentation",
                      rawContent: `# ${val.trim() || "Brand Guideline Presentation"}\n\nSlide 1: Overview & Purpose\nSlide 2: Illustrations & Visual Identity\nSlide 3: Typography & Color System\nSlide 4: Use Cases & Q&A`,
                      slides: [
                        {
                          id: "s1",
                          slideNumber: 1,
                          title: "Target Audience & Overview",
                          subtitle:
                            "Introduction to the brand guideline purpose, core values, and visual identity pillars.",
                          accent: "#7c6ff6",
                        },
                        {
                          id: "s2",
                          slideNumber: 2,
                          title: "Illustrations",
                          subtitle:
                            "Illustrations are an integral part of visual identity, adding personality, creativity, and a touch of artistry to your brand.",
                          bullets: [
                            "Consistent line weight and geometric proportions",
                            "Balanced brand palette with warm human tones",
                            "Clear visual hierarchy for complex ideas",
                          ],
                        },
                        {
                          id: "s3",
                          slideNumber: 3,
                          title: "Typography & Color",
                          subtitle:
                            "Primary display and body typefaces paired with accessible contrast ratios.",
                        },
                        {
                          id: "s4",
                          slideNumber: 4,
                          title: "Use Cases & Q&A",
                          subtitle:
                            "Practical examples across web, mobile, and print deliverables.",
                        },
                      ],
                    }
                  : {
                      id: `doc-${Date.now()}`,
                      filename: attachedName || "contract_generator_schema.docs",
                      sizeLabel: "22.1 MB · Document",
                      kind: "document",
                      title:
                        attachedName
                          ? `Edited: ${attachedName}`
                          : "AI-Powered Document Architecture & Design",
                      rawContent: `# ${val.trim() || "Document Draft"}\n\nGenerated by Agentra · Main Agent`,
                      sections: [
                        {
                          paragraphs: [
                            "A modular, clause-based document generation engine built for scale. Each section lives as an independent record — reusable, versioned, and variable-aware.",
                          ],
                        },
                        {
                          heading: "Data Architecture Overview",
                          paragraphs: [
                            "The structure is built around three core entities: templates (reusable blocks), assembled documents, and dynamic field variables (party names, dates, and amounts).",
                          ],
                          quote:
                            "Variable interpolation happens at render time — templates stay clean and version history reflects what was actually sent.",
                        },
                        {
                          heading: "Key Structure & Next Steps",
                          bullets: [
                            "Modular section blocks with independent versioning",
                            "Dynamic variable interpolation with validation",
                            "Click any text to select and ask Agentra to edit",
                          ],
                        },
                      ],
                    }
                : undefined;

              setMessages((prev) => [
                ...prev,
                { id: `user-${Date.now()}`, role: "user", content: userText },
                isImagePrompt
                  ? {
                      id: `assistant-${Date.now() + 1}`,
                      role: "assistant",
                      content: "Image created",
                      model,
                      imageSrc: ASSETS.widgetAppIcon,
                    }
                  : docArtifact
                    ? {
                        id: `assistant-${Date.now() + 1}`,
                        role: "assistant",
                        content: isSlidePrompt
                          ? "I recommend a slide deck starting with an overview of its purpose and benefits, followed by visual guidelines, use cases, and Q&A. Click the document below to preview."
                          : attachedName
                            ? `I've processed "${attachedName}" and prepared the updated document. Click the document card below to open the split-screen preview and edit.`
                            : "For a modular document system, storing sections as independent blocks lets you mix, match, and version them cleanly. Click the document below to preview.",
                        model,
                        reasoningSteps: [
                          "Reasoned for 5 sec",
                          "Analyzed requirements",
                        ],
                        document: docArtifact,
                      }
                    : {
                        id: `assistant-${Date.now() + 1}`,
                        role: "assistant",
                        content: `I'm ready to help with "${val || opts.files[0]?.name}". Running on ${model}${opts.effort ? ` (Effort: ${opts.effort})` : ""}.`,
                        model,
                      },
              ]);
            }}
          />
          )}
        </div>
        )}

        {/* Disclaimer (hidden on Settings, Tools, Project Details, or split-screen Document Preview) */}
        {!showSettings && activeNav !== "tools" && !selectedProjectName && !activeDocument && (
        <p
          className="font-['Manrope:Medium'] font-medium text-[#adadad] text-[12px] sm:text-[14px] leading-normal text-center relative z-10 shrink-0"
          data-node-id="2001:30134"
        >
          AI can make mistakes. Always verify important information.
        </p>
        )}
      </main>
      <SearchModal
        isOpen={searchOpen}
        onClose={() => setSearchOpen(false)}
        onSelect={handleSelectRecent}
        recentItems={recentItems}
        projects={projects}
      />

      {viewerImage && (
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
                className="text-[#8a8a8a] hover:text-[#0d0d0d] cursor-pointer text-sm"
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
