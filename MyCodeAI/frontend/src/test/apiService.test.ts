import { afterEach, describe, expect, it, vi } from "vitest";
import { sendChatMessage } from "../services/api";

describe("API service (sendChatMessage)", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("sends chat request and returns parsed JSON on success", async () => {
    const mockFetch = vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(
        JSON.stringify({
          reply: "Hello!",
          model: "qwen3",
          provider: "ollama",
          usage: {},
          request_id: "req-1",
        }),
        { status: 200, headers: { "Content-Type": "application/json" } }
      )
    );

    const res = await sendChatMessage({ message: "Hi", history: [] });
    expect(res.reply).toBe("Hello!");
    expect(mockFetch).toHaveBeenCalledTimes(1);
  });

  it("throws descriptive error on non-OK HTTP response", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify({ detail: "Provider unavailable" }), {
        status: 502,
        headers: { "Content-Type": "application/json" },
      })
    );

    await expect(sendChatMessage({ message: "Hi", history: [] })).rejects.toThrow(
      "Provider unavailable"
    );
  });
});
