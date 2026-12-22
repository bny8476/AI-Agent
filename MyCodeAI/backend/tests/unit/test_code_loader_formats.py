"""Unit tests for Phase 4.2 Code RAG programming-language extension mappings."""

from __future__ import annotations

import pytest

from backend.app.rag.loaders import CODE_EXTENSION_LANGUAGE


@pytest.mark.parametrize(
    ("ext", "expected_lang"),
    [
        (".pyi", "python"),
        (".mjs", "javascript"),
        (".cjs", "javascript"),
        (".mts", "typescript"),
        (".cts", "typescript"),
        (".hpp", "cpp"),
        (".cc", "cpp"),
        (".hh", "cpp"),
        (".go", "go"),
        (".rs", "rust"),
        (".php", "php"),
        (".rb", "ruby"),
        (".swift", "swift"),
        (".kt", "kotlin"),
        (".kts", "kotlin"),
        (".dart", "dart"),
        (".scala", "scala"),
    ],
)
def test_new_programming_language_mappings(ext: str, expected_lang: str) -> None:
    assert CODE_EXTENSION_LANGUAGE[ext] == expected_lang


@pytest.mark.parametrize(
    ("ext", "expected_lang"),
    [
        (".py", "python"),
        (".js", "javascript"),
        (".jsx", "javascript"),
        (".ts", "typescript"),
        (".tsx", "typescript"),
        (".java", "java"),
        (".c", "c"),
        (".cpp", "cpp"),
        (".h", "c"),
        (".cs", "csharp"),
        (".html", "html"),
        (".css", "css"),
        (".json", "json"),
        (".sql", "sql"),
        (".md", "markdown"),
        (".yml", "yaml"),
        (".yaml", "yaml"),
    ],
)
def test_existing_programming_language_mappings_preserved(ext: str, expected_lang: str) -> None:
    assert CODE_EXTENSION_LANGUAGE[ext] == expected_lang


def test_unknown_and_txt_extensions_not_registered() -> None:
    assert ".txt" not in CODE_EXTENSION_LANGUAGE
    assert ".exe" not in CODE_EXTENSION_LANGUAGE
    assert ".bin" not in CODE_EXTENSION_LANGUAGE


@pytest.mark.parametrize(
    ("ext", "expected_lang"),
    [
        (".htm", "html"),
        (".scss", "scss"),
        (".sass", "scss"),
        (".vue", "vue"),
        (".svelte", "svelte"),
        (".astro", "astro"),
    ],
)
def test_web_and_framework_language_mappings(ext: str, expected_lang: str) -> None:
    assert CODE_EXTENSION_LANGUAGE[ext] == expected_lang


@pytest.mark.parametrize(
    ("ext", "expected_lang"),
    [
        (".toml", "toml"),
        (".ini", "ini"),
        (".sh", "shell"),
        (".bash", "shell"),
        (".ps1", "powershell"),
        (".bat", "batch"),
        (".cmd", "batch"),
        (".gradle", "groovy"),
        (".csproj", "xml"),
        (".sln", "xml"),
        (".xml", "xml"),
    ],
)
def test_config_and_infra_extension_mappings(ext: str, expected_lang: str) -> None:
    assert CODE_EXTENSION_LANGUAGE[ext] == expected_lang


@pytest.mark.parametrize(
    ("filename", "expected_lang"),
    [
        ("Dockerfile", "dockerfile"),
        ("Makefile", "makefile"),
        ("GNUmakefile", "makefile"),
        ("Justfile", "justfile"),
        ("Jenkinsfile", "groovy"),
        ("CMakeLists.txt", "cmake"),
        ("requirements.txt", "text"),
        ("go.mod", "go"),
        ("Cargo.toml", "toml"),
        ("pyproject.toml", "toml"),
        (".env.example", "dotenv"),
        ("nginx.conf", "nginx"),
    ],
)
def test_exact_filename_mappings(filename: str, expected_lang: str) -> None:
    from backend.app.rag.loaders import CODE_FILENAME_LANGUAGE

    assert CODE_FILENAME_LANGUAGE[filename] == expected_lang


