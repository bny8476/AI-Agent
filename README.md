# MyCodeAI / Agentra

Local-first AI coding and chat workspace built with React, TypeScript, Vite, FastAPI, SQLite, ChromaDB, and Ollama.

## Architecture

- **Frontend (`MyCodeAI/frontend`):** React 18, TypeScript, Vite 5 (split vendor chunks and lazy-loaded routes/modals), `useChatTurn` streaming hook, `useAuthFlow` authentication hook, `CodexWorkspace`, and `CodexDiffReview`.
- **Backend (`MyCodeAI/backend`):** FastAPI (Python 3.13), SQLite with SQLAlchemy, ChromaDB (`rag_documents` and `rag_code` collections), Agent Harness (`web_search` → `rag` → LLM), and `HunkDiffManager` + `PathValidator` for workspace-scoped edits.
- **Local LLM & RAG Defaults:**
  - Model: `hf.co/neoservicios/Qwen3-0.6B-GGUF:Q4_K_M` (`temperature=0.2`, `num_predict=512`, incremental Ollama streaming)
  - Embeddings: `all-minilm` (384 dimensions, batch size 16)
  - Context budgets: `rag_max_distance=0.72`, `rag_max_context_chars=4000`, `codex_max_context_chars=16000`

## Key Capabilities

- **ChatGPT Mode:** Incremental SSE streaming, `AbortController` cancellation, conversation persistence, feedback/regeneration actions, Web Search, Document/Code RAG, and conditional insufficient-context grounding.
- **Codex Mode:** Workspace-scoped file retrieval, Python AST and JS/TS lexical server-built diff proposals (with structured `codex-diff` fallback for JSX/TSX), explicit diff approval, SHA-256 stale-file validation, atomic writes, two-step rollback, and `sessionStorage` workspace-expiration handling.

## Verification Commands

### Backend
```powershell
cd MyCodeAI
backend\.venv313\Scripts\python.exe -m pytest backend\tests -q
```

### Frontend
```powershell
cd MyCodeAI\frontend
npm run test:run
npx tsc -b
npm run build
```
