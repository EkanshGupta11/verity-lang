from __future__ import annotations

import pytest

from verity.frontend.ast import AttributeExpression, module_from_ast
from verity.frontend.parser import VeritySyntaxError, parse_ast, parse_source


def test_parses_simple_typed_function() -> None:
    tree = parse_source(
        """module sample

fn add(a: Int, b: Int) -> Int:
    return a + b
"""
    )
    assert tree.data == "start"


def test_parses_contract_clauses() -> None:
    tree = parse_source(
        """module arithmetic

fn nonnegative_square(value: Int) -> Int:
    requires value >= 0
    ensures result >= 0
    return value * value
"""
    )
    assert tree.data == "start"


def test_parses_immutable_and_mutable_bindings() -> None:
    parse_source(
        """module bindings

fn calculate(value: Int) -> Int:
    let base: Int = value
    var result: Int = base
    result = result + 1
    return result
"""
    )


def test_rejects_missing_return_type() -> None:
    with pytest.raises(VeritySyntaxError):
        parse_source(
            """module invalid

fn broken(value: Int):
    return value
"""
        )


def test_rejects_tab_indentation() -> None:
    with pytest.raises(VeritySyntaxError):
        parse_source("module invalid\n\nfn broken() -> Int:\n\treturn 1\n")


def test_builds_source_located_ast() -> None:
    tree = parse_ast(
        """module sample

fn add(value: Int) -> Int:
    return value + 1
""",
        filename="sample.vpy",
    )
    nodes = []

    def walk(node):
        nodes.append(node)
        for child in node.children:
            walk(child)

    walk(tree)
    function = next(node for node in nodes if node.kind == "function_decl")
    parameter_name = next(
        node for node in nodes
        if node.kind == "token:NAME" and node.value == "value"
    )
    assert tree.kind == "start"
    assert function.span.start_line == 3
    assert parameter_name.span.start_line == 3
    assert function.span.start_offset < function.span.end_offset



def test_syntax_error_exposes_structured_source_coordinates() -> None:
    source = "module sample\n\nfn broken( -> Int:\n"
    with pytest.raises(VeritySyntaxError) as captured:
        parse_source(source, filename="broken.vpy")

    error = captured.value
    assert error.line == 3
    assert error.column is not None
    assert error.end_line == error.line
    assert error.end_column == error.column + 1


def test_tab_indentation_error_exposes_structured_source_coordinates() -> None:
    source = "module sample\n\nfn broken() -> Int:\n\treturn 1\n"
    with pytest.raises(VeritySyntaxError) as captured:
        parse_source(source)

    error = captured.value
    assert error.line == 4
    assert error.column == 1
    assert error.end_line == 4
    assert error.end_column == 2

def test_parser_accepts_import_alias_and_interleaved_declarations() -> None:
    tree = parse_source(
        """module sample

import package.math as math

fn first() -> Int:
    return 1

import package.text

fn second() -> Int:
    return 2
"""
    )
    kinds = [child.data for child in tree.children if hasattr(child, "data")]
    assert kinds.count("import_decl") == 2
    assert kinds.count("function_decl") == 2


@pytest.mark.parametrize(
    "source",
    [
        "module sample\n\nfn empty() -> Int:\n",
        "module sample\n\nfn broken(value: Int) -> Int:\n    if value > 0:\n    return value\n",
        "module sample\n\nfn broken(value: Int) -> Int:\n    while value > 0:\n    return value\n",
    ],
)
def test_rejects_empty_required_suite(source: str) -> None:
    with pytest.raises(VeritySyntaxError):
        parse_source(source)


def test_parser_accepts_recursive_unary_operators() -> None:
    parse_source(
        """module unary

fn negate(value: Int) -> Int:
    return --value
"""
    )
    parse_source(
        """module boolean

fn invert(value: Bool) -> Bool:
    return not not value
"""
    )


@pytest.mark.parametrize(
    "expression",
    ["00", "01", "123"],
)
def test_integer_literal_lexical_policy(expression: str) -> None:
    source = f"module numbers\n\nfn value() -> Int:\n    return {expression}\n"
    if expression == "123":
        parse_source(source)
    else:
        with pytest.raises(VeritySyntaxError):
            parse_source(source)


