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

            # Workspace status endpoint: valid for Alice, 404 for invalid or cross-user
            st_ok = client.get(f"/api/terminal/workspace-status/{alice_tok}")
            assert st_ok.status_code == 200
            assert st_ok.json()["valid"] is True

            assert client.get("/api/terminal/workspace-status/bad-tok").status_code == 404
            bob_tok, _ = mgr.register_workspace("u-bob", str(root))
            assert client.get(f"/api/terminal/workspace-status/{bob_tok}").status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_codex_workspace_tools_and_bounded_loop():
    from backend.app.api.dependencies import get_llm_provider
    from backend.app.api.routes.codex import _execute_codex_tool, _parse_codex_tool_request
    from backend.app.llm.base import LLMResponse

    # Protocol validation
    assert _parse_codex_tool_request('```codex-tool\n{"tool":"search_files","query":"app.py"}\n```') == {"tool": "search_files", "query": "app.py"}
    assert _parse_codex_tool_request('```codex-tool\n{"tool":"unknown","query":"x"}\n```') is None
    assert _parse_codex_tool_request('```codex-tool\n{bad json\n```') is None
    assert _parse_codex_tool_request('```codex-tool\n{"tool":"search_files","query":"a"}\n```\n```codex-tool\n{"tool":"search_files","query":"b"}\n```') is None

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "app.py").write_text("def renderTasks():\n    return 1\n", encoding="utf-8")
        (root / ".env").write_text("SECRET=1\n", encoding="utf-8")

        assert "app.py" in _execute_codex_tool(str(root), {"tool": "search_files", "query": "app"})
        assert "renderTasks" in _execute_codex_tool(str(root), {"tool": "search_code", "query": "renderTasks"})
        assert "renderTasks" in _execute_codex_tool(str(root), {"tool": "search_symbols", "query": "renderTasks"})
        assert "1: def renderTasks():" in _execute_codex_tool(str(root), {"tool": "read_file", "path": "app.py"})
        assert "Error:" in _execute_codex_tool(str(root), {"tool": "read_file", "path": "../secret.txt"})
        assert "Error:" in _execute_codex_tool(str(root), {"tool": "read_file", "path": ".env"})

        # Bounded 2-round tool loop
        calls = {"n": 0}

        class _ToolLoopLLM:
            provider_name = "mock"

            async def chat(self, messages):
                calls["n"] += 1
                if calls["n"] == 1:
                    return LLMResponse(content='```codex-tool\n{"tool":"read_file","path":"app.py"}\n```', model="mock", provider="mock", usage={})
                return LLMResponse(content="Verified `renderTasks()` in app.py:1.", model="mock", provider="mock", usage={})

        mgr = TerminalSessionManager(session_ttl_seconds=60)
        alice = User(user_id="u-alice", email="alice@example.com", username="alice", password_hash="x")
        app.dependency_overrides[get_current_user] = lambda: alice
        app.dependency_overrides[get_terminal_manager] = lambda: mgr
        app.dependency_overrides[get_llm_provider] = lambda: _ToolLoopLLM()
        client = TestClient(app)
        try:
            tok, _ = mgr.register_workspace("u-alice", str(root))
            res = client.post("/api/codex", json={"message": "Check app.py", "history": [], "mode": "codex", "workspace_token": tok})
            assert res.status_code == 200
            assert calls["n"] == 2
            assert "renderTasks()" in res.json()["reply"]
        finally:
            app.dependency_overrides.clear()


