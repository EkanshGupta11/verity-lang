"""Restricted Z3 adapter for the initial Verity proof fragment.

Only the typed Int/Bool expression and formula fragment is translated. Every
obligation is checked by asking whether its negation is satisfiable. Unsupported
theory, solver unknown, timeout, and adapter errors never become proofs.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from verity.frontend.ast import SourceSpan
from verity.frontend.semantic import VerityType
from verity.ir import (
    IRBinary,
    IRBinding,
    IRExpression,
    IRFunction,
    IRIf,
    IRLiteral,
    IRModule,
    IRResult,
    IRStatement,
    IRUnary,
    IRVariable,
    IRWhile,
    SymbolId,
)
from verity.ir_v03 import ConstructorId, IRConstructorHeaderV03
from verity.ir_v03_body import (
    IRV03Binary,
    IRV03BodyModule,
    IRV03Borrow,
    IRV03Call,
    IRV03Compare,
    IRV03Constructor,
    IRV03Literal,
    IRV03Move,
    IRV03RefinementCheck,
    IRV03Unary,
    IRV03Variable,
)
from verity.types import (
    AppliedType,
    BUILTIN_CONSTRUCTORS,
    PrimitiveType,
    RefinementType,
    TypeExpr,
    TypeVariable,
    substitute_type,
)
from verity.verification.call_graph_v03 import build_call_graph_v03
from verity.verification.wp import (
    BoolConstant,
    Conjunction,
    Formula,
    Implication,
    Negation,
    Predicate,
    VerificationCondition,
    WPGenerationError,
    generate_weakest_preconditions,
)
from verity.verification.wp_v03 import (
    V03ADTField,
    V03ADTIsConstructor,
    V03Predicate,
    generate_weakest_preconditions_v03,
)


class SolverUnavailableError(RuntimeError):
    """Raised when the optional Z3 dependency is not installed."""


class UnsupportedSMTExpression(ValueError):
    """An expression falls outside the explicitly supported SMT theory."""


@dataclass(frozen=True, slots=True)
class _Symbol:
    name: str
    type: VerityType | TypeExpr


@dataclass(frozen=True, slots=True)
class _ADTConstructorOps:
    constructor: object
    recognizer: object
    accessors: tuple[object, ...]


class _ADTContext:
    """Z3 datatype encoding for finite, non-recursive monomorphic ADT instances."""

    def __init__(self, module: IRV03BodyModule, z3) -> None:
        self._z3 = z3
        self._types = dict(BUILTIN_CONSTRUCTORS)
        self._types.update(
            (item.name, item) for item in module.declarations.type_constructors
        )
        self._constructors = list(module.declarations.data_constructors)
        next_constructor_id = max(
            (item.constructor_id.value for item in self._constructors),
            default=-1,
        ) + 1
        builtin_fields = {
            "None": ("Option", ()),
            "Some": ("Option", (TypeVariable("T"),)),
            "Ok": ("Result", (TypeVariable("T"),)),
            "Err": ("Result", (TypeVariable("E"),)),
        }
        fallback_span = (
            module.declarations.functions[0].span
            if module.declarations.functions
            else SourceSpan(1, 1, 1, 1, 0, 0)
        )
        for offset, (name, (parent_type, fields)) in enumerate(builtin_fields.items()):
            self._constructors.append(
                IRConstructorHeaderV03(
                    ConstructorId(next_constructor_id + offset),
                    name,
                    parent_type,
                    fields,
                    fallback_span,
                )
            )
        self._sorts: dict[AppliedType, object] = {}
        self._operations: dict[tuple[AppliedType, object], _ADTConstructorOps] = {}
        self._active: set[AppliedType] = set()

    def sort_for(self, type_expr: TypeExpr):
        if isinstance(type_expr, RefinementType):
            return self.sort_for(type_expr.base)
        if isinstance(type_expr, PrimitiveType):
            if type_expr.name == "Int":
                return self._z3.IntSort()
            if type_expr.name == "Bool":
                return self._z3.BoolSort()
            raise UnsupportedSMTExpression(
                f"ADT field type {type_expr.name!r} is outside the Int/Bool profile"
            )
        if not isinstance(type_expr, AppliedType):
            raise UnsupportedSMTExpression(
                f"unsupported ADT field type {type_expr!r}"
            )
        if type_expr in self._sorts:
            return self._sorts[type_expr]
        info = self._types.get(type_expr.constructor)
        if info is None or len(type_expr.arguments) != info.arity:
            raise UnsupportedSMTExpression(
                f"unknown or ill-applied ADT type {type_expr!r}"
            )
        if type_expr in self._active:
            raise UnsupportedSMTExpression(
                f"recursive ADT type {type_expr.constructor!r} is outside the initial proof profile"
            )
        headers = tuple(
            item for item in self._constructors
            if item.parent_type == type_expr.constructor
        )
        if not headers:
            raise UnsupportedSMTExpression(
                f"ADT {type_expr.constructor!r} has no declared constructors"
            )
        self._active.add(type_expr)
        try:
            substitutions = dict(zip(info.type_parameters, type_expr.arguments))
            instantiated_fields = tuple(
                tuple(substitute_type(field, substitutions) for field in header.field_types)
                for header in headers
            )
            digest = hashlib.sha256(repr(type_expr).encode("utf-8")).hexdigest()[:12]
            datatype = self._z3.Datatype(
                f"verity_adt_{type_expr.constructor}_{digest}"
            )
            for header, fields in zip(headers, instantiated_fields):
                field_sorts = [
                    (f"field_{index}", self.sort_for(field))
                    for index, field in enumerate(fields)
                ]
                datatype.declare(
                    f"verity_ctor_{header.constructor_id.value}_{digest}",
                    *field_sorts,
                )
            sort = datatype.create()
            self._sorts[type_expr] = sort
            for index, (header, fields) in enumerate(zip(headers, instantiated_fields)):
                self._operations[(type_expr, header.constructor_id)] = _ADTConstructorOps(
                    sort.constructor(index),
                    sort.recognizer(index),
                    tuple(
                        sort.accessor(index, field_index)
                        for field_index in range(len(fields))
                    ),
                )
            return sort
        finally:
            self._active.remove(type_expr)

    def operations(self, type_expr: TypeExpr, constructor_id):
        if not isinstance(type_expr, AppliedType):
            raise UnsupportedSMTExpression(
                f"constructor subject is not an applied ADT type: {type_expr!r}"
            )
        self.sort_for(type_expr)
        result = self._operations.get((type_expr, constructor_id))
        if result is None:
            raise UnsupportedSMTExpression(
                f"constructor identity {constructor_id.value} does not belong to {type_expr!r}"
            )
        return result


@dataclass(frozen=True, slots=True)
class ObligationReport:
    kind: str
    status: str
    span: SourceSpan
    counterexample: tuple[tuple[str, int | bool], ...] = ()
    reason: str | None = None

    def to_data(self) -> dict[str, object]:
        return {
            "kind": self.kind,
            "status": self.status,
            "span": _span_to_data(self.span),
            "counterexample": dict(self.counterexample) if self.counterexample else None,
            "reason": self.reason,
        }


@dataclass(frozen=True, slots=True)
class VerificationReport:
    function: str
    status: str
    complete: bool
    obligations: tuple[ObligationReport, ...]
    unsupported: tuple[str, ...]

    def to_data(self) -> dict[str, object]:
        return {
            "function": self.function,
            "status": self.status,
            "complete": self.complete,
            "obligations": [item.to_data() for item in self.obligations],
            "unsupported": list(self.unsupported),
        }


@dataclass(frozen=True, slots=True)
class ModuleVerificationReport:
    status: str
    functions: tuple[VerificationReport, ...]
    solver_version: str | None = None
    timeout_ms: int = 5_000
    ir_version: str = "0.2"

    def to_data(self) -> dict[str, object]:
        return {
            "status": self.status,
            "proof_profile": "verity-int-bool-v0.1",
            "solver": "Z3",
            "solver_version": self.solver_version,
            "timeout_ms": self.timeout_ms,
            "ir_version": self.ir_version,
            "functions": [item.to_data() for item in self.functions],
        }


def _span_to_data(span: SourceSpan) -> dict[str, int]:
    return {
        "start_line": span.start_line,
        "start_column": span.start_column,
        "end_line": span.end_line,
        "end_column": span.end_column,
    }


def _load_z3():
    try:
        import z3
    except ImportError as exc:  # pragma: no cover - covered in dependency-free installs
        raise SolverUnavailableError(
            "Z3 is not installed; install Verity with the 'verification' extra"
        ) from exc
    return z3


def _collect_symbols(function: IRFunction) -> dict[SymbolId, _Symbol]:
    symbols = {
        item.symbol_id: _Symbol(item.name, item.type)
        for item in function.parameters
    }

    def visit(nodes: tuple[IRStatement, ...]) -> None:
        for node in nodes:
            if isinstance(node, IRBinding):
                symbols[node.symbol_id] = _Symbol(node.name, node.type)
            elif isinstance(node, IRIf):
                visit(node.then_body)
                visit(node.else_body)
            elif isinstance(node, IRWhile):
                visit(node.body)

    visit(function.body)
    return symbols


def _python_floor_division(left, right, z3):
    """Encode Python's floor-division rule over Z3's integer arithmetic.

    SMT integer div/mod use a non-negative remainder convention. For a
    negative divisor, the SMT quotient differs from Python floor division when
    the remainder is nonzero; subtract one in that case.
    """
    quotient = left / right
    remainder = left % right
    negative_divisor_with_remainder = z3.And(right < 0, remainder != 0)
    return z3.If(
        negative_divisor_with_remainder, quotient - 1, quotient
    )


def _python_modulo(left, right, z3):
    """Encode Python modulo so the remainder has the divisor's sign."""
    quotient = _python_floor_division(left, right, z3)
    return left - quotient * right


