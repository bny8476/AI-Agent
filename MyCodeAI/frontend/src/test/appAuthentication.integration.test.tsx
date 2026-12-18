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

describe("App.tsx authentication flow and lazy-loading integration", () => {
  beforeEach(() => {
    localStorage.clear();
    sessionStorage.clear();
    Element.prototype.scrollIntoView = vi.fn();
  });

  afterEach(() => {
    vi.restoreAllMocks();
    localStorage.clear();
    sessionStorage.clear();
  });

  it("Test A & H: shows checking state, then resolves unauthenticated to lazy-loaded SignInPage", async () => {
    localStorage.setItem("mycodeai_auth_token", "stale-tok");
    let resolveAuthCheck: ((res: Response) => void) | undefined;
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/auth/me")) {
        return new Promise<Response>((resolve) => {
          resolveAuthCheck = resolve;
        });
      }
      return Promise.resolve(jsonResponse({}));
    });

    render(<App />);

    // Initial checking state (before auth check resolves)
    expect(screen.queryByPlaceholderText("Username or email")).not.toBeInTheDocument();

    if (resolveAuthCheck) {
      resolveAuthCheck(jsonResponse({ detail: "Unauthorized" }, 401));
    }

    expect(await screen.findByPlaceholderText("Username or email")).toBeInTheDocument();
  });

  it("Test B, C, D, E, F & H: walks SignIn -> SignUp -> VerifyEmail -> OtpVerify -> BusinessSetup -> ChatGPT Mode", async () => {
    const user = userEvent.setup();
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/auth/me")) {
        return Promise.resolve(jsonResponse({ detail: "Unauthorized" }, 401));
      }
      if (url.includes("/api/auth/")) {
        return Promise.resolve(
          jsonResponse(
            {
              access_token: "tok-new",
              username: "alice@example.com",
              user: { id: "u1", username: "alice@example.com", name: "alice@example.com" },
            },
            200
          )
        );
      }
      if (url.includes("/api/conversations")) {
        return Promise.resolve(jsonResponse([]));
      }
      if (url.includes("/api/projects")) {
        return Promise.resolve(jsonResponse([]));
      }
      return Promise.resolve(jsonResponse({}));
    });

    render(<App />);

    // 1. SignInPage
    expect(await screen.findByPlaceholderText("Username or email")).toBeInTheDocument();

    // 2. Switch to SignUpPage (lazy-loaded)
    await user.click(screen.getByRole("button", { name: /sign up/i }));
    const emailInput = await screen.findByPlaceholderText("Enter your username or email");
    const passInput = screen.getByPlaceholderText("Password (min 6 chars, number & symbol)");
    await user.type(emailInput, "alice@example.com");
    await user.type(passInput, "pass123!");
    await user.click(screen.getByRole("button", { name: /continue/i }));

    // 3. VerifyEmailPage (lazy-loaded)
    const verifyPass = await screen.findByPlaceholderText("Enter your Password");
    await user.type(verifyPass, "password123");
    await user.click(screen.getByRole("button", { name: /continue/i }));

    // 4. OtpVerifyPage (lazy-loaded)
    const otpInputs = await screen.findAllByRole("textbox");
    for (let i = 0; i < Math.min(otpInputs.length, 6); i++) {
      await user.type(otpInputs[i], String(i + 1));
    }
    await user.click(screen.getByRole("button", { name: /continue/i }));

    // 5. BusinessSetupPage (lazy-loaded)
    const setupSubmit = await screen.findByRole("button", { name: /continue|finish|get started/i });
    await user.click(setupSubmit);

    // 6. Authenticated ChatGPT Mode
    await waitFor(() => {
      expect(screen.getByPlaceholderText(/ask anything/i)).toBeInTheDocument();
    });
  });

  it("Test G: displays authentication error on SignIn failure and stays on SignInPage", async () => {
    const user = userEvent.setup();
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/auth/me")) {
        return Promise.resolve(jsonResponse({ detail: "Unauthorized" }, 401));
      }
      if (url.includes("/api/auth/login") || url.includes("/api/auth/signin")) {
        return Promise.resolve(jsonResponse({ detail: "Invalid credentials" }, 401));
      }
      return Promise.resolve(jsonResponse({}));
    });

    render(<App />);

    const userInput = await screen.findByPlaceholderText("Username or email");
    const passInput = screen.getByPlaceholderText("Password");
    await user.type(userInput, "alice@example.com");
    await user.type(passInput, "wrongpass");
    await user.click(screen.getByRole("button", { name: /^sign in$/i }));

    expect(await screen.findByText(/invalid credentials/i)).toBeInTheDocument();
    expect(screen.getByPlaceholderText("Username or email")).toBeInTheDocument();
  });
});
