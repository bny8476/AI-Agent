import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { SettingsPage } from "../components/Settings/SettingsPage";

describe("SettingsPage Profile Edit", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    localStorage.setItem("mycodeai_token", "test-jwt-token");
  });

  it("opens edit form prepopulated, cancels without saving, and validates empty input", () => {
    render(<SettingsPage userName="Alice" onClose={vi.fn()} />);

    fireEvent.click(screen.getByRole("button", { name: /edit/i }));
    const input = screen.getByLabelText("Profile name") as HTMLInputElement;
    expect(input.value).toBe("Alice");

    fireEvent.change(input, { target: { value: "   " } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(screen.getByRole("alert").textContent).toMatch(/cannot be empty/i);

    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByLabelText("Profile name")).toBeNull();
    expect(screen.getByText("Alice")).toBeTruthy();
  });

  it("saves via PATCH /api/auth/me, prevents duplicate submits, and updates UI", async () => {
    let resolveFetch!: (val: Response) => void;
    const fetchMock = vi.fn(
      () =>
        new Promise<Response>((resolve) => {
          resolveFetch = resolve;
        })
    );
    vi.stubGlobal("fetch", fetchMock);

    render(<SettingsPage userName="Alice" onClose={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: /edit/i }));

    const input = screen.getByLabelText("Profile name");
    fireEvent.change(input, { target: { value: "Bob" } });

    const saveBtn = screen.getByRole("button", { name: "Save" });
    fireEvent.click(saveBtn);
    fireEvent.click(saveBtn);

    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/auth/me",
      expect.objectContaining({
        method: "PATCH",
        body: JSON.stringify({ username: "Bob" }),
      })
    );

    resolveFetch(
      new Response(JSON.stringify({ user_id: "u-1", username: "Bob", role: "user" }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      })
    );

    await waitFor(() => {
      expect(screen.queryByLabelText("Profile name")).toBeNull();
      expect(screen.getByText("Bob")).toBeTruthy();
    });
  });

  it("displays error and preserves entered text when save fails", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(JSON.stringify({ detail: "Username is already taken" }), {
          status: 409,
          headers: { "Content-Type": "application/json" },
        })
      )
    );

    render(<SettingsPage userName="Alice" onClose={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: /edit/i }));

    const input = screen.getByLabelText("Profile name") as HTMLInputElement;
    fireEvent.change(input, { target: { value: "TakenName" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() => {
      expect(screen.getByRole("alert").textContent).toBe("Username is already taken");
    });
    expect((screen.getByLabelText("Profile name") as HTMLInputElement).value).toBe("TakenName");
  });
});
