"""Strict, fail-closed reader for the M3 proof-evidence envelope.

This module validates only the outer JSON envelope. It deliberately returns
UNKNOWN for every well-formed artifact until an independent proof calculus and
checker are implemented; it never upgrades solver claims to CHECKED.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import re
from typing import Any


_REQUIRED_KEYS = {
    "schema",
    "schema_version",
    "profile",
    "logic",
    "module",
    "source",
    "functions",
    "assumptions",
    "producer",
}
_SHA256 = re.compile(r"^[0-9a-f]{64}$")


@dataclass(frozen=True, slots=True)
class EvidenceEnvelopeResult:
    status: str
    artifact: dict[str, Any] | None = None
    reason: str | None = None


class _DuplicateKeyError(ValueError):
    pass


def _object_without_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise _DuplicateKeyError(f"duplicate JSON object key: {key}")
        result[key] = value
    return result


def _reject_constant(value: str) -> None:
    raise ValueError(f"non-standard JSON numeric constant: {value}")


def _depth(value: Any, current: int = 0) -> int:
    if isinstance(value, dict):
        return max(
            [current, *(_depth(key, current + 1) for key in value),
             *(_depth(item, current + 1) for item in value.values())]
        )
    if isinstance(value, list):
        return max([current, *(_depth(item, current + 1) for item in value)])
    return current


def validate_evidence_envelope(
    raw: str | bytes,
    *,
    max_bytes: int = 1_000_000,
    max_depth: int = 64,
) -> EvidenceEnvelopeResult:
    """Validate the v0.1 envelope; valid evidence remains UNKNOWN."""
    if type(max_bytes) is not int or max_bytes <= 0:
        raise ValueError("max_bytes must be a positive integer")
    if type(max_depth) is not int or max_depth <= 0:
        raise ValueError("max_depth must be a positive integer")
    if isinstance(raw, bytes):
        encoded = raw
        try:
            source = raw.decode("utf-8")
        except UnicodeDecodeError:
            return EvidenceEnvelopeResult("REJECTED", reason="artifact is not valid UTF-8")
    elif isinstance(raw, str):
        source = raw
        try:
            encoded = raw.encode("utf-8")
        except UnicodeEncodeError:
            return EvidenceEnvelopeResult("REJECTED", reason="artifact is not valid UTF-8")
    else:
        return EvidenceEnvelopeResult("REJECTED", reason="artifact must be UTF-8 text or bytes")
    if len(encoded) > max_bytes:
        return EvidenceEnvelopeResult("UNKNOWN", reason="artifact exceeds configured byte limit")

    try:
        value = json.loads(
            source,
            object_pairs_hook=_object_without_duplicates,
            parse_constant=_reject_constant,
        )
    except (json.JSONDecodeError, _DuplicateKeyError, RecursionError, ValueError) as exc:
        return EvidenceEnvelopeResult("REJECTED", reason=f"invalid evidence JSON: {exc}")
    if not isinstance(value, dict) or set(value) != _REQUIRED_KEYS:
        return EvidenceEnvelopeResult(
            "REJECTED",
            reason="artifact must contain exactly the required v0.1 envelope fields",
        )
    try:
        actual_depth = _depth(value)
    except RecursionError:
        return EvidenceEnvelopeResult("UNKNOWN", reason="artifact exceeds configured nesting limit")
    if actual_depth > max_depth:
        return EvidenceEnvelopeResult("UNKNOWN", reason="artifact exceeds configured nesting limit")
    if value["schema"] != "verity-proof-evidence":
        return EvidenceEnvelopeResult("REJECTED", reason="unknown evidence schema")
    if not isinstance(value["schema_version"], str) or not value["schema_version"]:
        return EvidenceEnvelopeResult("REJECTED", reason="schema_version must be a non-empty string")
    if not isinstance(value["profile"], str) or not value["profile"]:
        return EvidenceEnvelopeResult("REJECTED", reason="profile must be a non-empty string")
    if not isinstance(value["logic"], str) or not value["logic"]:
        return EvidenceEnvelopeResult("REJECTED", reason="logic must be a non-empty string")
    if not isinstance(value["module"], dict) or not isinstance(value["source"], dict):
        return EvidenceEnvelopeResult("REJECTED", reason="module and source must be objects")
    if not isinstance(value["functions"], list) or not isinstance(value["assumptions"], list):
        return EvidenceEnvelopeResult("REJECTED", reason="functions and assumptions must be arrays")
    if not isinstance(value["producer"], dict):
        return EvidenceEnvelopeResult("REJECTED", reason="producer must be an object")

    module_hash = value["module"].get("ir_sha256")
    source_hash = value["source"].get("sha256")
    if not isinstance(module_hash, str) or not _SHA256.fullmatch(module_hash):
        return EvidenceEnvelopeResult("REJECTED", reason="module.ir_sha256 must be lowercase SHA-256")
    if not isinstance(source_hash, str) or not _SHA256.fullmatch(source_hash):
        return EvidenceEnvelopeResult("REJECTED", reason="source.sha256 must be lowercase SHA-256")

    return EvidenceEnvelopeResult(
        "UNKNOWN",
        artifact=value,
        reason="envelope is structurally valid; independent proof checking is not implemented",
    )
