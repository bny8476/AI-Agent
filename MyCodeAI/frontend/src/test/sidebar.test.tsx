import { render, screen } from "@testing-library/react";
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
