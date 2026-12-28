import { describe, it, expect, vi } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import { SearchModal, ConversationSearchItem } from "../components/SearchModal/SearchModal";

const ITEMS: ConversationSearchItem[] = [
  {
    conversationId: "c1",
    title: "React Hooks Discussion",
    mode: "chat",
    matchType: "message",
    messageRole: "assistant",
    preview: "Use useMemo to avoid recomputing expensive derived lists on every render.",
  },
  {
    conversationId: "c2",
    title: "Backend FastAPI Refactor",
    mode: "codex",
    matchType: "title",
  },
  {
    conversationId: "c1",
    title: "React Hooks Discussion",
    mode: "chat",
    matchType: "title",
  },
];

describe("SearchModal conversation search", () => {
  it("matches chat/codex titles and active message content case-insensitively, deduplicates, and caps at 20", () => {
    const many: ConversationSearchItem[] = [
      ...ITEMS,
      ...Array.from({ length: 25 }, (_, i) => ({
        conversationId: `extra-${i}`,
        title: `Extra Chat ${i}`,
        mode: "chat" as const,
        matchType: "title" as const,
      })),
    ];

    render(
      <SearchModal
        isOpen
        onClose={vi.fn()}
        onSelect={vi.fn()}
        recentItems={[]}
        projects={[]}
        conversationItems={many}
        onSelectConversation={vi.fn()}
      />,
    );

    const buttons = screen.getAllByRole("button").filter((b) => b.className.includes("search-modal-item"));
    expect(buttons).toHaveLength(20);

    const input = screen.getByPlaceholderText("Search conversations...");
    fireEvent.change(input, { target: { value: "usememo" } });
    expect(screen.getByText("React Hooks Discussion")).toBeInTheDocument();
    expect(screen.queryByText("Backend FastAPI Refactor")).not.toBeInTheDocument();

    fireEvent.change(input, { target: { value: "fastapi" } });
    expect(screen.getByText("Backend FastAPI Refactor")).toBeInTheDocument();

    fireEvent.change(input, { target: { value: "nonexistent-xyz" } });
    expect(screen.getByText("No matching results.")).toBeInTheDocument();
  });

  it("navigates to selected chat or codex conversation and closes on Escape", () => {
    const onClose = vi.fn();
    const onSelectConversation = vi.fn();

    render(
      <SearchModal
        isOpen
        onClose={onClose}
        onSelect={vi.fn()}
        recentItems={[]}
        projects={[]}
        conversationItems={ITEMS}
        onSelectConversation={onSelectConversation}
      />,
    );

    fireEvent.click(screen.getByText("Backend FastAPI Refactor"));
    expect(onSelectConversation).toHaveBeenCalledWith(ITEMS[1]);
    expect(onClose).toHaveBeenCalledTimes(1);

    fireEvent.keyDown(window, { key: "Escape" });
    expect(onClose).toHaveBeenCalledTimes(2);
  });
});
