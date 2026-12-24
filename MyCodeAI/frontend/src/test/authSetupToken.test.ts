import { afterEach, describe, expect, it, vi } from "vitest";
import { setupAccount } from "../services/auth";

describe("setupAccount X-Setup-Token handling", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("sends X-Setup-Token only when setupToken is non-empty", async () => {
    const fetchSpy = vi
      .spyOn(globalThis, "fetch")
      .mockImplementation(() =>
        Promise.resolve(
          new Response(
            JSON.stringify({
              access_token: "",
              token_type: "bearer",
              user: { user_id: "u1", username: "admin", role: "admin" },
            }),
            { status: 201, headers: { "Content-Type": "application/json" } },
          ),
        ),
      );

    await setupAccount({ username: "admin", password: "StrongPassword123!" });
    const firstHeaders = (fetchSpy.mock.calls[0]?.[1]?.headers ?? {}) as Record<string, string>;
    expect(firstHeaders["X-Setup-Token"]).toBeUndefined();

    await setupAccount({
      username: "admin",
      password: "StrongPassword123!",
      setupToken: "my-secret-setup-token",
    });
    const secondHeaders = (fetchSpy.mock.calls[1]?.[1]?.headers ?? {}) as Record<string, string>;
    expect(secondHeaders["X-Setup-Token"]).toBe("my-secret-setup-token");
  });

  it("throws a clear message on 403", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(JSON.stringify({}), {
        status: 403,
        headers: { "Content-Type": "application/json" },
      }),
    );

    await expect(
      setupAccount({ username: "admin", password: "StrongPassword123!" }),
    ).rejects.toThrow("Invalid or missing setup token (403).");
  });
});
