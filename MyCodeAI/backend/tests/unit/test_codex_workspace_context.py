import os
import tempfile
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app.api.dependencies import get_llm_provider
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
            assert "CODE EXPLANATION ACCURACY" in sys_prompts
            assert "exact source execution order" in sys_prompts
            assert "unshift() inserts at the beginning" in sys_prompts
            assert "push() appends at the end" in sys_prompts
            assert "Never describe object initialization and array insertion as the same operation" in sys_prompts
            assert "do not invent functions, storage operations, or execution steps" in sys_prompts
            assert "Verbatim source reproduction" in sys_prompts
            assert "reproduce the retrieved source faithfully" in sys_prompts
            assert "do not replace it with illustrative code" in sys_prompts
            assert "DIRECT CODE GENERATION" in sys_prompts
            assert "answer directly, put requested code first" in sys_prompts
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

    from backend.app.api.routes.codex import get_current_user
    from backend.app.main import app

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
        fake_llm.chat = AsyncMock(return_value=MagicMock(content="Found `addTodoItem`.", model="qwen3", provider="ollama", usage={}))
        app.dependency_overrides[get_current_user] = lambda: fake_user
        app.dependency_overrides[get_llm_provider] = lambda: fake_llm
        try:
            with patch.object(TerminalSessionManager, "resolve_workspace", return_value=str(root)), \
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

    from backend.app.api.dependencies import get_llm_provider
    from backend.app.api.routes.codex import _action_fallback_patterns, get_current_user
    from backend.app.main import app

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
            return_value=MagicMock(content="The submit handler is on `taskForm`.", model="qwen3", provider="ollama", usage={})
        )
        app.dependency_overrides[get_current_user] = lambda: fake_user
        app.dependency_overrides[get_llm_provider] = lambda: fake_llm
        try:
            with patch.object(TerminalSessionManager, "resolve_workspace", return_value=str(root)):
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

    from backend.app.api.routes.codex import (
        _extract_error_locations,
        _retrieve_error_context,
        get_current_user,
    )
    from backend.app.main import app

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
        fake_llm.chat = AsyncMock(return_value=MagicMock(content="Check `line_15`.", model="qwen3", provider="ollama", usage={}))
        app.dependency_overrides[get_current_user] = lambda: fake_user
        app.dependency_overrides[get_llm_provider] = lambda: fake_llm
        try:
            with patch.object(TerminalSessionManager, "resolve_workspace", return_value=str(root)), \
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

    from backend.app.api.routes.codex import _detect_workspace_pre_retrieval, get_current_user
    from backend.app.main import app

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
            return_value=MagicMock(content="The `themeToggle` click handler toggles `dark`.", model="qwen3", provider="ollama", usage={})
        )
        app.dependency_overrides[get_current_user] = lambda: fake_user
        app.dependency_overrides[get_llm_provider] = lambda: fake_llm
        try:
            with patch.object(TerminalSessionManager, "resolve_workspace", return_value=str(root)), \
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

    from backend.app.api.routes.codex import _detect_workspace_pre_retrieval, get_current_user
    from backend.app.main import app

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
            return_value=MagicMock(content="Created via `taskForm` submit handler.", model="qwen3", provider="ollama", usage={})
        )
        app.dependency_overrides[get_current_user] = lambda: fake_user
        app.dependency_overrides[get_llm_provider] = lambda: fake_llm
        try:
            with patch.object(TerminalSessionManager, "resolve_workspace", return_value=str(root)), \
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

    from backend.app.api.routes.codex import get_current_user
    from backend.app.main import app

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
            return_value=MagicMock(content="Inserts `newTask` at the beginning.", model="qwen3", provider="ollama", usage={})
        )
        app.dependency_overrides[get_current_user] = lambda: fake_user
        app.dependency_overrides[get_llm_provider] = lambda: fake_llm
        try:
            with patch.object(TerminalSessionManager, "resolve_workspace", return_value=str(root)), \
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


def test_deterministic_verbatim_source_delivery():
    from unittest.mock import AsyncMock, MagicMock, patch

    from fastapi.testclient import TestClient

    from backend.app.api.dependencies import get_llm_provider
    from backend.app.api.routes.codex import _is_verbatim_source_request, get_current_user
    from backend.app.main import app

    assert _is_verbatim_source_request("Show the complete callback.") is True
    assert _is_verbatim_source_request("Display the full function.") is True
    assert _is_verbatim_source_request("Explain how this callback works.") is False
    assert _is_verbatim_source_request("What does tasks.unshift(newTask) do?") is False
    assert _is_verbatim_source_request("Write a new callback.") is False

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        callback_src = (
            "taskForm.addEventListener('submit', (e) => {\n"
            "  e.preventDefault();\n"
            "  tasks.unshift(newTask);\n"
            "});"
        )
        (root / "todo.html").write_text(
            f"<html><body><script>\n{callback_src}\n</script></body></html>\n",
            encoding="utf-8",
        )
        fake_user = MagicMock(id="u1", username="tester")
        fake_llm = MagicMock()
        fake_llm.chat = AsyncMock(
            return_value=MagicMock(content="LLM explanation.", model="qwen3", provider="ollama", usage={})
        )
        app.dependency_overrides[get_current_user] = lambda: fake_user
        app.dependency_overrides[get_llm_provider] = lambda: fake_llm
        try:
            with patch.object(TerminalSessionManager, "resolve_workspace", return_value=str(root)):
                client = TestClient(app)
                # 1. Explicit complete-source request -> deterministic delivery (no LLM call)
                resp1 = client.post(
                    "/api/codex",
                    json={
                        "message": "Show the complete callback that creates a todo item.",
                        "workspace_token": "tok",
                        "history": [{"role": "user", "content": "const taskForm = oldHistory();"}],
                    },
                )
                assert resp1.status_code == 200
                data1 = resp1.json()
                assert data1["model"] == "deterministic-source"
                assert callback_src in data1["reply"]
                assert "oldHistory" not in data1["reply"]
                assert "**Source-grounding warning:**" not in data1["reply"]
                assert fake_llm.chat.call_count == 0

                # 2. Ordinary explanation -> uses existing LLM path
                resp2 = client.post(
                    "/api/codex",
                    json={"message": "Explain how a todo item is created.", "workspace_token": "tok"},
                )
                assert resp2.status_code == 200
                assert fake_llm.chat.call_count == 1
        finally:
            app.dependency_overrides.clear()


def test_extra_evidence_preserved_when_prefix_in_workspace_context():
    from unittest.mock import AsyncMock, MagicMock, patch

    from fastapi.testclient import TestClient

    from backend.app.api.dependencies import get_llm_provider
    from backend.app.api.routes.codex import get_current_user
    from backend.app.main import app

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "todo.html").write_text(
            "<html><body><script>\n"
            "taskForm.addEventListener('submit', (e) => {\n"
            "  e.preventDefault();\n"
            "  tasks.unshift(newTask);\n"
            "  emptyState.classList.add('hidden');\n"
            "});\n"
            "</script></body></html>\n",
            encoding="utf-8",
        )
        fake_user = MagicMock(id="u1", username="tester")
        fake_llm = MagicMock()
        fake_llm.chat = AsyncMock(
            return_value=MagicMock(
                content="Updates `tasks` and toggles `hidden`.",
                model="qwen3",
                provider="ollama",
                usage={},
            )
        )
        app.dependency_overrides[get_current_user] = lambda: fake_user
        app.dependency_overrides[get_llm_provider] = lambda: fake_llm
        try:
            with patch.object(TerminalSessionManager, "resolve_workspace", return_value=str(root)):
                client = TestClient(app)
                resp = client.post(
                    "/api/codex",
                    json={"message": "Explain how a todo item is created.", "workspace_token": "tok"},
                )
            assert resp.status_code == 200
            reply = resp.json()["reply"]
            assert "**Source-grounding warning:**" not in reply
        finally:
            app.dependency_overrides.clear()


