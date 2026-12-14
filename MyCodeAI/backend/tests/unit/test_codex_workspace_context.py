import os
import tempfile
import time
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from backend.app.api.routes.codex import read_workspace_context
from backend.app.api.routes.terminal import get_terminal_manager
from backend.app.auth.dependencies import get_current_user
from backend.app.database.models import User
from backend.app.main import app
from backend.app.terminal.session_manager import TerminalSessionManager


def test_workspace_context_excludes_sensitive_binary_and_large_files():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "main.py").write_text("def hello():\n    return 'world'\n", encoding="utf-8")
        (root / ".env").write_text("SECRET=123\n", encoding="utf-8")
        (root / ".env.local").write_text("TOKEN=abc\n", encoding="utf-8")
        (root / "private.key").write_text("PRIVATE KEY\n", encoding="utf-8")
        (root / "cert.pem").write_text("CERT\n", encoding="utf-8")
        (root / "app.db").write_text("SQLITE\n", encoding="utf-8")
        (root / "credentials.json").write_text("{}\n", encoding="utf-8")
        (root / "binary.py").write_bytes(b"\xff\xfe\x00\x01")
        (root / "huge.py").write_text("x = 1\n" * 10000, encoding="utf-8")
        (root / "node_modules").mkdir()
        (root / "node_modules" / "dep.js").write_text("console.log(1)\n", encoding="utf-8")

        ctx = read_workspace_context(str(root), "hello")
        assert "[Workspace File: main.py]" in ctx
        assert "SECRET=123" not in ctx
        assert "TOKEN=abc" not in ctx
        assert "PRIVATE KEY" not in ctx
        assert "credentials.json" not in ctx
        assert "app.db" not in ctx
        assert "dep.js" not in ctx


def test_workspace_context_bounded_large_file_excerpt(caplog):
    import logging

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "huge.py").write_text("x = 1\n" * 10000, encoding="utf-8")

        with caplog.at_level(logging.INFO, logger="mycodeai.codex"):
            ctx = read_workspace_context(str(root), "hello")
        assert "[Workspace File: huge.py]" in ctx
        assert "Fallback excerpt" in ctx
        assert len(ctx) <= 4500
        assert any("workspace_context_stats" in r.message and "truncated_large_file=1" in r.message and "included=1" in r.message for r in caplog.records)


def test_workspace_context_query_relevant_large_file_windows():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        lines = [f"// filler line {i}" for i in range(1, 2000)]
        lines[1200] = "function clearSearchInput() { searchInput.value = ''; }"
        (root / "app.js").write_text("\n".join(lines), encoding="utf-8")

        ctx = read_workspace_context(str(root), "Why does clearSearchInput fail?")
        assert "[Workspace File: app.js]" in ctx
        assert "1201: function clearSearchInput()" in ctx
        assert len(ctx) <= 4500


def test_workspace_context_streaming_beyond_32kb_and_null_byte():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        # Put > 40 KB of HTML/CSS before the <script> section
        padding = ["<div>" + ("x" * 100) + "</div>" for _ in range(450)]
        padding.append("<script>")
        padding.append("function clearSearchBtnHandler() { return 'cleared'; }")
        padding.append("</script>")
        (root / "todo.html").write_text("\n".join(padding), encoding="utf-8")

        ctx = read_workspace_context(str(root), "clearSearchBtnHandler")
        assert "[Workspace File: todo.html]" in ctx
        assert "clearSearchBtnHandler" in ctx
        assert len(ctx) <= 4500

        # Null byte beyond 8 KB should be rejected
        (root / "late_null.py").write_bytes((b"a = 1\n" * 6000) + b"\x00" + b"b = 2\n")
        ctx_null = read_workspace_context(str(root), "a = 1")
        assert "[Workspace File: late_null.py]" not in ctx_null


def test_codex_strict_grounding_instructions_in_prompt():
    from backend.app.api.dependencies import get_llm_provider
    from backend.app.llm.base import LLMResponse

    captured = []

    class _CaptureLLM:
        provider_name = "mock"

        async def chat(self, messages):
            captured.extend(messages)
            return LLMResponse(content="ok", model="mock", provider="mock", usage={})

    mgr = TerminalSessionManager(session_ttl_seconds=60)
    alice = User(user_id="u-alice", email="alice@example.com", username="alice", password_hash="x")
    app.dependency_overrides[get_current_user] = lambda: alice
    app.dependency_overrides[get_terminal_manager] = lambda: mgr
    app.dependency_overrides[get_llm_provider] = lambda: _CaptureLLM()
    client = TestClient(app)
    try:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "app.js").write_text("const searchQuery = '';\n", encoding="utf-8")
            tok, _ = mgr.register_workspace("u-alice", str(root))
            res = client.post(
                "/api/codex",
                json={"message": "Check searchQuery", "history": [], "mode": "codex", "workspace_token": tok},
            )
            assert res.status_code == 200
            sys_prompts = "\n".join(m.content for m in captured if m.role == "system")
            assert "STRICT WORKSPACE SOURCE GROUNDING" in sys_prompts
            assert "Not verified in the supplied source." in sys_prompts
            assert "Never invent function names" in sys_prompts
            assert "trust the supplied source" in sys_prompts
    finally:
        app.dependency_overrides.clear()


