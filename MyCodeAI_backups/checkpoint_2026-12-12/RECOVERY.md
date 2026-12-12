# MyCodeAI Recovery Guide (Phase 25 Checkpoint)

- **Git Branch:** `main`
- **Git Commit:** `bdfc101`
- **Git Tag:** `checkpoint-phase-25`
- **Backup Directory:** `C:\Users\user\Documents\AI Agent\MyCodeAI_backups\checkpoint_2026-12-12`

## Backup Contents
- `mycodeai.db` — Consistent SQLite database backup
- `chroma/` — ChromaDB vector store persistence directory
- `.env` — Local environment configuration (kept outside Git)

## Restore Steps (Stop Application First)
1. **Stop** both the FastAPI backend and Vite frontend before restoring any files.
2. **Restore Source:**
   ```powershell
   git checkout checkpoint-phase-25
   ```
3. **Restore Database & ChromaDB:**
   - Copy `mycodeai.db` to `MyCodeAI\data\mycodeai.db` (remove any stale `-wal` / `-shm` files first).
   - Replace `MyCodeAI\data\chroma` with `chroma\`.
   - Copy `.env` to `MyCodeAI\.env` (never commit `.env` or secrets to Git).
4. **Install & Start:**
   - Backend: `MyCodeAI\backend\.venv313\Scripts\python.exe -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000`
   - Frontend: `cd MyCodeAI\frontend; npm install; npm run dev`
