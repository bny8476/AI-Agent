"""Unit tests for audit checkpoint schema and canonical serialization (Phase P.28.2)."""

from __future__ import annotations

import json

import pytest

from backend.app.security.audit_checkpoint import (
    CheckpointHashMismatchError,
    CheckpointMalformedError,
    CheckpointSchemaError,
    UnsupportedAuditChainVersionError,
    UnsupportedCheckpointFormatError,
    calculate_audit_checkpoint_hash,
    create_audit_checkpoint_payload,
    deserialize_audit_checkpoint,
    serialize_audit_checkpoint,
    validate_audit_checkpoint,
)

H1 = "a" * 64
H2 = "b" * 64
TS = "2027-01-02T11:50:00+00:00"


def test_valid_checkpoints_and_deterministic_serialization():
    cp1 = create_audit_checkpoint_payload(checkpoint_id="cp-1", chain_seq=10, record_hash=H1, created_at=TS)
    raw1 = serialize_audit_checkpoint(cp1)
    raw2 = serialize_audit_checkpoint(cp1)
    assert raw1 == raw2
    assert deserialize_audit_checkpoint(raw1) == cp1

    cp_anchor = create_audit_checkpoint_payload(
        checkpoint_id="cp-α", chain_seq=10, record_hash=H1, anchor_seq=5, anchor_hash=H2, created_at=TS
    )
    assert validate_audit_checkpoint(cp_anchor) == cp_anchor

    cp_at_anchor = create_audit_checkpoint_payload(
        checkpoint_id="cp-eq", chain_seq=5, record_hash=H1, anchor_seq=5, anchor_hash=H1, created_at=TS
    )
    assert cp_at_anchor.anchor_seq == cp_at_anchor.chain_seq


def test_hashing_and_mismatch():
    cp1 = create_audit_checkpoint_payload(checkpoint_id="cp-1", chain_seq=10, record_hash=H1, created_at=TS)
    cp2 = create_audit_checkpoint_payload(checkpoint_id="cp-1", chain_seq=11, record_hash=H1, created_at=TS)
    assert cp1.checkpoint_hash != cp2.checkpoint_hash
    assert calculate_audit_checkpoint_hash({
        "format_version": 1, "chain_version": 1, "checkpoint_id": "cp-1",
        "chain_seq": 10, "record_hash": H1, "anchor_seq": None, "anchor_hash": None,
        "created_at": TS, "checkpoint_hash": "f" * 64,
    }) == cp1.checkpoint_hash

    bad_raw = serialize_audit_checkpoint(cp1).replace(cp1.checkpoint_hash.encode(), ("0" * 64).encode())
    with pytest.raises(CheckpointHashMismatchError):
        deserialize_audit_checkpoint(bad_raw)


@pytest.mark.parametrize("bad_kwargs", [
    {"format_version": 2},
    {"chain_version": 2},
    {"chain_seq": True},
    {"chain_seq": -1},
    {"record_hash": "abc"},
    {"record_hash": "A" * 64},
    {"checkpoint_id": ""},
    {"checkpoint_id": "x" * 129},
    {"checkpoint_id": "bad/id"},
    {"anchor_seq": 5, "anchor_hash": None},
    {"anchor_seq": None, "anchor_hash": H2},
    {"anchor_seq": 11, "anchor_hash": H2},
    {"anchor_seq": 10, "anchor_hash": H2},
    {"created_at": "2027-01-02T11:50:00"},
    {"created_at": "2027-01-02T11:50:00+05:00"},
    {"created_at": "not-a-date"},
])
def test_field_and_timestamp_validation(bad_kwargs):
    kw = dict(checkpoint_id="cp-1", chain_seq=10, record_hash=H1, created_at=TS)
    kw.update(bad_kwargs)
    with pytest.raises((CheckpointSchemaError, UnsupportedCheckpointFormatError, UnsupportedAuditChainVersionError)):
        create_audit_checkpoint_payload(**kw)


def test_deserialization_rejects_malformed_and_unexpected():
    cp = create_audit_checkpoint_payload(checkpoint_id="cp-1", chain_seq=10, record_hash=H1, created_at=TS)
    d = json.loads(serialize_audit_checkpoint(cp))

    with pytest.raises(CheckpointMalformedError):
        deserialize_audit_checkpoint(b"\xff\xfe")
    with pytest.raises(CheckpointMalformedError):
        deserialize_audit_checkpoint(b"{bad json")
    with pytest.raises(CheckpointMalformedError):
        deserialize_audit_checkpoint(b'{"a": 1, "a": 2}')
    with pytest.raises(CheckpointMalformedError):
        deserialize_audit_checkpoint(b'{"a": NaN}')

    d_extra = dict(d, extra=1)
    with pytest.raises(CheckpointSchemaError):
        validate_audit_checkpoint(d_extra)

    d_missing = dict(d)
    d_missing.pop("record_hash")
    with pytest.raises(CheckpointSchemaError):
        validate_audit_checkpoint(d_missing)
