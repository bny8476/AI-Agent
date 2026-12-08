import { useEffect, useState } from "react";
import { MarkdownRenderer } from "../Chat/MarkdownRenderer";

export interface StreamingTextProps {
  content: string;
  isStreaming?: boolean;
  animateOnMount?: boolean;
}

/**
 * Renders assistant text. Newly arrived words land in blue and softly
 * settle into the base ink color, then render full Markdown once settled.
 */
export function StreamingText({
  content,
  isStreaming = false,
  animateOnMount = false,
}: StreamingTextProps) {
  const [visibleLen, setVisibleLen] = useState(() =>
    isStreaming || animateOnMount ? 0 : content.length
  );
  const [settledLen, setSettledLen] = useState(() =>
    isStreaming || animateOnMount ? 0 : content.length
  );

  // Advance visibleLen smoothly when animateOnMount is used for non-chunked responses
  useEffect(() => {
    if (isStreaming) {
      setVisibleLen(content.length);
      return;
    }
    if (!animateOnMount) {
      setVisibleLen(content.length);
      setSettledLen(content.length);
      return;
    }
    if (visibleLen >= content.length) return;

    const step = Math.max(4, Math.ceil(content.length / 45));
    const timer = window.setTimeout(() => {
      setVisibleLen((prev) => Math.min(content.length, prev + step));
    }, 18);
    return () => window.clearTimeout(timer);
  }, [content, isStreaming, animateOnMount, visibleLen]);

  // Settle newly revealed tokens from blue into base ink
  useEffect(() => {
    if (settledLen >= visibleLen) return;
    const timer = window.setTimeout(() => {
      setSettledLen(visibleLen);
    }, 220);
    return () => window.clearTimeout(timer);
  }, [visibleLen, settledLen]);

  const done =
    (!isStreaming && visibleLen >= content.length && settledLen >= content.length) ||
    (!isStreaming && content.includes("```"));
  if (done) {
    return <MarkdownRenderer content={content} />;
  }

  const settled = content.slice(0, settledLen);
  const fresh = content.slice(settledLen, visibleLen);

  return (
    <span className="whitespace-pre-wrap">
      <span>{settled}</span>
      {fresh && (
        <span className="text-sky-500 dark:text-sky-400 transition-colors duration-300">
          {fresh}
        </span>
      )}
    </span>
  );
}
