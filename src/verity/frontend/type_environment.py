"""Bridge source-level ADT declarations into the structural type environment."""

from __future__ import annotations

from verity.frontend.ast import (
    AlgebraicTypeDeclaration,
    ModuleUnit,
    TypeReference,
    module_from_ast,
    ASTNode,
)
from verity.types import (
    AppliedType,
    DataConstructorField,
    DataConstructorInfo,
    INT,
    BOOL,
    STRING,
    PrimitiveType,
    TypeConstructorInfo,
    TypeEnvironment,
    TypeExpr,
    TypeVariable,
)


_PRIMITIVES: dict[str, PrimitiveType] = {
    "Int": INT,
    "Bool": BOOL,
    "String": STRING,
}


def _convert_reference(
    reference: TypeReference, type_parameters: frozenset[str]
) -> TypeExpr:
    if reference.name in type_parameters:
        if reference.arguments:
            raise ValueError(
                f"type parameter '{reference.name}' cannot take type arguments"
            )
        return TypeVariable(reference.name)
    if reference.name in _PRIMITIVES:
        if reference.arguments:
            raise ValueError(
                f"primitive type '{reference.name}' cannot take type arguments"
            )
        return _PRIMITIVES[reference.name]
    return AppliedType(
        reference.name,
        tuple(
            _convert_reference(argument, type_parameters)
            for argument in reference.arguments
        ),
    )


def type_environment_from_module(module: ModuleUnit) -> TypeEnvironment:
    """Build and validate a structural type environment from typed module AST."""
    declarations = module.type_declarations
    constructors = tuple(
        TypeConstructorInfo(
            declaration.name,
            len(declaration.type_parameters),
            declaration.type_parameters,
        )
        for declaration in declarations
    )
    variants: list[DataConstructorInfo] = []
    for declaration in declarations:
        parameters = frozenset(declaration.type_parameters)
        for variant in declaration.variants:
            variants.append(
                DataConstructorInfo(
                    variant.name,
                    declaration.name,
                    tuple(
                        DataConstructorField(
                            field.name,
                            _convert_reference(field.type, parameters),
                        )
                        for field in variant.fields
                    ),
                )
            )
    environment = TypeEnvironment(
        constructors=constructors,
        data_constructors=tuple(variants),
    )
    environment.validate()
    return environment


def type_environment_from_ast(root: ASTNode) -> TypeEnvironment:
    """Build a validated type environment from a parser-independent AST."""
    return type_environment_from_module(module_from_ast(root))
