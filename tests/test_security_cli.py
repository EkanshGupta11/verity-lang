import json
import sys

from verity.cli import main


def test_security_audit_cli_emits_machine_readable_report(tmp_path, monkeypatch, capsys):
    path = tmp_path / "security.json"
    path.write_text(json.dumps({
        "schema": "verity-security-ir", "schema_version": "1.0", "entry": "entry",
        "blocks": [{"id": "entry", "instructions": [
            {"op": "source", "target": "raw"},
            {"op": "sink", "kind": "html", "inputs": ["raw"]},
        ], "successors": []}],
    }), encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["verity", "security-audit", str(path)])
    assert main() == 1
    report = json.loads(capsys.readouterr().out)
    assert report["status"] == "FAILED"
    assert report["findings"][0]["code"] == "SEC-TAINTED-HTML"
    assert len(report["bindings"]["security_ir_sha256"]) == 64


def test_security_audit_cli_fails_closed_for_invalid_json(tmp_path, monkeypatch, capsys):
    path = tmp_path / "invalid.json"
    path.write_text("{", encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["verity", "security-audit", str(path)])
    assert main() == 2
    report = json.loads(capsys.readouterr().out)
    assert report["status"] == "UNKNOWN"


def test_security_audit_cli_lowers_source_and_policy(tmp_path, monkeypatch, capsys):
    source = tmp_path / "web.vpy"
    source.write_text(
        """module web

fn render(user_input: Untrusted[String]) -> Untrusted[String]:
    html_sink(user_input)
    return user_input
""",
        encoding="utf-8",
    )
    monkeypatch.setattr(
        sys, "argv", ["verity", "security-audit", str(source), "--source", "--format", "json"]
    )
    assert main() == 1
    report = json.loads(capsys.readouterr().out)
    assert report["status"] == "FAILED"
    assert {item["code"] for item in report["findings"]} >= {"SEC-TYPE-BOUNDARY", "SEC-TAINTED-HTML"}
    assert len(report["bindings"]["source_sha256"]) == 64
    assert len(report["bindings"]["security_ir_sha256"]) == 64


def test_security_audit_cli_rejects_policy_with_raw_ir(tmp_path, monkeypatch, capsys):
    ir = tmp_path / "security.json"
    policy = tmp_path / "policy.json"
    ir.write_text(json.dumps({
        "schema": "verity-security-ir", "schema_version": "1.0", "entry": "entry",
        "blocks": [{"id": "entry", "instructions": [], "successors": []}],
    }), encoding="utf-8")
    policy.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(
        sys, "argv", ["verity", "security-audit", str(ir), "--policy", str(policy)]
    )
    assert main() == 2
    report = json.loads(capsys.readouterr().out)
    assert report["status"] == "UNKNOWN"
