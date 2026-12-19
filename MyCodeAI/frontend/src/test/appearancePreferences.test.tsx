import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { SettingsPage } from "../components/Settings/SettingsPage";

describe("Appearance Preferences (Show Timestamps & Reduce Motion)", () => {
  beforeEach(() => {
    localStorage.clear();
    document.documentElement.removeAttribute("data-reduce-motion");
  });

  it("uses defaults when no preferences are stored and handles invalid stored values", () => {
    localStorage.setItem("myai-show-timestamps", "invalid");
    localStorage.setItem("myai-reduce-motion", "invalid");

    render(<SettingsPage userName="Alice" onClose={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: /appearance/i }));

    const switches = screen.getAllByRole("switch");
    // In Appearance tab: Compact Sidebar (0), Show Sidebar Labels (1), Show Timestamps (2), Reduce Motion (3)
    expect(switches[2].getAttribute("aria-checked")).toBe("true");
    expect(switches[3].getAttribute("aria-checked")).toBe("false");
  });

  it("persists Show Timestamps and Reduce Motion to localStorage and updates data-reduce-motion", async () => {
    const user = userEvent.setup();
    const onShowTimestampsChange = vi.fn();
    const onReduceMotionChange = vi.fn();

    const { unmount } = render(
      <SettingsPage
        userName="Alice"
        onShowTimestampsChange={onShowTimestampsChange}
        onReduceMotionChange={onReduceMotionChange}
        onClose={vi.fn()}
      />
    );
    fireEvent.click(screen.getByRole("button", { name: /appearance/i }));

    const switches = screen.getAllByRole("switch");
    await user.click(switches[2]); // Show Timestamps -> false
    await user.click(switches[3]); // Reduce Motion -> true

    expect(localStorage.getItem("myai-show-timestamps")).toBe("false");
    expect(localStorage.getItem("myai-reduce-motion")).toBe("true");
    expect(document.documentElement.getAttribute("data-reduce-motion")).toBe("true");
    expect(onShowTimestampsChange).toHaveBeenCalledWith(false);
    expect(onReduceMotionChange).toHaveBeenCalledWith(true);

    unmount();

    render(<SettingsPage userName="Alice" onClose={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: /appearance/i }));
    const reloadedSwitches = screen.getAllByRole("switch");
    expect(reloadedSwitches[2].getAttribute("aria-checked")).toBe("false");
    expect(reloadedSwitches[3].getAttribute("aria-checked")).toBe("true");
  });
});

describe("Show Sidebar Labels preference", () => {
  beforeEach(() => {
    localStorage.clear();
  });

  it("defaults to true, falls back to true on invalid values, and persists toggle changes", async () => {
    const user = userEvent.setup();
    localStorage.setItem("myai-show-sidebar-labels", "invalid");
    const onShowSidebarLabelsChange = vi.fn();

    const { unmount } = render(
      <SettingsPage
        userName="Alice"
        onShowSidebarLabelsChange={onShowSidebarLabelsChange}
        onClose={vi.fn()}
      />
    );
    fireEvent.click(screen.getByRole("button", { name: /appearance/i }));

    const switches = screen.getAllByRole("switch");
    // Show Sidebar Labels is switch[1]
    expect(switches[1].getAttribute("aria-checked")).toBe("true");

    await user.click(switches[1]);
    expect(localStorage.getItem("myai-show-sidebar-labels")).toBe("false");
    expect(onShowSidebarLabelsChange).toHaveBeenCalledWith(false);

    unmount();

    render(<SettingsPage userName="Alice" onClose={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: /appearance/i }));
    expect(screen.getAllByRole("switch")[1].getAttribute("aria-checked")).toBe("false");
  });
});
