import * as React from "react";
import { motion, AnimatePresence, LayoutGroup } from "framer-motion";
import { createPortal } from "react-dom";
import {
  IconPaperclip,
  IconPhoto,
  IconArrowUp,
  IconX,
  IconSparkles,
  IconCheck,
  IconChevronDown,
  IconFileDescription,
  IconWorld,
} from "@tabler/icons-react";
import type { RagMode } from "../../types/chat";
import { useTranslation } from "../../i18n/useTranslation";
import type { RagDocumentMetadata } from "../../services/rag";
import type { Project } from "../../types/project";
import { TypingIndicator } from "../ui/typing-indicator";

function cn(...classes: Array<string | false | null | undefined>) {
  return classes.filter(Boolean).join(" ");
}

export type LiquidModel = "Qwen3-0.6B";

export interface LiquidMultimodalInputProps {
  placeholder?: string;
  maxHeight?: number;
  accept?: string;
  defaultModel?: LiquidModel;
  externalValue?: string;
  onExternalValueConsumed?: () => void;
  onSubmit?: (
    value: string,
    model: string,
    options: {
      effort: string | null;
      files: File[];
      command: null;
      webSearch?: boolean;
    }
  ) => void;
  onChange?: (value: string) => void;
  onModelChange?: (model: LiquidModel) => void;
  hideModel?: boolean;
  className?: string;
  ragMode?: RagMode;
  onRagModeChange?: (mode: RagMode) => void;
  ragDocumentId?: string | null;
  onRagDocumentIdChange?: (docId: string | null) => void;
  ragProjectId?: string | null;
  onRagProjectIdChange?: (projectId: string | null) => void;
  ragDocuments?: RagDocumentMetadata[];
  ragProjects?: Project[];
  onUploadRagDocument?: (file: File) => Promise<void>;
  onIndexRagProject?: (projectId: string) => Promise<void>;
  onDeleteRagDocument?: (documentId: string) => Promise<void>;
  /** Whether the agent is currently generating a response */
  isGenerating?: boolean;
  /** Fired when user clicks Stop while generating */
  onStop?: () => void;
  /** Incrementing signal to clear internal input value when navigation cancels an edit */
  clearSignal?: number;
}

type AttachedFile = { id: string; file: File; preview?: string };

const LIQUID_MATTE_NOISE = `url("data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' width='240' height='240'><filter id='n'><feTurbulence type='fractalNoise' baseFrequency='0.9' numOctaves='2' stitchTiles='stitch'/><feColorMatrix values='0 0 0 0 1 0 0 0 0 1 0 0 0 0 1 0 0 0 0.65 0'/></filter><rect width='100%25' height='100%25' filter='url(%23n)'/></svg>")`;

export class LiquidInputErrorBoundary extends React.Component<
  { children: React.ReactNode },
  { hasError: boolean }
> {
  constructor(props: { children: React.ReactNode }) {
    super(props);
    this.state = { hasError: false };
  }
  static getDerivedStateFromError() {
    return { hasError: true };
  }
  render() {
    if (this.state.hasError) {
      return (
        <div
          role="alert"
          className="w-full max-w-3xl rounded-2xl border border-red-500/30 bg-red-500/10 p-4 text-sm text-red-700"
        >
          Unable to render chat input. Please refresh the page.
        </div>
      );
    }
    return this.props.children;
  }
}

