"""Small independent checker for exact linear-arithmetic Farkas certificates.

This module intentionally has no dependency on Verity's compiler, IR, SMT
adapter, or Z3. It checks only infeasibility certificates for systems of
rational linear inequalities of the form sum(a_i*x_i) <= b_i.
"""
from __future__ import annotations

from fractions import Fraction
from typing import Any

_MAX_VARIABLES = 256
_MAX_CONSTRAINTS = 1024
_MAX_INTEGER_BITS = 4096
_MAX_NUMERATOR_DENOMINATOR = 4096


def _integer(value: Any, label: str) -> int:
    if type(value) is not int:
        raise ValueError(f"{label} must be an integer")
    if value.bit_length() > _MAX_INTEGER_BITS:
        raise OverflowError(f"{label} exceeds the integer bit limit")
    return value


def _fraction(value: Any, label: str) -> Fraction:
    if not isinstance(value, list) or len(value) != 2:
        raise ValueError(f"{label} must be [numerator, denominator]")
    numerator = _integer(value[0], f"{label} numerator")
    denominator = _integer(value[1], f"{label} denominator")
    if denominator <= 0:
        raise ValueError(f"{label} denominator must be positive")
    result = Fraction(numerator, denominator)
    if result.numerator.bit_length() > _MAX_NUMERATOR_DENOMINATOR:
        raise OverflowError(f"{label} normalized numerator is too large")
    if result.denominator.bit_length() > _MAX_NUMERATOR_DENOMINATOR:
        raise OverflowError(f"{label} normalized denominator is too large")
    return result


def check_farkas_certificate(certificate: Any) -> bool:
    """Return True iff the supplied exact certificate proves infeasibility.

    Each constraint is coefficients*x <= bound. Non-negative rational
    multipliers combine the constraints into 0 <= a negative number.
    The producer's claimed solver result is not consulted.
    """
    if not isinstance(certificate, dict) or set(certificate) != {
        "kind", "variables", "constraints", "multipliers"
    }:
        raise ValueError("malformed Farkas certificate fields")
    if certificate["kind"] != "farkas-linear-rational-v1":
        raise ValueError("unsupported proof certificate kind")
    variables = certificate["variables"]
    constraints = certificate["constraints"]
    multipliers = certificate["multipliers"]
    if not isinstance(variables, list) or len(variables) > _MAX_VARIABLES:
        raise ValueError("invalid or excessive variable list")
    if any(not isinstance(item, str) or not item for item in variables):
        raise ValueError("variable names must be non-empty strings")
    if len(set(variables)) != len(variables):
        raise ValueError("duplicate variable name")
    if not isinstance(constraints, list) or not constraints:
        raise ValueError("constraints must be a non-empty list")
    if len(constraints) > _MAX_CONSTRAINTS:
        raise OverflowError("too many constraints")
    if not isinstance(multipliers, list) or len(multipliers) != len(constraints):
        raise ValueError("one multiplier is required per constraint")

    combined = {name: Fraction(0) for name in variables}
    combined_bound = Fraction(0)
    for index, (constraint, raw_multiplier) in enumerate(zip(constraints, multipliers)):
        if not isinstance(constraint, dict) or set(constraint) != {"coefficients", "bound"}:
            raise ValueError(f"malformed constraint {index}")
        coefficients = constraint["coefficients"]
        if not isinstance(coefficients, dict) or not set(coefficients).issubset(variables):
            raise ValueError(f"invalid coefficient map in constraint {index}")
        multiplier = _fraction(raw_multiplier, f"multiplier {index}")
        if multiplier < 0:
            raise ValueError("Farkas multipliers must be non-negative")
        bound = _fraction(constraint["bound"], f"constraint {index} bound")
        for name, raw_coefficient in coefficients.items():
            combined[name] += multiplier * _fraction(
                raw_coefficient, f"constraint {index} coefficient {name}"
            )
        combined_bound += multiplier * bound

    if any(coefficient != 0 for coefficient in combined.values()):
        raise ValueError("certificate does not eliminate every variable")
    if combined_bound >= 0:
        raise ValueError("certificate does not derive a contradiction")
    return True


