import { beforeEach, describe, expect, it, vi } from "vitest";
import { getAuthHeaders } from "../services/auth";
import { searchWorkspace } from "../services/search";

describe("CSRF header helper and search service", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    document.cookie = "csrf_token=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path=/";
  });

  it("omits X-CSRF-Token when csrf_token cookie is absent", () => {
    expect(getAuthHeaders()).toEqual({});
  });

  it("reads csrf_token cookie and returns X-CSRF-Token", () => {
    document.cookie = "csrf_token=abc.123; path=/";
    expect(getAuthHeaders()).toEqual({ "X-CSRF-Token": "abc.123" });
  });

  it("safely handles malformed percent-encoded cookie values", () => {
    document.cookie = "csrf_token=%E0%A4%A; path=/";
    expect(getAuthHeaders()).toEqual({});
  });

  it("includes credentials: include and X-CSRF-Token in searchWorkspace", async () => {
    document.cookie = "csrf_token=nonce.sig; path=/";
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify({ results: [], mode: "files" }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      })
    );

    await searchWorkspace("proj-1", "hello", "files");
    expect(fetchSpy).toHaveBeenCalledTimes(1);
    const [, init] = fetchSpy.mock.calls[0];
    expect(init?.credentials).toBe("include");
    expect(init?.headers).toEqual({
      "Content-Type": "application/json",
      "X-CSRF-Token": "nonce.sig",
    });
  });
});
