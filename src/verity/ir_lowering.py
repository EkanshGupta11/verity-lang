"""Lower the validated source AST into Verity's typed core IR v0.2."""

from __future__ import annotations

import ast as python_ast
from dataclasses import dataclass

from verity.frontend.ast import (
    AssertStatement,
    AssignmentStatement,
    ASTNode,
    BinaryExpression,
    BooleanLiteral,
    CallExpression,
    ComparisonExpression,
    Expression,
    FunctionDeclaration,
    IfStatement,
    IntegerLiteral,
    LetStatement,
    NameExpression,
    ReturnStatement,
    StringLiteral,
    UnaryExpression,
    WhileStatement,
    module_from_ast,
)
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


_VALUE_TYPES = {
    "Int": VerityType.INT,
    "Bool": VerityType.BOOL,
    "String": VerityType.STRING,
}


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

    def _expression_type(self, expression: Expression) -> VerityType:
        if isinstance(expression, IntegerLiteral):
            return VerityType.INT
        if isinstance(expression, StringLiteral):
            return VerityType.STRING
        if isinstance(expression, BooleanLiteral):
            return VerityType.BOOL
        if isinstance(expression, NameExpression):
            return self._lookup(expression.name).type
        if isinstance(expression, UnaryExpression):
            return (
                VerityType.BOOL
                if expression.operator == "not"
                else VerityType.INT
            )
        if isinstance(expression, BinaryExpression):
            return (
                VerityType.BOOL
                if expression.operator in {"and", "or"}
                else VerityType.INT
            )
        if isinstance(expression, ComparisonExpression):
            return VerityType.BOOL
        if isinstance(expression, CallExpression):
            raise IRLoweringError(
                "function and constructor calls are not representable in IR schema 0.2"
            )
        raise IRLoweringError(
            f"cannot infer a core IR type for {type(expression).__name__}"
        )

    @staticmethod
    def _declared_primitive(name: str | None, context: str) -> VerityType:
        if name not in _VALUE_TYPES:
            raise IRLoweringError(
                f"{context} type '{name}' is not representable in IR schema 0.2"
            )
        return _VALUE_TYPES[name]

    def _expression(self, expression: Expression) -> IRExpression:
        if isinstance(expression, IntegerLiteral):
            return IRLiteral(expression.value, VerityType.INT, expression.span)
        if isinstance(expression, StringLiteral):
            value = python_ast.literal_eval(expression.lexeme)
            return IRLiteral(value, VerityType.STRING, expression.span)
        if isinstance(expression, BooleanLiteral):
            return IRLiteral(expression.value, VerityType.BOOL, expression.span)
        if isinstance(expression, CallExpression):
            raise IRLoweringError(
                "function and constructor calls are not representable in IR schema 0.2"
            )
        if isinstance(expression, NameExpression):
            binding = self._lookup(expression.name)
            if binding.symbol_id is None:
                return IRResult(binding.type, expression.span)
            return IRVariable(
                binding.symbol_id, expression.name, binding.type, expression.span
            )
        if isinstance(expression, UnaryExpression):
            operand = self._expression(expression.operand)
            result_type = (
                VerityType.INT if expression.operator == "-" else VerityType.BOOL
            )
            return IRUnary(
                expression.operator, operand, result_type, expression.span
            )
        if isinstance(expression, BinaryExpression):
            left = self._expression(expression.left)
            right = self._expression(expression.right)
            result_type = (
                VerityType.BOOL
                if expression.operator in {"and", "or"}
                else VerityType.INT
            )
            return IRBinary(
                expression.operator, left, right, result_type, expression.span
            )
        if isinstance(expression, ComparisonExpression):
            return IRBinary(
                expression.operator,
                self._expression(expression.left),
                self._expression(expression.right),
                VerityType.BOOL,
                expression.span,
            )
        raise IRLoweringError(
            f"unsupported typed expression: {type(expression).__name__}"
        )

    def _suite(self, statements: tuple) -> tuple[IRStatement, ...]:
        return tuple(self._statement(statement) for statement in statements)

    def _statement(self, statement) -> IRStatement:
        if isinstance(statement, LetStatement):
            name = statement.name
            if statement.type_reference is not None:
                reference = statement.type_reference
                if reference.predicate is not None:
                    raise IRLoweringError(
                        "refinement-typed local bindings are not representable in IR schema 0.2"
                    )
                if reference.arguments:
                    raise IRLoweringError(
                        f"local type '{reference.name}' with type arguments is not "
                        "representable in IR schema 0.2"
                    )
                declared = self._declared_primitive(reference.name, "local binding")
            elif statement.type_name is not None:
                declared = self._declared_primitive(statement.type_name, "local binding")
            else:
                declared = self._expression_type(statement.value)
            value = self._expression(statement.value)
            symbol_id = self._new_symbol()
            self.scopes[-1][name] = _Binding(
                declared, statement.mutable, symbol_id
            )
            return IRBinding(
                symbol_id, name, declared, statement.mutable, value, statement.span
            )
        if isinstance(statement, AssignmentStatement):
            binding = self._lookup(statement.name)
            if binding.symbol_id is None:
                raise IRLoweringError(
                    "internal error: assignment resolved to the postcondition result"
                )
            value = self._expression(statement.value)
            return IRAssignment(
                binding.symbol_id,
                statement.name,
                binding.type,
                value,
                statement.span,
            )
        if isinstance(statement, ReturnStatement):
            if statement.value is None:
                raise IRLoweringError("return without a value reached IR lowering")
            return IRReturn(self._expression(statement.value), statement.span)
        if isinstance(statement, AssertStatement):
            return IRAssert(self._expression(statement.condition), statement.span)
        if isinstance(statement, IfStatement):
            condition = self._expression(statement.condition)
            self.scopes.append({})
            then_body = self._suite(statement.then_body)
            self.scopes.pop()
            self.scopes.append({})
            else_body = self._suite(statement.else_body)
            self.scopes.pop()
            return IRIf(condition, then_body, else_body, statement.span)
        if isinstance(statement, WhileStatement):
            condition = self._expression(statement.condition)
            invariants = tuple(
                self._expression(invariant) for invariant in statement.invariants
            )
            self.scopes.append({})
            body = self._suite(statement.body)
            self.scopes.pop()
            return IRWhile(condition, invariants, body, statement.span)
        raise IRLoweringError(
            f"unsupported typed statement: {type(statement).__name__}"
        )

    def _function(self, function: FunctionDeclaration) -> IRFunction:
        if (
            function.return_type_reference is not None
            and function.return_type_reference.predicate is not None
        ):
            raise IRLoweringError(
                "refined function results are not representable in IR schema 0.2"
            )
        if function.type_parameters:
            raise IRLoweringError(
                f"generic function '{function.name}' is not representable in IR schema 0.2"
            )
        if function.effects:
            raise IRLoweringError(
                f"function effects on '{function.name}' are not representable in IR schema 0.2"
            )
        return_type = self._declared_primitive(function.return_type, "function result")
        self.scopes = [{}]
        parameters: list[IRParameter] = []
        for parameter in function.parameters:
            if (
                parameter.type_reference is not None
                and parameter.type_reference.predicate is not None
            ):
                raise IRLoweringError(
                    f"refined parameter '{parameter.name}' is not representable in IR schema 0.2"
                )
            if parameter.type_reference is not None and parameter.type_reference.arguments:
                raise IRLoweringError(
                    f"parameter '{parameter.name}' has a structural type not "
                    "representable in IR schema 0.2"
                )
            parameter_type = self._declared_primitive(parameter.type_name, "parameter")
            symbol_id = self._new_symbol()
            parameters.append(
                IRParameter(
                    symbol_id, parameter.name, parameter_type, parameter.span
                )
            )
            self.scopes[-1][parameter.name] = _Binding(
                parameter_type, False, symbol_id
            )

        requires = tuple(self._expression(item) for item in function.requires)
        ensures: list[IRExpression] = []
        for clause in function.ensures:
            self.scopes.append({"result": _Binding(return_type, False, None)})
            ensures.append(self._expression(clause))
            self.scopes.pop()

        body = self._suite(function.body)
        self.scopes = []
        return IRFunction(
            function.name,
            tuple(parameters),
            return_type,
            requires,
            tuple(ensures),
            body,
            function.span,
        )

    def lower(self, root: ASTNode) -> IRModule:
        module = module_from_ast(root)
        if module.type_declarations:
            raise IRLoweringError(
                "algebraic data type declarations are not representable in IR schema 0.2"
            )
        module_name = ".".join(module.module_path)
        functions = tuple(self._function(item) for item in module.declarations)
        return IRModule(module_name, functions, module.span)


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
