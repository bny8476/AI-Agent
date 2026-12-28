import { useState } from "react";
import {
  AlignLeft,
  Bold,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  Code,
  Download,
  ExternalLink,
  Italic,
  Link2,
  Maximize2,
  Minimize2,
  Plus,
  Sparkles,
  Strikethrough,
  X,
} from "lucide-react";

export interface DocumentSlide {
  id: string;
  title: string;
  subtitle?: string;
  bullets?: string[];
  accent?: string;
  slideNumber: number;
}

export interface DocumentArtifact {
  id: string;
  filename: string;
  sizeLabel: string;
  kind: "document" | "slides";
  title: string;
  sections?: {
    heading?: string;
    paragraphs?: string[];
    quote?: string;
    bullets?: string[];
  }[];
  slides?: DocumentSlide[];
  rawContent: string;
}

interface DocumentPreviewProps {
  doc: DocumentArtifact;
  onClose: () => void;
  isExpanded?: boolean;
  onToggleExpand?: () => void;
  onAskToEdit?: (selectedText: string) => void;
}

const ZOOM_PRESETS = [25, 50, 75, 100, 150, 200];

export function DocumentPreview({
  doc,
  onClose,
  isExpanded = false,
  onToggleExpand,
  onAskToEdit,
}: DocumentPreviewProps) {
  const [activeSlideIndex, setActiveSlideIndex] = useState(0);
  const [selectedText, setSelectedText] = useState("");
  const [toolbarPos, setToolbarPos] = useState<{ top: number; left: number } | null>(null);
  const [zoom, setZoom] = useState(100);
  const [zoomMenuOpen, setZoomMenuOpen] = useState(false);

  const slides = doc.slides ?? [];
  const activeSlide = slides[activeSlideIndex];

  const handleDownload = () => {
    const blob = new Blob([doc.rawContent], { type: "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = doc.filename;
    a.click();
    URL.revokeObjectURL(url);
  };

  const handleOpenNewTab = () => {
    const win = window.open("", "_blank");
    if (!win) return;
    win.document.title = doc.filename || "Document";
    const style = win.document.createElement("style");
    style.textContent =
      "body{font-family:system-ui,sans-serif;max-width:760px;margin:40px auto;padding:0 20px;line-height:1.6;color:#111}pre{white-space:pre-wrap;font-family:inherit}";
    win.document.head.appendChild(style);
    win.document.title = doc.filename || "Document";
    const h1 = win.document.createElement("h1");
    h1.textContent = doc.title || "";
    const pre = win.document.createElement("pre");
    pre.textContent = doc.rawContent || "";
    win.document.body.replaceChildren(h1, pre);
    win.document.close();
  };

  const handleMouseUp = () => {
    const sel = window.getSelection();
    const text = sel?.toString().trim() ?? "";
    if (text.length > 0 && sel && sel.rangeCount > 0) {
      const range = sel.getRangeAt(0);
      const rect = range.getBoundingClientRect();
      setSelectedText(text);
      setToolbarPos({
        top: rect.bottom + 8,
        left: Math.max(16, Math.min(rect.left, window.innerWidth - 360)),
      });
    } else {
      setSelectedText("");
      setToolbarPos(null);
    }
  };

  return (
    <div className="flex flex-col h-full w-full bg-[#f5f5f5] dark:bg-[#0b0b0d] rounded-none border-none shadow-none overflow-hidden">
      {/* Top Header */}
      <div className="flex items-center justify-between px-5 py-3.5 border-b border-[#f0f0f0] dark:border-[#262626] shrink-0">
        <div className="flex items-center gap-2.5 min-w-0">
          <span className="font-['Manrope:SemiBold'] font-semibold text-[15px] text-[#0d0d0d] dark:text-white truncate">
            {doc.filename}
          </span>
        </div>

        <div className="flex items-center gap-2 shrink-0">
          {/* Zoom Control */}
          <div className="relative">
            <button
              type="button"
              onClick={() => setZoomMenuOpen((v) => !v)}
              className="flex items-center gap-1.5 px-3 py-1.5 rounded-full border border-[#e5e5e5] dark:border-[#333] bg-white dark:bg-[#1f1f1f] hover:bg-[#f7f7f7] dark:hover:bg-[#2a2a2a] text-[13px] font-medium text-[#0d0d0d] dark:text-white transition-colors cursor-pointer"
            >
              <span>{zoom}%</span>
              <ChevronDown className="size-3.5 text-[#555] dark:text-[#a3a3a3]" />
            </button>

            {zoomMenuOpen && (
              <div className="absolute right-0 mt-1.5 w-[140px] rounded-[12px] bg-[#1f1f1f] text-white shadow-xl border border-[#333] py-1.5 z-50 text-[13px]">
                <button
                  type="button"
                  onClick={() => {
                    setZoom((z) => Math.min(200, z + 25));
                    setZoomMenuOpen(false);
                  }}
                  className="w-full text-left px-3.5 py-1.5 hover:bg-[#333] transition-colors cursor-pointer"
                >
                  Zoom in
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setZoom((z) => Math.max(25, z - 25));
                    setZoomMenuOpen(false);
                  }}
                  className="w-full text-left px-3.5 py-1.5 hover:bg-[#333] transition-colors cursor-pointer"
                >
                  Zoom out
                </button>
                <div className="my-1 border-t border-[#333]" />
                <button
                  type="button"
                  onClick={() => {
                    setZoom(100);
                    setZoomMenuOpen(false);
                  }}
                  className="w-full text-left px-3.5 py-1.5 hover:bg-[#333] transition-colors cursor-pointer"
                >
                  Zoom to fit
                </button>
                {ZOOM_PRESETS.map((preset) => (
                  <button
                    key={preset}
                    type="button"
                    onClick={() => {
                      setZoom(preset);
                      setZoomMenuOpen(false);
                    }}
                    className={`w-full text-left px-3.5 py-1.5 hover:bg-[#333] transition-colors cursor-pointer ${
                      zoom === preset ? "font-semibold text-[#60a5fa]" : ""
                    }`}
                  >
                    {preset}%
                  </button>
                ))}
              </div>
            )}
          </div>

          {/* Open in New Tab */}
          <button
            type="button"
            onClick={handleOpenNewTab}
            title="Open in new tab"
            className="flex items-center gap-1 px-2.5 py-1.5 rounded-full border border-[#e5e5e5] dark:border-[#333] bg-white dark:bg-[#1f1f1f] hover:bg-[#f7f7f7] dark:hover:bg-[#2a2a2a] text-[13px] font-medium text-[#0d0d0d] dark:text-white transition-colors cursor-pointer"
          >
            <Plus className="size-3.5" />
            <ExternalLink className="size-3.5" />
          </button>

          {/* Expand / Collapse Side Panel */}
          {onToggleExpand && (
            <button
              type="button"
              onClick={onToggleExpand}
              title={isExpanded ? "Show chat panel" : "Expand preview"}
              className="size-8 rounded-full border border-[#e5e5e5] dark:border-[#333] bg-white dark:bg-[#1f1f1f] flex items-center justify-center text-[#333] dark:text-white hover:bg-[#f5f5f5] dark:hover:bg-[#2a2a2a] transition-colors cursor-pointer"
            >
              {isExpanded ? (
                <Minimize2 className="size-4" />
              ) : (
                <Maximize2 className="size-4" />
              )}
            </button>
          )}

          <button
            type="button"
            onClick={handleDownload}
            className="flex items-center gap-1.5 px-3.5 py-1.5 rounded-full bg-[#0d0d0d] dark:bg-white hover:bg-[#262626] dark:hover:bg-[#e5e5e5] text-[13px] font-medium text-white dark:text-[#0d0d0d] transition-colors cursor-pointer"
          >
            <span>Download</span>
            <Download className="size-3.5" />
          </button>

          <button
            type="button"
            onClick={onClose}
            title="Close preview"
            className="size-8 rounded-full flex items-center justify-center text-[#777] dark:text-[#a3a3a3] hover:bg-[#f5f5f5] dark:hover:bg-[#262626] hover:text-[#0d0d0d] dark:hover:text-white transition-colors cursor-pointer"
          >
            <X className="size-4" />
          </button>
        </div>
      </div>

      {/* Body */}
      {doc.kind === "slides" && slides.length > 0 ? (
        <div className="flex-1 flex flex-col justify-between p-5 overflow-y-auto bg-[#fafafa]">
          {/* Active Slide Canvas */}
          <div className="flex-1 flex items-center justify-center min-h-[300px]">
            <div className="w-full max-w-[680px] aspect-[16/9] bg-white rounded-[16px] border border-[#e6e6e6] shadow-sm p-8 flex flex-col justify-between relative overflow-hidden">
              <div className="flex items-center justify-between text-[11px] text-[#8a8a8a] font-medium">
                <span>{doc.title}</span>
                <span>On A Roll</span>
              </div>

              <div className="my-auto">
                <h2 className="font-['Manrope:Bold'] font-bold text-[26px] text-[#0d0d0d] mb-2">
                  {activeSlide?.title}
                </h2>
                {activeSlide?.subtitle && (
                  <p className="text-[13px] text-[#6b7280] max-w-[460px] leading-[1.5] mb-4">
                    {activeSlide.subtitle}
                  </p>
                )}
                {activeSlide?.bullets && activeSlide.bullets.length > 0 && (
                  <ul className="space-y-1.5 text-[13px] text-[#262626] list-disc pl-5">
                    {activeSlide.bullets.map((b, i) => (
                      <li key={i}>{b}</li>
                    ))}
                  </ul>
                )}
              </div>

              <div className="flex items-center justify-between text-[11px] text-[#8a8a8a] pt-3 border-t border-[#f0f0f0]">
                <span>{activeSlide?.title}</span>
                <span>{activeSlide?.slideNumber}</span>
              </div>
            </div>
          </div>

          {/* Slide Navigation Arrows */}
          <div className="flex items-center justify-center gap-2 my-3">
            <button
              type="button"
              disabled={activeSlideIndex === 0}
              onClick={() => setActiveSlideIndex((i) => Math.max(0, i - 1))}
              className="size-8 rounded-full border border-[#e5e5e5] bg-white flex items-center justify-center text-[#333] hover:bg-[#f5f5f5] disabled:opacity-40 cursor-pointer"
            >
              <ChevronLeft className="size-4" />
            </button>
            <button
              type="button"
              disabled={activeSlideIndex === slides.length - 1}
              onClick={() =>
                setActiveSlideIndex((i) => Math.min(slides.length - 1, i + 1))
              }
              className="size-8 rounded-full border border-[#e5e5e5] bg-white flex items-center justify-center text-[#333] hover:bg-[#f5f5f5] disabled:opacity-40 cursor-pointer"
            >
              <ChevronRight className="size-4" />
            </button>
          </div>

          {/* Slide Thumbnails Strip */}
          <div className="flex items-center gap-3 overflow-x-auto pb-1">
            {slides.map((slide, idx) => (
              <button
                key={slide.id}
                type="button"
                onClick={() => setActiveSlideIndex(idx)}
                className={`shrink-0 w-[136px] aspect-[16/9] rounded-[10px] p-2.5 text-left transition-all cursor-pointer flex flex-col justify-between ${
                  idx === activeSlideIndex
                    ? "border-2 border-[#3b82f6] bg-white shadow-sm"
                    : "border border-[#e5e5e5] bg-white hover:border-[#c4c4c4]"
                }`}
                style={
                  slide.accent && idx === 0
                    ? { backgroundColor: slide.accent, color: "#fff" }
                    : undefined
                }
              >
                <span className="text-[10px] font-semibold line-clamp-2">
                  {slide.title}
                </span>
                <span className="text-[9px] opacity-60">Slide {slide.slideNumber}</span>
              </button>
            ))}
          </div>
        </div>
      ) : (
        /* Rich Document Canvas */
        <div
          onMouseUp={handleMouseUp}
          className="flex-1 overflow-y-auto px-8 py-7 text-[#1a1a1a] dark:text-[#e5e5e5] selection:bg-[#bfdbfe] selection:text-[#0d0d0d]"
        >
          <div
            className="max-w-[680px] mx-auto space-y-5 origin-top transition-transform"
            style={{ transform: `scale(${zoom / 100})` }}
          >
            <h1 className="font-['Manrope:Bold'] font-bold text-[24px] leading-[1.25] text-[#0d0d0d] dark:text-white">
              {doc.title}
            </h1>

            {(doc.sections ?? []).map((sec, idx) => (
              <div key={idx} className="space-y-2.5">
                {sec.heading && (
                  <h2 className="font-['Manrope:SemiBold'] font-semibold text-[17px] text-[#0d0d0d] dark:text-white pt-2">
                    {sec.heading}
                  </h2>
                )}
                {sec.paragraphs?.map((p, pIdx) => (
                  <p key={pIdx} className="text-[14px] leading-[1.65] text-[#262626] dark:text-[#d4d4d4]">
                    {p}
                  </p>
                ))}
                {sec.quote && (
                  <blockquote className="text-[13.5px] leading-[1.6] text-[#4b5563] dark:text-[#a3a3a3] border-l-2 border-[#d1d5db] dark:border-[#404040] pl-3.5 italic">
                    {sec.quote}
                  </blockquote>
                )}
                {sec.bullets && sec.bullets.length > 0 && (
                  <ul className="list-disc pl-5 space-y-1 text-[14px] leading-[1.6] text-[#262626] dark:text-[#d4d4d4]">
                    {sec.bullets.map((b, bIdx) => (
                      <li key={bIdx}>{b}</li>
                    ))}
                  </ul>
                )}
              </div>
            ))}
          </div>

          {/* Floating Selection Toolbar */}
          {toolbarPos && selectedText && (
            <div
              style={{ top: toolbarPos.top, left: toolbarPos.left }}
              className="fixed z-50 flex items-center gap-1 bg-white border border-[#e5e5e5] rounded-full shadow-lg px-2.5 py-1.5"
            >
              <button
                type="button"
                className="flex items-center gap-1 px-2 py-1 text-[12px] font-medium text-[#333] hover:bg-[#f5f5f5] rounded-full cursor-pointer"
              >
                <span>14</span>
                <ChevronDown className="size-3" />
              </button>
              <div className="w-px h-4 bg-[#e5e5e5] mx-0.5" />
              <button type="button" className="p-1.5 hover:bg-[#f5f5f5] rounded-full text-[#333] cursor-pointer">
                <Bold className="size-3.5" />
              </button>
              <button type="button" className="p-1.5 hover:bg-[#f5f5f5] rounded-full text-[#333] cursor-pointer">
                <Italic className="size-3.5" />
              </button>
              <button type="button" className="p-1.5 hover:bg-[#f5f5f5] rounded-full text-[#333] cursor-pointer">
                <Strikethrough className="size-3.5" />
              </button>
              <button type="button" className="p-1.5 hover:bg-[#f5f5f5] rounded-full text-[#333] cursor-pointer">
                <Code className="size-3.5" />
              </button>
              <button type="button" className="p-1.5 hover:bg-[#f5f5f5] rounded-full text-[#333] cursor-pointer">
                <Link2 className="size-3.5" />
              </button>
              <button type="button" className="p-1.5 hover:bg-[#f5f5f5] rounded-full text-[#333] cursor-pointer">
                <AlignLeft className="size-3.5" />
              </button>
              <div className="w-px h-4 bg-[#e5e5e5] mx-0.5" />
              <button
                type="button"
                onClick={() => {
                  onAskToEdit?.(selectedText);
                  setToolbarPos(null);
                }}
                className="flex items-center gap-1.5 px-3 py-1 rounded-full bg-[#eff6ff] hover:bg-[#dbeafe] text-[#2563eb] text-[12px] font-semibold transition-colors cursor-pointer"
              >
                <Sparkles className="size-3.5" />
                <span>Ask to edit</span>
              </button>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
