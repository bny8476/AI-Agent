import React, { useState } from "react";
import { Check, Play, Terminal, X } from "lucide-react";
import {
  CommandApprovalRecord,
  approveCommand,
  executeApprovedCommand,
  rejectCommand,
} from "../../services/terminal";

interface CodexCommandApprovalProps {
  record: CommandApprovalRecord;
  workspaceLabel?: string | null;
  onUpdated?: (record: CommandApprovalRecord) => void;
  onDismiss?: () => void;
}

function statusBadge(status: CommandApprovalRecord["status"], executing: boolean): {
  label: string;
  cls: string;
} {
  if (executing) return { label: "Executing", cls: "border-sky-800/70 text-sky-300 bg-sky-950/40" };
  switch (status) {
    case "pending":
      return { label: "Awaiting Approval", cls: "border-zinc-700 text-zinc-300 bg-zinc-900" };
    case "approved":
      return { label: "Approved", cls: "border-emerald-800/70 text-emerald-300 bg-emerald-950/40" };
    case "executed":
      return { label: "Completed", cls: "border-emerald-800/70 text-emerald-300 bg-emerald-950/40" };
    case "rejected":
      return { label: "Rejected", cls: "border-rose-800/70 text-rose-300 bg-rose-950/40" };
    case "expired":
      return { label: "Expired", cls: "border-rose-800/70 text-rose-300 bg-rose-950/40" };
    case "failed":
      return { label: "Failed", cls: "border-rose-800/70 text-rose-300 bg-rose-950/40" };
  }
}

export const CodexCommandApproval: React.FC<CodexCommandApprovalProps> = ({
  record,
  workspaceLabel,
  onUpdated,
  onDismiss,
}) => {
  const [busy, setBusy] = useState(false);
  const [executing, setExecuting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const badge = statusBadge(record.status, executing);

  const handleApprove = async () => {
    if (busy || record.status !== "pending") return;
    setBusy(true);
    setError(null);
    try {
      const updated = await approveCommand(record.approval_id);
      onUpdated?.(updated);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to approve command");
    } finally {
      setBusy(false);
    }
  };

  const handleReject = async () => {
    if (busy || record.status !== "pending") return;
    setBusy(true);
    setError(null);
    try {
      const updated = await rejectCommand(record.approval_id);
      onUpdated?.(updated);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to reject command");
    } finally {
      setBusy(false);
    }
  };

  const handleExecute = async () => {
    if (busy || executing || record.status !== "approved") return;
    setExecuting(true);
    setError(null);
    try {
      const updated = await executeApprovedCommand(
        record.approval_id,
        record.workspace_token,
        record.command,
        record.session_id ?? undefined
      );
      onUpdated?.(updated);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Command execution failed");
    } finally {
      setExecuting(false);
    }
  };

  return (
    <div className="rounded-md border border-zinc-800 bg-[#161b22] text-zinc-200 overflow-hidden">
      <div className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 border-b border-zinc-800 bg-[#0d1117]">
        <div className="flex items-center gap-2 text-xs">
          <Terminal className="w-3.5 h-3.5 text-zinc-400" />
          <span className="font-medium text-zinc-100">
            {record.category === "npm_install" ? "Package Installation Approval" : "Command Approval"}
          </span>
          <span className={`px-1.5 py-0.5 rounded border text-[10px] ${badge.cls}`}>
            {badge.label}
          </span>
        </div>
        {onDismiss && (
          <button
            type="button"
            onClick={onDismiss}
            className="p-1 text-zinc-400 hover:text-zinc-200"
            aria-label="Dismiss command approval"
          >
            <X className="w-3.5 h-3.5" />
          </button>
        )}
      </div>

      <div className="p-3 space-y-2 text-xs">
        <div className="font-mono text-[11px] bg-[#0d1117] border border-zinc-800 rounded px-2.5 py-1.5 text-zinc-100 overflow-x-auto whitespace-pre">
          {record.command}
        </div>

        <div className="flex flex-wrap gap-x-4 gap-y-1 text-[11px] text-zinc-400">
          {workspaceLabel && (
            <span>
              Workspace: <span className="text-zinc-300">{workspaceLabel}</span>
            </span>
          )}
          <span>
            Directory: <span className="font-mono text-zinc-300">{record.working_directory}</span>
          </span>
          <span>
            Category: <span className="text-zinc-300">{record.category}</span>
          </span>
        </div>

        {record.category === "npm_install" && record.npm_packages.length > 0 && (
          <div className="text-[11px] text-zinc-300">
            Packages:{" "}
            <span className="font-mono text-sky-300">{record.npm_packages.join(", ")}</span>
          </div>
        )}

        {error && (
          <div className="rounded border border-rose-900/60 bg-rose-950/30 px-2.5 py-1.5 text-[11px] text-rose-300">
            {error}
          </div>
        )}

        {record.status === "pending" && (
          <div className="flex items-center gap-2 pt-1">
            <button
              type="button"
              disabled={busy}
              onClick={handleApprove}
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded text-xs font-medium bg-emerald-700 hover:bg-emerald-600 disabled:opacity-40 text-white"
            >
              <Check className="w-3 h-3" />
              <span>Approve</span>
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={handleReject}
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded text-xs font-medium border border-zinc-700 bg-zinc-800 hover:bg-zinc-700 disabled:opacity-40 text-zinc-200"
            >
              <X className="w-3 h-3" />
              <span>Reject</span>
            </button>
          </div>
        )}

        {record.status === "approved" && (
          <div className="flex items-center gap-2 pt-1">
            <button
              type="button"
              disabled={executing}
              onClick={handleExecute}
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded text-xs font-medium bg-sky-700 hover:bg-sky-600 disabled:opacity-40 text-white"
            >
              <Play className="w-3 h-3" />
              <span>{executing ? "Executing..." : "Run Approved Command"}</span>
            </button>
          </div>
        )}

        {(record.output || record.exit_code !== null && record.exit_code !== undefined) && (
          <div className="space-y-1 pt-1">
            {record.exit_code !== null && record.exit_code !== undefined && (
              <div className="text-[11px] text-zinc-400">
                Exit code: <span className="font-mono text-zinc-200">{record.exit_code}</span>
              </div>
            )}
            {record.output && (
              <pre className="font-mono text-[11px] bg-[#0d1117] border border-zinc-800 rounded p-2 max-h-40 overflow-auto text-zinc-300">
                {record.output}
              </pre>
            )}
          </div>
        )}
      </div>
    </div>
  );
};