def test_followup_fallthrough_and_workspace_language_context():
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, MagicMock, patch

    from fastapi.testclient import TestClient

    from backend.app.api.dependencies import get_llm_provider
    from backend.app.api.routes.codex import _detect_workspace_pre_retrieval, get_current_user
    from backend.app.main import app

    # 1. Explicit topic in callback request falls through to topic retrieval
    assert _detect_workspace_pre_retrieval("Show the complete callback that creates a todo item.", history=[]) == {
        "tool": "search_code",
        "query": "todo",
    }
    # 2. Short anaphoric follow-up without history returns None
    assert _detect_workspace_pre_retrieval("Show the complete callback.", history=[]) is None
    # 3. Short anaphoric follow-up with history still resolves referent
    hist = [SimpleNamespace(role="user", content="Find the click handler for theme-toggle")]
    assert _detect_workspace_pre_retrieval("Show the complete callback.", history=hist) == {
        "tool": "search_code",
        "query": "theme-toggle",
    }

    # 4. Workspace language context injected for active HTML/JS workspace
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "todo.html").write_text("<html><body><script>const x = 1;</script></body></html>\n", encoding="utf-8")
        fake_user = MagicMock(id="u1", username="tester")
        fake_llm = MagicMock()
        fake_llm.chat = AsyncMock(
            return_value=MagicMock(content="```js\nfunction validateEmail(e) { return true; }\n```", model="qwen3", provider="ollama", usage={})
        )
        app.dependency_overrides[get_current_user] = lambda: fake_user
        app.dependency_overrides[get_llm_provider] = lambda: fake_llm
        try:
            with patch.object(TerminalSessionManager, "resolve_workspace", return_value=str(root)):
                client = TestClient(app)
                resp = client.post(
                    "/api/codex",
                    json={"message": "Write a callback that validates an email address.", "workspace_token": "tok"},
                )
            assert resp.status_code == 200
            sys_prompt = "\n".join(m.content for m in fake_llm.chat.call_args[0][0] if m.role == "system")
            assert "WORKSPACE LANGUAGE: The active workspace primarily uses JavaScript." in sys_prompt
        finally:
            app.dependency_overrides.clear()


def test_history_relevance_filtering_and_workspace_language_priority():
    from unittest.mock import AsyncMock, MagicMock, patch

    from fastapi.testclient import TestClient

    from backend.app.api.dependencies import get_llm_provider
    from backend.app.api.routes.codex import get_current_user
    from backend.app.main import app

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "todo.html").write_text("<html><body><script>const x = 1;</script></body></html>\n", encoding="utf-8")
        fake_user = MagicMock(id="u1", username="tester")
        fake_llm = MagicMock()
        fake_llm.chat = AsyncMock(
            return_value=MagicMock(content="ok", model="qwen3", provider="ollama", usage={})
        )
        app.dependency_overrides[get_current_user] = lambda: fake_user
        app.dependency_overrides[get_llm_provider] = lambda: fake_llm
        history = [
            {"role": "user", "content": "Write an email validator."},
            {"role": "assistant", "content": "```python\ndef validate_email(e):\n    return '@' in e\n```"},
            {"role": "user", "content": "What does todo.html do?"},
            {"role": "assistant", "content": "It renders a task list."},
        ]
        try:
            with patch.object(TerminalSessionManager, "resolve_workspace", return_value=str(root)):
                client = TestClient(app)
                # Test A & G: Unrelated Python code block excluded, relevant explanation preserved
                resp1 = client.post(
                    "/api/codex",
                    json={
                        "message": "Write a callback for task creation.",
                        "workspace_token": "tok",
                        "history": history,
                    },
                )
                assert resp1.status_code == 200
                sent1 = "\n".join(m.content for m in fake_llm.chat.call_args[0][0])
                assert "def validate_email" not in sent1
                assert "It renders a task list." in sent1

                # Test B & D: Explicit Python follow-up preserves Python history
                resp2 = client.post(
                    "/api/codex",
                    json={
                        "message": "Modify the Python function you just wrote.",
                        "workspace_token": "tok",
                        "history": history,
                    },
                )
                assert resp2.status_code == 200
                sent2 = "\n".join(m.content for m in fake_llm.chat.call_args[0][0])
                assert "def validate_email" in sent2
        finally:
            app.dependency_overrides.clear()


def test_natural_followup_cues_preserve_python_history():
    from unittest.mock import AsyncMock, MagicMock, patch

    from fastapi.testclient import TestClient

    from backend.app.api.dependencies import get_llm_provider
    from backend.app.api.routes.codex import get_current_user
    from backend.app.main import app

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "todo.html").write_text("<html><body><script>const x = 1;</script></body></html>\n", encoding="utf-8")
        fake_user = MagicMock(id="u1", username="tester")
        fake_llm = MagicMock()
        fake_llm.chat = AsyncMock(
            return_value=MagicMock(content="ok", model="qwen3", provider="ollama", usage={})
        )
        app.dependency_overrides[get_current_user] = lambda: fake_user
        app.dependency_overrides[get_llm_provider] = lambda: fake_llm
        history = [
            {"role": "user", "content": "Write an email validator."},
            {"role": "assistant", "content": "```python\ndef validate_email(e):\n    return '@' in e\n```"},
        ]
        try:
            with patch.object(TerminalSessionManager, "resolve_workspace", return_value=str(root)):
                client = TestClient(app)
                for msg in (
                    "Can you improve this callback?",
                    "Add error handling to it.",
                    "What does this function do?",
                    "Fix the code you gave me.",
                ):
                    resp = client.post(
                        "/api/codex",
                        json={"message": msg, "workspace_token": "tok", "history": history},
                    )
                    assert resp.status_code == 200
                    sent = "\n".join(m.content for m in fake_llm.chat.call_args[0][0])
                    assert "def validate_email" in sent, f"Expected Python history preserved for: {msg}"

                # Generic "improve" without historical referent still excludes unrelated Python
                resp_new = client.post(
                    "/api/codex",
                    json={
                        "message": "Improve task sorting in todo.html",
                        "workspace_token": "tok",
                        "history": history,
                    },
                )
                assert resp_new.status_code == 200
                sent_new = "\n".join(m.content for m in fake_llm.chat.call_args[0][0])
                assert "def validate_email" not in sent_new
        finally:
            app.dependency_overrides.clear()


def test_four_reliability_corrections():
    from unittest.mock import AsyncMock, MagicMock, patch

    from fastapi.testclient import TestClient

    from backend.app.api.dependencies import get_llm_provider
    from backend.app.api.routes.codex import _detect_workspace_pre_retrieval, get_current_user
    from backend.app.main import app

    # 1. Generic "do" must not become a symbol-search query
    assert _detect_workspace_pre_retrieval("What does this function do?") is None

    # 2. Explicit filename references route to read_file / search_files
    assert _detect_workspace_pre_retrieval("Improve task sorting in todo.html.") == {
        "tool": "read_file",
        "path": "todo.html",
    }
    assert _detect_workspace_pre_retrieval("Find which file contains createTask")["tool"] == "search_files"

    # 3. Conversation-generated function explanation avoids false workspace warning
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "todo.html").write_text("<html><body><script>const x = 1;</script></body></html>\n", encoding="utf-8")
        fake_user = MagicMock(id="u1", username="tester")
        fake_llm = MagicMock()
        fake_llm.chat = AsyncMock(
            return_value=MagicMock(
                content="`validateEmail(email)` checks whether `email` contains `@`.",
                model="qwen3",
                provider="ollama",
                usage={},
            )
        )
        app.dependency_overrides[get_current_user] = lambda: fake_user
        app.dependency_overrides[get_llm_provider] = lambda: fake_llm
        history = [
            {"role": "user", "content": "Write an email validator."},
            {"role": "assistant", "content": "```javascript\nfunction validateEmail(email) { return email.includes('@'); }\n```"},
        ]
        try:
            with patch.object(TerminalSessionManager, "resolve_workspace", return_value=str(root)):
                client = TestClient(app)
                resp = client.post(
                    "/api/codex",
                    json={"message": "What does this function do?", "workspace_token": "tok", "history": history},
                )
            assert resp.status_code == 200
            reply = resp.json()["reply"]
            assert "**Source-grounding warning:**" not in reply
            sys_prompt = "\n".join(m.content for m in fake_llm.chat.call_args[0][0] if m.role == "system")
            assert "answer directly, put requested code first" in sys_prompt
        finally:
            app.dependency_overrides.clear()


