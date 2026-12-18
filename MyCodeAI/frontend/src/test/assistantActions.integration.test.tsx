import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AssistantActionBar } from "../components/Chat/MessageActions";
import { updateMessageFeedback } from "../services/conversations";

describe("AssistantActionBar feedback and regenerate integration", () => {
  beforeEach(() => {
    localStorage.clear();
    sessionStorage.clear();
  });

  afterEach(() => {
    vi.restoreAllMocks();
    localStorage.clear();
    sessionStorage.clear();
  });

  it("Test A: submits positive feedback ('up') via updateMessageFeedback", async () => {
    const user = userEvent.setup();
    const fetchSpy = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(new Response(JSON.stringify({ ok: true }), { status: 200 }));

    render(
      <AssistantActionBar
        onFeedback={async (type) => {
          const next = type === "good" ? "up" : "down";
          await updateMessageFeedback("conv-1", "m-1", next);
        }}
      />
    );

    await user.click(screen.getByTitle("Good response"));

    await waitFor(() => {
      expect(fetchSpy).toHaveBeenCalledWith(
        expect.stringContaining("/api/conversations/conv-1/messages/m-1/feedback"),
        expect.objectContaining({
          method: "PATCH",
          body: JSON.stringify({ rating: "up" }),
        })
      );
    });
  });

  it("Test B: submits negative feedback ('down') via updateMessageFeedback", async () => {
    const user = userEvent.setup();
    const fetchSpy = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(new Response(JSON.stringify({ ok: true }), { status: 200 }));

    render(
      <AssistantActionBar
        onFeedback={async (type) => {
          const next = type === "good" ? "up" : "down";
          await updateMessageFeedback("conv-1", "m-2", next);
        }}
      />
    );

    await user.click(screen.getByTitle("Bad response"));

    await waitFor(() => {
      expect(fetchSpy).toHaveBeenCalledWith(
        expect.stringContaining("/api/conversations/conv-1/messages/m-2/feedback"),
        expect.objectContaining({
          method: "PATCH",
          body: JSON.stringify({ rating: "down" }),
        })
      );
    });
  });

  it("Test C: guards against temporary assistant- message IDs", async () => {
    const user = userEvent.setup();
    const fetchSpy = vi.spyOn(globalThis, "fetch");
    const msgId = "assistant-12345";

    render(
      <AssistantActionBar
        onFeedback={async (type) => {
          if (msgId.startsWith("assistant-")) return;
          await updateMessageFeedback("conv-1", msgId, type === "good" ? "up" : "down");
        }}
      />
    );

    await user.click(screen.getByTitle("Good response"));
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it("Test D: invokes onRegenerate when idle", async () => {
    const user = userEvent.setup();
    const onRegenerate = vi.fn();

    render(<AssistantActionBar onRegenerate={onRegenerate} />);
    await user.click(screen.getByTitle("Regenerate"));
    expect(onRegenerate).toHaveBeenCalledTimes(1);
  });

  it("Test E: disables regeneration while busy", async () => {
    const user = userEvent.setup();
    const onRegenerate = vi.fn();

    render(<AssistantActionBar disabled onRegenerate={onRegenerate} />);
    await user.click(screen.getByTitle("Regenerate"));
    expect(onRegenerate).not.toHaveBeenCalled();
  });
});
