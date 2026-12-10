import { useState } from "react";
import { ChevronDown, Database, ExternalLink, Globe } from "lucide-react";
import type { WebSearchSource } from "../../types/chat";

export interface SourcesPanelProps {
  sources?: WebSearchSource[];
  ragUsed?: boolean;
  ragError?: string | null;
}

function getSafeUrlAndDomain(rawUrl: string | undefined): {
  href: string | null;
  domain: string;
} {
  if (!rawUrl) return { href: null, domain: "" };
  try {
    const parsed = new URL(rawUrl);
    if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
      return { href: null, domain: "" };
    }
    return { href: parsed.toString(), domain: parsed.hostname.replace(/^www\./, "") };
  } catch {
    return { href: null, domain: "" };
  }
}

export function SourcesPanel({ sources, ragUsed, ragError }: SourcesPanelProps) {
  const [expanded, setExpanded] = useState(false);

  const validSources = (sources ?? []).filter(
    (s) => s && (s.title?.trim() || s.url?.trim())
  );

  if (validSources.length === 0 && !ragUsed && !ragError) {
    return null;
  }

  return (
    <div className="flex flex-col gap-1.5 pt-1">
      {(validSources.length > 0 || ragUsed) && (
        <div className="flex flex-wrap items-center gap-2">
          {validSources.length > 0 && (
            <button
              type="button"
              onClick={() => setExpanded((v) => !v)}
              aria-expanded={expanded}
              className="inline-flex items-center gap-1.5 rounded-lg border border-black/[0.08] dark:border-white/[0.1] bg-black/[0.03] dark:bg-white/[0.04] px-2.5 py-1 text-[11.5px] font-medium text-[#525252] dark:text-[#d4d4d8] hover:bg-black/[0.06] dark:hover:bg-white/[0.08] transition-colors cursor-pointer"
            >
              <Globe className="size-3.5 shrink-0 opacity-75" />
              <span>Sources ({validSources.length})</span>
              <ChevronDown
                className={`size-3.5 opacity-65 transition-transform duration-150 ${
                  expanded ? "rotate-180" : ""
                }`}
              />
            </button>
          )}

          {ragUsed && (
            <span className="inline-flex items-center gap-1.5 rounded-lg border border-black/[0.08] dark:border-white/[0.1] bg-black/[0.02] dark:bg-white/[0.03] px-2.5 py-1 text-[11.5px] font-medium text-[#6b7280] dark:text-[#9ca3af]">
              <Database className="size-3 shrink-0 opacity-75" />
              <span>Local context used</span>
            </span>
          )}
        </div>
      )}

      {expanded && validSources.length > 0 && (
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-1.5 pt-0.5">
          {validSources.map((src, idx) => {
            const { href, domain } = getSafeUrlAndDomain(src.url);
            const title = src.title?.trim() || domain || "Source";
            const content = (
              <div className="flex flex-col gap-0.5 rounded-lg border border-black/[0.08] dark:border-white/[0.08] bg-white/80 dark:bg-[#16161a] px-2.5 py-2 text-left transition-colors hover:border-black/20 dark:hover:border-white/20">
                <div className="flex items-center justify-between gap-1.5">
                  <span className="truncate text-[12px] font-medium text-[#0d0d0d] dark:text-[#f3f4f6]">
                    {title}
                  </span>
                  {href && (
                    <ExternalLink className="size-3 shrink-0 text-[#6b7280] dark:text-[#9ca3af]" />
                  )}
                </div>
                {domain && (
                  <span className="truncate text-[11px] text-[#6b7280] dark:text-[#9ca3af]">
                    {domain}
                  </span>
                )}
                {src.snippet?.trim() && (
                  <p className="line-clamp-2 text-[11px] leading-snug text-[#525252] dark:text-[#a1a1aa] mt-0.5">
                    {src.snippet.trim()}
                  </p>
                )}
              </div>
            );

            return href ? (
              <a
                key={`${href}-${idx}`}
                href={href}
                target="_blank"
                rel="noopener noreferrer"
                className="block no-underline"
              >
                {content}
              </a>
            ) : (
              <div key={`src-${idx}`}>{content}</div>
            );
          })}
        </div>
      )}

      {ragError && (
        <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 px-3 py-1.5 text-[12px] text-amber-700 dark:text-amber-300">
          {ragError}
        </div>
      )}
    </div>
  );
}
