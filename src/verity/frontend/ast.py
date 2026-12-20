"""Source-located, parser-independent syntax tree for Verity."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TypeAlias

from lark import Token, Tree


@dataclass(frozen=True, slots=True)
class SourceSpan:
    """Half-open source range. Lines and columns are one-based."""

    start_line: int
    start_column: int
    end_line: int
    end_column: int
    start_offset: int
    end_offset: int


@dataclass(frozen=True, slots=True)
class ASTNode:
    """A stable syntax node independent of Lark's internal tree classes.

    `kind` is the grammar rule or token type. Token nodes store their lexeme
    in `value`; non-token nodes store their children in source order.
    """

    kind: str
    children: tuple[ASTChild, ...]
    span: SourceSpan
    value: str | None = None


ASTChild: TypeAlias = ASTNode


def _span(meta: object) -> SourceSpan:
    return SourceSpan(
        start_line=getattr(meta, "line", 1),
        start_column=getattr(meta, "column", 1),
        end_line=getattr(meta, "end_line", getattr(meta, "line", 1)),
        end_column=getattr(meta, "end_column", getattr(meta, "column", 1)),
        start_offset=getattr(meta, "start_pos", 0),
        end_offset=getattr(meta, "end_pos", 0),
    )


def from_lark(tree: Tree) -> ASTNode:
    """Convert a Lark parse tree into Verity's stable source-located AST."""
    def convert(item: Tree | Token) -> ASTNode:
        if isinstance(item, Token):
            return ASTNode(
                kind=f"token:{item.type}",
                children=(),
                span=SourceSpan(
                    start_line=item.line or 1,
                    start_column=item.column or 1,
                    end_line=item.end_line or item.line or 1,
                    end_column=item.end_column or item.column or 1,
                    start_offset=item.start_pos or 0,
                    end_offset=item.end_pos or 0,
                ),
                value=str(item),
            )
        return ASTNode(
            kind=str(item.data),
            children=tuple(convert(child) for child in item.children if isinstance(child, (Tree, Token))),
            span=_span(item.meta),
        )

    return convert(tree)
