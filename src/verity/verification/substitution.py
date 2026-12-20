"""Capture-free substitution over typed IR binding identities.

Substitution is simultaneous: replacement expressions are inserted as-is and
are not recursively rewritten by the same substitution map. This is important
for weakest-precondition composition and avoids accidental cascading rewrites.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace

from verity.ir import (
    IRBinary,
    IRExpression,
    IRLiteral,
    IRResult,
    IRUnary,
    IRVariable,
    SymbolId,
)


class SubstitutionError(ValueError):
    """Raised when a substitution violates typed-IR invariants."""


def substitute_expression(
    expression: IRExpression,
    replacements: Mapping[SymbolId, IRExpression],
    *,
    result_replacement: IRExpression | None = None,
) -> IRExpression:
    """Simultaneously replace variables by SymbolId, never by source name.

    A replacement must have exactly the type of the expression it replaces.
    IRResult is substituted separately because it is a postcondition
    placeholder, not a source-level binding. Replacement expressions are
    inserted without recursively applying this map to them.
    """
    if isinstance(expression, IRLiteral):
        return expression
    if isinstance(expression, IRVariable):
        replacement = replacements.get(expression.symbol_id)
        if replacement is None:
            return expression
        if replacement.type != expression.type:
            raise SubstitutionError(
                f"replacement for symbol {expression.symbol_id.value} has type "
                f"{replacement.type.value}; expected {expression.type.value}"
            )
        return replacement
    if isinstance(expression, IRResult):
        if result_replacement is None:
            return expression
        if result_replacement.type != expression.type:
            raise SubstitutionError(
                f"replacement for result has type {result_replacement.type.value}; "
                f"expected {expression.type.value}"
            )
        return result_replacement
    if isinstance(expression, IRUnary):
        return replace(
            expression,
            operand=substitute_expression(
                expression.operand,
                replacements,
                result_replacement=result_replacement,
            ),
        )
    if isinstance(expression, IRBinary):
        return replace(
            expression,
            left=substitute_expression(
                expression.left,
                replacements,
                result_replacement=result_replacement,
            ),
            right=substitute_expression(
                expression.right,
                replacements,
                result_replacement=result_replacement,
            ),
        )
    raise SubstitutionError(f"unsupported expression node: {type(expression).__name__}")
