"""
Tests for the Ed25519-signed, hash-chained tamper-evident audit log.
"""

import json
import tempfile
import time
from dataclasses import asdict, replace
from pathlib import Path

import pytest

from chof_kernel.audit import GENESIS_HASH, AuditLog
from chof_kernel.kernel import GateDecision, GateState


def _decision(seq: int, state: GateState = GateState.GREEN) -> GateDecision:
    return GateDecision(
        request_id=f"req-{seq:03d}",
        timestamp=time.time(),
        state=state,
        h_required=70.0,
        h_available=80.0,
        reasoning=f"test decision {seq}",
        triggered_rules=[f"rule-{seq}"],
    )


def test_first_entry_points_to_genesis():
    log = AuditLog()
    entry = log.record(_decision(0))
    assert entry.sequence == 0
    assert entry.previous_hash == GENESIS_HASH


def test_subsequent_entries_chain_correctly():
    log = AuditLog()
    e0 = log.record(_decision(0))
    e1 = log.record(_decision(1))
    e2 = log.record(_decision(2))
    assert e1.previous_hash == e0.compute_hash()
    assert e2.previous_hash == e1.compute_hash()


def test_signatures_are_verifiable():
    log = AuditLog()
    for i in range(5):
        log.record(_decision(i))
    ok, reason = log.verify()
    assert ok, f"verification failed: {reason}"


def test_round_trip_export_and_load():
    log = AuditLog()
    for i in range(3):
        log.record(_decision(i, state=GateState.GREEN if i % 2 == 0 else GateState.YELLOW))

    with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as tmp:
        path = Path(tmp.name)
    try:
        log.export_json(path)
        entries, ok, reason = AuditLog.load_for_verification(path)
        assert ok, reason
        assert len(entries) == 3
    finally:
        path.unlink(missing_ok=True)


def test_tampered_reasoning_invalidates_chain():
    """If an adversary modifies an entry's reasoning field after the fact,
    verification must FAIL — the signature won't validate."""
    log = AuditLog()
    for i in range(3):
        log.record(_decision(i))

    with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as tmp:
        path = Path(tmp.name)
    try:
        log.export_json(path)
        # Tamper: change the reasoning of entry 1.
        data = json.loads(path.read_text())
        data["entries"][1]["reasoning"] = "MALICIOUSLY MODIFIED"
        path.write_text(json.dumps(data))

        entries, ok, reason = AuditLog.load_for_verification(path)
        assert not ok
        assert "signature" in reason.lower() or "chain" in reason.lower()
    finally:
        path.unlink(missing_ok=True)


def test_tampered_chain_link_invalidates():
    """If an adversary modifies entry 1's previous_hash to remove entry 0,
    the chain breaks and verification fails."""
    log = AuditLog()
    for i in range(3):
        log.record(_decision(i))

    with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as tmp:
        path = Path(tmp.name)
    try:
        log.export_json(path)
        data = json.loads(path.read_text())
        data["entries"][1]["previous_hash"] = GENESIS_HASH  # pretend it's the first
        path.write_text(json.dumps(data))

        entries, ok, reason = AuditLog.load_for_verification(path)
        assert not ok
    finally:
        path.unlink(missing_ok=True)


def test_public_key_is_consistent_across_entries():
    log = AuditLog()
    entries = [log.record(_decision(i)) for i in range(4)]
    pks = {e.signer_public_key for e in entries}
    assert len(pks) == 1


def test_signed_body_excludes_signature_field():
    """The signed body must NOT include the signature itself (the signature
    can't sign over itself). Verify by ensuring the canonical body is
    deterministic and excludes any signature-like keys."""
    log = AuditLog()
    entry = log.record(_decision(0))
    body = entry.signed_body
    parsed = json.loads(body.decode("ascii"))
    assert "signature" not in parsed
    assert "signer_public_key" not in parsed


def test_signed_body_has_no_whitespace_padding():
    """Canonical signed body must not contain JSON whitespace padding."""
    log = AuditLog()
    dec = GateDecision(
        request_id="req-0",
        timestamp=1700000000.0,
        state=GateState.GREEN,
        h_required=70.0,
        h_available=80.0,
        reasoning="ok",
        triggered_rules=("r0",),
    )
    entry = log.record(dec)
    body = entry.signed_body
    assert b": " not in body
    assert b", " not in body


def test_audit_entry_triggered_rules_is_immutable_tuple():
    """AuditEntry.triggered_rules and AuditLog.entries must be immutable tuples."""
    log = AuditLog()
    entry = log.record(_decision(0))
    assert isinstance(entry.triggered_rules, tuple)
    assert not hasattr(entry.triggered_rules, "append")
    assert isinstance(log.entries, tuple)


