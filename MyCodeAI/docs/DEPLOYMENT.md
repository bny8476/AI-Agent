# MyCodeAI Production Deployment (Vercel + Render + Supabase)

## Architecture
- **Frontend**: Vercel (`frontend/`, `npm ci && npm run build`, output `dist`, `VITE_API_BASE_URL`).
- **Backend**: Render Free (`MyCodeAI/backend`, `PYTHON_VERSION=3.13.17`, `pip install -r requirements.lock.txt`, 1 instance, 1 Uvicorn worker, `DEPLOYMENT_MODE=production_single`, health check `/api/health`).
- **Database**: Supabase PostgreSQL 17.12 (`DATABASE_URL` via Session Pooler port `5432`, `sslmode=require`).
  - `AUTO_MIGRATE=true` is safe for a single Render instance because `migrate.py` acquires PostgreSQL `pg_advisory_lock(8476001)` before running Alembic `upgrade head`.
  - Pre-migration backups use `pg_dump --format=custom --schema=public` stored outside the repository.
- **Vector Store**: Remote ChromaDB server (`CHROMA_MODE=server`, `CHROMA_SSL=true`, `CHROMA_AUTH_TOKEN`).
- **Ollama (`qwen3:0.6b` + `all-minilm`)**: Runs on your Windows PC (`127.0.0.1:11434`) behind `scripts/ollama_gateway.py` (`127.0.0.1:11435`) and Cloudflare Quick Tunnel (`LLM_BASE_URL` + `OLLAMA_GATEWAY_TOKEN`).

## What Works on the Hosted Copy
- Authentication (HttpOnly JWT + double-submit CSRF, `COOKIE_SAMESITE=none`, `COOKIE_SECURE=true`, `SETUP_TOKEN` required for `/api/auth/setup`).
- Non-streaming Chat (`POST /api/chat`), Web Search, Documents RAG, and Code RAG.

## What Does Not Work / Is Disabled
- **Terminal routes (`/api/terminal/*`)**: Disabled by default in production (`ENABLE_TERMINAL=false`).
- **SSE Streaming (`POST /api/chat/stream`)**: Set `LLM_STREAMING=false` when using Cloudflare Quick Tunnel / `ollama_gateway.py` (Cloudflare has a ~100s proxy timeout; keep `num_predict` at `256`–`512` for gateway mode).
- **PC Availability**: Chat and RAG embeddings require your Windows PC, Ollama, `ollama_gateway.py`, and `cloudflared` to be running.

- **ChromaDB Server Initialization:** Run `python -m backend.app.rag.init_chroma` once to pre-provision `rag_documents` and `rag_code` (server mode uses lookup-only `get_collection()` at runtime).
