from __future__ import annotations

import json

from verity.verification.evidence import validate_evidence_envelope


def _artifact() -> dict[str, object]:
    digest = "a" * 64
    return {
        "schema": "verity-proof-evidence",
        "schema_version": "0.1.0",
        "profile": "verity-int-bool-v0.1",
        "logic": "qf-lia-bool-v0.1",
        "module": {"ir_sha256": digest},
        "source": {"sha256": digest},
        "functions": [],
        "assumptions": [],
        "producer": {"verity": "0.1.0a0"},
    }


def test_valid_evidence_envelope_remains_unknown_until_independent_checker_exists() -> None:
    result = validate_evidence_envelope(json.dumps(_artifact()))

    assert result.status == "UNKNOWN"
    assert result.artifact is not None
    assert "not implemented" in (result.reason or "")


def test_evidence_reader_rejects_duplicate_json_keys() -> None:
    result = validate_evidence_envelope(
        '{"schema":"verity-proof-evidence","schema":"verity-proof-evidence"}'
    )

    assert result.status == "REJECTED"
    assert "duplicate" in (result.reason or "")


def test_evidence_reader_rejects_missing_or_unknown_envelope_fields() -> None:
    artifact = _artifact()
    artifact["solver_status"] = "unsat"

    result = validate_evidence_envelope(json.dumps(artifact))

    assert result.status == "REJECTED"
    assert "exactly" in (result.reason or "")


def test_evidence_reader_rejects_invalid_digest() -> None:
    artifact = _artifact()
    artifact["source"] = {"sha256": "not-a-digest"}

    result = validate_evidence_envelope(json.dumps(artifact))

    assert result.status == "REJECTED"
    assert "SHA-256" in (result.reason or "")


def test_evidence_reader_returns_unknown_on_size_limit() -> None:
    result = validate_evidence_envelope(" " * 100, max_bytes=10)

    assert result.status == "UNKNOWN"
    assert "byte limit" in (result.reason or "")


def test_evidence_reader_rejects_non_standard_json_constants() -> None:
    result = validate_evidence_envelope('{"schema":"verity-proof-evidence","value":NaN}')

    assert result.status == "REJECTED"
    assert "non-standard" in (result.reason or "")