def test_validate_codex_grounding_behavior():
    from backend.app.api.routes.codex import validate_codex_grounding

    ws_ctx = (
        "[Workspace File: todo.html]\n"
        "224: const searchEl = document.getElementById('search');\n"
        "242: let searchQuery = '';\n"
        "510: document.getElementById('clear-search').addEventListener('click', () => {\n"
        "511:   searchQuery = '';\n"
        "547: function renderTasks() { return []; }\n"
    )

    # 1. Valid citation & identifier -> unchanged
    ok_reply = "In todo.html:242, `searchQuery` is initialized and `renderTasks()` runs at line 547."
    assert validate_codex_grounding(ok_reply, ws_ctx) == ok_reply

    # 2. Fabricated function, DOM ID, and wrong line -> warning appended
    bad_reply = "At todo.html:58, `filterTasks()` clears `search-clear`."
    res_bad = validate_codex_grounding(bad_reply, ws_ctx)
    assert "**Source-grounding warning:**" in res_bad
    assert "`filterTasks()`" in res_bad
    assert "`search-clear`" in res_bad
    assert "todo.html:58" in res_bad

    # 3. Multiple files -> unqualified line citation is ambiguous
    multi_ctx = ws_ctx + "\n[Workspace File: app.js]\n10: const x = 1;\n"
    res_ambig = validate_codex_grounding("See line 10 for details.", multi_ctx)
    assert "**Source-grounding note:**" in res_ambig

    # 4. codex-diff / codex-command blocks preserved & workspace-free bypassed
    diff_reply = "```codex-diff\n{\"type\":\"codex_diff_proposal\",\"changes\":[{\"path\":\"todo.html\",\"proposed_content\":\"x\"}]}\n```"
    assert validate_codex_grounding(diff_reply, ws_ctx) == diff_reply
    assert validate_codex_grounding(bad_reply, "") == bad_reply

    # 5. Quoted identifiers and function calls with arguments
    ok_mixed = 'In todo.html:242, "searchQuery" and \'clear-search\' and `renderTasks(query)` are valid.'
    assert validate_codex_grounding(ok_mixed, ws_ctx) == ok_mixed

    bad_mixed = 'Uses "currentQuery", \'search-clear\', and `filterTasks(badArg)`.'
    res_mixed = validate_codex_grounding(bad_mixed, ws_ctx)
    assert '"currentQuery"' in res_mixed
    assert "'search-clear'" in res_mixed
    assert "`filterTasks(badArg)`" in res_mixed


def test_workspace_context_respects_file_and_char_limits():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for i in range(8):
            (root / f"mod_{i}.py").write_text(f"# module {i}\n" + ("a = 1\n" * 120), encoding="utf-8")

        ctx = read_workspace_context(str(root), "module", max_files=5, max_chars=2500)
        assert ctx.count("[Workspace File:") <= 5
        assert len(ctx) <= 2600


def test_workspace_context_blocks_symlink_escape():
    with tempfile.TemporaryDirectory() as ws_tmp, tempfile.TemporaryDirectory() as ext_tmp:
        root = Path(ws_tmp)
        ext = Path(ext_tmp)
        (root / "inside.py").write_text("inside_ok = True\n", encoding="utf-8")
        ext_file = ext / "outside.py"
        ext_file.write_text("OUTSIDE_SECRET = True\n", encoding="utf-8")

        link_path = root / "escape.py"
        try:
            os.symlink(ext_file, link_path)
        except (OSError, NotImplementedError):
            pytest.skip("Symlink creation is not permitted in this environment")

        ctx = read_workspace_context(str(root), "inside outside")
        assert "[Workspace File: inside.py]" in ctx
        assert "OUTSIDE_SECRET" not in ctx


