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


def test_security_audit_cli_fails_closed_for_invalid_json(tmp_path, monkeypatch, capsys):
    path = tmp_path / "invalid.json"
    path.write_text("{", encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["verity", "security-audit", str(path)])
    assert main() == 2
    report = json.loads(capsys.readouterr().out)
    assert report["status"] == "UNKNOWN"
