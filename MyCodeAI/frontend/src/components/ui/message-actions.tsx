import { useState } from "react";
import { Check, Copy, RefreshCw, ThumbsDown, ThumbsUp } from "lucide-react";

export interface MessageActionsProps {
  content: string;
  onRegenerate?: () => void;
}

/**
 * Compact action bar for assistant messages: Copy, Rate (up/down), and Regenerate.
 * Each action confirms itself with a brief visual state change.
 */
export function MessageActions({ content, onRegenerate }: MessageActionsProps) {
  const [copied, setCopied] = useState(false);
  const [rating, setRating] = useState<"up" | "down" | null>(null);
  const [regenerating, setRegenerating] = useState(false);

  function handleCopy() {
    navigator.clipboard?.writeText(content);
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1800);
  }

  function handleRegenerate() {
    setRegenerating(true);
    onRegenerate?.();
    window.setTimeout(() => setRegenerating(false), 900);
  }

  return (
    <div className="flex items-center gap-1 text-[#8a8a8a] pt-1">
      <button
        type="button"
        title={copied ? "Copied" : "Copy"}
        aria-label={copied ? "Copied" : "Copy response"}
        onClick={handleCopy}
        className={`inline-flex items-center gap-1 p-1.5 rounded-full transition-colors cursor-pointer ${
          copied
            ? "text-emerald-600 dark:text-emerald-400 bg-emerald-500/10"
            : "hover:bg-black/5 dark:hover:bg-white/10 hover:text-[#0d0d0d] dark:hover:text-white"
        }`}
      >
        {copied ? <Check className="size-3.5" /> : <Copy className="size-3.5" />}
      </button>

      <button
        type="button"
        title="Good response"
        aria-label="Good response"
        aria-pressed={rating === "up"}
        onClick={() => setRating((prev) => (prev === "up" ? null : "up"))}
        className={`p-1.5 rounded-full transition-colors cursor-pointer ${
          rating === "up"
            ? "text-emerald-600 dark:text-emerald-400 bg-emerald-500/10"
            : "hover:bg-black/5 dark:hover:bg-white/10 hover:text-[#0d0d0d] dark:hover:text-white"
        }`}
      >
        <ThumbsUp className="size-3.5" />
      </button>

      <button
        type="button"
        title="Bad response"
        aria-label="Bad response"
        aria-pressed={rating === "down"}
        onClick={() => setRating((prev) => (prev === "down" ? null : "down"))}
        className={`p-1.5 rounded-full transition-colors cursor-pointer ${
          rating === "down"
            ? "text-rose-600 dark:text-rose-400 bg-rose-500/10"
            : "hover:bg-black/5 dark:hover:bg-white/10 hover:text-[#0d0d0d] dark:hover:text-white"
        }`}
      >
        <ThumbsDown className="size-3.5" />
      </button>

      <button
        type="button"
        title="Regenerate"
        aria-label="Regenerate response"
        onClick={handleRegenerate}
        className="p-1.5 rounded-full hover:bg-black/5 dark:hover:bg-white/10 hover:text-[#0d0d0d] dark:hover:text-white transition-colors cursor-pointer"
      >
        <RefreshCw className={`size-3.5 ${regenerating ? "animate-spin text-sky-500" : ""}`} />
      </button>
    </div>
  );
}
