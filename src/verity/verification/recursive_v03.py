"""Structural termination checks for recursive typed-IR v0.3 components.

The accepted rule is deliberately narrow: every recursive call in a component
must pass a pattern-bound field of the same mutually recursive ADT family to
the target function's unique recursive parameter. This is a well-founded
structural descent rule for finite inductive ADTs, not a general termination
prover.
"""
from __future__ import annotations

from verity.ir_v03 import FunctionId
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
)
from verity.types import AppliedType, RefinementType, TypeExpr, TypeVariable


def _base(value: TypeExpr) -> TypeExpr:
    return value.base if isinstance(value, RefinementType) else value


def _recursive_adt_families(module: IRV03BodyModule) -> dict[str, frozenset[str]]:
    names = {item.name for item in module.declarations.type_constructors}
    graph = {name: set() for name in names}
    for constructor in module.declarations.data_constructors:
        if constructor.parent_type not in graph:
            continue
        for field_type in constructor.field_types:
            field = _base(field_type)
            if isinstance(field, AppliedType) and field.constructor in names:
                graph[constructor.parent_type].add(field.constructor)

    index = 0
    stack: list[str] = []
    on_stack: set[str] = set()
    indices: dict[str, int] = {}
    lowlinks: dict[str, int] = {}
    components: list[tuple[str, ...]] = []

    def visit(node: str) -> None:
        nonlocal index
        indices[node] = lowlinks[node] = index
        index += 1
        stack.append(node)
        on_stack.add(node)
        for target in sorted(graph[node]):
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
            components.append(tuple(sorted(component)))

    for name in sorted(names):
        if name not in indices:
            visit(name)

    result: dict[str, frozenset[str]] = {}
    for component in components:
        if len(component) > 1 or component[0] in graph[component[0]]:
            family = frozenset(component)
            for name in component:
                result[name] = family
    return result


