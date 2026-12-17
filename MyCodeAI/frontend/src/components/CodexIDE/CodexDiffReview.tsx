import React, { useEffect, useMemo, useState } from "react";
import {
  Check,
  ChevronDown,
  ChevronRight,
  FileCode2,
  Folder,
  RotateCcw,
  X,
} from "lucide-react";
import {
  DiffApplyResponse,
  DiffHunk,
  DiffProposalRecord,
  DiffRollbackResponse,
  FileDiffProposal,
  applyCodexDiff,
  rollbackCodexDiff,
} from "../../services/api";

interface CodexDiffReviewProps {
  proposal: DiffProposalRecord | null;
  loading?: boolean;
  error?: string | null;
  onDismiss?: () => void;
  onApplied?: (result: DiffApplyResponse) => void;
  onRolledBack?: (result: DiffRollbackResponse) => void;
}

type HunkDecision = "keep" | "discard";

interface TreeNode {
  name: string;
  path: string;
  dirs: Map<string, TreeNode>;
  files: FileDiffProposal[];
}

function buildFileTree(files: FileDiffProposal[]): TreeNode {
  const root: TreeNode = { name: "", path: "", dirs: new Map(), files: [] };
  for (const file of files) {
    const parts = file.path.split("/").filter(Boolean);
    let node = root;
    for (let i = 0; i < parts.length - 1; i++) {
      const seg = parts[i];
      const nextPath = node.path ? `${node.path}/${seg}` : seg;
      let child = node.dirs.get(seg);
      if (!child) {
        child = { name: seg, path: nextPath, dirs: new Map(), files: [] };
        node.dirs.set(seg, child);
      }
      node = child;
    }
    node.files.push(file);
  }
  return root;
}

function getFileDecisionState(
  file: FileDiffProposal,
  decisions: Record<string, HunkDecision>
): "approved" | "discarded" | "mixed" {
  if (file.hunks.length === 0) return "approved";
  let kept = 0;
  for (const h of file.hunks) {
    if ((decisions[h.hunk_id] ?? "keep") === "keep") kept += 1;
  }
  if (kept === 0) return "discarded";
  if (kept === file.hunks.length) return "approved";
  return "mixed";
}

function statusBadgeClass(status: FileDiffProposal["status"]): string {
  if (status === "added") return "text-emerald-400 border-emerald-800/70 bg-emerald-950/40";
  if (status === "deleted") return "text-rose-400 border-rose-800/70 bg-rose-950/40";
  return "text-sky-400 border-sky-800/70 bg-sky-950/40";
}

