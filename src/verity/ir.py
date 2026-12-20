"""Typed, source-located intermediate representation for Verity's core subset.

IR schema 0.2 assigns deterministic, module-local symbol identities to every
parameter and local declaration. Variable references and assignments resolve
to those identities; source names are retained only for diagnostics and
pretty-printing.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import TypeAlias

from verity.frontend.ast import SourceSpan
from verity.frontend.semantic import VerityType

IR_SCHEMA_VERSION = "0.2"


@dataclass(frozen=True, slots=True, order=True)
class SymbolId:
    """Deterministic identity unique within one lowered module."""

    value: int

    def __post_init__(self) -> None:
        if self.value < 0:
            raise ValueError("symbol identity must be non-negative")


@dataclass(frozen=True, slots=True)
class IRLiteral:
    value: int | bool | str
    type: VerityType
    span: SourceSpan


@dataclass(frozen=True, slots=True)
class IRVariable:
    symbol_id: SymbolId
    name: str
    type: VerityType
    span: SourceSpan


@dataclass(frozen=True, slots=True)
class IRResult:
    """The value returned at the current normal return, used in postconditions."""

    type: VerityType
    span: SourceSpan


@dataclass(frozen=True, slots=True)
class IRUnary:
    operator: str
    operand: IRExpression
    type: VerityType
    span: SourceSpan


@dataclass(frozen=True, slots=True)
class IRBinary:
    operator: str
    left: IRExpression
    right: IRExpression
    type: VerityType
    span: SourceSpan


IRExpression: TypeAlias = IRLiteral | IRVariable | IRResult | IRUnary | IRBinary


@dataclass(frozen=True, slots=True)
class IRParameter:
    symbol_id: SymbolId
    name: str
    type: VerityType
    span: SourceSpan


@dataclass(frozen=True, slots=True)
class IRBinding:
    symbol_id: SymbolId
    name: str
    type: VerityType
    mutable: bool
    value: IRExpression
    span: SourceSpan


@dataclass(frozen=True, slots=True)
class IRAssignment:
    symbol_id: SymbolId
    name: str
    type: VerityType
    value: IRExpression
    span: SourceSpan


@dataclass(frozen=True, slots=True)
class IRReturn:
    value: IRExpression
    span: SourceSpan


@dataclass(frozen=True, slots=True)
class IRAssert:
    condition: IRExpression
    span: SourceSpan


@dataclass(frozen=True, slots=True)
class IRIf:
    condition: IRExpression
    then_body: tuple[IRStatement, ...]
    else_body: tuple[IRStatement, ...]
    span: SourceSpan


@dataclass(frozen=True, slots=True)
class IRWhile:
    condition: IRExpression
    invariants: tuple[IRExpression, ...]
    body: tuple[IRStatement, ...]
    span: SourceSpan


IRStatement: TypeAlias = IRBinding | IRAssignment | IRReturn | IRAssert | IRIf | IRWhile


@dataclass(frozen=True, slots=True)
class IRFunction:
    name: str
    parameters: tuple[IRParameter, ...]
    return_type: VerityType
    requires: tuple[IRExpression, ...]
    ensures: tuple[IRExpression, ...]
    body: tuple[IRStatement, ...]
    span: SourceSpan


@dataclass(frozen=True, slots=True)
class IRModule:
    name: str
    functions: tuple[IRFunction, ...]
    span: SourceSpan
    schema_version: str = IR_SCHEMA_VERSION


def format_ir(module: IRModule) -> str:
    """Render typed IR with symbol identities visible for diagnostics."""

    def expression(node: IRExpression) -> str:
        if isinstance(node, IRLiteral):
            if isinstance(node.value, bool):
                return "true" if node.value else "false"
            if isinstance(node.value, str):
                return json.dumps(node.value, ensure_ascii=False)
            return str(node.value)
        if isinstance(node, IRVariable):
            return f"{node.name}#{node.symbol_id.value}"
        if isinstance(node, IRResult):
            return "result"
        if isinstance(node, IRUnary):
            return f"({node.operator} {expression(node.operand)})"
        if isinstance(node, IRBinary):
            return f"({expression(node.left)} {node.operator} {expression(node.right)})"
        raise TypeError(f"unknown IR expression: {type(node).__name__}")

    def statements(nodes: tuple[IRStatement, ...], depth: int) -> list[str]:
        lines: list[str] = []
        prefix = "    " * depth
        for node in nodes:
            if isinstance(node, IRBinding):
                keyword = "var" if node.mutable else "let"
                lines.append(
                    f"{prefix}{keyword} {node.name}#{node.symbol_id.value}: "
                    f"{node.type.value} = {expression(node.value)}"
                )
            elif isinstance(node, IRAssignment):
                lines.append(
                    f"{prefix}{node.name}#{node.symbol_id.value} = {expression(node.value)}"
                )
            elif isinstance(node, IRReturn):
                lines.append(f"{prefix}return {expression(node.value)}")
            elif isinstance(node, IRAssert):
                lines.append(f"{prefix}assert {expression(node.condition)}")
            elif isinstance(node, IRIf):
                lines.append(f"{prefix}if {expression(node.condition)}:")
                lines.extend(statements(node.then_body, depth + 1))
                if node.else_body:
                    lines.append(f"{prefix}else:")
                    lines.extend(statements(node.else_body, depth + 1))
            elif isinstance(node, IRWhile):
                lines.append(f"{prefix}while {expression(node.condition)}:")
                inner = "    " * (depth + 1)
                lines.extend(f"{inner}invariant {expression(item)}" for item in node.invariants)
                lines.extend(statements(node.body, depth + 1))
            else:
                raise TypeError(f"unknown IR statement: {type(node).__name__}")
        return lines

    rendered_functions: list[str] = []
    for function in module.functions:
        parameters = ", ".join(
            f"{parameter.name}#{parameter.symbol_id.value}: {parameter.type.value}"
            for parameter in function.parameters
        )
        lines = [f"fn {function.name}({parameters}) -> {function.return_type.value}:"]
        lines.extend(f"    requires {expression(item)}" for item in function.requires)
        lines.extend(f"    ensures {expression(item)}" for item in function.ensures)
        lines.extend(statements(function.body, 1))
        rendered_functions.append("\n".join(lines))
    return f"module {module.name} [IR {module.schema_version}]\n\n" + "\n\n".join(rendered_functions)
