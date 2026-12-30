"""Runtime exception formatting with generated-Python to .vpy source mapping.

This module provides diagnostic mapping only. It does not prove that generated
Python preserves Verity semantics. Frames outside the generated module remain
unchanged. Mapping quality depends on the completeness of the compiler source
map.
"""

from __future__ import annotations

import json
import traceback
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path
from typing import Any


@dataclass(frozen=True, slots=True)
class RuntimeSourceLocation:
    """One generated Python line mapped to a Verity source range."""

    generated_line: int
    source_line: int
    source_column: int
    source_end_line: int
    source_end_column: int
    source_path: str | None = None  # optional multi-file support


def load_source_map(path: str | Path) -> tuple[RuntimeSourceLocation, ...]:
    """Load and validate the JSON map emitted by the compiler.

    Accepts both the historical list-of-entries format and a future object
    format with an optional "entries" key and "version" field. Unknown fields
    are ignored for forward compatibility.
    """
    try:
        raw = Path(path).read_text(encoding="utf-8")
        payload: Any = json.loads(raw)
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError("could not read Verity source map") from exc

    if isinstance(payload, dict):
        entries_raw = payload.get("entries", payload.get("map"))
        if entries_raw is None:
            raise TypeError("Verity source map object must contain an 'entries' array")
    elif isinstance(payload, list):
        entries_raw = payload
    else:
        raise TypeError("Verity source map must be a JSON array or object with entries")

    if not isinstance(entries_raw, list):
        raise TypeError("Verity source map entries must be a list")

    entries: list[RuntimeSourceLocation] = []
    previous_line = 0
    for item in entries_raw:
        if not isinstance(item, dict):
            raise TypeError("malformed Verity source map entry")
        source = item.get("source")
        if not isinstance(source, dict):
            raise TypeError("malformed Verity source map entry (missing source object)")
        try:
            entry = RuntimeSourceLocation(
                generated_line=int(item["generated_line"]),
                source_line=int(source["start_line"]),
                source_column=int(source["start_column"]),
                source_end_line=int(source.get("end_line", source["start_line"])),
                source_end_column=int(source.get("end_column", source["start_column"])),
                source_path=source.get("path") or item.get("source_path"),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("malformed Verity source map coordinates") from exc
        if (
            entry.generated_line <= previous_line
            or min(
                entry.generated_line,
                entry.source_line,
                entry.source_column,
                entry.source_end_line,
                entry.source_end_column,
            )
            < 1
            or (entry.source_end_line, entry.source_end_column)
            < (entry.source_line, entry.source_column)
        ):
            raise ValueError("invalid or unsorted Verity source map coordinates")
        previous_line = entry.generated_line
        entries.append(entry)
    return tuple(entries)


def _mapped_location(
    generated_line: int, entries: Sequence[RuntimeSourceLocation]
) -> RuntimeSourceLocation | None:
    """Use the nearest preceding mapped statement for compiler-generated lines."""
    candidate: RuntimeSourceLocation | None = None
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
    include_generated_lines: bool = True,
) -> str:
    """Format an exception with generated frames mapped back to .vpy ranges.

    This is diagnostic mapping, not a proof that generated Python preserves
    Verity semantics. Frames outside the generated module remain unchanged.
    """
    entries = tuple(source_map)
    if any(
        left.generated_line >= right.generated_line
        for left, right in pairwise(entries)
    ):
        raise ValueError("source map entries must be strictly ordered")

    frames = traceback.extract_tb(exception.__traceback__)
    rendered = [
        "Verity runtime error:",
        f"{type(exception).__name__}: {exception}",
    ]
    for frame in frames:
        if frame.filename == generated_filename or (
            generated_filename != "<verity-generated>"
            and frame.filename.endswith(generated_filename)
        ):
            location = _mapped_location(frame.lineno, entries)
            if location is not None:
                path = location.source_path or source_file
                line = (
                    f"  at {path}:{location.source_line}:{location.source_column}"
                )
                if include_generated_lines:
                    line += f" (generated line {frame.lineno})"
                if location.source_end_line != location.source_line or (
                    location.source_end_column != location.source_column
                ):
                    line += (
                        f" .. {location.source_end_line}:{location.source_end_column}"
                    )
                rendered.append(line)
                continue
        rendered.append(f"  at {frame.filename}:{frame.lineno} in {frame.name}")
    return "\n".join(rendered)


def format_exception_with_source_map(
    exception: BaseException,
    *,
    source_file: str | Path,
    source_map_path: str | Path | None = None,
    source_map: Iterable[RuntimeSourceLocation] | None = None,
    generated_filename: str = "<verity-generated>",
) -> str:
    """Convenience wrapper that loads a source map if needed and formats the traceback.

    Prefer this from CLI and tooling entry points.
    """
    if source_map is None:
        if source_map_path is None:
            raise ValueError("either source_map or source_map_path must be provided")
        source_map = load_source_map(source_map_path)
    return format_mapped_traceback(
        exception,
        source_file=str(source_file),
        source_map=source_map,
        generated_filename=generated_filename,
    )


def source_map_summary(entries: Sequence[RuntimeSourceLocation]) -> Mapping[str, Any]:
    """Return a small diagnostic summary of a loaded source map (for tooling)."""
    if not entries:
        return {"count": 0, "span": None}
    first = entries[0]
    last = entries[-1]
    return {
        "count": len(entries),
        "first_generated_line": first.generated_line,
        "last_generated_line": last.generated_line,
        "source_span": {
            "start": f"{first.source_line}:{first.source_column}",
            "end": f"{last.source_end_line}:{last.source_end_column}",
        },
    }
