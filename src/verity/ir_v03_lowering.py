"""Fail-closed lowering from validated source AST into typed IR v0.3.

The implemented M2 slice preserves structural and generic types, ADT
constructors and matches, direct generic calls, refinements, contracts,
effects, assertions, loops/invariants, mutation, and ownership operations.
Imports and source constructs outside the typed IR's explicit model are
rejected rather than erased or approximated. The v0.2 path remains available
only as a compatibility target; the CLI defaults to v0.3.
"""
from __future__ import annotations

from dataclasses import dataclass, is_dataclass
from dataclasses import fields as dataclass_fields

from verity.frontend.ast import (
    AssertStatement,
    AssignmentStatement,
    AttributeExpression,
    BinaryExpression,
    BooleanLiteral,
    CallExpression,
    ComparisonExpression,
    ConstructorPattern,
    ExpressionStatement,
    FunctionDeclaration,
    IfStatement,
    IntegerLiteral,
    LetStatement,
    MatchStatement,
    ModuleUnit,
    NameExpression,
    ReturnStatement,
    StringLiteral,
    UnaryExpression,
    WhileStatement,
    WildcardPattern,
    module_from_ast,
)
from verity.frontend.semantic import analyze_ast
from verity.ir import SymbolId
from verity.ir_v03 import (
    ConstructorId,
    FunctionId,
    IRConstructorHeaderV03,
    IRFunctionHeaderV03,
    IRModuleV03,
    external_contract_fingerprint,
)
from verity.ir_v03_body import (
    IRV03Assert,
    IRV03Assign,
    IRV03Binary,
    IRV03Binding,
    IRV03BodyModule,
    IRV03Borrow,
    IRV03Call,
    IRV03Compare,
    IRV03Constructor,
    IRV03ObjectMethodCall,
    IRV03ConstructorPattern,
    IRV03FunctionBody,
    IRV03If,
    IRV03Literal,
    IRV03Match,
    IRV03MatchCase,
    IRV03Move,
    IRV03OwnershipPhi,
    IRV03RefinementCheck,
    IRV03Release,
    IRV03Return,
    IRV03Unary,
    IRV03Variable,
    IRV03While,
    IRV03WildcardPattern,
    validate_body_module,
)
from verity.types import (
    BOOL,
    INT,
    STRING,
    AppliedType,
    TypeAlgebraError,
    TypeConstructorInfo,
    TypeExpr,
    TypeVariable,
    substitute_type,
    unify_types,
)


class IRV03LoweringError(ValueError):
    """Raised when source semantics cannot be represented faithfully in IR v0.3."""


_PRIMITIVES: dict[str, TypeExpr] = {"Int": INT, "Bool": BOOL, "String": STRING}

def _type_from_reference(reference, variables: frozenset[str]) -> TypeExpr:
    if reference.name in variables:
        if reference.arguments:
            raise IRV03LoweringError(
                f"type parameter '{reference.name}' cannot take arguments"
            )
        result: TypeExpr = TypeVariable(reference.name)
    elif reference.name in _PRIMITIVES:
        if reference.arguments:
            raise IRV03LoweringError(
                f"primitive type '{reference.name}' cannot take arguments"
            )
        result = _PRIMITIVES[reference.name]
    else:
        result = AppliedType(
            reference.name,
            tuple(_type_from_reference(item, variables) for item in reference.arguments),
        )
    if reference.predicate is not None:
        from verity.frontend.ast import expression_label
        from verity.types import RefinementType

        result = RefinementType(result, expression_label(reference.predicate))
    return result


def _base_type(value: TypeExpr) -> TypeExpr:
    from verity.types import RefinementType

    return value.base if isinstance(value, RefinementType) else value


def _is_assignable(expected: TypeExpr, actual: TypeExpr) -> bool:
    from verity.types import RefinementType

    return expected == actual or (
        isinstance(actual, RefinementType) and actual.base == expected
    )


def _refinement_predicates(module: ModuleUnit) -> dict[str, object]:
    from verity.frontend.ast import expression_label

    references = []
    for declaration in module.type_declarations:
        for variant in declaration.variants:
            references.extend(field.type for field in variant.fields)
    for function in module.declarations:
        references.extend(
            parameter.type_reference
            for parameter in function.parameters
            if parameter.type_reference is not None
        )
        if function.return_type_reference is not None:
            references.append(function.return_type_reference)

        def collect_statements(statements) -> None:
            for statement in statements:
                if isinstance(statement, LetStatement) and statement.type_reference is not None:
                    references.append(statement.type_reference)
                elif isinstance(statement, IfStatement):
                    collect_statements(statement.then_body)
                    collect_statements(statement.else_body)
                elif isinstance(statement, WhileStatement):
                    collect_statements(statement.body)
                elif isinstance(statement, MatchStatement):
                    for case in statement.cases:
                        collect_statements(case.body)

        collect_statements(function.body)

    predicates = {}
    pending = list(references)
    while pending:
        reference = pending.pop()
        if reference.predicate is not None:
            predicates[expression_label(reference.predicate)] = reference.predicate
        pending.extend(reference.arguments)
    return predicates


@dataclass(frozen=True, slots=True)
class _Local:
    symbol: SymbolId
    type: TypeExpr
    mutable: bool = False


