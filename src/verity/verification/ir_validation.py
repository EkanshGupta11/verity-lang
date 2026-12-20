"""Verifier-side structural validation for typed IR.

The verifier treats IR as an untrusted boundary: frontend validation is not a
substitute for checking symbol identity, lexical visibility, and type metadata
again before constructing proof obligations.
"""

from __future__ import annotations

from dataclasses import dataclass

from verity.frontend.ast import SourceSpan
from verity.frontend.semantic import VerityType
from verity.ir import (
    IR_SCHEMA_VERSION,
    IRAssert,
    IRAssignment,
    IRBinary,
    IRBinding,
    IRExpression,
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


@dataclass(frozen=True, slots=True)
class IRValidationDiagnostic:
    """A source-located verifier input diagnostic."""

    code: str
    message: str
    span: SourceSpan


@dataclass(frozen=True, slots=True)
class _Symbol:
    name: str
    type: VerityType
    mutable: bool


_BINARY_ARITHMETIC = {"+", "-", "*", "//", "%"}
_BINARY_BOOLEAN = {"and", "or"}
_COMPARISONS = {"==", "!=", "<", "<=", ">", ">="}


def _valid_span(span: SourceSpan) -> bool:
    return (
        span.start_line > 0
        and span.start_column > 0
        and span.end_line > 0
        and span.end_column > 0
        and span.start_offset >= 0
        and span.end_offset >= span.start_offset
    )


class _Validator:
    def __init__(self) -> None:
        self.diagnostics: list[IRValidationDiagnostic] = []
        self.module_symbols: set[SymbolId] = set()
        self.function_names: set[str] = set()

    def error(self, code: str, message: str, span: SourceSpan) -> None:
        self.diagnostics.append(IRValidationDiagnostic(code, message, span))

    def span(self, span: SourceSpan) -> None:
        if not _valid_span(span):
            self.error("V2001", "invalid or reversed source span", span)

    def declare(
        self,
        symbol_id: SymbolId,
        symbol: _Symbol,
        scopes: list[dict[SymbolId, _Symbol]],
        names: set[str],
        span: SourceSpan,
    ) -> None:
        if symbol_id in self.module_symbols:
            self.error("V2002", f"duplicate module symbol identity {symbol_id.value}", span)
            return
        self.module_symbols.add(symbol_id)
        if symbol.name in names:
            self.error("V2003", f"duplicate binding name '{symbol.name}' in lexical scope", span)
            return
        names.add(symbol.name)
        scopes[-1][symbol_id] = symbol

    def expression(
        self,
        node: IRExpression,
        scopes: list[dict[SymbolId, _Symbol]],
        return_type: VerityType,
        *,
        allow_result: bool,
    ) -> VerityType | None:
        self.span(node.span)
        if isinstance(node, IRLiteral):
            actual = (
                VerityType.BOOL if isinstance(node.value, bool)
                else VerityType.INT if isinstance(node.value, int)
                else VerityType.STRING if isinstance(node.value, str)
                else None
            )
            if actual is None or actual != node.type:
                self.error("V2004", "literal value and declared IR type disagree", node.span)
                return None
            return actual
        if isinstance(node, IRVariable):
            symbol = next(
                (scope[node.symbol_id] for scope in reversed(scopes) if node.symbol_id in scope),
                None,
            )
            if symbol is None:
                self.error("V2005", f"reference to non-visible symbol {node.symbol_id.value}", node.span)
                return None
            if symbol.name != node.name or symbol.type != node.type:
                self.error("V2006", "variable reference metadata disagrees with its declaration", node.span)
                return None
            return symbol.type
        if isinstance(node, IRResult):
            if not allow_result:
                self.error("V2007", "'result' is only valid in postconditions", node.span)
            if node.type != return_type:
                self.error("V2008", "'result' type differs from function return type", node.span)
                return None
            return node.type
        if isinstance(node, IRUnary):
            operand = self.expression(
                node.operand, scopes, return_type, allow_result=allow_result
            )
            expected = {"-": (VerityType.INT, VerityType.INT),
                        "not": (VerityType.BOOL, VerityType.BOOL)}.get(node.operator)
            if expected is None:
                self.error("V2009", f"unsupported unary operator '{node.operator}'", node.span)
                return None
            if operand is not None and operand != expected[0]:
                self.error("V2010", f"operator '{node.operator}' has invalid operand type", node.span)
            if node.type != expected[1]:
                self.error("V2011", f"operator '{node.operator}' has invalid result type", node.span)
                return None
            return node.type
        if isinstance(node, IRBinary):
            left = self.expression(node.left, scopes, return_type, allow_result=allow_result)
            right = self.expression(node.right, scopes, return_type, allow_result=allow_result)
            if node.operator in _BINARY_ARITHMETIC:
                expected = (VerityType.INT, VerityType.INT, VerityType.INT)
            elif node.operator in _BINARY_BOOLEAN:
                expected = (VerityType.BOOL, VerityType.BOOL, VerityType.BOOL)
            elif node.operator in _COMPARISONS:
                expected = (left, right, VerityType.BOOL)
                if left is not None and right is not None and left != right:
                    self.error("V2012", "comparison operands have different types", node.span)
                if node.operator in {"<", "<=", ">", ">="} and left not in {
                    VerityType.INT, VerityType.STRING, None
                }:
                    self.error("V2013", "ordered comparison requires Int or String", node.span)
            else:
                self.error("V2014", f"unsupported binary operator '{node.operator}'", node.span)
                return None
            if left is not None and expected[0] is not None and left != expected[0]:
                self.error("V2015", f"invalid left operand type for '{node.operator}'", node.span)
            if right is not None and expected[1] is not None and right != expected[1]:
                self.error("V2016", f"invalid right operand type for '{node.operator}'", node.span)
            if node.type != expected[2]:
                self.error("V2017", f"invalid result type for '{node.operator}'", node.span)
                return None
            return node.type
        self.error("V2018", f"unknown IR expression node '{type(node).__name__}'", node.span)
        return None

    def statements(
        self,
        nodes: tuple[IRStatement, ...],
        scopes: list[dict[SymbolId, _Symbol]],
        return_type: VerityType,
    ) -> None:
        names = {symbol.name for symbol in scopes[-1].values()}
        for node in nodes:
            self.span(node.span)
            if isinstance(node, IRBinding):
                actual = self.expression(node.value, scopes, return_type, allow_result=False)
                if actual is not None and actual != node.type:
                    self.error("V2019", "binding initializer type differs from declaration", node.span)
                self.declare(
                    node.symbol_id, _Symbol(node.name, node.type, node.mutable),
                    scopes, names, node.span,
                )
            elif isinstance(node, IRAssignment):
                symbol = next(
                    (scope[node.symbol_id] for scope in reversed(scopes) if node.symbol_id in scope),
                    None,
                )
                if symbol is None:
                    self.error("V2020", f"assignment to non-visible symbol {node.symbol_id.value}", node.span)
                else:
                    if not symbol.mutable:
                        self.error("V2021", "assignment targets an immutable binding", node.span)
                    if symbol.name != node.name or symbol.type != node.type:
                        self.error("V2022", "assignment metadata disagrees with its declaration", node.span)
                actual = self.expression(node.value, scopes, return_type, allow_result=False)
                if actual is not None and actual != node.type:
                    self.error("V2023", "assignment value type differs from target type", node.span)
            elif isinstance(node, IRReturn):
                actual = self.expression(node.value, scopes, return_type, allow_result=False)
                if actual is not None and actual != return_type:
                    self.error("V2024", "return expression type differs from function return type", node.span)
            elif isinstance(node, IRAssert):
                actual = self.expression(node.condition, scopes, return_type, allow_result=False)
                if actual is not None and actual != VerityType.BOOL:
                    self.error("V2025", "assert condition is not Bool", node.span)
            elif isinstance(node, IRIf):
                actual = self.expression(node.condition, scopes, return_type, allow_result=False)
                if actual is not None and actual != VerityType.BOOL:
                    self.error("V2026", "if condition is not Bool", node.span)
                for body in (node.then_body, node.else_body):
                    self.statements(body, [*scopes, {}], return_type)
            elif isinstance(node, IRWhile):
                actual = self.expression(node.condition, scopes, return_type, allow_result=False)
                if actual is not None and actual != VerityType.BOOL:
                    self.error("V2027", "while condition is not Bool", node.span)
                for invariant in node.invariants:
                    actual = self.expression(
                        invariant, scopes, return_type, allow_result=False
                    )
                    if actual is not None and actual != VerityType.BOOL:
                        self.error("V2028", "loop invariant is not Bool", invariant.span)
                self.statements(node.body, [*scopes, {}], return_type)
            else:
                self.error("V2029", f"unknown IR statement node '{type(node).__name__}'", node.span)

    def flow(self, nodes: tuple[IRStatement, ...]) -> bool:
        """Validate unreachable statements and report guaranteed normal return."""
        returns = False
        for node in nodes:
            if returns:
                self.error("V2034", "unreachable statement after unconditional return", node.span)
                continue
            if isinstance(node, IRReturn):
                returns = True
            elif isinstance(node, IRIf):
                then_returns = self.flow(node.then_body)
                else_returns = self.flow(node.else_body)
                returns = then_returns and else_returns
            elif isinstance(node, IRWhile):
                # A loop may execute zero times, so its body cannot establish
                # the enclosing function's return-path guarantee.
                self.flow(node.body)
        return returns

    def pure_expression(self, node: IRExpression) -> bool:
        """Accept only the verifier's closed, side-effect-free expression fragment.

        Unknown nodes are impure by default. This is deliberately independent
        of source semantic analysis so a future effectful IR node cannot enter
        a contract merely because the front end forgot to reject it.
        """
        if isinstance(node, (IRLiteral, IRVariable, IRResult)):
            return True
        if isinstance(node, IRUnary):
            return self.pure_expression(node.operand)
        if isinstance(node, IRBinary):
            return (
                self.pure_expression(node.left)
                and self.pure_expression(node.right)
            )
        return False

    def validate(self, module: IRModule) -> tuple[IRValidationDiagnostic, ...]:
        self.span(module.span)
        if module.schema_version != IR_SCHEMA_VERSION:
            self.error(
                "V2030",
                f"unsupported IR schema '{module.schema_version}' (expected {IR_SCHEMA_VERSION})",
                module.span,
            )
            return tuple(self.diagnostics)
        for function in module.functions:
            self.span(function.span)
            if function.name in self.function_names:
                self.error("V2031", f"duplicate function name '{function.name}'", function.span)
            self.function_names.add(function.name)
            scopes: list[dict[SymbolId, _Symbol]] = [{}]
            names: set[str] = set()
            for parameter in function.parameters:
                self.span(parameter.span)
                self.declare(
                    parameter.symbol_id,
                    _Symbol(parameter.name, parameter.type, False),
                    scopes, names, parameter.span,
                )
            for clause in function.requires:
                actual = self.expression(
                    clause, scopes, function.return_type, allow_result=False
                )
                if actual is not None and actual != VerityType.BOOL:
                    self.error("V2032", "precondition is not Bool", clause.span)
                if not self.pure_expression(clause):
                    self.error(
                        "V2036",
                        "precondition contains an unsupported or effectful expression",
                        clause.span,
                    )
            for clause in function.ensures:
                actual = self.expression(
                    clause, scopes, function.return_type, allow_result=True
                )
                if actual is not None and actual != VerityType.BOOL:
                    self.error("V2033", "postcondition is not Bool", clause.span)
                if not self.pure_expression(clause):
                    self.error(
                        "V2037",
                        "postcondition contains an unsupported or effectful expression",
                        clause.span,
                    )
            self.statements(function.body, scopes, function.return_type)
            if not self.flow(function.body):
                self.error(
                    "V2035",
                    "function does not return on every normal control-flow path",
                    function.span,
                )
        return tuple(self.diagnostics)


def validate_ir(module: IRModule) -> tuple[IRValidationDiagnostic, ...]:
    """Validate typed IR independently before any proof transformation.

    Returns an empty tuple only when all checked structural invariants hold.
    This does not prove program correctness or expression definedness.
    """
    return _Validator().validate(module)
