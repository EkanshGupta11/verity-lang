from __future__ import annotations

import json

import pytest

from verity.runtime_errors import (
    RuntimeSourceLocation,
    format_mapped_traceback,
    load_source_map,
)


def test_load_source_map_validates_and_reads_compiler_output(tmp_path):
    path = tmp_path / "sample.py.map.json"
    path.write_text(
        json.dumps([
            {
                "generated_line": 4,
                "source": {
                    "start_line": 8,
                    "start_column": 3,
                    "end_line": 8,
                    "end_column": 12,
                    "start_offset": 70,
                    "end_offset": 79,
                },
            }
        ]),
        encoding="utf-8",
    )
    assert load_source_map(path) == (RuntimeSourceLocation(4, 8, 3, 8, 12),)


@pytest.mark.parametrize(
    "payload",
    [
        {},
        [{"generated_line": 0, "source": {}}],
        [{
            "generated_line": 2,
            "source": {
                "start_line": 4,
                "start_column": 1,
                "end_line": 3,
                "end_column": 1,
            },
        }],
    ],
)
def test_load_source_map_rejects_malformed_coordinates(tmp_path, payload):
    path = tmp_path / "invalid.map.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises((TypeError, ValueError)):
        load_source_map(path)


def test_runtime_error_maps_generated_frame_to_source_range():
    filename = "<verity-generated>"

    def generated():
        raise ValueError("bad input")

    generated.__code__ = generated.__code__.replace(co_filename=filename)
    try:
        generated()
    except ValueError as exc:
        rendered = format_mapped_traceback(
            exc,
            source_file="example.vpy",
            generated_filename=filename,
            source_map=(
                RuntimeSourceLocation(1, 2, 1, 2, 8),
                RuntimeSourceLocation(generated.__code__.co_firstlineno + 1, 9, 5, 9, 20),
            ),
        )
    else:
        raise AssertionError("generated program should raise")
    assert "example.vpy:9:5" in rendered
    assert f"generated line {generated.__code__.co_firstlineno + 1}" in rendered
    assert "ValueError: bad input" in rendered


def test_runtime_error_keeps_non_generated_frames():
    try:
        raise RuntimeError("host failure")
    except RuntimeError as exc:
        rendered = format_mapped_traceback(
            exc,
            source_file="example.vpy",
            generated_filename="<verity-generated>",
            source_map=(),
        )
    assert "RuntimeError: host failure" in rendered
    assert " at " in rendered


def test_load_source_map_accepts_object_format(tmp_path):
    path = tmp_path / "object-format.map.json"
    path.write_text(
        json.dumps({
            "version": 1,
            "entries": [
                {
                    "generated_line": 10,
                    "source": {
                        "start_line": 3,
                        "start_column": 1,
                        "end_line": 3,
                        "end_column": 15,
                        "path": "example.vpy",
                    },
                }
            ],
        }),
        encoding="utf-8",
    )
    entries = load_source_map(path)
    assert len(entries) == 1
    assert entries[0].generated_line == 10
    assert entries[0].source_path == "example.vpy"


def test_format_exception_with_source_map_convenience(tmp_path):
    from verity.runtime_errors import format_exception_with_source_map

    path = tmp_path / "sample.py.map.json"
    path.write_text(
        json.dumps([
            {
                "generated_line": 5,
                "source": {
                    "start_line": 12,
                    "start_column": 5,
                    "end_line": 12,
                    "end_column": 20,
                },
            }
        ]),
        encoding="utf-8",
    )

    def boom():
        raise ValueError("contract failed")

    try:
        boom()
    except ValueError as exc:
        # The generated frame is not present, so we just verify the helper runs
        # without raising and includes the exception type.
        text = format_exception_with_source_map(
            exc,
            source_file="module.vpy",
            source_map_path=path,
            generated_filename="<verity-generated>",
        )
        assert "ValueError: contract failed" in text
        assert "Verity runtime error:" in text


def test_source_map_summary():
    from verity.runtime_errors import source_map_summary, RuntimeSourceLocation

    entries = (
        RuntimeSourceLocation(2, 1, 1, 1, 5),
        RuntimeSourceLocation(8, 4, 2, 4, 10),
    )
    summary = source_map_summary(entries)
    assert summary["count"] == 2
    assert summary["first_generated_line"] == 2
    assert summary["last_generated_line"] == 8
