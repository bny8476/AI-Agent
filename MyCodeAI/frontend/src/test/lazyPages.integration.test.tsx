import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function mockAuthenticatedFetch() {
  return vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
    const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
    if (url.includes("/api/auth/me")) {
      return Promise.resolve(jsonResponse({ detail: "Unauthorized" }, 401));
    }
    if (url.includes("/api/auth/")) {
      return Promise.resolve(
        jsonResponse({ access_token: "tok-valid", user: { id: "u1", username: "george", name: "George Aziz" } }, 200)
      );
    }
    if (url.includes("/api/conversations")) {
      return Promise.resolve(jsonResponse([]));
    }
    if (url.includes("/api/projects")) {
      return Promise.resolve(
        jsonResponse([{ id: "p1", name: "MyCodeAI-Project", workspace_path: "C:/proj" }])
      );
    }
    return Promise.resolve(jsonResponse({}));
  });
}

async function signInToApp(user: ReturnType<typeof userEvent.setup>) {
  const userInput = await screen.findByPlaceholderText("Username or email");
  const passInput = screen.getByPlaceholderText("Password");
  await user.type(userInput, "george");
  await user.type(passInput, "password123");
  await user.click(screen.getByRole("button", { name: /^sign in$/i }));
  await screen.findByPlaceholderText(/ask anything/i);
}

describe("Lazy-loaded secondary pages integration (App.tsx)", () => {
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

  it("Test A: navigates to lazy-loaded SettingsPage and returns", async () => {
    const user = userEvent.setup();
    mockAuthenticatedFetch();
    render(<App />);
    await signInToApp(user);

    await user.click(screen.getByRole("button", { name: /^settings$/i }));

    expect(await screen.findByText(/general/i)).toBeInTheDocument();

    const closeBtn = screen.getByRole("button", { name: "Close" });
    await user.click(closeBtn);
    await waitFor(() => {
      expect(screen.getByPlaceholderText(/ask anything/i)).toBeInTheDocument();
    });
  });

  it("Test B: navigates to lazy-loaded ToolsPage and navigates away", async () => {
    const user = userEvent.setup();
    mockAuthenticatedFetch();
    render(<App />);
    await signInToApp(user);

    await user.click(screen.getByRole("button", { name: /tools/i }));
    expect(await screen.findByText(/tools/i)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /new chat/i }));
    await waitFor(() => {
      expect(screen.getByPlaceholderText(/ask anything/i)).toBeInTheDocument();
    });
  });

  it("Test C: selects a project to load ProjectDetailsPage and navigates back", async () => {
    const user = userEvent.setup();
    mockAuthenticatedFetch();
    render(<App />);
    await signInToApp(user);

    const projectBtn = await screen.findByRole("button", { name: "AI Chatbot UI Kit" });
    await user.click(projectBtn);

    expect(await screen.findByText("AI Chatbot UI Kit")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /new chat/i }));
    await waitFor(() => {
      expect(screen.getByPlaceholderText(/ask anything/i)).toBeInTheDocument();
    });
  });
});
