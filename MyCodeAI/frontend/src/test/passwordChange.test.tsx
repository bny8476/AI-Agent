import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { SettingsPage } from "../components/Settings/SettingsPage";
import { SUPPORTED_LANGUAGES } from "../i18n/languages";
import { TRANSLATIONS } from "../i18n/translations";

describe("SettingsPage Change Password", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    document.cookie = "csrf_token=test-csrf.sig; path=/";
  });

  const openPrivacyTab = () => {
    render(<SettingsPage userName="Alice" onClose={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: /privacy/i }));
  };

  it("renders Change Password fields and validates required, length, mismatch, and reuse", () => {
    openPrivacyTab();
    const currentInput = screen.getByLabelText("Current Password") as HTMLInputElement;
    const newInput = screen.getByLabelText("New Password") as HTMLInputElement;
    const confirmInput = screen.getByLabelText("Confirm New Password") as HTMLInputElement;
    const submitBtn = screen.getByRole("button", { name: "Change Password" });

    // Required
    fireEvent.click(submitBtn);
    expect(screen.getByRole("alert").textContent).toMatch(/required/i);

    // Min length
    fireEvent.change(currentInput, { target: { value: "OldPass1!" } });
    fireEvent.change(newInput, { target: { value: "short" } });
    fireEvent.change(confirmInput, { target: { value: "short" } });
    fireEvent.click(submitBtn);
    expect(screen.getByRole("alert").textContent).toMatch(/at least 8/i);

    // Max length
    const longPw = "a".repeat(129);
    fireEvent.change(newInput, { target: { value: longPw } });
    fireEvent.change(confirmInput, { target: { value: longPw } });
    fireEvent.click(submitBtn);
    expect(screen.getByRole("alert").textContent).toMatch(/at most 128/i);

    // Mismatch
    fireEvent.change(newInput, { target: { value: "NewPass123!" } });
    fireEvent.change(confirmInput, { target: { value: "Different123!" } });
    fireEvent.click(submitBtn);
    expect(screen.getByRole("alert").textContent).toMatch(/do not match/i);

    // Reuse
    fireEvent.change(newInput, { target: { value: "OldPass1!" } });
    fireEvent.change(confirmInput, { target: { value: "OldPass1!" } });
    fireEvent.click(submitBtn);
    expect(screen.getByRole("alert").textContent).toMatch(/differ/i);
  });

  it("submits with credentials: include and X-CSRF-Token, prevents double submit, and clears fields on success", async () => {
    let resolveFetch!: (val: Response) => void;
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation(
      () =>
        new Promise((resolve) => {
          resolveFetch = resolve;
        })
    );

    openPrivacyTab();
    fireEvent.change(screen.getByLabelText("Current Password"), { target: { value: "OldPass1!" } });
    fireEvent.change(screen.getByLabelText("New Password"), { target: { value: "NewPass123!" } });
    fireEvent.change(screen.getByLabelText("Confirm New Password"), { target: { value: "NewPass123!" } });

    const submitBtn = screen.getByRole("button", { name: "Change Password" }) as HTMLButtonElement;
    fireEvent.click(submitBtn);
    expect(submitBtn.disabled).toBe(true);
    fireEvent.click(submitBtn);
    expect(fetchSpy).toHaveBeenCalledTimes(1);

    const [url, init] = fetchSpy.mock.calls[0];
    expect(url).toBe("/api/auth/change-password");
    expect(init?.credentials).toBe("include");
    expect(init?.headers).toEqual({
      "Content-Type": "application/json",
      "X-CSRF-Token": "test-csrf.sig",
    });
    expect(JSON.parse(init?.body as string)).toEqual({
      current_password: "OldPass1!",
      new_password: "NewPass123!",
    });

    resolveFetch(
      new Response(JSON.stringify({ status: "password_changed" }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      })
    );

    await waitFor(() => {
      expect(screen.getByRole("status").textContent).toMatch(/updated successfully/i);
    });
    expect((screen.getByLabelText("Current Password") as HTMLInputElement).value).toBe("");
    expect((screen.getByLabelText("New Password") as HTMLInputElement).value).toBe("");
    expect((screen.getByLabelText("Confirm New Password") as HTMLInputElement).value).toBe("");
  });

  it("displays incorrect current password error without signing out", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify({ detail: "Current password is incorrect." }), {
        status: 401,
        headers: { "Content-Type": "application/json" },
      })
    );

    openPrivacyTab();
    fireEvent.change(screen.getByLabelText("Current Password"), { target: { value: "WrongPass1!" } });
    fireEvent.change(screen.getByLabelText("New Password"), { target: { value: "NewPass123!" } });
    fireEvent.change(screen.getByLabelText("Confirm New Password"), { target: { value: "NewPass123!" } });
    fireEvent.click(screen.getByRole("button", { name: "Change Password" }));

    await waitFor(() => {
      expect(screen.getByRole("alert").textContent).toBe("Current password is incorrect.");
    });
  });

  it("has all required security translation keys across all 8 languages", () => {
    const keys = [
      "settings.security.changePassword",
      "settings.security.currentPassword",
      "settings.security.newPassword",
      "settings.security.confirmNewPassword",
      "settings.security.passwordRequired",
      "settings.security.passwordMismatch",
      "settings.security.passwordMinLength",
      "settings.security.passwordMaxLength",
      "settings.security.passwordReuse",
      "settings.security.passwordChanged",
      "settings.security.passwordChangeFailed",
      "settings.security.updatingPassword",
    ] as const;

    for (const lang of SUPPORTED_LANGUAGES) {
      for (const k of keys) {
        expect(TRANSLATIONS[lang][k]).toBeTruthy();
      }
    }
  });
});
