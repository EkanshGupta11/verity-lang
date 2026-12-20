"""Source-located, parser-independent syntax tree for Verity."""

from __future__ import annotations

from dataclasses import dataclass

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
    children: tuple[ASTNode, ...]
    span: SourceSpan
    value: str | None = None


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

@dataclass(frozen=True, slots=True)
class ImportDeclaration:
    """Structured, parser-independent view of one module import."""

    module_path: tuple[str, ...]
    alias: str | None
    span: SourceSpan


@dataclass(frozen=True, slots=True)
class ModuleUnit:
    """Structured view of a parsed compilation unit.

    Function declarations remain ASTNode values until their own typed AST
    representation is introduced. Imports and the module identity are exposed
    explicitly so downstream tools do not need to understand Lark trees.
    """

    module_path: tuple[str, ...]
    imports: tuple[ImportDeclaration, ...]
    declarations: tuple[ASTNode, ...]
    span: SourceSpan


def _qualified_name(node: ASTNode) -> tuple[str, ...]:
    return tuple(
        child.value
        for child in node.children
        if child.kind == "token:NAME" and child.value is not None
    )


def module_from_ast(root: ASTNode) -> ModuleUnit:
    """Expose module/import structure from a parser-independent AST.

    Raises ValueError when the supplied AST is not a well-formed compilation
    unit. This validates AST shape only; it does not resolve imported modules.
    """
    if root.kind != "start":
        raise ValueError("expected a compilation-unit AST")
    module_nodes = [child for child in root.children if child.kind == "module_decl"]
    if len(module_nodes) != 1:
        raise ValueError("a compilation unit must contain exactly one module declaration")

    module_node = module_nodes[0]
    module_name = next(
        (child for child in module_node.children if child.kind == "qualified_name"),
        None,
    )
    if module_name is None:
        raise ValueError("module declaration is missing its qualified name")

    imports: list[ImportDeclaration] = []
    declarations: list[ASTNode] = []
    for child in root.children:
        if child.kind == "import_decl":
            path_node = next(
                (item for item in child.children if item.kind == "qualified_name"),
                None,
            )
            if path_node is None:
                raise ValueError("import declaration is missing its module path")
            alias_node = next(
                (
                    item for item in child.children
                    if item.kind == "token:NAME" and item.value not in _qualified_name(path_node)
                ),
                None,
            )
            imports.append(
                ImportDeclaration(
                    module_path=_qualified_name(path_node),
                    alias=alias_node.value if alias_node else None,
                    span=child.span,
                )
            )
        elif child.kind == "function_decl":
            declarations.append(child)

    return ModuleUnit(
        module_path=_qualified_name(module_name),
        imports=tuple(imports),
        declarations=tuple(declarations),
        span=root.span,
    )
