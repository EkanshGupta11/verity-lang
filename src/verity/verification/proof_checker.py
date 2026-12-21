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
        raise TypeError("certificate JSON must be text or bytes")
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

def _validate_linear_obligation(obligation: Any) -> None:
    if not isinstance(obligation, dict) or set(obligation) != {
        "schema", "schema_version", "condition_sha256", "variables", "constraints"
    }:
        raise ValueError("malformed linear obligation fields")
    if obligation["schema"] != "verity-linear-obligation":
        raise ValueError("unsupported linear obligation schema")
    if type(obligation["schema_version"]) is not int or obligation["schema_version"] != 1:
        raise ValueError("unsupported linear obligation schema version")
    digest = obligation["condition_sha256"]
    if (
        not isinstance(digest, str)
        or len(digest) != 64
        or any(character not in "0123456789abcdef" for character in digest)
    ):
        raise ValueError("condition_sha256 must be a lowercase SHA-256 digest")
    variables = obligation["variables"]
    constraints = obligation["constraints"]
    if not isinstance(variables, list) or len(variables) > _MAX_VARIABLES:
        raise ValueError("invalid or excessive obligation variable list")
    if any(not isinstance(name, str) or not name for name in variables):
        raise ValueError("obligation variable names must be non-empty strings")
    if len(set(variables)) != len(variables):
        raise ValueError("duplicate obligation variable name")
    if not isinstance(constraints, list) or not constraints:
        raise ValueError("obligation constraints must be a non-empty list")
    if len(constraints) > _MAX_CONSTRAINTS:
        raise OverflowError("too many obligation constraints")
    for index, constraint in enumerate(constraints):
        if not isinstance(constraint, dict) or set(constraint) != {"coefficients", "bound"}:
            raise ValueError(f"malformed obligation constraint {index}")
        coefficients = constraint["coefficients"]
        if not isinstance(coefficients, dict) or not set(coefficients).issubset(variables):
            raise ValueError(f"invalid obligation coefficient map {index}")
        _fraction(constraint["bound"], f"obligation constraint {index} bound")
        for name, value in coefficients.items():
            _fraction(value, f"obligation constraint {index} coefficient {name}")


def canonical_linear_obligation(obligation: Any) -> str:
    """Canonicalize the versioned linear arithmetic obligation payload."""
    import json

    _validate_linear_obligation(obligation)
    return json.dumps(
        obligation, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )


def seal_farkas_obligation(
    obligation: Any, certificate: Any
) -> dict[str, Any]:
    """Bind a Farkas proof to one canonical linear obligation.

    The condition digest is supplied by the verification-condition producer.
    The independent checker validates its shape and exact binding, but does not
    trust it as proof that the producer translated source/IR correctly.
    """
    import hashlib

    _validate_linear_obligation(obligation)
    if not isinstance(certificate, dict) or set(certificate) != {
        "kind", "variables", "constraints", "multipliers"
    }:
        raise ValueError("malformed Farkas certificate fields")
    if certificate["variables"] != obligation["variables"]:
        raise ValueError("certificate variables do not match obligation")
    if certificate["constraints"] != obligation["constraints"]:
        raise ValueError("certificate constraints do not match obligation")
    check_farkas_certificate(certificate)
    obligation_json = canonical_linear_obligation(obligation)
    certificate_json = canonical_farkas_certificate(certificate)
    return {
        "schema": "verity-bound-farkas-proof",
        "schema_version": 1,
        "obligation": obligation,
        "obligation_sha256": hashlib.sha256(
            obligation_json.encode("utf-8")
        ).hexdigest(),
        "certificate": certificate,
        "certificate_sha256": hashlib.sha256(
            certificate_json.encode("utf-8")
        ).hexdigest(),
    }


