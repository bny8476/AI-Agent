import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { SettingsPage } from "../components/Settings/SettingsPage";
import {
  createConversation,
  isSaveChatHistoryEnabled,
  SAVE_CHAT_HISTORY_KEY,
  saveConversationMessage,
  updateConversation,
} from "../services/conversations";

describe("Save Chat History preference and central guard", () => {
  beforeEach(() => {
    localStorage.clear();
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("defaults to true, falls back to true on invalid values, and persists toggle changes", async () => {
    const user = userEvent.setup();
    expect(isSaveChatHistoryEnabled()).toBe(true);

    localStorage.setItem(SAVE_CHAT_HISTORY_KEY, "invalid");
    expect(isSaveChatHistoryEnabled()).toBe(true);

    const { unmount } = render(<SettingsPage userName="Alice" onClose={vi.fn()} />);
    // Absent from General tab
    expect(screen.queryByText("Save Chat History")).toBeNull();

    // Navigate to Privacy & Security tab
    await user.click(screen.getByRole("button", { name: /privacy/i }));
    expect(screen.getByText("Save Chat History")).toBeTruthy();
    expect(screen.getByText("Save conversations and messages to your local history.")).toBeTruthy();
    expect(screen.getByText("Use conversation data to improve AI")).toBeTruthy();
    expect(screen.getByText("Share analytics")).toBeTruthy();

    const saveRow = screen.getByText("Save Chat History").closest(".settings-row")!;
    const saveSwitch = saveRow.querySelector('[role="switch"]') as HTMLElement;
    expect(saveSwitch.getAttribute("aria-checked")).toBe("true");

    await user.click(saveSwitch);
    expect(localStorage.getItem(SAVE_CHAT_HISTORY_KEY)).toBe("false");
    expect(isSaveChatHistoryEnabled()).toBe(false);

    unmount();

    render(<SettingsPage userName="Alice" onClose={vi.fn()} />);
    await user.click(screen.getByRole("button", { name: /privacy/i }));
    const reloadedRow = screen.getByText("Save Chat History").closest(".settings-row")!;
    const reloadedSwitch = reloadedRow.querySelector('[role="switch"]') as HTMLElement;
    expect(reloadedSwitch.getAttribute("aria-checked")).toBe("false");

    await user.click(reloadedSwitch);
    expect(localStorage.getItem(SAVE_CHAT_HISTORY_KEY)).toBe("true");
    expect(isSaveChatHistoryEnabled()).toBe(true);
  });

  it("blocks createConversation, saveConversationMessage, and local-* updates without calling fetch", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch");
    localStorage.setItem(SAVE_CHAT_HISTORY_KEY, "false");

    const conv = await createConversation({ title: "Ephemeral", mode: "chat" });
    expect(conv.conversation_id.startsWith("local-")).toBe(true);
    expect(fetchSpy).not.toHaveBeenCalled();

    const msg = await saveConversationMessage(conv.conversation_id, {
      role: "user",
      content: "hello",
    });
    expect(msg.message_id.startsWith("local-msg-")).toBe(true);
    expect(fetchSpy).not.toHaveBeenCalled();

    // Even after re-enabling, local-* IDs must not be sent to backend
    localStorage.setItem(SAVE_CHAT_HISTORY_KEY, "true");
    await saveConversationMessage(conv.conversation_id, {
      role: "assistant",
      content: "reply",
    });
    await updateConversation(conv.conversation_id, { title: "Renamed" });
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it("allows persisted conversation updates when history is enabled", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(
        JSON.stringify({
          conversation_id: "conv-123",
          title: "Renamed",
          mode: "chat",
          archived: false,
          pinned: true,
          created_at: "2026-01-01T00:00:00Z",
          updated_at: "2026-01-01T00:00:00Z",
        }),
        { status: 200, headers: { "Content-Type": "application/json" } }
      )
    );

    const updated = await updateConversation("conv-123", { title: "Renamed", pinned: true });
    expect(updated.title).toBe("Renamed");
    expect(fetchSpy).toHaveBeenCalledTimes(1);
  });
});

import { act, renderHook } from "@testing-library/react";
import { useChatTurn } from "../hooks/useChatTurn";
import * as api from "../services/api";

describe("Step 3.5.1.4 per-turn Save Chat History consistency", () => {
  afterEach(() => {
    vi.restoreAllMocks();
    localStorage.clear();
  });

  it("does not persist assistant response when turn starts OFF and is toggled ON mid-stream", async () => {
    localStorage.setItem(SAVE_CHAT_HISTORY_KEY, "false");
    const fetchSpy = vi.spyOn(globalThis, "fetch");

    vi.spyOn(api, "sendChatMessageStream").mockImplementation(async (_p, cb) => {
      // User re-enables history mid-stream
      localStorage.setItem(SAVE_CHAT_HISTORY_KEY, "true");
      cb.onDelta?.("Assistant reply");
      cb.onDone?.({});
    });

    const { result } = renderHook(() =>
      useChatTurn({
        ragMode: "off",
        ragDocumentId: null,
        ragProjectId: null,
        activeRequestIdRef: { current: 0 },
        abortControllerRef: { current: null },
        setMessages: vi.fn(),
        setChatError: vi.fn(),
        setChatStatus: vi.fn(),
      })
    );

    await act(async () => {
      await result.current.runChatTurn({
        convId: "conv-persisted-1",
        prompt: "hi",
        history: [],
      });
    });

    expect(fetchSpy).not.toHaveBeenCalled();
  });
});
