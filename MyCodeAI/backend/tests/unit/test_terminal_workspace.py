import tempfile
import time
from pathlib import Path

import pytest

from backend.app.security.path_validator import PathValidationError
from backend.app.terminal.session_manager import (
    TerminalNotFoundError,
    TerminalSessionManager,
)


def test_workspace_registration_and_resolution():
    mgr = TerminalSessionManager(session_ttl_seconds=60)
    with tempfile.TemporaryDirectory() as tmp:
        token, name = mgr.register_workspace("u-alice", tmp)
        assert token
        assert name == Path(tmp).name
        resolved = mgr.resolve_workspace("u-alice", token)
        assert Path(resolved) == Path(tmp).resolve()


def test_workspace_rejects_cross_user_and_invalid_token():
    mgr = TerminalSessionManager(session_ttl_seconds=60)
    with tempfile.TemporaryDirectory() as tmp:
        token, _ = mgr.register_workspace("u-alice", tmp)
        with pytest.raises(TerminalNotFoundError):
            mgr.resolve_workspace("u-bob", token)
        with pytest.raises(TerminalNotFoundError):
            mgr.resolve_workspace("u-alice", "nonexistent-token")


def test_workspace_rejects_expired_token():
    mgr = TerminalSessionManager(session_ttl_seconds=1)
    with tempfile.TemporaryDirectory() as tmp:
        token, _ = mgr.register_workspace("u-alice", tmp)
        time.sleep(1.1)
        with pytest.raises(TerminalNotFoundError):
            mgr.resolve_workspace("u-alice", token)


def test_workspace_rejects_nonexistent_path():
    mgr = TerminalSessionManager(session_ttl_seconds=60)
    with pytest.raises(PathValidationError):
        mgr.register_workspace("u-alice", "C:/nonexistent_mycodeai_dir_xyz_999")


def test_create_session_with_workspace_token():
    mgr = TerminalSessionManager(session_ttl_seconds=60)
    with tempfile.TemporaryDirectory() as tmp:
        token, _ = mgr.register_workspace("u-alice", tmp)
        sess = mgr.create_session(owner_id="u-alice", workspace_token=token)
        assert Path(sess.working_directory) == Path(tmp).resolve()
        assert sess.project_id == token
