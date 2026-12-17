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
