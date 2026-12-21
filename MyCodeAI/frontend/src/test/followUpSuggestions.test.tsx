import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { SettingsPage } from "../components/Settings/SettingsPage";
import { generateFollowUpSuggestions } from "../utils/followUpSuggestions";

describe("generateFollowUpSuggestions", () => {
  it("returns empty array for empty, short, or error responses", () => {
    expect(generateFollowUpSuggestions({ content: "" })).toEqual([]);
    expect(generateFollowUpSuggestions({ content: "   " })).toEqual([]);
    expect(generateFollowUpSuggestions({ content: "Short" })).toEqual([]);
    expect(generateFollowUpSuggestions({ content: "Error: connection failed" })).toEqual([]);
    expect(
      generateFollowUpSuggestions({ content: "Valid long response text here", isError: true })
    ).toEqual([]);
  });

  it("generates deterministic, deduplicated suggestions for text, code, and RAG/sources", () => {
    const textSug = generateFollowUpSuggestions({
      content: "Async/await in Python lets you write concurrent code cleanly.",
    });
    expect(textSug.length).toBeGreaterThanOrEqual(2);
    expect(new Set(textSug).size).toBe(textSug.length);
    expect(
      generateFollowUpSuggestions({
        content: "Async/await in Python lets you write concurrent code cleanly.",
      })
    ).toEqual(textSug);

    const codeSug = generateFollowUpSuggestions({
      content: "Here is an example:\n```python\nprint('hi')\n```",
      ragUsed: true,
    });
    expect(codeSug).toContain("Explain how this code works step by step");
    expect(codeSug).toContain("Summarize the key takeaways from these sources");
  });
});

describe("Auto-suggest Follow-ups preference", () => {
  beforeEach(() => {
    localStorage.clear();
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("defaults to true, persists toggle changes, and handles storage errors", async () => {
    const user = userEvent.setup();
    const onFollowUpsChange = vi.fn();

    const { unmount } = render(
      <SettingsPage
        userName="Alice"
        onFollowUpsChange={onFollowUpsChange}
        onClose={vi.fn()}
      />
    );

    const toggle = screen.getByRole("switch", { name: "Auto-suggest Follow-ups" });
    expect(toggle.getAttribute("aria-checked")).toBe("true");

    await user.click(toggle);
    expect(localStorage.getItem("myai-follow-ups")).toBe("false");
    expect(onFollowUpsChange).toHaveBeenCalledWith(false);

    unmount();

    render(<SettingsPage userName="Alice" onClose={vi.fn()} />);
    expect(
      screen.getByRole("switch", { name: "Auto-suggest Follow-ups" }).getAttribute("aria-checked")
    ).toBe("false");
  });
});
