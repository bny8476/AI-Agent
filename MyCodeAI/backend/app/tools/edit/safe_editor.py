import difflib
import hashlib
import os
from pathlib import Path
import tempfile
from typing import List

from pydantic import BaseModel

from backend.app.projects.manager import ProjectManager
from backend.app.security.path_validator import PathValidationError, PathValidator


class StaleFileError(Exception):
    """Raised when the target file changed since the proposal was created."""


class FileChangeInput(BaseModel):
    path: str
    proposed_content: str
    summary: str = ""


class FileChangeProposal(BaseModel):
    project_id: str
    path: str
    original_hash: str
    proposed_content: str
    summary: str
    diff: str


class ApplyChangeInput(BaseModel):
    path: str
    original_hash: str
    proposed_content: str


class ApplyResult(BaseModel):
    applied: List[str]
    failed: List[str]


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def propose_file_changes(
    project_id: str,
    changes: List[FileChangeInput],
    owner_id: str,
    manager: ProjectManager | None = None,
) -> List[FileChangeProposal]:
    pm = manager or ProjectManager()
    project = pm.get_project(project_id, owner_id=owner_id)
    validator = PathValidator(project.workspace_path)

    proposals: List[FileChangeProposal] = []
    for ch in changes:
        target = validator.validate_file(ch.path)
        original = target.read_text(encoding="utf-8")
        diff_lines = difflib.unified_diff(
            original.splitlines(keepends=True),
            ch.proposed_content.splitlines(keepends=True),
            fromfile=f"a/{ch.path}",
            tofile=f"b/{ch.path}",
        )
        proposals.append(
            FileChangeProposal(
                project_id=project_id,
                path=ch.path,
                original_hash=_sha256(original),
                proposed_content=ch.proposed_content,
                summary=ch.summary or f"Update {ch.path}",
                diff="".join(diff_lines),
            )
        )
    return proposals


def apply_file_changes(
    project_id: str,
    changes: List[ApplyChangeInput],
    owner_id: str,
    manager: ProjectManager | None = None,
) -> ApplyResult:
    pm = manager or ProjectManager()
    project = pm.get_project(project_id, owner_id=owner_id)
    validator = PathValidator(project.workspace_path)

    applied: List[str] = []
    failed: List[str] = []

    for ch in changes:
        try:
            target = validator.validate_file(ch.path)
            current = target.read_text(encoding="utf-8")
            if _sha256(current) != ch.original_hash:
                raise StaleFileError(
                    f"Stale proposal for '{ch.path}': file was modified since proposal."
                )
            # Atomic write via temp file in same directory
            fd, tmp_name = tempfile.mkstemp(dir=str(target.parent), prefix=".tmp_edit_")
            try:
                with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
                    f.write(ch.proposed_content)
                os.replace(tmp_name, target)
            except Exception:
                if Path(tmp_name).exists():
                    Path(tmp_name).unlink(missing_ok=True)
                raise
            applied.append(ch.path)
        except (PathValidationError, StaleFileError, OSError):
            failed.append(ch.path)

    return ApplyResult(applied=applied, failed=failed)


# --- Phase 35.2: Unified Diff, Hunk-Level Apply & Rollback ---
import hashlib
import secrets
import threading
import time
from dataclasses import dataclass, field
from typing import Dict, Optional, Tuple


_SENSITIVE_NAMES = {".env", "credentials"}


def _is_sensitive_rel_path(rel_path: str) -> bool:
    name = Path(rel_path).name.lower()
    if name == ".env" or name.startswith(".env."):
        return True
    if name.endswith((".pem", ".key", ".db")):
        return True
    if name.startswith("credentials"):
        return True
    return False


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass
class DiffHunk:
    hunk_id: str
    old_start: int
    old_count: int
    new_start: int
    new_count: int
    lines: List[str]
    additions: int
    removals: int


@dataclass
class FileDiffProposal:
    path: str
    original_hash: str
    proposed_hash: str
    unified_diff: str
    hunks: List[DiffHunk]
    additions: int
    removals: int
    original_lines: List[str] = field(repr=False)


