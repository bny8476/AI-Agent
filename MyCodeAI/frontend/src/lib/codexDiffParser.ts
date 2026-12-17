import { FileChangeInput, LineRangePatch } from "../services/api";

export interface ParsedCodexDiffProposal {
  type: "codex_diff_proposal";
  changes: FileChangeInput[];
}

const CODEX_DIFF_FENCE_RE = /```(?:codex-diff|json)\s*\n([\s\S]*?)```/g;

function validateSinglePatch(obj: Record<string, unknown>, allowedKeys: Set<string>): LineRangePatch | null {
  if (Object.keys(obj).some((k) => !allowedKeys.has(k))) return null;

  if (obj.start_line !== undefined) {
    if (
      typeof obj.start_line !== "number" ||
      !Number.isInteger(obj.start_line) ||
      obj.start_line < 1
    ) {
      return null;
    }
  }
  if (typeof obj.original_text !== "string" || obj.original_text.trim().length === 0) {
    return null;
  }
  if (typeof obj.replacement_text !== "string") {
    return null;
  }
  return {
    ...(obj.start_line !== undefined ? { start_line: obj.start_line } : {}),
    original_text: obj.original_text,
    replacement_text: obj.replacement_text,
  };
}

function parsePatches(rawPatches: unknown): LineRangePatch[] | null {
  if (!Array.isArray(rawPatches) || rawPatches.length === 0) return null;
  const allowedKeys = new Set(["start_line", "original_text", "replacement_text"]);
  const out: LineRangePatch[] = [];
  for (const p of rawPatches) {
    if (!p || typeof p !== "object") return null;
    const validated = validateSinglePatch(p as Record<string, unknown>, allowedKeys);
    if (!validated) return null;
    out.push(validated);
  }
  return out;
}

function _unwrapProposalObject(raw: unknown): { type: "codex_diff_proposal"; changes: unknown[] } | null {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return null;
  let obj = raw as Record<string, unknown>;
  if ("codex-diff" in obj && Object.keys(obj).length === 1) {
    const inner = obj["codex-diff"];
    if (!inner || typeof inner !== "object" || Array.isArray(inner)) return null;
    obj = inner as Record<string, unknown>;
  }
  const t = obj.type === "codex-diff_proposal" ? "codex_diff_proposal" : obj.type;
  if (t !== "codex_diff_proposal" || !Array.isArray(obj.changes)) return null;
  return { type: "codex_diff_proposal", changes: obj.changes };
}

export function parseCodexDiffBlocks(content: string): ParsedCodexDiffProposal[] {
  if (!content) return [];
  const proposals: ParsedCodexDiffProposal[] = [];
  CODEX_DIFF_FENCE_RE.lastIndex = 0;
  let match: RegExpExecArray | null;

  while ((match = CODEX_DIFF_FENCE_RE.exec(content)) !== null) {
    const rawJson = (match[1] ?? "").trim();
    if (!rawJson) continue;
    try {
      const parsed = _unwrapProposalObject(JSON.parse(rawJson));
      if (!parsed) {
        continue;
      }
      const validChanges: FileChangeInput[] = [];
      for (const item of parsed.changes) {
        if (!item || typeof item !== "object") continue;
        const rec = item as Record<string, unknown>;
        if (typeof rec.path !== "string" || rec.path.trim().length === 0) continue;

        const hasFull = rec.proposed_content !== undefined;
        const hasPatches = rec.patches !== undefined;
        const hasFlattened =
          rec.original_text !== undefined ||
          rec.replacement_text !== undefined ||
          rec.start_line !== undefined;

        const summary = typeof rec.summary === "string" ? rec.summary : undefined;

        if (hasFlattened) {
          if (hasFull || hasPatches) continue;
          const flatAllowed = new Set([
            "path",
            "start_line",
            "original_text",
            "replacement_text",
            "summary",
          ]);
          const flatPatch = validateSinglePatch(rec, flatAllowed);
          if (!flatPatch) continue;
          validChanges.push({
            path: rec.path.trim(),
            patches: [flatPatch],
            ...(summary !== undefined ? { summary } : {}),
          });
          continue;
        }

        if (hasFull === hasPatches) continue;
        if (hasFull) {
          if (typeof rec.proposed_content !== "string") continue;
          validChanges.push({
            path: rec.path.trim(),
            proposed_content: rec.proposed_content,
            ...(summary !== undefined ? { summary } : {}),
          });
        } else {
          const parsedPatches = parsePatches(rec.patches);
          if (!parsedPatches) continue;
          validChanges.push({
            path: rec.path.trim(),
            patches: parsedPatches,
            ...(summary !== undefined ? { summary } : {}),
          });
        }
      }
      if (validChanges.length > 0) {
        proposals.push({ type: "codex_diff_proposal", changes: validChanges });
      }
    } catch {
      // Ignore malformed JSON blocks safely
    }
  }
  return proposals;
}


export function stripCodexDiffBlocks(content: string): string {
  if (!content) return content;
  return content
    .replace(CODEX_DIFF_FENCE_RE, (fullMatch, rawInner: string) => {
      const rawJson = (rawInner ?? "").trim();
      if (!rawJson) return fullMatch;
      try {
        const parsed = JSON.parse(rawJson) as Record<string, unknown>;
        if (!parsed || parsed.type !== "codex_diff_proposal" || !Array.isArray(parsed.changes)) {
          return fullMatch;
        }
        const sub = parseCodexDiffBlocks(fullMatch);
        return sub.length > 0 ? "" : fullMatch;
      } catch {
        return fullMatch;
      }
    })
    .replace(/\n{3,}/g, "\n\n")
    .trim();
}