class _FunctionLowerer:
    def __init__(
        self,
        declaration: FunctionDeclaration,
        functions: dict[str, IRFunctionHeaderV03],
        constructors: dict[str, IRConstructorHeaderV03],
        type_constructors: dict[str, TypeConstructorInfo],
        refinement_predicates: dict[str, object],
        field_accessors: dict[tuple[str, str], tuple[IRFunctionHeaderV03, TypeExpr]],
        external_modules: dict[str, object] | None = None,
    ) -> None:
        self.declaration = declaration
        self.functions = functions
        self.constructors = constructors
        self.type_constructors = type_constructors
        self.refinement_predicates = refinement_predicates
        self.field_accessors = field_accessors
        self.external_modules = dict(external_modules or {})
        self.type_parameters = frozenset(declaration.type_parameters)
        self.result_type = _type_from_reference(
            declaration.return_type_reference, self.type_parameters
        )
        self.scopes: list[dict[str, _Local]] = [{}]
        self.next_symbol = 0
        self.moved_symbols: set[SymbolId] = set()

    def symbol(self) -> SymbolId:
        result = SymbolId(self.next_symbol)
        self.next_symbol += 1
        return result

    def apply_refinement(self, value, actual_type, expected_type, span):
        from verity.types import RefinementType

        if not isinstance(expected_type, RefinementType):
            return value, actual_type
        if actual_type == expected_type:
            return value, expected_type
        if _base_type(actual_type) != expected_type.base:
            raise IRV03LoweringError(
                f"refined value expects {expected_type.base!r}, got {actual_type!r}"
            )
        predicate_ast = self.refinement_predicates.get(expected_type.predicate)
        if predicate_ast is None:
            raise IRV03LoweringError(
                "refinement predicate metadata is missing from the source module"
            )
        value_symbol = self.symbol()
        self.scopes.append({
            "value": _Local(value_symbol, expected_type.base, False)
        })
        predicate, predicate_type = self.expression(predicate_ast)
        self.scopes.pop()
        if predicate_type != BOOL:
            raise IRV03LoweringError("refinement predicate must have type Bool")
        return (
            IRV03RefinementCheck(
                value, predicate, value_symbol, expected_type, span
            ),
            expected_type,
        )

    def lookup(self, name: str) -> _Local:
        for scope in reversed(self.scopes):
            if name in scope:
                return scope[name]
        raise IRV03LoweringError(f"unresolved source name '{name}' reached IR v0.3 lowering")

    def expression(self, expression, expected_type: TypeExpr | None = None):
        span = expression.span
        if isinstance(expression, IntegerLiteral):
            return IRV03Literal(expression.value, INT, span), INT
        if isinstance(expression, BooleanLiteral):
            return IRV03Literal(expression.value, BOOL, span), BOOL
        if isinstance(expression, StringLiteral):
            # Source strings retain their source lexeme in the typed AST.
            import ast
            try:
                value = ast.literal_eval(expression.lexeme)
            except (SyntaxError, ValueError) as exc:
                raise IRV03LoweringError("invalid string literal reached lowering") from exc
            if not isinstance(value, str):
                raise IRV03LoweringError("string literal did not decode to String")
            return IRV03Literal(value, STRING, span), STRING
        if isinstance(expression, NameExpression):
            local = self.lookup(expression.name)
            return IRV03Variable(local.symbol, local.type, span), local.type
        if isinstance(expression, AttributeExpression):
            receiver, receiver_type = self.expression(expression.receiver)
            receiver_base = _base_type(receiver_type)
            if not isinstance(receiver_base, AppliedType):
                raise IRV03LoweringError(
                    f"field access '{expression.attribute}' requires a nominal record receiver"
                )
            accessor = self.field_accessors.get(
                (receiver_base.constructor, expression.attribute)
            )
            if accessor is None:
                raise IRV03LoweringError(
                    f"nominal type '{receiver_base.constructor}' has no compiled field '{expression.attribute}'"
                )
            header, result_type = accessor
            if len(receiver_base.arguments) != len(header.type_parameters):
                raise IRV03LoweringError(
                    f"generic field accessor for '{receiver_base.constructor}' "
                    "received an invalid type-argument count"
                )
            substitutions = dict(zip(header.type_parameters, receiver_base.arguments))
            instantiated_result = substitute_type(result_type, substitutions)
            call = IRV03Call(
                header.function_id, receiver_base.arguments, (receiver,),
                instantiated_result, header.effects, span,
            )
            return self.apply_refinement(
                call, instantiated_result, expected_type, span
            )
        if isinstance(expression, CallExpression):
            if expression.name in {"move", "borrow", "borrow_mut"}:
                if len(expression.arguments) != 1 or not isinstance(
                    expression.arguments[0], NameExpression
                ):
                    raise IRV03LoweringError(
                        f"{expression.name} requires exactly one binding name"
                    )
                owner = self.lookup(expression.arguments[0].name)
                if expression.name == "move":
                    self.moved_symbols.add(owner.symbol)
                    return IRV03Move(owner.symbol, owner.type, span), owner.type
                mutable = expression.name == "borrow_mut"
                borrow_type = AppliedType("Borrow", (owner.type,))
                return (
                    IRV03Borrow(owner.symbol, mutable, borrow_type, span),
                    borrow_type,
                )
            call_name = expression.name
            call_arguments = expression.arguments
            if "." in expression.name:
                receiver_name, member_name = expression.name.split(".", 1)
                try:
                    receiver_local = self.lookup(receiver_name)
                except IRV03LoweringError:
                    receiver_local = None
                if receiver_local is not None:
                    receiver_type = _base_type(receiver_local.type)
                    # Opaque Python Object[T] method calls (M5 interop).
                    if (
                        isinstance(receiver_type, AppliedType)
                        and receiver_type.constructor == "Object"
                        and len(receiver_type.arguments) == 1
                    ):
                        object_type_name = getattr(
                            receiver_type.arguments[0], "constructor", None
                        ) or getattr(receiver_type.arguments[0], "name", None)
                        if not isinstance(object_type_name, str):
                            raise IRV03LoweringError(
                                f"Object method receiver has unsupported type argument"
                            )
                        contract = None
                        external_modules = getattr(self, "external_modules", {}) or {}
                        for manifest in external_modules.values():
                            methods = (getattr(manifest, "objects", {}) or {}).get(
                                object_type_name
                            )
                            if methods is None:
                                continue
                            for method in methods:
                                if method.name == member_name:
                                    contract = method
                                    break
                            if contract is not None:
                                break
                        if contract is None:
                            raise IRV03LoweringError(
                                f"method '{member_name}' is not declared for "
                                f"Object[{object_type_name}]"
                            )
                        if len(expression.arguments) != len(contract.parameters):
                            raise IRV03LoweringError(
                                f"Object[{object_type_name}].{member_name} expects "
                                f"{len(contract.parameters)} arguments, got "
                                f"{len(expression.arguments)}"
                            )
                        receiver_expr, _ = self.expression(
                            NameExpression(receiver_name, span)
                        )
                        args = []
                        for argument in expression.arguments:
                            arg_expr, _ = self.expression(argument)
                            args.append(arg_expr)
                        boundary = {
                            "Int": INT, "Bool": BOOL, "String": STRING,
                        }
                        result_type = boundary.get(contract.returns.name)
                        if result_type is None:
                            # Preserve Object[...] return types structurally.
                            if contract.returns.name == "Object" and contract.returns.arguments:
                                result_type = AppliedType(
                                    "Object",
                                    (AppliedType(contract.returns.arguments[0].name, ()),),
                                )
                            else:
                                raise IRV03LoweringError(
                                    f"Object method return type {contract.returns.name!r} "
                                    "is not supported by typed IR v0.3 yet"
                                )
                        effects = {
                            "pure": frozenset(),
                            "io": frozenset({"IO"}),
                            "state": frozenset({"State"}),
                            "unknown": frozenset({"IO", "State", "Unsafe"}),
                        }.get(contract.effect, frozenset({"IO", "State", "Unsafe"}))
                        return (
                            IRV03ObjectMethodCall(
                                receiver_expr,
                                member_name,
                                tuple(args),
                                result_type,
                                effects,
                                object_type_name,
                                span,
                            ),
                            result_type,
                        )
                    candidates = [
                        item for item in self.functions.values()
                        if item.name == member_name and item.parameter_types
                        and item.parameter_types[0] == receiver_type
                    ]
                    if len(candidates) != 1:
                        raise IRV03LoweringError(
                            f"method '{member_name}' is {'ambiguous' if candidates else 'not declared'} for receiver type {receiver_type!r}"
                        )
                    call_name = candidates[0].name
                    call_arguments = (
                        NameExpression(receiver_name, span), *expression.arguments
                    )
                else:
                    call_name = expression.name
            target = self.functions.get(call_name)
            if target is not None:
                expression = CallExpression(call_name, tuple(call_arguments), span)
                if len(expression.arguments) != len(target.parameter_types):
                    raise IRV03LoweringError(
                        f"call to '{call_name}' has the wrong number of arguments"
                    )
                # Function type parameters are universally quantified per
                # declaration. Alpha-rename them at each call site so a callee
                # parameter named T cannot collide with the caller's own T.
                fresh_names = {
                    name: f"__verity_call_{target.function_id.value}_{index}_{name}"
                    for index, name in enumerate(target.type_parameters)
                }
                freshening = {
                    name: TypeVariable(fresh_name)
                    for name, fresh_name in fresh_names.items()
                }
                fresh_parameters = tuple(
                    substitute_type(item, freshening)
                    for item in target.parameter_types
                )
                fresh_result = substitute_type(target.result_type, freshening)
                substitutions = {}
                arguments = []
                for index, (argument, parameter_type) in enumerate(
                    zip(expression.arguments, fresh_parameters)
                ):
                    instantiated = substitute_type(parameter_type, substitutions)
                    lowered_argument, argument_type = self.expression(argument, instantiated)
                    lowered_argument, argument_type = self.apply_refinement(
                        lowered_argument, argument_type, instantiated, argument.span
                    )
                    try:
                        substitutions = unify_types(
                            parameter_type,
                            (
                                argument_type
                                if _is_assignable(parameter_type, argument_type)
                                else _base_type(argument_type)
                            ),
                            substitutions,
                        )
                    except TypeAlgebraError as exc:
                        raise IRV03LoweringError(
                            f"argument {index + 1} to '{call_name}' has an incompatible type"
                        ) from exc
                    arguments.append(lowered_argument)
                if expected_type is not None:
                    try:
                        substitutions = unify_types(
                            _base_type(fresh_result),
                            _base_type(expected_type),
                            substitutions,
                        )
                    except TypeAlgebraError as exc:
                        raise IRV03LoweringError(
                            f"call to '{expression.name}' has an incompatible expected result type"
                        ) from exc
                missing = set(fresh_names.values()) - substitutions.keys()
                if missing:
                    raise IRV03LoweringError(
                        f"cannot infer type parameter(s) "
                        f"{', '.join(sorted(fresh_names))} for call to '{call_name}'"
                    )
                type_arguments = tuple(
                    substitutions[fresh_names[name]]
                    for name in target.type_parameters
                )
                result_type = substitute_type(fresh_result, substitutions)
                call = IRV03Call(
                    target.function_id, type_arguments, tuple(arguments), result_type,
                    target.effects, span,
                )
                return self.apply_refinement(call, result_type, expected_type, span)

            constructor = self.constructors.get(expression.name)
            if constructor is None:
                raise IRV03LoweringError(
                    f"call to '{expression.name}' is neither a declared function nor a constructor"
                )
            if len(expression.arguments) != len(constructor.field_types):
                raise IRV03LoweringError(
                    f"constructor '{expression.name}' has the wrong number of arguments"
                )
            parent_info = self.type_constructors.get(constructor.parent_type)
            if parent_info is None:
                raise IRV03LoweringError(
                    f"constructor '{expression.name}' has an unknown parent type"
                )
            # Constructor type variables are also universally quantified by
            # their parent ADT; keep them distinct from variables in the
            # enclosing function and from nested constructor instantiations.
            fresh_names = {
                name: f"__verity_ctor_{constructor.constructor_id.value}_{index}_{name}"
                for index, name in enumerate(parent_info.type_parameters)
            }
            freshening = {
                name: TypeVariable(fresh_name)
                for name, fresh_name in fresh_names.items()
            }
            result_template = AppliedType(
                constructor.parent_type,
                tuple(TypeVariable(fresh_names[name]) for name in parent_info.type_parameters),
            )
            fresh_field_types = tuple(
                substitute_type(field_type, freshening)
                for field_type in constructor.field_types
            )
            substitutions = {}
            if expected_type is not None:
                try:
                    substitutions = unify_types(
                        result_template, _base_type(expected_type), substitutions
                    )
                except TypeAlgebraError:
                    substitutions = {}
            arguments = []
            for index, (argument, field_type) in enumerate(
                zip(expression.arguments, fresh_field_types)
            ):
                instantiated = substitute_type(field_type, substitutions)
                lowered_argument, argument_type = self.expression(argument, instantiated)
                lowered_argument, argument_type = self.apply_refinement(
                    lowered_argument, argument_type, instantiated, argument.span
                )
                try:
                    substitutions = unify_types(
                        field_type,
                        (
                            argument_type
                            if _is_assignable(field_type, argument_type)
                            else _base_type(argument_type)
                        ),
                        substitutions,
                    )
                except TypeAlgebraError as exc:
                    raise IRV03LoweringError(
                        f"argument {index + 1} to constructor '{expression.name}' has an incompatible type"
                    ) from exc
                arguments.append(lowered_argument)
            missing = set(fresh_names.values()) - substitutions.keys()
            if missing:
                raise IRV03LoweringError(
                    f"cannot infer type parameter(s) "
                    f"{', '.join(sorted(fresh_names))} for constructor '{expression.name}'"
                )
            result_type = substitute_type(result_template, substitutions)
            constructed = IRV03Constructor(
                constructor.constructor_id, tuple(arguments), result_type, span
            )
            return self.apply_refinement(
                constructed, result_type, expected_type, span
            )
        if isinstance(expression, UnaryExpression):
            operand, operand_type = self.expression(expression.operand)
            if expression.operator == "-":
                if _base_type(operand_type) != INT:
                    raise IRV03LoweringError("unary '-' requires an Int operand")
                return IRV03Unary("-", operand, INT, span), INT
            if expression.operator == "not":
                if _base_type(operand_type) != BOOL:
                    raise IRV03LoweringError("'not' requires a Bool operand")
                return IRV03Unary("not", operand, BOOL, span), BOOL
            raise IRV03LoweringError(
                f"unary operator '{expression.operator}' is not supported by IR v0.3"
            )
        if isinstance(expression, ComparisonExpression):
            left, left_type = self.expression(expression.left)
            right, right_type = self.expression(expression.right)
            if _base_type(left_type) != _base_type(right_type):
                raise IRV03LoweringError("comparison operands must have identical types")
            if expression.operator in {"<", "<=", ">", ">="} and _base_type(left_type) not in {INT, STRING}:
                raise IRV03LoweringError(
                    "ordered comparisons require Int or String operands"
                )
            if expression.operator not in {"==", "!=", "<", "<=", ">", ">="}:
                raise IRV03LoweringError(
                    f"comparison operator '{expression.operator}' is not supported by IR v0.3"
                )
            return IRV03Compare(expression.operator, left, right, span), BOOL
        if isinstance(expression, BinaryExpression):
            left, left_type = self.expression(expression.left)
            right, right_type = self.expression(expression.right)
            if expression.operator in {"+", "-", "*", "//", "%"}:
                if _base_type(left_type) != INT or _base_type(right_type) != INT:
                    raise IRV03LoweringError(
                        f"arithmetic operator '{expression.operator}' requires Int operands"
                    )
                return IRV03Binary(expression.operator, left, right, INT, span), INT
            if expression.operator in {"and", "or"}:
                if _base_type(left_type) != BOOL or _base_type(right_type) != BOOL:
                    raise IRV03LoweringError(
                        f"boolean operator '{expression.operator}' requires Bool operands"
                    )
                return IRV03Binary(expression.operator, left, right, BOOL, span), BOOL
            raise IRV03LoweringError(
                f"binary operator '{expression.operator}' is not supported by IR v0.3"
            )
        raise IRV03LoweringError(
            f"expression '{type(expression).__name__}' is not yet representable in IR v0.3"
        )

    def statements(self, statements):
        lowered = []
        for statement in statements:
            if isinstance(statement, LetStatement):
                if statement.name in self.scopes[-1]:
                    raise IRV03LoweringError(
                        f"duplicate local '{statement.name}' reached IR v0.3 lowering"
                    )
                declared = None
                if statement.type_reference is not None:
                    declared = _type_from_reference(
                        statement.type_reference, self.type_parameters
                    )
                elif statement.type_name is not None:
                    declared = _PRIMITIVES.get(statement.type_name)
                    if declared is None:
                        raise IRV03LoweringError(
                            f"local type '{statement.type_name}' is outside the supported IR v0.3 type system"
                        )
                value, inferred = self.expression(statement.value, declared)
                if declared is not None:
                    value, inferred = self.apply_refinement(
                        value, inferred, declared, statement.span
                    )
                if declared is None:
                    declared = inferred
                if not _is_assignable(declared, inferred):
                    raise IRV03LoweringError(
                        f"local '{statement.name}' initializer type disagrees with its annotation"
                    )
                symbol = self.symbol()
                self.scopes[-1][statement.name] = _Local(symbol, declared, statement.mutable)
                lowered.append(IRV03Binding(symbol, declared, statement.mutable, value, statement.span))
            elif isinstance(statement, AssignmentStatement):
                local = self.lookup(statement.name)
                if not local.mutable:
                    raise IRV03LoweringError(
                        f"cannot assign to immutable binding '{statement.name}'"
                    )
                value, value_type = self.expression(statement.value, local.type)
                value, value_type = self.apply_refinement(
                    value, value_type, local.type, statement.span
                )
                if not _is_assignable(local.type, value_type):
                    raise IRV03LoweringError(
                        f"assignment to '{statement.name}' has a mismatched type"
                    )
                lowered.append(IRV03Assign(local.symbol, value, statement.span))
                self.moved_symbols.discard(local.symbol)
            elif isinstance(statement, ExpressionStatement):
                expression = statement.expression
                if not (
                    isinstance(expression, CallExpression)
                    and expression.name == "release"
                    and len(expression.arguments) == 1
                    and isinstance(expression.arguments[0], NameExpression)
                ):
                    raise IRV03LoweringError(
                        "only release(borrow_name) is supported as an expression statement"
                    )
                borrow = self.lookup(expression.arguments[0].name)
                if not (
                    isinstance(borrow.type, AppliedType)
                    and borrow.type.constructor == "Borrow"
                ):
                    raise IRV03LoweringError(
                        "release target is not a Borrow[T] binding"
                    )
                lowered.append(IRV03Release(borrow.symbol, statement.span))
            elif isinstance(statement, AssertStatement):
                condition, condition_type = self.expression(statement.condition)
                if _base_type(condition_type) != BOOL:
                    raise IRV03LoweringError("assertion condition must have type Bool")
                lowered.append(IRV03Assert(condition, statement.span))
            elif isinstance(statement, MatchStatement):
                subject, subject_type = self.expression(statement.subject)
                subject_base_type = _base_type(subject_type)
                if not isinstance(subject_base_type, AppliedType):
                    raise IRV03LoweringError(
                        "match subject must have a closed applied ADT type"
                    )
                parent_info = self.type_constructors.get(subject_base_type.constructor)
                if parent_info is None or len(subject_base_type.arguments) != parent_info.arity:
                    raise IRV03LoweringError(
                        "match subject has an unknown or malformed ADT type"
                    )
                substitutions = dict(
                    zip(parent_info.type_parameters, subject_base_type.arguments)
                )
                cases = []
                moved_before_match = set(self.moved_symbols)
                case_moved_states = []
                for case in statement.cases:
                    self.moved_symbols.clear()
                    self.moved_symbols.update(moved_before_match)
                    self.scopes.append({})
                    if isinstance(case.pattern, WildcardPattern):
                        pattern = IRV03WildcardPattern(case.pattern.span)
                    elif isinstance(case.pattern, ConstructorPattern):
                        constructor = self.constructors.get(case.pattern.name)
                        if constructor is None or constructor.parent_type != subject_base_type.constructor:
                            raise IRV03LoweringError(
                                f"pattern constructor '{case.pattern.name}' does not belong to '{subject_type.constructor}'"
                            )
                        binder_types = tuple(
                            substitute_type(field, substitutions)
                            for field in constructor.field_types
                        )
                        if len(case.pattern.bindings) != len(binder_types):
                            raise IRV03LoweringError(
                                f"pattern '{case.pattern.name}' has the wrong binder count"
                            )
                        binders = []
                        for name, binder_type in zip(case.pattern.bindings, binder_types):
                            symbol = self.symbol()
                            if name != "_":
                                if name in self.scopes[-1]:
                                    raise IRV03LoweringError(
                                        f"duplicate pattern binder '{name}'"
                                    )
                                self.scopes[-1][name] = _Local(symbol, binder_type, False)
                            # Even an ignored field gets a unique IR identity so
                            # constructor field positions remain explicit. The
                            # underscore is deliberately not visible by name.
                            binders.append((symbol, binder_type))
                        pattern = IRV03ConstructorPattern(
                            constructor.constructor_id, tuple(binders), case.pattern.span
                        )
                    else:
                        raise IRV03LoweringError("unsupported match pattern")
                    case_body = self.statements(case.body)
                    self.scopes.pop()
                    cases.append(IRV03MatchCase(pattern, case_body, case.span))
                    case_moved_states.append(set(self.moved_symbols))
                self.moved_symbols.clear()
                for case_moved in case_moved_states:
                    self.moved_symbols.update(case_moved)
                lowered.append(IRV03Match(subject, tuple(cases), statement.span))
            elif isinstance(statement, WhileStatement):
                condition, condition_type = self.expression(statement.condition)
                if condition_type != BOOL:
                    raise IRV03LoweringError("loop condition must have type Bool")
                invariants = []
                for invariant in statement.invariants:
                    lowered_invariant, invariant_type = self.expression(invariant)
                    if _base_type(invariant_type) != BOOL:
                        raise IRV03LoweringError("loop invariant must have type Bool")
                    invariants.append(lowered_invariant)
                moved_before = set(self.moved_symbols)
                self.scopes.append({})
                loop_body = self.statements(statement.body)
                self.scopes.pop()
                moved_after = set(self.moved_symbols)
                self.moved_symbols.clear()
                self.moved_symbols.update(moved_before | moved_after)
                lowered.append(IRV03While(condition, tuple(invariants), loop_body, statement.span))
            elif isinstance(statement, ReturnStatement):
                if statement.value is None:
                    raise IRV03LoweringError("bare return is not representable in typed IR v0.3")
                value, value_type = self.expression(statement.value, self.result_type)
                value, value_type = self.apply_refinement(
                    value, value_type, self.result_type, statement.span
                )
                if not _is_assignable(self.result_type, value_type):
                    raise IRV03LoweringError("return value type disagrees with function result type")
                lowered.append(IRV03Return(value, statement.span))
            elif isinstance(statement, IfStatement):
                condition, condition_type = self.expression(statement.condition)
                if condition_type != BOOL:
                    raise IRV03LoweringError("conditional expression must have type Bool")
                moved_before = set(self.moved_symbols)
                self.scopes.append({})
                then_body = self.statements(statement.then_body)
                self.scopes.pop()
                then_moved = set(self.moved_symbols)
                self.moved_symbols.clear()
                self.moved_symbols.update(moved_before)
                self.scopes.append({})
                else_body = self.statements(statement.else_body)
                self.scopes.pop()
                else_moved = set(self.moved_symbols)
                self.moved_symbols.clear()
                self.moved_symbols.update(then_moved | else_moved)
                lowered.append(IRV03If(condition, then_body, else_body, statement.span))
                if then_moved != else_moved:
                    lowered.append(IRV03OwnershipPhi(
                        condition,
                        tuple(sorted(then_moved, key=lambda item: item.value)),
                        tuple(sorted(else_moved, key=lambda item: item.value)),
                        tuple(sorted(then_moved | else_moved, key=lambda item: item.value)),
                        statement.span,
                    ))
            else:
                raise IRV03LoweringError(
                    f"statement '{type(statement).__name__}' is not yet representable in IR v0.3"
                )
        return tuple(lowered)

    def lower(self, function_id: FunctionId) -> IRV03FunctionBody:
        parameter_symbols = []
        parameter_prefix = []
        for parameter in self.declaration.parameters:
            if parameter.type_reference is None:
                value_type = _PRIMITIVES.get(parameter.type_name)
            else:
                value_type = _type_from_reference(
                    parameter.type_reference, self.type_parameters
                )
            if value_type is None:
                raise IRV03LoweringError(
                    f"parameter '{parameter.name}' has an unsupported type"
                )
            symbol = self.symbol()
            self.scopes[0][parameter.name] = _Local(symbol, value_type, False)
            parameter_symbols.append(symbol)
            from verity.types import RefinementType

            if isinstance(value_type, RefinementType):
                checked, checked_type = self.apply_refinement(
                    IRV03Variable(symbol, value_type, parameter.span),
                    value_type.base,
                    value_type,
                    parameter.span,
                )
                alias = self.symbol()
                # Keep source-level parameter references bound to the declared
                # parameter identity. The prefix binding performs the runtime
                # refinement check without changing contract/name resolution.
                parameter_prefix.append(
                    IRV03Binding(alias, checked_type, False, checked, parameter.span)
                )
        requires = []
        for clause in self.declaration.requires:
            lowered_clause, clause_type = self.expression(clause)
            if _base_type(clause_type) != BOOL:
                raise IRV03LoweringError("requires clause must have type Bool")
            requires.append(lowered_clause)

        result_symbol = None
        ensures = []
        if self.declaration.ensures:
            result_symbol = self.symbol()
            self.scopes.append({
                "result": _Local(result_symbol, self.result_type, False)
            })
            for clause in self.declaration.ensures:
                lowered_clause, clause_type = self.expression(clause)
                if clause_type != BOOL:
                    raise IRV03LoweringError("ensures clause must have type Bool")
                ensures.append(lowered_clause)
            self.scopes.pop()

        body = tuple(parameter_prefix) + self.statements(self.declaration.body)
        return IRV03FunctionBody(
            function_id,
            tuple(parameter_symbols),
            body,
            tuple(requires),
            tuple(ensures),
            result_symbol,
        )


