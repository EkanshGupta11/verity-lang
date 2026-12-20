"""First static-semantics pass for Verity's core language."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from verity.frontend.ast import (
    ASTNode,
    AssignmentStatement,
    AssertStatement,
    BinaryExpression,
    BooleanLiteral,
    ComparisonExpression,
    Expression,
    FunctionDeclaration,
    IfStatement,
    IntegerLiteral,
    LetStatement,
    NameExpression,
    ReturnStatement,
    SourceSpan,
    StringLiteral,
    UnaryExpression,
    WhileStatement,
    module_from_ast,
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
_VALUE_TYPES = {
    "Int": VerityType.INT,
    "Bool": VerityType.BOOL,
    "String": VerityType.STRING,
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

    def _lookup_typed(self, name: str, span: SourceSpan) -> _Binding | None:
        for scope in reversed(self.scopes):
            if name in scope:
                return scope[name]
        self.diagnostics.append(
            SemanticDiagnostic("V1001", f"undefined name '{name}'", span)
        )
        return None

    def _declare_typed(
        self,
        name: str,
        value_type: VerityType,
        mutable: bool,
        span: SourceSpan,
    ) -> None:
        scope = self.scopes[-1]
        if name in scope:
            self.diagnostics.append(
                SemanticDiagnostic(
                    "V1002",
                    f"name '{name}' is already declared in this scope",
                    span,
                )
            )
            return
        scope[name] = _Binding(value_type, mutable)

    def suite(self, statements: tuple) -> bool:
        returns = False
        for statement in statements:
            if returns:
                self.diagnostics.append(
                    SemanticDiagnostic(
                        "V1011",
                        "unreachable statement after unconditional return",
                        statement.span,
                    )
                )
                continue
            returns = self.statement(statement)
        return returns

    def statement(self, statement) -> bool:
        if isinstance(statement, LetStatement):
            declared = _VALUE_TYPES[statement.type_name]
            actual = self._typed_expression(statement.value)
            if actual is not None and declared != actual:
                self.diagnostics.append(
                    SemanticDiagnostic(
                        "V1006",
                        f"cannot bind {actual.value} expression to {declared.value} variable",
                        statement.value.span,
                    )
                )
            self._declare_typed(
                statement.name, declared, statement.mutable, statement.span
            )
            return False
        if isinstance(statement, AssignmentStatement):
            binding = self._lookup_typed(statement.name, statement.span)
            actual = self._typed_expression(statement.value)
            if binding is not None:
                if not binding.mutable:
                    self.diagnostics.append(
                        SemanticDiagnostic(
                            "V1007",
                            f"cannot assign to immutable binding '{statement.name}'",
                            statement.span,
                        )
                    )
                if actual is not None and actual != binding.type:
                    self.diagnostics.append(
                        SemanticDiagnostic(
                            "V1008",
                            f"assignment has type {actual.value}; '{statement.name}' has type {binding.type.value}",
                            statement.value.span,
                        )
                    )
            return False
        if isinstance(statement, ReturnStatement):
            if statement.value is None:
                self.diagnostics.append(
                    SemanticDiagnostic(
                        "V1009",
                        "return requires a value in the current language version",
                        statement.span,
                    )
                )
                return True
            actual = self._typed_expression(statement.value)
            if actual is not None and self.return_type is not None and actual != self.return_type:
                self.diagnostics.append(
                    SemanticDiagnostic(
                        "V1010",
                        f"return type is {actual.value}; function declares {self.return_type.value}",
                        statement.span,
                    )
                )
            return True
        if isinstance(statement, AssertStatement):
            self.expect_at(
                self._typed_expression(statement.condition),
                VerityType.BOOL,
                statement.condition.span,
                "assert",
            )
            return False
        if isinstance(statement, IfStatement):
            self.expect_at(
                self._typed_expression(statement.condition),
                VerityType.BOOL,
                statement.condition.span,
                "if condition",
            )
            self.scopes.append({})
            then_returns = self.suite(statement.then_body)
            self.scopes.pop()
            if not statement.else_body:
                return False
            self.scopes.append({})
            else_returns = self.suite(statement.else_body)
            self.scopes.pop()
            return then_returns and else_returns
        if isinstance(statement, WhileStatement):
            self.expect_at(
                self._typed_expression(statement.condition),
                VerityType.BOOL,
                statement.condition.span,
                "while condition",
            )
            self.scopes.append({})
            for invariant in statement.invariants:
                self.expect_at(
                    self._typed_expression(invariant),
                    VerityType.BOOL,
                    invariant.span,
                    "loop invariant",
                )
            self.suite(statement.body)
            self.scopes.pop()
            return False
        return False

    def function(self, function: FunctionDeclaration) -> None:
        self.scopes = [{}]
        self.return_type = _VALUE_TYPES[function.return_type]
        for parameter in function.parameters:
            self._declare_typed(
                parameter.name,
                _VALUE_TYPES[parameter.type_name],
                False,
                parameter.span,
            )
        for clause in function.requires:
            self.expect_at(
                self._typed_expression(clause),
                VerityType.BOOL,
                clause.span,
                "requires clause",
            )
        for clause in function.ensures:
            self.scopes.append({"result": _Binding(self.return_type, False)})
            self.expect_at(
                self._typed_expression(clause),
                VerityType.BOOL,
                clause.span,
                "ensures clause",
            )
            self.scopes.pop()

        if not self.suite(function.body):
            self.diagnostics.append(
                SemanticDiagnostic(
                    "V1012",
                    f"function '{function.name}' may finish without returning a value",
                    function.span,
                )
            )
        self.scopes = []
        self.return_type = None

    def _validate_module_namespace(self, module) -> None:
        bindings: dict[str, str] = {}
        for function in module.declarations:
            previous = bindings.get(function.name)
            if previous is not None:
                self.diagnostics.append(
                    SemanticDiagnostic(
                        "V1015" if previous == "function" else "V1017",
                        f"function '{function.name}' is already declared"
                        if previous == "function"
                        else f"module-level name '{function.name}' conflicts with an existing {previous}",
                        function.span,
                    )
                )
            else:
                bindings[function.name] = "function"

        for imported in module.imports:
            name = imported.alias or imported.module_path[-1]
            previous = bindings.get(name)
            if previous is not None:
                self.diagnostics.append(
                    SemanticDiagnostic(
                        "V1017",
                        f"module-level name '{name}' conflicts with an existing {previous}",
                        imported.span,
                    )
                )
            else:
                bindings[name] = "import"

    def run(self, root: ASTNode) -> SemanticResult:
        if root.kind != "start":
            self.error("V1013", "expected a module as the compilation unit", root)
            return SemanticResult(tuple(self.diagnostics))
        module_count = sum(child.kind == "module_decl" for child in root.children)
        if module_count != 1:
            self.error("V1014", "a source file must contain exactly one module declaration", root)
            return SemanticResult(tuple(self.diagnostics))

        module = module_from_ast(root)
        self._validate_module_namespace(module)
        for imported in module.imports:
            self.diagnostics.append(
                SemanticDiagnostic(
                    "V1016",
                    "imports are parsed but not yet resolved by the analyzer",
                    imported.span,
                )
            )
        for function in module.declarations:
            self.function(function)
        return SemanticResult(tuple(self.diagnostics))


def analyze_ast(root: ASTNode) -> SemanticResult:
    """Perform name resolution and basic static type checking on a parsed AST."""
    return _Analyzer().run(root)