def test_parser_rejects_chained_comparison() -> None:
    source = (
        "module comparisons\n\n"
        "fn invalid(a: Int, b: Int, c: Int) -> Bool:\n"
        "    return a < b < c\n"
    )
    with pytest.raises(VeritySyntaxError):
        parse_source(source)

def test_module_ast_exposes_module_path_and_import_aliases() -> None:
    from verity.frontend.ast import module_from_ast

    root = parse_ast(
        """module application.core

import collections.helpers as helpers
import platform.runtime

fn main() -> Int:
    return 0
"""
    )
    module = module_from_ast(root)

    assert module.module_path == ("application", "core")
    assert [item.module_path for item in module.imports] == [
        ("collections", "helpers"),
        ("platform", "runtime"),
    ]
    assert [item.alias for item in module.imports] == ["helpers", None]
    assert len(module.declarations) == 1
    assert module.imports[0].span.start_line == 3


def test_module_ast_rejects_non_compilation_unit() -> None:
    import pytest

    from verity.frontend.ast import ASTNode, SourceSpan, module_from_ast

    span = SourceSpan(1, 1, 1, 1, 0, 0)
    with pytest.raises(ValueError, match="compilation-unit"):
        module_from_ast(ASTNode("not_start", (), span))



def test_builds_typed_expression_nodes_with_source_spans() -> None:
    from verity.frontend.ast import (
        BinaryExpression,
        ComparisonExpression,
        IntegerLiteral,
        NameExpression,
        UnaryExpression,
        expression_from_ast,
    )

    root = parse_ast(
        """module expressions

fn calculate(value: Int) -> Bool:
    return -(value + 2) <= 0
"""
    )
    nodes = []

    def walk(node):
        nodes.append(node)
        for child in node.children:
            walk(child)

    walk(root)
    comparison = next(node for node in nodes if node.kind == "compare")
    typed = expression_from_ast(comparison)
    assert isinstance(typed, ComparisonExpression)
    assert typed.operator == "<="
    assert isinstance(typed.left, UnaryExpression)
    assert typed.left.operator == "-"
    assert isinstance(typed.left.operand, BinaryExpression)
    assert typed.left.operand.operator == "+"
    assert isinstance(typed.left.operand.left, NameExpression)
    assert typed.left.operand.left.name == "value"
    assert isinstance(typed.left.operand.right, IntegerLiteral)
    assert typed.span.start_line == 4
    assert typed.left.span.start_line == 4


def test_typed_expression_conversion_rejects_non_expression_nodes() -> None:
    import pytest

    from verity.frontend.ast import expression_from_ast

    root = parse_ast("module sample\n")
    with pytest.raises(ValueError, match="unsupported expression"):
        expression_from_ast(root)



def test_module_ast_exposes_typed_function_declarations() -> None:
    from verity.frontend.ast import (
        FunctionDeclaration,
        ReturnStatement,
        module_from_ast,
    )

    module = module_from_ast(
        parse_ast(
            """module typed

fn add(left: Int, right: Int) -> Int:
    requires left >= 0
    ensures result > left
    return left + right
"""
        )
    )
    function = module.declarations[0]
    assert isinstance(function, FunctionDeclaration)
    assert function.name == "add"
    assert function.return_type == "Int"
    assert [(item.name, item.type_name) for item in function.parameters] == [
        ("left", "Int"),
        ("right", "Int"),
    ]
    assert all(item.type_reference is not None for item in function.parameters)
    assert function.return_type_reference is not None
    assert function.return_type_reference.name == "Int"
    assert len(function.requires) == 1
    assert len(function.ensures) == 1
    assert isinstance(function.body[0], ReturnStatement)


def test_typed_statement_conversion_preserves_nested_control_flow() -> None:
    from verity.frontend.ast import IfStatement, WhileStatement, module_from_ast

    module = module_from_ast(
        parse_ast(
            """module control

fn run(flag: Bool, count: Int) -> Int:
    if flag:
        var value: Int = count
        value = value - 1
    else:
        assert count >= 0
    while count > 0:
        invariant count >= 0
        count = count - 1
    return count
"""
        )
    )
    function = module.declarations[0]
    branch = function.body[0]
    loop = function.body[1]
    assert isinstance(branch, IfStatement)
    assert len(branch.then_body) == 2
    assert len(branch.else_body) == 1
    assert isinstance(loop, WhileStatement)
    assert len(loop.invariants) == 1
    assert len(loop.body) == 1



