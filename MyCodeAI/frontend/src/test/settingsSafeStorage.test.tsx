import { describe, it, expect, vi, afterEach } from "vitest";
import {
  safeGetItem,
  safeSetItem,
  safeRemoveItem,
  safeSessionGetItem,
  safeSessionSetItem,
  safeSessionRemoveItem,
} from "../utils/safeStorage";

describe("safeStorage", () => {
  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it("reads, writes, and removes normally when localStorage works", () => {
    expect(safeSetItem("myai-test-key", "hello")).toBe(true);
    expect(safeGetItem("myai-test-key")).toBe("hello");
    expect(safeRemoveItem("myai-test-key")).toBe(true);
    expect(safeGetItem("myai-test-key", "default-val")).toBe("default-val");
  });

  it("reads, writes, and removes normally when sessionStorage works", () => {
    expect(safeSessionSetItem("myai-sess-key", "tok")).toBe(true);
    expect(safeSessionGetItem("myai-sess-key")).toBe("tok");
    expect(safeSessionRemoveItem("myai-sess-key")).toBe(true);
    expect(safeSessionGetItem("myai-sess-key", "fallback")).toBe("fallback");
  });

  it("returns fallback/false when accessing window.localStorage or window.sessionStorage throws SecurityError", () => {
    const localSpy = vi.spyOn(window, "localStorage", "get").mockImplementation(() => {
      throw new DOMException("Access denied", "SecurityError");
    });
    expect(safeGetItem("myai-theme", "dark")).toBe("dark");
    expect(safeSetItem("myai-theme", "light")).toBe(false);
    expect(safeRemoveItem("myai-theme")).toBe(false);
    localSpy.mockRestore();

    const sessSpy = vi.spyOn(window, "sessionStorage", "get").mockImplementation(() => {
      throw new DOMException("Access denied", "SecurityError");
    });
    expect(safeSessionGetItem("mycodeai_codex_ws_token", "none")).toBe("none");
    expect(safeSessionSetItem("mycodeai_codex_ws_token", "abc")).toBe(false);
    expect(safeSessionRemoveItem("mycodeai_codex_ws_token")).toBe(false);
    sessSpy.mockRestore();
  });

  it("returns fallback when getItem throws SecurityError", () => {
    vi.spyOn(window.localStorage, "getItem").mockImplementation(() => {
      throw new DOMException("Access denied", "SecurityError");
    });
    expect(safeGetItem("myai-theme", "system")).toBe("system");

    vi.spyOn(window.sessionStorage, "getItem").mockImplementation(() => {
      throw new DOMException("Access denied", "SecurityError");
    });
    expect(safeSessionGetItem("mycodeai_codex_ws_name", "Workspace")).toBe("Workspace");
  });

  it("returns false when setItem or removeItem throws SecurityError or QuotaExceededError", () => {
    const secSpy = vi.spyOn(window.localStorage, "setItem").mockImplementation(() => {
      throw new DOMException("Access denied", "SecurityError");
    });
    expect(safeSetItem("myai-theme", "dark")).toBe(false);
    secSpy.mockRestore();

    vi.spyOn(window.localStorage, "setItem").mockImplementation(() => {
      throw new DOMException("Quota exceeded", "QuotaExceededError");
    });
    expect(safeSetItem("myai-theme", "dark")).toBe(false);

    vi.spyOn(window.localStorage, "removeItem").mockImplementation(() => {
      throw new DOMException("Access denied", "SecurityError");
    });
    expect(safeRemoveItem("myai-theme")).toBe(false);

    const localSetSpy = vi.fn();
    vi.spyOn(window, "localStorage", "get").mockReturnValue({
      setItem: localSetSpy,
    } as unknown as Storage);
    vi.spyOn(window, "sessionStorage", "get").mockReturnValue({
      setItem: () => {
        throw new DOMException("Quota exceeded", "QuotaExceededError");
      },
      removeItem: () => {
        throw new DOMException("Access denied", "SecurityError");
      },
    } as unknown as Storage);
    expect(safeSessionSetItem("mycodeai_codex_ws_token", "tok")).toBe(false);
    expect(localSetSpy).not.toHaveBeenCalled();
    expect(safeSessionRemoveItem("mycodeai_codex_ws_token")).toBe(false);
  });

  it("handles undefined or unavailable localStorage and sessionStorage", () => {
    const localSpy = vi.spyOn(window, "localStorage", "get").mockReturnValue(
      undefined as unknown as Storage,
    );
    expect(safeGetItem("myai-theme", "fallback")).toBe("fallback");
    expect(safeSetItem("myai-theme", "dark")).toBe(false);
    expect(safeRemoveItem("myai-theme")).toBe(false);
    localSpy.mockRestore();

    const sessSpy = vi.spyOn(window, "sessionStorage", "get").mockReturnValue(
      undefined as unknown as Storage,
    );
    expect(safeSessionGetItem("mycodeai_codex_ws_token", "fallback")).toBe("fallback");
    expect(safeSessionSetItem("mycodeai_codex_ws_token", "tok")).toBe(false);
    expect(safeSessionRemoveItem("mycodeai_codex_ws_token")).toBe(false);
    sessSpy.mockRestore();
  });
});
