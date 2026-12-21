import { act, render, renderHook, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { SettingsPage } from "../components/Settings/SettingsPage";
import { isStreamingEnabled, useChatTurn } from "../hooks/useChatTurn";
import * as api from "../services/api";

describe("Streaming Responses preference & runtime integration", () => {
  beforeEach(() => {
    localStorage.clear();
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("defaults to true, falls back on invalid values, and persists toggle changes", async () => {
    const user = userEvent.setup();
    expect(isStreamingEnabled()).toBe(true);

    localStorage.setItem("myai-streaming", "invalid");
    expect(isStreamingEnabled()).toBe(true);

    const { unmount } = render(<SettingsPage userName="Alice" onClose={vi.fn()} />);
    const toggle = screen.getByRole("switch", { name: "Streaming Responses" });
    expect(toggle.getAttribute("aria-checked")).toBe("true");

    await user.click(toggle);
    expect(localStorage.getItem("myai-streaming")).toBe("false");
    expect(isStreamingEnabled()).toBe(false);

    unmount();

    render(<SettingsPage userName="Alice" onClose={vi.fn()} />);
    expect(
      screen.getByRole("switch", { name: "Streaming Responses" }).getAttribute("aria-checked")
    ).toBe("false");
  });

  it("calls sendChatMessage with AbortSignal and preserves metadata when streaming is disabled", async () => {
    localStorage.setItem("myai-streaming", "false");
    const streamSpy = vi.spyOn(api, "sendChatMessageStream");
    const chatSpy = vi.spyOn(api, "sendChatMessage").mockResolvedValue({
      reply: "Non-streamed reply",
      model: "Qwen3-0.6B",
      provider: "ollama",
      usage: {},
      request_id: "req-1",
      sources: [{ title: "Doc", url: "https://example.com", snippet: "info" }],
      rag_used: true,
      web_search_used: true,
    });

    const messages: Array<{ id: string; role: string; content: string; sources?: unknown; ragUsed?: boolean }> = [];
    const setMessages = vi.fn((updater) => {
      const next = typeof updater === "function" ? updater(messages) : updater;
      messages.splice(0, messages.length, ...next);
    });

    const { result } = renderHook(() =>
      useChatTurn({
        ragMode: "all",
        ragDocumentId: null,
        ragProjectId: null,
        activeRequestIdRef: { current: 0 },
        abortControllerRef: { current: null },
        setMessages,
        setChatError: vi.fn(),
        setChatStatus: vi.fn(),
      })
    );

    await act(async () => {
      await result.current.runChatTurn({
        convId: "",
        prompt: "hello",
        history: [],
        webSearch: true,
      });
    });

    expect(streamSpy).not.toHaveBeenCalled();
    expect(chatSpy).toHaveBeenCalledTimes(1);
    expect(chatSpy).toHaveBeenCalledWith(
      expect.objectContaining({ message: "hello", mode: "chat", web_search: true }),
      expect.any(AbortSignal)
    );
    expect(messages[0]?.content).toBe("Non-streamed reply");
    expect(messages[0]?.ragUsed).toBe(true);
    expect(messages[0]?.sources).toHaveLength(1);
  });

  it("does not fall back to streaming if non-streaming request fails", async () => {
    localStorage.setItem("myai-streaming", "false");
    const streamSpy = vi.spyOn(api, "sendChatMessageStream");
    vi.spyOn(api, "sendChatMessage").mockRejectedValue(new Error("timeout"));
    const setChatError = vi.fn();

    const { result } = renderHook(() =>
      useChatTurn({
        ragMode: "off",
        ragDocumentId: null,
        ragProjectId: null,
        activeRequestIdRef: { current: 0 },
        abortControllerRef: { current: null },
        setMessages: vi.fn(),
        setChatError,
        setChatStatus: vi.fn(),
      })
    );

    await act(async () => {
      await result.current.runChatTurn({ convId: "", prompt: "hello", history: [] });
    });

    expect(streamSpy).not.toHaveBeenCalled();
    expect(setChatError).toHaveBeenCalledWith("timeout");
  });
});
