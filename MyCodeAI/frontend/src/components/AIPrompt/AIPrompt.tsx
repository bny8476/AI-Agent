import { useEffect, useId, useRef, useState } from "react";
import { FileText, X } from "lucide-react";
import { AIModelSelector, DEMO_MODELS, type ModelSelection } from "./AIModelSelector";
import { AIVoice } from "./AIVoice";

export interface PromptCommand {
  id: string;
  label: string;
  description?: string;
  onSelect?: () => void;
}

export interface PromptAttachment {
  id: string;
  file: File;
}

export interface PromptModel {
  name: string;
  description?: string;
  efforts?: string[];
  defaultEffort?: string;
}

interface AIPromptProps {
  models?: PromptModel[];
  defaultModel?: string;
  placeholder?: string;
  headerText?: string;
  headerAction?: string;
  promotedModel?: string;
  onSubmit?: (
    value: string,
    model: string,
    options: {
      effort: string | null;
      files: File[];
      command: PromptCommand | null;
    }
  ) => void;
  commands?: PromptCommand[];
  externalValue?: string;
  onExternalValueConsumed?: () => void;
  popoverSide?: "top" | "bottom";
}

const DEFAULT_MENTIONS = [
  { id: "github", label: "GitHub", description: "Repos, issues & PRs" },
  { id: "slack", label: "Slack", description: "Channels & messages" },
  { id: "figma", label: "Figma", description: "Design tokens & frames" },
  { id: "notion", label: "Notion", description: "Docs & databases" },
  { id: "codebase", label: "Codebase", description: "Search project files" },
  { id: "web", label: "Web Search", description: "Live internet search" },
];

const DEFAULT_COMMANDS: PromptCommand[] = [
  { id: "summarize", label: "Summarize", description: "Shorten text or files" },
  { id: "translate", label: "Translate", description: "Into another language" },
  { id: "explain", label: "Explain", description: "Step by step, in plain words" },
  { id: "code", label: "Write code", description: "Functions, tests and fixes" },
];

const DEFAULT_MODELS: PromptModel[] = [
  {
    name: "Claude Opus 5.5",
    description: "Most capable, for complex work",
    efforts: ["Low", "Medium", "High", "Max"],
    defaultEffort: "High",
  },
  {
    name: "Claude Sonnet 5.5",
    description: "Fast and smart for everyday tasks",
    efforts: ["Low", "Medium", "High", "Max"],
    defaultEffort: "Medium",
  },
  {
    name: "Claude Fable 5.1",
    description: "Newest model, free to try this weekend",
    efforts: ["Low", "Medium", "High"],
    defaultEffort: "Medium",
  },
  {
    name: "Claude Haiku 5.5",
    description: "Fastest, no thinking step",
  },
];

