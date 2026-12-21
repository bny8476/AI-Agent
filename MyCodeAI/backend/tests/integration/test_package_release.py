import zipfile
from pathlib import Path

import pytest

from backend.scripts.package_release import build_release_archive


def _create_fixture_project(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    (root / ".env").write_text("JWT_SECRET=secret\n", encoding="utf-8")
    (root / ".env.production").write_text("JWT_SECRET=prod\n", encoding="utf-8")
    (root / ".env.example").write_text("JWT_SECRET=changeme\n", encoding="utf-8")
    (root / "backend" / "app").mkdir(parents=True)
    (root / "backend" / "app" / "main.py").write_text("app = None\n", encoding="utf-8")
    (root / "backend" / "requirements.lock.txt").write_text("fastapi==0.1.0\n", encoding="utf-8")
    (root / "data" / "chroma").mkdir(parents=True)
    (root / "data" / "chroma" / "chroma.sqlite3").write_bytes(b"chroma")
    (root / "data" / "backups").mkdir(parents=True)
    (root / "data" / "backups" / "bkp.db").write_bytes(b"bkp")
    (root / "data" / "projects").mkdir(parents=True)
    (root / "data" / "projects" / "p.txt").write_text("userproj", encoding="utf-8")
    (root / "data" / "mycodeai.db").write_bytes(b"db")
    (root / "data" / "mycodeai.db-wal").write_bytes(b"wal")
    (root / "data" / "mycodeai.db-shm").write_bytes(b"shm")
    (root / "data" / "mycodeai.db.bak").write_bytes(b"bak")
    (root / ".venv313" / "Scripts").mkdir(parents=True)
    (root / ".venv313" / "Scripts" / "python.exe").write_bytes(b"exe")
    (root / "frontend" / "node_modules" / "pkg").mkdir(parents=True)
    (root / "frontend" / "node_modules" / "pkg" / "index.js").write_text("x", encoding="utf-8")
    (root / "frontend" / "package.json").write_text('{"name":"fe"}\n', encoding="utf-8")


def test_package_release_exclusions_inclusions_and_determinism(tmp_path: Path):
    proj = tmp_path / "proj"
    _create_fixture_project(proj)

    outside = tmp_path / "outside_secret.txt"
    outside.write_text("top-secret", encoding="utf-8")
    link = proj / "escape.txt"
    try:
        link.symlink_to(outside)
    except OSError:
        pass  # Symlink creation may require privileges on some Windows setups

    z1 = tmp_path / "rel1.zip"
    z2 = tmp_path / "rel2.zip"
    build_release_archive(z1, project_root=proj)
    build_release_archive(z2, project_root=proj)

    with pytest.raises(FileExistsError):
        build_release_archive(z1, project_root=proj, overwrite=False)

    with zipfile.ZipFile(z1, "r") as zf:
        names = set(zf.namelist())

    assert ".env" not in names
    assert ".env.production" not in names
    assert ".env.example" in names
    assert "data/mycodeai.db" not in names
    assert "data/mycodeai.db-wal" not in names
    assert "data/mycodeai.db-shm" not in names
    assert "data/mycodeai.db.bak" not in names
    assert "data/chroma/chroma.sqlite3" not in names
    assert "data/backups/bkp.db" not in names
    assert "data/projects/p.txt" not in names
    assert ".venv313/Scripts/python.exe" not in names
    assert "frontend/node_modules/pkg/index.js" not in names
    assert "escape.txt" not in names
    assert "backend/app/main.py" in names
    assert "backend/requirements.lock.txt" in names
    assert "frontend/package.json" in names
    assert z1.read_bytes() == z2.read_bytes()
