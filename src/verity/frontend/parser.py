"""Parser for the initial Verity syntax subset.

This module deliberately stops at syntax analysis. A successful parse is not
a type check, proof, or security assessment.
"""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path
from typing import ClassVar

from lark import Lark, UnexpectedInput
from lark.indenter import Indenter

from verity.frontend.ast import ASTNode, from_lark
from verity.frontend.tokens import LexicalToken, token_from_lark


class VerityIndenter(Indenter):
    """Indentation processor for Verity's space-indented block syntax."""

    NL_type = "_NL"
    OPEN_PAREN_types: ClassVar[list[str]] = []
    CLOSE_PAREN_types: ClassVar[list[str]] = []
    INDENT_type = "_INDENT"
    DEDENT_type = "_DEDENT"
    tab_len = 8


_GRAMMAR = r"""
start: module_decl (_NL | import_decl | function_decl | type_decl)*

module_decl: "module" qualified_name _NL
import_decl: "import" qualified_name ["as" NAME] _NL

function_decl: "fn" NAME [type_parameters] "(" [parameters] ")" "->" type_ref [effect_clause] ":" _NL _INDENT contract_clause* statement+ _DEDENT
effect_clause: "!" "{" effect_names "}"
effect_names: NAME ("," NAME)*

type_decl: "type" NAME [type_parameters] "=" variant_decl ("|" variant_decl)* _NL
type_parameters: "[" NAME ("," NAME)* "]"
variant_decl: NAME ["(" constructor_fields ")"]
constructor_fields: constructor_field ("," constructor_field)*
constructor_field: NAME ":" type_ref
type_ref: NAME ["[" type_ref_list "]"] [refinement_clause]
refinement_clause: "where" expression
type_ref_list: type_ref ("," type_ref)*

arguments: expression ("," expression)*

parameters: parameter ("," parameter)*
parameter: NAME ":" type_ref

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
          | match_stmt
          | expression_stmt

expression_stmt: expression _NL

let_stmt: "let" NAME [":" type_ref] "=" expression _NL
var_stmt: "var" NAME [":" type_ref] "=" expression _NL
assignment: NAME "=" expression _NL
return_stmt: "return" [expression] _NL
assert_stmt: "assert" expression _NL

if_stmt: "if" expression ":" _NL _INDENT statement+ _DEDENT [else_clause]
else_clause: "else" ":" _NL _INDENT statement+ _DEDENT

while_stmt: "while" expression ":" _NL _INDENT invariant_clause* statement+ _DEDENT
invariant_clause: "invariant" expression _NL

match_stmt: "match" expression ":" _NL _INDENT match_case+ _DEDENT
match_case: "case" pattern ":" _NL _INDENT statement+ _DEDENT
?pattern: NAME ["(" [pattern_bindings] ")"] -> constructor_pattern
pattern_bindings: NAME ("," NAME)*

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
?atom: postfix

?postfix: primary
        | postfix "." NAME                    -> attribute
        | postfix "(" [arguments] ")"          -> call

?primary: INTEGER                              -> integer
        | ESCAPED_STRING                       -> string
        | "true"                              -> true
        | "false"                             -> false
        | NAME                                 -> name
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
    """A source syntax error with optional one-based source coordinates."""

    def __init__(
        self,
        message: str,
        *,
        line: int | None = None,
        column: int | None = None,
        end_line: int | None = None,
        end_column: int | None = None,
    ) -> None:
        super().__init__(message)
        self.line = line
        self.column = column
        self.end_line = end_line
        self.end_column = end_column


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


def _reject_indentation_tabs(source: str, filename: str) -> None:
    tab_match = re.search(r"(?m)^[ ]*\t", source)
    if tab_match:
        line = source.count("\n", 0, tab_match.start()) + 1
        line_start = source.rfind("\n", 0, tab_match.start()) + 1
        column = tab_match.end() - line_start
        raise VeritySyntaxError(
            f"{filename}:{line}:{column}: tabs are not allowed in indentation; use spaces",
            line=line,
            column=column,
            end_line=line,
            end_column=column + 1,
        )


def _ensure_terminal_newline(source: str) -> str:
    """Supply the final logical newline required by significant-indentation parsing.

    Source files produced by editors and generators do not always end in a
    line terminator. Normalize that boundary in memory rather than requiring
    callers to modify their files. Existing LF and CRLF endings are preserved.
    """
    if source and not source.endswith("\n"):
        return source + "\n"
    return source


def _syntax_error(exc: UnexpectedInput, source: str, filename: str) -> VeritySyntaxError:
    line = getattr(exc, "line", None)
    column = getattr(exc, "column", None)
    context = exc.get_context(source, span=50).strip()
    location = f"{filename}:{line}:{column}"
    expected = ", ".join(sorted(getattr(exc, "expected", ()) or ()))
    detail = f"Unexpected input at {location}"
    if expected:
        detail += f"; expected one of: {expected}"
    if context:
        detail += f"\n{context}"
    return VeritySyntaxError(
        detail,
        line=line,
        column=column,
        end_line=line,
        end_column=column + 1 if column is not None else None,
    )


def tokenize_source(
    source: str, *, filename: str = "<string>"
) -> tuple[LexicalToken, ...]:
    """Return canonical lexical tokens without requiring syntactic validity.

    The public token model is stable and IDE-neutral. The existing Lark lexer
    remains the single lexical authority, including keyword boundaries,
    indentation processing, comments, and escaped-string recognition.
    """
    _reject_indentation_tabs(source, filename)
    source = _ensure_terminal_newline(source)
    try:
        return tuple(token_from_lark(token) for token in _parser().lex(source))
    except UnexpectedInput as exc:
        raise _syntax_error(exc, source, filename) from exc


def parse_source(source: str, *, filename: str = "<string>"):
    """Parse Verity source and return a Lark syntax tree.

    Raises:
        VeritySyntaxError: if the source does not conform to the current grammar.
    """
    _reject_indentation_tabs(source, filename)
    source = _ensure_terminal_newline(source)
    try:
        return _parser().parse(source)
    except UnexpectedInput as exc:
        raise _syntax_error(exc, source, filename) from exc


def parse_ast(source: str, *, filename: str = "<string>") -> ASTNode:
    """Parse source and return Verity's stable, source-located AST."""
    return from_lark(parse_source(source, filename=filename))


def parse_file(path: str | Path):
    """Read and parse a UTF-8 Verity source file."""
    source_path = Path(path)
    return parse_source(source_path.read_text(encoding="utf-8"), filename=str(source_path))
