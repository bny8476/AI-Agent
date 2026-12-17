import { afterEach, describe, expect, it, vi } from "vitest";
import { parseCodexDiffBlocks, stripCodexDiffBlocks } from "../lib/codexDiffParser";
import { applyCodexDiff, proposeCodexDiff, rollbackCodexDiff } from "../services/api";

describe("codex-diff parser and proposal safety", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("parses one or multiple valid codex-diff blocks and ignores ordinary fences", () => {
    const reply = [
      "Here is the fix:",
      "```python\nprint('ignored')\n```",
      "```diff\n- a\n+ b\n```",
      "```codex-diff\n" +
        JSON.stringify({
          type: "codex_diff_proposal",
          changes: [{ path: "src/app.ts", proposed_content: "export const x = 1;" }],
        }) +
        "\n```",
      "```codex-diff\n{malformed json\n```",
      "```codex-diff\n" +
        JSON.stringify({
          type: "codex_diff_proposal",
          changes: [{ path: "", proposed_content: "missing path" }],
        }) +
        "\n```",
      "```codex-diff\n" +
        JSON.stringify({
          type: "codex_diff_proposal",
          changes: [{ path: "src/b.ts", proposed_content: "export const b = 2;" }],
        }) +
        "\n```",
    ].join("\n");

    const parsed = parseCodexDiffBlocks(reply);
    expect(parsed).toHaveLength(2);
    expect(parsed[0].changes[0].path).toBe("src/app.ts");
    expect(parsed[1].changes[0].path).toBe("src/b.ts");
  });

  it("calls proposeCodexDiff without calling apply, and only applies on explicit approval", async () => {
    const fetchMock = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            proposal_id: "prop-1",
            workspace_token: "ws-1",
            files: [],
            created_at: "2026-12-17T00:00:00Z",
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        )
      )
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ applied: true, snapshot_id: "snap-1" }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        })
      )
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ restored: true }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        })
      );

    const proposal = await proposeCodexDiff("ws-1", [
      { path: "src/app.ts", proposed_content: "export const x = 2;" },
    ]);
    expect(proposal.proposal_id).toBe("prop-1");
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(String(fetchMock.mock.calls[0][0])).toContain("/codex/diff/propose");

    await applyCodexDiff("prop-1", true, ["h1"]);
    expect(String(fetchMock.mock.calls[1][0])).toContain("/codex/diff/prop-1/apply");
    expect(JSON.parse(String(fetchMock.mock.calls[1][1]?.body))).toEqual({
      approved: true,
      selected_hunk_ids: ["h1"],
    });

    await rollbackCodexDiff("snap-1");
    expect(String(fetchMock.mock.calls[2][0])).toContain("/codex/diff/snap-1/rollback");
  });

  it("parses targeted-patch proposals and rejects invalid patch structures", async () => {
    const validReply = [
      "```codex-diff",
      JSON.stringify({
        type: "codex_diff_proposal",
        changes: [
          {
            path: "src/example.ts",
            patches: [
              { start_line: 10, original_text: "const a = 1;", replacement_text: "const a = 2;" },
              { original_text: "const b = 3;", replacement_text: "" },
            ],
            summary: "Targeted update",
          },
        ],
      }),
      "```",
    ].join("\n");

    const parsed = parseCodexDiffBlocks(validReply);
    expect(parsed).toHaveLength(1);
    expect(parsed[0].changes[0].patches).toHaveLength(2);
    expect(parsed[0].changes[0].summary).toBe("Targeted update");

    // Invalid cases: both, neither, empty patches, boolean/zero start_line, whitespace original_text
    const invalidPayloads = [
      { path: "a.ts", proposed_content: "x", patches: [{ original_text: "a", replacement_text: "b" }] },
      { path: "a.ts" },
      { path: "a.ts", patches: [] },
      { path: "a.ts", patches: [{ start_line: 0, original_text: "a", replacement_text: "b" }] },
      { path: "a.ts", patches: [{ start_line: true, original_text: "a", replacement_text: "b" }] },
      { path: "a.ts", patches: [{ original_text: "   ", replacement_text: "b" }] },
      { path: "a.ts", patches: [{ original_text: "a", replacement_text: 123 }] },
    ];
    for (const ch of invalidPayloads) {
      const block = "```codex-diff\n" + JSON.stringify({ type: "codex_diff_proposal", changes: [ch] }) + "\n```";
      expect(parseCodexDiffBlocks(block)).toHaveLength(0);
    }

    // API serialization preserves patches
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(
        JSON.stringify({ proposal_id: "p2", workspace_token: "ws-1", files: [], created_at: "now" }),
        { status: 200, headers: { "Content-Type": "application/json" } }
      )
    );
    await proposeCodexDiff("ws-1", parsed[0].changes);
    expect(JSON.parse(String(fetchMock.mock.calls[0][1]?.body))).toEqual({
      workspace_token: "ws-1",
      changes: parsed[0].changes,
    });
  });

  it("normalizes json-fenced and flattened Qwen3-0.6B proposals while rejecting invalid ones", () => {
    const reply = [
      "```json\n{\"hello\": \"world\"}\n```",
      "```json\n" +
        JSON.stringify({
          type: "codex_diff_proposal",
          changes: [
            {
              path: "test_calculator.py",
              start_line: 2,
              original_text: "    return price",
              replacement_text: "    return price * 2",
              summary: "Double price",
            },
            {
              path: "other.py",
              original_text: "x = 1",
              replacement_text: "",
            },
          ],
        }) +
        "\n```",
    ].join("\n");

    const parsed = parseCodexDiffBlocks(reply);
    expect(parsed).toHaveLength(1);
    expect(parsed[0].changes[0]).toEqual({
      path: "test_calculator.py",
      patches: [{ start_line: 2, original_text: "    return price", replacement_text: "    return price * 2" }],
      summary: "Double price",
    });
    expect(parsed[0].changes[1]).toEqual({
      path: "other.py",
      patches: [{ original_text: "x = 1", replacement_text: "" }],
    });

    const invalidFlattened = [
      { path: "a.py", start_line: 2, replacement_text: "x" },
      { path: "a.py", start_line: 2, original_text: "x" },
      { path: "a.py", original_text: "   ", replacement_text: "x" },
      { path: "a.py", original_text: "x", replacement_text: 123 },
      { path: "a.py", start_line: 0, original_text: "x", replacement_text: "y" },
      { path: "a.py", start_line: true, original_text: "x", replacement_text: "y" },
      { path: "a.py", original_text: "x", replacement_text: "y", patches: [{ original_text: "x", replacement_text: "y" }] },
      { path: "a.py", original_text: "x", replacement_text: "y", extra_key: 1 },
      { path: "", original_text: "x", replacement_text: "y" },
    ];
    for (const ch of invalidFlattened) {
      const block = "```json\n" + JSON.stringify({ type: "codex_diff_proposal", changes: [ch] }) + "\n```";
      expect(parseCodexDiffBlocks(block)).toHaveLength(0);
      expect(stripCodexDiffBlocks(block)).toBe(block);
    }

    const mixedMsg = [
      "Here is the fix:",
      "```codex-diff\n" +
        JSON.stringify({
          type: "codex_diff_proposal",
          changes: [{ path: "a.py", start_line: 2, original_text: "    return price", replacement_text: "    return price * 2" }],
        }) +
        "\n```",
      "```json\n{\"example\": true}\n```",
      "Done.",
    ].join("\n\n");
    const stripped = stripCodexDiffBlocks(mixedMsg);
    expect(stripped).toContain("Here is the fix:");
    expect(stripped).toContain('{"example": true}');
    expect(stripped).toContain("Done.");
    expect(stripped).not.toContain("codex_diff_proposal");

    // Hyphenated type and {"codex-diff": ...} wrapper normalize; unknown wrappers are rejected
    const wrapped = "```json\n" + JSON.stringify({
      "codex-diff": {
        type: "codex-diff_proposal",
        changes: [{ path: "test_calculator.py", start_line: 2, original_text: "    return price", replacement_text: "    return price * 2" }],
      },
    }) + "\n```";
    const unwrapped = parseCodexDiffBlocks(wrapped);
    expect(unwrapped).toHaveLength(1);
    expect(unwrapped[0].type).toBe("codex_diff_proposal");

    const unknownWrap = "```json\n" + JSON.stringify({
      "other-wrapper": {
        type: "codex_diff_proposal",
        changes: [{ path: "a.py", original_text: "x", replacement_text: "y" }],
      },
    }) + "\n```";
    expect(parseCodexDiffBlocks(unknownWrap)).toHaveLength(0);
  });
});
