from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import json
import shlex
import uuid
from typing import Callable, List, Literal, Optional

from sqlalchemy import update
from sqlalchemy.orm import Session

from backend.app.database.connection import SessionLocal
from backend.app.database.models import CommandApproval


ApprovalStatus = Literal[
    "pending",
    "approved",
    "rejected",
    "executed",
    "failed",
    "expired",
]


class CommandApprovalError(Exception):
    """Raised when command approval creation, transition, or consumption fails."""


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def detect_npm_install(argv: List[str]) -> tuple[bool, List[str]]:
    """Return (is_npm_install, package_args) for npm/yarn/pnpm install commands."""
    if not argv:
        return False, []
    exe = argv[0].lower()
    if exe.endswith(".cmd") or exe.endswith(".exe"):
        exe = exe.rsplit(".", 1)[0]
    if exe not in {"npm", "pnpm", "yarn"}:
        return False, []
    sub = argv[1].lower() if len(argv) > 1 else ""
    if exe == "npm" and sub in {"install", "i", "ci", "add"}:
        pkgs = [a for a in argv[2:] if not a.startswith("-")]
        return True, pkgs
    if exe in {"pnpm", "yarn"} and sub in {"install", "add", "i"}:
        pkgs = [a for a in argv[2:] if not a.startswith("-")]
        return True, pkgs
    return False, []


@dataclass
class CommandApprovalRecord:
    approval_id: str
    owner_id: str
    workspace_token: str
    workspace_root: str
    command: str
    argv: List[str]
    working_directory: str
    category: str
    npm_packages: List[str]
    status: ApprovalStatus = "pending"
    created_at: Optional[datetime] = None
    expires_at: Optional[datetime] = None
    approved_at: Optional[datetime] = None
    consumed_at: Optional[datetime] = None
    session_id: Optional[str] = None
    exit_code: Optional[int] = None
    output: str = ""
    error: Optional[str] = None


def _row_to_record(row: CommandApproval) -> CommandApprovalRecord:
    return CommandApprovalRecord(
        approval_id=row.approval_id,
        owner_id=row.owner_id,
        workspace_token=row.workspace_token,
        workspace_root=row.workspace_root,
        command=row.command,
        argv=json.loads(row.argv_json),
        working_directory=row.working_directory,
        category=row.category,
        npm_packages=json.loads(row.npm_packages_json),
        status=row.status,  # type: ignore[arg-type]
        created_at=_as_utc(row.created_at),
        expires_at=_as_utc(row.expires_at),
        approved_at=_as_utc(row.approved_at) if row.approved_at else None,
        consumed_at=_as_utc(row.consumed_at) if row.consumed_at else None,
    )