def _translate_expression(
    expression: IRExpression | object,
    symbols: dict[SymbolId, object],
    z3,
    values,
    adt_context: _ADTContext | None = None,
):
    if isinstance(expression, IRV03Literal):
        base = expression.type.base if isinstance(expression.type, RefinementType) else expression.type
        if isinstance(base, PrimitiveType) and base.name == "Int" and type(expression.value) is int:
            return z3.IntVal(expression.value)
        if isinstance(base, PrimitiveType) and base.name == "Bool" and type(expression.value) is bool:
            return z3.BoolVal(expression.value)
        raise UnsupportedSMTExpression("String and non-primitive v0.3 literals are outside the SMT profile")
    if isinstance(expression, IRV03Variable):
        symbol = symbols.get(expression.symbol_id)
        symbol_type = symbol.type if symbol is not None else expression.type
        if isinstance(symbol_type, RefinementType):
            symbol_type = symbol_type.base
        if isinstance(symbol_type, PrimitiveType) and symbol_type.name in {"Int", "Bool"}:
            if expression.symbol_id not in values:
                name = f"verity_symbol_{expression.symbol_id.value}"
                values[expression.symbol_id] = (
                    z3.Int(name) if symbol_type.name == "Int" else z3.Bool(name)
                )
            return values[expression.symbol_id]
        if isinstance(symbol_type, AppliedType) and adt_context is not None:
            if expression.symbol_id not in values:
                values[expression.symbol_id] = z3.Const(
                    f"verity_symbol_{expression.symbol_id.value}",
                    adt_context.sort_for(symbol_type),
                )
            return values[expression.symbol_id]
        raise UnsupportedSMTExpression(
            f"type {symbol_type!r} is outside the Int/Bool/declared-ADT SMT profile"
        )
    if isinstance(expression, IRV03Move):
        return _translate_expression(
            IRV03Variable(expression.source_symbol, expression.result_type, expression.span),
            symbols,
            z3,
            values,
            adt_context,
        )
    if isinstance(expression, IRV03RefinementCheck):
        return _translate_expression(expression.value, symbols, z3, values, adt_context)
    if isinstance(expression, V03ADTIsConstructor):
        if adt_context is None:
            raise UnsupportedSMTExpression("ADT matching has no datatype context")
        subject = _translate_expression(
            expression.subject, symbols, z3, values, adt_context
        )
        return adt_context.operations(
            expression.subject_type, expression.constructor_id
        ).recognizer(subject)
    if isinstance(expression, V03ADTField):
        if adt_context is None:
            raise UnsupportedSMTExpression("ADT field access has no datatype context")
        subject = _translate_expression(
            expression.subject, symbols, z3, values, adt_context
        )
        operations = adt_context.operations(
            expression.subject_type, expression.constructor_id
        )
        if expression.field_index >= len(operations.accessors):
            raise UnsupportedSMTExpression("ADT pattern field index is out of range")
        return operations.accessors[expression.field_index](subject)
    if isinstance(expression, IRV03Constructor):
        if adt_context is None:
            raise UnsupportedSMTExpression("ADT constructor has no datatype context")
        operations = adt_context.operations(
            expression.result_type, expression.constructor_id
        )
        arguments = [
            _translate_expression(item, symbols, z3, values, adt_context)
            for item in expression.arguments
        ]
        return operations.constructor(*arguments)
    if isinstance(expression, IRV03Unary):
        operand = _translate_expression(expression.operand, symbols, z3, values, adt_context)
        if expression.operator == "-":
            return -operand
        if expression.operator == "not":
            return z3.Not(operand)
        raise UnsupportedSMTExpression(f"unsupported v0.3 unary operator '{expression.operator}'")
    if isinstance(expression, (IRV03Binary, IRV03Compare)):
        left = _translate_expression(expression.left, symbols, z3, values, adt_context)
        right = _translate_expression(expression.right, symbols, z3, values, adt_context)
        operations = {
            "+": lambda: left + right,
            "-": lambda: left - right,
            "*": lambda: left * right,
            "//": lambda: _python_floor_division(left, right, z3),
            "%": lambda: _python_modulo(left, right, z3),
            "and": lambda: z3.And(left, right),
            "or": lambda: z3.Or(left, right),
            "==": lambda: left == right,
            "!=": lambda: left != right,
            "<": lambda: left < right,
            "<=": lambda: left <= right,
            ">": lambda: left > right,
            ">=": lambda: left >= right,
        }
        operation = operations.get(expression.operator)
        if operation is None:
            raise UnsupportedSMTExpression(
                f"unsupported v0.3 operator '{expression.operator}'"
            )
        return operation()
    if isinstance(expression, (IRV03Borrow, IRV03Call)):
        raise UnsupportedSMTExpression(
            f"{type(expression).__name__} is outside the initial v0.3 SMT profile"
        )
    if isinstance(expression, IRLiteral):
        if expression.type is VerityType.INT and type(expression.value) is int:
            return z3.IntVal(expression.value)
        if expression.type is VerityType.BOOL and type(expression.value) is bool:
            return z3.BoolVal(expression.value)
        raise UnsupportedSMTExpression("String and non-primitive literals are outside the SMT profile")
    if isinstance(expression, IRVariable):
        symbol = symbols.get(expression.symbol_id)
        if symbol is None:
            raise UnsupportedSMTExpression(
                f"unknown symbol identity {expression.symbol_id.value} reached SMT translation"
            )
        if symbol.type not in {VerityType.INT, VerityType.BOOL}:
            raise UnsupportedSMTExpression(
                f"type {symbol.type.value} is outside the Int/Bool SMT profile"
            )
        if expression.symbol_id not in values:
            name = f"verity_s{expression.symbol_id.value}_{symbol.name}"
            values[expression.symbol_id] = (
                z3.Int(name) if symbol.type is VerityType.INT else z3.Bool(name)
            )
        return values[expression.symbol_id]
    if isinstance(expression, IRResult):
        raise UnsupportedSMTExpression("unsubstituted result placeholder reached SMT translation")
    if isinstance(expression, IRUnary):
        operand = _translate_expression(expression.operand, symbols, z3, values)
        if expression.operator == "-":
            return -operand
        if expression.operator == "not":
            return z3.Not(operand)
        raise UnsupportedSMTExpression(
            f"unsupported unary operator '{expression.operator}'"
        )
    if isinstance(expression, IRBinary):
        left = _translate_expression(expression.left, symbols, z3, values)
        right = _translate_expression(expression.right, symbols, z3, values)
        operations = {
            "+": lambda: left + right,
            "-": lambda: left - right,
            "*": lambda: left * right,
            "//": lambda: _python_floor_division(left, right, z3),
            "%": lambda: _python_modulo(left, right, z3),
            "and": lambda: z3.And(left, right),
            "or": lambda: z3.Or(left, right),
            "==": lambda: left == right,
            "!=": lambda: left != right,
            "<": lambda: left < right,
            "<=": lambda: left <= right,
            ">": lambda: left > right,
            ">=": lambda: left >= right,
        }
        operation = operations.get(expression.operator)
        if operation is None:
            raise UnsupportedSMTExpression(
                f"unsupported binary operator '{expression.operator}'"
            )
        return operation()
    raise UnsupportedSMTExpression(
        f"unsupported expression node '{type(expression).__name__}'"
    )


