"""First static-semantics pass for Verity's core language."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from verity.frontend.ast import (
    ASTNode,
    BinaryExpression,
    BooleanLiteral,
    ComparisonExpression,
    Expression,
    IntegerLiteral,
    NameExpression,
    SourceSpan,
    StringLiteral,
    UnaryExpression,
    expression_from_ast,
)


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
        scope[name] = _Binding(value_type, mutable)

    def type_from_node(self, node: ASTNode) -> VerityType | None:
        if node.kind == "type_name" and node.children:
            return _TYPE_RULES.get(node.children[0].kind)
        return _TYPE_RULES.get(node.kind)

    def expect(self, actual: VerityType | None, expected: VerityType, node: ASTNode, context: str) -> None:
        if actual is not None and actual != expected:
            self.error("V1003", f"{context} requires {expected.value}, got {actual.value}", node)

    def expect_at(
        self,
        actual: VerityType | None,
        expected: VerityType,
        span: SourceSpan,
        context: str,
    ) -> None:
        if actual is not None and actual != expected:
            self.diagnostics.append(
                SemanticDiagnostic(
                    "V1003",
                    f"{context} requires {expected.value}, got {actual.value}",
                    span,
                )
            )

    def _typed_expression(self, expression: Expression) -> VerityType | None:
        if isinstance(expression, IntegerLiteral):
            return VerityType.INT
        if isinstance(expression, StringLiteral):
            return VerityType.STRING
        if isinstance(expression, BooleanLiteral):
            return VerityType.BOOL
        if isinstance(expression, NameExpression):
            for scope in reversed(self.scopes):
                binding = scope.get(expression.name)
                if binding is not None:
                    return binding.type
            self.diagnostics.append(
                SemanticDiagnostic(
                    "V1001",
                    f"undefined name '{expression.name}'",
                    expression.span,
                )
            )
            return None
        if isinstance(expression, UnaryExpression):
            operand_type = self._typed_expression(expression.operand)
            expected = VerityType.BOOL if expression.operator == "not" else VerityType.INT
            context = "'not'" if expression.operator == "not" else "unary '-'"
            self.expect_at(operand_type, expected, expression.operand.span, context)
            return expected
        if isinstance(expression, BinaryExpression):
            expected = (
                VerityType.BOOL
                if expression.operator in {"and", "or"}
                else VerityType.INT
            )
            context = "boolean operator" if expected == VerityType.BOOL else "arithmetic"
            self.expect_at(
                self._typed_expression(expression.left),
                expected,
                expression.left.span,
                context,
            )
            self.expect_at(
                self._typed_expression(expression.right),
                expected,
                expression.right.span,
                context,
            )
            return expected
        if isinstance(expression, ComparisonExpression):
            left_type = self._typed_expression(expression.left)
            right_type = self._typed_expression(expression.right)
            if left_type is not None and right_type is not None and left_type != right_type:
                self.diagnostics.append(
                    SemanticDiagnostic(
                        "V1004",
                        "comparison operands must have the same type",
                        expression.span,
                    )
                )
            elif (
                expression.operator in {"<", "<=", ">", ">="}
                and left_type not in {None, VerityType.INT, VerityType.STRING}
            ):
                self.diagnostics.append(
                    SemanticDiagnostic(
                        "V1005",
                        "ordered comparisons require Int or String operands",
                        expression.span,
                    )
                )
            return VerityType.BOOL
        return None

    def expression(self, node: ASTNode) -> VerityType | None:
        try:
            typed = expression_from_ast(node)
        except ValueError as exc:
            self.error("V1018", str(exc), node)
            return None
        return self._typed_expression(typed)

    def suite(self, statements: tuple[ASTNode, ...] | list[ASTNode]) -> bool:
        returns = False
        for statement in statements:
            if returns:
                self.error("V1011", "unreachable statement after unconditional return", statement)
                continue
            returns = self.statement(statement)
        return returns

    def statement(self, node: ASTNode) -> bool:
        kind = node.kind
        if kind in {"let_stmt", "var_stmt"} and len(node.children) >= 3:
            name_node, type_node, value_node = node.children[:3]
            declared = self.type_from_node(type_node)
            actual = self.expression(value_node)
            if declared is not None and actual is not None and declared != actual:
                self.error("V1006", f"cannot bind {actual.value} expression to {declared.value} variable", value_node)
            if declared is not None:
                self.declare(name_node, declared, kind == "var_stmt")
            return False
        if kind == "assignment" and len(node.children) >= 2:
            name_node, value_node = node.children[:2]
            binding = self.lookup(name_node.value or "", name_node)
            actual = self.expression(value_node)
            if binding:
                if not binding.mutable:
                    self.error("V1007", f"cannot assign to immutable binding '{name_node.value}'", name_node)
                if actual is not None and actual != binding.type:
                    self.error("V1008", f"assignment has type {actual.value}; '{name_node.value}' has type {binding.type.value}", value_node)
            return False
        if kind == "return_stmt":
            if not node.children:
                self.error("V1009", "return requires a value in the current language version", node)
                return True
            actual = self.expression(node.children[0])
            if actual is not None and self.return_type is not None and actual != self.return_type:
                self.error("V1010", f"return type is {actual.value}; function declares {self.return_type.value}", node)
            return True
        if kind == "assert_stmt":
            if node.children:
                self.expect(self.expression(node.children[0]), VerityType.BOOL, node.children[0], "assert")
            return False
        if kind == "if_stmt" and node.children:
            condition = node.children[0]
            self.expect(self.expression(condition), VerityType.BOOL, condition, "if condition")
            else_node = next((child for child in node.children[1:] if child.kind == "else_clause"), None)
            then_nodes = tuple(child for child in node.children[1:] if child.kind != "else_clause")
            self.scopes.append({})
            then_returns = self.suite(then_nodes)
            self.scopes.pop()
            if else_node is None:
                return False
            self.scopes.append({})
            else_returns = self.suite(else_node.children)
            self.scopes.pop()
            return then_returns and else_returns
        if kind == "while_stmt" and node.children:
            condition = node.children[0]
            self.expect(self.expression(condition), VerityType.BOOL, condition, "while condition")
            self.scopes.append({})
            loop_statements = []
            for child in node.children[1:]:
                if child.kind == "invariant_clause" and child.children:
                    self.expect(self.expression(child.children[0]), VerityType.BOOL, child, "loop invariant")
                elif child.kind != "invariant_clause":
                    loop_statements.append(child)
            self.suite(loop_statements)
            self.scopes.pop()
            return False
        return False

    def function(self, node: ASTNode) -> None:
        if not node.children:
            return
        self.scopes = [{}]
        name_node = node.children[0]
        parameters = next((child for child in node.children if child.kind == "parameters"), None)
        return_type_node = next((child for child in node.children if child.kind == "type_name" or child.kind in _TYPE_RULES), None)
        self.return_type = self.type_from_node(return_type_node) if return_type_node else None

        if parameters:
            for parameter in parameters.children:
                if parameter.kind == "parameter" and len(parameter.children) >= 2:
                    parameter_name, parameter_type_node = parameter.children[:2]
                    parameter_type = self.type_from_node(parameter_type_node)
                    if parameter_type:
                        self.declare(parameter_name, parameter_type, False)

        body_start = next(
            (index + 1 for index, child in enumerate(node.children) if child.kind == "type_name" or child.kind in _TYPE_RULES),
            1,
        )
        body_nodes = node.children[body_start:]
        for clause in (child for child in body_nodes if child.kind == "requires_clause"):
            if clause.children:
                self.expect(self.expression(clause.children[0]), VerityType.BOOL, clause, "requires clause")
        for clause in (child for child in body_nodes if child.kind == "ensures_clause"):
            if clause.children:
                self.scopes.append({"result": _Binding(self.return_type or VerityType.INT, False)})
                self.expect(self.expression(clause.children[0]), VerityType.BOOL, clause, "ensures clause")
                self.scopes.pop()

        statements = tuple(
            child for child in body_nodes
            if child.kind not in {"requires_clause", "ensures_clause"}
        )
        if not self.suite(statements):
            self.error("V1012", f"function '{name_node.value}' may finish without returning a value", node)
        self.scopes = []
        self.return_type = None

    @staticmethod
    def _import_binding(import_node: ASTNode) -> tuple[str, ASTNode] | None:
        path_node = next(
            (child for child in import_node.children if child.kind == "qualified_name"),
            None,
        )
        if path_node is None:
            return None
        path_parts = [
            child for child in path_node.children
            if child.kind == "token:NAME" and child.value is not None
        ]
        if not path_parts:
            return None
        alias_node = next(
            (child for child in import_node.children if child.kind == "token:NAME"),
            None,
        )
        if alias_node is not None:
            return alias_node.value or "", alias_node
        final_part = path_parts[-1]
        return final_part.value or "", final_part

    def _validate_module_namespace(self, root: ASTNode) -> None:
        bindings: dict[str, tuple[str, ASTNode]] = {}
        for child in root.children:
            if child.kind == "function_decl" and child.children:
                name_node = child.children[0]
                name = name_node.value or ""
                kind = "function"
                binding_node = name_node
            elif child.kind == "import_decl":
                imported = self._import_binding(child)
                if imported is None:
                    continue
                name, binding_node = imported
                kind = "import"
            else:
                continue

            previous = bindings.get(name)
            if previous is not None:
                previous_kind, _ = previous
                if kind == "function" and previous_kind == "function":
                    self.error("V1015", f"function '{name}' is already declared", binding_node)
                else:
                    self.error(
                        "V1017",
                        f"module-level name '{name}' conflicts with an existing {previous_kind}",
                        binding_node,
                    )
            else:
                bindings[name] = (kind, binding_node)

    def run(self, root: ASTNode) -> SemanticResult:
        if root.kind != "start":
            self.error("V1013", "expected a module as the compilation unit", root)
            return SemanticResult(tuple(self.diagnostics))
        module_count = sum(child.kind == "module_decl" for child in root.children)
        if module_count != 1:
            self.error("V1014", "a source file must contain exactly one module declaration", root)
        self._validate_module_namespace(root)
        for child in root.children:
            if child.kind == "import_decl":
                self.error("V1016", "imports are parsed but not yet resolved by the analyzer", child)
                continue
            if child.kind == "function_decl" and child.children:
                self.function(child)
        return SemanticResult(tuple(self.diagnostics))


def analyze_ast(root: ASTNode) -> SemanticResult:
    """Perform name resolution and basic static type checking on a parsed AST."""
    return _Analyzer().run(root)
