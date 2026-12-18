import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { CodexWorkspace } from "../components/CodexIDE/CodexWorkspace";

const WS_TOKEN_KEY = "mycodeai_codex_ws_token";
const WS_NAME_KEY = "mycodeai_codex_ws_name";

describe("CodexWorkspace mounted workspace-expiration integration", () => {
  beforeEach(() => {
    sessionStorage.clear();
    localStorage.clear();
    Element.prototype.scrollIntoView = vi.fn();
  });

  afterEach(() => {
    vi.restoreAllMocks();
    sessionStorage.clear();
    localStorage.clear();
  });

  it("Test A: restores existing workspace when status check succeeds", async () => {
    sessionStorage.setItem(WS_TOKEN_KEY, "tok-valid");
    sessionStorage.setItem(WS_NAME_KEY, "MyCodeAI-Test");
    const fetchSpy = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ valid: true, name: "MyCodeAI-Test" }), { status: 200 })
      );

    render(<CodexWorkspace projectId={null} projectName={null} onSwitchToChat={vi.fn()} />);

    await waitFor(() => {
      expect(fetchSpy).toHaveBeenCalledWith(
        expect.stringContaining("/terminal/workspace-status/tok-valid"),
        expect.anything()
      );
    });
    expect(screen.getAllByText("MyCodeAI-Test").length).toBeGreaterThan(0);
    expect(sessionStorage.getItem(WS_TOKEN_KEY)).toBe("tok-valid");
    expect(sessionStorage.getItem(WS_NAME_KEY)).toBe("MyCodeAI-Test");
  });

  it("Test B: clears sessionStorage and shows expiration message on genuine 404", async () => {
    sessionStorage.setItem(WS_TOKEN_KEY, "tok-expired");
    sessionStorage.setItem(WS_NAME_KEY, "Expired-Project");
    sessionStorage.setItem("unrelated_key", "keep-me");
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(new Response(null, { status: 404 }));

    render(<CodexWorkspace projectId={null} projectName={null} onSwitchToChat={vi.fn()} />);

    expect(
      await screen.findByText("This workspace session has expired. Please reopen the folder to continue.")
    ).toBeInTheDocument();
    expect(sessionStorage.getItem(WS_TOKEN_KEY)).toBeNull();
    expect(sessionStorage.getItem(WS_NAME_KEY)).toBeNull();
    expect(sessionStorage.getItem("unrelated_key")).toBe("keep-me");
  });

  it("Test C: preserves sessionStorage and reports error on HTTP 500", async () => {
    sessionStorage.setItem(WS_TOKEN_KEY, "tok-500");
    sessionStorage.setItem(WS_NAME_KEY, "ServerError-Project");
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(JSON.stringify({ detail: "Internal server error" }), { status: 500 })
    );

    render(<CodexWorkspace projectId={null} projectName={null} onSwitchToChat={vi.fn()} />);

    expect(await screen.findByText("Internal server error")).toBeInTheDocument();
    expect(
      screen.queryByText("This workspace session has expired. Please reopen the folder to continue.")
    ).not.toBeInTheDocument();
    expect(sessionStorage.getItem(WS_TOKEN_KEY)).toBe("tok-500");
    expect(sessionStorage.getItem(WS_NAME_KEY)).toBe("ServerError-Project");
  });

  it("Test D: allows reopening a folder after expiration", async () => {
    const user = userEvent.setup();
    sessionStorage.setItem(WS_TOKEN_KEY, "tok-expired");
    sessionStorage.setItem(WS_NAME_KEY, "Old-Project");
    vi.spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(new Response(null, { status: 404 }))
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            cancelled: false,
            workspace_token: "tok-new",
            name: "New-Project",
          }),
          { status: 200 }
        )
      );

    render(<CodexWorkspace projectId={null} projectName={null} onSwitchToChat={vi.fn()} />);

    expect(
      await screen.findByText("This workspace session has expired. Please reopen the folder to continue.")
    ).toBeInTheDocument();

    await user.click(screen.getByTitle("Open Folder"));

    await waitFor(() => {
      expect(sessionStorage.getItem(WS_TOKEN_KEY)).toBe("tok-new");
      expect(sessionStorage.getItem(WS_NAME_KEY)).toBe("New-Project");
    });
    expect(
      screen.queryByText("This workspace session has expired. Please reopen the folder to continue.")
    ).not.toBeInTheDocument();
    expect(screen.getAllByText("New-Project").length).toBeGreaterThan(0);
  });

  it("Test E: stale 404 for token A does not clear newly opened token B", async () => {
    const user = userEvent.setup();
    sessionStorage.setItem(WS_TOKEN_KEY, "tok-A");
    sessionStorage.setItem(WS_NAME_KEY, "Project-A");

    let resolveStatusA!: (res: Response) => void;
    vi.spyOn(globalThis, "fetch")
      .mockImplementationOnce(
        () =>
          new Promise<Response>((resolve) => {
            resolveStatusA = resolve;
          })
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            cancelled: false,
            workspace_token: "tok-B",
            name: "Project-B",
          }),
          { status: 200 }
        )
      );

    render(<CodexWorkspace projectId={null} projectName={null} onSwitchToChat={vi.fn()} />);

    await user.click(screen.getByTitle("Open Folder"));
    await waitFor(() => {
      expect(sessionStorage.getItem(WS_TOKEN_KEY)).toBe("tok-B");
    });

    resolveStatusA(new Response(null, { status: 404 }));

    await waitFor(() => {
      expect(sessionStorage.getItem(WS_TOKEN_KEY)).toBe("tok-B");
      expect(sessionStorage.getItem(WS_NAME_KEY)).toBe("Project-B");
    });
    expect(
      screen.queryByText("This workspace session has expired. Please reopen the folder to continue.")
    ).not.toBeInTheDocument();
  });

  it("Test F: unmount during pending status check prevents obsolete state/storage updates", async () => {
    sessionStorage.setItem(WS_TOKEN_KEY, "tok-unmount");
    sessionStorage.setItem(WS_NAME_KEY, "Unmount-Project");

    let resolveStatus!: (res: Response) => void;
    vi.spyOn(globalThis, "fetch").mockImplementationOnce(
      () =>
        new Promise<Response>((resolve) => {
          resolveStatus = resolve;
        })
    );

    const { unmount } = render(
      <CodexWorkspace projectId={null} projectName={null} onSwitchToChat={vi.fn()} />
    );

    unmount();
    resolveStatus(new Response(null, { status: 404 }));

    await waitFor(() => {
      expect(sessionStorage.getItem(WS_NAME_KEY)).toBe("Unmount-Project");
    });
  });
});
