import { Copy, MoreHorizontal, RefreshCw, Share, ThumbsDown, ThumbsUp } from "lucide-react";

export interface MessageActionsProps {
  onFeedback?: (type: "good" | "bad") => void;
  onCopy?: () => void;
  onShare?: () => void;
  onRegenerate?: () => void;
  onMore?: () => void;
  disabled?: boolean;
}

export function AssistantActionBar({
  onFeedback,
  onCopy,
  onShare,
  onRegenerate,
  onMore,
  disabled = false,
}: MessageActionsProps) {
  return (
    <div className="flex items-center gap-1 text-[#8a8a8a] pt-0.5">
      <button
        type="button"
        title="Good response"
        disabled={disabled}
        onClick={() => onFeedback?.("good")}
        className="p-1.5 rounded-full hover:bg-[#f5f5f5] hover:text-[#0d0d0d] cursor-pointer disabled:opacity-40 disabled:cursor-not-allowed"
      >
        <ThumbsUp className="size-3.5" />
      </button>
      <button
        type="button"
        title="Bad response"
        disabled={disabled}
        onClick={() => onFeedback?.("bad")}
        className="p-1.5 rounded-full hover:bg-[#f5f5f5] hover:text-[#0d0d0d] cursor-pointer disabled:opacity-40 disabled:cursor-not-allowed"
      >
        <ThumbsDown className="size-3.5" />
      </button>
      <button
        type="button"
        title="Copy"
        disabled={disabled}
        onClick={() => onCopy?.()}
        className="p-1.5 rounded-full hover:bg-[#f5f5f5] hover:text-[#0d0d0d] cursor-pointer disabled:opacity-40 disabled:cursor-not-allowed"
      >
        <Copy className="size-3.5" />
      </button>
      <button
        type="button"
        title="Share"
        disabled={disabled}
        onClick={() => onShare?.()}
        className="p-1.5 rounded-full hover:bg-[#f5f5f5] hover:text-[#0d0d0d] cursor-pointer disabled:opacity-40 disabled:cursor-not-allowed"
      >
        <Share className="size-3.5" />
      </button>
      <button
        type="button"
        title="Regenerate"
        disabled={disabled}
        onClick={() => onRegenerate?.()}
        className="p-1.5 rounded-full hover:bg-[#f5f5f5] hover:text-[#0d0d0d] cursor-pointer disabled:opacity-40 disabled:cursor-not-allowed"
      >
        <RefreshCw className="size-3.5" />
      </button>
      <button
        type="button"
        title="More"
        disabled={disabled}
        onClick={() => onMore?.()}
        className="p-1.5 rounded-full hover:bg-[#f5f5f5] hover:text-[#0d0d0d] cursor-pointer disabled:opacity-40 disabled:cursor-not-allowed"
      >
        <MoreHorizontal className="size-3.5" />
      </button>
    </div>
  );
}
