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
class IntegerLiteral:
    value: int
    span: SourceSpan


@dataclass(frozen=True, slots=True)
class StringLiteral:
    lexeme: str
    span: SourceSpan


@dataclass(frozen=True, slots=True)
class BooleanLiteral:
    value: bool
    span: SourceSpan


@dataclass(frozen=True, slots=True)
class NameExpression:
    name: str
    span: SourceSpan


@dataclass(frozen=True, slots=True)
class AttributeExpression:
    receiver: Expression
    attribute: str
    span: SourceSpan


@dataclass(frozen=True, slots=True)
class CallExpression:
    name: str
    arguments: tuple[Expression, ...]
    span: SourceSpan


@dataclass(frozen=True, slots=True)
class UnaryExpression:
    operator: str
    operand: Expression
    span: SourceSpan


@dataclass(frozen=True, slots=True)
class BinaryExpression:
    operator: str
    left: Expression
    right: Expression
    span: SourceSpan


@dataclass(frozen=True, slots=True)
class ComparisonExpression:
    operator: str
    left: Expression
    right: Expression
    span: SourceSpan


Expression = (
    IntegerLiteral
    | StringLiteral
    | BooleanLiteral
    | NameExpression
    | AttributeExpression
    | CallExpression
    | UnaryExpression
    | BinaryExpression
    | ComparisonExpression
)


def expression_from_ast(node: ASTNode) -> Expression:
    """Convert one generic grammar expression node into a typed expression.

    This is the first typed-AST migration boundary. Unsupported or malformed
    grammar nodes fail explicitly rather than being silently reinterpreted.
    """
    if node.kind == "integer":
        if len(node.children) != 1 or node.children[0].value is None:
            raise ValueError("malformed integer literal node")
        return IntegerLiteral(int(node.children[0].value), node.span)
    if node.kind == "string":
        if len(node.children) != 1 or node.children[0].value is None:
            raise ValueError("malformed string literal node")
        return StringLiteral(node.children[0].value, node.span)
    if node.kind in {"true", "false"}:
        return BooleanLiteral(node.kind == "true", node.span)
    if node.kind == "name":
        if len(node.children) != 1 or node.children[0].value is None:
            raise ValueError("malformed name expression node")
        return NameExpression(node.children[0].value, node.span)
    if node.kind == "token:NAME" and node.value is not None:
        # Attribute grammar currently emits its receiver as a bare NAME token.
        return NameExpression(node.value, node.span)
    if node.kind == "attribute":
        if len(node.children) != 2 or node.children[1].value is None:
            raise ValueError("malformed attribute expression node")
        return AttributeExpression(expression_from_ast(node.children[0]), node.children[1].value, node.span)
    if node.kind == "call":
        if not node.children:
            raise ValueError("malformed function call expression node")
        callee = expression_from_ast(node.children[0])
        if isinstance(callee, (NameExpression, AttributeExpression)):
            # Calls retain a dotted source target for manifest-qualified Python
            # functions and receiver methods. The semantic/lowering phases
            # decide which declaration, if any, that target denotes.
            name = expression_label(callee)
        else:
            raise ValueError(
                "call target must be a declared name or attribute path"
            )
        arguments_node = next(
            (child for child in node.children[1:] if child.kind == "arguments"),
            None,
        )
        arguments = (
            tuple(expression_from_ast(child) for child in arguments_node.children)
            if arguments_node
            else ()
        )
        return CallExpression(name, arguments, node.span)
    if node.kind in {"negate", "logical_not"}:
        if len(node.children) != 1:
            raise ValueError(f"malformed {node.kind} expression node")
        operator = "-" if node.kind == "negate" else "not"
        return UnaryExpression(operator, expression_from_ast(node.children[0]), node.span)
    binary_operators = {
        "add": "+",
        "subtract": "-",
        "multiply": "*",
        "floor_divide": "//",
        "modulo": "%",
        "and_op": "and",
        "or_op": "or",
    }
    if node.kind in binary_operators:
        if len(node.children) != 2:
            raise ValueError(f"malformed {node.kind} expression node")
        return BinaryExpression(
            binary_operators[node.kind],
            expression_from_ast(node.children[0]),
            expression_from_ast(node.children[1]),
            node.span,
        )
    if node.kind == "compare":
        if len(node.children) != 3 or node.children[1].value is None:
            raise ValueError("malformed comparison expression node")
        return ComparisonExpression(
            node.children[1].value,
            expression_from_ast(node.children[0]),
            expression_from_ast(node.children[2]),
            node.span,
        )
    raise ValueError(f"unsupported expression node: {node.kind}")