export function LiquidMultimodalInput({
  placeholder = "Ask anything, or drop files…",
  maxHeight = 250,
  accept = "image/*,application/pdf,text/*,.docx,.md",
  defaultModel = "Qwen3-0.6B",
  externalValue,
  onExternalValueConsumed,
  onSubmit,
  onChange,
  onModelChange,
  hideModel = false,
  className,
  ragMode = "off",
  onRagModeChange,
  ragDocumentId = null,
  onRagDocumentIdChange,
  ragProjectId = null,
  onRagProjectIdChange,
  ragDocuments = [],
  ragProjects = [],
  onUploadRagDocument,
  onIndexRagProject,
  isGenerating = false,
  onStop,
  clearSignal = 0,
}: LiquidMultimodalInputProps) {
  const { t } = useTranslation();
  const [value, setValue] = React.useState("");
  const [files, setFiles] = React.useState<AttachedFile[]>([]);
  const [fileError, setFileError] = React.useState<string | null>(null);
  const [dragOver, setDragOver] = React.useState(false);
  const [model, setModel] = React.useState<LiquidModel>(defaultModel);
  const [webSearch, setWebSearch] = React.useState(false);
  const ragUploadInputRef = React.useRef<HTMLInputElement | null>(null);
  const [isUploadingRagDoc, setIsUploadingRagDoc] = React.useState(false);
  const [ragUploadStatus, setRagUploadStatus] = React.useState<{
    kind: "success" | "error";
    message: string;
  } | null>(null);

  const handleRagDocFileChange = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file || !onUploadRagDocument || isUploadingRagDoc) return;
    const ext = file.name.includes(".") ? `.${file.name.split(".").pop()?.toLowerCase()}` : "";
    const allowed = new Set([".pdf", ".txt", ".md", ".docx", ".csv", ".json", ".html", ".htm"]);
    if (!allowed.has(ext)) {
      setRagUploadStatus({ kind: "error", message: t("composer.uploadDocUnsupported") });
      return;
    }
    setIsUploadingRagDoc(true);
    setRagUploadStatus(null);
    try {
      await onUploadRagDocument(file);
      setRagUploadStatus({ kind: "success", message: t("composer.uploadDocSuccess") });
    } catch {
      setRagUploadStatus({ kind: "error", message: t("composer.uploadDocFailed") });
    } finally {
      setIsUploadingRagDoc(false);
    }
  };

  const [isIndexingRagCode, setIsIndexingRagCode] = React.useState(false);
  const [ragIndexStatus, setRagIndexStatus] = React.useState<{
    kind: "success" | "error";
    message: string;
  } | null>(null);
  const activeRagProjectIdRef = React.useRef<string | null>(ragProjectId);

  React.useEffect(() => {
    activeRagProjectIdRef.current = ragProjectId;
    setRagIndexStatus(null);
  }, [ragProjectId]);

  const handleIndexRagCode = async () => {
    if (!ragProjectId || !onIndexRagProject || isIndexingRagCode) return;
    const targetProjectId = ragProjectId;
    setIsIndexingRagCode(true);
    setRagIndexStatus(null);
    try {
      await onIndexRagProject(targetProjectId);
      if (activeRagProjectIdRef.current === targetProjectId) {
        setRagIndexStatus({ kind: "success", message: t("composer.indexCodeSuccess") });
      }
    } catch {
      if (activeRagProjectIdRef.current === targetProjectId) {
        setRagIndexStatus({ kind: "error", message: t("composer.indexCodeFailed") });
      }
    } finally {
      setIsIndexingRagCode(false);
    }
  };
  const [ragOpen, setRagOpen] = React.useState(false);
  const [ragPos, setRagPos] = React.useState<{ top: number; left: number }>({ top: 0, left: 0 });
  const ragBtnRef = React.useRef<HTMLButtonElement>(null);
  const ragMenuRef = React.useRef<HTMLDivElement>(null);
  const taRef = React.useRef<HTMLTextAreaElement>(null);

  React.useEffect(() => {
    if (!ragOpen) return;
    const onDown = (e: MouseEvent) => {
      const target = e.target as Node;
      if (ragBtnRef.current?.contains(target) || ragMenuRef.current?.contains(target)) return;
      setRagOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setRagOpen(false);
    };
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [ragOpen]);
  const fileInputRef = React.useRef<HTMLInputElement>(null);
  const dragCounter = React.useRef(0);

  React.useEffect(() => {
    if (clearSignal > 0) {
      setValue("");
    }
  }, [clearSignal]);

  React.useEffect(() => {
    if (externalValue !== undefined && externalValue !== "") {
      setValue(externalValue);
      onExternalValueConsumed?.();
      taRef.current?.focus();
    }
  }, [externalValue, onExternalValueConsumed]);

  React.useEffect(() => {
    const ta = taRef.current;
    if (!ta) return;
    ta.style.height = "auto";
    ta.style.height = Math.min(Math.max(ta.scrollHeight, 30), maxHeight) + "px";
  }, [value, maxHeight]);

  function isFileAccepted(file: File, acceptProp: string): boolean {
    const rules = acceptProp
      .split(",")
      .map((s) => s.trim().toLowerCase())
      .filter(Boolean);
    if (rules.length === 0) return true;

    const mime = (file.type || "").toLowerCase();
    const name = file.name.toLowerCase();

    return rules.some((rule) => {
      if (rule.startsWith(".")) {
        return name.endsWith(rule);
      }
      if (rule.endsWith("/*")) {
        const prefix = rule.slice(0, -1);
        if (mime) return mime.startsWith(prefix);
        if (prefix === "image/") {
          return /\.(png|jpe?g|gif|webp|svg|bmp|ico|avif)$/.test(name);
        }
        if (prefix === "text/") {
          return /\.(txt|csv|json|xml|html?|css|js|ts|tsx|jsx|py|md|log|yaml|yml)$/.test(name);
        }
        return false;
      }
      if (mime) return mime === rule;
      if (rule === "application/pdf") return name.endsWith(".pdf");
      return false;
    });
  }

  function addFiles(list: FileList | File[]) {
    const incoming = Array.from(list);
    const valid: File[] = [];
    const rejected: File[] = [];

    for (const f of incoming) {
      if (isFileAccepted(f, accept)) {
        valid.push(f);
      } else {
        rejected.push(f);
      }
    }

    if (valid.length > 0) {
      const arr = valid.map((f) => ({
        id: crypto.randomUUID(),
        file: f,
        preview: f.type.startsWith("image/") ? URL.createObjectURL(f) : undefined,
      }));
      setFiles((prev) => [...prev, ...arr]);
    }

    if (rejected.length > 0) {
      setFileError(`Unsupported file type: ${rejected.map((f) => f.name).join(", ")}`);
    } else {
      setFileError(null);
    }
  }

  function removeFile(id: string) {
    setFiles((prev) => {
      const f = prev.find((x) => x.id === id);
      if (f?.preview) URL.revokeObjectURL(f.preview);
      return prev.filter((x) => x.id !== id);
    });
  }

  const ragProjectMissing = (ragMode === "code" || ragMode === "all") && !ragProjectId;
  const canSend = (value.trim().length > 0 || files.length > 0) && !ragProjectMissing;

  function submit() {
    if (!canSend) return;
    onSubmit?.(
      value,
      model,
      {
        effort: null,
        files: files.map((f) => f.file),
        command: null,
        webSearch,
      }
    );
    setValue("");
    files.forEach((f) => f.preview && URL.revokeObjectURL(f.preview));
    setFiles([]);
    if (taRef.current) taRef.current.style.height = "80px";
  }

  function handleKey(e: React.KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      submit();
    }
  }

  function onDragEnter(e: React.DragEvent) {
    e.preventDefault();
    dragCounter.current++;
    if (e.dataTransfer.types.includes("Files")) setDragOver(true);
  }
  function onDragLeave(e: React.DragEvent) {
    e.preventDefault();
    dragCounter.current--;
    if (dragCounter.current === 0) setDragOver(false);
  }
  function onDrop(e: React.DragEvent) {
    e.preventDefault();
    dragCounter.current = 0;
    setDragOver(false);
    if (e.dataTransfer.files.length) addFiles(e.dataTransfer.files);
  }

  return (
    <div
      className={cn("w-full max-w-3xl", className)}
      onDragEnter={onDragEnter}
      onDragLeave={onDragLeave}
      onDragOver={(e) => e.preventDefault()}
      onDrop={onDrop}
      style={{ willChange: "transform" }}
    >
      <div className="relative w-full flex flex-col items-center">
        <motion.div
          aria-hidden
          className="pointer-events-none absolute -inset-[2px] rounded-[30px] opacity-0 blur-[10px]"
          animate={{ opacity: dragOver ? 0.9 : 0 }}
          transition={{ duration: 0.25, ease: [0.22, 1, 0.36, 1] }}
          style={{
            background:
              "conic-gradient(from 0deg, #cd1c18, #ffa896, #cd1c18, #9b1313, #cd1c18)",
            willChange: "opacity",
          }}
        />

        <div
          className={cn(
            "group relative isolate flex w-full flex-col gap-2 overflow-hidden rounded-[28px] p-3 transition-all duration-150 ease-in-out",
            "border border-black/[0.08] bg-[radial-gradient(ellipse_90%_70%_at_50%_-10%,#ffffff_0%,#f4f4f5_72%)] text-base",
            "shadow-[0_1px_2px_rgba(0,0,0,.06),0_8px_24px_-12px_rgba(0,0,0,.08)]",
            "hover:border-black/[0.12] focus-within:border-black/[0.14]",
            "dark:border-white/[0.06] dark:bg-[radial-gradient(ellipse_90%_70%_at_50%_-10%,#15151b_0%,#0a0a0b_72%)]",
            "dark:shadow-[0_1px_2px_rgba(0,0,0,.4),0_8px_24px_-12px_rgba(0,0,0,.6)]",
            dragOver && "border-red-500/45"
          )}
        >
          <div
            aria-hidden
            className="pointer-events-none absolute inset-0 opacity-[0.04] mix-blend-overlay dark:opacity-[0.055]"
            style={{
              backgroundImage: LIQUID_MATTE_NOISE,
              backgroundSize: "240px 240px",
            }}
          />

          <div className="w-full min-w-0 relative z-20">
            <div className="relative grid w-full flex-1">
              {fileError && (
                <div
                  role="alert"
                  className="mb-2 flex items-center justify-between gap-2 rounded-lg border border-rose-500/25 bg-rose-500/10 px-2.5 py-1.5 text-[12px] text-rose-700 dark:text-rose-300"
                >
                  <span className="truncate">{fileError}</span>
                  <button
                    type="button"
                    onClick={() => setFileError(null)}
                    aria-label="Dismiss attachment error"
                    className="shrink-0 rounded p-0.5 hover:bg-rose-500/15 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-rose-500/70 cursor-pointer"
                  >
                    <IconX size={14} />
                  </button>
                </div>
              )}
              <AnimatePresence initial={false}>
                {files.length > 0 && (
                  <motion.div
                    initial={{ opacity: 0, height: 0 }}
                    animate={{ opacity: 1, height: "auto" }}
                    exit={{ opacity: 0, height: 0 }}
                    transition={{ duration: 0.2 }}
                    className="flex flex-wrap gap-3 px-2 pt-1 pb-4"
                  >
                    {files.map((f) => (
                      <motion.div
                        key={f.id}
                        layout
                        initial={{ opacity: 0, scale: 0.8 }}
                        animate={{ opacity: 1, scale: 1 }}
                        exit={{ opacity: 0, scale: 0.8 }}
                        transition={{ type: "spring", stiffness: 400, damping: 28 }}
                        className="group/file relative flex shrink-0 items-center justify-center"
                      >
                        {f.preview ? (
                          <button
                            type="button"
                            onClick={() => window.open(f.preview, "_blank")}
                            className="relative h-20 w-20 overflow-hidden rounded-xl border border-black/5 shadow-sm cursor-zoom-in focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500/70"
                          >
                            <img
                              src={f.preview}
                              alt={f.file.name}
                              className="h-full w-full object-cover"
                            />
                          </button>
                        ) : (
                          <div className="flex h-9 max-w-[150px] items-center gap-1.5 rounded-lg border border-black/5 dark:border-white/10 bg-black/5 dark:bg-white/5 px-2.5 shadow-sm">
                            <IconFileDescription size={16} className="shrink-0 text-slate-400 dark:text-white/60" />
                            <span className="truncate text-[11.5px] font-medium text-slate-700 dark:text-white/85">
                              {f.file.name}
                            </span>
                          </div>
                        )}
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            removeFile(f.id);
                          }}
                          aria-label={`Remove ${f.file.name}`}
                          className="absolute -right-2 -top-2 grid h-6 w-6 place-items-center rounded-full bg-slate-800 text-white shadow-md opacity-70 hover:opacity-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500/70"
                        >
                          <IconX size={14} stroke={2.5} />
                        </button>
                      </motion.div>
                    ))}
                  </motion.div>
                )}
              </AnimatePresence>

              <textarea
                ref={taRef}
                value={value}
                onChange={(e) => {
                  setValue(e.target.value);
                  onChange?.(e.target.value);
                }}
                onKeyDown={handleKey}
                placeholder={placeholder}
                aria-label="Chat input"
                className="w-full resize-none bg-transparent px-3 py-1 text-[16px] leading-snug text-black dark:text-white outline-none placeholder:text-black/40 dark:placeholder:text-white/45 md:text-base"
                style={{ minHeight: "44px", maxHeight }}
              />
            </div>
          </div>

          <div className="relative z-20 flex flex-wrap items-center gap-1.5 mt-auto w-full px-1">
            <div className="flex flex-wrap items-center gap-1">
              <button
                type="button"
                onClick={() => fileInputRef.current?.click()}
                aria-label="Attach files"
                className="grid h-8 w-8 place-items-center rounded-full text-slate-500 dark:text-white/65 cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500/70"
              >
                <IconPaperclip size={18} />
              </button>
              <button
                type="button"
                onClick={() => fileInputRef.current?.click()}
                aria-label="Attach images"
                className="grid h-8 w-8 place-items-center rounded-full text-slate-500 dark:text-white/65 cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500/70"
              >
                <IconPhoto size={18} />
              </button>
              <input
                ref={fileInputRef}
                type="file"
                multiple
                accept={accept}
                hidden
                onChange={(e) => {
                  if (e.target.files?.length) addFiles(e.target.files);
                  e.target.value = "";
                }}
              />

              <button
                type="button"
                onClick={() => setWebSearch((v) => !v)}
                aria-pressed={webSearch}
                aria-label="Toggle web search"
                title={webSearch ? "Web Search: ON" : "Web Search: OFF"}
                className={cn(
                  "flex items-center gap-1.5 h-7 px-3 rounded-full text-[11.5px] font-medium border transition-all cursor-pointer select-none",
                  webSearch
                    ? "border-blue-500/40 bg-blue-500/15 text-blue-600 dark:text-blue-400 shadow-[0_0_0_1px_rgba(59,130,246,0.18)]"
                    : "border-black/10 dark:border-white/15 bg-black/[0.03] dark:bg-white/[0.05] text-black/65 dark:text-white/75 hover:bg-black/[0.06] dark:hover:bg-white/10 hover:text-black dark:hover:text-white"
                )}
              >
                <IconWorld size={13.5} className={webSearch ? "text-blue-500 dark:text-blue-400" : ""} />
                <span>Search</span>
              </button>

              {onRagModeChange && (
                <div className="flex flex-wrap items-center gap-1.5">
                  <button
                    ref={ragBtnRef}
                    type="button"
                    aria-label="RAG mode"
                    aria-expanded={ragOpen}
                    onClick={() => {
                      if (!ragOpen && ragBtnRef.current) {
                        const r = ragBtnRef.current.getBoundingClientRect();
                        setRagPos({ top: r.top - 8, left: r.left });
                      }
                      setRagOpen((v) => !v);
                    }}
                    className={cn(
                      "flex items-center gap-1.5 h-7 px-3 rounded-full text-[11.5px] font-medium border transition-all cursor-pointer select-none",
                      ragMode !== "off"
                        ? "border-emerald-500/40 bg-emerald-500/12 text-emerald-700 dark:text-emerald-300 shadow-[0_0_0_1px_rgba(16,185,129,0.15)]"
                        : "border-black/10 dark:border-white/15 bg-black/[0.03] dark:bg-white/[0.05] text-black/70 dark:text-white/80 hover:bg-black/[0.06] dark:hover:bg-white/10 hover:text-black dark:hover:text-white"
                    )}
                  >
                    <IconSparkles size={13} className={ragMode !== "off" ? "text-emerald-500 dark:text-emerald-400" : "opacity-70"} />
                    <span>
                      {ragMode === "off"
                        ? "RAG: Off"
                        : ragMode === "documents"
                          ? "RAG: Docs"
                          : ragMode === "code"
                            ? "RAG: Code"
                            : "RAG: All"}
                    </span>
                    <IconChevronDown
                      size={12}
                      className={cn("opacity-60 transition-transform duration-150", ragOpen && "rotate-180")}
                    />
                  </button>

                  {ragOpen &&
                    typeof document !== "undefined" &&
                    createPortal(
                      <div
                        ref={ragMenuRef}
                        role="menu"
                        aria-label="RAG mode options"
                        style={{
                          position: "fixed",
                          top: ragPos.top,
                          left: ragPos.left,
                          transform: "translateY(-100%)",
                          zIndex: 9999,
                        }}
                        className="w-52 rounded-2xl border border-black/10 dark:border-white/15 bg-white/95 dark:bg-[#18181b]/95 backdrop-blur-xl shadow-xl p-1.5 text-black dark:text-white"
                      >
                        {(
                          [
                            { value: "off", label: "RAG: Off", desc: "Standard chat without retrieval" },
                            { value: "documents", label: "RAG: Documents", desc: "Search uploaded documents" },
                            { value: "code", label: "RAG: Code", desc: "Search indexed codebase" },
                            { value: "all", label: "RAG: All", desc: "Search docs & codebase" },
                          ] as const
                        ).map((opt) => {
                          const active = ragMode === opt.value;
                          return (
                            <button
                              key={opt.value}
                              type="button"
                              role="menuitemradio"
                              aria-checked={active}
                              onClick={() => {
                                onRagModeChange(opt.value);
                                setRagOpen(false);
                              }}
                              className={cn(
                                "w-full flex items-center justify-between gap-2 px-2.5 py-2 rounded-xl text-left transition-colors cursor-pointer",
                                active
                                  ? "bg-black/[0.06] dark:bg-white/[0.1]"
                                  : "hover:bg-black/[0.04] dark:hover:bg-white/[0.06]"
                              )}
                            >
                              <div className="min-w-0">
                                <div className="text-[12px] font-medium leading-tight">{opt.label}</div>
                                <div className="text-[10.5px] text-black/50 dark:text-white/50 truncate">
                                  {opt.desc}
                                </div>
                              </div>
                              {active && <IconCheck size={14} className="shrink-0 text-emerald-500 dark:text-emerald-400" />}
                            </button>
                          );
                        })}
                      </div>,
                      document.body
                    )}

                  {(ragMode === "documents" || ragMode === "all") && onRagDocumentIdChange && (
                    <div className="inline-flex items-center gap-1">
                      <select
                        aria-label="RAG document scope"
                        value={ragDocumentId ?? ""}
                        onChange={(e) => onRagDocumentIdChange(e.target.value || null)}
                        className="h-7 max-w-[130px] truncate rounded-full border border-black/10 dark:border-white/15 bg-black/[0.03] dark:bg-white/[0.06] px-2 text-[11px] text-black/75 dark:text-white/85 outline-none cursor-pointer"
                      >
                        <option value="" className="bg-white text-black dark:bg-[#141418] dark:text-white">All docs</option>
                        {ragDocuments.map((doc) => (
                          <option
                            key={doc.document_id}
                            value={doc.document_id}
                            hidden={doc.document_id === ragDocumentId}
                            className="bg-white text-black dark:bg-[#141418] dark:text-white"
                          >
                            {doc.filename}
                          </option>
                        ))}
                      </select>
                      {Boolean(ragDocumentId) && (
                        <button
                          type="button"
                          onClick={() => onRagDocumentIdChange(null)}
                          aria-label={t("composer.clearSelectedDoc")}
                          title={t("composer.clearSelection")}
                          className="grid h-6 w-6 place-items-center rounded-full border border-black/10 dark:border-white/15 bg-black/[0.03] dark:bg-white/[0.06] text-black/65 dark:text-white/75 hover:bg-black/[0.08] dark:hover:bg-white/[0.12] transition-colors cursor-pointer"
                        >
                          <IconX size={12} />
                        </button>
                      )}
                    </div>
                  )}

                  {(ragMode === "documents" || ragMode === "all") && onUploadRagDocument && (
                    <>
                      <input
                        ref={ragUploadInputRef}
                        type="file"
                        accept=".pdf,.txt,.md,.docx,.csv,.json,.html,.htm"
                        aria-label={t("composer.uploadDoc")}
                        className="hidden"
                        onChange={handleRagDocFileChange}
                      />
                      <button
                        type="button"
                        disabled={isUploadingRagDoc}
                        onClick={() => ragUploadInputRef.current?.click()}
                        className="flex items-center gap-1 h-7 px-2.5 rounded-full text-[11px] font-medium border border-black/10 dark:border-white/15 bg-black/[0.03] dark:bg-white/[0.06] text-black/75 dark:text-white/85 hover:bg-black/[0.06] dark:hover:bg-white/10 disabled:opacity-50 cursor-pointer"
                      >
                        {isUploadingRagDoc ? t("composer.uploadingDoc") : t("composer.uploadDoc")}
                      </button>
                      {ragUploadStatus && (
                        <span
                          role="status"
                          className={cn(
                            "inline-flex items-center gap-1 text-[11px] font-medium",
                            ragUploadStatus.kind === "success"
                              ? "text-emerald-700 dark:text-emerald-400"
                              : "text-red-600 dark:text-red-400"
                          )}
                        >
                          {ragUploadStatus.kind === "success" && <IconCheck size={13} className="shrink-0" />}
                          {ragUploadStatus.message}
                        </span>
                      )}
                    </>
                  )}

                  {(ragMode === "code" || ragMode === "all") && onRagProjectIdChange && (
                    <select
                      aria-label="RAG project scope"
                      value={ragProjectId ?? ""}
                      onChange={(e) => onRagProjectIdChange(e.target.value || null)}
                      className={cn(
                        "h-7 max-w-[130px] truncate rounded-full border px-2 text-[11px] outline-none cursor-pointer",
                        !ragProjectId
                          ? "border-amber-500/60 bg-amber-500/10 text-amber-700 dark:text-amber-300"
                          : "border-black/10 dark:border-white/15 bg-black/[0.03] dark:bg-white/[0.06] text-black/75 dark:text-white/85"
                      )}
                    >
                      <option value="" className="bg-white text-black dark:bg-[#141418] dark:text-white">Select project...</option>
                      {ragProjects.map((proj) => (
                        <option
                          key={proj.project_id}
                          value={proj.project_id}
                          className="bg-white text-black dark:bg-[#141418] dark:text-white"
                        >
                          {proj.name}
                        </option>
                      ))}
                    </select>
                  )}

                  {ragProjectMissing && (
                    <span role="alert" className="text-[11px] font-medium text-amber-700 dark:text-amber-400">
                      Select a project for RAG
                    </span>
                  )}

                  {(ragMode === "code" || ragMode === "all") && onIndexRagProject && (
                    <>
                      <button
                        type="button"
                        onClick={() => void handleIndexRagCode()}
                        disabled={!ragProjectId || isIndexingRagCode}
                        title={!ragProjectId ? t("composer.indexCodeSelectProject") : t("composer.indexCode")}
                        aria-label={isIndexingRagCode ? t("composer.indexingCode") : t("composer.indexCode")}
                        className="h-7 rounded-full border border-black/10 dark:border-white/15 bg-black/[0.03] dark:bg-white/[0.06] px-2.5 text-[11px] font-medium text-black/75 dark:text-white/85 hover:bg-black/[0.07] dark:hover:bg-white/[0.12] disabled:opacity-50 disabled:cursor-not-allowed transition-colors cursor-pointer"
                      >
                        {isIndexingRagCode ? t("composer.indexingCode") : t("composer.indexCode")}
                      </button>
                      {isIndexingRagCode && (
                        <span role="status" className="text-[11px] text-black/60 dark:text-white/70">
                          {t("composer.indexingCode")}
                        </span>
                      )}
                      {!isIndexingRagCode && ragIndexStatus && (
                        <span
                          role={ragIndexStatus.kind === "error" ? "alert" : "status"}
                          className={cn(
                            "text-[11px] font-medium",
                            ragIndexStatus.kind === "error"
                              ? "text-red-600 dark:text-red-400"
                              : "text-emerald-600 dark:text-emerald-400"
                          )}
                        >
                          {ragIndexStatus.message}
                        </span>
                      )}
                    </>
                  )}

                </div>
              )}
            </div>

            <div className="ml-auto flex items-center gap-2">
              {value.trim().length > 0 && (
                <TypingIndicator
                  className="text-black/50 dark:text-white/55 mr-1"
                  label="Typing prompt"
                />
              )}

              {!hideModel && (
                <ModelSelector
                  value={model}
                  onChange={(m) => {
                    setModel(m);
                    onModelChange?.(m);
                  }}
                />
              )}

              <motion.button
                type="button"
                onClick={isGenerating ? onStop : submit}
                disabled={isGenerating ? false : !canSend}
                aria-label={isGenerating ? "Stop generating" : "Send message"}
                title={isGenerating ? "Stop generating" : "Send message"}
                whileTap={{ scale: 0.92 }}
                transition={{ type: "spring", stiffness: 400, damping: 22 }}
                className={cn(
                  "grid h-8 w-8 place-items-center rounded-full transition-all ml-1 shrink-0 cursor-pointer",
                  "bg-[#010101] text-white hover:bg-[#1a1a1a]",
                  "disabled:bg-slate-200 disabled:text-slate-400 dark:disabled:bg-white/10 dark:disabled:text-white/30"
                )}
              >
                {isGenerating ? (
                  <span className="size-3 rounded-[2.5px] bg-current" />
                ) : (
                  <IconArrowUp size={16} stroke={2.5} />
                )}
              </motion.button>
            </div>
          </div>

          {(ragMode === "documents" || ragMode === "all") && (
            <p
              role="note"
              className="w-full text-[11px] leading-snug text-black/60 dark:text-white/60 px-1 pt-0.5"
            >
              {t("composer.ragAttachmentNotice")}
            </p>
          )}

          <AnimatePresence>
            {dragOver && (
              <motion.div
                initial={{ opacity: 0 }}
                animate={{ opacity: 1 }}
                exit={{ opacity: 0 }}
                transition={{ duration: 0.18 }}
                className="pointer-events-none absolute inset-0 z-30 grid place-items-center rounded-[28px] bg-white/40 dark:bg-black/50 backdrop-blur-[2px]"
              >
                <div className="flex items-center gap-2 rounded-full border border-black/10 bg-white px-5 py-2.5 text-sm font-semibold text-black shadow-xl">
                  <IconPaperclip size={16} />
                  Drop files here
                </div>
              </motion.div>
            )}
          </AnimatePresence>
        </div>
      </div>
    </div>
  );
}

