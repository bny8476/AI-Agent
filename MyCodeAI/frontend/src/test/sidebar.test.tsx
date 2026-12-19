import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ChatSidebar } from "../components/ChatSidebar/ChatSidebar";

describe("ChatSidebar navigation", () => {
  it("renders navigation items and triggers onNewChat", async () => {
    const user = userEvent.setup();
    const onClose = vi.fn();
    const onNewChat = vi.fn();

    render(<ChatSidebar isOpen={true} onClose={onClose} onNewChat={onNewChat} />);

    expect(screen.getByText("MyAI")).toBeInTheDocument();
    const newChatBtn = screen.getByRole("button", { name: /new chat/i });
    await user.click(newChatBtn);
    expect(onNewChat).toHaveBeenCalledTimes(1);
  });
});

describe("ChatSidebar compact mode", () => {
  it("applies chat-sidebar-compact class, preserves aria-label/title, and keeps onNewChat working", () => {
    const onNewChat = vi.fn();
    const { container } = render(
      <ChatSidebar isOpen={true} compactSidebar={true} onClose={vi.fn()} onNewChat={onNewChat} />
    );

    const aside = container.querySelector("aside");
    expect(aside?.className).toContain("chat-sidebar-compact");

    const newChatBtn = screen.getByRole("button", { name: "New chat" });
    expect(newChatBtn.getAttribute("title")).toBe("New chat");
    fireEvent.click(newChatBtn);
    expect(onNewChat).toHaveBeenCalledTimes(1);
  });
});

describe("ChatSidebar showSidebarLabels", () => {
  it("applies chat-sidebar-hide-labels when showSidebarLabels is false and preserves aria-label/title", () => {
    const { container } = render(
      <ChatSidebar
        isOpen={true}
        compactSidebar={false}
        showSidebarLabels={false}
        onClose={vi.fn()}
        onNewChat={vi.fn()}
      />
    );

    const aside = container.querySelector("aside");
    expect(aside?.className).toContain("chat-sidebar-hide-labels");
    expect(aside?.className).not.toContain("chat-sidebar-compact");

    const newChatBtn = screen.getByRole("button", { name: "New chat" });
    expect(newChatBtn.getAttribute("title")).toBe("New chat");
  });
});
