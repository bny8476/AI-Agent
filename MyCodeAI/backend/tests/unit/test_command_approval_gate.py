import multiprocessing
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.database.models import Base
from backend.app.terminal.approval_manager import (
    CommandApprovalError,
    CommandApprovalManager,
)
from backend.app.terminal.session_manager import TerminalSecurityError, TerminalSessionManager


def test_command_approval_lifecycle_and_security_checks():
    term_mgr = TerminalSessionManager()
    app_mgr = CommandApprovalManager(ttl_seconds=60)

    with tempfile.TemporaryDirectory() as tmp1, tempfile.TemporaryDirectory() as tmp2:
        ws1 = str(Path(tmp1).resolve())
        ws2 = str(Path(tmp2).resolve())

        # 1. Create approval request
        rec = app_mgr.create_approval(
            owner_id="u-alice",
            workspace_token="tok-1",
            workspace_root=ws1,
            command="git status",
            working_directory=ws1,
            validate_fn=term_mgr._validate_command,
        )
        assert rec.status == "pending"

        # 13. Execution without approval (still pending)
        with pytest.raises(CommandApprovalError):
            app_mgr.consume_for_execution(rec.approval_id, "u-alice", ws1, "git status", ws1)

        # 6. Unauthorized user cannot approve
        with pytest.raises(CommandApprovalError):
            app_mgr.approve(rec.approval_id, "u-bob")

        # 2. Approve pending request
        approved = app_mgr.approve(rec.approval_id, "u-alice")
        assert approved.status == "approved"

        # 5. Unknown approval ID
        with pytest.raises(CommandApprovalError):
            app_mgr.consume_for_execution("unknown-id", "u-alice", ws1, "git status", ws1)

        # 7. Workspace ownership mismatch
        with pytest.raises(CommandApprovalError):
            app_mgr.consume_for_execution(rec.approval_id, "u-alice", ws2, "git status", ws1)

        # 8. Command mismatch
        with pytest.raises(CommandApprovalError):
            app_mgr.consume_for_execution(rec.approval_id, "u-alice", ws1, "pytest", ws1)

        # 9. Argument mismatch
        with pytest.raises(CommandApprovalError):
            app_mgr.consume_for_execution(rec.approval_id, "u-alice", ws1, "git diff", ws1)

        # 10. Working-directory mismatch
        with pytest.raises(CommandApprovalError):
            app_mgr.consume_for_execution(rec.approval_id, "u-alice", ws1, "git status", ws2)

        # Valid single-use consumption
        consumed = app_mgr.consume_for_execution(rec.approval_id, "u-alice", ws1, "git status", ws1)
        assert consumed.status == "executed"

        # 11 & 14. Repeated execution / replay rejected
        with pytest.raises(CommandApprovalError):
            app_mgr.consume_for_execution(rec.approval_id, "u-alice", ws1, "git status", ws1)


def test_command_approval_reject_expire_and_concurrency():
    term_mgr = TerminalSessionManager()
    app_mgr = CommandApprovalManager(ttl_seconds=1)

    with tempfile.TemporaryDirectory() as tmp:
        ws = str(Path(tmp).resolve())

        # 3 & 15. Reject pending request -> cannot execute
        rec_rej = app_mgr.create_approval(
            "u-alice", "tok", ws, "git status", ws, term_mgr._validate_command
        )
        rejected = app_mgr.reject(rec_rej.approval_id, "u-alice")
        assert rejected.status == "rejected"
        with pytest.raises(CommandApprovalError):
            app_mgr.consume_for_execution(rec_rej.approval_id, "u-alice", ws, "git status", ws)

        # 4. Expired approval
        rec_exp = app_mgr.create_approval(
            "u-alice", "tok", ws, "git status", ws, term_mgr._validate_command
        )
        time.sleep(1.1)
        with pytest.raises(CommandApprovalError):
            app_mgr.approve(rec_exp.approval_id, "u-alice")

        # 12. Concurrent execution attempts -> only one succeeds
        app_mgr_long = CommandApprovalManager(ttl_seconds=60)
        rec_conc = app_mgr_long.create_approval(
            "u-alice", "tok", ws, "git status", ws, term_mgr._validate_command
        )
        app_mgr_long.approve(rec_conc.approval_id, "u-alice")

        def try_consume(_: int) -> bool:
            try:
                app_mgr_long.consume_for_execution(rec_conc.approval_id, "u-alice", ws, "git status", ws)
                return True
            except CommandApprovalError:
                return False

        with ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(try_consume, range(6)))
        assert results.count(True) == 1
        assert results.count(False) == 5


def test_npm_install_approval_rules():
    term_mgr = TerminalSessionManager()
    app_mgr = CommandApprovalManager(ttl_seconds=60)

    with tempfile.TemporaryDirectory() as tmp:
        ws = str(Path(tmp).resolve())

        # 1 & 2. npm install requires approval & preserves package names
        rec = app_mgr.create_approval(
            "u-alice", "tok", ws, "npm install lodash", ws, term_mgr._validate_command
        )
        assert rec.status == "pending"
        assert rec.category == "npm_install"
        assert rec.npm_packages == ["lodash"]

        # 3. Modified package arguments invalidate approval
        app_mgr.approve(rec.approval_id, "u-alice")
        with pytest.raises(CommandApprovalError):
            app_mgr.consume_for_execution(
                rec.approval_id, "u-alice", ws, "npm install axios", ws
            )

        # 4. Normal command approval cannot authorize npm install
        rec_norm = app_mgr.create_approval(
            "u-alice", "tok", ws, "npm test", ws, term_mgr._validate_command
        )
        assert rec_norm.category == "shell"
        app_mgr.approve(rec_norm.approval_id, "u-alice")
        with pytest.raises(CommandApprovalError):
            app_mgr.consume_for_execution(
                rec_norm.approval_id, "u-alice", ws, "npm install lodash", ws
            )

        # 5. Unsafe shell metacharacters still rejected
        with pytest.raises(TerminalSecurityError):
            app_mgr.create_approval(
                "u-alice", "tok", ws, "npm install lodash && rm -rf /", ws, term_mgr._validate_command
            )