def expression_label(expression: Expression) -> str:
    """Return a deterministic, source-independent display form for an expression."""
    if isinstance(expression, IntegerLiteral):
        return str(expression.value)
    if isinstance(expression, StringLiteral):
        return expression.lexeme
    if isinstance(expression, BooleanLiteral):
        return "true" if expression.value else "false"
    if isinstance(expression, NameExpression):
        return expression.name
    if isinstance(expression, AttributeExpression):
        return f"{expression_label(expression.receiver)}.{expression.attribute}"
    if isinstance(expression, CallExpression):
        arguments = ", ".join(expression_label(item) for item in expression.arguments)
        return f"{expression.name}({arguments})"
    if isinstance(expression, UnaryExpression):
        separator = " " if expression.operator == "not" else ""
        return f"({expression.operator}{separator}{expression_label(expression.operand)})"
    if isinstance(expression, BinaryExpression):
        return (
            f"({expression_label(expression.left)} {expression.operator} "
            f"{expression_label(expression.right)})"
        )
    if isinstance(expression, ComparisonExpression):
        return (
            f"({expression_label(expression.left)} {expression.operator} "
            f"{expression_label(expression.right)})"
        )
    raise TypeError(f"unsupported expression: {type(expression).__name__}")


@dataclass(frozen=True, slots=True)
class ParameterDeclaration:
    name: str
    type_name: str
    span: SourceSpan
    type_reference: TypeReference | None = None


@dataclass(frozen=True, slots=True)
class LetStatement:
    name: str
    type_name: str | None
    value: Expression
    mutable: bool
    span: SourceSpan
    type_reference: TypeReference | None = None


@dataclass(frozen=True, slots=True)
class AssignmentStatement:
    name: str
    value: Expression
    span: SourceSpan


@dataclass(frozen=True, slots=True)
class ExpressionStatement:
    expression: Expression
    span: SourceSpan


@dataclass(frozen=True, slots=True)
class ReturnStatement:
    value: Expression | None
    span: SourceSpan


@dataclass(frozen=True, slots=True)
class AssertStatement:
    condition: Expression
    span: SourceSpan


@dataclass(frozen=True, slots=True)
class IfStatement:
    condition: Expression
    then_body: tuple[Statement, ...]
    else_body: tuple[Statement, ...]
    span: SourceSpan


@dataclass(frozen=True, slots=True)
class WhileStatement:
    condition: Expression
    invariants: tuple[Expression, ...]
    body: tuple[Statement, ...]
    span: SourceSpan


@dataclass(frozen=True, slots=True)
class ConstructorPattern:
    name: str
    bindings: tuple[str, ...]
    span: SourceSpan


@dataclass(frozen=True, slots=True)
class WildcardPattern:
    span: SourceSpan


Pattern = ConstructorPattern | WildcardPattern


@dataclass(frozen=True, slots=True)
class MatchCase:
    pattern: Pattern
    body: tuple[Statement, ...]
    span: SourceSpan


@dataclass(frozen=True, slots=True)
class MatchStatement:
    subject: Expression
    cases: tuple[MatchCase, ...]
    span: SourceSpan


Statement = (
    LetStatement
    | AssignmentStatement
    | ExpressionStatement
    | ReturnStatement
    | AssertStatement
    | IfStatement
    | WhileStatement
    | MatchStatement
)


