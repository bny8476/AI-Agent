import { MarkdownRenderer } from "../Chat/MarkdownRenderer";

export interface StreamingTextProps {
  content: string;
  isStreaming?: boolean;
  animateOnMount?: boolean;
}

/**
 * Renders assistant text incrementally with live Markdown formatting
 * and a subtle cursor while streaming is active.
 */
export function StreamingText({
  content,
  isStreaming = false,
}: StreamingTextProps) {
  // Safely close an unclosed triple-backtick fence during streaming so MarkdownRenderer
  // renders a stable code block without layout snap at completion.
  const fenceCount = (content.match(/```/g) || []).length;
  const safeMarkdown =
    isStreaming && fenceCount % 2 === 1 ? `${content}\n\`\`\`` : content;

  return (
    <div className="relative" aria-busy={isStreaming}>
      {isStreaming && (
        <span className="sr-only" role="status" aria-live="polite">
          Generating response…
        </span>
      )}
      <MarkdownRenderer content={safeMarkdown} />
      {isStreaming && (
        <span
          aria-hidden="true"
          className="inline-block w-[2px] h-[1em] align-text-bottom ml-0.5 bg-current opacity-75 animate-pulse motion-reduce:animate-none"
        />
      )}
    </div>
  );
}
