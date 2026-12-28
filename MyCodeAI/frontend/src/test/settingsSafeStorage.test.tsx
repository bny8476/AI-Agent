import { describe, it, expect, vi, afterEach } from "vitest";
import { safeGetItem, safeSetItem } from "../utils/safeStorage";

describe("safeStorage", () => {
  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it("reads and writes normally when localStorage works", () => {
    expect(safeSetItem("myai-test-key", "hello")).toBe(true);
    expect(safeGetItem("myai-test-key")).toBe("hello");
    expect(safeGetItem("myai-missing-key", "default-val")).toBe("default-val");
  });

  it("returns fallback when accessing window.localStorage throws SecurityError", () => {
    const spy = vi.spyOn(window, "localStorage", "get").mockImplementation(() => {
      throw new DOMException("Access denied", "SecurityError");
    });
    expect(safeGetItem("myai-theme", "dark")).toBe("dark");
    expect(safeSetItem("myai-theme", "light")).toBe(false);
    spy.mockRestore();
  });

  it("returns fallback when getItem throws SecurityError", () => {
    vi.spyOn(window.localStorage, "getItem").mockImplementation(() => {
      throw new DOMException("Access denied", "SecurityError");
    });
    expect(safeGetItem("myai-theme", "system")).toBe("system");
  });

  it("returns false when setItem throws SecurityError or QuotaExceededError", () => {
    const secSpy = vi.spyOn(window.localStorage, "setItem").mockImplementation(() => {
      throw new DOMException("Access denied", "SecurityError");
    });
    expect(safeSetItem("myai-theme", "dark")).toBe(false);
    secSpy.mockRestore();

    vi.spyOn(window.localStorage, "setItem").mockImplementation(() => {
      throw new DOMException("Quota exceeded", "QuotaExceededError");
    });
    expect(safeSetItem("myai-theme", "dark")).toBe(false);
  });

  it("handles undefined window or unavailable localStorage", () => {
    const spy = vi.spyOn(window, "localStorage", "get").mockReturnValue(
      undefined as unknown as Storage,
    );
    expect(safeGetItem("myai-theme", "fallback")).toBe("fallback");
    expect(safeSetItem("myai-theme", "dark")).toBe(false);
    spy.mockRestore();
  });
});
