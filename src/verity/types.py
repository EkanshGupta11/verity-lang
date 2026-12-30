"""Structural type algebra for Verity's evolving static type system.

This module deliberately has no parser, Lark, IDE, or backend dependencies.
It models types; semantic enforcement is implemented by later M2 passes.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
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


_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")


class TypeAlgebraError(ValueError):
    """Raised when a structural type operation is not well-formed."""


@dataclass(frozen=True, slots=True)
class TypeConstructorInfo:
    """Declaration metadata for a named, parameterized type constructor."""

    name: str
    arity: int
    type_parameters: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not _IDENTIFIER.fullmatch(self.name):
            raise TypeAlgebraError("invalid type constructor name")
        if self.arity < 0:
            raise TypeAlgebraError("type constructor arity cannot be negative")
        if self.type_parameters and len(self.type_parameters) != self.arity:
            raise TypeAlgebraError(
                "type constructor parameter count must match its arity"
            )
        if len(set(self.type_parameters)) != len(self.type_parameters):
            raise TypeAlgebraError("type constructor parameters must be unique")
        if any(not _IDENTIFIER.fullmatch(item) for item in self.type_parameters):
            raise TypeAlgebraError("invalid type parameter name")


@dataclass(frozen=True, slots=True)
class DataConstructorField:
    name: str
    type: TypeExpr


@dataclass(frozen=True, slots=True)
class DataConstructorInfo:
    """A named ADT variant and the types of its positional/named fields."""

    name: str
    parent_type: str
    fields: tuple[DataConstructorField, ...] = ()


@dataclass(frozen=True, slots=True)
class TypeEnvironment:
    """Immutable validation context for declared constructors and type variables."""

    constructors: tuple[TypeConstructorInfo, ...] = ()
    type_variables: frozenset[str] = frozenset()
    data_constructors: tuple[DataConstructorInfo, ...] = ()

    def __post_init__(self) -> None:
        names = [item.name for item in self.constructors]
        if len(names) != len(set(names)):
            raise TypeAlgebraError("type constructor names must be unique")
        if any(not _IDENTIFIER.fullmatch(item) for item in self.type_variables):
            raise TypeAlgebraError("invalid type variable name")
        if any(len(item.type_parameters) != item.arity for item in self.constructors):
            raise TypeAlgebraError(
                "type constructor parameter count must match its arity in an environment"
            )
        if any(item.name in BUILTIN_CONSTRUCTORS for item in self.constructors):
            raise TypeAlgebraError("built-in type constructors cannot be redeclared")
        variant_names = [item.name for item in self.data_constructors]
        if len(variant_names) != len(set(variant_names)):
            raise TypeAlgebraError("data constructor names must be unique")
        if set(variant_names) & set(_BUILTIN_VARIANT_SIGNATURES):
            raise TypeAlgebraError("built-in sum-type constructors cannot be redeclared")

    def constructor_map(self) -> dict[str, TypeConstructorInfo]:
        result = dict(BUILTIN_CONSTRUCTORS)
        result.update((item.name, item) for item in self.constructors)
        return result

    def validate(self) -> None:
        """Validate all declared ADT fields against the complete type environment."""
        known = self.constructor_map()
        for variant in self.data_constructors:
            parent = known.get(variant.parent_type)
            if parent is None:
                raise TypeAlgebraError(
                    f"unknown parent type '{variant.parent_type}' for constructor '{variant.name}'"
                )
            if len({field.name for field in variant.fields}) != len(variant.fields):
                raise TypeAlgebraError(
                    f"constructor '{variant.name}' has duplicate field names"
                )
            for field in variant.fields:
                validate_type(
                    field.type,
                    known,
                    type_variables=frozenset(parent.type_parameters),
                )

    def constructor_signature(self, name: str) -> FunctionType:
        """Return a generic constructor function type, preserving ADT variables."""
        builtin = _BUILTIN_VARIANT_SIGNATURES.get(name)
        if builtin is not None:
            return builtin
        self.validate()
        variant = next(
            (item for item in self.data_constructors if item.name == name), None
        )
        if variant is None:
            raise TypeAlgebraError(f"unknown data constructor '{name}'")
        parent = self.constructor_map().get(variant.parent_type)
        if parent is None:
            raise TypeAlgebraError(f"unknown parent type '{variant.parent_type}'")
        result = AppliedType(
            parent.name, tuple(TypeVariable(item) for item in parent.type_parameters)
        )
        return FunctionType(tuple(field.type for field in variant.fields), result)


INT = PrimitiveType("Int")
BOOL = PrimitiveType("Bool")
STRING = PrimitiveType("String")


BUILTIN_CONSTRUCTORS: dict[str, TypeConstructorInfo] = {
    "Option": TypeConstructorInfo("Option", 1, ("T",)),
    "Result": TypeConstructorInfo("Result", 2, ("T", "E")),
    "Borrow": TypeConstructorInfo("Borrow", 1, ("T",)),
    "Object": TypeConstructorInfo("Object", 1, ("T",)),
    "Resource": TypeConstructorInfo("Resource", 0),
    "Callback": TypeConstructorInfo("Callback", 1, ("T",)),
    "Untrusted": TypeConstructorInfo("Untrusted", 1, ("T",)),
    "Trusted": TypeConstructorInfo("Trusted", 2, ("T", "Domain")),
    "Sanitized": TypeConstructorInfo("Sanitized", 2, ("T", "Context")),
    "Secret": TypeConstructorInfo("Secret", 2, ("T", "Category")),
    "Capability": TypeConstructorInfo("Capability", 1, ("Resource",)),
    "HtmlText": TypeConstructorInfo("HtmlText", 0),
    "UrlComponent": TypeConstructorInfo("UrlComponent", 0),
    "ShellArgument": TypeConstructorInfo("ShellArgument", 0),
    "Credential": TypeConstructorInfo("Credential", 0),
    "PersonalData": TypeConstructorInfo("PersonalData", 0),
    "SessionState": TypeConstructorInfo("SessionState", 0),
    "FilesystemPath": TypeConstructorInfo("FilesystemPath", 0),
    "ValidatedInput": TypeConstructorInfo("ValidatedInput", 0),
}

_BUILTIN_VARIANT_SIGNATURES: dict[str, FunctionType] = {
    "None": FunctionType((), AppliedType("Option", (TypeVariable("T"),))),
    "Some": FunctionType(
        (TypeVariable("T"),), AppliedType("Option", (TypeVariable("T"),))
    ),
    "Ok": FunctionType(
        (TypeVariable("T"),), AppliedType("Result", (TypeVariable("T"), TypeVariable("E")))
    ),
    "Err": FunctionType(
        (TypeVariable("E"),), AppliedType("Result", (TypeVariable("T"), TypeVariable("E")))
    ),
}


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
    *,
    type_variables: frozenset[str] = frozenset(),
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
        if not _IDENTIFIER.fullmatch(value.name):
            raise TypeAlgebraError("invalid type variable name")
        if value.name not in type_variables:
            raise TypeAlgebraError(f"unbound type variable '{value.name}'")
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
            validate_type(argument, known, type_variables=type_variables)
        return
    if isinstance(value, RefinementType):
        validate_type(value.base, known, type_variables=type_variables)
        if not value.predicate.strip():
            raise TypeAlgebraError("refinement predicate cannot be empty")
        return
    if isinstance(value, FunctionType):
        for parameter in value.parameters:
            validate_type(parameter, known, type_variables=type_variables)
        validate_type(value.result, known, type_variables=type_variables)
        if any(not effect for effect in value.effects):
            raise TypeAlgebraError("effect names cannot be empty")
        if any(not _IDENTIFIER.fullmatch(effect) for effect in value.effects):
            raise TypeAlgebraError("effect names must be valid identifiers")
        return
    raise TypeAlgebraError(f"unsupported type expression: {type(value).__name__}")


def unify_types(
    left: TypeExpr,
    right: TypeExpr,
    substitutions: dict[str, TypeExpr] | None = None,
) -> dict[str, TypeExpr]:
    """Unify two structural types, returning a fresh substitution map.

    Unification is first-order and structural. It performs an occurs check,
    preserves function effects, and requires refinement predicates to match
    exactly; it does not attempt theorem proving or predicate implication.
    The caller's mapping is never mutated.
    """
    result = dict(substitutions or {})

    def resolve(
        value: TypeExpr,
        resolving: frozenset[str] = frozenset(),
    ) -> TypeExpr:
        if isinstance(value, TypeVariable):
            if value.name in resolving:
                raise TypeAlgebraError(
                    f"cyclic type substitution involving '{value.name}'"
                )
            replacement = result.get(value.name)
            if replacement is None:
                return value
            resolved = resolve(replacement, resolving | {value.name})
            result[value.name] = resolved
            return resolved
        if isinstance(value, AppliedType):
            return AppliedType(
                value.constructor,
                tuple(resolve(item, resolving) for item in value.arguments),
            )
        if isinstance(value, RefinementType):
            return RefinementType(resolve(value.base, resolving), value.predicate)
        if isinstance(value, FunctionType):
            return FunctionType(
                tuple(resolve(item, resolving) for item in value.parameters),
                resolve(value.result, resolving),
                value.effects,
            )
        return value

    def bind(variable: TypeVariable, value: TypeExpr) -> None:
        resolved = resolve(value)
        if resolved == variable:
            return
        if variable.name in free_type_variables(resolved):
            raise TypeAlgebraError(
                f"occurs check failed: '{variable.name}' occurs in {resolved!r}"
            )
        result[variable.name] = resolved

    def unify(first: TypeExpr, second: TypeExpr) -> None:
        first = resolve(first)
        second = resolve(second)
        if first == second:
            return
        if isinstance(first, TypeVariable):
            bind(first, second)
            return
        if isinstance(second, TypeVariable):
            bind(second, first)
            return
        if isinstance(first, PrimitiveType) and isinstance(second, PrimitiveType):
            if first.name != second.name:
                raise TypeAlgebraError(
                    f"cannot unify primitive types '{first.name}' and '{second.name}'"
                )
            return
        if isinstance(first, AppliedType) and isinstance(second, AppliedType):
            if first.constructor != second.constructor or len(first.arguments) != len(second.arguments):
                raise TypeAlgebraError("cannot unify different applied type constructors")
            for first_argument, second_argument in zip(first.arguments, second.arguments):
                unify(first_argument, second_argument)
            return
        if isinstance(first, RefinementType) and isinstance(second, RefinementType):
            if first.predicate != second.predicate:
                raise TypeAlgebraError("cannot unify different refinement predicates")
            unify(first.base, second.base)
            return
        if isinstance(first, FunctionType) and isinstance(second, FunctionType):
            if len(first.parameters) != len(second.parameters):
                raise TypeAlgebraError("cannot unify functions with different arities")
            if first.effects != second.effects:
                raise TypeAlgebraError("cannot unify functions with different effect sets")
            for first_parameter, second_parameter in zip(
                first.parameters, second.parameters
            ):
                unify(first_parameter, second_parameter)
            unify(first.result, second.result)
            return
        raise TypeAlgebraError(
            f"cannot unify {type(first).__name__} with {type(second).__name__}"
        )

    unify(left, right)
    return {name: resolve(value) for name, value in result.items()}


def type_to_data(value: TypeExpr) -> dict[str, object]:
    """Encode a structural type as a deterministic, version-independent data tree."""
    if isinstance(value, PrimitiveType):
        return {"kind": "primitive", "name": value.name}
    if isinstance(value, TypeVariable):
        return {"kind": "variable", "name": value.name}
    if isinstance(value, AppliedType):
        return {
            "kind": "applied",
            "constructor": value.constructor,
            "arguments": [type_to_data(item) for item in value.arguments],
        }
    if isinstance(value, RefinementType):
        return {
            "kind": "refinement",
            "base": type_to_data(value.base),
            "predicate": value.predicate,
        }
    if isinstance(value, FunctionType):
        return {
            "kind": "function",
            "parameters": [type_to_data(item) for item in value.parameters],
            "result": type_to_data(value.result),
            "effects": sorted(value.effects),
        }
    raise TypeError(f"unsupported type expression: {type(value).__name__}")


def type_from_data(value: object) -> TypeExpr:
    """Decode a structural type tree, rejecting malformed or unknown fields."""
    if not isinstance(value, Mapping) or not isinstance(value.get("kind"), str):
        raise TypeAlgebraError("type encoding must be an object with a string kind")
    kind = value["kind"]

    def require_keys(expected: set[str]) -> None:
        if set(value) != expected:
            raise TypeAlgebraError(
                f"invalid fields for '{kind}' type encoding"
            )

    if kind == "primitive":
        require_keys({"kind", "name"})
        name = value["name"]
        if not isinstance(name, str):
            raise TypeAlgebraError("primitive type name must be a string")
        return PrimitiveType(name)
    if kind == "variable":
        require_keys({"kind", "name"})
        name = value["name"]
        if not isinstance(name, str):
            raise TypeAlgebraError("type variable name must be a string")
        return TypeVariable(name)
    if kind == "applied":
        require_keys({"kind", "constructor", "arguments"})
        constructor = value["constructor"]
        arguments = value["arguments"]
        if not isinstance(constructor, str) or not isinstance(arguments, list):
            raise TypeAlgebraError("malformed applied type encoding")
        return AppliedType(
            constructor,
            tuple(type_from_data(item) for item in arguments),
        )
    if kind == "refinement":
        require_keys({"kind", "base", "predicate"})
        predicate = value["predicate"]
        if not isinstance(predicate, str):
            raise TypeAlgebraError("refinement predicate must be a string")
        return RefinementType(type_from_data(value["base"]), predicate)
    if kind == "function":
        require_keys({"kind", "parameters", "result", "effects"})
        parameters = value["parameters"]
        effects = value["effects"]
        if not isinstance(parameters, list) or not isinstance(effects, list):
            raise TypeAlgebraError("malformed function type encoding")
        if any(not isinstance(effect, str) for effect in effects):
            raise TypeAlgebraError("function effects must be strings")
        if len(set(effects)) != len(effects):
            raise TypeAlgebraError("function effect encoding contains duplicates")
        return FunctionType(
            tuple(type_from_data(item) for item in parameters),
            type_from_data(value["result"]),
            frozenset(effects),
        )
    raise TypeAlgebraError(f"unknown type encoding kind '{kind}'")


def serialize_type(value: TypeExpr) -> str:
    """Serialize a type to canonical compact JSON suitable for stable artifacts."""
    return json.dumps(
        type_to_data(value),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def deserialize_type(payload: str) -> TypeExpr:
    """Parse canonical or ordinary JSON type data with strict structural checks."""
    try:
        value = json.loads(payload)
    except json.JSONDecodeError as exc:
        raise TypeAlgebraError("invalid JSON type encoding") from exc
    return type_from_data(value)
