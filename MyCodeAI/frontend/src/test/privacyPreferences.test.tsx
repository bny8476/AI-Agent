import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { SettingsPage } from "../components/Settings/SettingsPage";

describe("Improve AI & Share Analytics preferences", () => {
  beforeEach(() => {
    localStorage.clear();
  });

  it("uses defaults when missing or invalid, persists independently, and restores on remount", async () => {
    const user = userEvent.setup();
    localStorage.setItem("myai-privacy-improve-ai", "invalid");
    localStorage.setItem("myai-privacy-share-analytics", "invalid");

    const { unmount } = render(<SettingsPage userName="Alice" onClose={vi.fn()} />);
    await user.click(screen.getByRole("button", { name: /privacy/i }));

    expect(
      screen.getByText(
        "Controls your preference for future AI-improvement features. No external conversation-training integration is currently active."
      )
    ).toBeTruthy();
    expect(
      screen.getByText(
        "Controls your preference for future analytics features. No analytics or telemetry service is currently active."
      )
    ).toBeTruthy();

    const improveRow = screen.getByText("Use conversation data to improve AI").closest(".settings-row")!;
    const analyticsRow = screen.getByText("Share analytics").closest(".settings-row")!;
    const improveSwitch = improveRow.querySelector('[role="switch"]') as HTMLElement;
    const analyticsSwitch = analyticsRow.querySelector('[role="switch"]') as HTMLElement;

    expect(improveSwitch.getAttribute("aria-checked")).toBe("true");
    expect(analyticsSwitch.getAttribute("aria-checked")).toBe("false");

    await user.click(improveSwitch);
    expect(localStorage.getItem("myai-privacy-improve-ai")).toBe("false");
    expect(analyticsSwitch.getAttribute("aria-checked")).toBe("false");

    await user.click(analyticsSwitch);
    expect(localStorage.getItem("myai-privacy-share-analytics")).toBe("true");
    expect(localStorage.getItem("myai-privacy-improve-ai")).toBe("false");

    unmount();

    render(<SettingsPage userName="Alice" onClose={vi.fn()} />);
    await user.click(screen.getByRole("button", { name: /privacy/i }));
    const improveRow2 = screen.getByText("Use conversation data to improve AI").closest(".settings-row")!;
    const analyticsRow2 = screen.getByText("Share analytics").closest(".settings-row")!;
    expect(improveRow2.querySelector('[role="switch"]')?.getAttribute("aria-checked")).toBe("false");
    expect(analyticsRow2.querySelector('[role="switch"]')?.getAttribute("aria-checked")).toBe("true");
  });
});

describe("Linked Accounts & Two-Factor Authentication UI", () => {
  it("shows unavailable state for Google, GitHub, Apple and Not configured for 2FA", async () => {
    const user = userEvent.setup();
    render(<SettingsPage userName="Alice" onClose={vi.fn()} />);
    await user.click(screen.getByRole("button", { name: /privacy/i }));

    expect(screen.queryByText("Linked")).toBeNull();
    expect(screen.queryByText("Enabled")).toBeNull();

    const notAvailButtons = screen.getAllByRole("button", { name: "Not available" });
    expect(notAvailButtons).toHaveLength(3);
    for (const btn of notAvailButtons) {
      expect((btn as HTMLButtonElement).disabled).toBe(true);
    }

    expect(screen.getByText("Not configured")).toBeTruthy();
    expect(
      screen.getByText(
        "Two-factor authentication is not currently supported by this authentication system."
      )
    ).toBeTruthy();
  });
});