def test_codex_tool_two_round_limit_and_third_rejected():
    from backend.app.api.dependencies import get_llm_provider
    from backend.app.llm.base import LLMResponse

    calls = {"n": 0}

    class _ThreeToolLLM:
        provider_name = "mock"

        async def chat(self, messages):
            calls["n"] += 1
            return LLMResponse(
                content='```codex-tool\n{"tool":"search_files","query":"app"}\n```',
                model="mock",
                provider="mock",
                usage={},
            )

    mgr = TerminalSessionManager(session_ttl_seconds=60)
    alice = User(user_id="u-alice", email="alice@example.com", username="alice", password_hash="x")
    app.dependency_overrides[get_current_user] = lambda: alice
    app.dependency_overrides[get_terminal_manager] = lambda: mgr
    app.dependency_overrides[get_llm_provider] = lambda: _ThreeToolLLM()
    client = TestClient(app)
    try:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "app.py").write_text("x = 1\n", encoding="utf-8")
            tok, _ = mgr.register_workspace("u-alice", str(root))
            res = client.post("/api/codex", json={"message": "loop", "history": [], "mode": "codex", "workspace_token": tok})
            assert res.status_code == 200
            assert calls["n"] == 3
            assert "Tool execution limit reached" in res.json()["reply"]
    finally:
        app.dependency_overrides.clear()


def test_codex_read_file_and_search_edge_cases():
    from backend.app.api.routes.codex import _execute_codex_tool, _parse_codex_tool_request

    # Protocol edge cases
    assert _parse_codex_tool_request('```codex-tool\n{"tool":"search_files","query":"a","extra":1}\n```') is None
    assert _parse_codex_tool_request('```codex-tool\n{"tool":"search_files","query":123}\n```') is None
    assert _parse_codex_tool_request("Ordinary prose mentioning codex-tool and search_files.") is None

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "big.py").write_text("x = 1\n" * 1000, encoding="utf-8")
        (root / "bin.py").write_bytes(b"\x00\x01\x02")
        (root / "node_modules").mkdir()
        (root / "node_modules" / "dep.js").write_text("function hiddenSym() {}\n", encoding="utf-8")

        # read_file edge cases
        big_out = _execute_codex_tool(str(root), {"tool": "read_file", "path": "big.py"})
        assert len(big_out) <= 4000
        assert "[Truncated to 4,000 chars]" in big_out
        assert "Error:" in _execute_codex_tool(str(root), {"tool": "read_file", "path": "missing.py"})
        assert "Error:" in _execute_codex_tool(str(root), {"tool": "read_file", "path": "bin.py"})
        assert "Error:" in _execute_codex_tool(str(root), {"tool": "read_file", "path": "C:/Windows/System32/drivers/etc/hosts"})

        # Search empty & excluded dirs
        assert _execute_codex_tool(str(root), {"tool": "search_files", "query": "nope"}) == "No matches found."
        assert _execute_codex_tool(str(root), {"tool": "search_code", "query": "hiddenSym"}) == "No matches found."
        assert _execute_codex_tool(str(root), {"tool": "search_symbols", "query": "hiddenSym"}) == "No matches found."


def test_deterministic_pre_retrieval_intent_and_context():
    from backend.app.api.dependencies import get_llm_provider
    from backend.app.api.routes.codex import _detect_workspace_pre_retrieval
    from backend.app.llm.base import LLMResponse

    assert _detect_workspace_pre_retrieval("Find the function that adds a todo item.") == {"tool": "search_symbols", "query": "todo"}
    assert _detect_workspace_pre_retrieval("Find where tasks are created.") == {"tool": "search_code", "query": "tasks"}
    assert _detect_workspace_pre_retrieval("Search the source code for addTodo.") == {"tool": "search_code", "query": "addTodo"}
    assert _detect_workspace_pre_retrieval(
        "Read the file containing the todo creation function.",
        [{"path": "app.html", "excerpt": "1: x", "truncated": False}],
    ) == {"tool": "read_file", "path": "app.html"}
    assert _detect_workspace_pre_retrieval(
        "Read the file containing the todo creation function.",
        [{"path": "a.js", "excerpt": "1: x", "truncated": False}, {"path": "b.js", "excerpt": "1: y", "truncated": False}],
    ) != {"tool": "read_file", "path": "a.js"}
    assert _detect_workspace_pre_retrieval("Explain what React hooks are.") is None
    assert _detect_workspace_pre_retrieval("Write a Python sorting function.") is None
    assert _detect_workspace_pre_retrieval("What is dependency injection?") is None

    captured_sys = []

    class _CaptureLLM:
        provider_name = "mock"

        async def chat(self, messages):
            captured_sys.extend(m.content for m in messages if m.role == "system")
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
            (root / "app.js").write_text("function addTodoItem() { return 1; }\n", encoding="utf-8")
            tok, _ = mgr.register_workspace("u-alice", str(root))
            res = client.post(
                "/api/codex",
                json={"message": "Search the source code for addTodoItem.", "history": [], "mode": "codex", "workspace_token": tok},
            )
            assert res.status_code == 200
            joined = "\n".join(captured_sys)
            assert "Pre-retrieval result (untrusted workspace data for search_code):" in joined
            assert "addTodoItem" in joined
    finally:
        app.dependency_overrides.clear()


