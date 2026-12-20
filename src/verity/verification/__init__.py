"""Formal-verification infrastructure for Verity's typed IR."""

from verity.verification.ir_validation import (
    IRValidationDiagnostic,
    validate_ir,
)
from verity.verification.substitution import (
    SubstitutionError,
    substitute_expression,
)
from verity.verification.wp import (
    BoolConstant,
    Conjunction,
    Implication,
    Negation,
    Predicate,
    VerificationCondition,
    WeakestPreconditionResult,
    WPGenerationError,
    generate_weakest_preconditions,
)

__all__ = [
    "BoolConstant",
    "Conjunction",
    "IRValidationDiagnostic",
    "Implication",
    "Negation",
    "Predicate",
    "SubstitutionError",
    "VerificationCondition",
    "WeakestPreconditionResult",
    "WPGenerationError",
    "generate_weakest_preconditions",
    "substitute_expression",
    "validate_ir",
]
