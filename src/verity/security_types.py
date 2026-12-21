"""Static security-type flow rules for Verity.

Security wrappers are invariant by default. Trust and sanitizer upgrades are
available only through identities registered in explicit policy roots.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from verity.types import AppliedType, TypeAlgebraError, TypeExpr, unify_types

SECURITY_WRAPPERS = frozenset({
    "Untrusted", "Trusted", "Sanitized", "Secret", "Capability",
})
SANITIZER_CONTEXTS = {
    "verity.html_escape": "html_text",
    "verity.url_component_encode": "url_component",
    "verity.shell_arg": "shell_argument",
}


class SecurityTypeError(ValueError):
    """Raised when a security-labelled value crosses an invalid boundary."""


@dataclass(frozen=True, slots=True)
class SecurityTransition:
    source: TypeExpr
    result: TypeExpr
    operation: str
    evidence: str


def _type_tag(value: TypeExpr) -> str:
    if isinstance(value, AppliedType):
        if value.arguments:
            return f"{value.constructor}[{', '.join(_type_tag(item) for item in value.arguments)}]"
        return value.constructor
    return getattr(value, "name", str(value))


def _wrapper(value: TypeExpr, name: str, arity: int) -> tuple[TypeExpr, ...]:
    if not isinstance(value, AppliedType) or value.constructor != name:
        raise SecurityTypeError(f"expected {name}[...] security type")
    if len(value.arguments) != arity:
        raise SecurityTypeError(f"{name} expects {arity} type arguments")
    return value.arguments


def security_assignable(source: TypeExpr, destination: TypeExpr) -> bool:
    """Return whether ordinary assignment preserves every security label."""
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


def sanitize_type(
    source: TypeExpr, context: TypeExpr, *, sanitizer: str
) -> SecurityTransition:
    """Create Sanitized[T, Context] only for a registered context-safe primitive."""
    if SANITIZER_CONTEXTS.get(sanitizer) is None:
        raise SecurityTypeError("sanitizer identity is not a trusted primitive")
    if isinstance(context, AppliedType):
        context_name = context.constructor
    else:
        context_name = getattr(context, "name", "")
    expected_context = {
        "html_text": "HtmlText",
        "url_component": "UrlComponent",
        "shell_argument": "ShellArgument",
    }[SANITIZER_CONTEXTS[sanitizer]]
    if context_name != expected_context:
        raise SecurityTypeError("sanitizer does not establish the requested context")
    if isinstance(source, AppliedType) and source.constructor == "Secret":
        raise SecurityTypeError("sanitization cannot remove a secret label")
    if isinstance(source, AppliedType) and source.constructor in {"Untrusted", "Sanitized"}:
        value_type = source.arguments[0]
    else:
        value_type = source
    return SecurityTransition(
        source, AppliedType("Sanitized", (value_type, context)), "sanitize", sanitizer
    )


def validate_trust_type(
    source: TypeExpr,
    domain: TypeExpr,
    *,
    validator: str,
    predicate: str,
    trusted_validators: Mapping[str, str],
) -> SecurityTransition:
    """Upgrade Untrusted[T] only when the exact validator/predicate is policy-bound."""
    if not isinstance(source, AppliedType) or source.constructor != "Untrusted":
        raise SecurityTypeError("only Untrusted[T] can cross a validation boundary")
    if not isinstance(validator, str) or trusted_validators.get(validator) != predicate:
        raise SecurityTypeError("validator/predicate pair is not registered in trusted policy")
    return SecurityTransition(
        source, AppliedType("Trusted", (source.arguments[0], domain)),
        "validate", f"{validator}:{predicate}",
    )


def declassify_type(
    source: TypeExpr, *, approved_categories: frozenset[str], reason: str
) -> SecurityTransition:
    """Remove one approved Secret category with an explicit non-empty reason."""
    value_type, category = _wrapper(source, "Secret", 2)
    category_name = _type_tag(category)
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
