from pathlib import Path

from fastapi.testclient import TestClient

from backend.app.api.dependencies import get_project_manager
from backend.app.codebase.languages import get_language_registry
from backend.app.main import app
from backend.tests.conftest import get_test_auth_headers
from backend.app.projects.manager import ProjectManager


def test_python_adapter_parses_symbols_and_imports() -> None:
    registry = get_language_registry()
    py = registry.get("python")
    assert py is not None

    code = "import os\nfrom pathlib import Path\n\nclass UserService:\n    def get_user(self):\n        pass\n"
    parsed = py.parse(code, "user.py")
    names = {s.name: s.kind for s in parsed.symbols}
    assert names["UserService"] == "class"
    assert names["get_user"] == "function"
    assert [i.module for i in parsed.imports] == ["os", "pathlib"]


def test_typescript_adapter_parses_interfaces_and_types() -> None:
    registry = get_language_registry()
    ts = registry.get("typescript")
    assert ts is not None

    code = "import { User } from './types';\nexport interface AuthResponse { token: string; }\nexport type Role = 'admin' | 'user';\n"
    parsed = ts.parse(code, "auth.ts")
    names = {s.name: s.kind for s in parsed.symbols}
    assert names["AuthResponse"] == "interface"
    assert names["Role"] == "type"
    assert parsed.imports[0].module == "./types"


def test_polyglot_project_language_report_api(tmp_path: Path) -> None:
    repo = tmp_path / "polyglot_repo"
    repo.mkdir()
    (repo / "app.py").write_text("def main():\n    pass\n", encoding="utf-8")
    (repo / "index.ts").write_text("export const x = () => 1;\n", encoding="utf-8")
    (repo / "package.json").write_text('{"scripts": {"test": "vitest", "build": "vite build"}}', encoding="utf-8")

    manager = ProjectManager(storage_path=tmp_path / "projects.json")
    app.dependency_overrides[get_project_manager] = lambda: manager

    try:
        client = TestClient(app, headers=get_test_auth_headers())
        pid = client.post("/api/projects", json={"name": "Polyglot", "workspace_path": str(repo)}).json()["project_id"]
        res = client.get(f"/api/projects/{pid}/languages")
        assert res.status_code == 200
        data = res.json()
        assert data["total_files"] == 2
        lang_ids = {item["language_id"] for item in data["languages"]}
        assert lang_ids == {"python", "typescript"}
    finally:
        app.dependency_overrides.clear()
