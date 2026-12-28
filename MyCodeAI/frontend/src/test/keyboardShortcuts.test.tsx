import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";

describe("App keyboard shortcuts", () => {
  beforeEach(() => {
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/auth/status")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              needs_setup: false,
              setup_token_required: false,
              authenticated: true,
              user: { user_id: "u1", username: "tester", role: "user" },
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      if (url.includes("/api/auth/me")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({ user_id: "u1", username: "tester", role: "user" }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      return Promise.resolve(new Response(JSON.stringify([]), { status: 200 }));
    });
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("handles Ctrl+K, Meta+K, Ctrl+Alt+/, Escape, and excludes editable/Monaco/xterm/IME targets", async () => {
    const addSpy = vi.spyOn(window, "addEventListener");
    const removeSpy = vi.spyOn(window, "removeEventListener");

    const { default: App } = await import("../App");
    const { unmount } = render(<App />);

    await waitFor(() => {
      expect(screen.getByTitle("Keyboard shortcuts (Ctrl+Alt+/)")).toBeInTheDocument();
    });

    // Ctrl+Alt+/ toggles shortcuts dialog, Escape closes it
    fireEvent.keyDown(window, { key: "/", ctrlKey: true, altKey: true });
    expect(await screen.findByText("Ctrl/Cmd+K")).toBeInTheDocument();
    fireEvent.keyDown(window, { key: "Escape" });
    await waitFor(() => {
      expect(screen.queryByText("Ctrl/Cmd+K")).not.toBeInTheDocument();
    });

    // Excluded targets should not open search on Ctrl+K
    const input = document.createElement("input");
    const textarea = document.createElement("textarea");
    const select = document.createElement("select");
    const editable = document.createElement("div");
    editable.setAttribute("contenteditable", "true");
    const monaco = document.createElement("div");
    monaco.className = "monaco-editor";
    const xterm = document.createElement("div");
    xterm.className = "xterm";
    document.body.append(input, textarea, select, editable, monaco, xterm);

    for (const el of [input, textarea, select, editable, monaco, xterm]) {
      const ev = new KeyboardEvent("keydown", { key: "k", ctrlKey: true, bubbles: true, cancelable: true });
      el.dispatchEvent(ev);
      expect(ev.defaultPrevented).toBe(false);
    }

    // IME composition excluded
    const imeEv = new KeyboardEvent("keydown", { key: "k", ctrlKey: true, isComposing: true, bubbles: true, cancelable: true });
    window.dispatchEvent(imeEv);
    expect(imeEv.defaultPrevented).toBe(false);

    // Ctrl+K and Meta+K on window are handled
    const ctrlEv = new KeyboardEvent("keydown", { key: "k", ctrlKey: true, bubbles: true, cancelable: true });
    window.dispatchEvent(ctrlEv);
    expect(ctrlEv.defaultPrevented).toBe(true);

    const metaEv = new KeyboardEvent("keydown", { key: "k", metaKey: true, bubbles: true, cancelable: true });
    window.dispatchEvent(metaEv);
    expect(metaEv.defaultPrevented).toBe(true);

    unmount();
    expect(addSpy).toHaveBeenCalledWith("keydown", expect.any(Function));
    expect(removeSpy).toHaveBeenCalledWith("keydown", expect.any(Function));
  }, 30000);
});
