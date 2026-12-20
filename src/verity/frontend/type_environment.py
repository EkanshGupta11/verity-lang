"""Bridge source-level ADT declarations into the structural type environment."""

from __future__ import annotations

import verity.frontend.ast as ast
import verity.types as types


_PRIMITIVES: dict[str, types.PrimitiveType] = {
    "Int": types.INT,
    "Bool": types.BOOL,
    "String": types.STRING,
}


def _convert_reference(
    reference: ast.TypeReference, type_parameters: frozenset[str]
) -> types.TypeExpr:
    if reference.name in type_parameters:
        if reference.arguments:
            raise ValueError(
                f"type parameter '{reference.name}' cannot take type arguments"
            )
        return types.TypeVariable(reference.name)
    if reference.name in _PRIMITIVES:
        if reference.arguments:
            raise ValueError(
                f"primitive type '{reference.name}' cannot take type arguments"
            )
        return _PRIMITIVES[reference.name]
    return types.AppliedType(
        reference.name,
        tuple(
            _convert_reference(argument, type_parameters)
            for argument in reference.arguments
        ),
    )


def type_environment_from_module(module: ast.ModuleUnit) -> types.TypeEnvironment:
    """Build and validate a structural type environment from typed module AST."""
    declarations = module.type_declarations
    constructors = tuple(
        types.TypeConstructorInfo(
            declaration.name,
            len(declaration.type_parameters),
            declaration.type_parameters,
        )
        for declaration in declarations
    )
    variants: list[types.DataConstructorInfo] = []
    for declaration in declarations:
        parameters = frozenset(declaration.type_parameters)
        for variant in declaration.variants:
            variants.append(
                types.DataConstructorInfo(
                    variant.name,
                    declaration.name,
                    tuple(
                        types.DataConstructorField(
                            field.name,
                            _convert_reference(field.type, parameters),
                        )
                        for field in variant.fields
                    ),
                )
            )
    environment = types.TypeEnvironment(
        constructors=constructors,
        data_constructors=tuple(variants),
    )
    environment.validate()
    return environment


def type_environment_from_ast(root: ast.ASTNode) -> types.TypeEnvironment:
    """Build a validated type environment from a parser-independent AST."""
    return type_environment_from_module(ast.module_from_ast(root))