def test_verbatim_file_delivery_and_svg_css_allowlist():
    from unittest.mock import AsyncMock, MagicMock, patch

    from fastapi.testclient import TestClient

    from backend.app.api.dependencies import get_llm_provider
    from backend.app.api.routes.codex import (
        _is_verbatim_source_request,
        get_current_user,
        validate_codex_grounding,
    )
    from backend.app.main import app

    assert _is_verbatim_source_request("Read todo.html") is True
    assert _is_verbatim_source_request("Show me todo.html") is True
    assert _is_verbatim_source_request("Display the contents of todo.html") is True
    assert _is_verbatim_source_request("Improve task sorting in todo.html.") is False

    # SVG/CSS allowlist does not flag standard values, but still flags unknown identifiers
    ws_ev = "[Workspace File: todo.html]\n1: <svg></svg>"
    ok_reply = validate_codex_grounding(
        "Uses `currentColor`, `round`, `butt`, `square`, `none`, `evenodd`, `nonzero`.",
        ws_ev,
    )
    assert "**Source-grounding warning:**" not in ok_reply
    bad_reply = validate_codex_grounding("Calls `missingProjectFn` with `currentColor`.", ws_ev)
    assert "`missingProjectFn`" in bad_reply
    assert "`currentColor`" not in bad_reply.split("**Source-grounding warning:**")[-1]

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        body = "\n".join(f"const line_{i} = {i};" for i in range(1, 120))
        (root / "todo.html").write_text(f"<script>\n{body}\n</script>\n", encoding="utf-8")
        fake_user = MagicMock(id="u1", username="tester")
        fake_llm = MagicMock()
        fake_llm.chat = AsyncMock(
            return_value=MagicMock(content="LLM response.", model="qwen3", provider="ollama", usage={})
        )
        app.dependency_overrides[get_current_user] = lambda: fake_user
        app.dependency_overrides[get_llm_provider] = lambda: fake_llm
        try:
            with patch.object(TerminalSessionManager, "resolve_workspace", return_value=str(root)):
                client = TestClient(app)
                resp1 = client.post(
                    "/api/codex",
                    json={"message": "Read todo.html", "workspace_token": "tok"},
                )
                assert resp1.status_code == 200
                assert resp1.json()["model"] == "deterministic-source"
                assert "const line_1 = 1;" in resp1.json()["reply"]
                assert fake_llm.chat.call_count == 0

                resp2 = client.post(
                    "/api/codex",
                    json={"message": "Improve task sorting in todo.html.", "workspace_token": "tok"},
                )
                assert resp2.status_code == 200
                assert fake_llm.chat.call_count == 1
        finally:
            app.dependency_overrides.clear()


def test_modification_intent_pre_retrieval_and_verbatim_exclusion():
    from backend.app.api.routes.codex import (
        _detect_workspace_pre_retrieval,
        _is_verbatim_source_request,
    )

    # A. Modification requests with filenames: file-based pre-retrieval, no verbatim delivery
    for msg in (
        "Improve task sorting in todo.html",
        "Fix the task sorting logic in todo.html",
    ):
        assert _detect_workspace_pre_retrieval(msg) == {"tool": "read_file", "path": "todo.html"}
        assert _is_verbatim_source_request(msg) is False

    # B. Modification requests without filenames: meaningful pre-retrieval, no fabricated names
    req_filter = _detect_workspace_pre_retrieval("Update the task filtering function")
    assert req_filter == {"tool": "search_symbols", "query": "task"}
    assert _is_verbatim_source_request("Update the task filtering function") is False

    req_valid = _detect_workspace_pre_retrieval("Modify the task validation logic")
    assert req_valid == {"tool": "search_code", "query": "task"}
    assert _is_verbatim_source_request("Modify the task validation logic") is False

    req_err = _detect_workspace_pre_retrieval("Improve the error handling")
    assert req_err == {"tool": "search_code", "query": "error"}

    # Empty or generic requests do not trigger unnecessary retrieval
    assert _detect_workspace_pre_retrieval("") is None
    assert _detect_workspace_pre_retrieval("   ") is None
    assert _detect_workspace_pre_retrieval("Hello there") is None

    # C. Existing behavior preserved
    assert _is_verbatim_source_request("Read todo.html") is True
    assert _is_verbatim_source_request("Show me todo.html") is True
    assert _is_verbatim_source_request("Explain todo.html") is False


def test_query_relevant_file_window_retrieval():
    from unittest.mock import AsyncMock, MagicMock, patch

    from fastapi.testclient import TestClient

    from backend.app.api.dependencies import get_llm_provider
    from backend.app.api.routes.codex import (
        _detect_workspace_pre_retrieval,
        _execute_codex_tool,
        get_current_user,
        validate_codex_grounding,
    )
    from backend.app.main import app

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        # Test A & B: Substantial HTML/CSS (> 2,500 chars) before JS sorting function near the end
        css_block = "\n".join(f".item-{i} {{ margin: {i}px; padding: 4px; color: #333; }}" for i in range(1, 70))
        html_content = (
            f"<!DOCTYPE html>\n<html>\n<head>\n<style>\n{css_block}\n</style>\n</head>\n"
            "<body>\n<ul id=\"todo-list\"></ul>\n<script>\n"
            "function sortTasksByPriority(tasks) {\n"
            "  return [...tasks].sort((a, b) => a.priority - b.priority);\n"
            "}\n"
            "function renderSortedTasks(tasks) {\n"
            "  const sorted = sortTasksByPriority(tasks);\n"
            "  return sorted;\n"
            "}\n"
            "</script>\n</body>\n</html>\n"
        )
        assert len(html_content) > 2500
        (root / "todo.html").write_text(html_content, encoding="utf-8")
        (root / ".env").write_text("SECRET_KEY=topsecret\n", encoding="utf-8")

        # Test A/B: _execute_codex_tool retrieves the sorting function with original line numbers
        req = _detect_workspace_pre_retrieval("Improve task sorting in todo.html")
        assert req == {"tool": "read_file", "path": "todo.html"}
        out = _execute_codex_tool(str(root), {**req, "terms": ["sorting", "task"]})
        assert "sortTasksByPriority" in out
        assert "77:" in out or "78:" in out

        # Test C: Multiple relevant sections within _MAX_TOOL_OUTPUT_CHARS
        multi_out = _execute_codex_tool(
            str(root),
            {"tool": "read_file", "path": "todo.html", "terms": ["sorting", "sorttasksbypriority", "rendersortedtasks"]},
        )
        assert "sortTasksByPriority" in multi_out
        assert "renderSortedTasks" in multi_out
        assert len(multi_out) <= 4000

        # Test E: No relevant match falls back safely without fabricating source
        no_match_out = _execute_codex_tool(
            str(root),
            {"tool": "read_file", "path": "todo.html", "terms": ["nonexistentxyz"]},
        )
        assert "1: <!DOCTYPE html>" in no_match_out
        assert "nonexistentxyz" not in no_match_out

        # Test F: Security (sensitive files and path traversal remain blocked)
        assert _execute_codex_tool(str(root), {"tool": "read_file", "path": ".env", "terms": ["secret"]}).startswith("Error:")
        assert _execute_codex_tool(str(root), {"tool": "read_file", "path": "../outside.txt", "terms": ["x"]}).startswith("Error:")

        # Test G: Grounding recognizes retrieved identifiers and flags unsupported ones
        ev = f"[Workspace File: todo.html]\n{out}"
        ok_reply = validate_codex_grounding("Update `sortTasksByPriority` in `todo.html`.", ev)
        assert "**Source-grounding warning:**" not in ok_reply
        bad_reply = validate_codex_grounding("Call `inventedHelperFn` in `todo.html`.", ev)
        assert "`inventedHelperFn`" in bad_reply

        # Test D: Explicit file reading still uses deterministic complete-file delivery
        fake_user = MagicMock(id="u1", username="tester")
        fake_llm = MagicMock()
        fake_llm.chat = AsyncMock(
            return_value=MagicMock(content="Checked `sortTasksByPriority`.", model="qwen3", provider="ollama", usage={})
        )
        app.dependency_overrides[get_current_user] = lambda: fake_user
        app.dependency_overrides[get_llm_provider] = lambda: fake_llm
        try:
            with patch.object(TerminalSessionManager, "resolve_workspace", return_value=str(root)):
                client = TestClient(app)
                r_read = client.post("/api/codex", json={"message": "Read todo.html", "workspace_token": "tok"})
                assert r_read.status_code == 200
                assert r_read.json()["model"] == "deterministic-source"
                assert fake_llm.chat.call_count == 0

                r_mod = client.post("/api/codex", json={"message": "Improve task sorting in todo.html", "workspace_token": "tok"})
                assert r_mod.status_code == 200
                assert r_mod.json()["model"] == "qwen3"
                assert fake_llm.chat.call_count == 1
        finally:
            app.dependency_overrides.clear()