def test_tokenizer_exposes_stable_categories_and_exact_lexemes() -> None:
    from verity.frontend.parser import tokenize_source
    from verity.frontend.tokens import TokenKind

    source = """module sample
fn calculate(value: Int) -> Int:
    let total: Int = 42 # ignored comment
    return total + value
"""
    tokens = tokenize_source(source)
    pairs = [(token.kind, token.lexeme) for token in tokens]

    assert (TokenKind.KEYWORD, "module") in pairs
    assert (TokenKind.IDENTIFIER, "sample") in pairs
    assert (TokenKind.INTEGER, "42") in pairs
    assert (TokenKind.OPERATOR, "+") in pairs
    assert (TokenKind.OPERATOR, "=") in pairs
    assert (TokenKind.OPERATOR, "->") in pairs
    assert (TokenKind.PUNCTUATION, "(") in pairs
    assert all("ignored comment" not in token.lexeme for token in tokens)


def test_tokenizer_reports_half_open_source_spans() -> None:
    from verity.frontend.parser import tokenize_source
    from verity.frontend.tokens import TokenKind

    source = """module sample
fn value() -> Int:
    return 123
"""
    tokens = tokenize_source(source)
    integer = next(token for token in tokens if token.kind is TokenKind.INTEGER)

    assert integer.lexeme == "123"
    assert integer.span.start_offset == source.index("123")
    assert integer.span.end_offset == source.index("123") + 3
    assert (integer.span.start_line, integer.span.start_column) == (3, 12)
    assert (integer.span.end_line, integer.span.end_column) == (3, 15)


def test_tokenizer_exposes_indentation_and_newline_tokens() -> None:
    from verity.frontend.parser import tokenize_source
    from verity.frontend.tokens import TokenKind

    source = """module sample
fn value() -> Int:
    return 1
"""
    tokens = tokenize_source(source)
    kinds = [token.kind for token in tokens]

    assert TokenKind.NEWLINE in kinds
    assert TokenKind.INDENT in kinds
    assert TokenKind.DEDENT in kinds


def test_tokenizer_preserves_escaped_strings_and_keyword_boundaries() -> None:
    from verity.frontend.parser import tokenize_source
    from verity.frontend.tokens import TokenKind

    source = r"""module sample
fn text(modulex: String) -> String:
    return "a\nb"
"""
    tokens = tokenize_source(source)
    string = next(token for token in tokens if token.kind is TokenKind.STRING)
    identifiers = [
        token.lexeme for token in tokens if token.kind is TokenKind.IDENTIFIER
    ]

    assert string.lexeme == chr(34) + "a" + chr(92) + "nb" + chr(34)
    assert "modulex" in identifiers
    assert "module" not in identifiers


def test_tokenizer_rejects_tabs_in_indentation_with_coordinates() -> None:
    from verity.frontend.parser import VeritySyntaxError, tokenize_source

    source = """module sample
fn value() -> Int:
	return 1
"""
    with pytest.raises(VeritySyntaxError) as captured:
        tokenize_source(source)

    assert captured.value.line == 3
    assert captured.value.column == 1


@pytest.mark.parametrize(
    ("expression", "return_type", "parameters"),
    [
        ("1 + 2", "Int", ""),
        ("3 - 1", "Int", ""),
        ("2 * 4", "Int", ""),
        ("8 // 2", "Int", ""),
        ("7 % 3", "Int", ""),
        ("--1", "Int", ""),
        ("(1 + 2) * 3", "Int", ""),
        ("true", "Bool", ""),
        ("false", "Bool", ""),
        ("not false", "Bool", ""),
        ("true and false", "Bool", ""),
        ("true or false", "Bool", ""),
        ("1 == 1", "Bool", ""),
        ("1 != 2", "Bool", ""),
        ("1 < 2", "Bool", ""),
        ("1 <= 2", "Bool", ""),
        ("2 > 1", "Bool", ""),
        ("2 >= 1", "Bool", ""),
        ('"verity"', "String", ""),
        ("input", "Int", "input: Int"),
    ],
)
def test_parser_expression_production_corpus(
    expression: str, return_type: str, parameters: str
) -> None:
    source = (
        "module expression_corpus\n\n"
        f"fn evaluate({parameters}) -> {return_type}:\n"
        f"    return {expression}\n"
    )
    parse_source(source)


