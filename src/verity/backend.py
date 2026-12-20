"""Restricted Python source backend for Verity's validated typed IR."""

from __future__ import annotations

import json
import keyword
import re
from collections.abc import Mapping
from dataclasses import dataclass

from verity import __version__
from verity.frontend.ast import SourceSpan
from verity.frontend.semantic import VerityType
from verity.ir import (
    IR_SCHEMA_VERSION,
    IRAssert,
    IRAssignment,
    IRBinary,
    IRBinding,
    IRExpression,
    IRFunction,
    IRIf,
    IRLiteral,
    IRModule,
    IRResult,
    IRReturn,
    IRStatement,
    IRUnary,
    IRVariable,
    IRWhile,
    SymbolId,
)


class CodegenError(ValueError):
    """Raised when typed IR cannot be represented by the Python backend."""


@dataclass(frozen=True, slots=True)
class SourceMapEntry:
    generated_line: int
    source_span: SourceSpan


@dataclass(frozen=True, slots=True)
class GeneratedPython:
    code: str
    source_map: tuple[SourceMapEntry, ...]
    manifest: Mapping[str, str]


_SymbolInfo = tuple[str, VerityType, bool]


def _declarations(function: IRFunction) -> dict[SymbolId, _SymbolInfo]:
    symbols: dict[SymbolId, _SymbolInfo] = {}

    def declare(symbol_id: SymbolId, name: str, value_type: VerityType, mutable: bool) -> None:
        if symbol_id in symbols:
            raise CodegenError(f"duplicate symbol identity {symbol_id.value}")
        symbols[symbol_id] = (name, value_type, mutable)

    for parameter in function.parameters:
        declare(parameter.symbol_id, parameter.name, parameter.type, False)

    def visit(nodes: tuple[IRStatement, ...]) -> None:
        for node in nodes:
            if isinstance(node, IRBinding):
                declare(node.symbol_id, node.name, node.type, node.mutable)
            elif isinstance(node, IRIf):
                visit(node.then_body)
                visit(node.else_body)
            elif isinstance(node, IRWhile):
                visit(node.body)

    visit(function.body)
    return symbols


def _validate_expression(
    node: IRExpression,
    symbols: dict[SymbolId, _SymbolInfo],
    *,
    allow_result: bool = False,
) -> None:
    if isinstance(node, IRLiteral):
        return
    if isinstance(node, IRVariable):
        declaration = symbols.get(node.symbol_id)
        if declaration is None:
            raise CodegenError(f"reference to undeclared symbol identity {node.symbol_id.value}")
        if declaration[:2] != (node.name, node.type):
            raise CodegenError(f"symbol identity {node.symbol_id.value} has inconsistent metadata")
        return
    if isinstance(node, IRResult):
        if not allow_result:
            raise CodegenError("postcondition result used outside an ensures clause")
        return
    if isinstance(node, IRUnary):
        _validate_expression(node.operand, symbols, allow_result=allow_result)
        return
    if isinstance(node, IRBinary):
        _validate_expression(node.left, symbols, allow_result=allow_result)
        _validate_expression(node.right, symbols, allow_result=allow_result)
        return
    raise CodegenError(f"unsupported IR expression: {type(node).__name__}")


def _validate_function(function: IRFunction) -> dict[SymbolId, _SymbolInfo]:
    symbols = _declarations(function)
    for expression in function.requires:
        _validate_expression(expression, symbols)
    for expression in function.ensures:
        _validate_expression(expression, symbols, allow_result=True)

    def visit(nodes: tuple[IRStatement, ...]) -> None:
        for node in nodes:
            if isinstance(node, IRBinding):
                _validate_expression(node.value, symbols)
            elif isinstance(node, IRAssignment):
                declaration = symbols.get(node.symbol_id)
                if declaration is None:
                    raise CodegenError(
                        f"assignment to undeclared symbol identity {node.symbol_id.value}"
                    )
                if declaration[:2] != (node.name, node.type):
                    raise CodegenError(
                        f"assignment has inconsistent metadata for symbol {node.symbol_id.value}"
                    )
                if not declaration[2]:
                    raise CodegenError(
                        f"assignment targets immutable symbol identity {node.symbol_id.value}"
                    )
                _validate_expression(node.value, symbols)
            elif isinstance(node, IRReturn):
                _validate_expression(node.value, symbols)
            elif isinstance(node, IRAssert):
                _validate_expression(node.condition, symbols)
            elif isinstance(node, IRIf):
                _validate_expression(node.condition, symbols)
                visit(node.then_body)
                visit(node.else_body)
            elif isinstance(node, IRWhile):
                _validate_expression(node.condition, symbols)
                for invariant in node.invariants:
                    _validate_expression(invariant, symbols)
                visit(node.body)
            else:
                raise CodegenError(f"unsupported IR statement: {type(node).__name__}")

    visit(function.body)
    return symbols


