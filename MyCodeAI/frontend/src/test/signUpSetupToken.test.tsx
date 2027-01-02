import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { SignUpPage } from "../components/SignUp/SignUpPage";

describe("SignUpPage Setup token field", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("(a) renders Setup token when setupTokenRequired=true, sends X-Setup-Token, and clears it after submit", async () => {
    const user = userEvent.setup();
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          access_token: "",
          token_type: "bearer",
          user: { user_id: "u1", username: "admin@example.com", role: "admin" },
        }),
        { status: 201, headers: { "Content-Type": "application/json" } },
      ),
    );
    const onSignUp = vi.fn();

    render(<SignUpPage onSignUp={onSignUp} onSwitchToSignIn={vi.fn()} setupTokenRequired />);

    const tokenInput = screen.getByLabelText("Setup token") as HTMLInputElement;
    expect(tokenInput).toHaveAttribute("type", "password");
    expect(tokenInput).toHaveAttribute("autocomplete", "off");

    await user.type(screen.getByRole("textbox"), "admin@example.com");
    await user.type(screen.getByPlaceholderText(/Password/i), "StrongPass1!");
    await user.type(tokenInput, "my-setup-secret");
    await user.click(screen.getByRole("button", { name: "Continue" }));

    await waitFor(() => expect(onSignUp).toHaveBeenCalledTimes(1));
    const headers = (fetchSpy.mock.calls[0]?.[1]?.headers ?? {}) as Record<string, string>;
    expect(headers["X-Setup-Token"]).toBe("my-setup-secret");
    expect(tokenInput.value).toBe("");
  });

  it("(b) hides Setup token when setupTokenRequired=false and omits X-Setup-Token", async () => {
    const user = userEvent.setup();
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          access_token: "",
          token_type: "bearer",
          user: { user_id: "u1", username: "admin@example.com", role: "admin" },
        }),
        { status: 201, headers: { "Content-Type": "application/json" } },
      ),
    );
    const onSignUp = vi.fn();

    render(<SignUpPage onSignUp={onSignUp} onSwitchToSignIn={vi.fn()} setupTokenRequired={false} />);

    expect(screen.queryByLabelText("Setup token")).toBeNull();
    await user.type(screen.getByRole("textbox"), "admin@example.com");
    await user.type(screen.getByPlaceholderText(/Password/i), "StrongPass1!");
    await user.click(screen.getByRole("button", { name: "Continue" }));

    await waitFor(() => expect(onSignUp).toHaveBeenCalledTimes(1));
    const headers = (fetchSpy.mock.calls[0]?.[1]?.headers ?? {}) as Record<string, string>;
    expect(headers["X-Setup-Token"]).toBeUndefined();
  });

  it("(c) shows Invalid or missing setup token on 403", async () => {
    const user = userEvent.setup();
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(JSON.stringify({}), { status: 403, headers: { "Content-Type": "application/json" } }),
    );

    render(<SignUpPage onSignUp={vi.fn()} onSwitchToSignIn={vi.fn()} setupTokenRequired />);

    await user.type(screen.getByRole("textbox"), "admin@example.com");
    await user.type(screen.getByPlaceholderText(/Password/i), "StrongPass1!");
    await user.type(screen.getByLabelText("Setup token"), "wrong-token");
    await user.click(screen.getByRole("button", { name: "Continue" }));

    expect(await screen.findByText(/Invalid or missing setup token/i)).toBeInTheDocument();
  });
});

  it("app shell renders Setup token on SignUpPage when /api/auth/status returns setup_token_required=true", async () => {
    const user = userEvent.setup();
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
      if (url.includes("/api/auth/status")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              needs_setup: true,
              setup_token_required: true,
              authenticated: false,
              user: null,
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      return Promise.resolve(new Response(JSON.stringify({}), { status: 200 }));
    });

    const { default: App } = await import("../App");
    render(<App />);

    const signUpBtn = await screen.findByRole("button", { name: /Sign up|Create account/i });
    await user.click(signUpBtn);
    expect(await screen.findByLabelText("Setup token")).toBeInTheDocument();
    }, 30000);
