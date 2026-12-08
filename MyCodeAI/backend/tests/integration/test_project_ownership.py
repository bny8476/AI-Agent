import json
from pathlib import Path

from fastapi.testclient import TestClient

from backend.app.agent.context_builder import ContextBuilder
from backend.app.api.dependencies import get_llm_provider
from backend.app.auth.security import create_access_token, hash_password
from backend.app.config.settings import get_settings
from backend.app.database.connection import SessionLocal, init_db
from backend.app.database.models import User
from backend.app.database.repositories.project_repository import ProjectRepository
from backend.app.llm.base import ChatMessage, LLMProvider, LLMResponse
from backend.app.main import app
from backend.app.models.project import ProjectCreate
from backend.app.projects.manager import ProjectManager


def _ensure_user(username: str) -> User:
    init_db()
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.username == username).first()
        if user is None:
            user = User(
                user_id=f"u-{username}",
                username=username,
                password_hash=hash_password("StrongPass123!"),
                role="user",
                is_active=True,
            )
            db.add(user)
            db.commit()
            db.refresh(user)
        return user
    finally:
        db.close()


def test_user_cannot_list_or_access_another_users_project(tmp_path: Path) -> None:
    alice = _ensure_user("proj-alice")
    bob = _ensure_user("proj-bob")
    settings = get_settings()
    alice_token = create_access_token(alice.user_id, settings)
    bob_token = create_access_token(bob.user_id, settings)

    ws = tmp_path / "alice_repo"
    ws.mkdir()
    (ws / "main.py").write_text("print('alice')", encoding="utf-8")

    from backend.app.api.dependencies import get_project_manager
    from backend.app.projects.manager import ProjectManager

    app.dependency_overrides[get_project_manager] = lambda: ProjectManager(allowed_roots=[str(tmp_path)])
    client = TestClient(app)
    created = client.post(
        "/api/projects",
        json={"name": "Alice Repo", "workspace_path": str(ws)},
        headers={"Authorization": f"Bearer {alice_token}"},
    )
    assert created.status_code == 201
    pid = created.json()["project_id"]

    # Bob cannot see Alice's project in list
    bob_list = client.get(
        "/api/projects",
        headers={"Authorization": f"Bearer {bob_token}"},
    )
    assert bob_list.status_code == 200
    assert all(p["project_id"] != pid for p in bob_list.json())

    # Bob cannot get Alice's project by ID
    bob_get = client.get(
        f"/api/projects/{pid}",
        headers={"Authorization": f"Bearer {bob_token}"},
    )
    assert bob_get.status_code == 404

    # Bob cannot search Alice's project
    bob_search = client.post(
        "/api/search",
        json={"project_id": pid, "query": "alice", "mode": "code"},
        headers={"Authorization": f"Bearer {bob_token}"},
    )
    assert bob_search.status_code == 404

    # Bob cannot access Alice's project files, file content, or languages
    assert client.get(f"/api/projects/{pid}/files", headers={"Authorization": f"Bearer {bob_token}"}).status_code == 404
    assert client.get(f"/api/projects/{pid}/file?path=main.py", headers={"Authorization": f"Bearer {bob_token}"}).status_code == 404
    assert client.get(f"/api/projects/{pid}/languages", headers={"Authorization": f"Bearer {bob_token}"}).status_code == 404


def test_codex_context_builder_enforces_ownership(tmp_path: Path) -> None:
    ws = tmp_path / "repo"
    ws.mkdir()
    (ws / "auth.py").write_text("def login(): pass", encoding="utf-8")

    manager = ProjectManager(storage_path=tmp_path / "projects.json")
    proj = manager.create_project(
        ProjectCreate(name="Repo", workspace_path=str(ws)),
        owner_id="owner-a",
    )

    builder = ContextBuilder(project_manager=manager)
    # Wrong owner gets "not found" message, not source code
    ctx_other = builder.build(proj.project_id, "login", owner_id="owner-b")
    assert "was not found" in ctx_other

    # Real owner gets source context
    ctx_owner = builder.build(proj.project_id, "login", owner_id="owner-a")
    assert "auth.py" in ctx_owner


def test_idempotent_json_to_sqlite_migration(tmp_path: Path) -> None:
    init_db()
    json_file = tmp_path / "projects.json"
    json_file.write_text(
        json.dumps([
            {
                "project_id": "mig-001",
                "owner_id": "u-proj-alice",
                "name": "Migrated",
                "workspace_path": str(tmp_path),
            }
        ]),
        encoding="utf-8",
    )

    db = SessionLocal()
    try:
        repo = ProjectRepository(db)
        first = repo.migrate_from_json(json_file, default_owner_id="u-proj-alice")
        second = repo.migrate_from_json(json_file, default_owner_id="u-proj-alice")
        assert first in (0, 1)
        assert second == 0
        assert repo.get_project("mig-001") is not None
    finally:
        db.close()


class _RecordingLLM(LLMProvider):
    provider_name = "recording-test"

    def __init__(self) -> None:
        self.recorded_messages: list[list[ChatMessage]] = []

    async def generate(self, prompt: str) -> LLMResponse:
        return LLMResponse(content="ok", model="test-model", provider=self.provider_name)

    async def chat(self, messages: list[ChatMessage]) -> LLMResponse:
        self.recorded_messages.append(messages)
        return LLMResponse(content="ok", model="test-model", provider=self.provider_name)

    async def health_check(self) -> bool:
        return True


def test_codex_endpoint_sends_project_context_to_llm(tmp_path: Path) -> None:
    alice = _ensure_user("codex-alice")
    bob = _ensure_user("codex-bob")
    settings = get_settings()
    alice_token = create_access_token(alice.user_id, settings)
    bob_token = create_access_token(bob.user_id, settings)

    ws = tmp_path / "codex_repo"
    ws.mkdir()
    (ws / "auth.py").write_text("def verify_jwt():\n    return True\n", encoding="utf-8")

    from backend.app.api.dependencies import get_project_manager
    from backend.app.projects.manager import ProjectManager

    recorder = _RecordingLLM()
    app.dependency_overrides[get_llm_provider] = lambda: recorder
    app.dependency_overrides[get_project_manager] = lambda: ProjectManager(allowed_roots=[str(tmp_path)])
    try:
        client = TestClient(app)
        created = client.post(
            "/api/projects",
            json={"name": "Codex Repo", "workspace_path": str(ws)},
            headers={"Authorization": f"Bearer {alice_token}"},
        )
        assert created.status_code == 201
        pid = created.json()["project_id"]

        res = client.post(
            "/api/codex",
            json={"message": "Explain verify_jwt in auth.py", "history": [], "mode": "codex", "project_id": pid},
            headers={"Authorization": f"Bearer {alice_token}"},
        )
        assert res.status_code == 200
        joined = "\n".join(m.content for m in recorder.recorded_messages[-1])
        assert "verify_jwt" in joined

        # Bob cannot retrieve Alice's project context via /api/codex
        res_bob = client.post(
            "/api/codex",
            json={"message": "Explain verify_jwt in auth.py", "history": [], "mode": "codex", "project_id": pid},
            headers={"Authorization": f"Bearer {bob_token}"},
        )
        assert res_bob.status_code == 200
        joined_bob = "\n".join(m.content for m in recorder.recorded_messages[-1])
        assert "def verify_jwt" not in joined_bob
    finally:
        app.dependency_overrides.clear()
