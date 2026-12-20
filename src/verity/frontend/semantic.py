"""First static-semantics pass for Verity's core language."""

from __future__ import annotations

import ast as python_ast
from dataclasses import dataclass
from enum import Enum

from verity.frontend.ast import ASTNode, SourceSpan


class VerityType(str, Enum):
    INT = "Int"
    BOOL = "Bool"
    STRING = "String"


@dataclass(frozen=True, slots=True)
class SemanticDiagnostic:
    code: str
    message: str
    span: SourceSpan

    def format(self, filename: str = "<string>") -> str:
        return (
            f"{filename}:{self.span.start_line}:{self.span.start_column}: "
            f"{self.code}: {self.message}"
        )


@dataclass(frozen=True, slots=True)
class SemanticResult:
    diagnostics: tuple[SemanticDiagnostic, ...]

    @property
    def ok(self) -> bool:
        return not self.diagnostics


@dataclass(frozen=True, slots=True)
class _Binding:
    type: VerityType
    mutable: bool
    span: SourceSpan


_TYPE_RULES = {
    "int_type": VerityType.INT,
    "bool_type": VerityType.BOOL,
    "string_type": VerityType.STRING,
}


class _Analyzer:
    def __init__(self) -> None:
        self.diagnostics: list[SemanticDiagnostic] = []
        self.scopes: list[dict[str, _Binding]] = []
        self.return_type: VerityType | None = None

    def error(self, code: str, message: str, node: ASTNode) -> None:
        self.diagnostics.append(SemanticDiagnostic(code, message, node.span))

    def lookup(self, name: str, node: ASTNode) -> _Binding | None:
        for scope in reversed(self.scopes):
            if name in scope:
                return scope[name]
        self.error("V1001", f"undefined name '{name}'", node)
        return None

    def declare(self, name_node: ASTNode, value_type: VerityType, mutable: bool) -> None:
        scope = self.scopes[-1]
        name = name_node.value or ""
        if name in scope:
            self.error("V1002", f"name '{name}' is already declared in this scope", name_node)
            return
        scope[name] = _Binding(value_type, mutable, name_node.span)

    def _type_from_node(self, node: ASTNode) -> VerityType | None:
        if node.kind == "type_name" and node.children:
            return _TYPE_RULES.get(node.children[0].kind)
        return _TYPE_RULES.get(node.kind)

    def _expect(self, actual: VerityType | None, expected: VerityType, node: ASTNode, context: str) -> None:
        if actual is not None and actual != expected:
            self.error("V1003", f"{context} requires {expected.value}, got {actual.value}", node)

    def expression(self, node: ASTNode) -> VerityType | None:
        kind = node.kind
        if kind == "integer":
            return VerityType.INT
        if kind == "string":
            return VerityType.STRING
        if kind in {"true", "false"}:
            return VerityType.BOOL
        if kind == "name":
            token = node.children[0] if node.children else node
            binding = self.lookup(token.value or "", token)
            return binding.type if binding else None
        if kind in {"add", "subtract", "multiply", "floor_divide", "modulo"}:
            for child in node.children:
                self._expect(self.expression(child), VerityType.INT, child, "arithmetic")
            return VerityType.INT
        if kind == "negate":
            if node.children:
                self._expect(self.expression(node.children[0]), VerityType.INT, node.children[0], "unary '-'")
            return VerityType.INT
        if kind == "logical_not":
            if node.children:
                self._expect(self.expression(node.children[0]), VerityType.BOOL, node.children[0], "'not'")
            return VerityType.BOOL
        if kind in {"and_op", "or_op"}:
            for child in node.children:
                self._expect(self.expression(child), VerityType.BOOL, child, "boolean operator")
            return VerityType.BOOL
        if kind == "compare":
            if len(node.children) != 3:
                return None
            left, operator, right = node.children
            left_type = self.expression(left)
            right_type = self.expression(right)
            op = operator.value or ""
            if left_type is not None and right_type is not None and left_type != right_type:
                self.error("V1004", "comparison operands must have the same type", node)
            elif op in {"<", "<=", ">", ">="} and left_type not in {None, VerityType.INT, VerityType.STRING}:
                self.error("V1005", "ordered comparisons require Int or String operands", node)
            return VerityType.BOOL
        return None

    def statement(self, node: ASTNode) -> bool:
        """Analyze a statement; return whether it always returns."""
        kind = node.kind
        if kind in {"let_stmt", "var_stmt"}:
            if len(node.children) >= 3:
                name_node, type_node, value_node = node.children[:3]
                declared = self._type_from_node(type_node)
                actual = self.expression(value_node)
                if declared is not None and actual is not None and declared != actual:
                    self.error(
                        "V1006",
                        f"cannot bind {actual.value} expression to {declared.value} variable",
                        value_node,
                    )
                if declared is not None:
                    self.declare(name_node, declared, kind == "var_stmt")
            return False
        if kind == "assignment":
            if len(node.children) >= 2:
                name_node, value_node = node.children[:2]
                binding = self.lookup(name_node.value or "", name_node)
                actual = self.expression(value_node)
                if binding:
                    if not binding.mutable:
                        self.error("V1007", f"cannot assign to immutable binding '{name_node.value}'", name_node)
                    if actual is not None and actual != binding.type:
                        self.error(
                            "V1008",
                            f"assignment has type {actual.value}; '{name_node.value}' has type {binding.type.value}",
                            value_node,
                        )
            return False
        if kind == "return_stmt":
            actual = self.expression(node.children[0]) if node.children else None
            if actual is None:
                self.error("V1009", "return requires a value in the current language version", node)
            elif self.return_type is not None and actual != self.return_type:
                self.error(
                    "V1010",
                    f"return type is {actual.value}; function declares {self.return_type.value}",
                    node,
                )
            return True
        if kind == "assert_stmt":
            if node.children:
                self._expect(self.expression(node.children[0]), VerityType.BOOL, node.children[0], "assert")
            return False
        if kind == "if_stmt":
            if not node.children:
                return False
            self._expect(self.expression(node.children[0]), VerityType.BOOL, node.children[0], "if condition")
            # The parser currently preserves the then/else suites as a flat list.
            # Return analysis is conservative until else suites have an explicit AST node.
            for child in node.children[1:]:
                self.statement(child)
            return False
        if kind == "while_stmt":
            if node.children:
                self._expect(self.expression(node.children[0]), VerityType.BOOL, node.children[0], "while condition")
                for child in node.children[1:]:
                    if child.kind == "invariant_clause":
                        if child.children:
                            self._expect(self.expression(child.children[0]), VerityType.BOOL, child, "loop invariant")
                    else:
                        self.statement(child)
            return False
        return False

    def function(self, node: ASTNode) -> None:
        if not node.children:
            return
        self.scopes = [{}]
        name_node = node.children[0]
        body_start = 1
        parameters = next((child for child in node.children if child.kind == "parameters"), None)
        return_type_node = next(
            (child for child in node.children if child.kind == "type_name"),
            None,
        )
        self.return_type = self._type_from_node(return_type_node) if return_type_node else None

        if parameters:
            for parameter in parameters.children:
                if parameter.kind != "parameter" or len(parameter.children) < 2:
                    continue
                parameter_name, parameter_type_node = parameter.children[:2]
                parameter_type = self._type_from_node(parameter_type_node)
                if parameter_type:
                    self.declare(parameter_name, parameter_type, False)

        for index, child in enumerate(node.children):
            if child.kind == "type_name":
                body_start = index + 1
                break

        # Contract expressions see parameters and the special result value only
        # in postconditions. Requires/ensures are checked as Boolean expressions.
        for child in node.children[body_start:]:
            if child.kind == "contract_clause" and child.children:
                self._expect(self.expression(child.children[0]), VerityType.BOOL, child, "contract")
        body = [
            child for child in node.children[body_start:]
            if child.kind != "contract_clause"
        ]
        definitely_returns = False
        for statement in body:
            if definitely_returns:
                self.error("V1011", "unreachable statement after unconditional return", statement)
                continue
            definitely_returns = self.statement(statement)
        if not definitely_returns:
            self.error("V1012", f"function '{name_node.value}' may finish without returning a value", node)
        self.scopes = []
        self.return_type = None

    def run(self, root: ASTNode) -> SemanticResult:
        if root.kind != "start":
            self.error("V1013", "expected a module as the compilation unit", root)
            return SemanticResult(tuple(self.diagnostics))
        module_count = sum(child.kind == "module_decl" for child in root.children)
        if module_count != 1:
            self.error("V1014", "a source file must contain exactly one module declaration", root)
        for child in root.children:
            if child.kind == "function_decl":
                self.function(child)
        return SemanticResult(tuple(self.diagnostics))


def analyze_ast(root: ASTNode) -> SemanticResult:
    """Perform name resolution and basic static type checking on a parsed AST."""
    return _Analyzer().run(root)
