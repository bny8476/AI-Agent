import { afterEach, describe, expect, it, vi } from "vitest";
import { handleWorkspaceStatusCheck } from "../services/terminal";

const WS_KEY = "mycodeai_workspace_token";

describe("Stale workspace token cleanup", () => {
  afterEach(() => {
    vi.restoreAllMocks();
    localStorage.clear();
  });

  it("Test A: clears only workspace token and shows expired message on HTTP 404", async () => {
    localStorage.setItem(WS_KEY, "tok-expired");
    localStorage.setItem("auth_token", "keep-me");
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(new Response(null, { status: 404 }));
    const onExpired = vi.fn();

    const ok = await handleWorkspaceStatusCheck("tok-expired", () => "tok-expired", WS_KEY, onExpired);
    expect(ok).toBe(false);
    expect(localStorage.getItem(WS_KEY)).toBeNull();
    expect(localStorage.getItem("auth_token")).toBe("keep-me");
    expect(onExpired).toHaveBeenCalledWith("This workspace session has expired. Please reopen the folder to continue.");
  });

  it("Test B: keeps token on valid HTTP 200 response", async () => {
    localStorage.setItem(WS_KEY, "tok-ok");
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(JSON.stringify({ valid: true, name: "MyCodeAI-Test" }), { status: 200 })
    );
    const onExpired = vi.fn();

    const ok = await handleWorkspaceStatusCheck("tok-ok", () => "tok-ok", WS_KEY, onExpired);
    expect(ok).toBe(true);
    expect(localStorage.getItem(WS_KEY)).toBe("tok-ok");
    expect(onExpired).not.toHaveBeenCalled();
  });

  it("Test C, D, E: preserves token on network error, HTTP 500, and HTTP 401", async () => {
    localStorage.setItem(WS_KEY, "tok-keep");
    localStorage.setItem("auth_token", "keep-auth");
    const onExpired = vi.fn();

    vi.spyOn(globalThis, "fetch")
      .mockRejectedValueOnce(new TypeError("Failed to fetch"))
      .mockResolvedValueOnce(new Response(JSON.stringify({ detail: "Server error" }), { status: 500 }))
      .mockResolvedValueOnce(new Response(JSON.stringify({ detail: "Unauthorized" }), { status: 401 }));

    await expect(handleWorkspaceStatusCheck("tok-keep", () => "tok-keep", WS_KEY, onExpired)).rejects.toThrow();
    await expect(handleWorkspaceStatusCheck("tok-keep", () => "tok-keep", WS_KEY, onExpired)).rejects.toThrow();
    await expect(handleWorkspaceStatusCheck("tok-keep", () => "tok-keep", WS_KEY, onExpired)).rejects.toThrow();

    expect(localStorage.getItem(WS_KEY)).toBe("tok-keep");
    expect(localStorage.getItem("auth_token")).toBe("keep-auth");
    expect(onExpired).not.toHaveBeenCalled();
  });

  it("Test F & G: ignores stale 404 for token A when active token changed to B", async () => {
    localStorage.setItem(WS_KEY, "tok-B");
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(new Response(null, { status: 404 }));
    const onExpired = vi.fn();

    await expect(
      handleWorkspaceStatusCheck("tok-A", () => "tok-B", WS_KEY, onExpired)
    ).rejects.toThrow("This workspace session has expired");
    expect(localStorage.getItem(WS_KEY)).toBe("tok-B");
    expect(onExpired).not.toHaveBeenCalled();
  });
});
