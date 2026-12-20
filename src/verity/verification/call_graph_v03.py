"""Deterministic call-graph analysis for typed IR v0.3.

This module computes dependencies and recursive components only. It does not
prove contracts or authorize a caller to consume a callee's postcondition.
"""
from __future__ import annotations

from dataclasses import dataclass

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
    IRV03Expression,
    IRV03If,
    IRV03Literal,
    IRV03Match,
    IRV03Move,
    IRV03RefinementCheck,
    IRV03Return,
    IRV03Statement,
    IRV03Unary,
    IRV03While,
)


@dataclass(frozen=True, slots=True)
class CallGraphV03:
    """Call edges and a callee-before-caller order for an acyclic module."""

    edges: tuple[tuple[FunctionId, tuple[FunctionId, ...]], ...]
    strongly_connected_components: tuple[tuple[FunctionId, ...], ...]
    verification_order: tuple[FunctionId, ...]

    @property
    def recursive_components(self) -> tuple[tuple[FunctionId, ...], ...]:
        edges = dict(self.edges)
        return tuple(
            component
            for component in self.strongly_connected_components
            if len(component) > 1
            or (len(component) == 1 and component[0] in edges[component[0]])
        )


def _calls_in_expression(expression: IRV03Expression) -> set[FunctionId]:
    found: set[FunctionId] = set()
    if isinstance(expression, IRV03Call):
        found.add(expression.function_id)
        for argument in expression.arguments:
            found.update(_calls_in_expression(argument))
    elif isinstance(expression, IRV03Constructor):
        for argument in expression.arguments:
            found.update(_calls_in_expression(argument))
    elif isinstance(expression, IRV03Unary):
        found.update(_calls_in_expression(expression.operand))
    elif isinstance(expression, (IRV03Binary, IRV03Compare)):
        found.update(_calls_in_expression(expression.left))
        found.update(_calls_in_expression(expression.right))
    elif isinstance(expression, IRV03RefinementCheck):
        found.update(_calls_in_expression(expression.value))
        found.update(_calls_in_expression(expression.predicate))
    elif isinstance(expression, (IRV03Literal, IRV03Move, IRV03Borrow)):
        pass
    return found


def _calls_in_statements(statements: tuple[IRV03Statement, ...]) -> set[FunctionId]:
    found: set[FunctionId] = set()
    for statement in statements:
        if isinstance(statement, (IRV03Binding, IRV03Assign, IRV03Return)):
            found.update(_calls_in_expression(statement.value))
        elif isinstance(statement, IRV03Assert):
            found.update(_calls_in_expression(statement.condition))
        elif isinstance(statement, IRV03If):
            found.update(_calls_in_expression(statement.condition))
            found.update(_calls_in_statements(statement.then_body))
            found.update(_calls_in_statements(statement.else_body))
        elif isinstance(statement, IRV03While):
            found.update(_calls_in_expression(statement.condition))
            for invariant in statement.invariants:
                found.update(_calls_in_expression(invariant))
            found.update(_calls_in_statements(statement.body))
        elif isinstance(statement, IRV03Match):
            found.update(_calls_in_expression(statement.subject))
            for case in statement.cases:
                found.update(_calls_in_statements(case.body))
    return found


def build_call_graph_v03(module: IRV03BodyModule) -> CallGraphV03:
    """Build a deterministic graph; reject dangling function references."""
    ids = {item.function_id for item in module.declarations.functions}
    if len(ids) != len(module.declarations.functions):
        raise ValueError("duplicate function identity in call-graph input")
    bodies = {item.function_id: item for item in module.bodies}
    if set(bodies) != ids or len(bodies) != len(module.bodies):
        raise ValueError("call-graph input must contain exactly one body per function")

    edges: dict[FunctionId, tuple[FunctionId, ...]] = {}
    for function_id in sorted(ids):
        body = bodies[function_id]
        calls = _calls_in_statements(body.body)
        for contract_expression in (*body.requires, *body.ensures):
            calls.update(_calls_in_expression(contract_expression))
        if calls - ids:
            raise ValueError("call graph contains an unknown function identity")
        edges[function_id] = tuple(sorted(calls))

    index = 0
    stack: list[FunctionId] = []
    on_stack: set[FunctionId] = set()
    indices: dict[FunctionId, int] = {}
    lowlinks: dict[FunctionId, int] = {}
    components: list[tuple[FunctionId, ...]] = []

    def visit(node: FunctionId) -> None:
        nonlocal index
        indices[node] = lowlinks[node] = index
        index += 1
        stack.append(node)
        on_stack.add(node)
        for target in edges[node]:
            if target not in indices:
                visit(target)
                lowlinks[node] = min(lowlinks[node], lowlinks[target])
            elif target in on_stack:
                lowlinks[node] = min(lowlinks[node], indices[target])
        if lowlinks[node] == indices[node]:
            component: list[FunctionId] = []
            while True:
                item = stack.pop()
                on_stack.remove(item)
                component.append(item)
                if item == node:
                    break
            components.append(tuple(sorted(component)))

    for node in sorted(ids):
        if node not in indices:
            visit(node)

    order: list[FunctionId] = []
    visited: set[FunctionId] = set()

    def order_visit(node: FunctionId) -> None:
        if node in visited:
            return
        visited.add(node)
        for callee in edges[node]:
            order_visit(callee)
        order.append(node)

    for node in sorted(ids):
        order_visit(node)

    return CallGraphV03(
        tuple((node, edges[node]) for node in sorted(edges)),
        tuple(sorted(components, key=lambda item: item[0])),
        tuple(order),
    )
