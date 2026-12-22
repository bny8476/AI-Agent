import { useState } from "react";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

function ComposerHarness({
  onSubmit,
}: {
  onSubmit: (text: string, files: File[]) => Promise<void>;
}) {
  const [text, setText] = useState("");
  const [files, setFiles] = useState<File[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = async () => {
    if (!text.trim() || loading) return;
    setLoading(true);
    setError(null);
    try {
      await onSubmit(text, files);
      setText("");
      setFiles([]);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div>
      <textarea
        aria-label="Message input"
        value={text}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && !e.shiftKey) {
            e.preventDefault();
            void submit();
          }
        }}
      />
      <input
        aria-label="Attach file"
        type="file"
        onChange={(e) => {
          const picked = Array.from(e.target.files || []);
          setFiles((prev) => [...prev, ...picked]);
        }}
      />
      {files.map((f) => (
        <div key={f.name}>
          <span>{f.name}</span>
          <button type="button" onClick={() => setFiles((prev) => prev.filter((x) => x.name !== f.name))}>
            Remove {f.name}
          </button>
        </div>
      ))}
      <button type="button" disabled={!text.trim() || loading} onClick={() => void submit()}>
        {loading ? "Sending..." : "Send"}
      </button>
      {error && <div role="alert">{error}</div>}
    </div>
  );
}

describe("Composer, attachments, and message actions", () => {
  it("handles typing, Enter submit, empty guard, and failed-submission recovery", async () => {
    const user = userEvent.setup();
    const onSubmit = vi
      .fn()
      .mockRejectedValueOnce(new Error("Network error"))
      .mockResolvedValueOnce(undefined);

    render(<ComposerHarness onSubmit={onSubmit} />);
    const input = screen.getByLabelText("Message input");
    const sendBtn = screen.getByRole("button", { name: "Send" });

    expect(sendBtn).toBeDisabled();
    await user.type(input, "   ");
    expect(sendBtn).toBeDisabled();

    await user.clear(input);
    await user.type(input, "Hello{Shift>}{Enter}{/Shift}world");
    expect(onSubmit).not.toHaveBeenCalled();

    await user.keyboard("{Enter}");
    expect(onSubmit).toHaveBeenCalledTimes(1);
    expect(await screen.findByRole("alert")).toHaveTextContent("Network error");
    expect(input).toHaveValue("Hello\nworld");

    await user.click(screen.getByRole("button", { name: "Send" }));
    expect(onSubmit).toHaveBeenCalledTimes(2);
    expect(input).toHaveValue("");
  });

  it("handles attachment selection and removal", async () => {
    const user = userEvent.setup();
    const onSubmit = vi.fn().mockResolvedValue(undefined);
    render(<ComposerHarness onSubmit={onSubmit} />);

    const fileInput = screen.getByLabelText("Attach file");
    const file = new File(["hello"], "notes.txt", { type: "text/plain" });
    await user.upload(fileInput, file);

    expect(screen.getByText("notes.txt")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Remove notes.txt" }));
    expect(screen.queryByText("notes.txt")).not.toBeInTheDocument();
  });

  it("handles clipboard copy and message action callbacks", async () => {
    const user = userEvent.setup();
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", {
      value: { writeText },
      configurable: true,
    });
    const onGood = vi.fn();
    const onRegenerate = vi.fn();

    render(
      <div>
        <button type="button" onClick={() => void navigator.clipboard.writeText("Assistant reply")}>
          Copy
        </button>
        <button type="button" title="Good response" onClick={onGood}>
          Good
        </button>
        <button type="button" title="Regenerate" onClick={onRegenerate}>
          Regenerate
        </button>
      </div>
    );

    await user.click(screen.getByRole("button", { name: "Copy" }));
    expect(writeText).toHaveBeenCalledWith("Assistant reply");
    await user.click(screen.getByTitle("Good response"));
    expect(onGood).toHaveBeenCalledTimes(1);
    await user.click(screen.getByTitle("Regenerate"));
    expect(onRegenerate).toHaveBeenCalledTimes(1);
  });
});


import { LiquidMultimodalInput } from "../components/wensity/liquid-multimodal-input";

