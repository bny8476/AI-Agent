import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { DocumentPreview } from "../components/DocumentPreview/DocumentPreview";

describe("DocumentPreview XSS remediation", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("renders HTML/script-like filename, title, and rawContent via safe DOM APIs without document.write", async () => {
    const user = userEvent.setup();
    const popupDoc = document.implementation.createHTMLDocument("");
    const writeSpy = vi.spyOn(popupDoc, "write");
    const closeSpy = vi.spyOn(popupDoc, "close").mockImplementation(() => {});
    vi.spyOn(window, "open").mockReturnValue({ document: popupDoc } as unknown as Window);

    const maliciousFilename = '</title><script>window.__xss=1</script>';
    const maliciousTitle = '<img src=x onerror="window.__xss=2">';
    const maliciousContent = '<script>alert("xss")</script>';

    render(
      <DocumentPreview
        doc={{
          id: "d1",
          filename: maliciousFilename,
          sizeLabel: "1 KB",
          kind: "document",
          title: maliciousTitle,
          rawContent: maliciousContent,
        }}
        onClose={vi.fn()}
      />,
    );

    const openBtn = screen.getByRole("button", { name: /open in new tab/i });
    await user.click(openBtn);

    expect(writeSpy).not.toHaveBeenCalled();
    expect(closeSpy).toHaveBeenCalledTimes(1);
    expect(popupDoc.title).toBe(maliciousFilename);
    expect(popupDoc.querySelector("h1")?.textContent).toBe(maliciousTitle);
    expect(popupDoc.querySelector("pre")?.textContent).toBe(maliciousContent);
    expect(popupDoc.querySelector("script")).toBeNull();
    expect(popupDoc.querySelector("img")).toBeNull();
  });
});
