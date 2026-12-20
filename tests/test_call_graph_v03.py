from __future__ import annotations

from verity.frontend.parser import parse_ast
from verity.ir_v03_lowering import lower_ast_v03
from verity.verification.call_graph_v03 import build_call_graph_v03


def test_call_graph_orders_callees_before_callers() -> None:
    module = lower_ast_v03(
        parse_ast(
            """module call_graph_order

fn leaf(value: Int) -> Int:
    return value

fn middle(value: Int) -> Int:
    return leaf(value)

fn root(value: Int) -> Int:
    return middle(value)
"""
        )
    )

    graph = build_call_graph_v03(module)
    positions = {function_id: index for index, function_id in enumerate(graph.verification_order)}
    by_name = {
        header.name: header.function_id for header in module.declarations.functions
    }

    assert positions[by_name["leaf"]] < positions[by_name["middle"]]
    assert positions[by_name["middle"]] < positions[by_name["root"]]
    assert graph.recursive_components == ()


def test_call_graph_identifies_direct_recursion() -> None:
    module = lower_ast_v03(
        parse_ast(
            """module call_graph_recursive

fn loop(value: Int) -> Int:
    return loop(value)
"""
        )
    )

    graph = build_call_graph_v03(module)

    assert graph.recursive_components == ((module.declarations.functions[0].function_id,),)


def test_call_graph_identifies_mutual_recursion() -> None:
    module = lower_ast_v03(
        parse_ast(
            """module call_graph_mutual

fn first(value: Int) -> Int:
    return second(value)

fn second(value: Int) -> Int:
    return first(value)
"""
        )
    )

    graph = build_call_graph_v03(module)

    assert len(graph.recursive_components) == 1
    assert set(graph.recursive_components[0]) == {
        item.function_id for item in module.declarations.functions
    }