class _Emitter:
    def __init__(self, functions: tuple[IRFunction, ...]) -> None:
        self.lines: list[str] = []
        self.source_map: list[SourceMapEntry] = []
        self.function_names = self._allocate_function_names(functions)
        self.symbol_names: dict[SymbolId, str] = {}

    @staticmethod
    def _allocate_function_names(functions: tuple[IRFunction, ...]) -> dict[str, str]:
        source_names = [function.name for function in functions]
        for name in source_names:
            if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name) is None:
                raise CodegenError(
                    f"invalid Verity function identifier reached Python code generation: {name!r}"
                )
        if len(source_names) != len(set(source_names)):
            raise CodegenError("duplicate function names reached Python code generation")

        reserved = set(source_names)
        allocated: set[str] = set()
        result: dict[str, str] = {}
        for name in source_names:
            if (
                name.isidentifier()
                and not keyword.iskeyword(name)
                and not name.startswith("__verity_fn_")
            ):
                candidate = name
            else:
                candidate = f"__verity_fn_{name.encode('utf-8').hex()}"
                while candidate in reserved or candidate in allocated:
                    candidate += "_"
            if candidate in allocated:
                raise CodegenError(f"could not allocate a unique Python name for '{name}'")
            allocated.add(candidate)
            result[name] = candidate
        return result

    def emit(self, text: str, depth: int, span: SourceSpan | None = None) -> None:
        self.lines.append(f"{'    ' * depth}{text}")
        if span is not None:
            self.source_map.append(SourceMapEntry(len(self.lines), span))

    @staticmethod
    def _symbol_name(symbol_id: SymbolId) -> str:
        return f"__verity_symbol_{symbol_id.value}"

    def expression(self, node: IRExpression, *, postcondition: bool = False) -> str:
        if isinstance(node, IRLiteral):
            if isinstance(node.value, bool):
                return "True" if node.value else "False"
            if isinstance(node.value, str):
                return repr(node.value)
            return str(node.value)
        if isinstance(node, IRVariable):
            try:
                return self.symbol_names[node.symbol_id]
            except KeyError as exc:
                raise CodegenError(
                    f"reference to undeclared symbol identity {node.symbol_id.value}"
                ) from exc
        if isinstance(node, IRResult):
            if not postcondition:
                raise CodegenError("postcondition result used outside an ensures clause")
            return "__verity_result"
        if isinstance(node, IRUnary):
            return f"({node.operator} {self.expression(node.operand, postcondition=postcondition)})"
        if isinstance(node, IRBinary):
            left = self.expression(node.left, postcondition=postcondition)
            right = self.expression(node.right, postcondition=postcondition)
            return f"({left} {node.operator} {right})"
        raise CodegenError(f"unsupported IR expression: {type(node).__name__}")

    def condition_check(
        self,
        expression: IRExpression,
        depth: int,
        message: str,
        *,
        postcondition: bool = False,
    ) -> None:
        rendered = self.expression(expression, postcondition=postcondition)
        self.emit(
            f"if not ({rendered}): raise AssertionError({message!r})",
            depth,
            expression.span,
        )

    def statements(
        self,
        nodes: tuple[IRStatement, ...],
        depth: int,
        *,
        ensures: tuple[IRExpression, ...] = (),
    ) -> None:
        for node in nodes:
            if isinstance(node, IRBinding):
                self.emit(
                    f"{self._symbol_name(node.symbol_id)} = {self.expression(node.value)}",
                    depth,
                    node.span,
                )
            elif isinstance(node, IRAssignment):
                self.emit(
                    f"{self._symbol_name(node.symbol_id)} = {self.expression(node.value)}",
                    depth,
                    node.span,
                )
            elif isinstance(node, IRReturn):
                if ensures:
                    self.emit(
                        f"__verity_result = {self.expression(node.value)}",
                        depth,
                        node.span,
                    )
                    for postcondition in ensures:
                        self.condition_check(
                            postcondition,
                            depth,
                            "Verity postcondition failed",
                            postcondition=True,
                        )
                    self.emit("return __verity_result", depth, node.span)
                else:
                    self.emit(f"return {self.expression(node.value)}", depth, node.span)
            elif isinstance(node, IRAssert):
                self.condition_check(node.condition, depth, "Verity assertion failed")
            elif isinstance(node, IRIf):
                self.emit(f"if {self.expression(node.condition)}:", depth, node.span)
                self.statements(node.then_body, depth + 1, ensures=ensures)
                if node.else_body:
                    self.emit("else:", depth, node.span)
                    self.statements(node.else_body, depth + 1, ensures=ensures)
            elif isinstance(node, IRWhile):
                for invariant in node.invariants:
                    self.condition_check(
                        invariant,
                        depth,
                        "Verity loop invariant failed before loop",
                    )
                self.emit(f"while {self.expression(node.condition)}:", depth, node.span)
                self.statements(node.body, depth + 1, ensures=ensures)
                for invariant in node.invariants:
                    self.condition_check(
                        invariant,
                        depth + 1,
                        "Verity loop invariant failed after iteration",
                    )
            else:
                raise CodegenError(f"unsupported IR statement: {type(node).__name__}")

    def function(self, function: IRFunction) -> None:
        symbols = _validate_function(function)
        self.symbol_names = {
            symbol_id: self._symbol_name(symbol_id) for symbol_id in symbols
        }
        parameters = ", ".join(
            self.symbol_names[parameter.symbol_id] for parameter in function.parameters
        )
        python_name = self.function_names[function.name]
        self.emit(f"def {python_name}({parameters}):", 0, function.span)
        for precondition in function.requires:
            self.condition_check(precondition, 1, "Verity precondition failed")
        if not function.body:
            self.emit("pass", 1, function.span)
        else:
            self.statements(function.body, 1, ensures=function.ensures)


