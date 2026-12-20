"""Canonical, IDE-neutral lexical tokens for Verity source files."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from verity.frontend.ast import SourceSpan


class TokenKind(str, Enum):
    """Stable token categories exposed independently of the parser backend."""

    KEYWORD = "keyword"
    IDENTIFIER = "identifier"
    INTEGER = "integer"
    STRING = "string"
    OPERATOR = "operator"
    PUNCTUATION = "punctuation"
    NEWLINE = "newline"
    INDENT = "indent"
    DEDENT = "dedent"


@dataclass(frozen=True, slots=True)
class LexicalToken:
    """One source token with a half-open, one-based source span.

    The lexeme preserves exact source spelling. Offsets are zero-based Python
    string offsets; line and column coordinates are one-based.
    """

    kind: TokenKind
    lexeme: str
    span: SourceSpan


_KEYWORDS = {
    "module", "import", "as", "fn", "requires", "ensures", "let", "var",
    "return", "assert", "if", "else", "while", "invariant", "true", "false",
    "not", "and", "or", "type", "Int", "Bool", "String",
}
_OPERATORS = {
    "+", "-", "*", "//", "%", "=", "==", "!=", "<", "<=", ">", ">=", "->",
}
_PUNCTUATION = {"(", ")", "[", "]", ":", ",", ".", "|"}


def _kind(raw_type: str, lexeme: str) -> TokenKind:
    if raw_type == "_NL":
        return TokenKind.NEWLINE
    if raw_type == "_INDENT":
        return TokenKind.INDENT
    if raw_type == "_DEDENT":
        return TokenKind.DEDENT
    if raw_type == "INTEGER":
        return TokenKind.INTEGER
    if raw_type == "ESCAPED_STRING":
        return TokenKind.STRING
    if lexeme in _KEYWORDS:
        return TokenKind.KEYWORD
    if lexeme in _OPERATORS:
        return TokenKind.OPERATOR
    if lexeme in _PUNCTUATION:
        return TokenKind.PUNCTUATION
    return TokenKind.IDENTIFIER


def token_from_lark(token: object) -> LexicalToken:
    """Adapt a Lark token without exposing Lark types in the public API."""
    lexeme = str(token)
    line = getattr(token, "line", None) or 1
    column = getattr(token, "column", None) or 1
    end_line = getattr(token, "end_line", None) or line
    end_column = getattr(token, "end_column", None) or column
    start_offset = getattr(token, "start_pos", None)
    end_offset = getattr(token, "end_pos", None)
    span = SourceSpan(
        start_line=line,
        start_column=column,
        end_line=end_line,
        end_column=end_column,
        start_offset=start_offset if start_offset is not None else 0,
        end_offset=end_offset if end_offset is not None else 0,
    )
    return LexicalToken(
        kind=_kind(getattr(token, "type", ""), lexeme),
        lexeme=lexeme,
        span=span,
    )
