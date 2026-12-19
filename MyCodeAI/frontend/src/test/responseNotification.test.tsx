import { act, fireEvent, render, renderHook, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { SettingsPage } from "../components/Settings/SettingsPage";
import { useChatTurn } from "../hooks/useChatTurn";
import * as api from "../services/api";
import { notifyResponseReady } from "../utils/responseNotification";

describe("notifyResponseReady helper", () => {
  const origNotification = globalThis.Notification;
  const origHidden = Object.getOwnPropertyDescriptor(Document.prototype, "hidden");

  beforeEach(() => {
    localStorage.clear();
  });

  afterEach(() => {
    vi.restoreAllMocks();
    if (origNotification) {
      Object.defineProperty(globalThis, "Notification", {
        value: origNotification,
        configurable: true,
        writable: true,
      });
    } else {
      delete (globalThis as Record<string, unknown>).Notification;
    }
    if (origHidden) {
      Object.defineProperty(Document.prototype, "hidden", origHidden);
    }
  });

  it("returns false when Notification API is unsupported", () => {
    delete (globalThis as Record<string, unknown>).Notification;
    expect(notifyResponseReady()).toBe(false);
  });

  it("checks permission, document.hidden, and preference before creating notification", () => {
    const mockCtor = vi.fn();
    Object.defineProperty(globalThis, "Notification", {
      value: Object.assign(mockCtor, { permission: "default" }),
      configurable: true,
      writable: true,
    });
    Object.defineProperty(Document.prototype, "hidden", {
      configurable: true,
      get: () => true,
    });

    expect(notifyResponseReady()).toBe(false);

    (globalThis.Notification as unknown as { permission: string }).permission = "denied";
    expect(notifyResponseReady()).toBe(false);

    (globalThis.Notification as unknown as { permission: string }).permission = "granted";
    Object.defineProperty(Document.prototype, "hidden", {
      configurable: true,
      get: () => false,
    });
    expect(notifyResponseReady()).toBe(false);

    Object.defineProperty(Document.prototype, "hidden", {
      configurable: true,
      get: () => true,
    });
    localStorage.setItem("myai-notify-email-complete", "false");
    expect(notifyResponseReady()).toBe(false);

    localStorage.setItem("myai-notify-email-complete", "true");
    expect(notifyResponseReady()).toBe(true);
    expect(mockCtor).toHaveBeenCalledTimes(1);
    expect(mockCtor).toHaveBeenCalledWith("Agentra", { body: "AI response ready" });
  });

  it("catches Notification constructor and localStorage errors safely", () => {
    Object.defineProperty(globalThis, "Notification", {
      value: Object.assign(
        vi.fn(() => {
          throw new Error("boom");
        }),
        { permission: "granted" }
      ),
      configurable: true,
      writable: true,
    });
    Object.defineProperty(Document.prototype, "hidden", {
      configurable: true,
      get: () => true,
    });

    expect(notifyResponseReady()).toBe(false);

    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new Error("storage blocked");
    });
    expect(notifyResponseReady()).toBe(false);
  });
});

describe("useChatTurn browser notification lifecycle", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("notifies once on non-empty completion in hidden tab, and not on empty/failed/superseded", async () => {
    const mockCtor = vi.fn();
    Object.defineProperty(globalThis, "Notification", {
      value: Object.assign(mockCtor, { permission: "granted" }),
      configurable: true,
      writable: true,
    });
    Object.defineProperty(Document.prototype, "hidden", {
      configurable: true,
      get: () => true,
    });

    const streamSpy = vi.spyOn(api, "sendChatMessageStream").mockImplementation(async (_p, cb) => {
      cb.onDelta?.("Hello");
      cb.onDone?.({ model: "qwen3" });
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
      await result.current.runChatTurn({ convId: "", prompt: "hi", history: [] });
    });
    expect(mockCtor).toHaveBeenCalledTimes(1);

    // Empty response -> no notification
    mockCtor.mockClear();
    streamSpy.mockImplementationOnce(async (_p, cb) => {
      cb.onDone?.({});
    });
    await act(async () => {
      await result.current.runChatTurn({ convId: "", prompt: "hi", history: [] });
    });
    expect(mockCtor).not.toHaveBeenCalled();

    // Failed request -> no notification
    streamSpy.mockRejectedValueOnce(new Error("network"));
    await act(async () => {
      await result.current.runChatTurn({ convId: "", prompt: "hi", history: [] });
    });
    expect(mockCtor).not.toHaveBeenCalled();
  });
});

describe("SettingsPage notification permission handling", () => {
  afterEach(() => {
    vi.restoreAllMocks();
    localStorage.clear();
  });

  it("requests permission only when toggled on in default state, not on mount", async () => {
    const user = userEvent.setup();
    const reqPerm = vi.fn().mockResolvedValue("granted");
    Object.defineProperty(globalThis, "Notification", {
      value: Object.assign(vi.fn(), { permission: "default", requestPermission: reqPerm }),
      configurable: true,
      writable: true,
    });
    localStorage.setItem("myai-notify-email-complete", "false");

    render(<SettingsPage userName="Alice" onClose={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: /notifications/i }));
    expect(reqPerm).not.toHaveBeenCalled();

    await user.click(screen.getAllByRole("switch")[0]);
    expect(reqPerm).toHaveBeenCalledTimes(1);
  });

  it("handles denied permission without prompting and shows non-blocking status", async () => {
    const user = userEvent.setup();
    const reqPerm = vi.fn();
    Object.defineProperty(globalThis, "Notification", {
      value: Object.assign(vi.fn(), { permission: "denied", requestPermission: reqPerm }),
      configurable: true,
      writable: true,
    });
    localStorage.setItem("myai-notify-email-complete", "false");

    render(<SettingsPage userName="Alice" onClose={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: /notifications/i }));
    await user.click(screen.getAllByRole("switch")[0]);

    expect(reqPerm).not.toHaveBeenCalled();
    expect(screen.getByRole("status").textContent).toMatch(/blocked/i);
  });
});

