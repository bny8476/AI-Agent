# MyCodeAI / Agentra — Engineering Handover

## 1. Document Purpose and Project Status

- **Project:** MyCodeAI / Agentra
- **Purpose:** Central engineering handover consolidating system architecture, security controls, data storage, backup/recovery, CI/testing, deployment, and outstanding work.
- **Overall Readiness:** **READY WITH LIMITATIONS**
- **Implemented vs. Operationally Verified:** Core security, backup/restore, advisory locking, and quiescence controls are implemented and verified in isolated tests and a controlled local live-data backup + disposable restore. Cloud runtime verification (Render Free) and live Vercel Preview CSP telemetry remain unverified/paused.

## 2. System Architecture

```mermaid
flowchart LR
  User["Browser"] --> Vercel["Vercel Frontend (React + Vite)"]
  Vercel -->|"/api/* rewrite"| Render["Render Backend (FastAPI)"]
  Render --> Supabase["Supabase PostgreSQL"]
  Render -->|"Cloudflare Tunnel + Bearer"| OllamaGW["Local Ollama Gateway (127.0.0.1:11435)"]
  Render -->|"Cloudflare Tunnel + Bearer"| ChromaGW["Local Chroma Gateway (127.0.0.1:11436)"]
  OllamaGW --> Ollama["Local Ollama (127.0.0.1:11434)"]
  ChromaGW --> Chroma["Local ChromaDB 1.5.9 (127.0.0.1:8000)"]
```

- **Local Development:** Uses SQLite (`MyCodeAI/data/mycodeai.db`), local ChromaDB 1.5.9 (`MyCodeAI/data/chroma/`), and local Ollama.
- **Intended Deployment:** Vercel frontend, Render Free backend, Supabase PostgreSQL, and local Windows Ollama/ChromaDB exposed via authenticated Cloudflare Quick Tunnels.

## 3. Repository Structure

- `frontend/` — React + TypeScript + Vite application and `vercel.json`
- `backend/app/` — FastAPI application (`main.py`, `auth/`, `api/routes/`, `core/quiescence.py`, `database/`, `rag/`, `security/`)
- `scripts/` — `backup_manager.py`, `service_lifecycle.py`, `chroma_gateway.py`, `ollama_gateway.py`
- `docs/` — Project documentation
- `data/` — Local runtime SQLite (`mycodeai.db`) and ChromaDB (`chroma/`)
- `.github/workflows/` — GitHub Actions CI (`ci.yml`)

## 4. Authentication and Security

- **JWT & Revocation:** `get_current_user` validates JWT signature, expiration, `is_active`, and `token_version`.
- **Password Hashing:** Argon2id/bcrypt password hashing and verification.
- **Cookies & CSRF:** `HttpOnly` access-token cookies with double-submit CSRF verification on `POST`, `PUT`, `PATCH`, and `DELETE`.
- **Admin Authorization:** `require_admin` with SQLite `BEGIN IMMEDIATE` / PostgreSQL `SELECT ... FOR UPDATE` last-admin protection.
- **Network & Headers:** `TrustedHostMiddleware` (`ALLOWED_HOSTS`), `CORSMiddleware` (`CORS_ORIGINS`), `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy`, `Permissions-Policy`, `Content-Security-Policy`, and `HSTS` (HTTPS).
- **Frontend CSP:** `Content-Security-Policy-Report-Only` (with `object-src 'none'`, `frame-ancestors 'none'`, `base-uri 'self'`, `form-action 'self'`) and `Permissions-Policy` in `frontend/vercel.json`.
- **Gateways & Maintenance:** `ollama_gateway.py`, `chroma_gateway.py`, and `/_internal/quiesce` + `/_internal/resume` enforce loopback-only access and constant-time (`hmac.compare_digest`) bearer authentication.

## 5. Data Storage and RAG

- **SQLite / PostgreSQL:** Application users, projects, conversations, messages, and Alembic migrations.
- **ChromaDB 1.5.9:** Vector persistence for `rag_documents` and `rag_code`.
- **Ollama:** Local chat and embedding inference behind `ollama_gateway.py`.

## 6. Backup and Recovery

