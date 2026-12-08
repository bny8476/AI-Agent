function cn(...classes: Array<string | false | null | undefined>) {
  return classes.filter(Boolean).join(" ");
}

export interface TypingIndicatorProps {
  className?: string;
  label?: string;
}

/**
 * Classic three-dot typing indicator tuned to read as subtle presence.
 */
export function TypingIndicator({
  className,
  label = "Typing",
}: TypingIndicatorProps) {
  return (
    <span
      role="status"
      aria-label={label}
      className={cn(
        "inline-flex items-center gap-1 px-1.5 py-0.5 select-none",
        className
      )}
    >
      <span
        className="size-1.5 rounded-full bg-current opacity-40 animate-bounce"
        style={{ animationDuration: "1.1s", animationDelay: "0ms" }}
      />
      <span
        className="size-1.5 rounded-full bg-current opacity-40 animate-bounce"
        style={{ animationDuration: "1.1s", animationDelay: "160ms" }}
      />
      <span
        className="size-1.5 rounded-full bg-current opacity-40 animate-bounce"
        style={{ animationDuration: "1.1s", animationDelay: "320ms" }}
      />
    </span>
  );
}