def validate_structural_recursion_v03(
    module: IRV03BodyModule, component: tuple[FunctionId, ...]
) -> tuple[str, ...]:
    """Return reasons a recursive SCC is outside the checked structural rule."""
    headers = {item.function_id: item for item in module.declarations.functions}
    bodies = {item.function_id: item for item in module.bodies}
    family_by_type = _recursive_adt_families(module)
    reasons: list[str] = []
    recursive_parameter: dict[FunctionId, tuple[tuple[int, ...], frozenset[str]]] = {}

    for function_id in component:
        header = headers.get(function_id)
        body = bodies.get(function_id)
        if header is None or body is None:
            reasons.append(f"recursive function {function_id.value} has no unique body")
            continue
        positions = [
            index
            for index, parameter_type in enumerate(header.parameter_types)
            if isinstance(_base(parameter_type), AppliedType)
            and _base(parameter_type).constructor in family_by_type
        ]
        if not positions:
            reasons.append(
                f"{header.name}: structural recursion requires at least one parameter "
                "from a recursive ADT family"
            )
            continue
        families = {
            family_by_type[_base(header.parameter_types[position]).constructor]
            for position in positions
        }
        if len(families) != 1:
            reasons.append(
                f"{header.name}: all structural parameters must belong to one recursive ADT family"
            )
            continue
        recursive_parameter[function_id] = (tuple(positions), next(iter(families)))
        if any(_contains_component_call(item, set(component)) for item in (*body.requires, *body.ensures)):
            reasons.append(f"{header.name}: recursive calls in contracts are unsupported")

    if reasons or len(recursive_parameter) != len(component):
        return tuple(dict.fromkeys(reasons or ["recursive component has an unsupported signature"]))

    family_sets = {family for _, family in recursive_parameter.values()}
    position_sets = {positions for positions, _ in recursive_parameter.values()}
    if len(family_sets) != 1:
        return ("recursive function component spans unrelated recursive ADT families",)
    if len(position_sets) != 1:
        return ("recursive function component must preserve structural parameter positions",)

    component_ids = set(component)
    for function_id in component:
        header = headers[function_id]
        body = bodies[function_id]
        parameter_indices, family = recursive_parameter[function_id]
        structural_subjects = {
            body.parameter_symbols[position]: position
            for position in parameter_indices
        }
        descended: dict[object, int] = {}

        def check_expression(
            expression,
            current_descended: dict[object, int],
            _component_ids=component_ids,
            _headers=headers,
            _recursive_parameter=recursive_parameter,
            _family=family,
            _header=header,
        ) -> None:
            if isinstance(expression, IRV03Call):
                if expression.function_id in _component_ids:
                    target_header = _headers[expression.function_id]
                    target_indices, target_family = _recursive_parameter[expression.function_id]
                    if target_family != _family:
                        reasons.append(
                            f"{_header.name}: recursive call crosses unrelated ADT families"
                        )
                    elif _header.type_parameters and (
                        len(expression.type_arguments) != len(target_header.type_parameters)
                        or expression.type_arguments
                        != tuple(TypeVariable(name) for name in _header.type_parameters)
                    ):
                        reasons.append(
                            f"{_header.name}: recursive generic calls must preserve the component's type parameters"
                        )
                    elif not _header.type_parameters and expression.type_arguments:
                        reasons.append(
                            f"{_header.name}: monomorphic recursive calls cannot change type arguments"
                        )
                    elif any(index >= len(expression.arguments) for index in target_indices):
                        reasons.append(
                            f"{_header.name}: recursive call omits a structural argument"
                        )
                    else:
                        for target_index in target_indices:
                            argument = expression.arguments[target_index]
                            if (
                                not isinstance(argument, IRV03Variable)
                                or current_descended.get(argument.symbol_id) != target_index
                            ):
                                reasons.append(
                                    f"{_header.name}: recursive call to {target_header.name} "
                                    "must pass a pattern-bound recursive field descended "
                                    "from the corresponding structural parameter"
                                )
                for argument in expression.arguments:
                    check_expression(argument, current_descended)
            elif isinstance(expression, IRV03Constructor):
                for argument in expression.arguments:
                    check_expression(argument, current_descended)
            elif isinstance(expression, IRV03Unary):
                check_expression(expression.operand, current_descended)
            elif isinstance(expression, (IRV03Binary, IRV03Compare)):
                check_expression(expression.left, current_descended)
                check_expression(expression.right, current_descended)
            elif isinstance(expression, IRV03RefinementCheck):
                check_expression(expression.value, current_descended)
                check_expression(expression.predicate, current_descended)
            elif isinstance(expression, (IRV03Literal, IRV03Variable, IRV03Move, IRV03Borrow)):
                return
            else:
                # Never silently accept a new IR expression form: it may hide
                # a recursive call whose structural argument has not descended.
                reasons.append(
                    f"{_header.name}: unsupported expression in structural termination check: "
                    f"{type(expression).__name__}"
                )

        def check_statements(
            statements,
            current_descended: dict[object, int],
            _structural_subjects=structural_subjects,
            _family=family,
            _header=header,
        ) -> None:
            for statement in statements:
                if isinstance(statement, (IRV03Binding, IRV03Assign)):
                    check_expression(statement.value, current_descended)
                elif isinstance(statement, IRV03Assert):
                    check_expression(statement.condition, current_descended)
                elif isinstance(statement, IRV03Return):
                    check_expression(statement.value, current_descended)
                elif isinstance(statement, IRV03If):
                    check_expression(statement.condition, current_descended)
                    check_statements(statement.then_body, dict(current_descended))
                    check_statements(statement.else_body, dict(current_descended))
                elif isinstance(statement, IRV03While):
                    check_expression(statement.condition, current_descended)
                    for invariant in statement.invariants:
                        check_expression(invariant, current_descended)
                    check_statements(statement.body, dict(current_descended))
                elif isinstance(statement, IRV03Match):
                    check_expression(statement.subject, current_descended)
                    subject_position = (
                        _structural_subjects.get(statement.subject.symbol_id)
                        if isinstance(statement.subject, IRV03Variable)
                        else None
                    )
                    subject_is_structural = (
                        subject_position is not None
                        and isinstance(_base(statement.subject.type), AppliedType)
                        and _base(statement.subject.type).constructor in _family
                    )
                    for case in statement.cases:
                        case_descended = dict(current_descended)
                        if subject_is_structural:
                            for symbol, binder_type in getattr(case.pattern, "binders", ()):
                                binder = _base(binder_type)
                                if isinstance(binder, AppliedType) and binder.constructor in _family:
                                    case_descended[symbol] = subject_position
                                    _structural_subjects[symbol] = subject_position
                        check_statements(case.body, case_descended)
                elif isinstance(statement, IRV03OwnershipPhi):
                    check_expression(statement.condition, current_descended)
                elif isinstance(statement, IRV03Release):
                    continue
                else:
                    # Exhaustiveness is part of the termination proof. A new
                    # statement node must be reviewed before it can participate
                    # in a recursive component.
                    reasons.append(
                        f"{_header.name}: unsupported statement in structural termination check: "
                        f"{type(statement).__name__}"
                    )

        check_statements(body.body, descended)

    return tuple(dict.fromkeys(reasons))


def _contains_component_call(expression, component: set[FunctionId]) -> bool:
    if isinstance(expression, IRV03Call):
        return expression.function_id in component or any(
            _contains_component_call(item, component) for item in expression.arguments
        )
    if isinstance(expression, IRV03Constructor):
        return any(_contains_component_call(item, component) for item in expression.arguments)
    if isinstance(expression, IRV03Unary):
        return _contains_component_call(expression.operand, component)
    if isinstance(expression, (IRV03Binary, IRV03Compare)):
        return (
            _contains_component_call(expression.left, component)
            or _contains_component_call(expression.right, component)
        )
    if isinstance(expression, IRV03RefinementCheck):
        return (
            _contains_component_call(expression.value, component)
            or _contains_component_call(expression.predicate, component)
        )
    return False