@dataclass
class DiffProposalRecord:
    proposal_id: str
    owner_id: str
    workspace_token: str
    workspace_root: str
    files: List[FileDiffProposal]
    total_additions: int
    total_removals: int
    applied: bool = False
    created_at: float = field(default_factory=time.monotonic)


@dataclass
class RollbackSnapshot:
    snapshot_id: str
    proposal_id: str
    owner_id: str
    workspace_root: str
    # rel_path -> (original_content, original_hash, applied_hash)
    files: Dict[str, Tuple[str, str, str]]
    created_at: float = field(default_factory=time.monotonic)


class DiffProposalError(Exception):
    """Raised when diff proposal, approval, or rollback fails."""


class HunkDiffManager:
    """Thread-safe manager for reviewable hunk-level proposals and rollback snapshots."""

    def __init__(self, ttl_seconds: int = 1800) -> None:
        self._ttl = ttl_seconds
        self._proposals: Dict[str, DiffProposalRecord] = {}
        self._snapshots: Dict[str, RollbackSnapshot] = {}
        self._lock = threading.Lock()

    def _cleanup(self) -> None:
        now = time.monotonic()
        expired_p = [k for k, v in self._proposals.items() if now - v.created_at > self._ttl]
        for k in expired_p:
            del self._proposals[k]
        expired_s = [k for k, v in self._snapshots.items() if now - v.created_at > self._ttl]
        for k in expired_s:
            del self._snapshots[k]

    def create_proposal(
        self,
        owner_id: str,
        workspace_token: str,
        workspace_root: str,
        changes: List[FileChangeInput],
    ) -> DiffProposalRecord:
        if not changes:
            raise DiffProposalError("At least one file change is required.")
        validator = PathValidator(workspace_root)
        file_diffs: List[FileDiffProposal] = []
        total_add = 0
        total_rem = 0

        for change in changes:
            if _is_sensitive_rel_path(change.path):
                raise DiffProposalError(f"Sensitive file cannot be modified: {change.path}")
            target = validator.validate_file(change.path)
            original_text = target.read_text(encoding="utf-8") if target.exists() else ""
            orig_lines = original_text.splitlines(keepends=True)
            prop_lines = change.proposed_content.splitlines(keepends=True)
            diff_lines = list(
                difflib.unified_diff(
                    orig_lines,
                    prop_lines,
                    fromfile=f"a/{change.path}",
                    tofile=f"b/{change.path}",
                    lineterm="",
                )
            )
            hunks: List[DiffHunk] = []
            cur_hunk: Optional[DiffHunk] = None
            h_idx = 0
            for line in diff_lines:
                if line.startswith("@@"):
                    if cur_hunk is not None:
                        hunks.append(cur_hunk)
                    h_idx += 1
                    # Parse @@ -a,b +c,d @@
                    parts = line.split(" ")
                    old_part = parts[1][1:].split(",")
                    new_part = parts[2][1:].split(",")
                    cur_hunk = DiffHunk(
                        hunk_id=f"{change.path}::h{h_idx}",
                        old_start=int(old_part[0]),
                        old_count=int(old_part[1]) if len(old_part) > 1 else 1,
                        new_start=int(new_part[0]),
                        new_count=int(new_part[1]) if len(new_part) > 1 else 1,
                        lines=[line],
                        additions=0,
                        removals=0,
                    )
                elif cur_hunk is not None:
                    cur_hunk.lines.append(line)
                    if line.startswith("+") and not line.startswith("+++"):
                        cur_hunk.additions += 1
                    elif line.startswith("-") and not line.startswith("---"):
                        cur_hunk.removals += 1
            if cur_hunk is not None:
                hunks.append(cur_hunk)

            f_add = sum(h.additions for h in hunks)
            f_rem = sum(h.removals for h in hunks)
            total_add += f_add
            total_rem += f_rem
            file_diffs.append(
                FileDiffProposal(
                    path=change.path,
                    original_hash=_sha256_text(original_text),
                    proposed_hash=_sha256_text(change.proposed_content),
                    unified_diff="\n".join(diff_lines),
                    hunks=hunks,
                    additions=f_add,
                    removals=f_rem,
                    original_lines=orig_lines,
                )
            )

        record = DiffProposalRecord(
            proposal_id=secrets.token_urlsafe(16),
            owner_id=owner_id,
            workspace_token=workspace_token,
            workspace_root=str(validator.root),
            files=file_diffs,
            total_additions=total_add,
            total_removals=total_rem,
        )
        with self._lock:
            self._cleanup()
            self._proposals[record.proposal_id] = record
        return record

    def get_proposal(self, proposal_id: str, owner_id: str) -> DiffProposalRecord:
        with self._lock:
            self._cleanup()
            rec = self._proposals.get(proposal_id)
            if not rec or rec.owner_id != owner_id:
                raise DiffProposalError("Diff proposal not found or expired.")
            return rec

    def apply_proposal(
        self,
        proposal_id: str,
        owner_id: str,
        workspace_root: str,
        kept_hunk_ids: List[str],
        approved: bool,
    ) -> Tuple[List[str], str]:
        if not approved:
            raise DiffProposalError("Explicit user approval is required to apply changes.")
        if not kept_hunk_ids:
            raise DiffProposalError("At least one hunk must be kept to apply changes.")

        with self._lock:
            self._cleanup()
            rec = self._proposals.get(proposal_id)
            if not rec or rec.owner_id != owner_id:
                raise DiffProposalError("Diff proposal not found or expired.")
            if rec.applied:
                raise DiffProposalError("Diff proposal has already been applied.")
            if Path(workspace_root).resolve() != Path(rec.workspace_root).resolve():
                raise DiffProposalError("Workspace mismatch for diff proposal.")

            kept_set = set(kept_hunk_ids)
            all_hunk_ids = {h.hunk_id for f in rec.files for h in f.hunks}
            if not kept_set.issubset(all_hunk_ids):
                raise DiffProposalError("Invalid hunk IDs specified.")

            validator = PathValidator(rec.workspace_root)
            planned: List[Tuple[str, Path, bool, str, str, str]] = []

            # Phase A: Validate all targets, check stale hashes, and compute new contents
            for fdiff in rec.files:
                file_kept = [h for h in fdiff.hunks if h.hunk_id in kept_set]
                if not file_kept:
                    continue
                target = validator.validate_file(fdiff.path)
                existed_before = target.exists()
                current_text = target.read_text(encoding="utf-8") if existed_before else ""
                if _sha256_text(current_text) != fdiff.original_hash:
                    raise DiffProposalError(f"Source file modified since proposal: {fdiff.path}")

                orig = list(fdiff.original_lines)
                out_lines: List[str] = []
                cursor = 0
                for hunk in sorted(file_kept, key=lambda h: h.old_start):
                    h_start = max(0, hunk.old_start - 1)
                    out_lines.extend(orig[cursor:h_start])
                    idx = h_start
                    for dline in hunk.lines[1:]:
                        if dline.startswith(" "):
                            if idx < len(orig):
                                out_lines.append(orig[idx])
                                idx += 1
                        elif dline.startswith("-"):
                            idx += 1
                        elif dline.startswith("+"):
                            content_line = dline[1:]
                            if not content_line.endswith("\n"):
                                content_line += "\n"
                            out_lines.append(content_line)
                    cursor = idx
                out_lines.extend(orig[cursor:])
                new_text = "".join(out_lines)
                planned.append(
                    (fdiff.path, target, existed_before, current_text, fdiff.original_hash, new_text)
                )

            # Phase B: Stage all files to temporary files in their target parent directories
            staged: List[Tuple[str, Path, bool, str, str, str, Path]] = []
            try:
                for rel_path, target, existed_before, current_text, orig_hash, new_text in planned:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with tempfile.NamedTemporaryFile(
                        mode="w",
                        encoding="utf-8",
                        dir=str(target.parent),
                        prefix=".mycodeai_stage_",
                        delete=False,
                    ) as tf:
                        tf.write(new_text)
                        tf.flush()
                        tmp_path = Path(tf.name)
                    staged.append(
                        (rel_path, target, existed_before, current_text, orig_hash, new_text, tmp_path)
                    )
            except Exception as exc:
                for item in staged:
                    item[6].unlink(missing_ok=True)
                raise DiffProposalError(f"Failed to stage diff changes: {exc}") from exc

            # Phase C: Commit replacements with automatic compensation on failure
            committed: List[Tuple[str, Path, bool, str]] = []
            snap_files: Dict[str, Tuple[str, str, str]] = {}
            applied_paths: List[str] = []
            try:
                for rel_path, target, existed_before, current_text, orig_hash, new_text, tmp_path in staged:
                    latest_text = target.read_text(encoding="utf-8") if target.exists() else ""
                    if _sha256_text(latest_text) != orig_hash:
                        raise DiffProposalError(f"Source file modified concurrently: {rel_path}")
                    os.replace(tmp_path, target)
                    committed.append((rel_path, target, existed_before, current_text))
                    snap_files[rel_path] = (current_text, orig_hash, _sha256_text(new_text))
                    applied_paths.append(rel_path)
            except Exception as exc:
                for item in staged:
                    item[6].unlink(missing_ok=True)
                restored: List[str] = []
                failed_restore: List[str] = []
                for rel_path, target, existed_before, orig_text in reversed(committed):
                    r_tmp: Optional[Path] = None
                    try:
                        if existed_before:
                            with tempfile.NamedTemporaryFile(
                                mode="w",
                                encoding="utf-8",
                                dir=str(target.parent),
                                prefix=".mycodeai_restore_",
                                delete=False,
                            ) as rf:
                                rf.write(orig_text)
                                rf.flush()
                                r_tmp = Path(rf.name)
                            os.replace(r_tmp, target)
                            r_tmp = None
                        else:
                            target.unlink(missing_ok=True)
                        restored.append(rel_path)
                    except Exception:
                        if r_tmp is not None:
                            try:
                                r_tmp.unlink(missing_ok=True)
                            except OSError:
                                pass
                        failed_restore.append(rel_path)
                if failed_restore:
                    raise DiffProposalError(
                        f"Batch apply failed ({exc}); incomplete recovery: "
                        f"restored={restored}, failed={failed_restore}"
                    ) from exc
                raise DiffProposalError(
                    f"Batch apply failed ({exc}); restored={restored}"
                ) from exc

            rec.applied = True
            snap = RollbackSnapshot(
                snapshot_id=secrets.token_urlsafe(16),
                proposal_id=rec.proposal_id,
                owner_id=owner_id,
                workspace_root=rec.workspace_root,
                files=snap_files,
            )
            self._snapshots[snap.snapshot_id] = snap
            return applied_paths, snap.snapshot_id

    def rollback_snapshot(
        self, snapshot_id: str, owner_id: str, workspace_root: str
    ) -> List[str]:
        with self._lock:
            self._cleanup()
            snap = self._snapshots.get(snapshot_id)
            if not snap or snap.owner_id != owner_id:
                raise DiffProposalError("Rollback snapshot not found or expired.")
            if Path(workspace_root).resolve() != Path(snap.workspace_root).resolve():
                raise DiffProposalError("Workspace mismatch for rollback.")

            validator = PathValidator(snap.workspace_root)
            for rel_path, (_, _, applied_hash) in snap.files.items():
                target = validator.validate_file(rel_path)
                current_text = target.read_text(encoding="utf-8")
                if _sha256_text(current_text) != applied_hash:
                    raise DiffProposalError(
                        f"Rollback conflict: {rel_path} was modified after application."
                    )

            restored: List[str] = []
            for rel_path, (orig_text, _, _) in snap.files.items():
                target = validator.validate_file(rel_path)
                target.write_text(orig_text, encoding="utf-8")
                restored.append(rel_path)

            del self._snapshots[snapshot_id]
            return restored