def _translate_formula(
    formula: Formula,
    symbols: dict[SymbolId, object],
    z3,
    values,
    adt_context: _ADTContext | None = None,
):
    if isinstance(formula, BoolConstant):
        return z3.BoolVal(formula.value)
    if isinstance(formula, (Predicate, V03Predicate)):
        return _translate_expression(formula.expression, symbols, z3, values, adt_context)
    if isinstance(formula, Negation):
        return z3.Not(_translate_formula(formula.operand, symbols, z3, values, adt_context))
    if isinstance(formula, Conjunction):
        return z3.And(*(
            _translate_formula(item, symbols, z3, values, adt_context)
            for item in formula.terms
        ))
    if isinstance(formula, Implication):
        return z3.Implies(
            _translate_formula(formula.antecedent, symbols, z3, values, adt_context),
            _translate_formula(formula.consequent, symbols, z3, values, adt_context),
        )
    raise UnsupportedSMTExpression(
        f"unsupported formula node '{type(formula).__name__}'"
    )


def _counterexample(model, values, z3) -> tuple[tuple[str, int | bool], ...]:
    result: list[tuple[str, int | bool]] = []
    for symbol_id, variable in sorted(values.items(), key=lambda item: item[0].value):
        value = model.eval(variable, model_completion=True)
        if z3.is_true(value):
            decoded: int | bool = True
        elif z3.is_false(value):
            decoded = False
        elif z3.is_int_value(value):
            decoded = value.as_long()
        else:
            continue
        result.append((f"{variable.decl().name()} [symbol {symbol_id.value}]", decoded))
    return tuple(result)


