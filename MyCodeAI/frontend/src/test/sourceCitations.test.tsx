import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { SettingsPage } from "../components/Settings/SettingsPage";

describe("Show Source Citations preference", () => {
  beforeEach(() => {
    localStorage.clear();
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("defaults to false, persists toggle changes, and restores on remount", async () => {
    const user = userEvent.setup();
    const onShowCitationsChange = vi.fn();

    const { unmount } = render(
      <SettingsPage
        userName="Alice"
        onShowCitationsChange={onShowCitationsChange}
        onClose={vi.fn()}
      />
    );

    const toggle = screen.getByRole("switch", { name: "Show Source Citations" });
    expect(toggle.getAttribute("aria-checked")).toBe("false");

    await user.click(toggle);
    expect(localStorage.getItem("myai-show-citations")).toBe("true");
    expect(onShowCitationsChange).toHaveBeenCalledWith(true);

    unmount();

    render(<SettingsPage userName="Alice" onClose={vi.fn()} />);
    expect(
      screen.getByRole("switch", { name: "Show Source Citations" }).getAttribute("aria-checked")
    ).toBe("true");
  });

  it("handles localStorage read/write errors safely", async () => {
    const user = userEvent.setup();
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new Error("read error");
    });
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("write error");
    });

    render(<SettingsPage userName="Alice" onClose={vi.fn()} />);
    const toggle = screen.getByRole("switch", { name: "Show Source Citations" });
    expect(toggle.getAttribute("aria-checked")).toBe("false");

    await user.click(toggle);
    expect(toggle.getAttribute("aria-checked")).toBe("true");
  });
});
