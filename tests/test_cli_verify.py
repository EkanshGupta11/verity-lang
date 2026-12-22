from __future__ import annotations

import json
import sys

from verity.cli import main
from verity.verification.evidence import validate_evidence_envelope


def _run_cli(tmp_path, monkeypatch, source: str, *arguments: str) -> int:
    source_path = tmp_path / "program.vpy"
    source_path.write_text(source, encoding="utf-8")
    monkeypatch.setattr(
        sys,
        "argv",
        ["verity", "verify", str(source_path), *arguments],
    )
    return main()


def test_verify_cli_reports_verified_function(tmp_path, monkeypatch, capsys) -> None:
    status = _run_cli(
        tmp_path,
        monkeypatch,
        """module cli_verified

fn identity(value: Int) -> Int:
    requires value >= 0
    ensures result == value
    return value
""",
    )
    output = capsys.readouterr().out
    assert status == 0
    assert "VERIFIED: identity" in output
    assert "VERIFICATION VERIFIED" in output


def test_verify_cli_reports_failed_contract_and_counterexample(
    tmp_path, monkeypatch, capsys
) -> None:
    status = _run_cli(
        tmp_path,
        monkeypatch,
        """module cli_failed

fn wrong(value: Int) -> Int:
    ensures result > value
    return value
""",
    )
    output = capsys.readouterr().out
    assert status == 1
    assert "FAILED: wrong" in output
    assert "counterexample:" in output


def test_verify_cli_reports_unsupported_theory_as_unknown(
    tmp_path, monkeypatch, capsys
) -> None:
    status = _run_cli(
        tmp_path,
        monkeypatch,
        """module cli_unknown

fn identity(value: String) -> String:
    ensures result == value
    return value
""",
    )
    output = capsys.readouterr().out
    assert status == 2
    assert "UNKNOWN: identity" in output
    assert "String theory" in output


def test_verify_cli_supports_json_reports(tmp_path, monkeypatch, capsys) -> None:
    status = _run_cli(
        tmp_path,
        monkeypatch,
        """module cli_json

fn identity(value: Int) -> Int:
    ensures result == value
    return value
""",
        "--diagnostics-format",
        "json",
    )
    payload = json.loads(capsys.readouterr().out)
    assert status == 0
    assert payload["status"] == "VERIFIED"
    assert payload["ir_version"] == "0.3"
    assert payload["functions"][0]["function"] == "identity"
    assert payload["functions"][0]["obligations"]


def test_verify_cli_rejects_non_positive_timeout_as_unknown(
    tmp_path, monkeypatch, capsys
) -> None:
    status = _run_cli(
        tmp_path,
        monkeypatch,
        """module cli_timeout

fn identity(value: Int) -> Int:
    return value
""",
        "--timeout-ms",
        "0",
    )
    assert status == 2
    assert "positive integer" in capsys.readouterr().out



def test_verify_cli_keeps_legacy_ir_v02_as_an_explicit_option(
    tmp_path, monkeypatch, capsys
) -> None:
    status = _run_cli(
        tmp_path,
        monkeypatch,
        """module cli_legacy

fn identity(value: Int) -> Int:
    ensures result == value
    return value
""",
        "--ir-version",
        "0.2",
        "--diagnostics-format",
        "json",
    )
    payload = json.loads(capsys.readouterr().out)
    assert status == 0
    assert payload["status"] == "VERIFIED"
    assert payload["ir_version"] == "0.2"



def test_verify_cli_exports_independently_checked_equality_evidence(
    tmp_path, monkeypatch, capsys
) -> None:
    evidence_path = tmp_path / "program.evidence.json"
    status = _run_cli(
        tmp_path,
        monkeypatch,
        """module cli_evidence

fn identity(value: Int) -> Int:
    ensures result == value
    return value
""",
        "--evidence",
        str(evidence_path),
    )
    output = capsys.readouterr().out
    artifact = json.loads(evidence_path.read_text(encoding="utf-8"))
    validation = validate_evidence_envelope(evidence_path.read_bytes())

    assert status == 0
    assert "EVIDENCE EXPORTED" in output
    assert artifact["schema"] == "verity-proof-evidence"
    assert artifact["functions"][0]["proof_object"] is None
    assert validation.status == "CHECKED"
    assert "independent IR-bound checking" in validation.reason


