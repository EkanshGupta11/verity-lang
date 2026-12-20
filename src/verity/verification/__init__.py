"""Formal-verification infrastructure for Verity's typed IR."""

from verity.verification.ir_validation import (
    IRValidationDiagnostic,
    validate_ir,
)
from verity.verification.substitution import (
    SubstitutionError,
    substitute_expression,
)

__all__ = [
    "IRValidationDiagnostic",
    "SubstitutionError",
    "substitute_expression",
    "validate_ir",
]