def _solve_condition(
    condition: VerificationCondition,
    symbols: dict[SymbolId, _Symbol],
    z3,
    timeout_ms: int,
    adt_context: _ADTContext | None = None,
) -> ObligationReport:
    values = {}
    try:
        formula = _translate_formula(
            condition.formula, symbols, z3, values, adt_context
        )
        solver = z3.Solver()
        solver.set(timeout=timeout_ms, random_seed=0)
        solver.add(z3.Not(formula))
        result = solver.check()
        if result == z3.unsat:
            return ObligationReport(condition.kind, "VERIFIED", condition.span)
        if result == z3.sat:
            return ObligationReport(
                condition.kind,
                "FAILED",
                condition.span,
                _counterexample(solver.model(), values, z3),
            )
        return ObligationReport(
            condition.kind,
            "UNKNOWN",
            condition.span,
            reason=solver.reason_unknown() or "solver returned unknown",
        )
    except UnsupportedSMTExpression as exc:
        return ObligationReport(
            condition.kind, "UNKNOWN", condition.span, reason=str(exc)
        )
    except (
        z3.Z3Exception,
        ArithmeticError,
        AttributeError,
        KeyError,
        RuntimeError,
        TypeError,
        ValueError,
    ) as exc:  # solver/API failures must fail closed
        return ObligationReport(
            condition.kind,
            "UNKNOWN",
            condition.span,
            reason=f"SMT adapter failure: {type(exc).__name__}: {exc}",
        )


