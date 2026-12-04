from pathlib import Path

from backend.app.agent.context_builder import ContextBuilder
from backend.app.models.project import ProjectCreate
from backend.app.projects.manager import ProjectManager


def test_ranking_prefers_exact_filename_and_symbol_and_excludes_env(tmp_path: Path) -> None:
    ws = tmp_path / "ranked_repo"
    ws.mkdir()
    (ws / "auth.py").write_text("def authenticate():\n    return True\n", encoding="utf-8")
    (ws / "notes.txt").write_text("general notes about auth\n", encoding="utf-8")
    (ws / "unrelated.py").write_text("def helper():\n    return 1\n", encoding="utf-8")
    (ws / ".env").write_text("SECRET_KEY=topsecret\n", encoding="utf-8")

    manager = ProjectManager()
    proj = manager.create_project(
        ProjectCreate(name="Ranked Repo", workspace_path=str(ws)),
        owner_id="rank-user",
    )

    builder = ContextBuilder(project_manager=manager)
    ctx, meta = builder.build_with_metadata(
        proj.project_id,
        "Explain authenticate in auth",
        owner_id="rank-user",
        max_files=2,
    )
    assert meta is not None
    assert meta.selected_count <= 2
    assert meta.selected_paths[0] == "auth.py"
    assert meta.scores["auth.py"] > meta.scores.get("notes.txt", 0)
    assert ".env" not in meta.selected_paths
    assert "topsecret" not in ctx
    assert len(meta.selected_paths) == len(set(meta.selected_paths))


def test_context_budget_truncates_and_tracks_metadata(tmp_path: Path) -> None:
    ws = tmp_path / "budget_repo"
    ws.mkdir()
    (ws / "big.py").write_text("def compute():\n    pass\n" + ("x = 1\n" * 500), encoding="utf-8")

    manager = ProjectManager()
    proj = manager.create_project(
        ProjectCreate(name="Budget Repo", workspace_path=str(ws)),
        owner_id="budget-user",
    )

    builder = ContextBuilder(project_manager=manager)
    ctx, meta = builder.build_with_metadata(
        proj.project_id,
        "compute",
        owner_id="budget-user",
        max_files=1,
        max_chars_per_file=200,
        max_total_chars=800,
    )
    assert meta is not None
    assert meta.selected_count == 1
    assert meta.truncated_count == 1
    assert len(ctx) <= 1200