@dataclass(frozen=True, slots=True)
class FunctionDeclaration:
    name: str
    parameters: tuple[ParameterDeclaration, ...]
    return_type: str
    requires: tuple[Expression, ...]
    ensures: tuple[Expression, ...]
    body: tuple[Statement, ...]
    span: SourceSpan
    type_parameters: tuple[str, ...] = ()
    return_type_reference: TypeReference | None = None
    effects: tuple[str, ...] = ()


def _name_token(node: ASTNode, context: str) -> str:
    if node.kind != "token:NAME" or node.value is None:
        raise ValueError(f"{context} is missing a valid identifier")
    return node.value


def _type_name(node: ASTNode) -> str:
    names = {
        "int_type": "Int",
        "bool_type": "Bool",
        "string_type": "String",
    }
    if node.kind in names:
        return names[node.kind]
    if node.kind != "type_name" or len(node.children) != 1:
        raise ValueError("malformed type annotation")
    try:
        return names[node.children[0].kind]
    except KeyError as exc:
        raise ValueError("unsupported type annotation") from exc


def _pattern_from_ast(node: ASTNode) -> Pattern:
    if node.kind != "constructor_pattern" or not node.children:
        raise ValueError("malformed constructor pattern")
    name = _name_token(node.children[0], "pattern")
    if name == "_":
        if len(node.children) != 1:
            raise ValueError("wildcard pattern cannot bind fields")
        return WildcardPattern(node.span)
    bindings_node = next(
        (child for child in node.children[1:] if child.kind == "pattern_bindings"),
        None,
    )
    bindings = (
        tuple(_name_token(child, "pattern binding") for child in bindings_node.children)
        if bindings_node is not None
        else ()
    )
    return ConstructorPattern(name, bindings, node.span)


def statement_from_ast(node: ASTNode) -> Statement:
    """Convert a grammar statement into its immutable typed AST form."""
    if node.kind in {"let_stmt", "var_stmt"} and len(node.children) in {2, 3}:
        name = node.children[0]
        if len(node.children) == 3:
            type_reference = _type_reference_from_ast(node.children[1])
            value_node = node.children[2]
        else:
            type_reference = None
            value_node = node.children[1]
        return LetStatement(
            _name_token(name, "binding"),
            type_reference.name if type_reference is not None else None,
            expression_from_ast(value_node),
            node.kind == "var_stmt",
            node.span,
            type_reference,
        )
    if node.kind == "expression_stmt" and len(node.children) == 1:
        return ExpressionStatement(expression_from_ast(node.children[0]), node.span)
    if node.kind == "assignment" and len(node.children) == 2:
        name, value = node.children
        return AssignmentStatement(
            _name_token(name, "assignment target"),
            expression_from_ast(value),
            node.span,
        )
    if node.kind == "return_stmt":
        if len(node.children) > 1:
            raise ValueError("malformed return statement")
        return ReturnStatement(
            expression_from_ast(node.children[0]) if node.children else None,
            node.span,
        )
    if node.kind == "assert_stmt" and len(node.children) == 1:
        return AssertStatement(expression_from_ast(node.children[0]), node.span)
    if node.kind == "if_stmt" and node.children:
        condition = expression_from_ast(node.children[0])
        else_node = next(
            (child for child in node.children[1:] if child.kind == "else_clause"),
            None,
        )
        then_nodes = tuple(
            child for child in node.children[1:] if child.kind != "else_clause"
        )
        return IfStatement(
            condition,
            tuple(statement_from_ast(child) for child in then_nodes),
            tuple(statement_from_ast(child) for child in else_node.children)
            if else_node else (),
            node.span,
        )
    if node.kind == "while_stmt" and node.children:
        condition = expression_from_ast(node.children[0])
        invariants = tuple(
            expression_from_ast(child.children[0])
            for child in node.children[1:]
            if child.kind == "invariant_clause" and len(child.children) == 1
        )
        body = tuple(
            statement_from_ast(child)
            for child in node.children[1:]
            if child.kind != "invariant_clause"
        )
        return WhileStatement(condition, invariants, body, node.span)
    if node.kind == "match_stmt" and node.children:
        subject = expression_from_ast(node.children[0])
        cases: list[MatchCase] = []
        for case_node in node.children[1:]:
            if case_node.kind != "match_case" or not case_node.children:
                raise ValueError("malformed match case")
            pattern = _pattern_from_ast(case_node.children[0])
            body = tuple(
                statement_from_ast(child) for child in case_node.children[1:]
            )
            cases.append(MatchCase(pattern, body, case_node.span))
        return MatchStatement(subject, tuple(cases), node.span)
    raise ValueError(f"unsupported or malformed statement node: {node.kind}")


