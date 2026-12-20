"""Typed, source-located intermediate representation for Verity's core subset."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TypeAlias

from verity.frontend.ast import SourceSpan
from verity.frontend.semantic import VerityType


@dataclass(frozen=True, slots=True)
class IRLiteral:
    value: int | bool | str
    type: VerityType
    span: SourceSpan


@dataclass(frozen=True, slots=True)
class IRVariable:
    name: str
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


IRExpression: TypeAlias = IRLiteral | IRVariable | IRUnary | IRBinary


@dataclass(frozen=True, slots=True)
class IRParameter:
    name: str
    type: VerityType
    span: SourceSpan


@dataclass(frozen=True, slots=True)
class IRBinding:
    name: str
    type: VerityType
    mutable: bool
    value: IRExpression
    span: SourceSpan


@dataclass(frozen=True, slots=True)
class IRAssignment:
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
