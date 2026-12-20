"""Lower the validated source AST into Verity's typed core IR v0.2."""

from __future__ import annotations

import ast as python_ast
from dataclasses import dataclass

from verity.frontend.ast import ASTNode
from verity.frontend.semantic import VerityType, analyze_ast
from verity.ir import (
    IRAssert,
    IRAssignment,
    IRBinary,
    IRBinding,
    IRExpression,
    IRFunction,
    IRIf,
    IRLiteral,
    IRModule,
    IRParameter,
    IRResult,
    IRReturn,
    IRStatement,
    IRUnary,
    IRVariable,
    IRWhile,
    SymbolId,
)


class IRLoweringError(ValueError):
    """Raised when a source tree cannot be represented by the typed core IR."""


@dataclass(frozen=True, slots=True)
class _Binding:
    type: VerityType
    mutable: bool
    symbol_id: SymbolId | None


_TYPE_RULES = {
    "int_type": VerityType.INT,
    "bool_type": VerityType.BOOL,
    "string_type": VerityType.STRING,
}

_BINARY_OPERATORS = {
    "add": "+",
    "subtract": "-",
    "multiply": "*",
    "floor_divide": "//",
    "modulo": "%",
    "and_op": "and",
    "or_op": "or",
}


def _declared_type(node: ASTNode) -> VerityType:
    if node.kind == "type_name" and node.children:
        node = node.children[0]
    try:
        return _TYPE_RULES[node.kind]
    except KeyError as exc:
        raise IRLoweringError(f"unsupported type node: {node.kind}") from exc