def test_codex_endpoint_rejects_invalid_expired_and_cross_user_workspace_tokens():
    mgr = TerminalSessionManager(session_ttl_seconds=1)
    alice = User(user_id="u-alice", email="alice@example.com", username="alice", password_hash="x")

    app.dependency_overrides[get_current_user] = lambda: alice
    app.dependency_overrides[get_terminal_manager] = lambda: mgr
    client = TestClient(app)
    try:
        with tempfile.TemporaryDirectory() as tmp:
            # 1. Invalid token -> 404
            res_inv = client.post(
                "/api/codex",
                json={"message": "hi", "history": [], "mode": "codex", "workspace_token": "bad-token"},
            )
            assert res_inv.status_code == 404

            # 2. Cross-user token -> 404
            bob_tok, _ = mgr.register_workspace("u-bob", tmp)
            res_cross = client.post(
                "/api/codex",
                json={"message": "hi", "history": [], "mode": "codex", "workspace_token": bob_tok},
            )
            assert res_cross.status_code == 404

            # 3. Expired token -> 404
            alice_tok, _ = mgr.register_workspace("u-alice", tmp)
            time.sleep(1.1)
            res_exp = client.post(
                "/api/codex",
                json={"message": "hi", "history": [], "mode": "codex", "workspace_token": alice_tok},
            )
            assert res_exp.status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_workspace_context_query_aware_ranking():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "README.md").write_text("# MyCodeAI\nArchitecture overview.\n", encoding="utf-8")
        (root / "aaa_unrelated.py").write_text("x = 1\n", encoding="utf-8")
        (root / "auth_service.py").write_text("def authenticate_user(token):\n    return True\n", encoding="utf-8")
        (root / "session_mgr.py").write_text("def resolve_workspace(owner_id, token):\n    return '/ws'\n", encoding="utf-8")
        (root / "test_auth.py").write_text("def test_login():\n    assert True\n", encoding="utf-8")

        ctx_ws = read_workspace_context(str(root), "How does resolve_workspace work?", max_files=2)
        assert ctx_ws.startswith("[Workspace File: session_mgr.py]")

        ctx_arch = read_workspace_context(str(root), "Explain the project architecture", max_files=2)
        assert "[Workspace File: README.md]" in ctx_arch

        ctx_test = read_workspace_context(str(root), "Find the relevant tests", max_files=2)
        assert "[Workspace File: test_auth.py]" in ctx_test


def test_workspace_context_broad_repair_and_selector_search():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "index.html").write_text("<input id='search'/><button class='clear-search-btn'>X</button>\n", encoding="utf-8")
        (root / "style.css").write_text(".clear-search-btn { pointer-events: none; }\n", encoding="utf-8")
        (root / "app.js").write_text("document.querySelector('.clear-search-btn').addEventListener('click', () => {});\n", encoding="utf-8")
        (root / "notes.txt").write_text("unrelated notes\n", encoding="utf-8")

        ctx = read_workspace_context(str(root), "Search Clear Button (X) doesn't work. Find the cause and fix it.", max_files=3)
        assert "[Workspace Structure]" in ctx
        assert "[Workspace File: style.css]" in ctx
        assert "pointer-events: none" in ctx
        assert "[Workspace File: app.js]" in ctx


def test_codex_and_diff_propose_resolve_valid_workspace_token():
    from backend.app.api.dependencies import get_llm_provider
    from backend.app.llm.base import LLMResponse

    class _FakeLLM:
        provider_name = "mock"

        async def chat(self, messages):
            return LLMResponse(content="ok", model="mock", provider="mock", usage={})

    mgr = TerminalSessionManager(session_ttl_seconds=60)
    alice = User(user_id="u-alice", email="alice@example.com", username="alice", password_hash="x")

    app.dependency_overrides[get_current_user] = lambda: alice
    app.dependency_overrides[get_terminal_manager] = lambda: mgr
    app.dependency_overrides[get_llm_provider] = lambda: _FakeLLM()
    client = TestClient(app)
    try:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "app.py").write_text("def greet():\n    return 'hi'\n", encoding="utf-8")
            alice_tok, _ = mgr.register_workspace("u-alice", str(root))

            res_codex = client.post(
                "/api/codex",
                json={"message": "Explain greet", "history": [], "mode": "codex", "workspace_token": alice_tok},
            )
            assert res_codex.status_code == 200
            data_codex = res_codex.json()
            assert isinstance(data_codex.get("workspace_excerpts"), list)
            assert data_codex["workspace_excerpts"][0]["path"] == "app.py"
            assert "def greet():" in data_codex["workspace_excerpts"][0]["excerpt"]

            res_no_ws = client.post(
                "/api/codex",
                json={"message": "Hi", "history": [], "mode": "codex"},
            )
            assert res_no_ws.status_code == 200
            assert res_no_ws.json().get("workspace_excerpts") is None

            res_diff = client.post(
                "/api/codex/diff/propose",
                json={
                    "workspace_token": alice_tok,
                    "changes": [{"path": "app.py", "proposed_content": "def greet():\n    return 'hello'\n"}],
                },
            )
            assert res_diff.status_code == 200
            assert res_diff.json()["files"][0]["path"] == "app.py"
    finally:
        app.dependency_overrides.clear()


def test_workspace_context_diagnostic_logging(caplog):
    import logging

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "bad.bin").write_bytes(b"123")
        (root / ".env").write_text("SECRET=1\n", encoding="utf-8")
        (root / "empty.py").write_text("", encoding="utf-8")
        (root / "bad_utf8.py").write_bytes(b"\xff\xfe")
        (root / "null.py").write_bytes(b"a = 1\x00\n")

        with caplog.at_level(logging.WARNING, logger="mycodeai.codex"):
            ctx = read_workspace_context(str(root), "hello")
        assert ctx == ""
        assert any("workspace_context_empty" in r.message for r in caplog.records)
        assert any("discovered=5" in r.message and "included=0" in r.message for r in caplog.records)