def test_competing_functions_ranking_and_determinism():
    from backend.app.api.routes.codex import _execute_codex_tool

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        spacer = "\n".join(f"// filler line {i}" for i in range(1, 41))
        html_content = (
            "<!DOCTYPE html>\n<html>\n<body>\n<script>\n"
            "function filterTasks(tasks, status) {\n  return tasks.filter(t => t.status === status);\n}\n"
            f"{spacer}\n"
            "function deleteTask(tasks, id) {\n  return tasks.filter(t => t.id !== id);\n}\n"
            f"{spacer}\n"
            "function updateTaskStatus(tasks, id, done) {\n  return tasks.map(t => t.id === id ? {...t, done} : t);\n}\n"
            f"{spacer}\n"
            "function sortTasksByPriority(tasks) { // sorting\n  return [...tasks].sort((a, b) => a.priority - b.priority);\n}\n"
            "function renderSortedTasks(tasks) {\n  return sortTasksByPriority(tasks);\n}\n"
            "</script>\n</body>\n</html>\n"
        )
        (root / "todo.html").write_text(html_content, encoding="utf-8")

        req = {"tool": "read_file", "path": "todo.html", "terms": ["task", "sorting"]}
        out1 = _execute_codex_tool(str(root), req)
        out2 = _execute_codex_tool(str(root), req)

        assert out1 == out2
        assert "sortTasksByPriority" in out1
        assert "renderSortedTasks" in out1
        # Sorting window must appear before generic task-only windows
        assert out1.index("sortTasksByPriority") < out1.index("filterTasks")
        # Original 1-based line numbers preserved
        sort_line = next(
            i + 1 for i, ln in enumerate(html_content.splitlines()) if "function sortTasksByPriority" in ln
        )
        assert f"{sort_line}: function sortTasksByPriority" in out1

        # Generic task-only query still retrieves task functions
        generic_out = _execute_codex_tool(str(root), {"tool": "read_file", "path": "todo.html", "terms": ["task"]})
        assert "filterTasks" in generic_out


def test_actual_llm_prompt_receives_sorted_source():
    from unittest.mock import AsyncMock, MagicMock, patch

    from fastapi.testclient import TestClient

    from backend.app.api.dependencies import get_llm_provider
    from backend.app.api.routes.codex import get_current_user
    from backend.app.main import app

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        css_block = "\n".join(f".c-{i} {{ margin: {i}px; }}" for i in range(1, 90))
        html_content = (
            f"<!DOCTYPE html>\n<html>\n<head>\n<style>\n{css_block}\n</style>\n</head>\n"
            "<body>\n<script>\n"
            "function sortTasksByPriority(tasks) {\n"
            "  return [...tasks].sort((a, b) => a.priority - b.priority);\n"
            "}\n"
            "</script>\n</body>\n</html>\n"
        )
        (root / "todo.html").write_text(html_content, encoding="utf-8")

        fake_user = MagicMock(id="u1", username="tester")
        fake_llm = MagicMock()
        fake_llm.provider_name = "ollama"
        fake_llm.chat = AsyncMock(
            return_value=MagicMock(content="Updated `sortTasksByPriority`.", model="qwen3", provider="ollama", usage={})
        )
        app.dependency_overrides[get_current_user] = lambda: fake_user
        app.dependency_overrides[get_llm_provider] = lambda: fake_llm
        try:
            with patch.object(TerminalSessionManager, "resolve_workspace", return_value=str(root)):
                client = TestClient(app)
                resp = client.post(
                    "/api/codex",
                    json={"message": "Improve task sorting in todo.html", "workspace_token": "tok"},
                )
                assert resp.status_code == 200
                assert fake_llm.chat.call_count == 1
                sent_messages = fake_llm.chat.call_args[0][0]
                system_text = "\n".join(m.content for m in sent_messages if m.role == "system")
                assert "todo.html" in system_text
                assert "sortTasksByPriority" in system_text
                sort_line = next(
                    i + 1 for i, ln in enumerate(html_content.splitlines()) if "function sortTasksByPriority" in ln
                )
                assert f"{sort_line}: function sortTasksByPriority" in system_text
        finally:
            app.dependency_overrides.clear()


def test_query_term_normalization_variations():
    from backend.app.api.routes.codex import _extract_relevant_excerpt

    cases = [
        ("sorting", "function sortTasks(items) { return items.slice().sort(); }", "sortTasks"),
        ("sorting", "function sortTasksByPriority(items) { return items; }", "sortTasksByPriority"),
        ("sorted", "function sortTasks(items) { return items.slice().sort(); }", "sortTasks"),
        ("updated", "function updateTaskStatus(id, done) { return { id, done }; }", "updateTaskStatus"),
        ("updating", "function updateTaskStatus(id, done) { return { id, done }; }", "updateTaskStatus"),
        ("filtering", "function filterTasks(items, q) { return items.filter(Boolean); }", "filterTasks"),
        ("filtered", "function filterTasks(items, q) { return items.filter(Boolean); }", "filterTasks"),
        ("deleting", "function deleteTask(id) { return id; }", "deleteTask"),
        ("deleted", "function deleteTask(id) { return id; }", "deleteTask"),
        ("rendering", "function renderSortedTasks(items) { return items; }", "renderSortedTasks"),
    ]
    for term, code_line, expected_ident in cases:
        excerpt, used = _extract_relevant_excerpt(code_line, [term])
        assert used is True
        assert expected_ident in excerpt


def test_competing_functions_without_comments_and_llm_prompt():
    from unittest.mock import AsyncMock, MagicMock, patch

    from fastapi.testclient import TestClient

    from backend.app.api.dependencies import get_llm_provider
    from backend.app.api.routes.codex import _execute_codex_tool, get_current_user
    from backend.app.main import app

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        spacer = "\n".join(f"// line {i}" for i in range(1, 41))
        html_content = (
            "<!DOCTYPE html>\n<html>\n<body>\n<script>\n"
            "function filterTasks(tasks, status) {\n  return tasks.filter(t => t.status === status);\n}\n"
            f"{spacer}\n"
            "function deleteTask(tasks, id) {\n  return tasks.filter(t => t.id !== id);\n}\n"
            f"{spacer}\n"
            "function updateTaskStatus(tasks, id, done) {\n  return tasks.map(t => t.id === id ? {...t, done} : t);\n}\n"
            f"{spacer}\n"
            "function sortTasksByPriority(tasks) {\n  return [...tasks].sort((a, b) => a.priority - b.priority);\n}\n"
            "function renderSortedTasks(tasks) {\n  return sortTasksByPriority(tasks);\n}\n"
            "</script>\n</body>\n</html>\n"
        )
        (root / "todo.html").write_text(html_content, encoding="utf-8")

        out = _execute_codex_tool(
            str(root),
            {"tool": "read_file", "path": "todo.html", "terms": ["task", "sorting"]},
        )
        assert "sortTasksByPriority" in out
        assert "renderSortedTasks" in out
        assert out.index("sortTasksByPriority") < out.index("filterTasks")

        fake_user = MagicMock(id="u1", username="tester")
        fake_llm = MagicMock()
        fake_llm.provider_name = "ollama"
        fake_llm.chat = AsyncMock(
            return_value=MagicMock(content="Updated `sortTasksByPriority`.", model="qwen3", provider="ollama", usage={})
        )
        app.dependency_overrides[get_current_user] = lambda: fake_user
        app.dependency_overrides[get_llm_provider] = lambda: fake_llm
        try:
            with patch.object(TerminalSessionManager, "resolve_workspace", return_value=str(root)):
                client = TestClient(app)
                resp = client.post(
                    "/api/codex",
                    json={"message": "Improve task sorting in todo.html", "workspace_token": "tok"},
                )
                assert resp.status_code == 200
                sent_messages = fake_llm.chat.call_args[0][0]
                system_text = "\n".join(m.content for m in sent_messages if m.role == "system")
                assert "todo.html" in system_text
                assert "sortTasksByPriority" in system_text
                sort_line = next(
                    i + 1 for i, ln in enumerate(html_content.splitlines()) if "function sortTasksByPriority" in ln
                )
                assert f"{sort_line}: function sortTasksByPriority" in system_text
        finally:
            app.dependency_overrides.clear()