const CLAUDE_ICON = (
  <svg
    aria-hidden="true"
    fill="#D57156"
    height="14"
    viewBox="0 0 256 257"
    width="14"
    xmlns="http://www.w3.org/2000/svg"
  >
    <path d="m50.228 170.321 50.357-28.257.843-2.463-.843-1.361h-2.462l-8.426-.518-28.775-.778-24.952-1.037-24.175-1.296-6.092-1.297L0 125.796l.583-3.759 5.12-3.434 7.324.648 16.202 1.101 24.304 1.685 17.629 1.037 26.118 2.722h4.148l.583-1.685-1.426-1.037-1.101-1.037-25.147-17.045-27.22-18.017-14.258-10.37-7.713-5.25-3.888-4.925-1.685-10.758 7-7.713 9.397.649 2.398.648 9.527 7.323 20.35 15.75L94.817 91.9l3.889 3.24 1.555-1.102.195-.777-1.75-2.917-14.453-26.118-15.425-26.572-6.87-11.018-1.814-6.61c-.648-2.723-1.102-4.991-1.102-7.778l7.972-10.823L71.42 0 82.05 1.426l4.472 3.888 6.61 15.101 10.694 23.786 16.591 32.34 4.861 9.592 2.592 8.879.973 2.722h1.685v-1.556l1.36-18.211 2.528-22.36 2.463-28.776.843-8.1 4.018-9.722 7.971-5.25 6.222 2.981 5.12 7.324-.713 4.73-3.046 19.768-5.962 30.98-3.889 20.739h2.268l2.593-2.593 10.499-13.934 17.628-22.036 7.778-8.749 9.073-9.657 5.833-4.601h11.018l8.1 12.055-3.628 12.443-11.342 14.388-9.398 12.184-13.48 18.147-8.426 14.518.778 1.166 2.01-.194 30.46-6.481 16.462-2.982 19.637-3.37 8.88 4.148.971 4.213-3.5 8.62-20.998 5.184-24.628 4.926-36.682 8.685-.454.324.519.648 16.526 1.555 7.065.389h17.304l32.21 2.398 8.426 5.574 5.055 6.805-.843 5.184-12.962 6.611-17.498-4.148-40.83-9.721-14-3.5h-1.944v1.167l11.666 11.406 21.387 19.314 26.767 24.887 1.36 6.157-3.434 4.86-3.63-.518-23.526-17.693-9.073-7.972-20.545-17.304h-1.36v1.814l4.73 6.935 25.017 37.59 1.296 11.536-1.814 3.76-6.481 2.268-7.13-1.297-14.647-20.544-15.1-23.138-12.185-20.739-1.49.843-7.194 77.448-3.37 3.953-7.778 2.981-6.48-4.925-3.436-7.972 3.435-15.749 4.148-20.544 3.37-16.333 3.046-20.285 1.815-6.74-.13-.454-1.49.194-15.295 20.999-23.267 31.433-18.406 19.702-4.407 1.75-7.648-3.954.713-7.064 4.277-6.286 25.47-32.405 15.36-20.092 9.917-11.6-.065-1.686h-.583L44.07 198.125l-12.055 1.555-5.185-4.86.648-7.972 2.463-2.593 20.35-13.999-.064.065Z" />
  </svg>
);

const formatSize = (bytes: number) => {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
};

function AttachmentChip({
  attachment,
  onRemove,
}: {
  attachment: PromptAttachment;
  onRemove: () => void;
}) {
  const { file } = attachment;
  const isImage = file.type.startsWith("image/");
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);

  useEffect(() => {
    if (!isImage) return;
    const url = URL.createObjectURL(file);
    setPreviewUrl(url);
    return () => URL.revokeObjectURL(url);
  }, [file, isImage]);

  return (
    <li className="flex h-11 max-w-52 items-center gap-2 rounded-xl bg-black/[0.04] py-1 pr-1.5 pl-1 ring-1 ring-black/5">
      <span className="flex size-9 shrink-0 items-center justify-center overflow-hidden rounded-md bg-black/5 text-black/50">
        {previewUrl ? (
          <img alt={file.name} className="size-full object-cover" src={previewUrl} />
        ) : (
          <FileText size={16} />
        )}
      </span>
      <span className="min-w-0 flex-1 leading-tight">
        <span className="block truncate text-xs text-black">{file.name}</span>
        <span className="block text-[10px] text-black/50 tabular-nums">
          {formatSize(file.size)}
        </span>
      </span>
      <button
        type="button"
        aria-label={`Remove ${file.name}`}
        onClick={onRemove}
        className="flex size-6 shrink-0 items-center justify-center rounded-full text-black/40 hover:bg-black/5 hover:text-black cursor-pointer"
      >
        <X size={13} />
      </button>
    </li>
  );
}