const MODELS: ReadonlyArray<{
  id: LiquidModel;
  label: string;
  blurb: string;
  icon: React.ComponentType<{ size?: string | number; className?: string }>;
}> = [
  {
    id: "Qwen3-0.6B",
    label: "Qwen3-0.6B",
    blurb: "Local Ollama CPU model",
    icon: IconSparkles,
  },
];

type ModelMenuPosition = {
  top: number;
  left: number;
  width: number;
  maxHeight: number;
};

function ModelSelector({
  value,
  onChange,
}: {
  value: LiquidModel;
  onChange: (m: LiquidModel) => void;
}) {
  const [open, setOpen] = React.useState(false);
  const [menuPosition, setMenuPosition] = React.useState<ModelMenuPosition | null>(null);
  const wrapRef = React.useRef<HTMLDivElement>(null);
  const buttonRef = React.useRef<HTMLButtonElement>(null);
  const menuRef = React.useRef<HTMLDivElement>(null);
  const listboxId = React.useId();
  const current = MODELS.find((m) => m.id === value) ?? MODELS[0];
  const CurrentIcon = current.icon;

  const updateMenuPosition = React.useCallback(() => {
    const button = buttonRef.current;
    if (!button || typeof window === "undefined") return;
    const rect = button.getBoundingClientRect();
    const menuWidth = Math.min(240, window.innerWidth - 24);
    const left = Math.max(12, rect.right - menuWidth);
    const top = rect.top - 8;
    setMenuPosition({ top, left, width: menuWidth, maxHeight: 200 });
  }, []);

  React.useEffect(() => {
    if (!open) {
      setMenuPosition(null);
      return;
    }
    updateMenuPosition();
    function onDoc(e: MouseEvent) {
      const target = e.target as Node;
      if (wrapRef.current?.contains(target) || menuRef.current?.contains(target)) return;
      setOpen(false);
    }
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") setOpen(false);
    }
    document.addEventListener("mousedown", onDoc);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDoc);
      document.removeEventListener("keydown", onKey);
    };
  }, [open, updateMenuPosition]);

  const menu =
    open && menuPosition
      ? createPortal(
          <div
            ref={menuRef}
            role="listbox"
            id={listboxId}
            className="fixed z-[140] overflow-hidden rounded-2xl border border-black/10 dark:border-white/15 bg-white dark:bg-[#18181b]/95 dark:text-white backdrop-blur-xl p-1.5 shadow-xl"
            style={{
              top: menuPosition.top,
              left: menuPosition.left,
              width: menuPosition.width,
              maxHeight: menuPosition.maxHeight,
              transform: "translateY(-100%)",
            }}
          >
            <LayoutGroup id="liquid-model-menu">
              {MODELS.map((m) => {
                const Icon = m.icon;
                const selected = m.id === value;
                return (
                  <button
                    key={m.id}
                    type="button"
                    role="option"
                    aria-selected={selected}
                    onClick={() => {
                      onChange(m.id);
                      setOpen(false);
                    }}
                    className="flex w-full items-start gap-2.5 rounded-xl px-2.5 py-2 text-left hover:bg-black/5 dark:hover:bg-white/10 cursor-pointer"
                  >
                    <span className="mt-0.5 grid h-7 w-7 shrink-0 place-items-center rounded-lg bg-black/5 dark:bg-white/10">
                      <Icon size={14} />
                    </span>
                    <span className="min-w-0 flex-1">
                      <span className="flex items-center gap-1.5 text-xs font-semibold text-black dark:text-white">
                        {m.label}
                        {selected && <IconCheck size={12} stroke={3} />}
                      </span>
                      <span className="block text-[11px] text-black/55 dark:text-white/55">{m.blurb}</span>
                    </span>
                  </button>
                );
              })}
            </LayoutGroup>
          </div>,
          document.body
        )
      : null;

  return (
    <div ref={wrapRef} className="relative">
      <button
        ref={buttonRef}
        type="button"
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls={open ? listboxId : undefined}
        aria-label={`Model: ${current.label}`}
        onClick={() => setOpen((v) => !v)}
        className="inline-flex h-8 items-center gap-1.5 rounded-full px-2.5 text-[12px] font-medium text-slate-600 dark:text-white/75 hover:bg-black/5 dark:hover:bg-white/10 hover:text-black dark:hover:text-white transition-colors cursor-pointer"
      >
        <CurrentIcon size={15} />
        <span>{current.label}</span>
        <IconChevronDown size={13} />
      </button>
      {menu}
    </div>
  );
}
