import { afterEach, describe, expect, it, vi } from "vitest";
import { handleWorkspaceStatusCheck } from "../services/terminal";

const WS_TOKEN_KEY = "mycodeai_codex_ws_token";
const WS_NAME_KEY = "mycodeai_codex_ws_name";

describe("Stale workspace token cleanup", () => {
  afterEach(() => {
    vi.restoreAllMocks();
    localStorage.clear();
    sessionStorage.clear();
  });

  it("1. Active token returns 404: clears both workspace keys from sessionStorage and preserves auth", async () => {
    sessionStorage.setItem(WS_TOKEN_KEY, "tok-expired");
    sessionStorage.setItem(WS_NAME_KEY, "MyCodeAI-Test");
    localStorage.setItem("auth_token", "keep-me");
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(new Response(null, { status: 404 }));
    const onExpired = vi.fn(() => {
      sessionStorage.removeItem(WS_NAME_KEY);
    });

    const ok = await handleWorkspaceStatusCheck(
      "tok-expired",
      () => "tok-expired",
      WS_TOKEN_KEY,
      onExpired,
      sessionStorage
    );
    expect(ok).toBe(false);
    expect(sessionStorage.getItem(WS_TOKEN_KEY)).toBeNull();
    expect(sessionStorage.getItem(WS_NAME_KEY)).toBeNull();
    expect(localStorage.getItem("auth_token")).toBe("keep-me");
    expect(onExpired).toHaveBeenCalledWith("This workspace session has expired. Please reopen the folder to continue.");
  });

  it("2. Old token returns 404 while a newer token is active: newer token and workspace state remain unchanged", async () => {
    sessionStorage.setItem(WS_TOKEN_KEY, "tok-B");
    sessionStorage.setItem(WS_NAME_KEY, "Project-B");
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(new Response(null, { status: 404 }));
    const onExpired = vi.fn();

    await expect(
      handleWorkspaceStatusCheck("tok-A", () => "tok-B", WS_TOKEN_KEY, onExpired, sessionStorage)
    ).rejects.toThrow("This workspace session has expired");
    expect(sessionStorage.getItem(WS_TOKEN_KEY)).toBe("tok-B");
    expect(sessionStorage.getItem(WS_NAME_KEY)).toBe("Project-B");
    expect(onExpired).not.toHaveBeenCalled();
  });

  it("3. HTTP 401 and 403: token remains unchanged and no unhandled rejection when caught", async () => {
    sessionStorage.setItem(WS_TOKEN_KEY, "tok-auth");
    localStorage.setItem("auth_token", "keep-auth");
    const onExpired = vi.fn();

    vi.spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(new Response(JSON.stringify({ detail: "Unauthorized" }), { status: 401 }))
      .mockResolvedValueOnce(new Response(JSON.stringify({ detail: "Forbidden" }), { status: 403 }));

    await expect(
      handleWorkspaceStatusCheck("tok-auth", () => "tok-auth", WS_TOKEN_KEY, onExpired, sessionStorage)
    ).rejects.toThrow();
    await expect(
      handleWorkspaceStatusCheck("tok-auth", () => "tok-auth", WS_TOKEN_KEY, onExpired, sessionStorage)
    ).rejects.toThrow();

    expect(sessionStorage.getItem(WS_TOKEN_KEY)).toBe("tok-auth");
    expect(localStorage.getItem("auth_token")).toBe("keep-auth");
    expect(onExpired).not.toHaveBeenCalled();
  });

  it("4. HTTP 500: token remains unchanged", async () => {
    sessionStorage.setItem(WS_TOKEN_KEY, "tok-500");
    const onExpired = vi.fn();

    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(JSON.stringify({ detail: "Server error" }), { status: 500 })
    );

    await expect(
      handleWorkspaceStatusCheck("tok-500", () => "tok-500", WS_TOKEN_KEY, onExpired, sessionStorage)
    ).rejects.toThrow("Server error");
    expect(sessionStorage.getItem(WS_TOKEN_KEY)).toBe("tok-500");
    expect(onExpired).not.toHaveBeenCalled();
  });

  it("5. Network failure and timeout: token remains unchanged", async () => {
    sessionStorage.setItem(WS_TOKEN_KEY, "tok-net");
    const onExpired = vi.fn();

    vi.spyOn(globalThis, "fetch")
      .mockRejectedValueOnce(new TypeError("Failed to fetch"))
      .mockRejectedValueOnce(new DOMException("The operation was aborted", "AbortError"));

    await expect(
      handleWorkspaceStatusCheck("tok-net", () => "tok-net", WS_TOKEN_KEY, onExpired, sessionStorage)
    ).rejects.toThrow("Failed to fetch");
    await expect(
      handleWorkspaceStatusCheck("tok-net", () => "tok-net", WS_TOKEN_KEY, onExpired, sessionStorage)
    ).rejects.toThrow("The operation was aborted");

    expect(sessionStorage.getItem(WS_TOKEN_KEY)).toBe("tok-net");
    expect(onExpired).not.toHaveBeenCalled();
  });

  it("6. Successful status check: workspace remains active", async () => {
    sessionStorage.setItem(WS_TOKEN_KEY, "tok-ok");
    sessionStorage.setItem(WS_NAME_KEY, "MyCodeAI-Test");
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(JSON.stringify({ valid: true, name: "MyCodeAI-Test" }), { status: 200 })
    );
    const onExpired = vi.fn();

    const ok = await handleWorkspaceStatusCheck(
      "tok-ok",
      () => "tok-ok",
      WS_TOKEN_KEY,
      onExpired,
      sessionStorage
    );
    expect(ok).toBe(true);
    expect(sessionStorage.getItem(WS_TOKEN_KEY)).toBe("tok-ok");
    expect(sessionStorage.getItem(WS_NAME_KEY)).toBe("MyCodeAI-Test");
    expect(onExpired).not.toHaveBeenCalled();
  });

  it("7 & 8. Unmount cancellation and pending-request token replacement do not overwrite newer state", async () => {
    let activeToken: string | null = "tok-old";
    let cancelled = false;
    let resolveFetch!: (res: Response) => void;
    vi.spyOn(globalThis, "fetch").mockReturnValueOnce(
      new Promise<Response>((resolve) => {
        resolveFetch = resolve;
      })
    );

    sessionStorage.setItem(WS_TOKEN_KEY, "tok-old");
    const onExpired = vi.fn(() => {
      if (cancelled) return;
      sessionStorage.removeItem(WS_NAME_KEY);
    });

    const pending = handleWorkspaceStatusCheck(
      "tok-old",
      () => activeToken,
      WS_TOKEN_KEY,
      onExpired,
      sessionStorage
    ).catch(() => false);

    // Simulate user selecting a new workspace AND/OR component unmounting while request is in flight
    activeToken = "tok-new";
    sessionStorage.setItem(WS_TOKEN_KEY, "tok-new");
    cancelled = true;
    resolveFetch(new Response(null, { status: 404 }));

    const result = await pending;
    expect(result).toBe(false);
    expect(sessionStorage.getItem(WS_TOKEN_KEY)).toBe("tok-new");
    expect(onExpired).not.toHaveBeenCalled();
  });
});