describe("Step 3.4.3.2 additional notification regression coverage", () => {
  const origNotification = globalThis.Notification;
  const origHidden = Object.getOwnPropertyDescriptor(Document.prototype, "hidden");

  afterEach(() => {
    vi.restoreAllMocks();
    localStorage.clear();
    if (origNotification) {
      Object.defineProperty(globalThis, "Notification", {
        value: origNotification,
        configurable: true,
        writable: true,
      });
    } else {
      delete (globalThis as Record<string, unknown>).Notification;
    }
    if (origHidden) {
      Object.defineProperty(Document.prototype, "hidden", origHidden);
    }
  });

  it("does not notify on aborted, superseded, or repeated onDone completion", async () => {
    const mockCtor = vi.fn();
    Object.defineProperty(globalThis, "Notification", {
      value: Object.assign(mockCtor, { permission: "granted" }),
      configurable: true,
      writable: true,
    });
    Object.defineProperty(Document.prototype, "hidden", {
      configurable: true,
      get: () => true,
    });

    const activeRequestIdRef = { current: 0 };
    const abortControllerRef = { current: null as AbortController | null };

    const streamSpy = vi.spyOn(api, "sendChatMessageStream");
    const { result } = renderHook(() =>
      useChatTurn({
        ragMode: "off",
        ragDocumentId: null,
        ragProjectId: null,
        activeRequestIdRef,
        abortControllerRef,
        setMessages: vi.fn(),
        setChatError: vi.fn(),
        setChatStatus: vi.fn(),
      })
    );

    // A. Aborted request
    streamSpy.mockRejectedValueOnce(new DOMException("Aborted", "AbortError"));
    await act(async () => {
      await result.current.runChatTurn({ convId: "", prompt: "abort me", history: [] });
    });
    expect(mockCtor).not.toHaveBeenCalled();

    // B. Superseded request: first resolves after second starts
    let resolveFirst!: () => void;
    streamSpy.mockImplementationOnce(
      (_p, cb) =>
        new Promise<void>((resolve) => {
          resolveFirst = () => {
            cb.onDelta?.("stale");
            cb.onDone?.({});
            resolve();
          };
        })
    );
    streamSpy.mockImplementationOnce(async (_p, cb) => {
      cb.onDelta?.("fresh");
      cb.onDone?.({});
    });

    const p1 = result.current.runChatTurn({ convId: "", prompt: "first", history: [] });
    await act(async () => {
      await result.current.runChatTurn({ convId: "", prompt: "second", history: [] });
    });
    expect(mockCtor).toHaveBeenCalledTimes(1);

    await act(async () => {
      resolveFirst();
      await p1;
    });
    expect(mockCtor).toHaveBeenCalledTimes(1);

    // C. Duplicate onDone callbacks in a single stream still notify only once
    mockCtor.mockClear();
    streamSpy.mockImplementationOnce(async (_p, cb) => {
      cb.onDelta?.("hi");
      cb.onDone?.({});
      cb.onDone?.({});
    });
    await act(async () => {
      await result.current.runChatTurn({ convId: "", prompt: "dup", history: [] });
    });
    expect(mockCtor).toHaveBeenCalledTimes(1);
  });

  it("handles granted permission, unsupported browser, and rejected requestPermission in Settings", async () => {
    const user = userEvent.setup();

    // D. Granted permission avoids prompting
    const reqPermGranted = vi.fn();
    Object.defineProperty(globalThis, "Notification", {
      value: Object.assign(vi.fn(), { permission: "granted", requestPermission: reqPermGranted }),
      configurable: true,
      writable: true,
    });
    localStorage.setItem("myai-notify-email-complete", "false");
    const { unmount } = render(<SettingsPage userName="Alice" onClose={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: /notifications/i }));
    await user.click(screen.getAllByRole("switch")[0]);
    expect(reqPermGranted).not.toHaveBeenCalled();
    unmount();

    // E. Unsupported browser in Settings
    delete (globalThis as Record<string, unknown>).Notification;
    localStorage.setItem("myai-notify-email-complete", "false");
    const u2 = render(<SettingsPage userName="Alice" onClose={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: /notifications/i }));
    await user.click(screen.getAllByRole("switch")[0]);
    expect(localStorage.getItem("myai-notify-email-complete")).toBe("true");
    expect(screen.getByRole("status").textContent).toMatch(/not supported/i);
    u2.unmount();

    // F. Permission request rejection
    const reqPermReject = vi.fn().mockRejectedValue(new Error("perm error"));
    Object.defineProperty(globalThis, "Notification", {
      value: Object.assign(vi.fn(), { permission: "default", requestPermission: reqPermReject }),
      configurable: true,
      writable: true,
    });
    localStorage.setItem("myai-notify-email-complete", "false");
    render(<SettingsPage userName="Alice" onClose={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: /notifications/i }));
    await user.click(screen.getAllByRole("switch")[0]);
    expect(localStorage.getItem("myai-notify-email-complete")).toBe("true");
    expect(screen.getByRole("status").textContent).toMatch(/unable to request/i);
  });
});
