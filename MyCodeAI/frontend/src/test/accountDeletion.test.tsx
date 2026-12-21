import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { SettingsPage } from "../components/Settings/SettingsPage";
import { SUPPORTED_LANGUAGES } from "../i18n/languages";
import { TRANSLATIONS } from "../i18n/translations";

describe("SettingsPage Account Deletion", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    document.cookie = "csrf_token=test-csrf.sig; path=/";
  });

  const openPrivacyTab = (onAccountDeleted = vi.fn()) => {
    render(<SettingsPage userName="Alice" onAccountDeleted={onAccountDeleted} onClose={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: /privacy/i }));
    return onAccountDeleted;
  };

  it("requires confirmation and current password, and submits DELETE /api/auth/me", async () => {
    const onAccountDeleted = openPrivacyTab();
    fireEvent.click(screen.getByRole("button", { name: "Delete Account" }));

    const confirmBtn = screen.getByRole("button", { name: "Permanently Delete Account" }) as HTMLButtonElement;
    fireEvent.click(confirmBtn);
    expect(screen.getByRole("alert").textContent).toMatch(/required/i);

    const fetchSpy = vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify({ status: "account_deleted" }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      })
    );

    fireEvent.change(screen.getByLabelText("Current Password", { selector: "#settings-delete-password" }), {
      target: { value: "StrongPass1!" },
    });
    fireEvent.click(confirmBtn);

    await waitFor(() => {
      expect(onAccountDeleted).toHaveBeenCalledTimes(1);
    });
    expect(fetchSpy).toHaveBeenCalledWith(
      "/api/auth/me",
      expect.objectContaining({
        method: "DELETE",
        credentials: "include",
      })
    );
  });

  it("displays error on wrong password without calling onAccountDeleted", async () => {
    const onAccountDeleted = openPrivacyTab();
    fireEvent.click(screen.getByRole("button", { name: "Delete Account" }));
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify({ detail: "Current password is incorrect." }), {
        status: 401,
        headers: { "Content-Type": "application/json" },
      })
    );

    fireEvent.change(screen.getByLabelText("Current Password", { selector: "#settings-delete-password" }), {
      target: { value: "Wrong1!" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Permanently Delete Account" }));

    await waitFor(() => {
      expect(screen.getByRole("alert").textContent).toBe("Current password is incorrect.");
    });
    expect(onAccountDeleted).not.toHaveBeenCalled();
  });

  it("has all required deletion translation keys across all 8 languages", () => {
    const keys = [
      "settings.security.deleteAccount",
      "settings.security.deleteWarning",
      "settings.security.deleteConfirm",
      "settings.security.deletingAccount",
      "settings.security.deletePending",
      "settings.security.deleteFailed",
    ] as const;
    for (const lang of SUPPORTED_LANGUAGES) {
      for (const k of keys) {
        expect(TRANSLATIONS[lang][k]).toBeTruthy();
      }
    }
  });
});