def function_from_ast(node: ASTNode) -> FunctionDeclaration:
    """Convert a grammar function declaration to a typed declaration node."""
    if node.kind != "function_decl" or not node.children:
        raise ValueError("expected a function declaration")
    name = _name_token(node.children[0], "function declaration")
    parameters_node = next(
        (child for child in node.children if child.kind == "parameters"),
        None,
    )
    parameters: list[ParameterDeclaration] = []
    if parameters_node is not None:
        for parameter in parameters_node.children:
            if parameter.kind != "parameter" or len(parameter.children) != 2:
                raise ValueError("malformed function parameter")
            parameter_name, parameter_type = parameter.children
            type_reference = _type_reference_from_ast(parameter_type)
            parameters.append(
                ParameterDeclaration(
                    _name_token(parameter_name, "parameter"),
                    type_reference.name,
                    parameter.span,
                    type_reference,
                )
            )

    return_type_node = next(
        (child for child in node.children if child.kind == "type_ref"),
        None,
    )
    if return_type_node is None:
        raise ValueError("function declaration is missing its return type")
    return_type_reference = _type_reference_from_ast(return_type_node)
    return_type = return_type_reference.name
    return_type_index = node.children.index(return_type_node)
    type_parameters_node = next(
        (child for child in node.children if child.kind == "type_parameters"),
        None,
    )
    type_parameters = (
        tuple(_name_token(child, "function type parameter") for child in type_parameters_node.children)
        if type_parameters_node is not None
        else ()
    )
    effects_node = next(
        (child for child in node.children if child.kind == "effect_clause"),
        None,
    )
    effects = (
        tuple(
            _name_token(item, "function effect")
            for effect_names in effects_node.children
            if effect_names.kind == "effect_names"
            for item in effect_names.children
        )
        if effects_node is not None
        else ()
    )
    body_nodes = node.children[return_type_index + 1:]
    requires = tuple(
        expression_from_ast(child.children[0])
        for child in body_nodes
        if child.kind == "requires_clause" and len(child.children) == 1
    )
    ensures = tuple(
        expression_from_ast(child.children[0])
        for child in body_nodes
        if child.kind == "ensures_clause" and len(child.children) == 1
    )
    body = tuple(
        statement_from_ast(child)
        for child in body_nodes
        if child.kind not in {"requires_clause", "ensures_clause", "effect_clause"}
    )
    return FunctionDeclaration(
        name,
        tuple(parameters),
        return_type,
        requires,
        ensures,
        body,
        node.span,
        type_parameters,
        return_type_reference,
        effects,
    )



@dataclass(frozen=True, slots=True)
class TypeReference:
    """A source-level type with nested arguments and an optional refinement."""

    name: str
    arguments: tuple[TypeReference, ...]
    span: SourceSpan
    predicate: Expression | None = None


@dataclass(frozen=True, slots=True)
class ConstructorField:
    name: str
    type: TypeReference
    span: SourceSpan


@dataclass(frozen=True, slots=True)
class VariantConstructor:
    name: str
    fields: tuple[ConstructorField, ...]
    span: SourceSpan


@dataclass(frozen=True, slots=True)
class AlgebraicTypeDeclaration:
    name: str
    type_parameters: tuple[str, ...]
    variants: tuple[VariantConstructor, ...]
    span: SourceSpan