def test_verify_cli_refuses_to_overwrite_source_with_evidence(
    tmp_path, monkeypatch, capsys
) -> None:
    source = """module cli_evidence_overwrite

fn identity(value: Int) -> Int:
    return value
"""
    source_path = tmp_path / "program.vpy"
    source_path.write_text(source, encoding="utf-8")
    monkeypatch.setattr(
        sys,
        "argv",
        ["verity", "verify", str(source_path), "--evidence", str(source_path)],
    )

    assert main() == 2
    assert source_path.read_text(encoding="utf-8") == source
    assert "must not overwrite" in capsys.readouterr().err



def test_verify_cli_exports_independently_checkable_trivial_proofs(
    tmp_path, monkeypatch, capsys
) -> None:
    evidence_path = tmp_path / "trivial.evidence.json"
    status = _run_cli(
        tmp_path,
        monkeypatch,
        """module cli_trivial_evidence

fn constant() -> Int:
    return 1
""",
        "--evidence",
        str(evidence_path),
    )
    capsys.readouterr()

    artifact = json.loads(evidence_path.read_text(encoding="utf-8"))
    validation = validate_evidence_envelope(evidence_path.read_bytes())

    assert status == 0
    assert artifact["functions"][0]["obligations"]
    assert all(
        item["proof_object"] is not None
        for item in artifact["functions"][0]["obligations"]
    )
    assert validation.status == "CHECKED"


def test_evidence_checker_rejects_tampered_boolean_proof_object(
    tmp_path, monkeypatch, capsys
) -> None:
    evidence_path = tmp_path / "trivial-tampered.evidence.json"
    _run_cli(
        tmp_path,
        monkeypatch,
        """module cli_tampered_evidence

fn constant() -> Int:
    return 1
""",
        "--evidence",
        str(evidence_path),
    )
    capsys.readouterr()

    artifact = json.loads(evidence_path.read_text(encoding="utf-8"))
    artifact["functions"][0]["obligations"][0]["proof_object"]["formula_sha256"] = "0" * 64
    validation = validate_evidence_envelope(json.dumps(artifact))

    assert validation.status == "REJECTED"
    assert "does not match its formula" in (validation.reason or "")



def test_evidence_checker_rejects_function_payload_not_bound_to_module_ir(
    tmp_path, monkeypatch, capsys
) -> None:
    evidence_path = tmp_path / "tampered-body.evidence.json"
    _run_cli(
        tmp_path,
        monkeypatch,
        """module cli_tampered_body

fn constant() -> Int:
    return 1
""",
        "--evidence",
        str(evidence_path),
    )
    capsys.readouterr()

    artifact = json.loads(evidence_path.read_text(encoding="utf-8"))
    artifact["functions"][0]["body"][0]["value"]["value"] = 99
    validation = validate_evidence_envelope(json.dumps(artifact))

    assert validation.status == "REJECTED"
    assert "does not match bound IR" in (validation.reason or "")


def test_verify_cli_with_python_import_reports_unknown_and_never_verified(
    tmp_path, monkeypatch, capsys
) -> None:
    import types

    python_module = types.ModuleType("cli_external_fixture")
    python_module.identity = lambda value: value
    monkeypatch.setitem(sys.modules, "cli_external_fixture", python_module)
    source = """module cli_external
import cli_external_fixture as ext

fn identity(value: Int) -> Int:
    return ext.identity(value)
"""
    manifest_path = tmp_path / "external.verity.json"
    manifest_path.write_text(json.dumps({
        "schema": "verity-python-interop",
        "schema_version": "1.0",
        "module": "cli_external_fixture",
        "trust": "trusted_interface",
        "dependencies": [],
        "functions": [{
            "name": "identity",
            "parameters": [{"name": "value", "type": "Int"}],
            "returns": "Int",
            "effect": "pure",
            "requires": ["value >= 0"],
            "ensures": ["result == value"],
        }],
    }), encoding="utf-8")
    status = _run_cli(
        tmp_path, monkeypatch, source,
        "--interop-manifest", f"ext={manifest_path}",
        "--diagnostics-format", "json",
    )
    payload = json.loads(capsys.readouterr().out)
    assert status == 2
    assert payload["status"] == "UNKNOWN"
    assert "external Python implementations are outside the verified proof profile" in (
        payload["functions"][0]["unsupported"][0]
    )
    assumption = payload["external_assumptions"][0]
    assert assumption["requires"] == ["value >= 0"]
    assert assumption["ensures"] == ["result == value"]
    assert assumption["caller_preconditions"] == "NOT_DISCHARGED"
    assert assumption["callee_guarantees"] == "ASSUMED_NOT_PROVED"
    assert assumption["assumption_provenance"] == (
        "external_interface_assumption_not_proof"
    )
