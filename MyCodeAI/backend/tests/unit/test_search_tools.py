from pathlib import Path

from backend.app.tools.search.search_code import search_code
from backend.app.tools.search.search_files import search_files
from backend.app.tools.search.search_symbols import search_symbols


def test_search_files_and_code_and_symbols(tmp_path: Path) -> None:
    (tmp_path / "auth.py").write_text(
        "class AuthService:\n    def login(self, user: str) -> bool:\n        return True\n",
        encoding="utf-8",
    )
    (tmp_path / ".env").write_text("SECRET_LOGIN_KEY=123", encoding="utf-8")

    file_hits = search_files(tmp_path, "auth")
    assert len(file_hits) == 1
    assert file_hits[0].path == "auth.py"

    code_hits = search_code(tmp_path, "login")
    assert len(code_hits) == 1
    assert code_hits[0].file == "auth.py"
    assert code_hits[0].line == 2

    symbol_hits = search_symbols(tmp_path, "AuthService")
    assert len(symbol_hits) == 1
    assert symbol_hits[0].symbol == "AuthService"
    assert symbol_hits[0].kind == "class"