def test_load_rejects_resigned_entry_with_different_key(tmp_path):
    """Entry signed by a different key than data['public_key'] must fail load verification."""
    log = AuditLog()
    log.record(_decision(0))
    path = tmp_path / "audit.json"
    log.export_json(path)

    attacker_log = AuditLog()
    attacker_entry = attacker_log.record(_decision(0))

    data = json.loads(path.read_text(encoding="utf-8"))
    data["entries"][0] = asdict(attacker_entry)
    path.write_text(json.dumps(data), encoding="utf-8")

    _, ok, reason = AuditLog.load_for_verification(path)
    assert not ok
    assert "signer_public_key" in reason


def test_load_rejects_whole_log_resigned_under_untrusted_key(tmp_path):
    """Supplying trusted_public_key rejects a log forged under another keypair."""
    expected_log = AuditLog()
    attacker_log = AuditLog()
    attacker_log.record(_decision(0))
    path = tmp_path / "forged.json"
    attacker_log.export_json(path)

    _, ok_untrusted, reason = AuditLog.load_for_verification(
        path, trusted_public_key=expected_log.public_key_hex
    )
    assert not ok_untrusted
    assert "public_key" in reason

    _, ok_trusted, _ = AuditLog.load_for_verification(
        path, trusted_public_key=attacker_log.public_key_hex
    )
    assert ok_trusted


def test_load_detects_trailing_truncation(tmp_path):
    """Dropping trailing entries must fail entry_count validation."""
    log = AuditLog()
    for i in range(3):
        log.record(_decision(i))
    path = tmp_path / "truncated.json"
    log.export_json(path)

    data = json.loads(path.read_text(encoding="utf-8"))
    data["entries"].pop()
    path.write_text(json.dumps(data), encoding="utf-8")

    _, ok, reason = AuditLog.load_for_verification(path)
    assert not ok
    assert "entry_count" in reason


def test_verify_and_load_reject_sequence_mismatch(tmp_path):
    """Out-of-order or gapped sequence numbers fail verify() and load_for_verification()."""
    log = AuditLog()
    log.record(_decision(0))
    e1 = log.record(_decision(1))

    gapped = replace(e1, sequence=2)
    sig = log._private_key.sign(gapped.signed_body).hex()
    log._entries[1] = replace(gapped, signature=sig)

    ok_mem, reason_mem = log.verify()
    assert not ok_mem
    assert "sequence" in reason_mem.lower()

    path = tmp_path / "gap.json"
    log.export_json(path)
    _, ok_disk, reason_disk = AuditLog.load_for_verification(path)
    assert not ok_disk
    assert "sequence" in reason_disk.lower()


def test_export_and_load_utf8_round_trip(tmp_path):
    """UTF-8 characters in reasoning round-trip through export and load."""
    log = AuditLog()
    dec = GateDecision(
        request_id="req-utf8",
        timestamp=time.time(),
        state=GateState.GREEN,
        h_required=50.0,
        h_available=90.0,
        reasoning="café — oversight verified",
        triggered_rules=("rule-utf8",),
    )
    log.record(dec)
    path = tmp_path / "utf8.json"
    log.export_json(path)

    entries, ok, _ = AuditLog.load_for_verification(path)
    assert ok
    assert entries[0].reasoning == "café — oversight verified"


def test_private_key_bytes_round_trip():
    """AuditLog can export and reload raw 32-byte Ed25519 private keys."""
    log1 = AuditLog()
    raw = log1.export_private_key_bytes()
    log2 = AuditLog.from_private_key_bytes(raw)
    assert log1.public_key_hex == log2.public_key_hex


def test_pem_file_round_trip(tmp_path):
    """AuditLog can export and reload PKCS#8 PEM private key files."""
    log1 = AuditLog()
    pem_path = tmp_path / "key.pem"
    log1.export_pem_file(pem_path, password=b"test-passphrase")
    log2 = AuditLog.from_pem_file(pem_path, password=b"test-passphrase")
    assert log1.public_key_hex == log2.public_key_hex


def test_from_env_loads_hex_and_pem(tmp_path, monkeypatch):
    """AuditLog.from_env loads hex raw keys and PEM strings from environment variables."""
    log1 = AuditLog()
    monkeypatch.setenv("CHOF_TEST_HEX_KEY", log1.export_private_key_bytes().hex())
    log_hex = AuditLog.from_env("CHOF_TEST_HEX_KEY")
    assert log_hex.public_key_hex == log1.public_key_hex

    pem_path = tmp_path / "env_key.pem"
    log1.export_pem_file(pem_path)
    monkeypatch.setenv("CHOF_TEST_PEM_KEY", pem_path.read_text(encoding="utf-8"))
    log_pem = AuditLog.from_env("CHOF_TEST_PEM_KEY")
    assert log_pem.public_key_hex == log1.public_key_hex


def test_from_env_missing_raises(monkeypatch):
    """AuditLog.from_env raises ValueError when the env var is unset."""
    monkeypatch.delenv("CHOF_MISSING_KEY", raising=False)
    with pytest.raises(ValueError, match="CHOF_MISSING_KEY"):
        AuditLog.from_env("CHOF_MISSING_KEY")
