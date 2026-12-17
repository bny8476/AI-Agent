import { afterEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { CodexDiffReview } from "../components/CodexIDE/CodexDiffReview";
import { DiffProposalRecord } from "../services/api";

const mockProposal: DiffProposalRecord = {
  proposal_id: "prop-1",
  owner_id: "u1",
  workspace_token: "ws-1",
  workspace_root: "/tmp",
  status: "pending",
  created_at: 0,
  total_additions: 1,
  total_removals: 1,
  files: [
    {
      path: "test_calculator.py",
      status: "modified",
      original_hash: "h0",
      proposed_hash: "h1",
      unified_diff: "",
      additions: 1,
      removals: 1,
      hunks: [
        {
          hunk_id: "test_calculator.py::h1",
          old_start: 2,
          old_count: 1,
          new_start: 2,
          new_count: 1,
          additions: 1,
          removals: 1,
          lines: ["-    return price", "+    return price * 2"],
        },
      ],
    },
  ],
};

describe("CodexDiffReview apply and rollback confirmation", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("applies, requires rollback confirmation, cancels cleanly, and confirms rollback", async () => {
    const user = userEvent.setup();
    const fetchMock = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            proposal_id: "prop-1",
            snapshot_id: "snap-1",
            applied_files: ["test_calculator.py"],
            applied_hunk_ids: ["test_calculator.py::h1"],
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        )
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            snapshot_id: "snap-1",
            restored_files: ["test_calculator.py"],
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        )
      );

    const onApplied = vi.fn();
    const onRolledBack = vi.fn();

    render(
      <CodexDiffReview
        proposal={mockProposal}
        onApplied={onApplied}
        onRolledBack={onRolledBack}
      />
    );

    await user.click(screen.getByRole("button", { name: /apply changes/i }));
    expect(await screen.findByText(/Applied 1 hunk\(s\) across 1 file\(s\)/i)).toBeInTheDocument();
    expect(onApplied).toHaveBeenCalledTimes(1);

    // Click Rollback -> shows confirm step without calling API yet
    await user.click(screen.getByRole("button", { name: /^rollback$/i }));
    expect(screen.getByText("Roll back these changes?")).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledTimes(1);

    // Cancel does nothing
    await user.click(screen.getByRole("button", { name: /^cancel$/i }));
    expect(screen.queryByText("Roll back these changes?")).not.toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledTimes(1);

    // Confirm Rollback calls rollback API and invokes onRolledBack
    await user.click(screen.getByRole("button", { name: /^rollback$/i }));
    await user.click(screen.getByRole("button", { name: /confirm rollback/i }));
    expect(await screen.findByText(/Rolled back 1 file\(s\) to previous contents/i)).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(onRolledBack).toHaveBeenCalledTimes(1);
  });
});


  it("reloads open file content on apply and rollback", async () => {
    const user = userEvent.setup();
    vi.spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            proposal_id: "prop-1",
            snapshot_id: "snap-1",
            applied_files: ["test_calculator.py"],
            applied_hunk_ids: ["test_calculator.py::h1"],
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        )
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({ snapshot_id: "snap-1", restored_files: ["test_calculator.py"] }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        )
      );

    let openContent = "def calculate_total(price):\n    return price\n";
    const readMock = vi
      .fn()
      .mockResolvedValueOnce("def calculate_total(price):\n    return price * 2\n")
      .mockResolvedValueOnce("def calculate_total(price):\n    return price\n");

    render(
      <CodexDiffReview
        proposal={mockProposal}
        onApplied={async (res) => {
          for (const p of res.applied_files) {
            openContent = await readMock(p);
          }
        }}
        onRolledBack={async (res) => {
          for (const p of res.restored_files) {
            openContent = await readMock(p);
          }
        }}
      />
    );

    await user.click(screen.getByRole("button", { name: /apply changes/i }));
    await screen.findByText(/Applied 1 hunk\(s\)/i);
    expect(readMock).toHaveBeenCalledWith("test_calculator.py");
    expect(openContent).toContain("return price * 2");

    await user.click(screen.getByRole("button", { name: /^rollback$/i }));
    await user.click(screen.getByRole("button", { name: /confirm rollback/i }));
    await screen.findByText(/Rolled back 1 file\(s\)/i);
    expect(readMock).toHaveBeenCalledTimes(2);
    expect(openContent).toBe("def calculate_total(price):\n    return price\n");
  });