def verify_function(
    module: IRModule,
    function: IRFunction,
    *,
    timeout_ms: int = 5_000,
    _z3=None,
) -> VerificationReport:
    """Verify one function's supported WP obligations using Z3."""
    if type(timeout_ms) is not int or timeout_ms <= 0:
        raise ValueError("timeout_ms must be a positive integer")
    if function not in module.functions:
        return VerificationReport(
            function.name, "UNKNOWN", False, (),
            ("function does not belong to the supplied module",),
        )
    try:
        weakest_preconditions = generate_weakest_preconditions(function, module=module)
    except WPGenerationError as exc:
        return VerificationReport(
            function.name, "UNKNOWN", False, (), (str(exc),)
        )
    try:
        z3 = _z3 if _z3 is not None else _load_z3()
    except SolverUnavailableError as exc:
        return VerificationReport(
            function.name, "UNKNOWN", False, (), (str(exc),)
        )
    symbols = _collect_symbols(function)
    obligations = tuple(
        _solve_condition(condition, symbols, z3, timeout_ms)
        for condition in weakest_preconditions.conditions
    )
    unsupported = list(weakest_preconditions.unsupported)
    if not weakest_preconditions.complete and not unsupported:
        unsupported.append("weakest-precondition generation is incomplete")
    if any(item.status == "FAILED" for item in obligations):
        status = "FAILED"
    elif (
        not weakest_preconditions.complete
        or any(item.status == "UNKNOWN" for item in obligations)
    ):
        status = "UNKNOWN"
    else:
        status = "VERIFIED"
    return VerificationReport(
        function.name,
        status,
        weakest_preconditions.complete,
        obligations,
        tuple(dict.fromkeys(unsupported)),
    )


