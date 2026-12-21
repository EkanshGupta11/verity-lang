"""Static security-type flow rules for Verity.

Security wrappers are invariant by default. Trusted, sanitized, secret and
capability values cannot be forged by ordinary assignment or type annotation;
they require the corresponding checked transition below.
"""
from __future__ import annotations

from dataclasses import dataclass

from verity.types import AppliedType, TypeAlgebraError, TypeExpr, unify_types


SECURITY_WRAPPERS = frozenset({
    "Untrusted", "Trusted", "Sanitized", "Secret", "Capability",
})


class SecurityTypeError(ValueError):
    """Raised when a security-labelled value crosses an invalid boundary."""


@dataclass(frozen=True, slots=True)
class SecurityTransition:
    source: TypeExpr
    result: TypeExpr
    operation: str
    evidence: str


def _wrapper(value: TypeExpr, name: str, arity: int) -> tuple[TypeExpr, ...]:
    if not isinstance(value, AppliedType) or value.constructor != name:
        raise SecurityTypeError(f"expected {name}[...] security type")
    if len(value.arguments) != arity:
        raise SecurityTypeError(f"{name} expects {arity} type arguments")
    return value.arguments


def security_assignable(source: TypeExpr, destination: TypeExpr) -> bool:
    """Return whether an ordinary assignment preserves all security labels.

    No implicit declassification, trust upgrade, sanitizer upgrade, or
    capability widening is permitted. Non-security types use ordinary
    structural unification.
    """
    if source == destination:
        return True
    source_name = source.constructor if isinstance(source, AppliedType) else None
    destination_name = destination.constructor if isinstance(destination, AppliedType) else None
    if source_name in SECURITY_WRAPPERS or destination_name in SECURITY_WRAPPERS:
        return False
    try:
        unify_types(source, destination)
    except TypeAlgebraError:
        return False
    return True


def sanitize_type(source: TypeExpr, context: TypeExpr, *, evidence: str) -> SecurityTransition:
    """Create Sanitized[T, Context] only from a value with recorded evidence."""
    if not evidence.strip():
        raise SecurityTypeError("sanitizer evidence must be non-empty")
    if isinstance(source, AppliedType) and source.constructor == "Secret":
        raise SecurityTypeError("sanitization cannot remove a secret label")
    if isinstance(source, AppliedType) and source.constructor in {"Untrusted", "Sanitized"}:
        value_type = source.arguments[0]
    else:
        value_type = source
    return SecurityTransition(
        source, AppliedType("Sanitized", (value_type, context)), "sanitize", evidence
    )


def validate_trust_type(
    source: TypeExpr, domain: TypeExpr, *, evidence: str
) -> SecurityTransition:
    """Upgrade Untrusted[T] to Trusted[T, Domain] only with validator evidence."""
    if not evidence.strip():
        raise SecurityTypeError("trust validation evidence must be non-empty")
    if not isinstance(source, AppliedType) or source.constructor != "Untrusted":
        raise SecurityTypeError("only Untrusted[T] can cross a validation boundary")
    return SecurityTransition(
        source, AppliedType("Trusted", (source.arguments[0], domain)), "validate", evidence
    )


def declassify_type(
    source: TypeExpr, *, approved_categories: frozenset[str], reason: str
) -> SecurityTransition:
    """Remove one approved Secret category with an explicit non-empty reason."""
    value_type, category = _wrapper(source, "Secret", 2)
    category_name = (
        category.name if hasattr(category, "name")
        else category.constructor if isinstance(category, AppliedType) else ""
    )
    if category_name not in approved_categories:
        raise SecurityTypeError("secret category is not approved for declassification")
    if not reason.strip():
        raise SecurityTypeError("declassification requires a reason")
    return SecurityTransition(source, value_type, "declassify", reason)


def require_capability(value: TypeExpr, resource: TypeExpr) -> None:
    """Require an exact Capability[Resource] witness."""
    (actual,) = _wrapper(value, "Capability", 1)
    if actual != resource:
        raise SecurityTypeError("capability resource does not match the required resource")
