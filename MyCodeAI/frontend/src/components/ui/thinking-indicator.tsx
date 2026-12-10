import { useEffect, useState } from "react";
import { Sparkles } from "lucide-react";

export interface ThinkingIndicatorProps {
  label?: string;
}

/**
 * Live status line that names what the agent is doing right now,
 * paired with a live elapsed-time counter.
 */
export function ThinkingIndicator({ label = "Thinking" }: ThinkingIndicatorProps) {
  const [elapsedMs, setElapsedMs] = useState(0);

  useEffect(() => {
    const start = performance.now();
    const id = window.setInterval(() => {
      setElapsedMs(performance.now() - start);
    }, 100);
    return () => window.clearInterval(id);
  }, []);

  const seconds = (elapsedMs / 1000).toFixed(1);

  return (
    <div
      role="status"
      aria-live="polite"
      className="flex items-center gap-2 py-1.5 text-[13px] text-[#6b7280] dark:text-white/65 select-none"
    >
      <Sparkles className="size-3.5 text-sky-500 animate-pulse motion-reduce:animate-none shrink-0" />
      <span className="font-medium">{label}…</span>
      <span className="tabular-nums text-[12px] text-[#9ca3af] dark:text-white/40">
        {seconds}s
      </span>
    </div>
  );
}
