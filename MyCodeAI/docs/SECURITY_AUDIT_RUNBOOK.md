# Security Audit Operator Runbook

This runbook documents MyCodeAI's centralized security audit system (Phases P.23–P.25). It is based on the verified implementation in `backend/app/security/audit.py`, `backend/app/database/models.py`, and `backend/app/api/routes/admin.py`.

---

## A. Purpose and Architecture

- **`SecurityAuditService`** (`backend/app/security/audit.py`): Validates, sanitizes, and durably persists `SecurityAuditRecord` entries.
- **`SecurityAuditEvent`** (`backend/app/database/models.py`, table `security_audit_events`): Stores `event_id`, `event_type`, `occurred_at` (UTC), `outcome` (`success`, `denied`, `failed`), `source`, `request_id`, `user_id`, `session_id`, `tool_name`, `policy_id`, `decision`, `reason_code`, `metadata_json`, `chain_seq`, `prev_hash`, and `record_hash`.
- **`SecurityAuditChainAnchor`** (`backend/app/database/models.py`, table `security_audit_chain_anchors`): Stores `anchor_id`, `last_pruned_seq`, `last_pruned_hash`, and `updated_at` to preserve chain continuity across retention pruning.
- **Event sources:**
  - `auth.routes` / `auth.dependencies`: login success/failure/rate-limit, logout, missing/invalid/expired tokens, admin role denials.
  - `admin.routes`: user suspension/reactivation, audit-events viewing (`admin.audit_events_viewed`).
  - `harness.executor`: `policy.evaluated`, `policy.blocked`, `policy.evaluation_failed`, `tool.failed`.
  - `terminal.session_manager`: terminal command execution, approval, denial, and failure events.
- **Safe metadata handling:** Metadata is validated and sanitized before persistence; passwords, tokens, cookies, raw request bodies, and raw exception traces are never recorded.
- **`fail_closed=True` vs `fail_closed=False`:**
  - `fail_closed=True` (used for privileged terminal pre-execution): if audit persistence fails, `AuditPersistenceError` is raised and execution is blocked.
  - `fail_closed=False` (used for auth, authz, admin, and harness events): audit persistence failures are logged as warnings and return `False` without breaking the API/auth flow.

---

## B. SHA-256 Chain Integrity

- **Canonical serialization:** `canonicalize_audit_payload()` (`v=1`) serializes `chain_seq`, `prev_hash`, `event_id`, `event_type`, UTC ISO-8601 `occurred_at`, `outcome`, `source`, `request_id`, `user_id`, `session_id`, `tool_name`, `policy_id`, `decision`, `reason_code`, and `metadata_json` using `json.dumps(..., sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")`.
- **Record hash:** `compute_audit_record_hash()` computes `hashlib.sha256(...).hexdigest()` (excluding `record_hash` itself).
- **Linkage & genesis:** `chain_seq` increments monotonically; `prev_hash` links to the previous `record_hash` (or `GENESIS_PREV_HASH = "0" * 64` for `chain_seq = 1`, or `SecurityAuditChainAnchor.last_pruned_hash` after pruning).
- **Legacy records:** Rows created before migration `0004_security_audit_chain.py` have `chain_seq=None` and `record_hash=None` and are reported as `legacy_unverified`.
- **Limitation:** SHA-256 hash chaining provides **tamper-evidence**, not tamper-proof storage. A privileged attacker with direct database access who rewrites the entire table and recomputes all hashes cannot be prevented by the chain alone.

---

## C. Integrity Verification

- **Admin HTTP endpoint:** `GET /api/admin/audit-events/integrity` (requires `Depends(require_admin)`).
- **Python service call:** `verify_audit_chain(session_factory=None)` in `backend/app/security/audit.py` (read-only).
- **Status values:**
  - `valid`: All chained records and applicable retention-anchor checks pass, with `legacy_count == 0`.
  - `tampered`: At least one record's `record_hash` does not match its recomputed canonical SHA-256 hash (highest precedence).
  - `incomplete`: Missing `chain_seq`, missing intermediate records, broken `prev_hash` linkage, or anchor discontinuity without a hash mismatch.
  - `legacy_unverified`: No tampering or discontinuity detected, but `legacy_count > 0` unhashed historical records exist.
  - `error`: Verification could not complete due to an operational/database error.
