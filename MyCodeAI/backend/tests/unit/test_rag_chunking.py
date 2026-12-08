

from backend.app.rag.chunking import TextChunker


def test_python_imports_merged_with_short_function_and_class():
    chunker = TextChunker(chunk_size=500, chunk_overlap=100)
    py_func = "import os\nfrom pathlib import Path\n\ndef greet(name: str) -> str:\n    return f'Hello {name}'\n"
    chunks_func = chunker.split_text(py_func, language="python")
    assert len(chunks_func) == 1
    assert "import os" in chunks_func[0]
    assert "def greet" in chunks_func[0]

    py_class = "from typing import List\n\nclass Greeter:\n    def hi(self) -> str:\n        return 'hi'\n"
    chunks_class = chunker.split_text(py_class, language="python")
    assert len(chunks_class) == 1
    assert "from typing import List" in chunks_class[0]
    assert "class Greeter:" in chunks_class[0]


def test_python_multiline_imports_and_fastapi_regression():
    chunker = TextChunker(chunk_size=500, chunk_overlap=100)
    code = (
        "from fastapi import (\n"
        "    FastAPI,\n"
        "    Depends,\n"
        ")\n\n"
        "def create_app() -> FastAPI:\n"
        "    app = FastAPI(title='MyCodeAI')\n"
        "    app.include_router(chat_router)\n"
        "    return app\n\n"
        "app = create_app()\n"
    )
    chunks = chunker.split_text(code, language="python")
    assert len(chunks) == 1
    assert "from fastapi import" in chunks[0]
    assert "def create_app()" in chunks[0]
    assert "app.include_router(chat_router)" in chunks[0]
    assert "app = create_app()" in chunks[0]


def test_js_and_ts_imports_merged_with_code():
    chunker = TextChunker(chunk_size=500, chunk_overlap=100)
    js_code = (
        "import './polyfill.js';\n"
        "import { useState, useEffect } from 'react';\n\n"
        "export function Counter() {\n"
        "  const [n, setN] = useState(0);\n"
        "  return n;\n"
        "}\n"
    )
    js_chunks = chunker.split_text(js_code, language="javascript")
    assert len(js_chunks) == 1
    assert "import './polyfill.js';" in js_chunks[0]
    assert "export function Counter()" in js_chunks[0]

    ts_code = (
        "import type {\n"
        "  User,\n"
        "  Session,\n"
        "} from './types';\n\n"
        "export class AuthService {\n"
        "  isLoggedIn(s: Session): boolean { return Boolean(s); }\n"
        "}\n"
    )
    ts_chunks = chunker.split_text(ts_code, language="typescript")
    assert len(ts_chunks) == 1
    assert "import type" in ts_chunks[0]
    assert "export class AuthService" in ts_chunks[0]


def test_import_only_and_no_import_and_large_multifunc_files():
    chunker = TextChunker(chunk_size=500, chunk_overlap=100)
    imp_only = "import os\nimport sys\nfrom pathlib import Path\n"
    assert chunker.split_text(imp_only, language="python") == [imp_only.strip()]

    no_imp = "def add(a: int, b: int) -> int:\n    return a + b\n"
    assert chunker.split_text(no_imp, language="python") == [no_imp.strip()]

    large = "\n\n".join(
        f"def func_{i}(x: int) -> int:\n    return x + {i}\n" + ("    # pad\n" * 10)
        for i in range(10)
    )
    large_chunks = chunker.split_text(large, language="python")
    assert len(large_chunks) > 1
    assert all(len(c) <= 500 for c in large_chunks)