def test_grounding_evidence_includes_pre_retrieval_and_tool_outputs():
    from backend.app.api.dependencies import get_llm_provider
    from backend.app.llm.base import LLMResponse

    class _PreRetLLM:
        provider_name = "mock"

        async def chat(self, messages):
            return LLMResponse(
                content="The function `addTodoItem` handles adding items, while `fakeMissingFn` does not.",
                model="mock",
                provider="mock",
                usage={},
            )

    mgr = TerminalSessionManager(session_ttl_seconds=60)
    alice = User(user_id="u-alice", email="alice@example.com", username="alice", password_hash="x")
    app.dependency_overrides[get_current_user] = lambda: alice
    app.dependency_overrides[get_terminal_manager] = lambda: mgr
    app.dependency_overrides[get_llm_provider] = lambda: _PreRetLLM()
    client = TestClient(app)
    try:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # Make file > 32 KB so initial context is fallback excerpt without addTodoItem
            lines = [f"// header {i}" for i in range(1, 2000)]
            lines.append("function addTodoItem() { return 1; }")
            (root / "app.js").write_text("\n".join(lines), encoding="utf-8")
            tok, _ = mgr.register_workspace("u-alice", str(root))
            res = client.post(
                "/api/codex",
                json={"message": "Search the source code for addTodoItem.", "history": [], "mode": "codex", "workspace_token": tok},
            )
            assert res.status_code == 200
            reply = res.json()["reply"]
            assert "`addTodoItem`" in reply
            assert "`fakeMissingFn`" in reply
            # addTodoItem came from pre_block so it must NOT be flagged; fakeMissingFn MUST be flagged
            warning_part = reply.split("**Source-grounding warning:**")[-1]
            assert "`addTodoItem`" not in warning_part
            assert "`fakeMissingFn`" in warning_part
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


def test_pre_retrieval_diagnostic_logging(caplog):
    import logging
    from unittest.mock import AsyncMock, MagicMock, patch
    from fastapi.testclient import TestClient
    from backend.app.main import app
    from backend.app.api.routes.codex import get_current_user

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        secret_marker = "SECRET_SOURCE_BODY_DO_NOT_LOG"
        (root / "todo.js").write_text(
            f"function addTodoItem(text) {{ return '{secret_marker}'; }}\n",
            encoding="utf-8",
        )
        fake_user = MagicMock(id="u1", username="tester")
        fake_user = MagicMock(id="u1", username="tester")
        fake_llm = MagicMock()
        fake_llm.chat = AsyncMock(return_value=MagicMock(content="Found `addTodoItem`.", model="qwen3", usage={}))
        app.dependency_overrides[get_current_user] = lambda: fake_user
        try:
            with patch.object(TerminalSessionManager, "resolve_workspace", return_value=str(root)), \
                 patch("backend.app.api.routes.codex.get_llm_provider", return_value=fake_llm), \
                 caplog.at_level(logging.INFO, logger="mycodeai.codex"):
                client = TestClient(app)
                resp = client.post(
                    "/api/codex",
                    json={"message": "Find the function that adds a todo item.", "workspace_token": "tok"},
                )
            assert resp.status_code == 200
            msgs = [r.message for r in caplog.records]
            assert any("codex_pre_retrieval_detect" in m and "detected=True" in m for m in msgs)
            assert any("codex_pre_retrieval_exec" in m and "has_addTodoItem_raw=True" in m for m in msgs)
            assert all(secret_marker not in m for m in msgs)
        finally:
            app.dependency_overrides.clear()


