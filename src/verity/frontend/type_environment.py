"""Bridge source-level ADT declarations into the structural type environment."""

# ruff: noqa: I001

from __future__ import annotations

import verity.frontend.ast
import verity.types


_PRIMITIVES: dict[str, verity.types.PrimitiveType] = {
    "Int": verity.types.INT,
    "Bool": verity.types.BOOL,
    "String": verity.types.STRING,
}


def _convert_reference(
    reference: verity.frontend.ast.TypeReference, type_parameters: frozenset[str]
) -> verity.types.TypeExpr:
    if reference.name in type_parameters:
        if reference.arguments:
            raise ValueError(
                f"type parameter '{reference.name}' cannot take type arguments"
            )
        base: verity.types.TypeExpr = verity.types.TypeVariable(reference.name)
    elif reference.name in _PRIMITIVES:
        if reference.arguments:
            raise ValueError(
                f"primitive type '{reference.name}' cannot take type arguments"
            )
        base = _PRIMITIVES[reference.name]
    else:
        base = verity.types.AppliedType(
            reference.name,
            tuple(
                _convert_reference(argument, type_parameters)
                for argument in reference.arguments
            ),
        )
    if reference.predicate is not None:
        base = verity.types.RefinementType(
            base, verity.frontend.ast.expression_label(reference.predicate)
        )
    return base

def type_environment_from_module(module: verity.frontend.ast.ModuleUnit) -> verity.types.TypeEnvironment:
    """Build and validate a structural type environment from typed module AST."""
    declarations = module.type_declarations
    constructors = tuple(
        verity.types.TypeConstructorInfo(
            declaration.name,
            len(declaration.type_parameters),
            declaration.type_parameters,
        )
        for declaration in declarations
    )
    variants: list[verity.types.DataConstructorInfo] = []
    for declaration in declarations:
        parameters = frozenset(declaration.type_parameters)
        for variant in declaration.variants:
            variants.append(
                verity.types.DataConstructorInfo(
                    variant.name,
                    declaration.name,
                    tuple(
                        verity.types.DataConstructorField(
                            field.name,
                            _convert_reference(field.type, parameters),
                        )
                        for field in variant.fields
                    ),
                )
            )
    environment = verity.types.TypeEnvironment(
        constructors=constructors,
        data_constructors=tuple(variants),
    )
    environment.validate()
    return environment


def type_environment_from_ast(root: verity.frontend.ast.ASTNode) -> verity.types.TypeEnvironment:
    """Build a validated type environment from a parser-independent AST."""
    return type_environment_from_module(verity.frontend.ast.module_from_ast(root))


def function_types_from_module(
    module: verity.frontend.ast.ModuleUnit,
) -> dict[str, verity.types.FunctionType]:
    """Build validated structural function types for every module declaration.

    Function-local type variables remain universally quantified by name in the
    returned signatures. Effect annotations are preserved in FunctionType.
    """
    environment = type_environment_from_module(module)
    constructors = environment.constructor_map()
    signatures: dict[str, verity.types.FunctionType] = {}
    for declaration in module.declarations:
        variables = frozenset(declaration.type_parameters)
        parameter_types = tuple(
            _convert_reference(parameter.type_reference, variables)
            for parameter in declaration.parameters
            if parameter.type_reference is not None
        )
        if len(parameter_types) != len(declaration.parameters):
            raise ValueError(
                f"function '{declaration.name}' has a parameter without a type reference"
            )
        if declaration.return_type_reference is None:
            raise ValueError(
                f"function '{declaration.name}' has no return type reference"
            )
        result_type = _convert_reference(
            declaration.return_type_reference, variables
        )
        signature = verity.types.FunctionType(
            parameter_types,
            result_type,
            frozenset(declaration.effects),
        )
        verity.types.validate_type(
            signature,
            constructors,
            type_variables=variables,
        )
        signatures[declaration.name] = signature
    return signatures
