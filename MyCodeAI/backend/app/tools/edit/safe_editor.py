import difflib
import hashlib
import os
from pathlib import Path
import tempfile
from typing import Any, Dict, List, Optional, Tuple

from pydantic import BaseModel, ConfigDict, field_validator, model_validator

from backend.app.projects.manager import ProjectManager
from backend.app.security.path_validator import PathValidationError, PathValidator


class StaleFileError(Exception):
    """Raised when the target file changed since the proposal was created."""


# Centralized targeted-patch limits (MAX_PATCH_TOTAL_CHARS counts both original_text and replacement_text)
MAX_PATCH_FILES_PER_PROPOSAL = 5
MAX_PATCH_OPS_PER_FILE = 5
MAX_PATCH_ORIGINAL_CHARS = 2000
MAX_PATCH_REPLACEMENT_CHARS = 2000
MAX_PATCH_TOTAL_CHARS = 8000


class LineRangePatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start_line: Optional[int] = None
    original_text: str
    replacement_text: str

    @field_validator("start_line", mode="before")
    @classmethod
    def _validate_start_line(cls, v: Any) -> Optional[int]:
        if v is None:
            return None
        if isinstance(v, bool) or not isinstance(v, int) or v < 1:
            raise ValueError("start_line must be a positive integer.")
        return v

    @field_validator("original_text")
    @classmethod
    def _validate_original_text(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("original_text must not be empty or whitespace-only.")
        if len(v) > MAX_PATCH_ORIGINAL_CHARS:
            raise ValueError(f"original_text exceeds {MAX_PATCH_ORIGINAL_CHARS} chars.")
        return v

    @field_validator("replacement_text")
    @classmethod
    def _validate_replacement_text(cls, v: str) -> str:
        if len(v) > MAX_PATCH_REPLACEMENT_CHARS:
            raise ValueError(f"replacement_text exceeds {MAX_PATCH_REPLACEMENT_CHARS} chars.")
        return v


class FileChangeInput(BaseModel):
    path: str
    proposed_content: Optional[str] = None
    patches: Optional[List[LineRangePatch]] = None
    summary: str = ""

    @model_validator(mode="after")
    def _validate_edit_mode(self) -> "FileChangeInput":
        has_full = self.proposed_content is not None
        has_patches = self.patches is not None
        if has_full == has_patches:
            raise ValueError("Provide exactly one of 'proposed_content' or 'patches'.")
        if has_patches:
            if not self.patches:
                raise ValueError("patches must contain at least one operation.")
            if len(self.patches) > MAX_PATCH_OPS_PER_FILE:
                raise ValueError(f"At most {MAX_PATCH_OPS_PER_FILE} patch operations per file are allowed.")
        return self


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


def _synthesize_patched_content(original_content: str, patches: List[LineRangePatch]) -> str:
    """Resolve line-range patches against original_content in memory without altering untouched lines."""
    orig_lines = original_content.splitlines(keepends=True)
    orig_bodies = [ln.rstrip("\r\n") for ln in orig_lines]

    resolved: List[Tuple[int, int, List[str]]] = []
    for p in patches:
        p_orig_lines = p.original_text.splitlines()
        if not p_orig_lines:
            raise DiffProposalError("Patch original_text must contain at least one line.")
        span = len(p_orig_lines)

        if p.start_line is not None:
            idx = p.start_line - 1
            if idx < 0 or idx + span > len(orig_bodies) or orig_bodies[idx : idx + span] != p_orig_lines:
                raise DiffProposalError(f"Patch original_text did not match at start_line {p.start_line}.")
            match_idx = idx
        else:
            matches = [
                i for i in range(0, len(orig_bodies) - span + 1)
                if orig_bodies[i : i + span] == p_orig_lines
            ]
            if not matches:
                raise DiffProposalError("Patch original_text not found in target file.")
            if len(matches) > 1:
                raise DiffProposalError("Patch original_text matched multiple locations; specify start_line.")
            match_idx = matches[0]

        # Preserve line terminator style of the target region
        region_eol = "\r\n" if any(orig_lines[i].endswith("\r\n") for i in range(match_idx, match_idx + span)) else "\n"
        if p.replacement_text == "":
            rep_lines: List[str] = []
        else:
            rep_bodies = p.replacement_text.splitlines()
            last_had_eol = orig_lines[match_idx + span - 1].endswith(("\n", "\r\n"))
            rep_lines = [
                b + (region_eol if (j < len(rep_bodies) - 1 or last_had_eol) else "")
                for j, b in enumerate(rep_bodies)
            ]
        resolved.append((match_idx, match_idx + span, rep_lines))

    resolved.sort(key=lambda item: (item[0], item[1]))
    for i in range(1, len(resolved)):
        if resolved[i - 1][1] > resolved[i][0]:
            raise DiffProposalError("Overlapping or duplicate patch ranges are not allowed.")

    out_parts: List[str] = []
    cursor = 0
    for start_idx, end_idx, rep_lines in resolved:
        out_parts.extend(orig_lines[cursor:start_idx])
        out_parts.extend(rep_lines)
        cursor = end_idx
    out_parts.extend(orig_lines[cursor:])
    return "".join(out_parts)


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
        patch_files = [c for c in changes if c.patches is not None]
        if len(patch_files) > MAX_PATCH_FILES_PER_PROPOSAL:
            raise DiffProposalError(f"At most {MAX_PATCH_FILES_PER_PROPOSAL} patched files per proposal are allowed.")
        total_patch_chars = sum(
            len(p.original_text) + len(p.replacement_text)
            for c in patch_files
            for p in (c.patches or [])
        )
        if total_patch_chars > MAX_PATCH_TOTAL_CHARS:
            raise DiffProposalError(f"Total patch characters exceed {MAX_PATCH_TOTAL_CHARS}.")
        validator = PathValidator(workspace_root)
        file_diffs: List[FileDiffProposal] = []
        total_add = 0
        total_rem = 0

        for change in changes:
            if _is_sensitive_rel_path(change.path):
                raise DiffProposalError(f"Sensitive file cannot be modified: {change.path}")
            target = validator.validate_file(change.path)
            original_text = target.read_text(encoding="utf-8") if target.exists() else ""
            proposed_content_str = (
                _synthesize_patched_content(original_text, change.patches)
                if change.patches is not None
                else (change.proposed_content or "")
            )
            orig_lines = original_text.splitlines(keepends=True)
            prop_lines = proposed_content_str.splitlines(keepends=True)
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
                    proposed_hash=_sha256_text(proposed_content_str),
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
