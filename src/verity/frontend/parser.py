"""Parser for the initial Verity syntax subset.

This module deliberately stops at syntax analysis. A successful parse is not
a type check, proof, or security assessment.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
import re

from lark import Lark, UnexpectedInput
from lark.indenter import Indenter

from verity.frontend.ast import ASTNode, from_lark


class VerityIndenter(Indenter):
    """Indentation processor for Verity's space-indented block syntax."""

    NL_type = "_NL"
    OPEN_PAREN_types: list[str] = []
    CLOSE_PAREN_types: list[str] = []
    INDENT_type = "_INDENT"
    DEDENT_type = "_DEDENT"
    tab_len = 8


_GRAMMAR = r"""
start: module_decl (_NL | import_decl | function_decl)*

module_decl: "module" qualified_name _NL
import_decl: "import" qualified_name ["as" NAME] _NL

function_decl: "fn" NAME "(" [parameters] ")" "->" type_name ":" _NL _INDENT
               contract_clause*
               statement+
               _DEDENT

parameters: parameter ("," parameter)*
parameter: NAME ":" type_name

?contract_clause: requires_clause | ensures_clause
requires_clause: "requires" expression _NL
ensures_clause: "ensures" expression _NL

?statement: let_stmt
          | var_stmt
          | assignment
          | return_stmt
          | assert_stmt
          | if_stmt
          | while_stmt

let_stmt: "let" NAME ":" type_name "=" expression _NL
var_stmt: "var" NAME ":" type_name "=" expression _NL
assignment: NAME "=" expression _NL
return_stmt: "return" [expression] _NL
assert_stmt: "assert" expression _NL

if_stmt: "if" expression ":" _NL _INDENT statement+ _DEDENT
         [else_clause]
else_clause: "else" ":" _NL _INDENT statement+ _DEDENT

while_stmt: "while" expression ":" _NL _INDENT
            invariant_clause*
            statement+
            _DEDENT
invariant_clause: "invariant" expression _NL

?expression: disjunction
?disjunction: conjunction
            | disjunction "or" conjunction   -> or_op
?conjunction: comparison
            | conjunction "and" comparison   -> and_op
?comparison: sum
           | sum COMP_OP sum                 -> compare
?sum: product
    | sum "+" product                        -> add
    | sum "-" product                        -> subtract
?product: unary
        | product "*" unary                  -> multiply
        | product "//" unary                  -> floor_divide
        | product "%" unary                   -> modulo
?unary: atom
      | "-" unary                            -> negate
      | "not" unary                          -> logical_not
?atom: INTEGER                                -> integer
     | ESCAPED_STRING                         -> string
     | "true"                                -> true
     | "false"                               -> false
     | NAME                                   -> name
     | "(" expression ")"

type_name: "Int"                            -> int_type
         | "Bool"                           -> bool_type
         | "String"                         -> string_type
qualified_name: NAME ("." NAME)*

COMP_OP: "==" | "!=" | "<=" | ">=" | "<" | ">"
NAME: /[A-Za-z_][A-Za-z0-9_]*/
INTEGER: /0|[1-9][0-9]*/
%import common.ESCAPED_STRING
%import common.WS_INLINE
%ignore WS_INLINE
%ignore /#[^\n]*/

_NL: /\r?\n[ ]*/
%declare _INDENT _DEDENT
"""


class VeritySyntaxError(ValueError):
    """A source syntax error with a human-readable location."""


@lru_cache(maxsize=1)
def _parser() -> Lark:
    return Lark(
        _GRAMMAR,
        parser="lalr",
        postlex=VerityIndenter(),
        start="start",
        propagate_positions=True,
        maybe_placeholders=False,
    )


def parse_source(source: str, *, filename: str = "<string>"):
    """Parse Verity source and return a Lark syntax tree.

    Raises:
        VeritySyntaxError: if the source does not conform to the current grammar.
    """
    if re.search(r"(?m)^[ \t]*\t", source):
        raise VeritySyntaxError(f"{filename}: tabs are not allowed in indentation; use spaces")
    try:
        return _parser().parse(source)
    except UnexpectedInput as exc:
        context = exc.get_context(source, span=50).strip()
        location = f"{filename}:{exc.line}:{exc.column}"
        expected = ", ".join(sorted(getattr(exc, "expected", ()) or ()))
        detail = f"Unexpected input at {location}"
        if expected:
            detail += f"; expected one of: {expected}"
        if context:
            detail += f"\n{context}"
        raise VeritySyntaxError(detail) from exc


def parse_ast(source: str, *, filename: str = "<string>") -> ASTNode:
    """Parse source and return Verity's stable, source-located AST."""
    return from_lark(parse_source(source, filename=filename))


def parse_file(path: str | Path):
    """Read and parse a UTF-8 Verity source file."""
    source_path = Path(path)
    return parse_source(source_path.read_text(encoding="utf-8"), filename=str(source_path))
