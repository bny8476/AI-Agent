import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { SettingsPage } from "../components/Settings/SettingsPage";
import { I18nProvider } from "../i18n/I18nProvider";
import * as adminService from "../services/admin";

vi.mock("../services/admin", () => ({
  listAdminUsers: vi.fn(),
  updateUserActiveStatus: vi.fn(),
}));

function renderSettings(role: string) {
  return render(
    <I18nProvider>
      <SettingsPage
        userName="Admin"
        currentUser={{
          user_id: "admin-1",
          username: "admin1",
          email: "admin@example.com",
          role,
        }}
        onClose={vi.fn()}
      />
    </I18nProvider>
  );
}

describe("SettingsPage Administration UI", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("hides Administration section from non-admin users", () => {
    renderSettings("user");
    expect(screen.queryByRole("region", { name: "Administration" })).not.toBeInTheDocument();
    expect(adminService.listAdminUsers).not.toHaveBeenCalled();
  });

  it("renders users for admin, disables self-action, and updates status", async () => {
    const initialUsers = [
      { user_id: "admin-1", email: "admin@example.com", role: "admin", is_active: true },
      { user_id: "user-1", email: "user@example.com", role: "user", is_active: true },
    ];
    const updatedUsers = [
      { user_id: "admin-1", email: "admin@example.com", role: "admin", is_active: true },
      { user_id: "user-1", email: "user@example.com", role: "user", is_active: false },
    ];

    vi.mocked(adminService.listAdminUsers)
      .mockResolvedValueOnce(initialUsers)
      .mockResolvedValueOnce(updatedUsers);
    vi.mocked(adminService.updateUserActiveStatus).mockResolvedValueOnce(updatedUsers[1]);

    renderSettings("admin");
    fireEvent.click(screen.getByRole("button", { name: "Appearance" }));

    expect(screen.getByRole("region", { name: "Administration" })).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.getByText("user@example.com")).toBeInTheDocument();
    });

    const suspendButtons = screen.getAllByRole("button", { name: "Suspend" });
    expect(suspendButtons[0]).toBeDisabled(); // admin-1 self row
    expect(suspendButtons[1]).not.toBeDisabled(); // user-1 row

    fireEvent.click(suspendButtons[1]);

    await waitFor(() => {
      expect(adminService.updateUserActiveStatus).toHaveBeenCalledWith("user-1", false);
      expect(screen.getByText("Suspended")).toBeInTheDocument();
    });
  });

  it("displays error state when loading users fails", async () => {
    vi.mocked(adminService.listAdminUsers).mockRejectedValueOnce(new Error("Forbidden"));
    renderSettings("admin");
    fireEvent.click(screen.getByRole("button", { name: "Appearance" }));

    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent("Forbidden");
    });
  });
});