def verify_module(
    module: IRModule,
    *,
    timeout_ms: int = 5_000,
) -> ModuleVerificationReport:
    """Verify every function; an empty module is UNKNOWN, never vacuously VERIFIED."""
    if type(timeout_ms) is not int or timeout_ms <= 0:
        raise ValueError("timeout_ms must be a positive integer")
    if not module.functions:
        return ModuleVerificationReport("UNKNOWN", (), timeout_ms=timeout_ms)
    try:
        z3 = _load_z3()
        solver_version = z3.get_version_string()
    except SolverUnavailableError as exc:
        reports = tuple(
            VerificationReport(
                function.name, "UNKNOWN", False, (), (str(exc),)
            )
            for function in module.functions
        )
        return ModuleVerificationReport(
            "UNKNOWN", reports, timeout_ms=timeout_ms
        )
    reports = tuple(
        verify_function(
            module, function, timeout_ms=timeout_ms, _z3=z3
        )
        for function in module.functions
    )
    if any(item.status == "FAILED" for item in reports):
        status = "FAILED"
    elif any(item.status == "UNKNOWN" for item in reports):
        status = "UNKNOWN"
    else:
        status = "VERIFIED"
    return ModuleVerificationReport(
        status, reports, solver_version, timeout_ms
    )


def verify_body_module_v03(
    module: IRV03BodyModule,
    *,
    timeout_ms: int = 5_000,
) -> ModuleVerificationReport:
    """Verify typed IR v0.3 bodies in the initial primitive proof profile."""
    if type(timeout_ms) is not int or timeout_ms <= 0:
        raise ValueError("timeout_ms must be a positive integer")
    if not module.bodies:
        return ModuleVerificationReport(
            "UNKNOWN", (), timeout_ms=timeout_ms, ir_version="0.3"
        )
    try:
        z3 = _load_z3()
        solver_version = z3.get_version_string()
    except SolverUnavailableError as exc:
        reports = tuple(
            VerificationReport(
                next(
                    (
                        header.name
                        for header in module.declarations.functions
                        if header.function_id == body.function_id
                    ),
                    f"function#{body.function_id.value}",
                ),
                "UNKNOWN",
                False,
                (),
                (str(exc),),
            )
            for body in module.bodies
        )
        return ModuleVerificationReport(
            "UNKNOWN", reports, timeout_ms=timeout_ms, ir_version="0.3"
        )

    try:
        graph = build_call_graph_v03(module)
    except ValueError as exc:
        reports = tuple(
            VerificationReport(
                next(
                    (
                        header.name
                        for header in module.declarations.functions
                        if header.function_id == body.function_id
                    ),
                    f"function#{body.function_id.value}",
                ),
                "UNKNOWN",
                False,
                (),
                (f"invalid call graph: {exc}",),
            )
            for body in module.bodies
        )
        return ModuleVerificationReport(
            "UNKNOWN", reports, solver_version, timeout_ms, "0.3"
        )

    recursive_ids = {
        function_id
        for component in graph.recursive_components
        for function_id in component
    }
    bodies = {item.function_id: item for item in module.bodies}
    headers = {item.function_id: item for item in module.declarations.functions}
    reports_by_id: dict[object, VerificationReport] = {}
    verified_callees = set()
    adt_context = _ADTContext(module, z3)

    for function_id in graph.verification_order:
        body = bodies[function_id]
        header = headers[function_id]
        if function_id in recursive_ids:
            reports_by_id[function_id] = VerificationReport(
                header.name,
                "UNKNOWN",
                False,
                (),
                ("recursive call component requires a separate induction rule",),
            )
            continue
        try:
            wp_result = generate_weakest_preconditions_v03(
                module, body, verified_callees=frozenset(verified_callees)
            )
        except WPGenerationError as exc:
            reports_by_id[function_id] = VerificationReport(
                header.name, "UNKNOWN", False, (), (str(exc),)
            )
            continue
        symbols = {
            symbol_id: _Symbol(f"symbol_{symbol_id.value}", type_expr)
            for symbol_id, type_expr in wp_result.symbol_types
        }
        obligations = tuple(
            _solve_condition(
                condition, symbols, z3, timeout_ms, adt_context=adt_context
            )
            for condition in wp_result.conditions
        )
        unsupported = list(wp_result.unsupported)
        if any(item.status == "FAILED" for item in obligations):
            status = "FAILED"
        elif (
            not wp_result.complete
            or any(item.status == "UNKNOWN" for item in obligations)
        ):
            status = "UNKNOWN"
        else:
            status = "VERIFIED"
        report = VerificationReport(
            header.name,
            status,
            wp_result.complete,
            obligations,
            tuple(dict.fromkeys(unsupported)),
        )
        reports_by_id[function_id] = report
        if status == "VERIFIED":
            verified_callees.add(function_id)

    reports = [
        reports_by_id[body.function_id]
        for body in module.bodies
    ]
    if any(item.status == "FAILED" for item in reports):
        status = "FAILED"
    elif any(item.status == "UNKNOWN" for item in reports):
        status = "UNKNOWN"
    else:
        status = "VERIFIED"
    return ModuleVerificationReport(
        status, tuple(reports), solver_version, timeout_ms, "0.3"
    )