See [BACKUP_AND_RECOVERY.md](BACKUP_AND_RECOVERY.md) for full CLI usage and state matrices.
- **Backup & Verification:** `run_backup()` uses SQLite `Connection.backup()`, ChromaDB 1.5.9 schema + per-collection HNSW checks, `PathValidator`, atomic `.staging_<id>` -> `backup_<id>`, and `verify_backup()` SHA-256 verification.
- **Advisory Locking:** `_advisory_lock()` (`msvcrt.locking` / `fcntl.flock`) coordinates `run_backup()`, `verify_backup()`, `cleanup_backups()`, and `restore_backup()` via `<backup_root>\.backup_manager.lock`.
- **Restore & Rollback:** `restore_backup()` holds the lock across its entire lifecycle, binds `.restore_identity.json`, performs independent SQLite/ChromaDB rollback, and preserves `RECOVERY_REQUIRED` material.
- **Historical Verification Evidence:**
  - Live-data backup: `backup_20261229_115409Z_e31b637c` (11 files verified, `sqlite_quick_check: "ok"`, `chroma_quick_check: "ok"`).
  - Disposable restore: `restore_test_20261229_172200` (`RESTORE_COMPLETED`, `rag_code: 2000`, `rag_documents: 6`).
  - Local isolated test suite: **59/59** passing.

## 7. Testing and CI

- **Backend & Backup/Lifecycle Tests:** `backend/tests/` (unit + integration, including `test_backup_manager.py`, `test_service_lifecycle.py`, `test_windows_service_lifecycle.py`, `test_csrf_and_security_headers.py`).
- **Ruff:** `ruff check backend scripts` (`0.17.8`) passed locally.
- **CI:** `.github/workflows/ci.yml` runs 8 jobs (`ruff`, `backend`, `backend-ubuntu`, `frontend`, `security`, `hygiene`, `backend-requirements-smoke`, `postgres-migrations-and-api`). Note: `.github/workflows/ci.yml` currently contains a deferred, uncommitted Ruff scope alignment (`ruff check backend scripts`).

## 8. Deployment Architecture and Operations

- **Vercel + Render + Supabase + Local Tunnels:** Frontend on Vercel, backend on Render Free, database on Supabase PostgreSQL, local Ollama/ChromaDB via Cloudflare Quick Tunnels.
- **Current Status:** Render Free runtime investigation is paused; live cloud runtime is not currently verified; Vercel Preview CSP validation is blocked pending an existing Preview URL.

## 9. Backup and Operational Safety Warnings

- Never run `restore_backup()` against live data without an independently verified recovery copy.
- Ensure FastAPI, gateway, and ChromaDB are quiesced/stopped before coordinated backup or restore.
- Preserve backup manifests and SHA-256 verification.
- Do not manually modify ChromaDB persistence files while services are active.
- Treat `RECOVERY_REQUIRED` states as requiring operator investigation.

## 10. Outstanding Work Register

| ID | Item | Status |
|---|---|---|
| R1 | Deferred `.github/workflows/ci.yml` commit/push | Awaiting explicit authorization |
| R2 | Render Free runtime investigation | Paused |
| R3 | Vercel Preview CSP runtime validation | Blocked; existing URL required |
| R4 | CSP telemetry and `unsafe-inline` hardening | Future assessment |
| R5 | Live maintenance endpoint verification | Not performed |
| R6 | Live startup verification against disposable restored data | Not performed |
| R7 | Disposable test-directory cleanup | Awaiting explicit authorization |

## 11. Existing Documentation References

- [API.md](API.md)
- [ARCHITECTURE.md](ARCHITECTURE.md)
- [BACKUP_AND_RECOVERY.md](BACKUP_AND_RECOVERY.md)
- [DEPLOYMENT.md](DEPLOYMENT.md)
- [DEVELOPMENT.md](DEVELOPMENT.md)
- [SECURITY.md](SECURITY.md)

## 12. Final Handover Assessment

Core security and recovery implementation has strong reported test evidence (**59/59** local tests, live-data backup, and disposable restore verified historically). Deployment readiness remains limited by unavailable live cloud runtime evidence. The project is **READY WITH LIMITATIONS**, and all deferred actions require separate explicit authorization.