export const CodexDiffReview: React.FC<CodexDiffReviewProps> = ({
  proposal,
  loading = false,
  error = null,
  onDismiss,
  onApplied,
  onRolledBack,
}) => {
  const [decisions, setDecisions] = useState<Record<string, HunkDecision>>({});
  const [selectedFilePath, setSelectedFilePath] = useState<string | null>(null);
  const [expandedFiles, setExpandedFiles] = useState<Record<string, boolean>>({});
  const [applyBusy, setApplyBusy] = useState(false);
  const [rollbackBusy, setRollbackBusy] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [applyResult, setApplyResult] = useState<DiffApplyResponse | null>(null);
  const [rollbackResult, setRollbackResult] = useState<DiffRollbackResponse | null>(null);
  const [confirmRollback, setConfirmRollback] = useState(false);

  useEffect(() => {
    if (!proposal) {
      setDecisions({});
      setSelectedFilePath(null);
      setExpandedFiles({});
      setApplyResult(null);
      setRollbackResult(null);
      setActionError(null);
      return;
    }
    const initDecisions: Record<string, HunkDecision> = {};
    const initExpanded: Record<string, boolean> = {};
    for (const f of proposal.files) {
      initExpanded[f.path] = true;
      for (const h of f.hunks) {
        initDecisions[h.hunk_id] = "keep";
      }
    }
    setDecisions(initDecisions);
    setExpandedFiles(initExpanded);
    setSelectedFilePath(proposal.files[0]?.path ?? null);
    setApplyResult(null);
    setRollbackResult(null);
    setConfirmRollback(false);
    setActionError(null);
  }, [proposal?.proposal_id]);

  const fileTree = useMemo(
    () => buildFileTree(proposal?.files ?? []),
    [proposal?.files]
  );

  const selectedHunkIds = useMemo(() => {
    if (!proposal) return [];
    const ids: string[] = [];
    for (const f of proposal.files) {
      for (const h of f.hunks) {
        if ((decisions[h.hunk_id] ?? "keep") === "keep") {
          ids.push(h.hunk_id);
        }
      }
    }
    return ids;
  }, [proposal, decisions]);

  const selectedFileCount = useMemo(() => {
    if (!proposal) return 0;
    const set = new Set<string>();
    for (const f of proposal.files) {
      if (f.hunks.some((h) => (decisions[h.hunk_id] ?? "keep") === "keep")) {
        set.add(f.path);
      }
    }
    return set.size;
  }, [proposal, decisions]);

  if (loading) {
    return (
      <div className="rounded-md border border-zinc-800 bg-[#161b22] px-4 py-3 text-xs text-zinc-400">
        Loading diff proposal...
      </div>
    );
  }

  if (error) {
    return (
      <div className="rounded-md border border-rose-900/70 bg-rose-950/30 px-4 py-3 text-xs text-rose-300 flex items-center justify-between gap-3">
        <span>{error}</span>
        {onDismiss && (
          <button
            type="button"
            onClick={onDismiss}
            className="text-zinc-400 hover:text-zinc-200"
            aria-label="Dismiss diff error"
          >
            <X className="w-3.5 h-3.5" />
          </button>
        )}
      </div>
    );
  }

  if (!proposal || proposal.files.length === 0) {
    return null;
  }

  const toggleHunk = (hunkId: string, next: HunkDecision) => {
    if (applyResult) return;
    setDecisions((prev) => ({ ...prev, [hunkId]: next }));
  };

  const handleApply = async () => {
    if (applyBusy || selectedHunkIds.length === 0 || applyResult) return;
    setApplyBusy(true);
    setActionError(null);
    try {
      const res = await applyCodexDiff(proposal.proposal_id, true, selectedHunkIds);
      setApplyResult(res);
      onApplied?.(res);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Failed to apply changes");
    } finally {
      setApplyBusy(false);
    }
  };

  const handleRollback = async () => {
    if (!applyResult?.snapshot_id || rollbackBusy || rollbackResult) return;
    setRollbackBusy(true);
    setActionError(null);
    try {
      const res = await rollbackCodexDiff(applyResult.snapshot_id);
      setRollbackResult(res);
      onRolledBack?.(res);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Failed to rollback changes");
    } finally {
      setRollbackBusy(false);
    }
  };

  const renderTree = (node: TreeNode, depth = 0): React.ReactNode => {
    const dirEntries = Array.from(node.dirs.values()).sort((a, b) =>
      a.name.localeCompare(b.name)
    );
    const fileEntries = [...node.files].sort((a, b) => a.path.localeCompare(b.path));

    return (
      <>
        {dirEntries.map((dir) => (
          <div key={dir.path}>
            <div
              className="flex items-center gap-1.5 py-1 text-[11px] text-zinc-400"
              style={{ paddingLeft: `${depth * 12 + 6}px` }}
            >
              <Folder className="w-3 h-3 text-zinc-500 shrink-0" />
              <span className="truncate">{dir.name}</span>
            </div>
            {renderTree(dir, depth + 1)}
          </div>
        ))}
        {fileEntries.map((file) => {
          const state = getFileDecisionState(file, decisions);
          const isSelected = selectedFilePath === file.path;
          const fileName = file.path.split("/").pop() || file.path;
          return (
            <button
              key={file.path}
              type="button"
              onClick={() => {
                setSelectedFilePath(file.path);
                setExpandedFiles((prev) => ({ ...prev, [file.path]: true }));
              }}
              className={`w-full flex items-center justify-between gap-2 py-1 pr-2 text-left text-[11px] rounded transition-colors ${
                isSelected
                  ? "bg-zinc-800/80 text-zinc-100"
                  : "text-zinc-300 hover:bg-zinc-800/40"
              }`}
              style={{ paddingLeft: `${depth * 12 + 6}px` }}
            >
              <span className="flex items-center gap-1.5 min-w-0">
                <FileCode2 className="w-3 h-3 text-zinc-400 shrink-0" />
                <span className="truncate">{fileName}</span>
              </span>
              <span className="flex items-center gap-1.5 shrink-0 font-mono text-[10px]">
                <span className="text-emerald-400">+{file.additions}</span>
                <span className="text-rose-400">-{file.removals}</span>
                <span
                  className={`px-1 rounded border text-[9px] uppercase ${
                    state === "approved"
                      ? "border-emerald-800/60 text-emerald-400"
                      : state === "discarded"
                      ? "border-rose-800/60 text-rose-400"
                      : "border-zinc-700 text-zinc-300"
                  }`}
                >
                  {state === "approved" ? "keep" : state === "discarded" ? "skip" : "part"}
                </span>
              </span>
            </button>
          );
        })}
      </>
    );
  };

  return (
    <div className="rounded-md border border-zinc-800 bg-[#161b22] text-zinc-200 overflow-hidden">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 border-b border-zinc-800 bg-[#0d1117]">
        <div className="flex items-center gap-2 text-xs">
          <span className="font-medium text-zinc-100">Proposed Changes</span>
          <span className="text-zinc-400">
            {selectedFileCount}/{proposal.files.length} files · {selectedHunkIds.length} hunks selected
          </span>
          <span className="font-mono text-[11px] text-emerald-400">+{proposal.total_additions}</span>
          <span className="font-mono text-[11px] text-rose-400">-{proposal.total_removals}</span>
        </div>
        <div className="flex items-center gap-2">
          {!applyResult && (
            <button
              type="button"
              onClick={handleApply}
              disabled={applyBusy || selectedHunkIds.length === 0}
              className="px-2.5 py-1 rounded text-xs font-medium bg-emerald-700 hover:bg-emerald-600 disabled:opacity-40 disabled:cursor-not-allowed text-white transition-colors"
            >
              {applyBusy ? "Applying..." : `Apply Changes (${selectedHunkIds.length})`}
            </button>
          )}
          {onDismiss && (
            <button
              type="button"
              onClick={onDismiss}
              className="p-1 text-zinc-400 hover:text-zinc-200"
              aria-label="Close diff review"
            >
              <X className="w-3.5 h-3.5" />
            </button>
          )}
        </div>
      </div>

      {/* Status banners */}
      {actionError && (
        <div className="px-3 py-2 border-b border-rose-900/60 bg-rose-950/30 text-xs text-rose-300">
          {actionError}
        </div>
      )}
      {applyResult && !rollbackResult && (
        <div className="px-3 py-2 border-b border-emerald-900/60 bg-emerald-950/30 text-xs text-emerald-300 flex items-center justify-between gap-2 flex-wrap">
          <span>
            Applied {applyResult.applied_hunk_ids.length} hunk(s) across{" "}
            {applyResult.applied_files.length} file(s).
          </span>
          <div className="flex items-center gap-2">
            {!confirmRollback ? (
              <button
                type="button"
                onClick={() => setConfirmRollback(true)}
                disabled={rollbackBusy}
                title="Restore previous file contents from snapshot"
                className="inline-flex items-center gap-1 px-2.5 py-1 rounded text-xs font-medium border border-amber-700/80 bg-amber-950/60 hover:bg-amber-900/60 disabled:opacity-40 text-amber-200 transition-colors"
              >
                <RotateCcw className="w-3 h-3" />
                <span>Rollback</span>
              </button>
            ) : (
              <>
                <span className="text-amber-200 font-medium">Roll back these changes?</span>
                <button
                  type="button"
                  onClick={() => {
                    setConfirmRollback(false);
                    void handleRollback();
                  }}
                  disabled={rollbackBusy}
                  className="px-2 py-0.5 rounded text-xs font-medium bg-amber-700 hover:bg-amber-600 text-white transition-colors"
                >
                  {rollbackBusy ? "Rolling back..." : "Confirm Rollback"}
                </button>
                <button
                  type="button"
                  onClick={() => setConfirmRollback(false)}
                  disabled={rollbackBusy}
                  className="px-2 py-0.5 rounded text-xs border border-zinc-700 text-zinc-300 hover:text-white transition-colors"
                >
                  Cancel
                </button>
              </>
            )}
          </div>
        </div>
      )}
      {rollbackResult && (
        <div className="px-3 py-2 border-b border-sky-900/60 bg-sky-950/30 text-xs text-sky-300">
          Rolled back {rollbackResult.restored_files.length} file(s) to previous contents.
        </div>
      )}
      {(applyResult || rollbackResult) && (
        <div className="px-3 py-1.5 border-b border-zinc-800 bg-zinc-900/60 text-xs text-zinc-400">
          This proposal has been applied/rolled back. Send the request again to get a new proposal.
        </div>
      )}

      {/* Body: Changed File Tree + Unified Diff */}
      <div className="grid grid-cols-1 md:grid-cols-[220px_1fr] divide-y md:divide-y-0 md:divide-x divide-zinc-800">
        <div className="p-2 max-h-72 overflow-y-auto bg-[#0d1117]/60">
          <div className="px-1.5 pb-1 text-[10px] font-semibold uppercase tracking-wider text-zinc-500">
            Changed Files
          </div>
          {renderTree(fileTree)}
        </div>

        <div className="max-h-96 overflow-y-auto divide-y divide-zinc-800">
          {proposal.files.map((file) => {
            const isExpanded = expandedFiles[file.path] ?? true;
            return (
              <div key={file.path} className="bg-[#0d1117]/30">
                <button
                  type="button"
                  onClick={() =>
                    setExpandedFiles((prev) => ({ ...prev, [file.path]: !isExpanded }))
                  }
                  className="w-full flex items-center justify-between gap-2 px-3 py-1.5 text-left text-xs hover:bg-zinc-800/40"
                >
                  <span className="flex items-center gap-1.5 min-w-0">
                    {isExpanded ? (
                      <ChevronDown className="w-3.5 h-3.5 text-zinc-400 shrink-0" />
                    ) : (
                      <ChevronRight className="w-3.5 h-3.5 text-zinc-400 shrink-0" />
                    )}
                    <span className="font-mono text-zinc-200 truncate">{file.path}</span>
                    <span
                      className={`px-1.5 py-0.5 rounded border text-[10px] uppercase ${statusBadgeClass(
                        file.status
                      )}`}
                    >
                      {file.status}
                    </span>
                  </span>
                  <span className="font-mono text-[11px] shrink-0">
                    <span className="text-emerald-400 mr-1.5">+{file.additions}</span>
                    <span className="text-rose-400">-{file.removals}</span>
                  </span>
                </button>

                {isExpanded && (
                  <div className="divide-y divide-zinc-800/70 border-t border-zinc-800/70">
                    {file.hunks.map((hunk: DiffHunk) => {
                      const decision = decisions[hunk.hunk_id] ?? "keep";
                      const isKept = decision === "keep";
                      return (
                        <div key={hunk.hunk_id} className={isKept ? "" : "opacity-60"}>
                          <div className="flex items-center justify-between gap-2 px-3 py-1 bg-zinc-900/60 text-[11px]">
                            <span className="font-mono text-zinc-400 truncate">
                              {hunk.hunk_id}
                            </span>
                            <div className="flex items-center gap-1 shrink-0">
                              <button
                                type="button"
                                disabled={Boolean(applyResult || rollbackResult)}
                                onClick={() => toggleHunk(hunk.hunk_id, "keep")}
                                className={`inline-flex items-center gap-1 px-2 py-0.5 rounded text-[11px] border transition-colors ${
                                  isKept
                                    ? "border-emerald-700 bg-emerald-950/60 text-emerald-300"
                                    : "border-zinc-700 text-zinc-400 hover:text-zinc-200"
                                } ${applyResult || rollbackResult ? "opacity-50 cursor-not-allowed" : ""}`}
                              >
                                <Check className="w-3 h-3" />
                                <span>Keep</span>
                              </button>
                              <button
                                type="button"
                                disabled={Boolean(applyResult || rollbackResult)}
                                onClick={() => toggleHunk(hunk.hunk_id, "discard")}
                                className={`inline-flex items-center gap-1 px-2 py-0.5 rounded text-[11px] border transition-colors ${
                                  !isKept
                                    ? "border-rose-700 bg-rose-950/60 text-rose-300"
                                    : "border-zinc-700 text-zinc-400 hover:text-zinc-200"
                                } ${applyResult || rollbackResult ? "opacity-50 cursor-not-allowed" : ""}`}
                              >
                                <X className="w-3 h-3" />
                                <span>Discard</span>
                              </button>
                            </div>
                          </div>

                          <div className="overflow-x-auto font-mono text-[11px] leading-5">
                            {hunk.lines.map((line, idx) => {
                              const isAdd = line.startsWith("+") && !line.startsWith("+++");
                              const isRem = line.startsWith("-") && !line.startsWith("---");
                              const isHdr = line.startsWith("@@");
                              const rowClass = isAdd
                                ? "bg-emerald-950/45 text-emerald-200"
                                : isRem
                                ? "bg-rose-950/45 text-rose-200"
                                : isHdr
                                ? "bg-zinc-900/50 text-sky-300/80"
                                : "text-zinc-300";
                              return (
                                <div
                                  key={idx}
                                  className={`px-3 whitespace-pre ${rowClass}`}
                                >
                                  {line || " "}
                                </div>
                              );
                            })}
                          </div>
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
};