def check_bound_farkas_obligation(
    record: Any, *, expected_condition_sha256: str
) -> bool:
    """Independently check an arithmetic proof bound to an expected VC digest."""
    import hashlib
    import json

    if not isinstance(record, dict) or set(record) != {
        "schema", "schema_version", "obligation", "obligation_sha256",
        "certificate", "certificate_sha256",
    }:
        raise ValueError("malformed bound Farkas proof fields")
    if record["schema"] != "verity-bound-farkas-proof" or type(
        record["schema_version"]
    ) is not int or record["schema_version"] != 1:
        raise ValueError("unsupported bound Farkas proof schema")
    if (
        not isinstance(expected_condition_sha256, str)
        or len(expected_condition_sha256) != 64
        or any(ch not in "0123456789abcdef" for ch in expected_condition_sha256)
    ):
        raise ValueError("expected condition digest must be lowercase SHA-256")
    obligation = record["obligation"]
    _validate_linear_obligation(obligation)
    if obligation["condition_sha256"] != expected_condition_sha256:
        raise ValueError("linear obligation is bound to a different condition")
    obligation_json = canonical_linear_obligation(obligation)
    obligation_digest = hashlib.sha256(obligation_json.encode("utf-8")).hexdigest()
    if record["obligation_sha256"] != obligation_digest:
        raise ValueError("linear obligation digest mismatch")

    certificate = record["certificate"]
    if not isinstance(certificate, dict):
        raise TypeError("bound Farkas certificate must be an object")
    certificate_json = json.dumps(
        certificate, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
        allow_nan=False,
    )
    certificate_digest = hashlib.sha256(certificate_json.encode("utf-8")).hexdigest()
    if record["certificate_sha256"] != certificate_digest:
        raise ValueError("bound Farkas certificate digest mismatch")
    if certificate.get("variables") != obligation["variables"]:
        raise ValueError("certificate variables do not match obligation")
    if certificate.get("constraints") != obligation["constraints"]:
        raise ValueError("certificate constraints do not match obligation")
    return check_farkas_certificate(certificate)

def generate_farkas_certificate(
    variables: list[str], constraints: list[dict[str, Any]], *, max_rows: int = 4096
) -> dict[str, Any] | None:
    """Generate an exact Farkas certificate using bounded Fourier-Motzkin elimination.

    Returns None when this rational-linear procedure cannot derive a
    contradiction. It is a certificate generator, not a decision procedure
    for integer arithmetic.
    """
    if type(max_rows) is not int or max_rows <= 0:
        raise ValueError("max_rows must be a positive integer")
    if not isinstance(variables, list) or len(variables) > _MAX_VARIABLES:
        raise ValueError("invalid or excessive variable list")
    if any(not isinstance(name, str) or not name for name in variables):
        raise ValueError("variable names must be non-empty strings")
    if len(set(variables)) != len(variables):
        raise ValueError("duplicate variable name")
    if not isinstance(constraints, list) or not constraints:
        raise ValueError("constraints must be a non-empty list")
    if len(constraints) > _MAX_CONSTRAINTS:
        raise OverflowError("too many constraints")

    rows: list[tuple[dict[str, Fraction], Fraction, list[Fraction]]] = []
    count = len(constraints)
    for index, item in enumerate(constraints):
        if not isinstance(item, dict) or set(item) != {"coefficients", "bound"}:
            raise ValueError(f"malformed constraint {index}")
        coefficients = item["coefficients"]
        if not isinstance(coefficients, dict) or not set(coefficients).issubset(variables):
            raise ValueError(f"invalid coefficient map in constraint {index}")
        parsed = {
            name: _fraction(value, f"constraint {index} coefficient {name}")
            for name, value in coefficients.items()
        }
        bound = _fraction(item["bound"], f"constraint {index} bound")
        provenance = [Fraction(int(index == position)) for position in range(count)]
        rows.append((parsed, bound, provenance))

    for variable in variables:
        positive = [row for row in rows if row[0].get(variable, 0) > 0]
        negative = [row for row in rows if row[0].get(variable, 0) < 0]
        zero = [row for row in rows if row[0].get(variable, 0) == 0]
        next_rows = list(zero)
        if positive and negative:
            if len(next_rows) + len(positive) * len(negative) > max_rows:
                raise OverflowError("Fourier-Motzkin row limit exceeded")
            for upper in positive:
                upper_coefficient = upper[0][variable]
                for lower in negative:
                    lower_coefficient = lower[0][variable]
                    upper_scale = -lower_coefficient
                    lower_scale = upper_coefficient
                    combined_coefficients: dict[str, Fraction] = {}
                    for name in variables:
                        if name == variable:
                            continue
                        coefficient = (
                            upper_scale * upper[0].get(name, Fraction(0))
                            + lower_scale * lower[0].get(name, Fraction(0))
                        )
                        if coefficient:
                            combined_coefficients[name] = coefficient
                    combined_bound = upper_scale * upper[1] + lower_scale * lower[1]
                    combined_provenance = [
                        upper_scale * left + lower_scale * right
                        for left, right in zip(upper[2], lower[2])
                    ]
                    next_rows.append(
                        (combined_coefficients, combined_bound, combined_provenance)
                    )
        rows = next_rows
        for coefficients, bound, provenance in rows:
            if not coefficients and bound < 0:
                certificate = {
                    "kind": "farkas-linear-rational-v1",
                    "variables": variables,
                    "constraints": constraints,
                    "multipliers": [
                        [item.numerator, item.denominator] for item in provenance
                    ],
                }
                check_farkas_certificate(certificate)
                return certificate
        if len(rows) > max_rows:
            raise OverflowError("Fourier-Motzkin row limit exceeded")

    return None

