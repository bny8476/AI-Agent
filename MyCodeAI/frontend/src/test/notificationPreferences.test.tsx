import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { SettingsPage } from "../components/Settings/SettingsPage";

const NOTIFICATION_KEYS = [
  "myai-notify-email-complete",
  "myai-notify-weekly-digest",
  "myai-notify-product-updates",
  "myai-notify-agent-updates",
  "myai-notify-connector-activity",
  "myai-notify-quiet-hours",
] as const;

describe("Notification Preferences persistence", () => {
  beforeEach(() => {
    localStorage.clear();
  });

  it("uses specified defaults when storage is empty or invalid", () => {
    for (const key of NOTIFICATION_KEYS) {
      localStorage.setItem(key, "invalid-value");
    }

    render(<SettingsPage userName="Alice" onClose={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: /notifications/i }));

    const switches = screen.getAllByRole("switch");
    expect(switches[0].getAttribute("aria-checked")).toBe("true");  // emailComplete
    expect(switches[1].getAttribute("aria-checked")).toBe("true");  // weeklyDigest
    expect(switches[2].getAttribute("aria-checked")).toBe("true");  // productUpdates
    expect(switches[3].getAttribute("aria-checked")).toBe("true");  // agentUpdates
    expect(switches[4].getAttribute("aria-checked")).toBe("false"); // connectorActivity
    expect(screen.getByRole("button", { name: "Enable" })).toBeTruthy(); // quietHoursEnabled
  });

  it("persists all six notification preferences immediately and restores after remount", async () => {
    const user = userEvent.setup();
    const { unmount } = render(<SettingsPage userName="Alice" onClose={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: /notifications/i }));

    const switches = screen.getAllByRole("switch");
    await user.click(switches[0]); // false
    await user.click(switches[1]); // false
    await user.click(switches[2]); // false
    await user.click(switches[3]); // false
    await user.click(switches[4]); // true
    await user.click(screen.getByRole("button", { name: "Enable" })); // true

    expect(localStorage.getItem("myai-notify-email-complete")).toBe("false");
    expect(localStorage.getItem("myai-notify-weekly-digest")).toBe("false");
    expect(localStorage.getItem("myai-notify-product-updates")).toBe("false");
    expect(localStorage.getItem("myai-notify-agent-updates")).toBe("false");
    expect(localStorage.getItem("myai-notify-connector-activity")).toBe("true");
    expect(localStorage.getItem("myai-notify-quiet-hours")).toBe("true");

    unmount();

    render(<SettingsPage userName="Alice" onClose={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: /notifications/i }));

    const reloadedSwitches = screen.getAllByRole("switch");
    expect(reloadedSwitches[0].getAttribute("aria-checked")).toBe("false");
    expect(reloadedSwitches[1].getAttribute("aria-checked")).toBe("false");
    expect(reloadedSwitches[2].getAttribute("aria-checked")).toBe("false");
    expect(reloadedSwitches[3].getAttribute("aria-checked")).toBe("false");
    expect(reloadedSwitches[4].getAttribute("aria-checked")).toBe("true");
    expect(screen.getByRole("button", { name: "Enabled" })).toBeTruthy();
  });
});
