"""Restricted Z3 adapter for the initial Verity proof fragment.

Only the typed Int/Bool expression and formula fragment is translated. Every
obligation is checked by asking whether its negation is satisfiable. Unsupported
theory, solver unknown, timeout, and adapter errors never become proofs.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, replace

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
    IRV03Assert,
    IRV03Assign,
    IRV03Binary,
    IRV03Binding,
    IRV03BodyModule,
    IRV03Borrow,
    IRV03Call,
    IRV03Compare,
    IRV03Constructor,
    IRV03ConstructorPattern,
    IRV03If,
    IRV03Literal,
    IRV03Match,
    IRV03Move,
    IRV03OwnershipPhi,
    IRV03RefinementCheck,
    IRV03Release,
    IRV03Return,
    IRV03Unary,
    IRV03Variable,
    IRV03While,
    IRV03WildcardPattern,
)
from verity.types import (
    BUILTIN_CONSTRUCTORS,
    AppliedType,
    PrimitiveType,
    RefinementType,
    TypeExpr,
    TypeVariable,
    substitute_type,
)
from verity.verification.call_graph_v03 import build_call_graph_v03
from verity.verification.ownership_extractor import (
    UnsupportedOwnershipIR,
    extract_and_seal_ownership_trace,
)
from verity.verification.ownership_proof import check_sealed_ownership_trace
from verity.verification.recursive_v03 import validate_structural_recursion_v03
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
    """Z3 datatype encoding for monomorphic ADT instances with direct recursion."""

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

    def _instantiated_adt(self, type_expr: AppliedType):
        info = self._types.get(type_expr.constructor)
        if info is None or len(type_expr.arguments) != info.arity:
            raise UnsupportedSMTExpression(
                f"unknown or ill-applied ADT type {type_expr!r}"
            )
        headers = tuple(
            item for item in self._constructors
            if item.parent_type == type_expr.constructor
        )
        if not headers:
            raise UnsupportedSMTExpression(
                f"ADT {type_expr.constructor!r} has no declared constructors"
            )
        substitutions = dict(zip(info.type_parameters, type_expr.arguments))
        fields = tuple(
            tuple(substitute_type(field, substitutions) for field in header.field_types)
            for header in headers
        )
        return headers, fields

    @staticmethod
    def _direct_adt_field(field: TypeExpr) -> AppliedType | None:
        if isinstance(field, RefinementType):
            field = field.base
        if isinstance(field, AppliedType):
            return field
        return None

    def _build_adt_component(self, component: tuple[AppliedType, ...], graph):
        recursive = len(component) > 1 or component[0] in graph[component[0]]
        builders = {
            item: self._z3.Datatype(
                "verity_adt_" + hashlib.sha256(repr(item).encode("utf-8")).hexdigest()[:16]
            )
            for item in component
        }
        instantiated = {}
        for item in component:
            headers, fields = self._instantiated_adt(item)
            instantiated[item] = (headers, fields)
            digest = hashlib.sha256(repr(item).encode("utf-8")).hexdigest()[:12]
            for header, field_types in zip(headers, fields):
                field_sorts = []
                for index, field_type in enumerate(field_types):
                    target = self._direct_adt_field(field_type)
                    if target in builders:
                        field_sort = builders[target]
                    else:
                        field_sort = self.sort_for(field_type)
                    field_sorts.append((f"field_{index}", field_sort))
                builders[item].declare(
                    f"verity_ctor_{header.constructor_id.value}_{digest}",
                    *field_sorts,
                )

        ordered = tuple(sorted(component, key=repr))
        if recursive:
            sorts = self._z3.CreateDatatypes(*(builders[item] for item in ordered))
        else:
            sorts = (builders[ordered[0]].create(),)
        if not isinstance(sorts, (tuple, list)):
            sorts = (sorts,)
        if len(sorts) != len(ordered):
            raise UnsupportedSMTExpression("Z3 returned an invalid mutually recursive datatype group")
        for item, sort in zip(ordered, sorts):
            self._sorts[item] = sort
            headers, fields = instantiated[item]
            for index, (header, field_types) in enumerate(zip(headers, fields)):
                self._operations[(item, header.constructor_id)] = _ADTConstructorOps(
                    sort.constructor(index),
                    sort.recognizer(index),
                    tuple(
                        sort.accessor(index, field_index)
                        for field_index in range(len(field_types))
                    ),
                )

    def _ensure_adt_group(self, root: AppliedType) -> None:
        if root in self._sorts:
            return
        graph: dict[AppliedType, set[AppliedType]] = {}
        pending = [root]
        while pending:
            current = pending.pop()
            if current in graph:
                continue
            if len(graph) >= 256:
                raise UnsupportedSMTExpression("ADT instantiation graph exceeds 256 nodes")
            _headers, fields = self._instantiated_adt(current)
            targets = {
                target
                for field_group in fields
                for field in field_group
                if (target := self._direct_adt_field(field)) is not None
                and target.constructor in self._types
            }
            graph[current] = targets
            pending.extend(target for target in targets if target not in graph)

        index = 0
        stack: list[AppliedType] = []
        on_stack: set[AppliedType] = set()
        indices: dict[AppliedType, int] = {}
        lowlinks: dict[AppliedType, int] = {}
        components: list[tuple[AppliedType, ...]] = []

        def visit(node: AppliedType) -> None:
            nonlocal index
            indices[node] = lowlinks[node] = index
            index += 1
            stack.append(node)
            on_stack.add(node)
            for target in graph[node]:
                if target not in indices:
                    visit(target)
                    lowlinks[node] = min(lowlinks[node], lowlinks[target])
                elif target in on_stack:
                    lowlinks[node] = min(lowlinks[node], indices[target])
            if lowlinks[node] == indices[node]:
                component = []
                while True:
                    item = stack.pop()
                    on_stack.remove(item)
                    component.append(item)
                    if item == node:
                        break
                components.append(tuple(sorted(component, key=repr)))

        for node in sorted(graph, key=repr):
            if node not in indices:
                visit(node)
        component_for = {
            node: component_index
            for component_index, component in enumerate(components)
            for node in component
        }
        built: set[int] = set()

        def build(component_index: int) -> None:
            if component_index in built:
                return
            component = components[component_index]
            dependencies = {
                component_for[target]
                for node in component
                for target in graph[node]
                if component_for[target] != component_index
            }
            for dependency in sorted(dependencies):
                build(dependency)
            self._build_adt_component(component, graph)
            built.add(component_index)

        build(component_for[root])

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
        self._ensure_adt_group(type_expr)
        return self._sorts[type_expr]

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
    formula: dict[str, object] | None = None
    formula_sha256: str | None = None
    proof_object: dict[str, object] | None = None

    def to_data(self) -> dict[str, object]:
        return {
            "kind": self.kind,
            "status": self.status,
            "span": _span_to_data(self.span),
            "counterexample": dict(self.counterexample) if self.counterexample else None,
            "reason": self.reason,
            "formula": self.formula,
            "formula_sha256": self.formula_sha256,
            "proof_object": self.proof_object,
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
class ExternalAssumptionReport:
    contract_id: str
    alias: str
    module: str
    function: str
    trust: str
    effects: tuple[str, ...]
    requires: tuple[str, ...]
    ensures: tuple[str, ...]

    def to_data(self) -> dict[str, object]:
        return {
            "contract_id": self.contract_id,
            "alias": self.alias,
            "module": self.module,
            "function": self.function,
            "trust": self.trust,
            "effects": list(self.effects),
            "requires": list(self.requires),
            "ensures": list(self.ensures),
            "assumption_provenance": "external_interface_assumption_not_proof",
            "caller_preconditions": "NOT_DISCHARGED",
            "callee_guarantees": "ASSUMED_NOT_PROVED",
            "implementation_status": "UNVERIFIED",
        }


@dataclass(frozen=True, slots=True)
class ModuleVerificationReport:
    status: str
    functions: tuple[VerificationReport, ...]
    solver_version: str | None = None
    timeout_ms: int = 5_000
    ir_version: str = "0.2"
    external_assumptions: tuple[ExternalAssumptionReport, ...] = ()

    def to_data(self) -> dict[str, object]:
        return {
            "status": self.status,
            "proof_profile": "verity-int-bool-v0.1",
            "solver": "Z3",
            "solver_version": self.solver_version,
            "timeout_ms": self.timeout_ms,
            "ir_version": self.ir_version,
            "functions": [item.to_data() for item in self.functions],
            "external_assumptions": [
                item.to_data() for item in self.external_assumptions
            ],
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


def _formula_constant_value(formula: Formula) -> bool | None:
    if isinstance(formula, BoolConstant):
        return formula.value
    if isinstance(formula, Negation):
        operand = _formula_constant_value(formula.operand)
        return None if operand is None else not operand
    if isinstance(formula, Conjunction):
        values = tuple(_formula_constant_value(item) for item in formula.terms)
        if any(item is False for item in values):
            return False
        return True if all(item is True for item in values) else None
    if isinstance(formula, Implication):
        antecedent = _formula_constant_value(formula.antecedent)
        consequent = _formula_constant_value(formula.consequent)
        if antecedent is False or consequent is True:
            return True
        if antecedent is True:
            return consequent
        return None
    return None


def _formula_evidence(formula: Formula) -> dict[str, object] | None:
    if _formula_constant_value(formula) is True:
        return {"kind": "boolean_constant", "value": True}
    return None


def _linear_expression_data(expression, symbols: dict[SymbolId, _Symbol]):
    from verity.types import PrimitiveType, RefinementType

    def integer_literal(node):
        if isinstance(node, IRV03Literal):
            type_expr = node.type.base if isinstance(node.type, RefinementType) else node.type
            if isinstance(type_expr, PrimitiveType) and type_expr.name == "Int" and type(node.value) is int:
                return node.value
        if isinstance(node, IRLiteral) and node.type is VerityType.INT and type(node.value) is int:
            return node.value
        return None

    literal = integer_literal(expression)
    if literal is not None:
        return {"kind": "int", "value": literal}
    if isinstance(expression, (IRV03Variable, IRVariable)):
        symbol = symbols.get(expression.symbol_id)
        if symbol is None:
            raise UnsupportedSMTExpression("linear VC references an unknown symbol")
        symbol_type = symbol.type
        if isinstance(symbol_type, RefinementType):
            symbol_type = symbol_type.base
        is_int = (
            symbol_type is VerityType.INT
            or isinstance(symbol_type, PrimitiveType) and symbol_type.name == "Int"
        )
        if not is_int:
            raise UnsupportedSMTExpression("linear VC variables must have Int type")
        return {"kind": "var", "name": f"s{expression.symbol_id.value}"}
    if isinstance(expression, (IRV03Unary, IRUnary)) and expression.operator == "-":
        return {
            "kind": "scale",
            "factor": -1,
            "value": _linear_expression_data(expression.operand, symbols),
        }
    if isinstance(expression, (IRV03Binary, IRBinary)):
        if expression.operator in {"+", "-"}:
            return {
                "kind": "add" if expression.operator == "+" else "sub",
                "left": _linear_expression_data(expression.left, symbols),
                "right": _linear_expression_data(expression.right, symbols),
            }
        if expression.operator == "*":
            left_literal = integer_literal(expression.left)
            right_literal = integer_literal(expression.right)
            if left_literal is not None:
                return {
                    "kind": "scale",
                    "factor": left_literal,
                    "value": _linear_expression_data(expression.right, symbols),
                }
            if right_literal is not None:
                return {
                    "kind": "scale",
                    "factor": right_literal,
                    "value": _linear_expression_data(expression.left, symbols),
                }
        raise UnsupportedSMTExpression(
            f"linear VC expression operator {expression.operator!r} is unsupported"
        )
    raise UnsupportedSMTExpression(
        f"linear VC expression {type(expression).__name__} is unsupported"
    )


def _linear_comparison_data(expression, symbols: dict[SymbolId, _Symbol]):
    if isinstance(expression, (IRV03Compare, IRBinary)) and expression.operator in {
        "<", "<=", ">", ">=", "=="
    }:
        operator = expression.operator
    else:
        raise UnsupportedSMTExpression("linear VC requires a supported comparison")
    operators = {"<": "lt", "<=": "le", ">": "gt", ">=": "ge", "==": "eq"}
    return {
        "op": operators[operator],
        "left": _linear_expression_data(expression.left, symbols),
        "right": _linear_expression_data(expression.right, symbols),
    }


def _linear_vc_from_formula(formula, symbols: dict[SymbolId, _Symbol]):
    from verity.types import PrimitiveType, RefinementType
    from verity.verification.proof_checker import (
        UnsupportedProofFragment,
        generate_linear_vc_certificate,
        seal_linear_vc,
    )

    def as_comparison(item):
        if isinstance(item, (Predicate, V03Predicate)):
            return _linear_comparison_data(item.expression, symbols)
        raise UnsupportedSMTExpression("linear VC antecedent must be a comparison")

    assumptions = []
    while isinstance(formula, Implication):
        antecedent = formula.antecedent
        antecedent_items = (
            antecedent.terms if isinstance(antecedent, Conjunction) else (antecedent,)
        )
        for item in antecedent_items:
            if isinstance(item, BoolConstant) and item.value:
                continue
            assumptions.append(as_comparison(item))
        formula = formula.consequent

    if not isinstance(formula, (Predicate, V03Predicate)):
        raise UnsupportedSMTExpression("linear VC goal must be a comparison")
    goal = _linear_comparison_data(formula.expression, symbols)
    variables = []
    for symbol_id, symbol in sorted(symbols.items(), key=lambda item: item[0].value):
        symbol_type = symbol.type
        if isinstance(symbol_type, RefinementType):
            symbol_type = symbol_type.base
        if symbol_type is VerityType.INT or (
            isinstance(symbol_type, PrimitiveType) and symbol_type.name == "Int"
        ):
            variables.append(f"s{symbol_id.value}")
    vc = seal_linear_vc(variables, assumptions, goal)
    try:
        certificate = generate_linear_vc_certificate(vc)
    except UnsupportedProofFragment:
        return None
    if certificate is None:
        return None
    return vc, certificate


def _linear_formula_evidence(formula, symbols: dict[SymbolId, _Symbol]):
    try:
        return _linear_vc_from_formula(formula, symbols)
    except (UnsupportedSMTExpression, TypeError, ValueError, OverflowError):
        return None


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
            formula_data = _formula_evidence(condition.formula)
            formula_hash = None
            proof_object = None
            if formula_data is not None:
                canonical_formula = json.dumps(
                    formula_data, sort_keys=True, separators=(",", ":")
                )
                formula_hash = hashlib.sha256(
                    canonical_formula.encode("utf-8")
                ).hexdigest()
                proof_object = {
                    "kind": "boolean-constant",
                    "formula_sha256": formula_hash,
                }
            else:
                linear_evidence = _linear_formula_evidence(condition.formula, symbols)
                if linear_evidence is not None:
                    formula_data, certificate = linear_evidence
                    canonical_formula = json.dumps(
                        formula_data, sort_keys=True, separators=(",", ":")
                    )
                    formula_hash = hashlib.sha256(
                        canonical_formula.encode("utf-8")
                    ).hexdigest()
                    proof_object = {
                        "kind": "linear-farkas-v1",
                        "formula_sha256": formula_hash,
                        "certificate": certificate,
                    }
            return ObligationReport(
                condition.kind,
                "VERIFIED",
                condition.span,
                formula=formula_data,
                formula_sha256=formula_hash,
                proof_object=proof_object,
            )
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


def _contains_type_variable(type_expr: TypeExpr) -> bool:
    if isinstance(type_expr, TypeVariable):
        return True
    if isinstance(type_expr, AppliedType):
        return any(_contains_type_variable(item) for item in type_expr.arguments)
    if isinstance(type_expr, RefinementType):
        return _contains_type_variable(type_expr.base)
    return False


def _specialize_expression(
    expression,
    substitutions: dict[str, TypeExpr],
):
    if isinstance(expression, IRV03Literal):
        return replace(expression, type=substitute_type(expression.type, substitutions))
    if isinstance(expression, IRV03Variable):
        return replace(expression, type=substitute_type(expression.type, substitutions))
    if isinstance(expression, IRV03Unary):
        return replace(
            expression,
            operand=_specialize_expression(expression.operand, substitutions),
            result_type=substitute_type(expression.result_type, substitutions),
        )
    if isinstance(expression, (IRV03Binary, IRV03Compare)):
        changes = {
            "left": _specialize_expression(expression.left, substitutions),
            "right": _specialize_expression(expression.right, substitutions),
        }
        if isinstance(expression, IRV03Binary):
            changes["result_type"] = substitute_type(
                expression.result_type, substitutions
            )
        return replace(expression, **changes)
    if isinstance(expression, IRV03Call):
        return replace(
            expression,
            type_arguments=tuple(
                substitute_type(item, substitutions)
                for item in expression.type_arguments
            ),
            arguments=tuple(
                _specialize_expression(item, substitutions)
                for item in expression.arguments
            ),
            result_type=substitute_type(expression.result_type, substitutions),
        )
    if isinstance(expression, IRV03Constructor):
        return replace(
            expression,
            arguments=tuple(
                _specialize_expression(item, substitutions)
                for item in expression.arguments
            ),
            result_type=substitute_type(expression.result_type, substitutions),
        )
    if isinstance(expression, IRV03Move):
        return replace(
            expression,
            result_type=substitute_type(expression.result_type, substitutions),
        )
    if isinstance(expression, IRV03Borrow):
        return replace(
            expression,
            result_type=substitute_type(expression.result_type, substitutions),
        )
    if isinstance(expression, IRV03RefinementCheck):
        return replace(
            expression,
            value=_specialize_expression(expression.value, substitutions),
            predicate=_specialize_expression(expression.predicate, substitutions),
            result_type=substitute_type(expression.result_type, substitutions),
        )
    return expression


def _specialize_statements(
    statements: tuple,
    substitutions: dict[str, TypeExpr],
) -> tuple:
    result = []
    for statement in statements:
        if isinstance(statement, IRV03Binding):
            result.append(replace(
                statement,
                type=substitute_type(statement.type, substitutions),
                value=_specialize_expression(statement.value, substitutions),
            ))
        elif isinstance(statement, IRV03Assign):
            result.append(replace(
                statement,
                value=_specialize_expression(statement.value, substitutions),
            ))
        elif isinstance(statement, IRV03Assert):
            result.append(replace(
                statement,
                condition=_specialize_expression(statement.condition, substitutions),
            ))
        elif isinstance(statement, IRV03Return):
            result.append(replace(
                statement,
                value=_specialize_expression(statement.value, substitutions),
            ))
        elif isinstance(statement, IRV03If):
            result.append(replace(
                statement,
                condition=_specialize_expression(statement.condition, substitutions),
                then_body=_specialize_statements(statement.then_body, substitutions),
                else_body=_specialize_statements(statement.else_body, substitutions),
            ))
        elif isinstance(statement, IRV03While):
            result.append(replace(
                statement,
                condition=_specialize_expression(statement.condition, substitutions),
                invariants=tuple(
                    _specialize_expression(item, substitutions)
                    for item in statement.invariants
                ),
                body=_specialize_statements(statement.body, substitutions),
            ))
        elif isinstance(statement, IRV03Match):
            cases = []
            for case in statement.cases:
                pattern = case.pattern
                if isinstance(pattern, IRV03ConstructorPattern):
                    pattern = replace(
                        pattern,
                        binders=tuple(
                            (symbol, substitute_type(field_type, substitutions))
                            for symbol, field_type in pattern.binders
                        ),
                    )
                elif not isinstance(pattern, IRV03WildcardPattern):
                    raise UnsupportedSMTExpression(
                        f"unsupported generic match pattern {type(pattern).__name__}"
                    )
                cases.append(replace(
                    case,
                    pattern=pattern,
                    body=_specialize_statements(case.body, substitutions),
                ))
            result.append(replace(
                statement,
                subject=_specialize_expression(statement.subject, substitutions),
                cases=tuple(cases),
            ))
        elif isinstance(statement, IRV03OwnershipPhi):
            result.append(replace(
                statement,
                condition=_specialize_expression(statement.condition, substitutions),
            ))
        elif isinstance(statement, IRV03Release):
            result.append(statement)
        else:
            raise UnsupportedSMTExpression(
                f"unsupported generic statement {type(statement).__name__}"
            )
    return tuple(result)


def _specialize_generic_function(
    module: IRV03BodyModule,
    function_id,
    type_arguments: tuple[TypeExpr, ...],
):
    header = next(
        item for item in module.declarations.functions
        if item.function_id == function_id
    )
    body = next(item for item in module.bodies if item.function_id == function_id)
    if len(type_arguments) != len(header.type_parameters):
        raise UnsupportedSMTExpression("generic call type-argument arity mismatch")
    if any(_contains_type_variable(item) for item in type_arguments):
        raise UnsupportedSMTExpression("generic call type arguments are not fully concrete")
    substitutions = dict(zip(header.type_parameters, type_arguments))
    specialized_header = replace(
        header,
        type_parameters=(),
        parameter_types=tuple(
            substitute_type(item, substitutions) for item in header.parameter_types
        ),
        result_type=substitute_type(header.result_type, substitutions),
    )
    specialized_body = replace(
        body,
        body=_specialize_statements(body.body, substitutions),
        requires=tuple(
            _specialize_expression(item, substitutions) for item in body.requires
        ),
        ensures=tuple(
            _specialize_expression(item, substitutions) for item in body.ensures
        ),
    )
    return specialized_header, specialized_body


def _iter_calls_in_expression(expression):
    if isinstance(expression, IRV03Call):
        yield expression
        for argument in expression.arguments:
            yield from _iter_calls_in_expression(argument)
    elif isinstance(expression, (IRV03Unary, IRV03RefinementCheck)):
        yield from _iter_calls_in_expression(
            expression.operand if isinstance(expression, IRV03Unary) else expression.value
        )
        if isinstance(expression, IRV03RefinementCheck):
            yield from _iter_calls_in_expression(expression.predicate)
    elif isinstance(expression, (IRV03Binary, IRV03Compare)):
        yield from _iter_calls_in_expression(expression.left)
        yield from _iter_calls_in_expression(expression.right)
    elif isinstance(expression, IRV03Constructor):
        for argument in expression.arguments:
            yield from _iter_calls_in_expression(argument)


def _iter_calls_in_statements(statements: tuple):
    for statement in statements:
        if isinstance(statement, (IRV03Binding, IRV03Assign)):
            yield from _iter_calls_in_expression(statement.value)
        elif isinstance(statement, IRV03Assert):
            yield from _iter_calls_in_expression(statement.condition)
        elif isinstance(statement, IRV03Return):
            yield from _iter_calls_in_expression(statement.value)
        elif isinstance(statement, IRV03If):
            yield from _iter_calls_in_expression(statement.condition)
            yield from _iter_calls_in_statements(statement.then_body)
            yield from _iter_calls_in_statements(statement.else_body)
        elif isinstance(statement, IRV03While):
            yield from _iter_calls_in_expression(statement.condition)
            for invariant in statement.invariants:
                yield from _iter_calls_in_expression(invariant)
            yield from _iter_calls_in_statements(statement.body)
        elif isinstance(statement, IRV03Match):
            yield from _iter_calls_in_expression(statement.subject)
            for case in statement.cases:
                yield from _iter_calls_in_statements(case.body)
        elif isinstance(statement, IRV03OwnershipPhi):
            yield from _iter_calls_in_expression(statement.condition)


def _collect_generic_call_instances(
    module: IRV03BodyModule,
) -> dict[object, set[tuple[TypeExpr, ...]]]:
    """Find concrete generic instances, including calls inside specialized generics."""
    headers = {item.function_id: item for item in module.declarations.functions}
    instances: dict[object, set[tuple[TypeExpr, ...]]] = {}
    pending: list[tuple[object, tuple[TypeExpr, ...]]] = []

    def calls_in_body(body) -> list[IRV03Call]:
        expressions = (*body.requires, *body.ensures)
        result = [
            call
            for expression in expressions
            for call in _iter_calls_in_expression(expression)
        ]
        result.extend(_iter_calls_in_statements(body.body))
        return result

    for body in module.bodies:
        caller = headers[body.function_id]
        if caller.type_parameters:
            continue
        for call in calls_in_body(body):
            callee = headers.get(call.function_id)
            if callee is None or not callee.type_parameters:
                continue
            if len(call.type_arguments) != len(callee.type_parameters):
                continue
            if any(_contains_type_variable(item) for item in call.type_arguments):
                continue
            key = (call.function_id, call.type_arguments)
            if call.type_arguments not in instances.setdefault(call.function_id, set()):
                instances[call.function_id].add(call.type_arguments)
                pending.append(key)

    visited: set[tuple[object, tuple[TypeExpr, ...]]] = set()
    while pending and len(visited) < 256:
        function_id, type_arguments = pending.pop(0)
        key = (function_id, type_arguments)
        if key in visited:
            continue
        visited.add(key)
        try:
            _, specialized_body = _specialize_generic_function(
                module, function_id, type_arguments
            )
        except (UnsupportedSMTExpression, ValueError, TypeError):
            continue
        for call in calls_in_body(specialized_body):
            callee = headers.get(call.function_id)
            if callee is None or not callee.type_parameters:
                continue
            if len(call.type_arguments) != len(callee.type_parameters):
                continue
            if any(_contains_type_variable(item) for item in call.type_arguments):
                continue
            if call.type_arguments not in instances.setdefault(call.function_id, set()):
                instances[call.function_id].add(call.type_arguments)
                pending.append((call.function_id, call.type_arguments))
    return instances


def _expression_uses_ownership(expression) -> bool:
    if isinstance(expression, (IRV03Move, IRV03Borrow)):
        return True
    if isinstance(expression, IRV03Call):
        return any(_expression_uses_ownership(item) for item in expression.arguments)
    if isinstance(expression, IRV03Constructor):
        return any(_expression_uses_ownership(item) for item in expression.arguments)
    if isinstance(expression, IRV03Unary):
        return _expression_uses_ownership(expression.operand)
    if isinstance(expression, (IRV03Binary, IRV03Compare)):
        return (
            _expression_uses_ownership(expression.left)
            or _expression_uses_ownership(expression.right)
        )
    if isinstance(expression, IRV03RefinementCheck):
        return (
            _expression_uses_ownership(expression.value)
            or _expression_uses_ownership(expression.predicate)
        )
    return False


def _body_uses_ownership(statements: tuple) -> bool:
    for statement in statements:
        if isinstance(statement, (IRV03Release, IRV03OwnershipPhi)):
            return True
        if isinstance(statement, (IRV03Binding, IRV03Assign)):
            if _expression_uses_ownership(statement.value):
                return True
        elif isinstance(statement, IRV03Assert):
            if _expression_uses_ownership(statement.condition):
                return True
        elif isinstance(statement, IRV03Return):
            if _expression_uses_ownership(statement.value):
                return True
        elif isinstance(statement, IRV03If):
            if (
                _expression_uses_ownership(statement.condition)
                or _body_uses_ownership(statement.then_body)
                or _body_uses_ownership(statement.else_body)
            ):
                return True
        elif isinstance(statement, IRV03While):
            if (
                _expression_uses_ownership(statement.condition)
                or any(_expression_uses_ownership(item) for item in statement.invariants)
                or _body_uses_ownership(statement.body)
            ):
                return True
        elif isinstance(statement, IRV03Match) and (
            _expression_uses_ownership(statement.subject)
            or any(_body_uses_ownership(case.body) for case in statement.cases)
        ):
            return True
    return False


def verify_body_module_v03(
    module: IRV03BodyModule,
    *,
    timeout_ms: int = 5_000,
) -> ModuleVerificationReport:
    """Verify typed IR v0.3 bodies in the initial primitive proof profile."""
    if type(timeout_ms) is not int or timeout_ms <= 0:
        raise ValueError("timeout_ms must be a positive integer")
    external_headers = [
        item for item in module.declarations.functions
        if item.external_alias is not None
    ]
    if external_headers:
        external_names = ", ".join(
            f"{item.external_alias}.{item.external_name} "
            f"(trust={item.external_trust})"
            for item in external_headers
        )
        reason = (
            "external Python implementations are outside the verified proof "
            f"profile: {external_names}"
        )
        headers = {
            item.function_id: item.name for item in module.declarations.functions
        }
        reports = tuple(
            VerificationReport(
                headers.get(body.function_id, f"function#{body.function_id.value}"),
                "UNKNOWN",
                False,
                (),
                (reason,),
            )
            for body in module.bodies
        )
        assumptions = tuple(
            ExternalAssumptionReport(
                item.external_contract_id or "",
                item.external_alias or "",
                item.external_module or "",
                item.external_name or "",
                item.external_trust or "",
                tuple(sorted(item.effects)),
                item.external_requires or (),
                item.external_ensures or (),
            )
            for item in external_headers
        )
        return ModuleVerificationReport(
            "UNKNOWN", reports, timeout_ms=timeout_ms, ir_version="0.3",
            external_assumptions=assumptions,
        )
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
    verified_callees: set[tuple[object, tuple[TypeExpr, ...]]] = set()
    recursive_component_reasons: dict[object, tuple[str, ...]] = {}
    generic_instances = _collect_generic_call_instances(module)
    for component in graph.recursive_components:
        reasons = validate_structural_recursion_v03(module, component)
        for recursive_function_id in component:
            recursive_component_reasons[recursive_function_id] = reasons
        if not reasons:
            for recursive_function_id in component:
                recursive_header = headers[recursive_function_id]
                if recursive_header.type_parameters:
                    verified_callees.update(
                        (recursive_function_id, type_arguments)
                        for type_arguments in generic_instances.get(
                            recursive_function_id, set()
                        )
                    )
                else:
                    verified_callees.add((recursive_function_id, ()))
    adt_context = _ADTContext(module, z3)

    def verify_one(
        proof_module: IRV03BodyModule,
        proof_body,
        proof_header,
    ) -> VerificationReport:
        try:
            wp_result = generate_weakest_preconditions_v03(
                proof_module,
                proof_body,
                verified_callees=frozenset(verified_callees),
                header_override=proof_header,
            )
        except WPGenerationError as exc:
            return VerificationReport(
                proof_header.name, "UNKNOWN", False, (), (str(exc),)
            )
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
        if _body_uses_ownership(proof_body.body):
            try:
                ownership_trace = extract_and_seal_ownership_trace(
                    proof_module, proof_header.function_id.value
                )
                check_sealed_ownership_trace(
                    ownership_trace,
                    expected_ir_sha256=ownership_trace["ir_sha256"],
                    expected_function_id=proof_header.function_id.value,
                )
                ownership_obligation = ObligationReport(
                    "ownership_state",
                    "VERIFIED",
                    proof_header.span,
                    reason=(
                        "independent ownership transition kernel accepted a trace "
                        "reconstructed from validated typed IR"
                    ),
                )
            except UnsupportedOwnershipIR as exc:
                ownership_obligation = ObligationReport(
                    "ownership_state",
                    "UNKNOWN",
                    proof_header.span,
                    reason=f"ownership trace extraction is incomplete: {exc}",
                )
            except (TypeError, ValueError, OverflowError) as exc:
                ownership_obligation = ObligationReport(
                    "ownership_state",
                    "UNKNOWN",
                    proof_header.span,
                    reason=f"ownership proof kernel could not validate the IR trace: {exc}",
                )
            obligations = (*obligations, ownership_obligation)
        if proof_header.function_id in recursive_component_reasons and not recursive_component_reasons[proof_header.function_id]:
            obligations = (
                *obligations,
                ObligationReport(
                    "structural_recursion",
                    "VERIFIED",
                    proof_header.span,
                    reason="all recursive calls pass pattern-bound fields from the same finite inductive ADT family",
                ),
            )
        if proof_header.effects:
            obligations = (
                *obligations,
                ObligationReport(
                    "effect_row",
                    "VERIFIED",
                    proof_header.span,
                    reason="typed IR v0.3 validated call effects against the enclosing effect row",
                ),
            )
        if any(item.status == "FAILED" for item in obligations):
            status = "FAILED"
        elif (
            not wp_result.complete
            or any(item.status == "UNKNOWN" for item in obligations)
        ):
            status = "UNKNOWN"
        else:
            status = "VERIFIED"
        return VerificationReport(
            proof_header.name,
            status,
            wp_result.complete,
            obligations,
            tuple(dict.fromkeys(wp_result.unsupported)),
        )

    for function_id in graph.verification_order:
        body = bodies[function_id]
        header = headers[function_id]
        if function_id in recursive_ids and recursive_component_reasons.get(function_id):
            reports_by_id[function_id] = VerificationReport(
                header.name,
                "UNKNOWN",
                False,
                (),
                recursive_component_reasons[function_id],
            )
            continue

        if header.type_parameters:
            instances = sorted(
                generic_instances.get(function_id, set()), key=repr
            )
            if not instances:
                reports_by_id[function_id] = VerificationReport(
                    header.name,
                    "UNKNOWN",
                    False,
                    (),
                    (
                        (
                            "generic function has no concrete monomorphic call-site "
                            "instantiation to verify"
                        ),
                    ),
                )
                continue
            specialization_reports: list[VerificationReport] = []
            for type_arguments in instances:
                try:
                    specialized_header, specialized_body = _specialize_generic_function(
                        module, function_id, type_arguments
                    )
                except (UnsupportedSMTExpression, ValueError, TypeError) as exc:
                    specialization_reports.append(
                        VerificationReport(
                            header.name,
                            "UNKNOWN",
                            False,
                            (),
                            (f"generic specialization failed: {exc}",),
                        )
                    )
                    continue
                specialization_report = verify_one(
                    module, specialized_body, specialized_header
                )
                specialization_reports.append(specialization_report)
                if specialization_report.status == "VERIFIED":
                    verified_callees.add((function_id, type_arguments))

            if any(item.status == "FAILED" for item in specialization_reports):
                aggregate_status = "FAILED"
            elif any(item.status == "UNKNOWN" for item in specialization_reports):
                aggregate_status = "UNKNOWN"
            else:
                aggregate_status = "VERIFIED"
            reports_by_id[function_id] = VerificationReport(
                header.name,
                aggregate_status,
                all(item.complete for item in specialization_reports),
                tuple(
                    obligation
                    for item in specialization_reports
                    for obligation in item.obligations
                ),
                tuple(dict.fromkeys(
                    unsupported
                    for item in specialization_reports
                    for unsupported in item.unsupported
                )),
            )
            continue

        report = verify_one(module, body, header)
        reports_by_id[function_id] = report
        if report.status == "VERIFIED":
            verified_callees.add((function_id, ()))

    # A mutually recursive induction component is accepted only as a whole.
    # A sibling must not retain VERIFIED when another member fails or is UNKNOWN.
    for component in graph.recursive_components:
        component_reports = [reports_by_id[item] for item in component]
        if any(item.status != "VERIFIED" for item in component_reports):
            for item in component:
                current = reports_by_id[item]
                if current.status == "VERIFIED":
                    reports_by_id[item] = VerificationReport(
                        current.function,
                        "UNKNOWN",
                        False,
                        current.obligations,
                        tuple(dict.fromkeys((
                            *current.unsupported,
                            "mutually recursive induction component did not verify every member",
                        ))),
                    )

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