def test_action_fallback_patterns_and_codex_integration():
    from unittest.mock import AsyncMock, MagicMock, patch
    from fastapi.testclient import TestClient
    from backend.app.main import app
    from backend.app.api.routes.codex import _action_fallback_patterns, get_current_user

    assert _action_fallback_patterns("Find the function that adds a todo item.")[0] == "addEventListener('submit'"
    assert _action_fallback_patterns("Where does the delete button work?")[0] == "addEventListener('click'"
    assert _action_fallback_patterns("Where is a task marked complete?")[0] == "toggleTask"
    assert _action_fallback_patterns("Find the code that saves tasks.")[0] == "saveTasks"
    assert _action_fallback_patterns("What is dependency injection?") == []

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / ".env").write_text("SECRET=1\n", encoding="utf-8")
        nm = root / "node_modules"
        nm.mkdir()
        (nm / "ignored.html").write_text("<script>taskForm.addEventListener('submit', () => {});</script>\n", encoding="utf-8")
        (root / "todo.html").write_text(
            "<html><body><script>\n"
            "taskForm.addEventListener('submit', (e) => {\n"
            "  tasks.unshift(newTask);\n"
            "});\n"
            "</script></body></html>\n",
            encoding="utf-8",
        )

        fake_user = MagicMock(id="u1", username="tester")
        fake_llm = MagicMock()
        fake_llm.chat = AsyncMock(
            return_value=MagicMock(content="The submit handler is on `taskForm`.", model="qwen3", usage={})
        )
        app.dependency_overrides[get_current_user] = lambda: fake_user
        try:
            with patch.object(TerminalSessionManager, "resolve_workspace", return_value=str(root)), \
                 patch("backend.app.api.routes.codex.get_llm_provider", return_value=fake_llm):
                client = TestClient(app)
                resp = client.post(
                    "/api/codex",
                    json={"message": "Find the function that adds a todo item.", "workspace_token": "tok"},
                )
            assert resp.status_code == 200
            reply = resp.json()["reply"]
            if "**Source-grounding warning:**" in reply:
                assert "`taskForm`" not in reply.split("**Source-grounding warning:**")[-1]
        finally:
            app.dependency_overrides.clear()


def test_extract_handler_window_bounds_and_security():
    from backend.app.api.routes.codex import _extract_handler_window

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / ".env").write_text("taskForm.addEventListener('submit', () => {});\n", encoding="utf-8")
        nm = root / "node_modules"
        nm.mkdir()
        (nm / "lib.js").write_text("taskForm.addEventListener('submit', () => {});\n", encoding="utf-8")

        # Build a realistic todo.html with nested braces and tasks.unshift(newTask)
        lines = ["<html><body><script>"]
        lines.append("taskForm.addEventListener('submit', (e) => {")
        lines.append("  e.preventDefault();")
        lines.append("  if (true) {")
        lines.append("    const newTask = { id: 1 };")
        lines.append("    tasks.unshift(newTask);")
        lines.append("  }")
        lines.append("});")
        lines.append("</script></body></html>")
        (root / "todo.html").write_text("\n".join(lines), encoding="utf-8")

        win = _extract_handler_window(str(root), "todo.html:2: taskForm.addEventListener('submit', (e) => {")
        assert win is not None
        assert "[Workspace File: todo.html]" in win
        assert "2: taskForm.addEventListener('submit', (e) => {" in win
        assert "6:     tasks.unshift(newTask);" in win
        assert "8: });" in win
        assert "9: </script>" not in win  # stopped at handler closing brace

        # Unrecognized match returns None
        assert _extract_handler_window(str(root), "todo.html:3: e.preventDefault();") is None
        # Missing, sensitive, excluded, traversal rejected
        assert _extract_handler_window(str(root), "missing.html:1: addEventListener('submit'") is None
        assert _extract_handler_window(str(root), ".env:1: taskForm.addEventListener('submit'") is None
        assert _extract_handler_window(str(root), "node_modules/lib.js:1: taskForm.addEventListener('submit'") is None
        assert _extract_handler_window(str(root), "../outside.html:1: taskForm.addEventListener('submit'") is None