def test_parser_accepts_all_top_level_declaration_forms_and_comments() -> None:
    source = """module application.core
# a comment between declarations
import collections.helpers
import platform.runtime as runtime

fn empty() -> Int:
    return 0

import text.codec as codec

fn select(value: Int, enabled: Bool, label: String) -> Int:
    requires value >= 0
    ensures result >= value
    if enabled:
        assert value >= 0
        return value
    else:
        return 0
"""
    tree = parse_source(source)
    kinds = [child.data for child in tree.children if hasattr(child, "data")]

    assert kinds.count("import_decl") == 3
    assert kinds.count("function_decl") == 2


def test_parser_accepts_attribute_expression_for_semantic_resolution() -> None:
    tree = parse_ast(
        """module attributes

fn read(value: Int) -> Int:
    return value.field
"""
    )
    module = module_from_ast(tree)
    expression = module.members[0].body[0].value
    assert isinstance(expression, AttributeExpression)
    assert expression.attribute == "field"


@pytest.mark.parametrize(
    "source",
    [
        """module misplaced_invariant

fn invalid() -> Int:
    invariant true
    return 0
""",
        """module misplaced_else

fn invalid() -> Int:
    else:
        return 0
    return 1
""",
        """module chained_assignment

fn invalid(value: Int) -> Int:
    value = value
    value = value
    return value
""",
    ],
)
def test_parser_rejects_python_only_or_misplaced_constructs(source: str) -> None:
    with pytest.raises(VeritySyntaxError):
        parse_source(source)


@pytest.mark.parametrize(
    "source",
    [
        "fn missing_module() -> Int:\\n    return 0\\n",
        "module first\\nmodule second\\n",
        "import package.tools\\nmodule misplaced\\n",
        "module trailing_comma\\n\\nfn invalid(value: Int,) -> Int:\\n    return value\\n",
        "module single_quote\\n\\nfn invalid() -> String:\\n    return 'not supported'\\n",
    ],
)
def test_parser_rejects_invalid_grammar_boundaries(source: str) -> None:
    with pytest.raises(VeritySyntaxError):
        parse_source(source)


def test_parser_accepts_crlf_line_endings() -> None:
    source = "module windows\r\n\r\nfn value() -> Int:\r\n    return 1\r\n"
    parse_source(source)


def test_tokenizer_reports_invalid_character_coordinates() -> None:
    from verity.frontend.parser import VeritySyntaxError, tokenize_source

    with pytest.raises(VeritySyntaxError) as captured:
        tokenize_source("module sample\n@\n")

    assert captured.value.line == 2
    assert captured.value.column == 1
    assert captured.value.end_line == 2
    assert captured.value.end_column == 2


def test_parser_accepts_optional_return_value_and_invariant_free_loop() -> None:
    source = """module optional_forms

fn partial() -> Int:
    while true:
        return
"""
    parse_source(source)


def test_parser_rejects_python_only_or_misplaced_constructs(source: str) -> None:
    with pytest.raises(VeritySyntaxError):
        parse_source(source)


@pytest.mark.parametrize(
    "source",
    [
        """module late_contract

fn invalid() -> Int:
    assert true
    requires true
    return 0
""",
        """module late_invariant

fn invalid() -> Int:
    while true:
        return 0
        invariant true
    return 1
""",
        """module empty_else

fn invalid(flag: Bool) -> Int:
    if flag:
        return 1
    else:
    return 0
""",
        """module multiline_expression

fn invalid() -> Int:
    return (
        1
    )
""",
    ],
)
def test_parser_rejects_clause_order_empty_else_and_multiline_expression(
    source: str,
) -> None:
    with pytest.raises(VeritySyntaxError):
        parse_source(source)



def test_parses_generic_function_signatures() -> None:
    source = """module generic_functions

fn identity[T](value: T) -> T:
    return value
"""
    module = module_from_ast(parse_ast(source))
    identity = module.declarations[0]

    assert identity.type_parameters == ("T",)
    assert identity.parameters[0].type_reference.name == "T"
    assert identity.return_type_reference.name == "T"


