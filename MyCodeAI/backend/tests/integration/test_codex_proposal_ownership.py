"""Integration tests for Codex diff proposal ownership and cross-user isolation."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from backend.app.api.routes.terminal import get_terminal_manager
from backend.app.auth.dependencies import get_current_user
from backend.app.main import app


def _make_user(user_id: str, username: str) -> SimpleNamespace:
    return SimpleNamespace(
        user_id=user_id,
        username=username,
        role="user",
        is_active=True,
    )


@pytest.fixture
def codex_ownership_env(tmp_path: Path):
    """Provide two authenticated users (attacker A, owner B) and a workspace for B."""
    user_a = _make_user("user-attacker-a", "attacker_a")
    user_b = _make_user("user-owner-b", "owner_b")
    active_user = {"current": user_b}

    workspace_dir = tmp_path / "user_b_workspace"
    workspace_dir.mkdir(parents=True, exist_ok=True)
    target_file = workspace_dir / "app.py"
    original_content = "def greet():\n    return 'hello'\n"
    target_file.write_text(original_content, encoding="utf-8")

    # Register workspace for User B using the app's terminal manager dependency.
    tm = get_terminal_manager()
    ws_token, _ = tm.register_workspace(owner_id=user_b.user_id, folder_path=str(workspace_dir))

    app.dependency_overrides[get_current_user] = lambda: active_user["current"]
    try:
        with TestClient(app) as client:
            yield {
                "client": client,
                "user_a": user_a,
                "user_b": user_b,
                "set_user": lambda u: active_user.__setitem__("current", u),
                "workspace_token": ws_token,
                "target_file": target_file,
                "original_content": original_content,
            }
    finally:
        app.dependency_overrides.pop(get_current_user, None)


def _create_user_b_proposal(env: dict) -> dict:
    env["set_user"](env["user_b"])
    resp = env["client"].post(
        "/api/codex/diff/propose",
        json={
            "workspace_token": env["workspace_token"],
            "changes": [
                {
                    "path": "app.py",
                    "patches": [
                        {
                            "start_line": 2,
                            "original_text": "    return 'hello'",
                            "replacement_text": "    return 'world'",
                        }
                    ],
                }
            ],
        },
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_cross_user_cannot_retrieve_apply_discard_or_rollback_proposal(codex_ownership_env):
    env = codex_ownership_env
    proposal = _create_user_b_proposal(env)
    proposal_id = proposal["proposal_id"]
    hunk_id = proposal["files"][0]["hunks"][0]["hunk_id"]

    # Switch to User A (attacker)
    env["set_user"](env["user_a"])

    # 1. Cross-user retrieve denied
    get_resp = env["client"].get(f"/api/codex/diff/{proposal_id}")
    assert get_resp.status_code == 404

    # 2. Cross-user apply denied
    apply_resp = env["client"].post(
        f"/api/codex/diff/{proposal_id}/apply",
        json={"selected_hunk_ids": [hunk_id], "approved": True},
    )
    assert apply_resp.status_code == 400

    # 3. Cross-user discard/reject denied
    discard_resp = env["client"].post(
        f"/api/codex/diff/{proposal_id}/apply",
        json={"selected_hunk_ids": [], "approved": False},
    )
    assert discard_resp.status_code == 400

    # Verify state integrity as User B: proposal is still pending and file untouched
    env["set_user"](env["user_b"])
    owner_get = env["client"].get(f"/api/codex/diff/{proposal_id}")
    assert owner_get.status_code == 200
    owner_data = owner_get.json()
    assert owner_data["proposal_id"] == proposal_id
    assert owner_data["files"] == proposal["files"]
    assert env["target_file"].read_text(encoding="utf-8") == env["original_content"]

    # User B applies their own proposal to get a snapshot_id
    owner_apply = env["client"].post(
        f"/api/codex/diff/{proposal_id}/apply",
        json={"selected_hunk_ids": [hunk_id], "approved": True},
    )
    assert owner_apply.status_code == 200
    snapshot_id = owner_apply.json()["snapshot_id"]
    assert env["target_file"].read_text(encoding="utf-8") == "def greet():\n    return 'world'\n"

    # 4. Cross-user rollback denied
    env["set_user"](env["user_a"])
    rollback_resp = env["client"].post(f"/api/codex/diff/{snapshot_id}/rollback")
    assert rollback_resp.status_code == 400
    assert env["target_file"].read_text(encoding="utf-8") == "def greet():\n    return 'world'\n"


def test_owner_can_retrieve_apply_rollback_and_discard_own_proposal(codex_ownership_env):
    env = codex_ownership_env
    proposal = _create_user_b_proposal(env)
    proposal_id = proposal["proposal_id"]
    hunk_id = proposal["files"][0]["hunks"][0]["hunk_id"]

    env["set_user"](env["user_b"])

    # Owner retrieve
    get_resp = env["client"].get(f"/api/codex/diff/{proposal_id}")
    assert get_resp.status_code == 200
    assert get_resp.json()["proposal_id"] == proposal_id

    # Owner apply
    apply_resp = env["client"].post(
        f"/api/codex/diff/{proposal_id}/apply",
        json={"selected_hunk_ids": [hunk_id], "approved": True},
    )
    assert apply_resp.status_code == 200
    snapshot_id = apply_resp.json()["snapshot_id"]
    assert env["target_file"].read_text(encoding="utf-8") == "def greet():\n    return 'world'\n"

    # Owner rollback
    rollback_resp = env["client"].post(f"/api/codex/diff/{snapshot_id}/rollback")
    assert rollback_resp.status_code == 200
    assert env["target_file"].read_text(encoding="utf-8") == env["original_content"]

    # Owner discard/unapproved apply on a fresh proposal is rejected without modifying files
    proposal_2 = _create_user_b_proposal(env)
    discard_resp = env["client"].post(
        f"/api/codex/diff/{proposal_2['proposal_id']}/apply",
        json={"selected_hunk_ids": [], "approved": False},
    )
    assert discard_resp.status_code == 400
    assert env["target_file"].read_text(encoding="utf-8") == env["original_content"]