def test_error_context_extraction_security_and_codex_integration(caplog):
    import logging
    from unittest.mock import AsyncMock, MagicMock, patch
    from fastapi.testclient import TestClient
    from backend.app.main import app
    from backend.app.api.routes.codex import (
        _extract_error_locations,
        _retrieve_error_context,
        get_current_user,
    )

    assert _extract_error_locations('File "backend/app.py", line 42, in login') == [("backend/app.py", 42)]
    assert _extract_error_locations("at Login (src/Login.jsx:25:10)") == [("src/Login.jsx", 25)]
    assert _extract_error_locations("src/App.tsx(42,15): error TS2304") == [("src/App.tsx", 42)]
    assert _extract_error_locations("ERROR in src/App.tsx") == [("src/App.tsx", None)]
    assert _extract_error_locations("todo(1).html:415") == [("todo(1).html", 415)]
    assert _extract_error_locations("ERROR in todo(1).html") == [("todo(1).html", None)]
    assert _extract_error_locations("Hello, how are you?") == []

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "src").mkdir()
        (root / "src" / "app.py").write_text(
            "\n".join(f"line_{i} = {i}" for i in range(1, 31)),
            encoding="utf-8",
        )
        (root / ".env").write_text("SECRET=1\n", encoding="utf-8")

        out, stats = _retrieve_error_context(
            str(root),
            'File "src/app.py", line 15, in run\nFile "../secret.py", line 1\nFile ".env", line 1\nsrc/app.py:999',
        )
        assert stats["verified"] == 1
        assert stats["rejected"] == 2
        assert "[Workspace File: src/app.py]" in out
        assert "15: line_15 = 15" in out
        assert "SECRET=1" not in out

        fake_user = MagicMock(id="u1", username="tester")
        fake_llm = MagicMock()
        fake_llm.chat = AsyncMock(return_value=MagicMock(content="Check `line_15`.", model="qwen3", usage={}))
        app.dependency_overrides[get_current_user] = lambda: fake_user
        try:
            with patch.object(TerminalSessionManager, "resolve_workspace", return_value=str(root)), \
                 patch("backend.app.api.routes.codex.get_llm_provider", return_value=fake_llm), \
                 caplog.at_level(logging.INFO, logger="mycodeai.codex"):
                client = TestClient(app)
                resp = client.post(
                    "/api/codex",
                    json={"message": 'Traceback: File "src/app.py", line 15, in run', "workspace_token": "tok"},
                )
            assert resp.status_code == 200
            assert any("codex_error_context" in r.message and "verified=1" in r.message for r in caplog.records)
        finally:
            app.dependency_overrides.clear()


def test_parenthesized_filename_and_enclosing_handler_lookback():
    from backend.app.api.routes.codex import (
        _detect_workspace_pre_retrieval,
        _extract_handler_window,
    )

    req = _detect_workspace_pre_retrieval("Inspect the code in todo(1).html")
    assert req == {"tool": "read_file", "path": "todo(1).html"}

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "todo(1).html").write_text(
            "<html><body><script>\n"
            "taskForm.addEventListener('submit', (e) => {\n"
            "  e.preventDefault();\n"
            "  const newTask = { id: 1 };\n"
            "  tasks.unshift(newTask);\n"
            "});\n"
            "</script></body></html>\n",
            encoding="utf-8",
        )
        win = _extract_handler_window(str(root), "todo(1).html:5:   tasks.unshift(newTask);")
        assert win is not None
        assert "2: taskForm.addEventListener('submit', (e) => {" in win
        assert "5:   tasks.unshift(newTask);" in win
        assert "6: });" in win


