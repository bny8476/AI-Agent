import { AppMode } from "../../types/chat";

interface ModeSwitcherProps {
  mode: AppMode;
  onChange: (mode: AppMode) => void;
}

export function ModeSwitcher({ mode, onChange }: ModeSwitcherProps) {
  return (
    <div className="mode-switcher" role="tablist" aria-label="AI Mode">
      <button
        type="button"
        role="tab"
        aria-selected={mode === "chat"}
        className={mode === "chat" ? "mode-btn mode-active" : "mode-btn"}
        onClick={() => onChange("chat")}
      >
        🧠 ChatGPT
      </button>
      <button
        type="button"
        role="tab"
        aria-selected={mode === "codex"}
        className={mode === "codex" ? "mode-btn mode-active" : "mode-btn"}
        onClick={() => onChange("codex")}
      >
        💻 Codex
      </button>
    </div>
  );
}
