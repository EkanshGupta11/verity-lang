from __future__ import annotations

import sys

from verity.cli import main


def test_analyze_command_accepts_valid_source(tmp_path, monkeypatch, capsys) -> None:
    source = tmp_path / "valid.vpy"
    source.write_text(
        """module sample

fn increment(value: Int) -> Int:
    return value + 1
""",
        encoding="utf-8",
    )
    monkeypatch.setattr(sys, "argv", ["verity", "analyze", str(source)])

    assert main() == 0
    assert "ANALYSIS OK" in capsys.readouterr().out


def test_analyze_command_reports_semantic_errors(tmp_path, monkeypatch, capsys) -> None:
    source = tmp_path / "invalid.vpy"
    source.write_text(
        """module sample

fn broken(value: Int) -> Int:
    return missing
""",
        encoding="utf-8",
    )
    monkeypatch.setattr(sys, "argv", ["verity", "analyze", str(source)])

    assert main() == 1
    captured = capsys.readouterr()
    assert "V1001" in captured.err
    assert "ANALYSIS FAILED" in captured.out