- **Response fields:** `status`, `verified_count`, `legacy_count`, `anchor_present`, `detail`.

---

## D. Administrative API Reference

### `GET /api/admin/audit-events`
- **Auth:** `Depends(require_admin)` (`401` unauthenticated, `403` non-admin).
- **Filters (allowlisted, parameterized):** `event_type`, `outcome`, `user_id`, `source`, `reason_code`.
- **Pagination & ordering:** `limit` (default `50`, `1..100`), `offset` (default `0`, `>= 0`), ordered newest-first by `(occurred_at DESC, event_id DESC)`.
- **Omitted fields:** `metadata_json` is deliberately omitted from `AdminAuditEventItem`.
- **Access auditing:** Records `admin.audit_events_viewed` (`fail_closed=False`) after a successful query.

### `GET /api/admin/audit-events/integrity`
- **Auth:** `Depends(require_admin)` (`401` unauthenticated, `403` non-admin).
- **Behavior:** Read-only, single `verify_audit_chain()` call per request, no database mutation, no recursive audit event.

---

## E. Retention and Pruning

- **Configuration:** `MYCODEAI_AUDIT_RETENTION_DAYS` (resolved by `resolve_audit_retention_days()`).
  - **Default:** `90` days.
  - **Minimum:** `7` days.
  - **Maximum:** `3650` days.
- **Execution:** Explicit invocation only via `prune_security_audit_events()` (`backend/app/security/audit.py`). Pruning is **never** automatic on startup or requests.
- **Batching & cutoff:** Deletes in bounded batches (`DEFAULT_PRUNE_BATCH_SIZE = 500`, `1..5000`) where `occurred_at < cutoff` (UTC). Records at or newer than `cutoff` are preserved.
- **Anchor & safety:** Updates `SecurityAuditChainAnchor` atomically in the same transaction before deleting each batch, rolls back on error, and is idempotent.

---

## F. Incident Response

- **`tampered`:** Preserve the database file/snapshot and application logs immediately; restrict privileged DB access; record the verification output and timestamp; escalate before any recovery; **never** manually rewrite hashes, delete suspicious rows, or reset `chain_seq`/anchors.
- **`incomplete`:** Preserve the database and logs; investigate whether rows were deleted outside retention or an anchor is missing; escalate before restoring from backup.
- **`legacy_unverified`:** Expected if pre-`0004` rows exist; do not invent hashes for legacy rows.
- **`error`:** Check database connectivity/locks and application logs; retry read-only verification once storage is healthy.
- **Post-restore:** Always run `GET /api/admin/audit-events/integrity` (or `verify_audit_chain()`) after an approved database restore.

---

## G. Backup and Recovery

- Back up `security_audit_events` and `security_audit_chain_anchors` **together** in the same consistent snapshot; restoring one without the other breaks anchor verification.
- Migrations: `0003_security_audit_events.py` (audit table) and `0004_security_audit_chain.py` (chain columns + anchor table).

---

## H. Database-Specific Verification Limitations

- **SQLite:** Uses `BEGIN IMMEDIATE` for writer serialization; runtime-tested in the unit/integration suite.
- **PostgreSQL:** Uses `SELECT pg_advisory_xact_lock(924501)` in `audit.py`; PostgreSQL runtime concurrency and migration behavior remain **unverified** by local tests.

---

## I. Operational Maintenance Checklist

- Periodically check `GET /api/admin/audit-events/integrity`.
- Monitor `security_audit_events` growth and disk capacity via `GET /api/admin/diagnostics/storage`.
- Review `MYCODEAI_AUDIT_RETENTION_DAYS` before any explicit pruning run.
- Verify backups include both `security_audit_events` and `security_audit_chain_anchors`.
- Validate PostgreSQL concurrency/migrations in a staging PostgreSQL environment before production reliance.
