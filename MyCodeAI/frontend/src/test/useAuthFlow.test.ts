import { act, renderHook, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { useAuthFlow } from "../hooks/useAuthFlow";
import * as authService from "../services/auth";

describe("useAuthFlow", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("starts in loading state and transitions to authenticated when fetchAuthStatus succeeds", async () => {
    vi.spyOn(authService, "fetchAuthStatus").mockResolvedValueOnce({
      needs_setup: false,
      authenticated: true,
      user: null,
    });

    const { result } = renderHook(() => useAuthFlow());
    expect(result.current.authState).toBe("loading");
    expect(result.current.isAuthenticated).toBe(false);

    await waitFor(() => {
      expect(result.current.authState).toBe("authenticated");
    });
    expect(result.current.isAuthenticated).toBe(true);
  });

  it("transitions to unauthenticated when fetchAuthStatus returns false", async () => {
    vi.spyOn(authService, "fetchAuthStatus").mockResolvedValueOnce({
      needs_setup: false,
      authenticated: false,
      user: null,
    });

    const { result } = renderHook(() => useAuthFlow());
    await waitFor(() => {
      expect(result.current.authState).toBe("unauthenticated");
    });
    expect(result.current.isAuthenticated).toBe(false);
  });

  it("falls back to unauthenticated on fetchAuthStatus failure", async () => {
    vi.spyOn(authService, "fetchAuthStatus").mockRejectedValueOnce(new Error("Network error"));

    const { result } = renderHook(() => useAuthFlow());
    await waitFor(() => {
      expect(result.current.authState).toBe("unauthenticated");
    });
  });

  it("supports signup -> verify -> otp -> setup -> authenticated and logout transitions", async () => {
    vi.spyOn(authService, "fetchAuthStatus").mockResolvedValueOnce({
      needs_setup: false,
      authenticated: false,
      user: null,
    });

    const { result } = renderHook(() => useAuthFlow());
    await waitFor(() => {
      expect(result.current.authState).toBe("unauthenticated");
    });

    act(() => {
      result.current.setAuthView("signup");
      result.current.setPendingEmail("alice@example.com");
    });
    expect(result.current.authView).toBe("signup");
    expect(result.current.pendingEmail).toBe("alice@example.com");

    act(() => result.current.setAuthView("verify"));
    expect(result.current.authView).toBe("verify");

    act(() => result.current.setAuthView("otp"));
    expect(result.current.authView).toBe("otp");

    act(() => result.current.setAuthView("setup"));
    expect(result.current.authView).toBe("setup");

    act(() => {
      result.current.setAuthState("authenticated");
      result.current.setAuthView("none");
    });
    expect(result.current.isAuthenticated).toBe(true);
    expect(result.current.authView).toBe("none");

    // Logout
    act(() => {
      result.current.setAuthView("signin");
      result.current.setAuthState("unauthenticated");
    });
    expect(result.current.isAuthenticated).toBe(false);
    expect(result.current.authView).toBe("signin");
  });
});