def _type_reference_from_ast(node: ASTNode) -> TypeReference:
    if node.kind != "type_ref" or not node.children:
        raise ValueError("malformed type reference")
    name_node = node.children[0]
    name = _name_token(name_node, "type reference")
    arguments_node = next(
        (child for child in node.children if child.kind == "type_ref_list"),
        None,
    )
    arguments = (
        tuple(_type_reference_from_ast(child) for child in arguments_node.children)
        if arguments_node is not None
        else ()
    )
    refinement_node = next(
        (child for child in node.children if child.kind == "refinement_clause"),
        None,
    )
    predicate = (
        expression_from_ast(refinement_node.children[0])
        if refinement_node is not None and len(refinement_node.children) == 1
        else None
    )
    return TypeReference(name, arguments, node.span, predicate)


def algebraic_type_from_ast(node: ASTNode) -> AlgebraicTypeDeclaration:
    if node.kind != "type_decl" or not node.children:
        raise ValueError("expected an algebraic type declaration")
    name = _name_token(node.children[0], "type declaration")
    parameters_node = next(
        (child for child in node.children if child.kind == "type_parameters"),
        None,
    )
    parameters = tuple(
        _name_token(child, "type parameter")
        for child in parameters_node.children
    ) if parameters_node is not None else ()
    variants: list[VariantConstructor] = []
    for variant_node in node.children:
        if variant_node.kind != "variant_decl":
            continue
        if not variant_node.children:
            raise ValueError("variant declaration is missing its constructor name")
        variant_name = _name_token(variant_node.children[0], "variant")
        fields_node = next(
            (child for child in variant_node.children if child.kind == "constructor_fields"),
            None,
        )
        fields: list[ConstructorField] = []
        if fields_node is not None:
            for field_node in fields_node.children:
                if field_node.kind != "constructor_field" or len(field_node.children) != 2:
                    raise ValueError("malformed algebraic constructor field")
                field_name = _name_token(field_node.children[0], "constructor field")
                fields.append(
                    ConstructorField(
                        field_name,
                        _type_reference_from_ast(field_node.children[1]),
                        field_node.span,
                    )
                )
        variants.append(VariantConstructor(variant_name, tuple(fields), variant_node.span))
    if not variants:
        raise ValueError("algebraic type must declare at least one variant")
    return AlgebraicTypeDeclaration(name, parameters, tuple(variants), node.span)

@dataclass(frozen=True, slots=True)
class ImportDeclaration:
    """Structured, parser-independent view of one module import."""

    module_path: tuple[str, ...]
    alias: str | None
    span: SourceSpan


@dataclass(frozen=True, slots=True)
class ModuleUnit:
    """Structured view of a parsed compilation unit in source order."""

    module_path: tuple[str, ...]
    imports: tuple[ImportDeclaration, ...]
    declarations: tuple[FunctionDeclaration, ...]
    type_declarations: tuple[AlgebraicTypeDeclaration, ...]
    members: tuple[ImportDeclaration | FunctionDeclaration | AlgebraicTypeDeclaration, ...]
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
    declarations: list[FunctionDeclaration] = []
    type_declarations: list[AlgebraicTypeDeclaration] = []
    members: list[ImportDeclaration | FunctionDeclaration | AlgebraicTypeDeclaration] = []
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
                    if item.kind == "token:NAME"
                ),
                None,
            )
            imported = ImportDeclaration(
                module_path=_qualified_name(path_node),
                alias=alias_node.value if alias_node else None,
                span=child.span,
            )
            imports.append(imported)
            members.append(imported)
        elif child.kind == "function_decl":
            function = function_from_ast(child)
            declarations.append(function)
            members.append(function)
        elif child.kind == "type_decl":
            type_declaration = algebraic_type_from_ast(child)
            type_declarations.append(type_declaration)
            members.append(type_declaration)

    return ModuleUnit(
        module_path=_qualified_name(module_name),
        imports=tuple(imports),
        declarations=tuple(declarations),
        type_declarations=tuple(type_declarations),
        members=tuple(members),
        span=root.span,
    )