def test_doubled_consonant_normalization_and_llm_prompt():
    from unittest.mock import AsyncMock, MagicMock, patch

    from fastapi.testclient import TestClient

    from backend.app.api.dependencies import get_llm_provider
    from backend.app.api.routes.codex import _extract_relevant_excerpt, get_current_user
    from backend.app.main import app

    cases = [
        ("stopping", "function stopTask(id) { return id; }", "stopTask"),
        ("running", "function runProcess(cfg) { return cfg; }", "runProcess"),
        ("planning", "function planTasks(items) { return items; }", "planTasks"),
        ("beginning", "function beginSession(user) { return user; }", "beginSession"),
        ("setting", "function setStatus(val) { return val; }", "setStatus"),
    ]
    for term, code_line, expected_ident in cases:
        excerpt, used = _extract_relevant_excerpt(code_line, [term])
        assert used is True
        assert expected_ident in excerpt

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        spacer = "\n".join(f"// filler {i}" for i in range(1, 90))
        js_content = f"{spacer}\nfunction stopTask(id) {{\n  return id;\n}}\n"
        (root / "worker.js").write_text(js_content, encoding="utf-8")

        fake_user = MagicMock(id="u1", username="tester")
        fake_llm = MagicMock()
        fake_llm.provider_name = "ollama"
        fake_llm.chat = AsyncMock(
            return_value=MagicMock(content="Checked `stopTask`.", model="qwen3", provider="ollama", usage={})
        )
        app.dependency_overrides[get_current_user] = lambda: fake_user
        app.dependency_overrides[get_llm_provider] = lambda: fake_llm
        try:
            with patch.object(TerminalSessionManager, "resolve_workspace", return_value=str(root)):
                client = TestClient(app)
                resp = client.post(
                    "/api/codex",
                    json={"message": "Fix stopping in worker.js", "workspace_token": "tok"},
                )
                assert resp.status_code == 200
                sent_messages = fake_llm.chat.call_args[0][0]
                system_text = "\n".join(m.content for m in sent_messages if m.role == "system")
                assert "worker.js" in system_text
                assert "stopTask" in system_text
        finally:
            app.dependency_overrides.clear()


def test_identifier_boundary_matching():
    from backend.app.api.routes.codex import _extract_relevant_excerpt, _line_matches_variant

    assert _line_matches_variant("const m = taskManager();", "task") is True
    assert _line_matches_variant("class TaskManager {}", "task") is True
    assert _line_matches_variant("const x = task_manager;", "task") is True
    assert _line_matches_variant("const s = task_manager_state;", "task") is True
    assert _line_matches_variant("const b = taskbar;", "task") is False
    assert _line_matches_variant("function sortTasks() {}", "sort") is True
    assert _line_matches_variant("function updateTaskStatus() {}", "update") is True
    assert _line_matches_variant("// handle task queue", "task") is True

    excerpt, used = _extract_relevant_excerpt("const b = taskbar;", ["task"])
    assert used is False
    assert "Fallback excerpt" in excerpt


def test_acronym_aware_pascalcase_matching_and_llm_prompt():
    from unittest.mock import AsyncMock, MagicMock, patch

    from fastapi.testclient import TestClient

    from backend.app.api.dependencies import get_llm_provider
    from backend.app.api.routes.codex import _line_matches_variant, get_current_user
    from backend.app.main import app

    # A. Acronym tokenization
    assert _line_matches_variant("class HTMLTaskRenderer {}", "task") is True
    assert _line_matches_variant("class XMLParser {}", "parser") is True
    assert _line_matches_variant("class URLBuilder {}", "builder") is True
    assert _line_matches_variant("class HTTPRequestHandler {}", "request") is True
    assert _line_matches_variant("class JSONDataLoader {}", "data") is True
    assert _line_matches_variant("function getHTMLContent() {}", "content") is True
    assert _line_matches_variant("function parseXMLFile() {}", "xml") is True

    # B. Existing matching preservation
    assert _line_matches_variant("const m = taskManager();", "task") is True
    assert _line_matches_variant("class TaskManager {}", "task") is True
    assert _line_matches_variant("const x = task_manager;", "task") is True
    assert _line_matches_variant("const s = task_manager_state;", "task") is True
    assert _line_matches_variant("function sortTasks() {}", "sort") is True
    assert _line_matches_variant("function updateTaskStatus() {}", "update") is True

    # C. False-positive protection
    assert _line_matches_variant("const a = taskbar;", "task") is False
    assert _line_matches_variant("const b = taskboard;", "task") is False
    assert _line_matches_variant("const c = tasklist;", "task") is False

    # D. Actual retrieval and LLM prompt integration
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        spacer = "\n".join(f"// filler {i}" for i in range(1, 90))
        js_content = (
            f"{spacer}\n"
            "class HTMLTaskRenderer {\n"
            "  render(items) {\n    return items;\n  }\n"
            "}\n"
        )
        (root / "renderer.js").write_text(js_content, encoding="utf-8")

        fake_user = MagicMock(id="u1", username="tester")
        fake_llm = MagicMock()
        fake_llm.provider_name = "ollama"
        fake_llm.chat = AsyncMock(
            return_value=MagicMock(content="Checked `HTMLTaskRenderer`.", model="qwen3", provider="ollama", usage={})
        )
        app.dependency_overrides[get_current_user] = lambda: fake_user
        app.dependency_overrides[get_llm_provider] = lambda: fake_llm
        try:
            with patch.object(TerminalSessionManager, "resolve_workspace", return_value=str(root)):
                client = TestClient(app)
                resp = client.post(
                    "/api/codex",
                    json={"message": "Update task rendering in renderer.js", "workspace_token": "tok"},
                )
                assert resp.status_code == 200
                sent_messages = fake_llm.chat.call_args[0][0]
                system_text = "\n".join(m.content for m in sent_messages if m.role == "system")
                assert "renderer.js" in system_text
                assert "HTMLTaskRenderer" in system_text
                cls_line = next(
                    i + 1 for i, ln in enumerate(js_content.splitlines()) if "class HTMLTaskRenderer" in ln
                )
                assert f"{cls_line}: class HTMLTaskRenderer" in system_text
        finally:
            app.dependency_overrides.clear()


def test_large_file_streaming_matching_parity(tmp_path: Path) -> None:
    from backend.app.api.routes.codex import (
        _extract_relevant_excerpt,
        _extract_relevant_excerpt_streaming,
    )

    content = (
        "function createTask(name) { return name; }\n"
        "function create_task(name) { return name; }\n"
        "class HTMLParser {}\n"
        "function parseHTTPResponse(res) { return res; }\n"
        "const taskbar = 1;\n"
    )
    f = tmp_path / "large_parity.js"
    f.write_text(content, encoding="utf-8")

    for terms, expected_ident, rejected_ident in [
        (["create", "task"], "createTask", "taskbar"),
        (["parser"], "HTMLParser", None),
        (["http", "response"], "parseHTTPResponse", None),
        (["sorting"], "createTask", None),
    ]:
        normal_ex, normal_used = _extract_relevant_excerpt(content, terms)
        stream_ex, stream_used, scan_trunc, found_null = _extract_relevant_excerpt_streaming(f, terms)
        assert scan_trunc is False and found_null is False
        assert normal_used == stream_used
        if normal_used:
            assert stream_ex is not None
            assert expected_ident in normal_ex and expected_ident in stream_ex
            if rejected_ident:
                assert rejected_ident not in normal_ex or "1:" in normal_ex
        else:
            assert stream_ex is not None and "Fallback excerpt" in stream_ex


