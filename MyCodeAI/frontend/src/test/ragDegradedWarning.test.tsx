import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ChatPanel } from "../components/Chat/ChatPanel";
import * as api from "../services/api";

const WARNING_TEXT =
  "RAG retrieval was unavailable for this response. The answer may not include information from your documents or code.";

describe("ChatPanel per-message degraded RAG warning", () => {
  it("renders accessible warning only on assistant messages with non-empty rag_error and hides raw exception details", async () => {
    const sendSpy = vi
      .spyOn(api, "sendChatMessage")
      .mockResolvedValueOnce({
        reply: "First answer without RAG.",
        model: "qwen3:0.6b",
        provider: "ollama",
        usage: {},
        request_id: "r1",
        rag_error: "ChromaDB connection refused at 10.0.0.5:8000",
      })
      .mockResolvedValueOnce({
        reply: "Second answer with healthy RAG.",
        model: "qwen3:0.6b",
        provider: "ollama",
        usage: {},
        request_id: "r2",
        rag_error: null,
      })
      .mockResolvedValueOnce({
        reply: "Third answer with empty rag_error.",
        model: "qwen3:0.6b",
        provider: "ollama",
        usage: {},
        request_id: "r3",
        rag_error: "",
      });

    const user = userEvent.setup();
    render(<ChatPanel mode="chat" />);

    const input = screen.getByPlaceholderText("Ask anything or drop a file...");
    await user.type(input, "First question{enter}");

    await waitFor(() => {
      expect(screen.getByText("First answer without RAG.")).toBeInTheDocument();
    });

    const warnings1 = screen.getAllByRole("status");
    expect(warnings1).toHaveLength(1);
    expect(warnings1[0]).toHaveTextContent(WARNING_TEXT);
    expect(document.body.textContent).not.toContain("10.0.0.5:8000");

    // Subsequent successful response (rag_error: null) has no warning; first retains its warning
    await user.type(input, "Second question{enter}");
    await waitFor(() => {
      expect(screen.getByText("Second answer with healthy RAG.")).toBeInTheDocument();
    });
    expect(screen.getAllByRole("status")).toHaveLength(1);

    // Empty string rag_error produces no new warning
    await user.type(input, "Third question{enter}");
    await waitFor(() => {
      expect(screen.getByText("Third answer with empty rag_error.")).toBeInTheDocument();
    });
    expect(screen.getAllByRole("status")).toHaveLength(1);

    sendSpy.mockRestore();
  });
});