def generate_python(module: IRModule) -> GeneratedPython:
    """Generate Python for the explicitly supported typed-IR subset.

    Contracts and invariants become explicit runtime checks. This backend does
    not prove them, and generated Python is not a verified translation.
    """
    if module.schema_version != IR_SCHEMA_VERSION:
        raise CodegenError(
            f"unsupported IR schema {module.schema_version!r}; expected {IR_SCHEMA_VERSION!r}"
        )
    if re.fullmatch(
        r"[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*",
        module.name,
    ) is None:
        raise CodegenError(
            f"invalid Verity module name reached Python code generation: {module.name!r}"
        )
    module_symbol_ids: set[SymbolId] = set()
    for function in module.functions:
        function_symbol_ids = set(_declarations(function))
        if module_symbol_ids.intersection(function_symbol_ids):
            raise CodegenError("symbol identities must be unique across the module")
        module_symbol_ids.update(function_symbol_ids)

    emitter = _Emitter(module.functions)
    emitter.emit("# Generated by Verity; runtime checks are not formal proofs.", 0)
    emitter.emit(f"# Source module: {module.name!r}", 0)
    emitter.emit("", 0)
    for index, function in enumerate(module.functions):
        if index:
            emitter.emit("", 0)
        emitter.function(function)
    code = "\n".join(emitter.lines) + "\n"
    try:
        compile(code, f"<verity:{module.name}>", "exec")
    except SyntaxError as exc:
        raise CodegenError(f"backend produced invalid Python: {exc}") from exc
    manifest = {
        "compiler": f"verity {__version__}",
        "backend": "python-source",
        "ir_schema": IR_SCHEMA_VERSION,
        "source_module": module.name,
        "contract_mode": "runtime-checks",
        "verification_status": "UNVERIFIED",
    }
    return GeneratedPython(code, tuple(emitter.source_map), manifest)


def source_map_json(generated: GeneratedPython) -> str:
    """Serialize the generated-line to Verity-source mapping."""
    payload = [
        {
            "generated_line": entry.generated_line,
            "source": {
                "start_line": entry.source_span.start_line,
                "start_column": entry.source_span.start_column,
                "end_line": entry.source_span.end_line,
                "end_column": entry.source_span.end_column,
                "start_offset": entry.source_span.start_offset,
                "end_offset": entry.source_span.end_offset,
            },
        }
        for entry in generated.source_map
    ]
    return json.dumps(payload, indent=2) + "\n"