def test_codex_prompt_includes_targeted_patch_instructions(tmp_path: Path) -> None:
    from unittest.mock import AsyncMock, MagicMock, patch

    from fastapi.testclient import TestClient

    from backend.app.api.dependencies import get_llm_provider
    from backend.app.api.routes.codex import get_current_user
    from backend.app.main import app

    (tmp_path / "app.py").write_text("x = 1\n", encoding="utf-8")
    fake_user = MagicMock(id="u1", username="tester")
    fake_llm = MagicMock()
    fake_llm.provider_name = "ollama"
    fake_llm.chat = AsyncMock(
        return_value=MagicMock(content="Ok.", model="qwen3", provider="ollama", usage={})
    )
    app.dependency_overrides[get_current_user] = lambda: fake_user
    app.dependency_overrides[get_llm_provider] = lambda: fake_llm
    try:
        with patch.object(TerminalSessionManager, "resolve_workspace", return_value=str(tmp_path)):
            client = TestClient(app)
            resp = client.post("/api/codex", json={"message": "Update x in app.py", "workspace_token": "tok"})
            assert resp.status_code == 200
            sys_text = "\n".join(m.content for m in fake_llm.chat.call_args[0][0] if m.role == "system")
            assert "codex-diff" in sys_text
            assert "codex_diff_proposal" in sys_text
            assert '"patches"' in sys_text
            assert "start_line" in sys_text
            assert '"original_text"' in sys_text
            assert '"replacement_text"' in sys_text
            assert '"proposed_content"' in sys_text
            assert "8000 total patch chars" in sys_text
            assert "42" not in sys_text
            assert "<actual 1-based line>" not in sys_text
            assert "integer" in sys_text
            assert "actual 1-based line" in sys_text
            assert "leading space" in sys_text
            assert "EDIT-INTENT ROUTING" in sys_text
            assert "NEVER substitute an ordinary" in sys_text
            assert "does not modify an existing workspace file" in sys_text
            assert "FINAL EDIT-PROPOSAL REMINDER" in sys_text
            assert sys_text.index("FINAL EDIT-PROPOSAL REMINDER") > sys_text.index("EDIT-INTENT ROUTING")
            assert "explicitly accepts" in sys_text
    finally:
        app.dependency_overrides.clear()


def test_validate_codex_grounding_json_proposals_and_ordinary_json() -> None:
    from backend.app.api.routes.codex import validate_codex_grounding

    ws_ev = "[Workspace File: test_calculator.py]\n1: def calculate_total(price):\n2:     return price\n"

    # 1. Valid JSON-fenced codex_diff_proposal (flattened and canonical) not flagged
    json_diff = (
        "```json\n"
        '{"type":"codex_diff_proposal","changes":[{"path":"test_calculator.py","start_line":2,"original_text":"    return price","replacement_text":"    return price * 2"}]}\n'
        "```"
    )
    assert "**Source-grounding warning:**" not in validate_codex_grounding(json_diff, ws_ev)

    # 2. Valid JSON-fenced codex_command_proposal not flagged
    json_cmd = '```json\n{"type":"codex_command_proposal","command":"pytest -q"}\n```'
    assert "**Source-grounding warning:**" not in validate_codex_grounding(json_cmd, ws_ev)

    # 3. Ordinary JSON block remains subject to grounding checks
    ordinary_json = '```json\n{"inventedKey": "inventedValue"}\n```'
    assert "**Source-grounding warning:**" in validate_codex_grounding(ordinary_json, ws_ev)

    # 4. Malformed or unknown proposal JSON is not exempted
    malformed = '```json\n{"type":"codex_diff_proposal", broken}\n```'
    assert "**Source-grounding warning:**" in validate_codex_grounding(malformed, ws_ev)
    unknown_type = '```json\n{"type":"unknown_proposal","changes":[{"path":"x"}]}\n```'
    assert "**Source-grounding warning:**" in validate_codex_grounding(unknown_type, ws_ev)


def test_bounded_one_shot_codex_proposal_repair(tmp_path: Path) -> None:
    from unittest.mock import AsyncMock, MagicMock, patch

    from fastapi.testclient import TestClient

    from backend.app.api.dependencies import get_llm_provider
    from backend.app.api.routes.codex import get_current_user
    from backend.app.main import app

    calc = tmp_path / "test_calculator.py"
    calc.write_text("def calculate_total(price):\n    return price\n", encoding="utf-8")
    fake_user = MagicMock(id="u1", username="tester")
    app.dependency_overrides[get_current_user] = lambda: fake_user

    try:
        # 1. Successful one-shot repair (bad indentation -> repaired)
        bad_reply = '```codex-diff\n{"type":"codex_diff_proposal","changes":[{"path":"test_calculator.py","start_line":2,"original_text":"return price","replacement_text":"    return price * 2"}]}\n```'
        good_reply = '```codex-diff\n{"type":"codex_diff_proposal","changes":[{"path":"test_calculator.py","start_line":2,"original_text":"    return price","replacement_text":"    return price * 2"}]}\n```'
        fake_llm = MagicMock()
        fake_llm.provider_name = "ollama"
        fake_llm.chat = AsyncMock(
            side_effect=[
                MagicMock(content=bad_reply, model="qwen3", provider="ollama", usage={}),
                MagicMock(content=good_reply, model="qwen3", provider="ollama", usage={}),
            ]
        )
        app.dependency_overrides[get_llm_provider] = lambda: fake_llm
        with patch.object(TerminalSessionManager, "resolve_workspace", return_value=str(tmp_path)):
            client = TestClient(app)
            resp = client.post("/api/codex", json={"message": "Fix test_calculator.py", "workspace_token": "tok"})
            assert resp.status_code == 200
            assert fake_llm.chat.call_count == 2
            assert '"    return price"' in resp.json()["reply"]
            assert calc.read_text(encoding="utf-8") == "def calculate_total(price):\n    return price\n"

        # 2. Failed repair stops after 1 retry and surfaces error
        fake_llm_fail = MagicMock()
        fake_llm_fail.provider_name = "ollama"
        fake_llm_fail.chat = AsyncMock(
            side_effect=[
                MagicMock(content=bad_reply, model="qwen3", provider="ollama", usage={}),
                MagicMock(content=bad_reply, model="qwen3", provider="ollama", usage={}),
            ]
        )
        app.dependency_overrides[get_llm_provider] = lambda: fake_llm_fail
        with patch.object(TerminalSessionManager, "resolve_workspace", return_value=str(tmp_path)):
            client = TestClient(app)
            resp = client.post("/api/codex", json={"message": "Fix test_calculator.py", "workspace_token": "tok"})
            assert resp.status_code == 200
            assert fake_llm_fail.chat.call_count == 2
            assert "**Proposal validation error:**" in resp.json()["reply"]

        # 3. Invalid path "1" is rejected without repair/substitution
        bad_path_reply = '```codex-diff\n{"type":"codex_diff_proposal","changes":[{"path":"1","original_text":"return price","replacement_text":"return price * 2"}]}\n```'
        fake_llm_path = MagicMock()
        fake_llm_path.provider_name = "ollama"
        fake_llm_path.chat = AsyncMock(
            return_value=MagicMock(content=bad_path_reply, model="qwen3", provider="ollama", usage={})
        )
        app.dependency_overrides[get_llm_provider] = lambda: fake_llm_path
        with patch.object(TerminalSessionManager, "resolve_workspace", return_value=str(tmp_path)):
            client = TestClient(app)
            resp = client.post("/api/codex", json={"message": "Fix test_calculator.py", "workspace_token": "tok"})
            assert resp.status_code == 200
            assert fake_llm_path.chat.call_count == 1
            assert "could not be verified" in resp.json()["reply"]
    finally:
        app.dependency_overrides.clear()