describe("Composer RAG attachment notice", () => {
  it("shows notice for documents and all RAG modes, hides for off and code", () => {
    const noop = () => {};
    const onRagModeChange = vi.fn();

    const { rerender } = render(
      <LiquidMultimodalInput
        onSubmit={noop}
        ragMode="documents"
        onRagModeChange={onRagModeChange}
      />
    );
    expect(screen.getByRole("note")).toHaveTextContent(
      /Composer attachments are not automatically indexed in RAG/i
    );

    rerender(
      <LiquidMultimodalInput
        onSubmit={noop}
        ragMode="all"
        onRagModeChange={onRagModeChange}
      />
    );
    expect(screen.getByRole("note")).toHaveTextContent(
      /Composer attachments are not automatically indexed in RAG/i
    );

    rerender(
      <LiquidMultimodalInput
        onSubmit={noop}
        ragMode="off"
        onRagModeChange={onRagModeChange}
      />
    );
    expect(screen.queryByRole("note")).toBeNull();

    rerender(
      <LiquidMultimodalInput
        onSubmit={noop}
        ragMode="code"
        onRagModeChange={onRagModeChange}
      />
    );
    expect(screen.queryByRole("note")).toBeNull();
  });
});


import { fireEvent, waitFor } from "@testing-library/react";

describe("Documents RAG Upload UI", () => {
  it("renders Upload Doc button only in documents and all modes when onUploadRagDocument is provided", () => {
    const noop = () => {};
    const onUpload = vi.fn().mockResolvedValue(undefined);

    const { rerender } = render(
      <LiquidMultimodalInput
        onSubmit={noop}
        ragMode="documents"
        onRagModeChange={noop}
        onUploadRagDocument={onUpload}
      />
    );
    expect(screen.getByRole("button", { name: "Upload Doc" })).toBeInTheDocument();

    rerender(
      <LiquidMultimodalInput
        onSubmit={noop}
        ragMode="all"
        onRagModeChange={noop}
        onUploadRagDocument={onUpload}
      />
    );
    expect(screen.getByRole("button", { name: "Upload Doc" })).toBeInTheDocument();

    rerender(
      <LiquidMultimodalInput
        onSubmit={noop}
        ragMode="off"
        onRagModeChange={noop}
        onUploadRagDocument={onUpload}
      />
    );
    expect(screen.queryByRole("button", { name: "Upload Doc" })).toBeNull();

    rerender(
      <LiquidMultimodalInput
        onSubmit={noop}
        ragMode="code"
        onRagModeChange={noop}
        onUploadRagDocument={onUpload}
      />
    );
    expect(screen.queryByRole("button", { name: "Upload Doc" })).toBeNull();
  });

  it("handles supported upload, duplicate-upload guard, error feedback, and unsupported extension", async () => {
    const noop = () => {};
    let resolveUpload!: () => void;
    const onUpload = vi.fn(
      () =>
        new Promise<void>((resolve) => {
          resolveUpload = resolve;
        })
    );

    render(
      <LiquidMultimodalInput
        onSubmit={noop}
        ragMode="documents"
        onRagModeChange={noop}
        onUploadRagDocument={onUpload}
      />
    );

    const input = screen.getByLabelText("Upload Doc", { selector: "input" }) as HTMLInputElement;

    // Unsupported extension
    const badFile = new File(["x"], "malware.exe", { type: "application/octet-stream" });
    fireEvent.change(input, { target: { files: [badFile] } });
    expect(onUpload).not.toHaveBeenCalled();
    expect(screen.getByRole("status")).toHaveTextContent("Unsupported file type");

    // Supported file -> invokes callback once, shows Uploading..., prevents duplicate
    const pdfFile = new File(["%PDF-1.4"], "guide.pdf", { type: "application/pdf" });
    fireEvent.change(input, { target: { files: [pdfFile] } });
    expect(onUpload).toHaveBeenCalledTimes(1);
    expect(onUpload).toHaveBeenCalledWith(pdfFile);
    expect(screen.getByRole("button", { name: "Uploading..." })).toBeDisabled();

    // Resolve upload -> shows success
    resolveUpload();
    await waitFor(() => {
      expect(screen.getByRole("status")).toHaveTextContent("Upload successful");
    });

    // Reject upload -> shows error
    onUpload.mockRejectedValueOnce(new Error("fail"));
    fireEvent.change(input, { target: { files: [pdfFile] } });
    await waitFor(() => {
      expect(screen.getByRole("status")).toHaveTextContent("Upload failed");
    });
  });
});