def test_kebab_case_dom_id_and_event_handler_connection(caplog):
    import logging
    from unittest.mock import AsyncMock, MagicMock, patch
    from fastapi.testclient import TestClient
    from backend.app.main import app
    from backend.app.api.routes.codex import _detect_workspace_pre_retrieval, get_current_user

    assert _detect_workspace_pre_retrieval("Find the click handler for theme-toggle") == {
        "tool": "search_code",
        "query": "theme-toggle",
    }
    assert _detect_workspace_pre_retrieval("Find the submit handler for task-form") == {
        "tool": "search_code",
        "query": "task-form",
    }
    assert _detect_workspace_pre_retrieval("Find the function themeToggle in the code") == {
        "tool": "search_symbols",
        "query": "themeToggle",
    }
    assert _detect_workspace_pre_retrieval("Find the function task_list in the code") == {
        "tool": "search_symbols",
        "query": "task_list",
    }
    # Ordinary hyphenated English phrase must not become a kebab-case code query
    eng_req = _detect_workspace_pre_retrieval("Find the event-handler code for tasks")
    assert eng_req is None or eng_req.get("query") != "event-handler"

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "todo.html").write_text(
            "<html><body>\n"
            "<button id=\"theme-toggle\">Toggle</button>\n"
            "<script>\n"
            "const themeToggle = document.getElementById('theme-toggle');\n"
            "const otherVar = 1;\n"
            "themeToggle.addEventListener('click', () => {\n"
            "  document.documentElement.classList.toggle('dark');\n"
            "});\n"
            "</script></body></html>\n",
            encoding="utf-8",
        )
        fake_user = MagicMock(id="u1", username="tester")
        fake_llm = MagicMock()
        fake_llm.chat = AsyncMock(
            return_value=MagicMock(content="The `themeToggle` click handler toggles `dark`.", model="qwen3", usage={})
        )
        app.dependency_overrides[get_current_user] = lambda: fake_user
        try:
            with patch.object(TerminalSessionManager, "resolve_workspace", return_value=str(root)), \
                 patch("backend.app.api.routes.codex.get_llm_provider", return_value=fake_llm), \
                 caplog.at_level(logging.INFO, logger="mycodeai.codex"):
                client = TestClient(app)
                resp = client.post(
                    "/api/codex",
                    json={
                        "message": "Find the JavaScript code that registers the click event listener for id theme-toggle.",
                        "workspace_token": "tok",
                    },
                )
            assert resp.status_code == 200
            reply = resp.json()["reply"]
            assert "**Source-grounding warning:**" not in reply
            assert any("codex_pre_retrieval_detect" in r.message and "query='theme-toggle'" in r.message for r in caplog.records)
        finally:
            app.dependency_overrides.clear()


def test_improved_code_question_detection_and_followups():
    from types import SimpleNamespace
    from backend.app.api.routes.codex import _detect_workspace_pre_retrieval

    assert _detect_workspace_pre_retrieval("Show the complete callback that runs when theme-toggle is clicked.") == {
        "tool": "search_code",
        "query": "theme-toggle",
    }
    assert _detect_workspace_pre_retrieval("Which code changes the theme?") == {
        "tool": "search_code",
        "query": "theme",
    }
    assert _detect_workspace_pre_retrieval("What does tasks.unshift(newTask) do?") == {
        "tool": "search_code",
        "query": "tasks.unshift",
    }
    assert _detect_workspace_pre_retrieval("Explain how a todo item is created.") == {
        "tool": "search_code",
        "query": "todo",
    }
    assert _detect_workspace_pre_retrieval("Find the function that adds a todo item.") == {
        "tool": "search_symbols",
        "query": "todo",
    }

    # Follow-up reusing recent user referent, and explicit override
    hist = [
        SimpleNamespace(role="user", content="Find the click handler for theme-toggle"),
        SimpleNamespace(role="assistant", content="It is on themeToggle."),
    ]
    assert _detect_workspace_pre_retrieval("Show the complete callback.", history=hist) == {
        "tool": "search_code",
        "query": "theme-toggle",
    }
    assert _detect_workspace_pre_retrieval("Show the callback for task-form", history=hist) == {
        "tool": "search_code",
        "query": "task-form",
    }
    assert _detect_workspace_pre_retrieval("Show the complete callback.", history=[]) is None

    # General-education guard
    assert _detect_workspace_pre_retrieval("What is JavaScript?") is None
    assert _detect_workspace_pre_retrieval("Explain event-driven programming.") is None