def test_ordinary_code_edit_repair_trigger_and_exclusions(tmp_path: Path) -> None:
    from unittest.mock import AsyncMock, MagicMock, patch

    from fastapi.testclient import TestClient

    from backend.app.api.dependencies import get_llm_provider
    from backend.app.api.routes.codex import get_current_user
    from backend.app.main import app

    calc = tmp_path / "test_calculator.py"
    calc.write_text("def calculate_total(price):\n    return price\n", encoding="utf-8")
    fake_user = MagicMock(id="u1", username="tester")
    app.dependency_overrides[get_current_user] = lambda: fake_user

    plain_py = "```python\ndef calculate_total(price):\n    return price * 2\n```"
    good_diff = (
        '```codex-diff\n{"type":"codex_diff_proposal","changes":[{"path":"test_calculator.py",'
        '"start_line":2,"original_text":"    return price","replacement_text":"    return price * 2"}]}\n```'
    )

    try:
        # Test A & H: Explicit edit + plain python -> 1 repair call -> valid proposal, no disk write
        fake_ok = MagicMock()
        fake_ok.provider_name = "ollama"
        fake_ok.chat = AsyncMock(
            side_effect=[
                MagicMock(content=plain_py, model="qwen3", provider="ollama", usage={}),
                MagicMock(content=good_diff, model="qwen3", provider="ollama", usage={}),
            ]
        )
        app.dependency_overrides[get_llm_provider] = lambda: fake_ok
        with patch.object(TerminalSessionManager, "resolve_workspace", return_value=str(tmp_path)):
            client = TestClient(app)
            resp = client.post(
                "/api/codex",
                json={"message": "In test_calculator.py, change calculate_total to return price * 2.", "workspace_token": "tok"},
            )
            assert resp.status_code == 200
            assert fake_ok.chat.call_count == 1
            assert "codex_diff_proposal" in resp.json()["reply"]
            assert calc.read_text(encoding="utf-8") == "def calculate_total(price):\n    return price\n"

        # Test B & C: Failed repair stops after 1 attempt
        fake_fail = MagicMock()
        fake_fail.provider_name = "ollama"
        fake_fail.chat = AsyncMock(
            side_effect=[
                MagicMock(content=plain_py, model="qwen3", provider="ollama", usage={}),
                MagicMock(content=plain_py, model="qwen3", provider="ollama", usage={}),
            ]
        )
        app.dependency_overrides[get_llm_provider] = lambda: fake_fail
        with patch.object(TerminalSessionManager, "resolve_workspace", return_value=str(tmp_path)):
            client = TestClient(app)
            resp = client.post(
                "/api/codex",
                json={"message": "Modify test_calculator.py to multiply price by 2.", "workspace_token": "tok"},
            )
            assert resp.status_code == 200
            assert fake_fail.chat.call_count == 2
            assert "**Proposal validation error:**" in resp.json()["reply"]

        # Test D, E, F, G: Exclusions (new code, explanation, no-edit mention, invalid path) -> 1 call only
        for msg in (
            "Write a new Python function to add two numbers.",
            "Explain how calculate_total works in test_calculator.py.",
            "What does test_calculator.py contain?",
            "Fix ../outside.py",
        ):
            fake_excl = MagicMock()
            fake_excl.provider_name = "ollama"
            fake_excl.chat = AsyncMock(
                return_value=MagicMock(content=plain_py, model="qwen3", provider="ollama", usage={})
            )
            app.dependency_overrides[get_llm_provider] = lambda: fake_excl
            with patch.object(TerminalSessionManager, "resolve_workspace", return_value=str(tmp_path)):
                client = TestClient(app)
                resp = client.post("/api/codex", json={"message": msg, "workspace_token": "tok"})
                assert resp.status_code == 200
                assert fake_excl.chat.call_count == 1
    finally:
        app.dependency_overrides.clear()


def test_repair_prompt_validation_edge_cases(tmp_path: Path) -> None:
    from unittest.mock import AsyncMock, MagicMock, patch

    from fastapi.testclient import TestClient

    from backend.app.api.dependencies import get_llm_provider
    from backend.app.api.routes.codex import get_current_user
    from backend.app.main import app

    calc = tmp_path / "test_calculator.py"
    calc.write_text("def calculate_total(price):\n    return price\n", encoding="utf-8")
    fake_user = MagicMock(id="u1", username="tester")
    app.dependency_overrides[get_current_user] = lambda: fake_user

    plain_py = "```python\ndef calculate_total(price):\n    return price * 2\n```"
    malformed_two_key = '```json\n{"original_text": "    return price * 2", "codex_diff_proposal": "    return price * 2"}\n```'
    modified_as_orig = '```codex-diff\n{"type":"codex_diff_proposal","changes":[{"path":"test_calculator.py","original_text":"    return price * 2","replacement_text":"    return price * 3"}]}\n```'
    wrong_path = '```codex-diff\n{"type":"codex_diff_proposal","changes":[{"path":"wrong.py","original_text":"    return price","replacement_text":"    return price * 2"}]}\n```'
    nonexistent_src = '```codex-diff\n{"type":"codex_diff_proposal","changes":[{"path":"test_calculator.py","original_text":"    return missing","replacement_text":"    return price * 2"}]}\n```'

    try:
        for bad_repair in (malformed_two_key, modified_as_orig, wrong_path, nonexistent_src):
            fake_llm = MagicMock()
            fake_llm.provider_name = "ollama"
            fake_llm.chat = AsyncMock(
                side_effect=[
                    MagicMock(content=plain_py, model="qwen3", provider="ollama", usage={}),
                    MagicMock(content=bad_repair, model="qwen3", provider="ollama", usage={}),
                ]
            )
            app.dependency_overrides[get_llm_provider] = lambda: fake_llm
            with patch.object(TerminalSessionManager, "resolve_workspace", return_value=str(tmp_path)):
                client = TestClient(app)
                resp = client.post(
                    "/api/codex",
                    json={"message": "Modify test_calculator.py to return price * 2.", "workspace_token": "tok"},
                )
                assert resp.status_code == 200
                assert fake_llm.chat.call_count == 2
                reply_text = resp.json()["reply"]
                assert "**Proposal validation error:**" in reply_text or "**Source-grounding warning:**" in reply_text
                assert calc.read_text(encoding="utf-8") == "def calculate_total(price):\n    return price\n"
    finally:
        app.dependency_overrides.clear()


def test_server_built_proposal_from_code_block(tmp_path: Path) -> None:
    from unittest.mock import AsyncMock, MagicMock, patch

    from fastapi.testclient import TestClient

    from backend.app.api.dependencies import get_llm_provider
    from backend.app.api.routes.codex import (
        _build_server_proposal_from_code_block,
        get_current_user,
    )
    from backend.app.main import app

    calc = tmp_path / "test_calculator.py"
    calc.write_bytes(b"def calculate_total(price):\r\n    return price\r\n")

    # 1. Valid single python block builds proposal without extra LLM call and leaves file untouched
    good_py = "```python\ndef calculate_total(price):\n    return price * 2\n```"
    built = _build_server_proposal_from_code_block(
        "In test_calculator.py, change calculate_total to return price * 2.",
        good_py,
        str(tmp_path),
    )
    assert built is not None
    assert "codex_diff_proposal" in built
    assert '"start_line": 1' in built
    assert "    return price" in built
    assert calc.read_bytes() == b"def calculate_total(price):\r\n    return price\r\n"

    # 2-9. Strict rejections: different function, syntax error, 2 blocks, missing/duplicate fn, 2 files, sensitive, oversized, identical
    assert _build_server_proposal_from_code_block("Change calculate_total in test_calculator.py", "```python\ndef other():\n    pass\n```", str(tmp_path)) is None
    assert _build_server_proposal_from_code_block("Change calculate_total in test_calculator.py", "```python\ndef calculate_total(:\n```", str(tmp_path)) is None
    assert _build_server_proposal_from_code_block("Change calculate_total in test_calculator.py", f"{good_py}\n{good_py}", str(tmp_path)) is None
    assert _build_server_proposal_from_code_block("Change missing_fn in test_calculator.py", good_py, str(tmp_path)) is None
    assert _build_server_proposal_from_code_block("Change calculate_total in test_calculator.py and other.py", good_py, str(tmp_path)) is None
    assert _build_server_proposal_from_code_block("Change calculate_total in .env", good_py, str(tmp_path)) is None
    assert _build_server_proposal_from_code_block("Change calculate_total in test_calculator.py", "```python\n" + ("x = 1\n" * 205) + "```", str(tmp_path)) is None
    assert _build_server_proposal_from_code_block("Change calculate_total in test_calculator.py", "```python\ndef calculate_total(price):\n    return price\n```", str(tmp_path)) is None

    # Endpoint integration: 1 LLM call total (no repair call needed)
    fake_user = MagicMock(id="u1", username="tester")
    fake_llm = MagicMock()
    fake_llm.provider_name = "ollama"
    fake_llm.chat = AsyncMock(return_value=MagicMock(content=good_py, model="qwen3", provider="ollama", usage={}))
    app.dependency_overrides[get_current_user] = lambda: fake_user
    app.dependency_overrides[get_llm_provider] = lambda: fake_llm
    try:
        with patch.object(TerminalSessionManager, "resolve_workspace", return_value=str(tmp_path)):
            client = TestClient(app)
            resp = client.post(
                "/api/codex",
                json={"message": "In test_calculator.py, change calculate_total to return price * 2.", "workspace_token": "tok"},
            )
            assert resp.status_code == 200
            assert fake_llm.chat.call_count == 1
            assert "codex_diff_proposal" in resp.json()["reply"]
    finally:
        app.dependency_overrides.clear()


