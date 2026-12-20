"""Structural type algebra for Verity's evolving static type system.

This module deliberately has no parser, Lark, IDE, or backend dependencies.
It models types; semantic enforcement is implemented by later M2 passes.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TypeAlias


@dataclass(frozen=True, slots=True)
class PrimitiveType:
    name: str


@dataclass(frozen=True, slots=True)
class TypeVariable:
    name: str


@dataclass(frozen=True, slots=True)
class AppliedType:
    """A named type constructor applied to zero or more type arguments."""

    constructor: str
    arguments: tuple[TypeExpr, ...]


@dataclass(frozen=True, slots=True)
class RefinementType:
    """A base type refined by a normalized predicate expression.

    Predicate parsing, typing, purity checking, and proof obligations are
    intentionally separate responsibilities. The predicate string is a
    canonical semantic representation, not executable Python.
    """

    base: TypeExpr
    predicate: str


@dataclass(frozen=True, slots=True)
class FunctionType:
    parameters: tuple[TypeExpr, ...]
    result: TypeExpr
    effects: frozenset[str] = frozenset()


TypeExpr: TypeAlias = (
    PrimitiveType | TypeVariable | AppliedType | RefinementType | FunctionType
)


@dataclass(frozen=True, slots=True)
class TypeConstructorInfo:
    name: str
    arity: int


INT = PrimitiveType("Int")
BOOL = PrimitiveType("Bool")
STRING = PrimitiveType("String")


BUILTIN_CONSTRUCTORS: dict[str, TypeConstructorInfo] = {
    "Option": TypeConstructorInfo("Option", 1),
    "Result": TypeConstructorInfo("Result", 2),
}


class TypeAlgebraError(ValueError):
    """Raised when a structural type operation is not well-formed."""


def option_type(item: TypeExpr) -> AppliedType:
    return AppliedType("Option", (item,))


def result_type(value: TypeExpr, error: TypeExpr) -> AppliedType:
    return AppliedType("Result", (value, error))


def free_type_variables(value: TypeExpr) -> frozenset[str]:
    if isinstance(value, TypeVariable):
        return frozenset({value.name})
    if isinstance(value, PrimitiveType):
        return frozenset()
    if isinstance(value, AppliedType):
        return frozenset().union(
            *(free_type_variables(argument) for argument in value.arguments)
        )
    if isinstance(value, RefinementType):
        return free_type_variables(value.base)
    if isinstance(value, FunctionType):
        nested = [free_type_variables(item) for item in value.parameters]
        nested.append(free_type_variables(value.result))
        return frozenset().union(*nested)
    raise TypeError(f"unsupported type expression: {type(value).__name__}")


def substitute_type(
    value: TypeExpr, substitutions: dict[str, TypeExpr]
) -> TypeExpr:
    """Apply a simultaneous, non-cascading substitution to a type expression."""
    if isinstance(value, TypeVariable):
        return substitutions.get(value.name, value)
    if isinstance(value, PrimitiveType):
        return value
    if isinstance(value, AppliedType):
        return AppliedType(
            value.constructor,
            tuple(substitute_type(item, substitutions) for item in value.arguments),
        )
    if isinstance(value, RefinementType):
        return RefinementType(
            substitute_type(value.base, substitutions), value.predicate
        )
    if isinstance(value, FunctionType):
        return FunctionType(
            tuple(substitute_type(item, substitutions) for item in value.parameters),
            substitute_type(value.result, substitutions),
            value.effects,
        )
    raise TypeError(f"unsupported type expression: {type(value).__name__}")


def validate_type(
    value: TypeExpr,
    constructors: dict[str, TypeConstructorInfo] | None = None,
) -> None:
    """Validate constructor existence/arity and recursively validate children.

    Primitive names are closed to the initial core set. User-defined ADT
    constructors can be supplied by the module declaration pass.
    """
    known = dict(BUILTIN_CONSTRUCTORS)
    if constructors:
        known.update(constructors)

    if isinstance(value, PrimitiveType):
        if value.name not in {"Int", "Bool", "String"}:
            raise TypeAlgebraError(f"unknown primitive type '{value.name}'")
        return
    if isinstance(value, TypeVariable):
        if not value.name:
            raise TypeAlgebraError("type variable name cannot be empty")
        return
    if isinstance(value, AppliedType):
        info = known.get(value.constructor)
        if info is None:
            raise TypeAlgebraError(f"unknown type constructor '{value.constructor}'")
        if len(value.arguments) != info.arity:
            raise TypeAlgebraError(
                f"type constructor '{value.constructor}' expects {info.arity} "
                f"arguments, got {len(value.arguments)}"
            )
        for argument in value.arguments:
            validate_type(argument, known)
        return
    if isinstance(value, RefinementType):
        validate_type(value.base, known)
        if not value.predicate.strip():
            raise TypeAlgebraError("refinement predicate cannot be empty")
        return
    if isinstance(value, FunctionType):
        for parameter in value.parameters:
            validate_type(parameter, known)
        validate_type(value.result, known)
        if any(not effect for effect in value.effects):
            raise TypeAlgebraError("effect names cannot be empty")
        return
    raise TypeAlgebraError(f"unsupported type expression: {type(value).__name__}")