class CommandApprovalManager:
    """Database-backed, cross-process atomic single-use command approval gate."""

    def __init__(
        self,
        ttl_seconds: int = 600,
        session_factory: Callable[[], Session] = SessionLocal,
    ) -> None:
        self._ttl = ttl_seconds
        self._session_factory = session_factory

    def create_approval(
        self,
        owner_id: str,
        workspace_token: str,
        workspace_root: str,
        command: str,
        working_directory: str,
        validate_fn: Callable[[str, str], List[str]],
    ) -> CommandApprovalRecord:
        normalized = command.strip()
        if not normalized:
            raise CommandApprovalError("Command cannot be empty.")
        argv = validate_fn(normalized, working_directory)
        is_npm, npm_pkgs = detect_npm_install(argv)
        category = "npm_install" if is_npm else "shell"
        now = _utcnow()
        expires_at = now + timedelta(seconds=self._ttl)
        row = CommandApproval(
            approval_id=str(uuid.uuid4()),
            owner_id=owner_id,
            workspace_token=workspace_token,
            workspace_root=workspace_root,
            command=normalized,
            argv_json=json.dumps(argv),
            working_directory=working_directory,
            category=category,
            npm_packages_json=json.dumps(npm_pkgs),
            status="pending",
            created_at=now,
            expires_at=expires_at,
        )
        with self._session_factory() as db:
            db.add(row)
            db.commit()
            db.refresh(row)
            return _row_to_record(row)

    def get_approval(self, approval_id: str, owner_id: str) -> CommandApprovalRecord:
        now = _utcnow()
        with self._session_factory() as db:
            row = (
                db.query(CommandApproval)
                .filter(
                    CommandApproval.approval_id == approval_id,
                    CommandApproval.owner_id == owner_id,
                )
                .first()
            )
            if row is None:
                raise CommandApprovalError("Approval request not found.")
            if row.status in {"pending", "approved"} and _as_utc(row.expires_at) <= now:
                row.status = "expired"
                db.commit()
                db.refresh(row)
            return _row_to_record(row)

    def approve(self, approval_id: str, owner_id: str) -> CommandApprovalRecord:
        now = _utcnow()
        with self._session_factory() as db:
            stmt = (
                update(CommandApproval)
                .where(
                    CommandApproval.approval_id == approval_id,
                    CommandApproval.owner_id == owner_id,
                    CommandApproval.status == "pending",
                    CommandApproval.expires_at > now,
                )
                .values(status="approved", approved_at=now)
            )
            res = db.execute(stmt)
            if res.rowcount != 1:
                db.rollback()
                row = (
                    db.query(CommandApproval)
                    .filter(
                        CommandApproval.approval_id == approval_id,
                        CommandApproval.owner_id == owner_id,
                    )
                    .first()
                )
                if row is None:
                    raise CommandApprovalError("Approval request not found.")
                if _as_utc(row.expires_at) <= now:
                    if row.status in {"pending", "approved"}:
                        row.status = "expired"
                        db.commit()
                    raise CommandApprovalError("Approval request has expired.")
                raise CommandApprovalError(f"Cannot approve request in '{row.status}' state.")
            db.commit()
            row = (
                db.query(CommandApproval)
                .filter(CommandApproval.approval_id == approval_id)
                .one()
            )
            return _row_to_record(row)

    def reject(self, approval_id: str, owner_id: str) -> CommandApprovalRecord:
        now = _utcnow()
        with self._session_factory() as db:
            stmt = (
                update(CommandApproval)
                .where(
                    CommandApproval.approval_id == approval_id,
                    CommandApproval.owner_id == owner_id,
                    CommandApproval.status == "pending",
                    CommandApproval.expires_at > now,
                )
                .values(status="rejected")
            )
            res = db.execute(stmt)
            if res.rowcount != 1:
                db.rollback()
                row = (
                    db.query(CommandApproval)
                    .filter(
                        CommandApproval.approval_id == approval_id,
                        CommandApproval.owner_id == owner_id,
                    )
                    .first()
                )
                if row is None:
                    raise CommandApprovalError("Approval request not found.")
                if _as_utc(row.expires_at) <= now:
                    if row.status in {"pending", "approved"}:
                        row.status = "expired"
                        db.commit()
                    raise CommandApprovalError("Approval request has expired.")
                raise CommandApprovalError(f"Cannot reject request in '{row.status}' state.")
            db.commit()
            row = (
                db.query(CommandApproval)
                .filter(CommandApproval.approval_id == approval_id)
                .one()
            )
            return _row_to_record(row)

    def consume_for_execution(
        self,
        approval_id: str,
        owner_id: str,
        workspace_root: str,
        command: str,
        working_directory: str,
    ) -> CommandApprovalRecord:
        normalized = command.strip()
        try:
            argv = shlex.split(normalized, posix=False)
        except ValueError as exc:
            raise CommandApprovalError(f"Invalid command syntax: {exc}") from exc
        argv_json = json.dumps(argv)
        now = _utcnow()

        with self._session_factory() as db:
            stmt = (
                update(CommandApproval)
                .where(
                    CommandApproval.approval_id == approval_id,
                    CommandApproval.owner_id == owner_id,
                    CommandApproval.status == "approved",
                    CommandApproval.expires_at > now,
                    CommandApproval.workspace_root == workspace_root,
                    CommandApproval.working_directory == working_directory,
                    CommandApproval.command == normalized,
                    CommandApproval.argv_json == argv_json,
                )
                .values(status="executed", consumed_at=now)
            )
            res = db.execute(stmt)
            if res.rowcount != 1:
                db.rollback()
                row = (
                    db.query(CommandApproval)
                    .filter(
                        CommandApproval.approval_id == approval_id,
                        CommandApproval.owner_id == owner_id,
                    )
                    .first()
                )
                if row is None:
                    raise CommandApprovalError("Approval request not found.")
                if _as_utc(row.expires_at) <= now:
                    if row.status in {"pending", "approved"}:
                        row.status = "expired"
                        db.commit()
                    raise CommandApprovalError("Approval request has expired.")
                if row.status != "approved":
                    raise CommandApprovalError(
                        f"Command is not approved for execution (status: '{row.status}')."
                    )
                if row.workspace_root != workspace_root:
                    raise CommandApprovalError("Workspace mismatch for approval.")
                if row.working_directory != working_directory:
                    raise CommandApprovalError("Working directory mismatch for approval.")
                if row.command != normalized:
                    raise CommandApprovalError("Command mismatch for approval.")
                raise CommandApprovalError("Command arguments mismatch for approval.")
            db.commit()
            row = (
                db.query(CommandApproval)
                .filter(CommandApproval.approval_id == approval_id)
                .one()
            )
            return _row_to_record(row)