def lower_ast_v03(
    root, *, external_modules: dict[str, object] | None = None
) -> IRV03BodyModule:
    """Lower source and manifest-declared Python calls into validated typed IR.

    External headers receive stable module-local identities and retain their
    module, alias, symbol, trust label, signature and effects. Their
    implementations never become Verity function bodies or verified code.
    """
    semantic = analyze_ast(root, external_modules=external_modules)
    if semantic.diagnostics:
        first = semantic.diagnostics[0]
        raise IRV03LoweringError(f"{first.code}: {first.message}")
    module: ModuleUnit = module_from_ast(root)
    external_modules = dict(external_modules or {})
    source_imports = {
        imported.alias or imported.module_path[-1]: ".".join(imported.module_path)
        for imported in module.imports
    }
    if set(source_imports) != set(external_modules):
        raise IRV03LoweringError(
            "Python import aliases must have exactly one resolved interop manifest"
        )

    type_constructors_list = [
        TypeConstructorInfo(
            declaration.name,
            len(declaration.type_parameters),
            declaration.type_parameters,
        )
        for declaration in module.type_declarations
    ]
    # Nominal Object[T] type arguments declared by interop manifests become
    # zero-arity type constructors for IR well-formedness. They are not
    # constructible ADTs; only opaque handles of type Object[T] exist.
    declared_names = {item.name for item in type_constructors_list}
    for manifest in external_modules.values():
        for object_name in (getattr(manifest, "objects", {}) or {}):
            if object_name not in declared_names:
                type_constructors_list.append(TypeConstructorInfo(object_name, 0))
                declared_names.add(object_name)
    type_constructors = tuple(type_constructors_list)
    type_constructors_by_name = {item.name: item for item in type_constructors}
    from verity.types import BUILTIN_CONSTRUCTORS

    type_constructors_by_name.update(BUILTIN_CONSTRUCTORS)

    constructor_headers = []
    constructors_by_name = {}
    constructor_index = 0
    for declaration in module.type_declarations:
        variables = frozenset(declaration.type_parameters)
        for variant in declaration.variants:
            header = IRConstructorHeaderV03(
                ConstructorId(constructor_index),
                variant.name,
                declaration.name,
                tuple(
                    _type_from_reference(field.type, variables)
                    for field in variant.fields
                ),
                variant.span,
            )
            constructor_index += 1
            constructor_headers.append(header)
            constructors_by_name[variant.name] = header

    builtin_fields = {
        "None": ("Option", ()),
        "Some": ("Option", (TypeVariable("T"),)),
        "Ok": ("Result", (TypeVariable("T"),)),
        "Err": ("Result", (TypeVariable("E"),)),
    }
    for offset, (name, (parent, fields)) in enumerate(builtin_fields.items()):
        constructors_by_name[name] = IRConstructorHeaderV03(
            ConstructorId(constructor_index + offset),
            name,
            parent,
            fields,
            module.span,
        )

    headers = []
    function_ids: dict[str, FunctionId] = {}
    for index, declaration in enumerate(module.declarations):
        variables = frozenset(declaration.type_parameters)
        parameter_types = tuple(
            _type_from_reference(parameter.type_reference, variables)
            if parameter.type_reference is not None
            else _PRIMITIVES[parameter.type_name]
            for parameter in declaration.parameters
        )
        result_type = (
            _type_from_reference(declaration.return_type_reference, variables)
            if declaration.return_type_reference is not None
            else _PRIMITIVES[declaration.return_type]
        )
        function_id = FunctionId(index)
        headers.append(
            IRFunctionHeaderV03(
                function_id,
                declaration.name,
                declaration.type_parameters,
                parameter_types,
                result_type,
                frozenset(declaration.effects),
                declaration.span,
            )
        )
        function_ids[declaration.name] = function_id

    used_external_names: set[str] = set()

    def collect_external_calls(value: object) -> None:
        if isinstance(value, CallExpression) and "." in value.name:
            used_external_names.add(value.name)
        if is_dataclass(value):
            for item in dataclass_fields(value):
                collect_external_calls(getattr(value, item.name))
        elif isinstance(value, (tuple, list)):
            for item in value:
                collect_external_calls(item)

    collect_external_calls(module.declarations)

    external_headers: list[IRFunctionHeaderV03] = []
    external_by_source_name: dict[str, IRFunctionHeaderV03] = {}
    external_id = len(headers)
    reserved_function_names = {item.name for item in headers}
    boundary_types = {"Int": INT, "Bool": BOOL, "String": STRING}
    for alias in sorted(external_modules):
        manifest = external_modules[alias]
        expected_module = source_imports.get(alias)
        if expected_module is None or getattr(manifest, "module", None) != expected_module:
            raise IRV03LoweringError(
                f"Python manifest for alias '{alias}' does not match its source import"
            )
        for contract in sorted(manifest.functions, key=lambda item: item.name):
            source_name = f"{alias}.{contract.name}"
            if source_name not in used_external_names:
                continue
            if contract.async_call:
                raise IRV03LoweringError(
                    f"foreign function '{source_name}' is asynchronous; "
                    "source-level async/await lowering is not supported yet"
                )
            try:
                parameter_types = tuple(
                    boundary_types[item.type.name]
                    if not item.type.arguments else None
                    for item in contract.parameters
                )
                result_type = (
                    boundary_types[contract.returns.name]
                    if not contract.returns.arguments else None
                )
            except KeyError as exc:
                raise IRV03LoweringError(
                    f"foreign function '{alias}.{contract.name}' uses a boundary "
                    "type not yet supported by typed IR v0.3 source calls; "
                    "currently supported: Int, Bool, String"
                ) from exc
            if any(item is None for item in parameter_types) or result_type is None:
                raise IRV03LoweringError(
                    f"foreign function '{alias}.{contract.name}' uses a generic "
                    "boundary type not yet supported by typed IR v0.3 source calls"
                )
            effects = {
                "pure": frozenset(),
                "io": frozenset({"IO"}),
                "state": frozenset({"State"}),
                "unknown": frozenset({"IO", "State", "Unsafe"}),
            }[contract.effect]
            internal_name = f"__verity_external_{external_id}"
            while internal_name in reserved_function_names:
                internal_name += "_"
            reserved_function_names.add(internal_name)
            header = IRFunctionHeaderV03(
                FunctionId(external_id),
                internal_name,
                (),
                parameter_types,
                result_type,
                effects,
                module.span,
                manifest.module,
                alias,
                contract.name,
                manifest.trust,
                external_contract_fingerprint(
                    manifest.module, alias, contract.name, manifest.trust,
                    parameter_types, result_type, effects,
                    tuple(contract.requires), tuple(contract.ensures),
                    tuple(contract.exceptions),
                ),
                tuple(contract.requires),
                tuple(contract.ensures),
                tuple(contract.exceptions),
            )
            external_id += 1
            external_headers.append(header)
            external_by_source_name[source_name] = header

    all_headers = [*headers, *external_headers]
    functions_by_name = {item.name: item for item in headers}
    functions_by_name.update(external_by_source_name)
    field_accessors: dict[tuple[str, str], tuple[IRFunctionHeaderV03, TypeExpr]] = {}
    accessor_headers: list[IRFunctionHeaderV03] = []
    accessor_specs: list[tuple[IRFunctionHeaderV03, IRConstructorHeaderV03, int, TypeExpr]] = []
    next_generated_id = external_id
    for declaration in module.type_declarations:
        if len(declaration.variants) != 1:
            continue
        variant = declaration.variants[0]
        constructor = constructors_by_name[variant.name]
        type_variables = frozenset(declaration.type_parameters)
        owner_type = AppliedType(
            declaration.name,
            tuple(TypeVariable(name) for name in declaration.type_parameters),
        )
        for field_index, field in enumerate(variant.fields):
            field_type = _type_from_reference(field.type, type_variables)
            accessor_name = f"__verity_nominal_get_{declaration.name}_{field.name}"
            header = IRFunctionHeaderV03(
                FunctionId(next_generated_id), accessor_name,
                declaration.type_parameters,
                (owner_type,), field_type,
                frozenset(), field.span,
            )
            next_generated_id += 1
            accessor_headers.append(header)
            accessor_specs.append((header, constructor, field_index, field_type))
            field_accessors[(declaration.name, field.name)] = (header, field_type)

    refinement_predicates = _refinement_predicates(module)
    bodies = [
        _FunctionLowerer(
            declaration,
            functions_by_name,
            constructors_by_name,
            type_constructors_by_name,
            refinement_predicates,
            field_accessors,
            external_modules,
        ).lower(function_ids[declaration.name])
        for declaration in module.declarations
    ]
    for header, constructor, selected_index, field_type in accessor_specs:
        span = header.span
        owner_type = header.parameter_types[0]
        owner_symbol = SymbolId(0)
        binder_symbols = tuple(SymbolId(index + 1) for index in range(len(constructor.field_types)))
        binder_types = tuple(constructor.field_types)
        pattern = IRV03ConstructorPattern(
            constructor.constructor_id,
            tuple(zip(binder_symbols, binder_types)),
            span,
        )
        selected = IRV03Variable(binder_symbols[selected_index], field_type, span)
        match = IRV03Match(
            IRV03Variable(owner_symbol, owner_type, span),
            (IRV03MatchCase(pattern, (IRV03Return(selected, span),), span),),
            span,
        )
        bodies.append(IRV03FunctionBody(
            header.function_id, (owner_symbol,), (match,)
        ))

    result = IRV03BodyModule(
        IRModuleV03(
            module.module_path[-1],
            type_constructors,
            tuple(constructor_headers),
            (*all_headers, *accessor_headers),
        ),
        tuple(bodies),
    )
    diagnostics = validate_body_module(result)
    if diagnostics:
        first = diagnostics[0]
        raise IRV03LoweringError(f"{first.code}: {first.message}")
    return result
