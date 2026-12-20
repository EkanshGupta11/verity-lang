from __future__ import annotations

import json
import sys

from verity.cli import main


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
