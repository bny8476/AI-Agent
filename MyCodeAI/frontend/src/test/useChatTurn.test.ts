import { renderHook, act } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { useChatTurn } from "../hooks/useChatTurn";
import * as api from "../services/api";

describe("useChatTurn", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("streams incremental updates, saves assistant message, and resets status to idle", async () => {
    vi.spyOn(api, "sendChatMessageStream").mockImplementation(async (_req, callbacks) => {
      callbacks.onMeta?.({ model: "qwen3:0.6b" });
      callbacks.onDelta?.("Hello ");
      callbacks.onDelta?.("world");
      callbacks.onDone?.({ model: "qwen3:0.6b" });
    });

    const fetchSpy = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({ message_id: "saved-1", created_at: "2026-12-18T11:00:00Z" }),
          { status: 200 }
        )
      );

    const activeRequestIdRef = { current: 0 };
    const abortControllerRef = { current: null as AbortController | null };
    const setChatError = vi.fn();
    const setChatStatus = vi.fn();
    let messages: Array<{ id: string; role: string; content: string }> = [];
    const setMessages = vi.fn((updater) => {
      messages = typeof updater === "function" ? updater(messages) : updater;
    });

    const { result } = renderHook(() =>
      useChatTurn({
        activeRequestIdRef,
        abortControllerRef,
        ragMode: "off",
        ragDocumentId: null,
        ragProjectId: null,
        setChatError,
        setChatStatus,
        setMessages,
      })
    );

    await act(async () => {
      await result.current.runChatTurn({
        convId: "conv-1",
        prompt: "Hi",
        history: [{ role: "user", content: "Earlier" }],
        model: "qwen3:0.6b",
      });
    });

    expect(setChatStatus).toHaveBeenCalledWith("sending");
    expect(setChatStatus).toHaveBeenCalledWith("receiving");
    expect(setChatStatus).toHaveBeenLastCalledWith("idle");
    expect(setChatError).toHaveBeenCalledWith(null);
    expect(messages).toHaveLength(1);
    expect(messages[0].id).toBe("saved-1");
    expect(messages[0].content).toBe("Hello world");
    expect(fetchSpy).toHaveBeenCalledTimes(1);
  });

  it("handles stream failure by setting chatError and resetting status", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(JSON.stringify({ detail: "Backend error" }), { status: 500 })
    );

    const activeRequestIdRef = { current: 0 };
    const abortControllerRef = { current: null as AbortController | null };
    const setChatError = vi.fn();
    const setChatStatus = vi.fn();
    const setMessages = vi.fn();

    const { result } = renderHook(() =>
      useChatTurn({
        activeRequestIdRef,
        abortControllerRef,
        ragMode: "off",
        ragDocumentId: null,
        ragProjectId: null,
        setChatError,
        setChatStatus,
        setMessages,
      })
    );

    await act(async () => {
      await result.current.runChatTurn({
        convId: null,
        prompt: "Hi",
        history: [],
      });
    });

    expect(setChatError).toHaveBeenCalledWith(expect.stringContaining("Backend error"));
    expect(setChatStatus).toHaveBeenLastCalledWith("idle");
  });

  it("ignores AbortError without setting chatError", async () => {
    vi.spyOn(globalThis, "fetch").mockRejectedValueOnce(
      new DOMException("Aborted", "AbortError")
    );

    const activeRequestIdRef = { current: 0 };
    const abortControllerRef = { current: null as AbortController | null };
    const setChatError = vi.fn();
    const setChatStatus = vi.fn();
    const setMessages = vi.fn();

    const { result } = renderHook(() =>
      useChatTurn({
        activeRequestIdRef,
        abortControllerRef,
        ragMode: "off",
        ragDocumentId: null,
        ragProjectId: null,
        setChatError,
        setChatStatus,
        setMessages,
      })
    );

    await act(async () => {
      await result.current.runChatTurn({
        convId: null,
        prompt: "Hi",
        history: [],
      });
    });

    expect(setChatError).toHaveBeenCalledTimes(1); // only initial setChatError(null)
    expect(setChatStatus).toHaveBeenLastCalledWith("idle");
  });

  it("aborts earlier AbortController and ignores stale request callbacks when superseded", async () => {
    let signal1: AbortSignal | undefined;
    let resolveTurn1!: () => void;
    let capturedCallbacks1: Parameters<typeof api.sendChatMessageStream>[1] | undefined;

    vi.spyOn(api, "sendChatMessageStream")
      .mockImplementationOnce(async (_req, callbacks, signal) => {
        signal1 = signal;
        capturedCallbacks1 = callbacks;
        await new Promise<void>((resolve) => {
          resolveTurn1 = resolve;
        });
      })
      .mockImplementationOnce(async (_req, callbacks) => {
        callbacks.onDelta?.("Turn 2 reply");
        callbacks.onDone?.({ model: "qwen3:0.6b" });
      });

    const activeRequestIdRef = { current: 0 };
    const abortControllerRef = { current: null as AbortController | null };
    const setChatError = vi.fn();
    const setChatStatus = vi.fn();
    let messages: Array<{ id: string; role: string; content: string }> = [];
    const setMessages = vi.fn((updater) => {
      messages = typeof updater === "function" ? updater(messages) : updater;
    });

    const { result } = renderHook(() =>
      useChatTurn({
        activeRequestIdRef,
        abortControllerRef,
        ragMode: "off",
        ragDocumentId: null,
        ragProjectId: null,
        setChatError,
        setChatStatus,
        setMessages,
      })
    );

    let p1!: Promise<void>;
    act(() => {
      p1 = result.current.runChatTurn({ convId: null, prompt: "First", history: [] });
    });

    await act(async () => {
      await result.current.runChatTurn({ convId: null, prompt: "Second", history: [] });
    });

    expect(signal1?.aborted).toBe(true);

    // Late callback from superseded turn 1 must be ignored
    capturedCallbacks1?.onDelta?.("Stale turn 1 delta");
    resolveTurn1();
    await act(async () => {
      await p1;
    });

    expect(messages).toHaveLength(1);
    expect(messages[0].content).toBe("Turn 2 reply");
  });

  it("preserves prior history, model, and convId without duplicating assistant messages", async () => {
    const streamSpy = vi
      .spyOn(api, "sendChatMessageStream")
      .mockImplementation(async (_req, callbacks) => {
        callbacks.onDelta?.("Part 1 ");
        callbacks.onDelta?.("Part 2");
        callbacks.onDone?.({});
      });

    const fetchSpy = vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(
        JSON.stringify({ message_id: "saved-2", created_at: "2026-12-18T11:30:00Z" }),
        { status: 200 }
      )
    );

    const activeRequestIdRef = { current: 0 };
    const abortControllerRef = { current: null as AbortController | null };
    const setChatError = vi.fn();
    const setChatStatus = vi.fn();
    let messages: Array<{ id: string; role: string; content: string }> = [];
    const setMessages = vi.fn((updater) => {
      messages = typeof updater === "function" ? updater(messages) : updater;
    });

    const { result } = renderHook(() =>
      useChatTurn({
        activeRequestIdRef,
        abortControllerRef,
        ragMode: "documents",
        ragDocumentId: "doc-9",
        ragProjectId: null,
        setChatError,
        setChatStatus,
        setMessages,
      })
    );

    const priorHistory = [
      { role: "user" as const, content: "Earlier Q" },
      { role: "assistant" as const, content: "Earlier A" },
    ];

    await act(async () => {
      await result.current.runChatTurn({
        convId: "conv-42",
        prompt: "Regenerated prompt",
        history: priorHistory,
        model: "qwen3:0.6b",
      });
    });

    expect(streamSpy).toHaveBeenCalledWith(
      expect.objectContaining({
        message: "Regenerated prompt",
        history: priorHistory,
        rag_mode: "documents",
        rag_document_id: "doc-9",
      }),
      expect.anything(),
      expect.any(AbortSignal)
    );
    expect(fetchSpy).toHaveBeenCalledWith(
      expect.stringContaining("/api/conversations/conv-42/messages"),
      expect.objectContaining({
        method: "POST",
        body: expect.stringContaining('"model":"qwen3:0.6b"'),
      })
    );
    expect(messages).toHaveLength(1);
    expect(messages[0].content).toBe("Part 1 Part 2");
  });
});
