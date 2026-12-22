# Development & Testing

## Environment Configuration
- Backend: copy `backend/.env.example` to `backend/.env`.
- Frontend: `frontend/.env` with `VITE_API_BASE_URL=http://127.0.0.1:8000`.

## Running Tests
### Backend
```powershell
.\backend\.venv\Scripts\python.exe -m pytest backend/tests -v
```

### Frontend Build
```powershell
cd frontend
npm run build
```


## RAG Document Reconciliation & Maintenance

### Purpose
The RAG reconciliation utility (`backend.app.rag.reconcile`) compares SQLite/PostgreSQL `RAGDocument` metadata against ChromaDB `rag_documents` vector metadata to identify inconsistencies without modifying data during the default dry-run. It does **not** inspect or clean `rag_code`.

### Requirements
- Run from the `MyCodeAI/` project root with the project's Python environment activated.
- Ensure the configured database and ChromaDB storage/server are accessible.
- No Redis dependency, application restart, or background worker is required.

### Default Dry-Run
```powershell
python -m backend.app.rag.reconcile
```
- Dry-run (`apply=False`) is the default: no database rows or ChromaDB vectors are deleted.
- Exit code `0` indicates success; exit code `1` indicates a database, ChromaDB, or incomplete-scan failure.

### Case Interpretation

| Case | Meaning | Recommended response |
|---|---|---|
| A — Orphan vectors | ChromaDB vectors have no matching database document/user pair | Investigate; cleanup requires separate authorization |
| B — Missing vectors | Database document exists but no vectors were found | Investigate indexing; do not delete the database row |
| C — Incomplete indexing | Indexed vector count differs from recorded chunk count | Investigate indexing consistency |
| D — Ambiguous metadata | Required ownership or document metadata is missing/malformed | Leave untouched pending investigation |

A Case A result is a cleanup candidate only, not automatic permission to delete.

### Cleanup Authorization Boundary
Reference command (destructive — do **not** run during routine dry-run inspection):

```powershell
python -m backend.app.rag.reconcile --apply
```
- Requires separate review and explicit authorization.
- Create and verify a protected database backup before running an authorized cleanup.
- Ensure no document uploads or indexing operations are in progress.
- Only confirmed Case A candidates are eligible; Cases B/C/D and `rag_code` are never touched.
- Re-run `python -m backend.app.rag.reconcile` (dry-run) after an authorized cleanup to confirm `orphan_vectors` is empty.

### Failure Handling
- Stop immediately if the database or ChromaDB is unavailable, pagination is incomplete, metadata scanning fails, or the CLI returns exit code `1`.
- Resolve the underlying issue and repeat the default dry-run; never bypass safeguards or perform manual deletion.

### Supported Architectures
- **Local:** SQLite + embedded ChromaDB.
- **Production single:** PostgreSQL + ChromaDB server.
- **Production multi:** PostgreSQL + ChromaDB server (Redis is used by the wider production application, not by reconciliation).

### Safety Limitations
- A narrow concurrency/TOCTOU window exists between database revalidation and vector deletion; avoid running `--apply` while uploads or indexing are active.
- Reconciliation is a manual maintenance utility, not an automatic repair service.
