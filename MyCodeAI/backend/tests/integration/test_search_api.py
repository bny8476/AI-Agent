from pathlib import Path

from fastapi.testclient import TestClient

from backend.app.api.dependencies import get_project_manager
from backend.app.main import app
from backend.tests.conftest import get_test_auth_headers
from backend.app.projects.manager import ProjectManager


def test_search_api_modes(tmp_path: Path) -> None:
    workspace = tmp_path / "repo"
    workspace.mkdir()
    (workspace / "service.py").write_text("def verify_token():\n    return True\n", encoding="utf-8")

    manager = ProjectManager(storage_path=tmp_path / "projects.json")
    app.dependency_overrides[get_project_manager] = lambda: manager

    try:
        client = TestClient(app, headers=get_test_auth_headers())
        proj = client.post(
            "/api/projects",
            json={"name": "Repo", "workspace_path": str(workspace)},
        ).json()
        pid = proj["project_id"]

        res_code = client.post(
            "/api/search",
            json={"project_id": pid, "query": "verify_token", "mode": "code"},
        )
        assert res_code.status_code == 200
        assert res_code.json()["total"] == 1

        res_sym = client.post(
            "/api/search",
            json={"project_id": pid, "query": "verify_token", "mode": "symbols"},
        )
        assert res_sym.status_code == 200
        assert res_sym.json()["results"][0]["kind"] == "function"
    finally:
        app.dependency_overrides.clear()