def test_search_code_action_fallback_and_multi_topic_followup(caplog):
    import logging
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, MagicMock, patch
    from fastapi.testclient import TestClient
    from backend.app.main import app
    from backend.app.api.routes.codex import _detect_workspace_pre_retrieval, get_current_user

    multi_hist = [
        SimpleNamespace(role="user", content="Show the complete callback that runs when theme-toggle is clicked."),
        SimpleNamespace(role="assistant", content="Theme callback details."),
        SimpleNamespace(role="user", content="What does tasks.unshift(newTask) do?"),
        SimpleNamespace(role="assistant", content="Unshift details."),
        SimpleNamespace(role="user", content="Explain how a todo item is created."),
        SimpleNamespace(role="assistant", content="Todo creation details."),
    ]
    assert _detect_workspace_pre_retrieval("Show the complete callback.", history=multi_hist) == {
        "tool": "search_code",
        "query": "theme-toggle",
    }

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "todo.html").write_text(
            "<html><body><script>\n"
            "taskForm.addEventListener('submit', (e) => {\n"
            "  tasks.unshift(newTask);\n"
            "});\n"
            "</script></body></html>\n",
            encoding="utf-8",
        )
        fake_user = MagicMock(id="u1", username="tester")
        fake_llm = MagicMock()
        fake_llm.chat = AsyncMock(
            return_value=MagicMock(content="Created via `taskForm` submit handler.", model="qwen3", usage={})
        )
        app.dependency_overrides[get_current_user] = lambda: fake_user
        try:
            with patch.object(TerminalSessionManager, "resolve_workspace", return_value=str(root)), \
                 patch("backend.app.api.routes.codex.get_llm_provider", return_value=fake_llm), \
                 caplog.at_level(logging.INFO, logger="mycodeai.codex"):
                client = TestClient(app)
                resp = client.post(
                    "/api/codex",
                    json={"message": "Explain how a todo item is created.", "workspace_token": "tok"},
                )
            assert resp.status_code == 200
            assert any(
                "codex_pre_retrieval_exec" in r.message and "matches=4" in r.message
                for r in caplog.records
            )
        finally:
            app.dependency_overrides.clear()


def test_inner_statement_expands_enclosing_handler_in_codex(caplog):
    import logging
    from unittest.mock import AsyncMock, MagicMock, patch
    from fastapi.testclient import TestClient
    from backend.app.main import app
    from backend.app.api.routes.codex import get_current_user

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "todo.html").write_text(
            "<html><body><script>\n"
            "taskForm.addEventListener('submit', (e) => {\n"
            "  e.preventDefault();\n"
            "  const newTask = { id: 1, text: 'a' };\n"
            "  tasks.unshift(newTask);\n"
            "  saveTasks();\n"
            "  renderTasks();\n"
            "});\n"
            "</script></body></html>\n",
            encoding="utf-8",
        )
        fake_user = MagicMock(id="u1", username="tester")
        fake_llm = MagicMock()
        fake_llm.chat = AsyncMock(
            return_value=MagicMock(content="Inserts `newTask` at the beginning.", model="qwen3", usage={})
        )
        app.dependency_overrides[get_current_user] = lambda: fake_user
        try:
            with patch.object(TerminalSessionManager, "resolve_workspace", return_value=str(root)), \
                 patch("backend.app.api.routes.codex.get_llm_provider", return_value=fake_llm), \
                 caplog.at_level(logging.INFO, logger="mycodeai.codex"):
                client = TestClient(app)
                resp = client.post(
                    "/api/codex",
                    json={"message": "What does tasks.unshift(newTask) do?", "workspace_token": "tok"},
                )
            assert resp.status_code == 200
            assert any(
                "codex_pre_retrieval_exec" in r.message and "matches=8" in r.message
                for r in caplog.records
            )
        finally:
            app.dependency_overrides.clear()
