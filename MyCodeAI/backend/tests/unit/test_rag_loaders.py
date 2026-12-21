import io
from types import SimpleNamespace

import docx
import pypdf
import pytest

from backend.app.projects.manager import ProjectNotFoundError
from backend.app.rag.chunking import TextChunker
from backend.app.rag.loaders import CodeLoader, DocumentLoader, LoaderValidationError


def test_chunker_validation_and_splitting() -> None:
    with pytest.raises(ValueError):
        TextChunker(chunk_size=0, chunk_overlap=0)
    with pytest.raises(ValueError):
        TextChunker(chunk_size=100, chunk_overlap=100)

    chunker = TextChunker(chunk_size=50, chunk_overlap=10)
    chunks = chunker.split_text("def foo():\n    return 42\n" * 5, language="python")
    assert len(chunks) >= 2
    assert all(len(c) <= 50 for c in chunks)


def test_document_loader_txt_and_md() -> None:
    loader = DocumentLoader()
    segs = loader.load_bytes(b"# Title\n\nHello world.", filename="readme.md", document_id="d1")
    assert len(segs) == 1
    assert segs[0].metadata == {"document_id": "d1", "filename": "readme.md", "chunk_index": 0}


def test_document_loader_docx() -> None:
    d = docx.Document()
    d.add_paragraph("First paragraph.")
    d.add_paragraph("Second paragraph.")
    buf = io.BytesIO()
    d.save(buf)

    loader = DocumentLoader()
    segs = loader.load_bytes(buf.getvalue(), filename="notes.docx", document_id="d2")
    assert len(segs) == 1
    assert "First paragraph." in segs[0].text
    assert segs[0].metadata["document_id"] == "d2"
    assert segs[0].metadata["filename"] == "notes.docx"


def test_document_loader_pdf_with_page_metadata(monkeypatch: pytest.MonkeyPatch) -> None:
    class _FakePage:
        def __init__(self, txt: str) -> None:
            self._txt = txt

        def extract_text(self) -> str:
            return self._txt

    class _FakeReader:
        def __init__(self, stream) -> None:
            self.pages = [_FakePage("Page one text"), _FakePage("Page two text")]

    monkeypatch.setattr(pypdf, "PdfReader", _FakeReader)
    loader = DocumentLoader()
    segs = loader.load_bytes(b"%PDF-1.4\n...", filename="paper.pdf", document_id="d3")
    assert len(segs) == 2
    assert segs[0].metadata["page"] == 1
    assert segs[1].metadata["page"] == 2
    assert segs[1].metadata["chunk_index"] == 1


def test_document_loader_validation_errors() -> None:
    loader = DocumentLoader(max_file_size_bytes=20)
    with pytest.raises(LoaderValidationError):
        loader.load_bytes(b"abc", filename="script.exe", document_id="d1")
    with pytest.raises(LoaderValidationError):
        loader.load_bytes(b"", filename="empty.txt", document_id="d1")
    with pytest.raises(LoaderValidationError):
        loader.load_bytes(b"A" * 25, filename="big.txt", document_id="d1")
    with pytest.raises(LoaderValidationError):
        loader.load_bytes(b"not-a-pdf", filename="bad.pdf", document_id="d1")
    with pytest.raises(LoaderValidationError):
        loader.load_bytes(b"not-a-docx", filename="bad.docx", document_id="d1")


def test_code_loader_respects_exclusions_ownership_and_limits(tmp_path) -> None:
    (tmp_path / "app.py").write_text("def greet():\n    return 'hi'\n", encoding="utf-8")
    (tmp_path / "index.ts").write_text("export const x: number = 1;\n", encoding="utf-8")
    (tmp_path / ".env").write_text("SECRET=123\n", encoding="utf-8")
    (tmp_path / "bin.dat").write_bytes(b"\x00\x01\x02\x03")

    class _FakePM:
        def get_project(self, project_id: str, owner_id: str):
            if owner_id != "u1":
                raise ProjectNotFoundError("Not found")
            return SimpleNamespace(project_id=project_id, owner_id=owner_id, workspace_path=str(tmp_path))

    loader = CodeLoader(project_manager=_FakePM(), max_files=10, max_chunks=50)
    segs = loader.load_project("proj-1", owner_id="u1")
    paths = {s.metadata["file_path"] for s in segs}
    assert "app.py" in paths
    assert "index.ts" in paths
    assert ".env" not in paths
    assert "bin.dat" not in paths

    with pytest.raises(ProjectNotFoundError):
        loader.load_project("proj-1", owner_id="u2")


def test_code_loader_excludes_lockfiles_and_preserves_package_json(tmp_path):
    from datetime import datetime, timezone
    from unittest.mock import MagicMock

    from backend.app.models.project import ProjectResponse
    from backend.app.rag.loaders import IGNORED_LOCKFILES

    proj_dir = tmp_path / "repo"
    proj_dir.mkdir()
    (proj_dir / "package.json").write_text('{"name": "app", "dependencies": {"react": "^18.0.0"}}', encoding="utf-8")
    for lockfile in IGNORED_LOCKFILES:
        (proj_dir / lockfile).write_text('{"lockfileVersion": 3}', encoding="utf-8")

    now = datetime.now(timezone.utc)
    mock_mgr = MagicMock()
    mock_mgr.get_project.return_value = ProjectResponse(
        project_id="p1",
        name="Repo",
        workspace_path=str(proj_dir),
        branch="main",
        created_at=now,
        updated_at=now,
    )
    loader = CodeLoader(project_manager=mock_mgr)
    segments = loader.load_project("p1", owner_id="u1")
    loaded_files = {s.metadata["file_path"] for s in segments}
    assert "package.json" in loaded_files
    for lockfile in IGNORED_LOCKFILES:
        assert lockfile not in loaded_files


def test_code_loader_prioritizes_app_then_config_then_tests(tmp_path):
    from datetime import datetime, timezone
    from unittest.mock import MagicMock

    from backend.app.models.project import ProjectResponse

    proj_dir = tmp_path / "repo"
    (proj_dir / "backend" / "app").mkdir(parents=True)
    (proj_dir / "backend" / "tests").mkdir(parents=True)
    (proj_dir / "docs").mkdir(parents=True)

    (proj_dir / "backend" / "tests" / "test_big.py").write_text("def test_one():\n    assert True\n", encoding="utf-8")
    (proj_dir / "docs" / "ARCH.md").write_text("# Architecture\nReact + FastAPI\n", encoding="utf-8")
    (proj_dir / "backend" / "app" / "main.py").write_text("from fastapi import FastAPI\napp = FastAPI()\n", encoding="utf-8")

    now = datetime.now(timezone.utc)
    mock_mgr = MagicMock()
    mock_mgr.get_project.return_value = ProjectResponse(
        project_id="p1",
        name="Repo",
        workspace_path=str(proj_dir),
        branch="main",
        created_at=now,
        updated_at=now,
    )
    loader = CodeLoader(project_manager=mock_mgr, max_chunks=2)
    segments = loader.load_project("p1", owner_id="u1")
    assert [s.metadata["file_path"] for s in segments] == [
        "backend/app/main.py",
        "docs/ARCH.md",
    ]
    diag = loader.last_diagnostics
    assert diag is not None
    assert diag.eligible_files == 3
    assert diag.files_indexed == 2
    assert diag.files_skipped_limit == 1
    assert diag.by_priority[1] == 1
    assert diag.by_priority[2] == 1
    assert diag.by_priority[3] == 0