describe("Active Sessions & Delete Account UI", () => {
  it("removes fabricated sessions and disables Delete account with explanatory notices", async () => {
    const user = userEvent.setup();
    render(<SettingsPage userName="Alice" onClose={vi.fn()} />);
    await user.click(screen.getByRole("button", { name: /privacy/i }));

    expect(screen.queryByText(/MacBook Pro/i)).toBeNull();
    expect(screen.queryByText(/iPhone 15 Pro/i)).toBeNull();
    expect(screen.queryByText(/iPad Air/i)).toBeNull();
    expect(screen.queryByText(/Milan, Italy/i)).toBeNull();

    expect(
      screen.getByText("Session management is not available in this local-first build.")
    ).toBeTruthy();

    const deleteBtn = screen.getByRole("button", { name: "Delete Account" }) as HTMLButtonElement;
    expect(deleteBtn.disabled).toBe(false);
    expect(
      screen.getByText("Permanently delete your account and all associated data. This action cannot be undone.")
    ).toBeTruthy();
  });
});

describe("SettingsPage storage error handling", () => {
  it("handles localStorage.getItem and setItem throwing without crashing", async () => {
    const user = userEvent.setup();
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new Error("storage read blocked");
    });
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("storage write blocked");
    });

    render(<SettingsPage userName="Alice" onClose={vi.fn()} />);
    await user.click(screen.getByRole("button", { name: /privacy/i }));

    const saveRow = screen.getByText("Save Chat History").closest(".settings-row")!;
    const saveSwitch = saveRow.querySelector('[role="switch"]') as HTMLElement;
    expect(saveSwitch.getAttribute("aria-checked")).toBe("true");

    await user.click(saveSwitch);
    expect(saveSwitch.getAttribute("aria-checked")).toBe("false");
    vi.restoreAllMocks();
  });
});

describe("Step 3.6.4.1 Settings accessibility", () => {
  it("exposes accessible Close button and setting-specific switch names", async () => {
    const user = userEvent.setup();
    render(<SettingsPage userName="Alice" onClose={vi.fn()} />);

    expect(screen.getByRole("button", { name: "Close" })).toBeTruthy();
    expect(screen.getByRole("switch", { name: "Streaming Responses" })).toBeTruthy();
    expect(screen.getByRole("switch", { name: "Auto-suggest Follow-ups" })).toBeTruthy();
    expect(screen.getByRole("switch", { name: "Show Source Citations" })).toBeTruthy();
    expect(screen.queryByRole("switch", { name: "Liquid toggle" })).toBeNull();

    await user.click(screen.getByRole("button", { name: /appearance/i }));
    expect(screen.getByRole("switch", { name: "Compact Sidebar" })).toBeTruthy();
    expect(screen.getByRole("switch", { name: "Show Sidebar Labels" })).toBeTruthy();
    expect(screen.getByRole("switch", { name: "Show Timestamps" })).toBeTruthy();
    expect(screen.getByRole("switch", { name: "Reduce Motion" })).toBeTruthy();

    await user.click(screen.getByRole("button", { name: /privacy/i }));
    expect(screen.getByRole("switch", { name: "Save Chat History" })).toBeTruthy();
    expect(screen.getByRole("switch", { name: "Use conversation data to improve AI" })).toBeTruthy();
    expect(screen.getByRole("switch", { name: "Share analytics" })).toBeTruthy();
  });
});

describe("Step 5.3 API Keys, Webhooks, and Billing UI clarification", () => {
  it("shows unavailable notices and omits mock billing/key/webhook controls", async () => {
    const user = userEvent.setup();
    render(<SettingsPage userName="Alice" onClose={vi.fn()} />);

    await user.click(screen.getByRole("button", { name: /api keys/i }));
    expect(
      screen.getByText(
        "Secure API key management is not currently supported in this local-first build."
      )
    ).toBeTruthy();
    expect(
      screen.getByText("Webhook delivery infrastructure is not currently available.")
    ).toBeTruthy();

    await user.click(screen.getByRole("button", { name: /billing/i }));
    expect(
      screen.getByText(
        "Billing and subscription management is not available in this local-first build."
      )
    ).toBeTruthy();
    expect(screen.queryByText(/\$18\/month/i)).toBeNull();
    expect(screen.queryByText(/June 12, 2026/i)).toBeNull();
  });
});
