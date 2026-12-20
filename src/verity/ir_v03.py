"""Foundational typed-IR v0.3 declaration model.

This module introduces stable module-level identities and structural function
signatures without changing the executable v0.2 body representation. The
transitional boundary is intentional: unsupported expressions remain
unrepresentable until their validator, verifier, and backend support lands.
"""

from __future__ import annotations

from dataclasses import dataclass

from verity.frontend.ast import SourceSpan
from verity.ir import IRStatement
from verity.types import (
    DataConstructorInfo,
    TypeConstructorInfo,
    TypeEnvironment,
    TypeExpr,
    TypeAlgebraError,
    validate_type,
)

IR_V03_SCHEMA_VERSION = "0.3"
KNOWN_EFFECTS = frozenset({"IO", "State", "Network", "Unsafe"})


@dataclass(frozen=True, slots=True, order=True)
class FunctionId:
    value: int

    def __post_init__(self) -> None:
        if self.value < 0:
            raise ValueError("function identity must be non-negative")


@dataclass(frozen=True, slots=True, order=True)
class ConstructorId:
    value: int

    def __post_init__(self) -> None:
        if self.value < 0:
            raise ValueError("constructor identity must be non-negative")


@dataclass(frozen=True, slots=True)
class IRFunctionHeaderV03:
    function_id: FunctionId
    name: str
    type_parameters: tuple[str, ...]
    parameter_types: tuple[TypeExpr, ...]
    result_type: TypeExpr
    effects: frozenset[str]
    span: SourceSpan


@dataclass(frozen=True, slots=True)
class IRConstructorHeaderV03:
    constructor_id: ConstructorId
    name: str
    parent_type: str
    field_types: tuple[TypeExpr, ...]
    span: SourceSpan


@dataclass(frozen=True, slots=True)
class IRModuleV03:
    name: str
    type_constructors: tuple[TypeConstructorInfo, ...]
    data_constructors: tuple[IRConstructorHeaderV03, ...]
    functions: tuple[IRFunctionHeaderV03, ...]
    schema_version: str = IR_V03_SCHEMA_VERSION


@dataclass(frozen=True, slots=True)
class IRV03Diagnostic:
    code: str
    message: str
    span: SourceSpan


def validate_module_v03(module: IRModuleV03) -> tuple[IRV03Diagnostic, ...]:
    """Validate identity uniqueness, structural types, quantifiers and effects."""
    diagnostics: list[IRV03Diagnostic] = []
    if module.schema_version != IR_V03_SCHEMA_VERSION:
        span = module.functions[0].span if module.functions else SourceSpan(1, 1, 1, 1, 0, 0)
        return (IRV03Diagnostic("V3001", "unsupported IR v0.3 schema version", span),)

    try:
        environment = TypeEnvironment(
            constructors=module.type_constructors,
            data_constructors=tuple(
                DataConstructorInfo(
                    item.name,
                    item.parent_type,
                    tuple(),  # field validation is performed below with each header
                )
                for item in module.data_constructors
            ),
        )
        # Constructor headers are the canonical IR declaration here; validate
        # their parent types and field types against the complete type table.
        known = environment.constructor_map()
        for item in module.data_constructors:
            parent = known.get(item.parent_type)
            if parent is None:
                diagnostics.append(IRV03Diagnostic(
                    "V3002", f"unknown parent type '{item.parent_type}'", item.span
                ))
                continue
            variables = frozenset(parent.type_parameters)
            for field_type in item.field_types:
                validate_type(field_type, known, type_variables=variables)
    except TypeAlgebraError as exc:
        span = module.functions[0].span if module.functions else SourceSpan(1, 1, 1, 1, 0, 0)
        diagnostics.append(IRV03Diagnostic("V3003", str(exc), span))

    function_ids: set[FunctionId] = set()
    function_names: set[str] = set()
    for function in module.functions:
        if function.function_id in function_ids:
            diagnostics.append(IRV03Diagnostic("V3004", "duplicate function identity", function.span))
        function_ids.add(function.function_id)
        if function.name in function_names:
            diagnostics.append(IRV03Diagnostic("V3005", f"duplicate function name '{function.name}'", function.span))
        function_names.add(function.name)
        if len(set(function.type_parameters)) != len(function.type_parameters):
            diagnostics.append(IRV03Diagnostic("V3006", "duplicate function type parameter", function.span))
        if any(effect not in KNOWN_EFFECTS for effect in function.effects):
            diagnostics.append(IRV03Diagnostic("V3007", "unknown function effect", function.span))
        variables = frozenset(function.type_parameters)
        try:
            for item in (*function.parameter_types, function.result_type):
                validate_type(item, environment.constructor_map(), type_variables=variables)
        except TypeAlgebraError as exc:
            diagnostics.append(IRV03Diagnostic("V3008", str(exc), function.span))

    constructor_ids: set[ConstructorId] = set()
    constructor_names: set[str] = set()
    for constructor in module.data_constructors:
        if constructor.constructor_id in constructor_ids:
            diagnostics.append(IRV03Diagnostic("V3009", "duplicate constructor identity", constructor.span))
        constructor_ids.add(constructor.constructor_id)
        if constructor.name in constructor_names:
            diagnostics.append(IRV03Diagnostic("V3010", f"duplicate constructor name '{constructor.name}'", constructor.span))
        constructor_names.add(constructor.name)
    return tuple(diagnostics)
