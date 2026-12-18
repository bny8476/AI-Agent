import { lazy, Suspense } from "react";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";

const LazyImageViewerModal = lazy(() =>
  import("../components/ImageGen/ImageViewerModal").then((m) => ({ default: m.ImageViewerModal }))
);
const LazyDocumentPreview = lazy(() =>
  import("../components/DocumentPreview/DocumentPreview").then((m) => ({ default: m.DocumentPreview }))
);

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("Lazy-loaded secondary modals integration", () => {
  beforeEach(() => {
    localStorage.clear();
    sessionStorage.clear();
    localStorage.setItem("mycodeai_auth_token", "tok-valid");
    Element.prototype.scrollIntoView = vi.fn();
  });

  afterEach(() => {
    vi.restoreAllMocks();
    localStorage.clear();
    sessionStorage.clear();
  });

  it("Test D: opens and closes lazy-loaded SearchModal through App.tsx", async () => {
    const user = userEvent.setup();
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/auth/me")) {
        return Promise.resolve(jsonResponse({ detail: "Unauthorized" }, 401));
      }
      if (url.includes("/api/auth/")) {
        return Promise.resolve(
          jsonResponse({ access_token: "tok-valid", user: { id: "u1", username: "george", name: "George Aziz" } }, 200)
        );
      }
      return Promise.resolve(jsonResponse([]));
    });

    render(<App />);
    await user.type(await screen.findByPlaceholderText("Username or email"), "george");
    await user.type(screen.getByPlaceholderText("Password"), "password123");
    await user.click(screen.getByRole("button", { name: /^sign in$/i }));
    await screen.findByPlaceholderText(/ask anything/i);

    await user.click(screen.getByRole("button", { name: /^search$/i }));
    const searchInput = await screen.findByPlaceholderText(/search/i);
    expect(searchInput).toBeInTheDocument();

    await user.keyboard("{Escape}");
    await waitFor(() => {
      expect(screen.queryByPlaceholderText(/search/i)).not.toBeInTheDocument();
    });
  });

  it("Test E: resolves lazy-loaded ImageViewerModal and handles close", async () => {
    const user = userEvent.setup();
    const onClose = vi.fn();

    render(
      <Suspense fallback={null}>
        <LazyImageViewerModal
          src="data:image/png;base64,iVBORw0KGgo="
          onClose={onClose}
          onApplyEdit={vi.fn()}
        />
      </Suspense>
    );

    const img = await screen.findByRole("img");
    expect(img).toHaveAttribute("src", "data:image/png;base64,iVBORw0KGgo=");

    const closeBtn = screen.getByRole("button", { name: /close/i });
    await user.click(closeBtn);
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("Test F: resolves lazy-loaded DocumentPreview and handles close", async () => {
    const user = userEvent.setup();
    const onClose = vi.fn();

    render(
      <Suspense fallback={null}>
        <LazyDocumentPreview
          doc={{
            id: "doc-1",
            filename: "architecture-spec.md",
            sizeLabel: "4 KB",
            kind: "document",
            title: "Architecture Spec",
            rawContent: "# System Overview",
          }}
          isExpanded={false}
          onToggleExpand={vi.fn()}
          onClose={onClose}
        />
      </Suspense>
    );

    expect(await screen.findByText("Architecture Spec")).toBeInTheDocument();

    const closeBtn = screen.getByRole("button", { name: /close/i });
    await user.click(closeBtn);
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});