def test_server_proposal_rejects_different_function_name(tmp_path: Path) -> None:
    from backend.app.api.routes.codex import _build_server_proposal_from_code_block

    (tmp_path / "calc.py").write_text("def calculate_total(price):\n    return price\n", encoding="utf-8")
    assert _build_server_proposal_from_code_block("Change calculate_total in calc.py", "```python\ndef other_fn(price):\n    return price * 2\n```", str(tmp_path)) is None


def test_server_proposal_rejects_unparseable_block(tmp_path: Path) -> None:
    from backend.app.api.routes.codex import _build_server_proposal_from_code_block

    (tmp_path / "calc.py").write_text("def calculate_total(price):\n    return price\n", encoding="utf-8")
    assert _build_server_proposal_from_code_block("Change calculate_total in calc.py", "```python\ndef calculate_total(:\n```", str(tmp_path)) is None


def test_server_proposal_rejects_two_code_blocks(tmp_path: Path) -> None:
    from backend.app.api.routes.codex import _build_server_proposal_from_code_block

    (tmp_path / "calc.py").write_text("def calculate_total(price):\n    return price\n", encoding="utf-8")
    blk = "```python\ndef calculate_total(price):\n    return price * 2\n```"
    assert _build_server_proposal_from_code_block("Change calculate_total in calc.py", f"{blk}\n{blk}", str(tmp_path)) is None


def test_server_proposal_rejects_missing_or_duplicate_function(tmp_path: Path) -> None:
    from backend.app.api.routes.codex import _build_server_proposal_from_code_block

    (tmp_path / "calc.py").write_text("def f():\n    return 1\ndef f():\n    return 2\n", encoding="utf-8")
    assert _build_server_proposal_from_code_block("Change f in calc.py", "```python\ndef f():\n    return 3\n```", str(tmp_path)) is None
    assert _build_server_proposal_from_code_block("Change missing_fn in calc.py", "```python\ndef missing_fn():\n    return 3\n```", str(tmp_path)) is None


def test_server_proposal_rejects_multiple_files_and_sensitive_path(tmp_path: Path) -> None:
    from backend.app.api.routes.codex import _build_server_proposal_from_code_block

    (tmp_path / "a.py").write_text("def f():\n    return 1\n", encoding="utf-8")
    (tmp_path / "b.py").write_text("def f():\n    return 1\n", encoding="utf-8")
    (tmp_path / ".env").write_text("SECRET=1\n", encoding="utf-8")
    blk = "```python\ndef f():\n    return 2\n```"
    assert _build_server_proposal_from_code_block("Change f in a.py and b.py", blk, str(tmp_path)) is None
    assert _build_server_proposal_from_code_block("Change f in .env", blk, str(tmp_path)) is None


def test_server_proposal_rejects_oversized_and_identical_block(tmp_path: Path) -> None:
    from backend.app.api.routes.codex import _build_server_proposal_from_code_block

    (tmp_path / "calc.py").write_text("def f():\n    return 1\n", encoding="utf-8")
    assert _build_server_proposal_from_code_block("Change f in calc.py", "```python\n" + ("x = 1\n" * 205) + "```", str(tmp_path)) is None
    assert _build_server_proposal_from_code_block("Change f in calc.py", "```python\ndef f():\n    return 1\n```", str(tmp_path)) is None


def test_server_proposal_preserves_crlf_and_valid_json_still_works(tmp_path: Path) -> None:
    from backend.app.api.routes.codex import (
        _build_server_proposal_from_code_block,
        _inspect_codex_proposal_for_repair,
    )
    from backend.app.tools.edit.safe_editor import (
        FileChangeInput,
        LineRangePatch,
        _synthesize_patched_content,
    )

    crlf_src = "def f():\r\n    return 1\r\n"
    (tmp_path / "calc.py").write_bytes(crlf_src.encode("utf-8"))
    built = _build_server_proposal_from_code_block("Change f in calc.py", "```python\ndef f():\n    return 2\n```", str(tmp_path))
    assert built is not None
    synthesized = _synthesize_patched_content(crlf_src, [LineRangePatch(start_line=1, original_text="def f():\n    return 1", replacement_text="def f():\n    return 2")])
    assert synthesized == "def f():\r\n    return 2\r\n"

    valid_json = '```codex-diff\n{"type":"codex_diff_proposal","changes":[{"path":"calc.py","start_line":1,"original_text":"def f():\\n    return 1","replacement_text":"def f():\\n    return 2"}]}\n```'
    assert _inspect_codex_proposal_for_repair(valid_json, str(tmp_path)) == (None, None)
    assert FileChangeInput(path="calc.py", patches=[LineRangePatch(original_text="def f():", replacement_text="def f():")]).path == "calc.py"


def test_js_ts_server_built_proposals_and_lexer_edge_cases(tmp_path: Path) -> None:
    from backend.app.api.routes.codex import _build_server_proposal_from_code_block
    from backend.app.codex.proposals import _find_js_ts_definition_span

    js_src = (
        "// comment with { } braces\r\n"
        "function calcTotal(price: number): number {\r\n"
        "  const s1 = 'brace } in single';\r\n"
        "  const s2 = \"brace { in double\";\r\n"
        "  const tpl = `nested ${`inner { } ${price}`} end`;\r\n"
        "  const rx = /\\{foo\\/\\*bar\\*\\/\\}/g;\r\n"
        "  /* block { } comment */\r\n"
        "  return price;\r\n"
        "}\r\n"
        "const arrowFn = async (x: number) => {\r\n"
        "  return x + 1;\r\n"
        "};\r\n"
        "class OrderService {\r\n"
        "  async fetchOrder(id: string) {\r\n"
        "    return id;\r\n"
        "  }\r\n"
        "}\r\n"
    )
    (tmp_path / "order.ts").write_bytes(js_src.encode("utf-8"))
    (tmp_path / "comp.tsx").write_text("function App() { return <div />; }\n", encoding="utf-8")
    (tmp_path / "page.html").write_text("<div>hi</div>\n", encoding="utf-8")

    # Supported forms
    assert _find_js_ts_definition_span(js_src, "calcTotal") == (2, 9)
    assert _find_js_ts_definition_span(js_src, "arrowFn") == (10, 12)
    assert _find_js_ts_definition_span(js_src, "OrderService") == (13, 17)
    assert _find_js_ts_definition_span(js_src, "fetchOrder") == (14, 16)

    built = _build_server_proposal_from_code_block(
        "Update calcTotal in order.ts",
        "```ts\nfunction calcTotal(price: number): number {\n  return price * 2;\n}\n```",
        str(tmp_path),
    )
    assert built is not None and "codex_diff_proposal" in built and '"start_line": 2' in built

    # Unsupported / deferred: expression arrow, unbalanced, duplicate, jsx/tsx, html
    assert _find_js_ts_definition_span("const f = (x) => x + 1;", "f") is None
    assert _find_js_ts_definition_span("function f() { return 1;", "f") is None
    assert _find_js_ts_definition_span("function f() {}\nfunction f() {}", "f") is None
    assert _build_server_proposal_from_code_block("Update App in comp.tsx", "```tsx\nfunction App() { return <span />; }\n```", str(tmp_path)) is None
    assert _build_server_proposal_from_code_block("Update div in page.html", "```html\n<div>bye</div>\n```", str(tmp_path)) is None