class _Lowerer:
    def __init__(self) -> None:
        self.scopes: list[dict[str, _Binding]] = []
        self._next_symbol_id = 0

    def _new_symbol(self) -> SymbolId:
        symbol = SymbolId(self._next_symbol_id)
        self._next_symbol_id += 1
        return symbol

    def _lookup(self, name: str) -> _Binding:
        for scope in reversed(self.scopes):
            if name in scope:
                return scope[name]
        raise IRLoweringError(f"internal error: unresolved name '{name}' reached IR lowering")

    def _expression(self, node: ASTNode) -> IRExpression:
        kind = node.kind
        if kind == "integer":
            value = int(node.children[0].value or "0")
            return IRLiteral(value, VerityType.INT, node.span)
        if kind == "string":
            value = python_ast.literal_eval(node.children[0].value or '""')
            return IRLiteral(value, VerityType.STRING, node.span)
        if kind == "true":
            return IRLiteral(True, VerityType.BOOL, node.span)
        if kind == "false":
            return IRLiteral(False, VerityType.BOOL, node.span)
        if kind == "name":
            name = node.children[0].value or ""
            binding = self._lookup(name)
            if binding.symbol_id is None:
                return IRResult(binding.type, node.span)
            return IRVariable(binding.symbol_id, name, binding.type, node.span)
        if kind in {"negate", "logical_not"}:
            operand = self._expression(node.children[0])
            operator = "-" if kind == "negate" else "not"
            result_type = VerityType.INT if kind == "negate" else VerityType.BOOL
            return IRUnary(operator, operand, result_type, node.span)
        if kind in _BINARY_OPERATORS:
            left = self._expression(node.children[0])
            right = self._expression(node.children[1])
            result_type = (
                VerityType.BOOL if kind in {"and_op", "or_op"} else VerityType.INT
            )
            return IRBinary(_BINARY_OPERATORS[kind], left, right, result_type, node.span)
        if kind == "compare":
            left = self._expression(node.children[0])
            operator = node.children[1].value or ""
            right = self._expression(node.children[2])
            return IRBinary(operator, left, right, VerityType.BOOL, node.span)
        raise IRLoweringError(f"unsupported expression node: {kind}")

    def _suite(self, nodes: tuple[ASTNode, ...]) -> tuple[IRStatement, ...]:
        return tuple(self._statement(node) for node in nodes)

    def _statement(self, node: ASTNode) -> IRStatement:
        kind = node.kind
        if kind in {"let_stmt", "var_stmt"}:
            name_node, type_node, value_node = node.children[:3]
            name = name_node.value or ""
            declared = _declared_type(type_node)
            value = self._expression(value_node)
            mutable = kind == "var_stmt"
            symbol_id = self._new_symbol()
            self.scopes[-1][name] = _Binding(declared, mutable, symbol_id)
            return IRBinding(symbol_id, name, declared, mutable, value, node.span)
        if kind == "assignment":
            name_node, value_node = node.children[:2]
            name = name_node.value or ""
            binding = self._lookup(name)
            if binding.symbol_id is None:
                raise IRLoweringError("internal error: assignment resolved to the postcondition result")
            value = self._expression(value_node)
            return IRAssignment(binding.symbol_id, name, binding.type, value, node.span)
        if kind == "return_stmt":
            return IRReturn(self._expression(node.children[0]), node.span)
        if kind == "assert_stmt":
            return IRAssert(self._expression(node.children[0]), node.span)
        if kind == "if_stmt":
            condition = self._expression(node.children[0])
            else_node = next(
                (child for child in node.children[1:] if child.kind == "else_clause"),
                None,
            )
            then_nodes = tuple(
                child for child in node.children[1:] if child.kind != "else_clause"
            )
            self.scopes.append({})
            then_body = self._suite(then_nodes)
            self.scopes.pop()
            self.scopes.append({})
            else_body = self._suite(else_node.children) if else_node else ()
            self.scopes.pop()
            return IRIf(condition, then_body, else_body, node.span)
        if kind == "while_stmt":
            condition = self._expression(node.children[0])
            invariants = tuple(
                self._expression(child.children[0])
                for child in node.children[1:]
                if child.kind == "invariant_clause"
            )
            body_nodes = tuple(
                child for child in node.children[1:] if child.kind != "invariant_clause"
            )
            self.scopes.append({})
            body = self._suite(body_nodes)
            self.scopes.pop()
            return IRWhile(condition, invariants, body, node.span)
        raise IRLoweringError(f"unsupported statement node: {kind}")

    def _function(self, node: ASTNode) -> IRFunction:
        name = node.children[0].value or ""
        parameters_node = next(
            (child for child in node.children if child.kind == "parameters"),
            None,
        )
        return_type_node = next(
            (
                child for child in node.children
                if child.kind == "type_name" or child.kind in _TYPE_RULES
            ),
            None,
        )
        if return_type_node is None:
            raise IRLoweringError(f"function '{name}' has no return type")
        return_type = _declared_type(return_type_node)

        self.scopes = [{}]
        parameters: list[IRParameter] = []
        if parameters_node:
            for parameter in parameters_node.children:
                parameter_name, parameter_type_node = parameter.children[:2]
                parameter_name_value = parameter_name.value or ""
                parameter_type = _declared_type(parameter_type_node)
                symbol_id = self._new_symbol()
                parameters.append(
                    IRParameter(symbol_id, parameter_name_value, parameter_type, parameter.span)
                )
                self.scopes[-1][parameter_name_value] = _Binding(
                    parameter_type, False, symbol_id
                )

        body_start = next(
            index + 1
            for index, child in enumerate(node.children)
            if child is return_type_node
        )
        body_nodes = node.children[body_start:]
        requires: list[IRExpression] = []
        ensures: list[IRExpression] = []
        for clause in body_nodes:
            if clause.kind == "requires_clause" and clause.children:
                requires.append(self._expression(clause.children[0]))
            elif clause.kind == "ensures_clause" and clause.children:
                self.scopes.append(
                    {"result": _Binding(return_type, False, None)}
                )
                ensures.append(self._expression(clause.children[0]))
                self.scopes.pop()

        statements = tuple(
            child for child in body_nodes
            if child.kind not in {"requires_clause", "ensures_clause"}
        )
        body = self._suite(statements)
        self.scopes = []
        return IRFunction(
            name,
            tuple(parameters),
            return_type,
            tuple(requires),
            tuple(ensures),
            body,
            node.span,
        )

    def lower(self, root: ASTNode) -> IRModule:
        module_node = next(
            (child for child in root.children if child.kind == "module_decl"),
            None,
        )
        if module_node is None or not module_node.children:
            raise IRLoweringError("source AST has no module declaration")
        qualified_name = module_node.children[0]
        module_name = ".".join(child.value or "" for child in qualified_name.children)
        functions = tuple(
            self._function(child)
            for child in root.children
            if child.kind == "function_decl"
        )
        return IRModule(module_name, functions, root.span)


def lower_ast(root: ASTNode, *, filename: str = "<string>") -> IRModule:
    """Validate and lower a source AST to typed IR v0.2.

    Lowering is unavailable for programs that fail static analysis. Symbol IDs
    are deterministic for a fixed source traversal and unique within the module.
    """
    result = analyze_ast(root)
    if not result.ok:
        details = "\n".join(item.format(filename) for item in result.diagnostics)
        raise IRLoweringError(f"cannot lower a program with semantic errors:\n{details}")
    return _Lowerer().lower(root)