def test_code_loader_security_exclusions_and_exact_filenames(tmp_path) -> None:
    from types import SimpleNamespace
    from unittest.mock import MagicMock

    from backend.app.rag.loaders import CodeLoader

    (tmp_path / "Dockerfile").write_text("FROM python:3.13-slim\n", encoding="utf-8")
    (tmp_path / "requirements.txt").write_text("fastapi>=0.115.0\n", encoding="utf-8")
    (tmp_path / "CMakeLists.txt").write_text("project(demo)\n", encoding="utf-8")
    (tmp_path / ".env.example").write_text("APP_ENV=development\n", encoding="utf-8")
    # Must be excluded:
    (tmp_path / ".env").write_text("JWT_SECRET=secret\n", encoding="utf-8")
    (tmp_path / ".env.local").write_text("JWT_SECRET=secret\n", encoding="utf-8")
    (tmp_path / ".env.production").write_text("JWT_SECRET=secret\n", encoding="utf-8")
    (tmp_path / ".env.example.local").write_text("JWT_SECRET=secret\n", encoding="utf-8")
    (tmp_path / "notes.txt").write_text("plain notes\n", encoding="utf-8")
    (tmp_path / "package-lock.json").write_text("{}\n", encoding="utf-8")

    pm = MagicMock()
    pm.get_project.return_value = SimpleNamespace(workspace_path=str(tmp_path))
    loader = CodeLoader(project_manager=pm)
    segs = loader.load_project("p1", owner_id="u1")
    indexed_files = {s.metadata["file_path"] for s in segs}

    # PathValidator now allows exact .env.example while blocking all other .env* files
    assert indexed_files == {"Dockerfile", "requirements.txt", "CMakeLists.txt", ".env.example"}


def test_path_validator_env_example_and_rejections(tmp_path) -> None:
    from backend.app.security.path_validator import PathValidationError, PathValidator

    validator = PathValidator(tmp_path)
    (tmp_path / ".env.example").write_text("APP_ENV=development\n", encoding="utf-8")
    assert validator.resolve_safe_path(".env.example").name == ".env.example"

    for blocked in (
        ".env",
        ".env.local",
        ".env.production",
        ".env.test",
        ".env.development",
        ".env.example.local",
        ".env.example.production",
        ".env.sample",
        ".env.template",
        "../outside.py",
    ):
        with pytest.raises(PathValidationError):
            validator.resolve_safe_path(blocked)


def test_code_loader_directory_and_lockfile_exclusions(tmp_path) -> None:
    from types import SimpleNamespace
    from unittest.mock import MagicMock

    from backend.app.rag.loaders import CodeLoader

    excluded = [
        ".git",
        "node_modules",
        ".venv",
        ".venv313",
        "venv",
        "__pycache__",
        "dist",
        "build",
        ".next",
        "coverage",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        ".tox",
        ".turbo",
        ".nuxt",
        ".svelte-kit",
        "target",
        "vendor",
    ]
    for d in excluded:
        (tmp_path / d).mkdir(parents=True, exist_ok=True)
        (tmp_path / d / "ignored.py").write_text("x = 1\n", encoding="utf-8")

    # Nested excluded directory
    nested = tmp_path / "src" / "node_modules"
    nested.mkdir(parents=True, exist_ok=True)
    (nested / "nested_ignored.js").write_text("const a = 1;\n", encoding="utf-8")

    # bin, obj, and src must remain indexable
    for keep_dir in ("bin", "obj", "src"):
        (tmp_path / keep_dir).mkdir(parents=True, exist_ok=True)
        (tmp_path / keep_dir / f"{keep_dir}_ok.py").write_text("ok = True\n", encoding="utf-8")

    # Lockfiles must be excluded
    for lf in ("bun.lock", "bun.lockb", "go.sum", "package-lock.json", "yarn.lock"):
        (tmp_path / lf).write_text("lock\n", encoding="utf-8")

    pm = MagicMock()
    pm.get_project.return_value = SimpleNamespace(workspace_path=str(tmp_path))
    loader = CodeLoader(project_manager=pm)
    segs = loader.load_project("p1", owner_id="u1")
    indexed_files = {s.metadata["file_path"] for s in segs}

    assert indexed_files == {"bin/bin_ok.py", "obj/obj_ok.py", "src/src_ok.py"}