export function AIPrompt({
  models = DEFAULT_MODELS,
  placeholder = "Ask anything. Type / for commands",
  headerText = "Claude Fable 5.1 is free this weekend",
  headerAction = "Try it",
  promotedModel = "Claude Fable 5.1",
  onSubmit,
  commands = DEFAULT_COMMANDS,
  externalValue,
  onExternalValueConsumed,
  popoverSide = "top",
}: AIPromptProps) {
  const [value, setValue] = useState("");
  const [command, setCommand] = useState<PromptCommand | null>(null);
  const [menuIndex, setMenuIndex] = useState(0);
  const [menuDismissed, setMenuDismissed] = useState(false);
  const [attachments, setAttachments] = useState<PromptAttachment[]>([]);
  const [isDragging, setIsDragging] = useState(false);
  const [voiceOpen, setVoiceOpen] = useState(false);
  const [selection, setSelection] = useState<ModelSelection>({
    model: DEMO_MODELS[0].id,
    effort: DEMO_MODELS[0].defaultEffort ?? DEMO_MODELS[0].efforts[0].id,
  });
  const selectedModelObj = DEMO_MODELS.find((m) => m.id === selection.model) ?? DEMO_MODELS[0];
  const selectedModel = selectedModelObj.name;

  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const nextIdRef = useRef(0);
  const menuId = useId();

  useEffect(() => {
    if (externalValue) {
      setValue(externalValue);
      textareaRef.current?.focus();
      onExternalValueConsumed?.();
    }
  }, [externalValue, onExternalValueConsumed]);

  const pickModel = (next: PromptModel) => {
    const matched = DEMO_MODELS.find((m) => m.name === next.name);
    if (matched) {
      setSelection({
        model: matched.id,
        effort: matched.defaultEffort ?? matched.efforts[0].id,
      });
    }
  };

  const addFiles = (files: FileList | File[]) => {
    const list = Array.from(files);
    if (!list.length) return;
    setAttachments((prev) => [
      ...prev,
      ...list.map((file) => {
        nextIdRef.current += 1;
        return { id: `att-${nextIdRef.current}`, file };
      }),
    ]);
  };

  const slashQuery =
    !command && value.startsWith("/") && !/\s/.test(value)
      ? value.slice(1).toLowerCase()
      : null;
  const matches =
    slashQuery === null
      ? []
      : commands.filter((c) => c.label.toLowerCase().includes(slashQuery));
  const menuOpen = matches.length > 0 && !menuDismissed;
  const activeIndex = Math.min(menuIndex, Math.max(0, matches.length - 1));

  const atMatch = value.match(/(?:^|\s)@([^\s]*)$/);
  const mentionQuery = atMatch ? atMatch[1].toLowerCase() : null;
  const mentionMatches =
    mentionQuery === null
      ? []
      : DEFAULT_MENTIONS.filter((m) => m.label.toLowerCase().includes(mentionQuery));
  const mentionOpen = mentionMatches.length > 0 && !menuDismissed && !menuOpen;
  const activeMentionIndex = Math.min(menuIndex, Math.max(0, mentionMatches.length - 1));

  const pickMention = (label: string) => {
    setValue((prev) => prev.replace(/(?:^|\s)@([^\s]*)$/, (full) => (full.startsWith(" ") ? ` @${label} ` : `@${label} `)));
    setMenuIndex(0);
    textareaRef.current?.focus();
  };

  const canSend = value.trim().length > 0 || attachments.length > 0;

  const submit = () => {
    if (!canSend) return;
    onSubmit?.(value, selectedModel, {
      effort: selection.effort,
      files: attachments.map((a) => a.file),
      command,
    });
    setValue("");
    setAttachments([]);
    setCommand(null);
  };

  return (
    <div className="w-full max-w-[700px] py-2">
      <div
        data-name="Chat/Input Box"
        className="rounded-[22px] bg-black/[0.04] p-1"
      >
        {headerText && (
          <div className="flex h-9 items-center gap-2 pr-1.5 pl-3 text-xs">
            {CLAUDE_ICON}
            <p className="min-w-0 flex-1 truncate text-black/60">{headerText}</p>
            {headerAction && (
              <button
                type="button"
                disabled={selectedModel === promotedModel}
                onClick={() => {
                  const found = models.find((m) => m.name === promotedModel);
                  if (found) pickModel(found);
                  textareaRef.current?.focus();
                }}
                className="flex h-6 shrink-0 items-center gap-1 rounded-full px-2 font-medium text-black hover:bg-black/5 disabled:text-black/40 cursor-pointer"
              >
                {selectedModel === promotedModel ? "✓ In use" : headerAction}
              </button>
            )}
          </div>
        )}

        <div
          data-name="Message container"
          className={`relative flex flex-col rounded-[18px] bg-white ring-1 transition-shadow ${
            isDragging ? "ring-blue-500/60" : "ring-black/[0.08]"
          } shadow-[0_1px_2px_rgb(0_0_0/0.04),0_6px_20px_-10px_rgb(0_0_0/0.12)]`}
          onDragLeave={(e) => {
            if (!e.currentTarget.contains(e.relatedTarget as Node | null)) {
              setIsDragging(false);
            }
          }}
          onDragOver={(e) => {
            if (Array.from(e.dataTransfer.types).includes("Files")) {
              e.preventDefault();
              setIsDragging(true);
            }
          }}
          onDrop={(e) => {
            if (e.dataTransfer.files.length) {
              e.preventDefault();
              setIsDragging(false);
              addFiles(e.dataTransfer.files);
            }
          }}
        >
          {(attachments.length > 0 || command) && (
            <ul className="flex flex-wrap gap-2 px-3 pt-3">
              {command && (
                <li className="flex h-9 items-center gap-1.5 rounded-xl bg-blue-500/10 px-2.5 text-blue-600 text-xs font-medium">
                  <span>/ {command.label}</span>
                  <button
                    type="button"
                    onClick={() => setCommand(null)}
                    className="cursor-pointer hover:text-blue-800"
                  >
                    ×
                  </button>
                </li>
              )}
              {attachments.map((att) => (
                <AttachmentChip
                  key={att.id}
                  attachment={att}
                  onRemove={() =>
                    setAttachments((prev) => prev.filter((a) => a.id !== att.id))
                  }
                />
              ))}
            </ul>
          )}

          {menuOpen && (
            <div
              id={menuId}
              role="listbox"
              className="absolute inset-x-0 bottom-full z-20 mb-2 rounded-xl bg-white p-1 shadow-lg ring-1 ring-black/10"
            >
              {matches.map((c, i) => (
                <button
                  key={c.id}
                  type="button"
                  onMouseDown={(e) => e.preventDefault()}
                  onClick={() => {
                    if (c.onSelect) {
                      c.onSelect();
                    } else {
                      setCommand(c);
                    }
                    setValue("");
                    textareaRef.current?.focus();
                  }}
                  className={`flex w-full items-center gap-2 rounded-lg px-2.5 py-2 text-left text-sm cursor-pointer ${
                    i === activeIndex ? "bg-black/5" : "hover:bg-black/5"
                  }`}
                >
                  <span className="font-medium text-black">/ {c.label}</span>
                  {c.description && (
                    <span className="text-xs text-black/45">{c.description}</span>
                  )}
                </button>
              ))}
            </div>
          )}

          {mentionOpen && (
            <div
              role="listbox"
              aria-label="Mentions"
              className="absolute inset-x-0 bottom-full z-20 mb-2 rounded-xl bg-white p-1 shadow-lg ring-1 ring-black/10"
            >
              {mentionMatches.map((m, i) => (
                <button
                  key={m.id}
                  type="button"
                  onMouseDown={(e) => e.preventDefault()}
                  onClick={() => pickMention(m.label)}
                  className={`flex w-full items-center gap-2 rounded-lg px-2.5 py-2 text-left text-sm cursor-pointer ${
                    i === activeMentionIndex ? "bg-black/5" : "hover:bg-black/5"
                  }`}
                >
                  <span className="font-medium text-black">@{m.label}</span>
                  <span className="text-xs text-black/45">{m.description}</span>
                </button>
              ))}
            </div>
          )}

          <textarea
            ref={textareaRef}
            value={value}
            rows={3}
            placeholder={placeholder}
            onChange={(e) => {
              setValue(e.target.value);
              setMenuDismissed(false);
              setMenuIndex(0);
            }}
            onKeyDown={(e) => {
              if (menuOpen) {
                if (e.key === "ArrowDown") {
                  e.preventDefault();
                  setMenuIndex((activeIndex + 1) % matches.length);
                  return;
                }
                if (e.key === "ArrowUp") {
                  e.preventDefault();
                  setMenuIndex((activeIndex - 1 + matches.length) % matches.length);
                  return;
                }
                if (e.key === "Enter" || e.key === "Tab") {
                  e.preventDefault();
                  const picked = matches[activeIndex];
                  if (picked.onSelect) {
                    picked.onSelect();
                  } else {
                    setCommand(picked);
                  }
                  setValue("");
                  return;
                }
                if (e.key === "Escape") {
                  e.preventDefault();
                  setMenuDismissed(true);
                  return;
                }
              }
              if (mentionOpen) {
                if (e.key === "ArrowDown") {
                  e.preventDefault();
                  setMenuIndex((activeMentionIndex + 1) % mentionMatches.length);
                  return;
                }
                if (e.key === "ArrowUp") {
                  e.preventDefault();
                  setMenuIndex(
                    (activeMentionIndex - 1 + mentionMatches.length) % mentionMatches.length
                  );
                  return;
                }
                if (e.key === "Enter" || e.key === "Tab") {
                  e.preventDefault();
                  pickMention(mentionMatches[activeMentionIndex].label);
                  return;
                }
                if (e.key === "Escape") {
                  e.preventDefault();
                  setMenuDismissed(true);
                  return;
                }
              }
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                submit();
              }
            }}
            onPaste={(e) => {
              if (e.clipboardData.files.length) {
                e.preventDefault();
                addFiles(e.clipboardData.files);
              }
            }}
            className="min-h-[68px] w-full resize-none border-none bg-transparent px-4 pt-3.5 pb-1 text-[15px] text-black leading-relaxed placeholder:text-black/35 focus:outline-none"
          />

          <div className="flex items-center gap-1 px-2.5 pt-1 pb-2.5">
            <label
              className="flex size-8 shrink-0 cursor-pointer items-center justify-center rounded-full ring-1 ring-black/10 text-black/60 hover:bg-black/5 hover:text-black transition-colors"
              title="Attach files"
            >
              <input
                type="file"
                multiple
                className="sr-only"
                onChange={(e) => {
                  if (e.target.files?.length) addFiles(e.target.files);
                  e.target.value = "";
                }}
              />
              <span className="text-base leading-none">+</span>
            </label>

            <AIModelSelector
              models={DEMO_MODELS}
              value={selection}
              onChange={setSelection}
              popoverSide={popoverSide}
            />

            <div className="flex-1" />

            <button
              type="button"
              onClick={() => setVoiceOpen(true)}
              aria-label="Open voice mode"
              title="Voice mode"
              className="flex size-8 shrink-0 items-center justify-center rounded-full text-black/60 hover:bg-black/5 hover:text-black transition-colors cursor-pointer"
            >
              <svg
                viewBox="0 0 24 24"
                width="16"
                height="16"
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
                strokeLinecap="round"
                strokeLinejoin="round"
                aria-hidden="true"
              >
                <rect x="9" y="2" width="6" height="11" rx="3" />
                <path d="M5 10a7 7 0 0 0 14 0" />
                <path d="M12 17v5" />
              </svg>
            </button>

            <button
              type="button"
              disabled={!canSend}
              onClick={submit}
              aria-label="Send message"
              className={`flex size-8 shrink-0 items-center justify-center rounded-full transition-colors ${
                canSend
                  ? "bg-black text-white hover:bg-black/80 cursor-pointer"
                  : "bg-black/5 text-black/30 cursor-not-allowed"
              }`}
            >
              ↑
            </button>
          </div>
        </div>
      </div>

      {voiceOpen && (
        <AIVoice
          onClose={() => setVoiceOpen(false)}
          onSend={(dur) => {
            onSubmit?.(`Voice message (${Math.round(dur)}s)`, selectedModel, {
              effort: selection.effort,
              files: [],
              command: null,
            });
          }}
        />
      )}
    </div>
  );
}
