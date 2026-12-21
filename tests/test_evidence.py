from __future__ import annotations

import hashlib
import json

from verity.verification.evidence import validate_evidence_envelope


def _artifact() -> dict[str, object]:
    ir = {
        "schema_version": "0.3",
        "declarations": {"functions": []},
        "bodies": [],
    }
    canonical_ir = json.dumps(
        ir, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    return {
        "schema": "verity-proof-evidence",
        "schema_version": "1.0",
        "profile": "verity-v0.3-int-bool-adt-pure-calls-v0.2",
        "logic": "SMT-LIB Int, Bool, and finite algebraic datatypes",
        "module": {
            "name": "test",
            "ir_version": "0.3",
            "ir_sha256": hashlib.sha256(canonical_ir.encode("utf-8")).hexdigest(),
            "ir": ir,
        },
        "source": {
            "sha256": hashlib.sha256(b"source").hexdigest(),
            "encoding": "utf-8",
        },
        "functions": [],
        "assumptions": [],
        "producer": {"name": "verity", "version": "0.1.0a0", "solver": "Z3"},
    }


def test_valid_evidence_envelope_remains_unknown_until_independent_checker_exists() -> None:
    result = validate_evidence_envelope(json.dumps(_artifact()))

    assert result.status == "UNKNOWN"
    assert result.artifact is not None
    assert "no supported independent proof object" in (result.reason or "")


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



def test_evidence_reader_rejects_tampered_ir_even_when_json_is_well_formed() -> None:
    artifact = _artifact()
    artifact["module"]["ir"]["name"] = "tampered"  # type: ignore[index]

    result = validate_evidence_envelope(json.dumps(artifact))

    assert result.status == "REJECTED"
    assert "IR hash mismatch" in (result.reason or "")


def test_evidence_reader_checks_source_hash_when_source_is_supplied() -> None:
    artifact = _artifact()
    result = validate_evidence_envelope(
        json.dumps(artifact), source_text="different source"
    )

    assert result.status == "REJECTED"
    assert "source hash" in (result.reason or "")



def test_evidence_reader_rejects_omitted_ir_function() -> None:
    artifact = _artifact()
    ir = artifact["module"]["ir"]
    ir["declarations"]["functions"] = [{"id": 7, "name": "f"}]
    ir["bodies"] = [{"function_id": 7}]
    canonical_ir = json.dumps(
        ir, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    artifact["module"]["ir_sha256"] = hashlib.sha256(
        canonical_ir.encode("utf-8")
    ).hexdigest()

    result = validate_evidence_envelope(json.dumps(artifact))

    assert result.status == "REJECTED"
    assert "cover every IR function" in (result.reason or "")


def test_evidence_reader_rejects_duplicate_ir_function_identity() -> None:
    artifact = _artifact()
    ir = artifact["module"]["ir"]
    ir["declarations"]["functions"] = [
        {"id": 7, "name": "f"},
        {"id": 7, "name": "g"},
    ]
    ir["bodies"] = [{"function_id": 7}]
    canonical_ir = json.dumps(
        ir, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    artifact["module"]["ir_sha256"] = hashlib.sha256(
        canonical_ir.encode("utf-8")
    ).hexdigest()

    result = validate_evidence_envelope(json.dumps(artifact))

    assert result.status == "REJECTED"
    assert "duplicate function identity" in (result.reason or "")
