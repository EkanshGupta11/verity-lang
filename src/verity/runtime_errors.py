"""Runtime exception formatting with generated-Python to .vpy source mapping."""

from __future__ import annotations

import json
import traceback
from collections.abc import Iterable
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path


@dataclass(frozen=True, slots=True)
class RuntimeSourceLocation:
    """One generated Python line mapped to a Verity source range."""

    generated_line: int
    source_line: int
    source_column: int
    source_end_line: int
    source_end_column: int


def load_source_map(path: str | Path) -> tuple[RuntimeSourceLocation, ...]:
    """Load and validate the JSON map emitted by the compiler."""
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError("could not read Verity source map") from exc
    if not isinstance(payload, list):
        raise TypeError("Verity source map must be a JSON array")
    entries: list[RuntimeSourceLocation] = []
    previous_line = 0
    for item in payload:
        if not isinstance(item, dict) or not isinstance(item.get("source"), dict):
            raise TypeError("malformed Verity source map entry")
        source = item["source"]
        try:
            entry = RuntimeSourceLocation(
                generated_line=int(item["generated_line"]),
                source_line=int(source["start_line"]),
                source_column=int(source["start_column"]),
                source_end_line=int(source["end_line"]),
                source_end_column=int(source["end_column"]),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("malformed Verity source map coordinates") from exc
        if (
            entry.generated_line <= previous_line
            or min(entry.generated_line, entry.source_line, entry.source_column,
                   entry.source_end_line, entry.source_end_column) < 1
            or (entry.source_end_line, entry.source_end_column)
            < (entry.source_line, entry.source_column)
        ):
            raise ValueError("invalid or unsorted Verity source map coordinates")
        previous_line = entry.generated_line
        entries.append(entry)
    return tuple(entries)


def _mapped_location(
    generated_line: int, entries: tuple[RuntimeSourceLocation, ...]
) -> RuntimeSourceLocation | None:
    """Use the nearest preceding mapped statement for compiler-generated lines."""
    candidate = None
    for entry in entries:
        if entry.generated_line > generated_line:
            break
        candidate = entry
    return candidate


def format_mapped_traceback(
    exception: BaseException,
    *,
    source_file: str,
    source_map: Iterable[RuntimeSourceLocation],
    generated_filename: str = "<verity-generated>",
) -> str:
    """Format an exception with generated frames mapped back to .vpy ranges.

    This is diagnostic mapping, not a proof that generated Python preserves
    Verity semantics. Frames outside the generated module remain unchanged.
    """
    entries = tuple(source_map)
    if any(left.generated_line >= right.generated_line
           for left, right in pairwise(entries)):
        raise ValueError("source map entries must be strictly ordered")
    frames = traceback.extract_tb(exception.__traceback__)
    rendered = ["Verity runtime error:", f"{type(exception).__name__}: {exception}"]
    for frame in frames:
        if frame.filename == generated_filename:
            location = _mapped_location(frame.lineno, entries)
            if location is not None:
                rendered.append(
                    f"  at {source_file}:{location.source_line}:"
                    f"{location.source_column} (generated line {frame.lineno})"
                )
                continue
        rendered.append(f"  at {frame.filename}:{frame.lineno} in {frame.name}")
    return "\n".join(rendered)
