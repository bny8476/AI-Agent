"""Audit checkpoint schema, strict validation, and canonical SHA-256 serialization (Phase P.28.2).

Note: SHA-256 checkpoint hashing provides integrity checking, not authenticity.
A privileged attacker able to replace the checkpoint can recalculate its SHA-256 hash.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Mapping, Optional

CHECKPOINT_FORMAT_VERSION = 1
SUPPORTED_AUDIT_CHAIN_VERSION = 1
MAX_CHECKPOINT_ID_LEN = 128
MAX_SERIALIZED_BYTES = 16384

_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
_SAFE_ID_RE = re.compile(r"^[^\x00-\x1f\x7f/\\]+$")

_REQUIRED_FIELDS = frozenset({
    "format_version",
    "chain_version",
    "checkpoint_id",
    "chain_seq",
    "record_hash",
    "anchor_seq",
    "anchor_hash",
    "created_at",
    "checkpoint_hash",
})


class CheckpointError(ValueError):
    """Base error for audit checkpoint validation and serialization."""


class CheckpointMalformedError(CheckpointError):
    """Raised when serialized JSON or UTF-8 input is malformed."""


class CheckpointSchemaError(CheckpointError):
    """Raised when checkpoint fields violate schema or consistency rules."""


class UnsupportedCheckpointFormatError(CheckpointError):
    """Raised when format_version is unsupported."""


class UnsupportedAuditChainVersionError(CheckpointError):
    """Raised when chain_version is unsupported."""


class CheckpointHashMismatchError(CheckpointError):
    """Raised when stored checkpoint_hash does not match calculated SHA-256."""


@dataclass(frozen=True)
class AuditCheckpoint:
    format_version: int
    chain_version: int
    checkpoint_id: str
    chain_seq: int
    record_hash: str
    anchor_seq: Optional[int]
    anchor_hash: Optional[str]
    created_at: str
    checkpoint_hash: str


def _validate_nonneg_int(name: str, value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise CheckpointSchemaError(f"{name} must be a non-negative integer.")
    return value


def _validate_hex64(name: str, value: Any) -> str:
    if not isinstance(value, str) or not _HEX64_RE.fullmatch(value):
        raise CheckpointSchemaError(f"{name} must be 64 lowercase hexadecimal characters.")
    return value


def _validate_checkpoint_id(value: Any) -> str:
    if not isinstance(value, str) or not value or len(value) > MAX_CHECKPOINT_ID_LEN:
        raise CheckpointSchemaError(f"checkpoint_id must be a non-empty string <= {MAX_CHECKPOINT_ID_LEN} chars.")
    if not _SAFE_ID_RE.fullmatch(value):
        raise CheckpointSchemaError("checkpoint_id contains disallowed control or path-separator characters.")
    return value


def _validate_utc_timestamp(value: Any) -> str:
    if not isinstance(value, str) or not value:
        raise CheckpointSchemaError("created_at must be a non-empty UTC ISO-8601 string.")
    try:
        dt = datetime.fromisoformat(value)
    except ValueError as exc:
        raise CheckpointSchemaError("created_at is not a valid ISO-8601 timestamp.") from exc
    if dt.tzinfo is None or dt.utcoffset() != timezone.utc.utcoffset(dt):
        raise CheckpointSchemaError("created_at must have an explicit UTC timezone.")
    return dt.astimezone(timezone.utc).isoformat()


def _validate_core_fields(data: Mapping[str, Any]) -> dict[str, Any]:
    fmt = data.get("format_version")
    if isinstance(fmt, bool) or not isinstance(fmt, int):
        raise CheckpointSchemaError("format_version must be an integer.")
    if fmt != CHECKPOINT_FORMAT_VERSION:
        raise UnsupportedCheckpointFormatError(f"Unsupported checkpoint format_version: {fmt}")

    cver = data.get("chain_version")
    if isinstance(cver, bool) or not isinstance(cver, int):
        raise CheckpointSchemaError("chain_version must be an integer.")
    if cver != SUPPORTED_AUDIT_CHAIN_VERSION:
        raise UnsupportedAuditChainVersionError(f"Unsupported audit chain_version: {cver}")

    checkpoint_id = _validate_checkpoint_id(data.get("checkpoint_id"))
    chain_seq = _validate_nonneg_int("chain_seq", data.get("chain_seq"))
    record_hash = _validate_hex64("record_hash", data.get("record_hash"))

    anchor_seq_raw = data.get("anchor_seq")
    anchor_hash_raw = data.get("anchor_hash")
    if (anchor_seq_raw is None) != (anchor_hash_raw is None):
        raise CheckpointSchemaError("anchor_seq and anchor_hash must both be null or both be populated.")

    anchor_seq: Optional[int] = None
    anchor_hash: Optional[str] = None
    if anchor_seq_raw is not None:
        anchor_seq = _validate_nonneg_int("anchor_seq", anchor_seq_raw)
        anchor_hash = _validate_hex64("anchor_hash", anchor_hash_raw)
        if anchor_seq > chain_seq:
            raise CheckpointSchemaError("anchor_seq cannot exceed chain_seq.")
        if anchor_seq == chain_seq and anchor_hash != record_hash:
            raise CheckpointSchemaError("anchor_hash must equal record_hash when anchor_seq == chain_seq.")

    created_at = _validate_utc_timestamp(data.get("created_at"))
    return {
        "format_version": fmt,
        "chain_version": cver,
        "checkpoint_id": checkpoint_id,
        "chain_seq": chain_seq,
        "record_hash": record_hash,
        "anchor_seq": anchor_seq,
        "anchor_hash": anchor_hash,
        "created_at": created_at,
    }


def _canonical_json_bytes(payload: Mapping[str, Any]) -> bytes:
    return json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")


def calculate_audit_checkpoint_hash(payload: Mapping[str, Any]) -> str:
    """Calculate SHA-256 over canonical checkpoint content excluding checkpoint_hash."""
    core = _validate_core_fields(payload)
    return hashlib.sha256(_canonical_json_bytes(core)).hexdigest()


def create_audit_checkpoint_payload(
    *,
    checkpoint_id: str,
    chain_seq: int,
    record_hash: str,
    created_at: str,
    anchor_seq: Optional[int] = None,
    anchor_hash: Optional[str] = None,
    format_version: int = CHECKPOINT_FORMAT_VERSION,
    chain_version: int = SUPPORTED_AUDIT_CHAIN_VERSION,
) -> AuditCheckpoint:
    """Construct an in-memory validated AuditCheckpoint with computed checkpoint_hash."""
    base = {
        "format_version": format_version,
        "chain_version": chain_version,
        "checkpoint_id": checkpoint_id,
        "chain_seq": chain_seq,
        "record_hash": record_hash,
        "anchor_seq": anchor_seq,
        "anchor_hash": anchor_hash,
        "created_at": created_at,
    }
    core = _validate_core_fields(base)
    cp_hash = hashlib.sha256(_canonical_json_bytes(core)).hexdigest()
    return AuditCheckpoint(**core, checkpoint_hash=cp_hash)


def validate_audit_checkpoint(obj: AuditCheckpoint | Mapping[str, Any]) -> AuditCheckpoint:
    """Validate an AuditCheckpoint or mapping, including strict schema and hash verification."""
    if isinstance(obj, AuditCheckpoint):
        data: dict[str, Any] = {
            "format_version": obj.format_version,
            "chain_version": obj.chain_version,
            "checkpoint_id": obj.checkpoint_id,
            "chain_seq": obj.chain_seq,
            "record_hash": obj.record_hash,
            "anchor_seq": obj.anchor_seq,
            "anchor_hash": obj.anchor_hash,
            "created_at": obj.created_at,
            "checkpoint_hash": obj.checkpoint_hash,
        }
    elif isinstance(obj, Mapping):
        keys = set(obj.keys())
        missing = _REQUIRED_FIELDS - keys
        if missing:
            raise CheckpointSchemaError(f"Missing required checkpoint fields: {sorted(missing)}")
        extra = keys - _REQUIRED_FIELDS
        if extra:
            raise CheckpointSchemaError(f"Unexpected checkpoint fields: {sorted(extra)}")
        data = dict(obj)
    else:
        raise CheckpointSchemaError("Checkpoint must be an AuditCheckpoint or mapping.")

    core = _validate_core_fields(data)
    stored_hash = _validate_hex64("checkpoint_hash", data.get("checkpoint_hash"))
    expected_hash = hashlib.sha256(_canonical_json_bytes(core)).hexdigest()
    if stored_hash != expected_hash:
        raise CheckpointHashMismatchError("Checkpoint hash mismatch.")
    return AuditCheckpoint(**core, checkpoint_hash=stored_hash)


def serialize_audit_checkpoint(checkpoint: AuditCheckpoint | Mapping[str, Any]) -> bytes:
    """Validate and return canonical UTF-8 JSON bytes for a complete checkpoint."""
    cp = validate_audit_checkpoint(checkpoint)
    return _canonical_json_bytes({
        "format_version": cp.format_version,
        "chain_version": cp.chain_version,
        "checkpoint_id": cp.checkpoint_id,
        "chain_seq": cp.chain_seq,
        "record_hash": cp.record_hash,
        "anchor_seq": cp.anchor_seq,
        "anchor_hash": cp.anchor_hash,
        "created_at": cp.created_at,
        "checkpoint_hash": cp.checkpoint_hash,
    })


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for k, v in pairs:
        if k in result:
            raise CheckpointMalformedError(f"Duplicate JSON key: {k}")
        result[k] = v
    return result


def _reject_nonfinite(val: str) -> Any:
    raise CheckpointMalformedError(f"Non-finite JSON constant not allowed: {val}")


def deserialize_audit_checkpoint(raw: bytes) -> AuditCheckpoint:
    """Parse UTF-8 JSON bytes into a strictly validated AuditCheckpoint."""
    if not isinstance(raw, (bytes, bytearray)) or len(raw) > MAX_SERIALIZED_BYTES:
        raise CheckpointMalformedError("Serialized checkpoint must be bounded bytes.")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise CheckpointMalformedError("Invalid UTF-8 in serialized checkpoint.") from exc
    try:
        parsed = json.loads(
            text,
            object_pairs_hook=_reject_duplicate_keys,
            parse_constant=_reject_nonfinite,
        )
    except CheckpointMalformedError:
        raise
    except json.JSONDecodeError as exc:
        raise CheckpointMalformedError("Malformed JSON in serialized checkpoint.") from exc
    if not isinstance(parsed, dict):
        raise CheckpointSchemaError("Serialized checkpoint must be a JSON object.")
    return validate_audit_checkpoint(parsed)