def test_parses_generic_algebraic_data_type_declarations() -> None:
    source = """module collections

type List[T] = Nil | Cons(head: T, tail: List[T])
type Tree[T] = Leaf(value: T) | Node(left: Tree[T], right: Tree[T])

fn identity(value: Int) -> Int:
    return value
"""
    module = module_from_ast(parse_ast(source))
    assert [item.name for item in module.type_declarations] == ["List", "Tree"]
    list_type = module.type_declarations[0]
    assert list_type.type_parameters == ("T",)
    assert [variant.name for variant in list_type.variants] == ["Nil", "Cons"]
    cons = list_type.variants[1]
    assert [field.name for field in cons.fields] == ["head", "tail"]
    assert cons.fields[1].type.name == "List"
    assert cons.fields[1].type.arguments[0].name == "T"


def test_type_declarations_preserve_top_level_source_order() -> None:
    source = """module ordered

fn first() -> Int:
    return 1

type Marker = Start | Stop

import helper.tools as tools
"""
    module = module_from_ast(parse_ast(source))
    assert [type(item).__name__ for item in module.members] == [
        "FunctionDeclaration",
        "AlgebraicTypeDeclaration",
        "ImportDeclaration",
    ]


def test_rejects_malformed_generic_adt_syntax() -> None:
    with pytest.raises(VeritySyntaxError):
        parse_source("module broken\n\ntype List[T] = Cons(value: T, )\n")


def test_parser_accepts_function_call_expressions() -> None:
    root = parse_ast(
        """module calls

fn identity[T](value: T) -> T:
    return value

fn main() -> Int:
    return identity(42)
"""
    )
    from verity.frontend.ast import CallExpression, module_from_ast

    call = module_from_ast(root).declarations[1].body[0].value
    assert isinstance(call, CallExpression)
    assert call.name == "identity"
    assert len(call.arguments) == 1


def test_parser_accepts_structural_types_on_local_bindings() -> None:
    root = parse_ast(
        """module local_generic

fn wrap(value: Option[Int]) -> Option[Int]:
    let copy: Option[Int] = value
    return copy
"""
    )
    from verity.frontend.ast import LetStatement, module_from_ast

    binding = module_from_ast(root).declarations[0].body[0]
    assert isinstance(binding, LetStatement)
    assert binding.type_reference is not None
    assert binding.type_reference.name == "Option"
    assert len(binding.type_reference.arguments) == 1


def test_parser_preserves_function_effect_annotations() -> None:
    root = parse_ast(
        """module effects

fn task() -> Int !{IO, Network}:
    return 1
"""
    )
    from verity.frontend.ast import module_from_ast

    function = module_from_ast(root).declarations[0]
    assert function.effects == ("IO", "Network")


def test_parser_builds_typed_match_cases_and_constructor_patterns() -> None:
    root = parse_ast(
        """module match_ast

fn unwrap(value: Option[Int]) -> Int:
    match value:
        case Some(item):
            return item
        case None():
            return 0
"""
    )
    from verity.frontend.ast import ConstructorPattern, MatchStatement, module_from_ast

    statement = module_from_ast(root).declarations[0].body[0]
    assert isinstance(statement, MatchStatement)
    assert isinstance(statement.cases[0].pattern, ConstructorPattern)
    assert statement.cases[0].pattern.name == "Some"
    assert statement.cases[0].pattern.bindings == ("item",)


@pytest.mark.parametrize("ending", ["", "\n", "\r\n"])
def test_parser_accepts_missing_or_existing_terminal_newline(ending: str) -> None:
    source = (
        "module terminal_newline\n\n"
        "fn calculate(value: Int) -> Int:\n"
        "    return value * value"
        + ending
    )
    assert parse_source(source).data == "start"


def test_tokenizer_closes_indentation_when_terminal_newline_is_missing() -> None:
    from verity.frontend.parser import tokenize_source
    from verity.frontend.tokens import TokenKind

    source = "module terminal_newline\nfn calculate() -> Int:\n    return 4"
    kinds = [token.kind for token in tokenize_source(source)]
    assert TokenKind.NEWLINE in kinds
    assert TokenKind.DEDENT in kinds
