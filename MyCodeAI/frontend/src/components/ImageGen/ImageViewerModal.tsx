import { useState } from "react";
import { Download, Eraser, Link as LinkIcon, Maximize2, MessageSquare, Pencil, Scissors, Share, ThumbsDown, ThumbsUp, X } from "lucide-react";

interface ImageViewerModalProps {
  src: string;
  alt?: string;
  onClose: () => void;
  onApplyEdit: (instruction: string) => void;
}

export function ImageViewerModal({
  src,
  alt = "Generated image",
  onClose,
  onApplyEdit,
}: ImageViewerModalProps) {
  const [liked, setLiked] = useState<"up" | "down" | null>(null);
  const [editOpen, setEditOpen] = useState(false);
  const [editComment, setEditComment] = useState("");
  const [shareOpen, setShareOpen] = useState(false);
  const [copied, setCopied] = useState(false);

  function handleDownload() {
    const a = document.createElement("a");
    a.href = src;
    a.download = "agentra-image.png";
    a.click();
  }

  return (
    <div className="fixed inset-0 z-50 flex flex-col bg-white/95 backdrop-blur-md">
      <div className="flex items-center justify-between px-5 py-4">
        <button
          type="button"
          aria-label="Close image viewer"
          onClick={onClose}
          className="flex size-9 items-center justify-center rounded-full hover:bg-black/5 text-[#0d0d0d] cursor-pointer"
        >
          <X size={18} />
        </button>

        <div className="flex items-center gap-1.5">
          <button
            type="button"
            aria-label="Like"
            onClick={() => setLiked((l) => (l === "up" ? null : "up"))}
            className={`flex size-9 items-center justify-center rounded-full cursor-pointer ${
              liked === "up" ? "bg-black text-white" : "hover:bg-black/5 text-[#0d0d0d]"
            }`}
          >
            <ThumbsUp size={16} />
          </button>
          <button
            type="button"
            aria-label="Dislike"
            onClick={() => setLiked((l) => (l === "down" ? null : "down"))}
            className={`flex size-9 items-center justify-center rounded-full cursor-pointer ${
              liked === "down" ? "bg-black text-white" : "hover:bg-black/5 text-[#0d0d0d]"
            }`}
          >
            <ThumbsDown size={16} />
          </button>
          <button
            type="button"
            aria-label="Edit image"
            onClick={() => setEditOpen((e) => !e)}
            className={`flex size-9 items-center justify-center rounded-full cursor-pointer ${
              editOpen ? "bg-black text-white" : "hover:bg-black/5 text-[#0d0d0d]"
            }`}
          >
            <Pencil size={16} />
          </button>
          <button
            type="button"
            aria-label="Download image"
            onClick={handleDownload}
            className="flex size-9 items-center justify-center rounded-full hover:bg-black/5 text-[#0d0d0d] cursor-pointer"
          >
            <Download size={16} />
          </button>
          <button
            type="button"
            aria-label="Share image"
            onClick={() => setShareOpen(true)}
            className="flex size-9 items-center justify-center rounded-full hover:bg-black/5 text-[#0d0d0d] cursor-pointer"
          >
            <Share size={16} />
          </button>
        </div>
      </div>

      <div className="flex flex-1 flex-col items-center justify-center p-4 overflow-hidden">
        <img
          src={src}
          alt={alt}
          className="max-h-[68vh] max-w-[90vw] rounded-2xl object-contain shadow-xl"
        />

        {editOpen && (
          <div className="mt-4 flex w-full max-w-xl flex-col gap-2.5 rounded-2xl border border-[#ececef] bg-white p-3 shadow-lg">
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={() => {
                  onApplyEdit("Remove background");
                  onClose();
                }}
                className="flex items-center gap-1.5 rounded-full bg-[#f4f4f6] px-3 py-1.5 text-xs font-medium text-[#0d0d0d] hover:bg-[#e5e5ea] cursor-pointer"
              >
                <Scissors size={13} />
                Remove BG
              </button>
              <button
                type="button"
                onClick={() => {
                  onApplyEdit("Resize image to 16:9");
                  onClose();
                }}
                className="flex items-center gap-1.5 rounded-full bg-[#f4f4f6] px-3 py-1.5 text-xs font-medium text-[#0d0d0d] hover:bg-[#e5e5ea] cursor-pointer"
              >
                <Maximize2 size={13} />
                Resize
              </button>
              <button
                type="button"
                onClick={() => {
                  onApplyEdit("Erase selected object");
                  onClose();
                }}
                className="flex items-center gap-1.5 rounded-full bg-[#f4f4f6] px-3 py-1.5 text-xs font-medium text-[#0d0d0d] hover:bg-[#e5e5ea] cursor-pointer"
              >
                <Eraser size={13} />
                Erase
              </button>
            </div>

            <form
              onSubmit={(e) => {
                e.preventDefault();
                if (!editComment.trim()) return;
                onApplyEdit(editComment.trim());
                setEditComment("");
                onClose();
              }}
              className="flex items-center gap-2"
            >
              <MessageSquare size={15} className="text-[#8a8a8a] shrink-0" />
              <input
                type="text"
                value={editComment}
                onChange={(e) => setEditComment(e.target.value)}
                placeholder="Comment to change (e.g. Make the sky warmer)..."
                className="flex-1 bg-transparent text-sm text-[#0d0d0d] outline-none placeholder:text-[#9ca3af]"
              />
              <button
                type="submit"
                className="rounded-full bg-[#0d0d0f] px-3.5 py-1.5 text-xs font-medium text-white hover:bg-[#262626] cursor-pointer"
              >
                Apply
              </button>
            </form>
          </div>
        )}
      </div>

      {shareOpen && (
        <div
          className="fixed inset-0 z-60 flex items-center justify-center bg-black/40 backdrop-blur-[3px] p-4"
          onClick={() => setShareOpen(false)}
        >
          <div
            onClick={(e) => e.stopPropagation()}
            className="w-full max-w-[460px] rounded-[22px] bg-white p-5 shadow-2xl ring-1 ring-black/10"
          >
            <div className="flex items-center justify-between pb-3 border-b border-[#ececef]">
              <span className="text-[14px] font-semibold uppercase tracking-wide text-[#0d0d0d]">
                {alt || "Generated Image"}
              </span>
              <button
                type="button"
                aria-label="Close share modal"
                onClick={() => setShareOpen(false)}
                className="text-[#8a8a8a] hover:text-[#0d0d0d] cursor-pointer"
              >
                <X size={16} />
              </button>
            </div>

            <div className="flex justify-center py-5">
              <img
                src={src}
                alt={alt}
                className="h-[220px] w-[180px] rounded-2xl object-cover shadow-md"
              />
            </div>

            <div className="flex items-center justify-center gap-6 pt-1">
              <button
                type="button"
                onClick={() => {
                  void navigator.clipboard?.writeText(window.location.href);
                  setCopied(true);
                  setTimeout(() => setCopied(false), 1800);
                }}
                className="flex flex-col items-center gap-1.5 cursor-pointer"
              >
                <span className="flex size-11 items-center justify-center rounded-full bg-[#f4f4f6] text-[#0d0d0d] hover:bg-[#e5e5ea]">
                  <LinkIcon size={18} />
                </span>
                <span className="text-[11px] text-[#525252]">
                  {copied ? "Copied!" : "Copy link"}
                </span>
              </button>

              <button
                type="button"
                onClick={() => setShareOpen(false)}
                className="flex flex-col items-center gap-1.5 cursor-pointer"
              >
                <span className="flex size-11 items-center justify-center rounded-full bg-[#f4f4f6] text-[#0d0d0d] hover:bg-[#e5e5ea]">
                  <svg viewBox="0 0 24 24" width="18" height="18" fill="currentColor">
                    <path d="M18.244 2.25h3.308l-7.227 8.26 8.502 11.24H16.17l-5.214-6.817L4.99 21.75H1.68l7.73-8.835L1.254 2.25H8.08l4.713 6.231zm-1.161 17.52h1.833L7.084 4.126H5.117z" />
                  </svg>
                </span>
                <span className="text-[11px] text-[#525252]">X</span>
              </button>

              <button
                type="button"
                onClick={() => setShareOpen(false)}
                className="flex flex-col items-center gap-1.5 cursor-pointer"
              >
                <span className="flex size-11 items-center justify-center rounded-full bg-[#0a66c2] text-white">
                  <svg viewBox="0 0 24 24" width="18" height="18" fill="currentColor">
                    <path d="M19 3a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h14m-.5 15.5v-5.3a3.26 3.26 0 0 0-3.26-3.26c-.85 0-1.84.52-2.28 1.3v-1.11h-2.79v8.37h2.79v-4.93c0-.77.62-1.4 1.39-1.4a1.4 1.4 0 0 1 1.4 1.4v4.93h2.75M6.88 8.56a1.68 1.68 0 0 0 1.68-1.68c0-.93-.75-1.69-1.68-1.69a1.69 1.69 0 0 0-1.69 1.69c0 .93.76 1.68 1.69 1.68m1.39 9.94v-8.37H5.5v8.37h2.77z" />
                  </svg>
                </span>
                <span className="text-[11px] text-[#525252]">LinkedIn</span>
              </button>

              <button
                type="button"
                onClick={() => setShareOpen(false)}
                className="flex flex-col items-center gap-1.5 cursor-pointer"
              >
                <span className="flex size-11 items-center justify-center rounded-full bg-[#ff4500] text-white">
                  <svg viewBox="0 0 24 24" width="20" height="20" fill="currentColor">
                    <path d="M12 0A12 12 0 0 0 0 12a12 12 0 0 0 12 12 12 12 0 0 0 12-12A12 12 0 0 0 12 0zm5.01 4.744c.688 0 1.25.561 1.25 1.249a1.25 1.25 0 0 1-2.498.056l-2.597-.547-.8 3.747c1.824.07 3.48.632 4.674 1.488.308-.309.73-.491 1.207-.491.968 0 1.754.786 1.754 1.754 0 .716-.435 1.333-1.01 1.614a3.111 3.111 0 0 1 .042.52c0 2.694-3.13 4.87-7.004 4.87-3.874 0-7.004-2.176-7.004-4.87 0-.183.015-.366.043-.534A1.748 1.748 0 0 1 4.028 12c0-.968.786-1.754 1.754-1.754.463 0 .898.196 1.207.49 1.207-.883 2.878-1.43 4.744-1.487l.885-4.182a.342.342 0 0 1 .14-.197.35.35 0 0 1 .238-.042l2.906.617a1.214 1.214 0 0 1 1.108-.701zM9.25 12C8.561 12 8 12.562 8 13.25c0 .687.561 1.248 1.25 1.248.687 0 1.248-.561 1.248-1.249 0-.688-.561-1.249-1.249-1.249zm5.5 0c-.687 0-1.248.561-1.248 1.25 0 .687.561 1.248 1.249 1.248.688 0 1.249-.561 1.249-1.249 0-.687-.562-1.249-1.25-1.249zm-5.466 3.99a.327.327 0 0 0-.231.094.33.33 0 0 0 0 .463c.842.842 2.484.913 2.961.913.477 0 2.105-.056 2.961-.913a.361.361 0 0 0 .029-.463.33.33 0 0 0-.464 0c-.547.533-1.684.73-2.512.73-.828 0-1.979-.196-2.512-.73a.326.326 0 0 0-.232-.095z" />
                  </svg>
                </span>
                <span className="text-[11px] text-[#525252]">Reddit</span>
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