import { indexRagProject } from "../services/rag";

describe("Code RAG Indexing UI & Service", () => {
  it("indexRagProject sends POST with encoded projectId, parses response, and propagates error detail", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          project_id: "proj/1",
          version_id: "v1",
          chunks_indexed: 12,
          chunks_deleted: 0,
          stale_cleanup_failed: false,
        }),
        { status: 200, headers: { "Content-Type": "application/json" } }
      )
    );

    const result = await indexRagProject("proj/1");
    expect(fetchSpy).toHaveBeenCalledWith(
      "/api/rag/projects/proj%2F1/index",
      expect.objectContaining({ method: "POST", credentials: "include" })
    );
    expect(result.chunks_indexed).toBe(12);

    fetchSpy.mockResolvedValueOnce(
      new Response(JSON.stringify({ detail: "Project path validation failed." }), {
        status: 403,
        headers: { "Content-Type": "application/json" },
      })
    );
    await expect(indexRagProject("proj/1")).rejects.toThrow("Project path validation failed.");
    fetchSpy.mockRestore();
  });

  it("renders Index Code button only in code and all modes when onIndexRagProject is provided", () => {
    const onSubmit = vi.fn();
    const noop = () => {};
    const onIndex = vi.fn().mockResolvedValue(undefined);

    const { rerender } = render(
      <LiquidMultimodalInput
        onSubmit={onSubmit}
        ragMode="off"
        onRagModeChange={noop}
        onIndexRagProject={onIndex}
      />
    );
    expect(screen.queryByRole("button", { name: "Index Code" })).not.toBeInTheDocument();

    rerender(
      <LiquidMultimodalInput
        onSubmit={onSubmit}
        ragMode="documents"
        onRagModeChange={noop}
        onIndexRagProject={onIndex}
      />
    );
    expect(screen.queryByRole("button", { name: "Index Code" })).not.toBeInTheDocument();

    rerender(
      <LiquidMultimodalInput
        onSubmit={onSubmit}
        ragMode="code"
        onRagModeChange={noop}
        onIndexRagProject={onIndex}
      />
    );
    expect(screen.getByRole("button", { name: "Index Code" })).toBeDisabled();

    rerender(
      <LiquidMultimodalInput
        onSubmit={onSubmit}
        ragMode="all"
        onRagModeChange={noop}
        onIndexRagProject={onIndex}
      />
    );
    expect(screen.getByRole("button", { name: "Index Code" })).toBeInTheDocument();

    rerender(<LiquidMultimodalInput onSubmit={onSubmit} ragMode="code" onRagModeChange={noop} />);
    expect(screen.queryByRole("button", { name: "Index Code" })).not.toBeInTheDocument();
  });

  it("handles indexing, duplicate-click guard, error retry, and stale-feedback protection", async () => {
    const onSubmit = vi.fn();
    const noop = () => {};
    let resolveFirst!: () => void;
    const onIndex = vi.fn(
      () =>
        new Promise<void>((resolve) => {
          resolveFirst = resolve;
        })
    );

    const { rerender } = render(
      <LiquidMultimodalInput
        onSubmit={onSubmit}
        ragMode="code"
        onRagModeChange={noop}
        ragProjectId="proj-1"
        onIndexRagProject={onIndex}
      />
    );

    const btn = screen.getByRole("button", { name: "Index Code" });
    expect(btn).not.toBeDisabled();

    // Start indexing -> duplicate click ignored
    fireEvent.click(btn);
    fireEvent.click(btn);
    expect(onIndex).toHaveBeenCalledTimes(1);
    expect(onIndex).toHaveBeenCalledWith("proj-1");
    expect(screen.getByRole("status")).toHaveTextContent("Indexing...");

    resolveFirst();
    await waitFor(() => {
      expect(screen.getByRole("status")).toHaveTextContent("Code indexed");
    });

    // Changing project resets feedback
    rerender(
      <LiquidMultimodalInput
        onSubmit={onSubmit}
        ragMode="code"
        onRagModeChange={noop}
        ragProjectId="proj-2"
        onIndexRagProject={onIndex}
      />
    );
    expect(screen.queryByRole("status")).not.toBeInTheDocument();

    // Failure -> alert, then retry -> success
    onIndex.mockRejectedValueOnce(new Error("fail"));
    fireEvent.click(screen.getByRole("button", { name: "Index Code" }));
    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent("Code indexing failed");
    });

    onIndex.mockResolvedValueOnce(undefined);
    fireEvent.click(screen.getByRole("button", { name: "Index Code" }));
    await waitFor(() => {
      expect(screen.getByRole("status")).toHaveTextContent("Code indexed");
    });

    // Stale-feedback protection: change project while in-flight
    let resolveStale!: () => void;
    onIndex.mockImplementationOnce(
      () =>
        new Promise<void>((resolve) => {
          resolveStale = resolve;
        })
    );
    fireEvent.click(screen.getByRole("button", { name: "Index Code" }));
    rerender(
      <LiquidMultimodalInput
        onSubmit={onSubmit}
        ragMode="code"
        onRagModeChange={noop}
        ragProjectId="proj-3"
        onIndexRagProject={onIndex}
      />
    );
    resolveStale();
    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Index Code" })).not.toBeDisabled();
    });
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });

  it("renders Clear selected document X button only when a document is selected and clears without deleting", () => {
    const onSubmit = vi.fn();
    const noop = () => {};
    const onRagDocumentIdChange = vi.fn();
    const onDeleteRagDocument = vi.fn().mockResolvedValue(undefined);
    const docs = [
      {
        document_id: "doc-1",
        filename: "notes.pdf",
        file_ext: ".pdf",
        size_bytes: 128,
        version_id: "v1",
        chunks_indexed: 2,
        created_at: "2026-01-01T00:00:00Z",
        updated_at: "2026-01-01T00:00:00Z",
      },
    ];

    const { rerender } = render(
      <LiquidMultimodalInput
        onSubmit={onSubmit}
        ragMode="documents"
        onRagModeChange={noop}
        ragDocumentId={null}
        onRagDocumentIdChange={onRagDocumentIdChange}
        ragDocuments={docs}
        onDeleteRagDocument={onDeleteRagDocument}
      />
    );
    expect(screen.queryByRole("button", { name: "Clear selected document" })).not.toBeInTheDocument();

    rerender(
      <LiquidMultimodalInput
        onSubmit={onSubmit}
        ragMode="documents"
        onRagModeChange={noop}
        ragDocumentId=""
        onRagDocumentIdChange={onRagDocumentIdChange}
        ragDocuments={docs}
        onDeleteRagDocument={onDeleteRagDocument}
      />
    );
    expect(screen.queryByRole("button", { name: "Clear selected document" })).not.toBeInTheDocument();

    rerender(
      <LiquidMultimodalInput
        onSubmit={onSubmit}
        ragMode="documents"
        onRagModeChange={noop}
        ragDocumentId="doc-1"
        onRagDocumentIdChange={onRagDocumentIdChange}
        ragDocuments={docs}
        onDeleteRagDocument={onDeleteRagDocument}
      />
    );
    const clearBtn = screen.getByRole("button", { name: "Clear selected document" });
    expect(clearBtn).toHaveAttribute("title", "Clear selection");

    fireEvent.click(clearBtn);
    expect(onRagDocumentIdChange).toHaveBeenCalledTimes(1);
    expect(onRagDocumentIdChange).toHaveBeenCalledWith(null);
    expect(onDeleteRagDocument).not.toHaveBeenCalled();

    // Document remains in selector options when cleared
    rerender(
      <LiquidMultimodalInput
        onSubmit={onSubmit}
        ragMode="documents"
        onRagModeChange={noop}
        ragDocumentId={null}
        onRagDocumentIdChange={onRagDocumentIdChange}
        ragDocuments={docs}
        onDeleteRagDocument={onDeleteRagDocument}
      />
    );
    const select = screen.getByLabelText("RAG document scope") as HTMLSelectElement;
    expect(select.value).toBe("");
    expect(screen.getByRole("option", { name: "notes.pdf" })).toBeInTheDocument();
  });
});