def test_command_approval_persistence_and_cross_manager_concurrency():
    term_mgr = TerminalSessionManager()
    with tempfile.TemporaryDirectory() as tmp:
        db_path = Path(tmp) / "approvals_test.db"
        engine1 = create_engine(f"sqlite:///{db_path}", connect_args={"check_same_thread": False})
        engine2 = create_engine(f"sqlite:///{db_path}", connect_args={"check_same_thread": False})
        Base.metadata.create_all(bind=engine1)
        sf1 = sessionmaker(autocommit=False, autoflush=False, bind=engine1)
        sf2 = sessionmaker(autocommit=False, autoflush=False, bind=engine2)

        mgr1 = CommandApprovalManager(ttl_seconds=60, session_factory=sf1)
        mgr2 = CommandApprovalManager(ttl_seconds=60, session_factory=sf2)
        ws = str(Path(tmp).resolve())

        # 1-3. Pending approval survives independent manager/session recreation
        rec = mgr1.create_approval("u-alice", "tok-p", ws, "git status", ws, term_mgr._validate_command)
        loaded = mgr2.get_approval(rec.approval_id, "u-alice")
        assert loaded.status == "pending"
        assert loaded.workspace_root == ws
        assert loaded.owner_id == "u-alice"

        # Approve via mgr1, then race two independent managers with a Barrier
        mgr1.approve(rec.approval_id, "u-alice")
        barrier = threading.Barrier(2)

        def race_consume(mgr: CommandApprovalManager) -> bool:
            barrier.wait()
            try:
                mgr.consume_for_execution(rec.approval_id, "u-alice", ws, "git status", ws)
                return True
            except CommandApprovalError:
                return False

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(race_consume, [mgr1, mgr2]))

        assert results.count(True) == 1
        assert results.count(False) == 1
        assert mgr2.get_approval(rec.approval_id, "u-alice").status == "executed"

        # Rejected approval remains rejected across managers
        rec_rej = mgr1.create_approval("u-alice", "tok-r", ws, "git status", ws, term_mgr._validate_command)
        mgr1.reject(rec_rej.approval_id, "u-alice")
        assert mgr2.get_approval(rec_rej.approval_id, "u-alice").status == "rejected"

        engine1.dispose()
        engine2.dispose()


def _multiprocess_consume_worker(
    db_path_str: str,
    approval_id: str,
    ws: str,
    barrier,
    queue,
) -> None:
    engine = create_engine(
        f"sqlite:///{db_path_str}",
        connect_args={"check_same_thread": False, "timeout": 30},
    )
    sf = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    mgr = CommandApprovalManager(ttl_seconds=60, session_factory=sf)
    barrier.wait(timeout=15)
    try:
        mgr.consume_for_execution(approval_id, "u-alice", ws, "git status", ws)
        queue.put(True)
    except CommandApprovalError:
        queue.put(False)
    finally:
        engine.dispose()


def test_command_approval_true_multiprocess_concurrency():
    term_mgr = TerminalSessionManager()
    with tempfile.TemporaryDirectory() as tmp:
        db_path = Path(tmp) / "approvals_mp_test.db"
        engine = create_engine(
            f"sqlite:///{db_path}",
            connect_args={"check_same_thread": False, "timeout": 30},
        )
        Base.metadata.create_all(bind=engine)
        sf = sessionmaker(autocommit=False, autoflush=False, bind=engine)
        mgr = CommandApprovalManager(ttl_seconds=60, session_factory=sf)
        ws = str(Path(tmp).resolve())

        rec = mgr.create_approval("u-alice", "tok-mp", ws, "git status", ws, term_mgr._validate_command)
        mgr.approve(rec.approval_id, "u-alice")
        engine.dispose()

        ctx = multiprocessing.get_context("spawn")
        barrier = ctx.Barrier(2)
        queue = ctx.Queue()
        p1 = ctx.Process(
            target=_multiprocess_consume_worker,
            args=(str(db_path), rec.approval_id, ws, barrier, queue),
        )
        p2 = ctx.Process(
            target=_multiprocess_consume_worker,
            args=(str(db_path), rec.approval_id, ws, barrier, queue),
        )
        p1.start()
        p2.start()
        p1.join(timeout=20)
        p2.join(timeout=20)

        assert p1.exitcode == 0
        assert p2.exitcode == 0
        results = [queue.get(timeout=5), queue.get(timeout=5)]
        assert results.count(True) == 1
        assert results.count(False) == 1

        engine_check = create_engine(f"sqlite:///{db_path}", connect_args={"check_same_thread": False})
        sf_check = sessionmaker(autocommit=False, autoflush=False, bind=engine_check)
        mgr_check = CommandApprovalManager(ttl_seconds=60, session_factory=sf_check)
        assert mgr_check.get_approval(rec.approval_id, "u-alice").status == "executed"
        engine_check.dispose()