def canonical_farkas_certificate(certificate: Any) -> str:
    """Return deterministic JSON for a structurally valid Farkas certificate."""
    import json

    check_farkas_certificate(certificate)
    return json.dumps(
        certificate, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )


def seal_farkas_certificate(certificate: Any) -> dict[str, Any]:
    """Create a hash-bound standalone certificate record.

    The digest provides integrity/reproducibility only. It does not bind the
    supplied inequalities to a Verity verification condition.
    """
    import hashlib

    canonical = canonical_farkas_certificate(certificate)
    return {
        "certificate": certificate,
        "certificate_sha256": hashlib.sha256(canonical.encode("utf-8")).hexdigest(),
    }


def check_sealed_farkas_certificate(record: Any) -> bool:
    """Check record shape, canonical digest, and the underlying Farkas proof."""
    import hashlib

    if not isinstance(record, dict) or set(record) != {
        "certificate", "certificate_sha256"
    }:
        raise ValueError("malformed sealed Farkas certificate fields")
    digest = record["certificate_sha256"]
    if not isinstance(digest, str) or len(digest) != 64:
        raise ValueError("certificate_sha256 must be a lowercase SHA-256 digest")
    if any(character not in "0123456789abcdef" for character in digest):
        raise ValueError("certificate_sha256 must be a lowercase SHA-256 digest")
    import json

    try:
        canonical = json.dumps(
            record["certificate"],
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )
    except (TypeError, ValueError) as exc:
        raise ValueError("malformed sealed Farkas certificate") from exc
    actual = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    if digest != actual:
        raise ValueError("Farkas certificate digest mismatch")
    return check_farkas_certificate(record["certificate"])

def _json_object_without_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON object key: {key}")
        result[key] = value
    return result


def _json_depth(value: Any, current: int = 0) -> int:
    if isinstance(value, dict):
        return max(
            [current, *(_json_depth(key, current + 1) for key in value),
             *(_json_depth(item, current + 1) for item in value.values())]
        )
    if isinstance(value, list):
        return max([current, *(_json_depth(item, current + 1) for item in value)])
    return current


def check_farkas_certificate_json(
    raw: str | bytes, *, max_bytes: int = 262_144, max_depth: int = 32
) -> bool:
    """Strictly parse and check a standalone Farkas certificate from JSON."""
    import json

    if type(max_bytes) is not int or max_bytes <= 0:
        raise ValueError("max_bytes must be a positive integer")
    if type(max_depth) is not int or max_depth <= 0:
        raise ValueError("max_depth must be a positive integer")
    if isinstance(raw, bytes):
        if len(raw) > max_bytes:
            raise OverflowError("certificate JSON exceeds byte limit")
        try:
            source = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ValueError("certificate JSON must be UTF-8") from exc
    elif isinstance(raw, str):
        try:
            encoded = raw.encode("utf-8")
        except UnicodeEncodeError as exc:
            raise ValueError("certificate JSON must be UTF-8") from exc
        if len(encoded) > max_bytes:
            raise OverflowError("certificate JSON exceeds byte limit")
        source = raw
    else:
        raise ValueError("certificate JSON must be text or bytes")
    try:
        certificate = json.loads(
            source,
            object_pairs_hook=_json_object_without_duplicates,
            parse_constant=lambda value: (_ for _ in ()).throw(
                ValueError(f"non-standard JSON constant: {value}")
            ),
        )
        if _json_depth(certificate) > max_depth:
            raise OverflowError("certificate JSON exceeds nesting limit")
    except RecursionError as exc:
        raise OverflowError("certificate JSON exceeds nesting limit") from exc
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid certificate JSON: {exc}") from exc
    return check_farkas_certificate(certificate)

