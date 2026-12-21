import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { SettingsPage } from "../components/Settings/SettingsPage";

describe("Default AI Model preference", () => {
  beforeEach(() => {
    localStorage.clear();
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("defaults to Qwen3-0.6B, falls back on invalid values, and only allows Qwen3-0.6B", () => {
    localStorage.setItem("myai-default-model", "gpt-4o");
    render(<SettingsPage userName="Alice" onClose={vi.fn()} />);

    const select = screen.getByLabelText("Default AI Model") as HTMLSelectElement;
    expect(select.value).toBe("Qwen3-0.6B");
    expect(Array.from(select.options).map((o) => o.value)).toEqual(["Qwen3-0.6B"]);
  });

  it("restores saved Qwen3-0.6B and persists selection", () => {
    localStorage.setItem("myai-default-model", "Qwen3-0.6B");
    render(<SettingsPage userName="Alice" onClose={vi.fn()} />);

    const select = screen.getByLabelText("Default AI Model") as HTMLSelectElement;
    expect(select.value).toBe("Qwen3-0.6B");

    fireEvent.change(select, { target: { value: "Qwen3-0.6B" } });
    expect(localStorage.getItem("myai-default-model")).toBe("Qwen3-0.6B");
  });

  it("handles localStorage read/write failures safely", () => {
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new Error("read error");
    });
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("write error");
    });

    render(<SettingsPage userName="Alice" onClose={vi.fn()} />);
    const select = screen.getByLabelText("Default AI Model") as HTMLSelectElement;
    expect(select.value).toBe("Qwen3-0.6B");

    fireEvent.change(select, { target: { value: "Qwen3-0.6B" } });
    expect(select.value).toBe("Qwen3-0.6B");
  });
});
