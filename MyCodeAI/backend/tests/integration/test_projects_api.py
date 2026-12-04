from pathlib import Path

from fastapi.testclient import TestClient

from backend.app.api.dependencies import get_project_manager
from backend.app.main import app
from backend.tests.conftest import get_test_auth_headers
from backend.app.projects.manager import ProjectManager


def test_projects_lifecycle_and_file_reading(tmp_path: Path) -> None:
    workspace = tmp_path / "sample_repo"
    workspace.mkdir()
    (workspace / "app.py").write_text("def hello():\n    return 'world'\n", encoding="utf-8")
    (workspace / ".env").write_text("API_KEY=secret", encoding="utf-8")

    manager = ProjectManager(storage_path=tmp_path / "projects.json")
    app.dependency_overrides[get_project_manager] = lambda: manager

    try:
        client = TestClient(app, headers=get_test_auth_headers())

        # Create project
        create_res = client.post(
            "/api/projects",
            json={"name": "Sample Repo", "workspace_path": str(workspace)},
        )
        assert create_res.status_code == 201
        project_id = create_res.json()["project_id"]

        # List files (should include app.py, exclude .env)
        files_res = client.get(f"/api/projects/{project_id}/files")
        assert files_res.status_code == 200
        names = [node["name"] for node in files_res.json()]
        assert "app.py" in names
        assert ".env" not in names

        # Read app.py
        read_res = client.get(f"/api/projects/{project_id}/file", params={"path": "app.py"})
        assert read_res.status_code == 200
        assert "def hello():" in read_res.json()["content"]

        # Block .env read
        secret_res = client.get(f"/api/projects/{project_id}/file", params={"path": ".env"})
        assert secret_res.status_code == 403
    finally:
        app.dependency_overrides.clear()
