from pathlib import Path

import pytest

from backend.app.config.settings import Settings
from backend.app.database.connection import DEFAULT_DB_PATH, resolve_database_url


def test_env_loading_precedence_and_process_override(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    backend_env = tmp_path / "backend.env"
    root_env = tmp_path / "root.env"
    backend_env.write_text("APP_NAME=FromBackend\nLOG_LEVEL=WARNING\n", encoding="utf-8")
    root_env.write_text("APP_NAME=FromRoot\n", encoding="utf-8")

    monkeypatch.setenv("LOG_LEVEL", "DEBUG")
    s = Settings(_env_file=(str(backend_env), str(root_env)))
    assert s.app_name == "FromRoot"
    assert s.log_level == "DEBUG"

    # Missing .env files do not break startup
    s_missing = Settings(_env_file=(str(tmp_path / "missing1.env"), str(tmp_path / "missing2.env")))
    assert s_missing.app_name == "MyCodeAI"


def test_workspace_configuration_and_legacy_alias(tmp_path: Path) -> None:
    r1 = tmp_path / "ws1"
    r2 = tmp_path / "ws2"
    r1.mkdir()
    r2.mkdir()

    # Unset grants no unrestricted access
    s_empty = Settings(_env_file=None, approved_workspace_roots="", workspace_root="")
    assert s_empty.approved_root_list == []

    # Legacy WORKSPACE_ROOT works when canonical is unset
    s_legacy = Settings(_env_file=None, approved_workspace_roots="", workspace_root=str(r1))
    assert s_legacy.approved_root_list == [r1.resolve()]

    # Canonical APPROVED_WORKSPACE_ROOTS takes precedence and supports multiple roots
    s_canon = Settings(
        _env_file=None,
        approved_workspace_roots=f"{r1}, {r2}",
        workspace_root=str(tmp_path / "ignored"),
    )
    assert s_canon.approved_root_list == [r1.resolve(), r2.resolve()]


def test_database_url_resolution_and_validation(tmp_path: Path) -> None:
    # Default resolves to existing data/mycodeai.db
    assert resolve_database_url("") == f"sqlite:///{DEFAULT_DB_PATH.as_posix()}"

    # Explicit absolute SQLite URL creates parent dir and resolves cleanly
    abs_db = tmp_path / "sub" / "custom.db"
    assert resolve_database_url(f"sqlite:///{abs_db.as_posix()}") == f"sqlite:///{abs_db.as_posix()}"
    assert abs_db.parent.exists()

    # In-memory SQLite is supported
    assert resolve_database_url("sqlite:///:memory:") == "sqlite:///:memory:"

    # Unsupported scheme is rejected clearly
    with pytest.raises(ValueError, match="Unsupported DATABASE_URL scheme"):
        resolve_database_url("postgresql://user:pass@localhost/db")
