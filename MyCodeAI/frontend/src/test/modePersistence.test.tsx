import { useState } from "react";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { ModeSwitcher } from "../components/ModeSwitcher/ModeSwitcher";
import { AppMode } from "../types/chat";

const MODE_STORAGE_KEY = "mycodeai_mode";

function readStoredMode(): AppMode {
  const raw = localStorage.getItem(MODE_STORAGE_KEY);
  return raw === "codex" || raw === "chat" ? raw : "chat";
}

function ModeHarness() {
  const [mode, setMode] = useState<AppMode>(readStoredMode);
  const handleChange = (next: AppMode) => {
    localStorage.setItem(MODE_STORAGE_KEY, next);
    setMode(next);
  };
  return <ModeSwitcher mode={mode} onChange={handleChange} />;
}

describe("ChatGPT / Codex Mode persistence", () => {
  it("persists Codex Mode and restores it on remount", async () => {
    const user = userEvent.setup();
    const { unmount } = render(<ModeHarness />);

    const chatTab = screen.getByRole("tab", { name: /chatgpt/i });
    const codexTab = screen.getByRole("tab", { name: /codex/i });
    expect(chatTab).toHaveAttribute("aria-selected", "true");

    await user.click(codexTab);
    expect(localStorage.getItem(MODE_STORAGE_KEY)).toBe("codex");
    expect(codexTab).toHaveAttribute("aria-selected", "true");

    unmount();
    render(<ModeHarness />);
    expect(screen.getByRole("tab", { name: /codex/i })).toHaveAttribute("aria-selected", "true");
  });

  it("falls back safely to chat mode when stored value is invalid", () => {
    localStorage.setItem(MODE_STORAGE_KEY, "invalid-mode");
    render(<ModeHarness />);
    expect(screen.getByRole("tab", { name: /chatgpt/i })).toHaveAttribute("aria-selected", "true");
  });
});
