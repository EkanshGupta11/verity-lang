"""First static-semantics pass for Verity's core language."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from verity.frontend.ast import (
    AlgebraicTypeDeclaration,
    AssertStatement,
    AssignmentStatement,
    ASTNode,
    AttributeExpression,
    BinaryExpression,
    BooleanLiteral,
    CallExpression,
    ComparisonExpression,
    ConstructorPattern,
    Expression,
    ExpressionStatement,
    FunctionDeclaration,
    IfStatement,
    IntegerLiteral,
    LetStatement,
    MatchStatement,
    ModuleUnit,
    NameExpression,
    ReturnStatement,
    SourceSpan,
    Statement,
    StringLiteral,
    TypeReference,
    UnaryExpression,
    VariantConstructor,
    WhileStatement,
    WildcardPattern,
    module_from_ast,
)


class VerityType(str, Enum):
    INT = "Int"
    BOOL = "Bool"
    STRING = "String"


@dataclass(frozen=True, slots=True)
class SemanticDiagnostic:
    code: str
    message: str
    span: SourceSpan

    def format(self, filename: str = "<string>") -> str:
        return (
            f"{filename}:{self.span.start_line}:{self.span.start_column}: "
            f"{self.code}: {self.message}"
        )


@dataclass(frozen=True, slots=True)
class RefinementObligation:
    kind: str
    predicate: Expression
    value: Expression
    span: SourceSpan


@dataclass(frozen=True, slots=True)
class SemanticResult:
    diagnostics: tuple[SemanticDiagnostic, ...]
    obligations: tuple[RefinementObligation, ...] = ()

    @property
    def ok(self) -> bool:
        return not self.diagnostics


@dataclass(frozen=True, slots=True)
class _Binding:
    type: VerityType | str
    mutable: bool


_VALUE_TYPES = {
    "Int": VerityType.INT,
    "Bool": VerityType.BOOL,
    "String": VerityType.STRING,
}

_BUILTIN_TYPE_ARITIES = {
    "Option": 1,
    "Result": 2,
    "Untrusted": 1,
    "Trusted": 2,
    "Sanitized": 2,
    "Secret": 2,
    "Capability": 1,
    "HtmlText": 0,
    "UrlComponent": 0,
    "ShellArgument": 0,
    "Credential": 0,
    "PersonalData": 0,
    "SessionState": 0,
    "FilesystemPath": 0,
    "ValidatedInput": 0,
    # Python interop boundary types (opaque handles; methods resolved via manifests).
    "Object": 1,
    "Resource": 0,
    "Callback": 1,
}
_BUILTIN_TYPE_NAMES = frozenset({"Int", "Bool", "String", *_BUILTIN_TYPE_ARITIES})

def _security_wrapper_inner(value: str, wrapper: str) -> str:
    prefix = f"{wrapper}["
    if not value.startswith(prefix) or not value.endswith("]"):
        return ""
    body = value[len(prefix):-1]
    depth = 0
    for index, character in enumerate(body):
        if character == "[":
            depth += 1
        elif character == "]":
            depth -= 1
        elif character == "," and depth == 0:
            return body[:index].strip()
    return body.strip()


class _Analyzer:
    def __init__(self, external_modules: dict[str, object] | None = None) -> None:
        self.diagnostics: list[SemanticDiagnostic] = []
        self.scopes: list[dict[str, _Binding]] = []
        self.return_type: VerityType | str | None = None
        self.functions: dict[str, FunctionDeclaration] = {}
        self.constructors: dict[str, tuple[AlgebraicTypeDeclaration, VariantConstructor]] = {}
        self.type_arities: dict[str, int] = dict(_BUILTIN_TYPE_ARITIES)
        self.function_type_parameters: frozenset[str] = frozenset()
        self.observed_effects: set[str] = set()
        self.type_declarations: dict[str, AlgebraicTypeDeclaration] = {}
        self.obligations: list[RefinementObligation] = []
        self.pure_context = False
        self.refinement_context = False
        self.return_type_reference: TypeReference | None = None
        self.moved_bindings: set[str] = set()
        self.owner_borrows: dict[str, dict[str, str]] = {}
        self.borrow_bindings: dict[str, tuple[str, str]] = {}
        self.released_borrows: set[str] = set()
        self.pending_borrow: tuple[str, str] | None = None
        self.external_modules = dict(external_modules or {})

    def error(self, code: str, message: str, node: ASTNode) -> None:
        self.diagnostics.append(SemanticDiagnostic(code, message, node.span))

    @staticmethod
    def _type_label(value: VerityType | str) -> str:
        return value.value if isinstance(value, VerityType) else value

    @staticmethod
    def _reference_label(reference: TypeReference) -> str:
        if not reference.arguments:
            return reference.name
        arguments = ", ".join(
            _Analyzer._reference_label(argument) for argument in reference.arguments
        )
        return f"{reference.name}[{arguments}]"

    def expect_at(
        self,
        actual: VerityType | str | None,
        expected: VerityType,
        span: SourceSpan,
        context: str,
    ) -> None:
        if actual is not None and actual != expected:
            self.diagnostics.append(
                SemanticDiagnostic(
                    "V1003",
                    f"{context} requires {expected.value}, got {self._type_label(actual)}",
                    span,
                )
            )

    def _validate_refinement_predicate(
        self,
        reference: TypeReference,
        *,
        context: str,
    ) -> None:
        if reference.predicate is None:
            return
        base_type = self._reference_label(
            TypeReference(reference.name, reference.arguments, reference.span)
        )
        base_type_value = _VALUE_TYPES.get(base_type, base_type)
        previous_pure = self.pure_context
        previous_refinement = self.refinement_context
        previous_effects = set(self.observed_effects)
        self.pure_context = True
        self.refinement_context = True
        self.scopes.append({"value": _Binding(base_type_value, False)})
        predicate_type = self._typed_expression(reference.predicate)
        self.scopes.pop()
        self.pure_context = previous_pure
        self.refinement_context = previous_refinement
        self.observed_effects.difference_update(
            self.observed_effects - previous_effects
        )
        if predicate_type != VerityType.BOOL:
            self.diagnostics.append(
                SemanticDiagnostic(
                    "V1041",
                    f"{context} refinement predicate must have type Bool",
                    reference.predicate.span,
                )
            )

    def _validate_refinement_tree(
        self,
        reference: TypeReference,
        *,
        context: str,
        top_level: bool = True,
    ) -> None:
        if reference.predicate is not None:
            if not top_level:
                self.diagnostics.append(
                    SemanticDiagnostic(
                        "V1042",
                        "nested refinement types are not supported in this M2 subset",
                        reference.span,
                    )
                )
            else:
                self._validate_refinement_predicate(reference, context=context)
        for argument in reference.arguments:
            self._validate_refinement_tree(
                argument, context=context, top_level=False
            )

    @staticmethod
    def _split_type_label(label: str) -> tuple[str, tuple[str, ...]]:
        opening = label.find("[")
        if opening < 0 or not label.endswith("]"):
            return label, ()
        name = label[:opening]
        body = label[opening + 1:-1]
        depth = 0
        start = 0
        parts: list[str] = []
        for index, character in enumerate(body):
            if character == "[":
                depth += 1
            elif character == "]":
                depth -= 1
            elif character == "," and depth == 0:
                parts.append(body[start:index].strip())
                start = index + 1
        parts.append(body[start:].strip())
        return name, tuple(parts)

    def _match_type_reference(
        self,
        reference: TypeReference,
        actual: VerityType | str,
        variables: frozenset[str],
        substitutions: dict[str, VerityType | str],
    ) -> bool:
        label = self._type_label(actual)
        if reference.name in variables:
            if reference.arguments:
                return False
            previous = substitutions.get(reference.name)
            if previous is None:
                substitutions[reference.name] = actual
                return True
            return self._type_label(previous) == label
        actual_name, actual_arguments = self._split_type_label(label)
        if actual_name != reference.name or len(actual_arguments) != len(reference.arguments):
            return False
        return all(
            self._match_type_reference(
                expected_argument,
                _VALUE_TYPES.get(actual_argument, actual_argument),
                variables,
                substitutions,
            )
            for expected_argument, actual_argument in zip(reference.arguments, actual_arguments)
        )

    def _instantiate_type_reference(
        self,
        reference: TypeReference,
        substitutions: dict[str, VerityType | str],
    ) -> VerityType | str:
        if reference.name in substitutions and not reference.arguments:
            return substitutions[reference.name]
        if not reference.arguments:
            return _VALUE_TYPES.get(reference.name, reference.name)
        arguments = ", ".join(
            self._type_label(self._instantiate_type_reference(argument, substitutions))
            for argument in reference.arguments
        )
        return f"{reference.name}[{arguments}]"

    def _security_intrinsic(
        self, expression: CallExpression
    ) -> tuple[bool, VerityType | str | None]:
        """Type-check the closed security-intrinsic surface."""
        sanitizers = {
            "html_escape": "HtmlText",
            "url_encode": "UrlComponent",
            "shell_arg": "ShellArgument",
        }
        if expression.name in sanitizers:
            if len(expression.arguments) != 1:
                self.diagnostics.append(SemanticDiagnostic(
                    "V1070", f"{expression.name} expects exactly one argument", expression.span
                ))
                return True, None
            actual = self._typed_expression(expression.arguments[0])
            prefix = "Untrusted["
            if not isinstance(actual, str) or not actual.startswith(prefix) or not actual.endswith("]"):
                self.diagnostics.append(SemanticDiagnostic(
                    "V1070", f"{expression.name} requires Untrusted[T] input", expression.arguments[0].span
                ))
                return True, None
            inner = actual[len(prefix):-1]
            return True, f"Sanitized[{inner}, {sanitizers[expression.name]}]"

        if expression.name in {"validate_input", "validate_path"}:
            if len(expression.arguments) != 3:
                self.diagnostics.append(SemanticDiagnostic(
                    "V1071", f"{expression.name} expects value, validator and predicate", expression.span
                ))
                return True, None
            actual = self._typed_expression(expression.arguments[0])
            for argument in expression.arguments[1:]:
                self.expect_at(
                    self._typed_expression(argument), VerityType.STRING, argument.span,
                    "validator metadata",
                )
            prefix = "Untrusted["
            if not isinstance(actual, str) or not actual.startswith(prefix) or not actual.endswith("]"):
                self.diagnostics.append(SemanticDiagnostic(
                    "V1071", f"{expression.name} requires Untrusted[T] input",
                    expression.arguments[0].span,
                ))
                return True, None
            domain = "FilesystemPath" if expression.name == "validate_path" else "ValidatedInput"
            return True, f"Trusted[{actual[len(prefix):-1]}, {domain}]"

        if expression.name == "declassify":
            if len(expression.arguments) != 3:
                self.diagnostics.append(SemanticDiagnostic(
                    "V1072", "declassify expects value, category and reason", expression.span
                ))
                return True, None
            actual = self._typed_expression(expression.arguments[0])
            for argument in expression.arguments[1:]:
                self.expect_at(
                    self._typed_expression(argument), VerityType.STRING, argument.span,
                    "declassification metadata",
                )
            prefix = "Secret["
            if not isinstance(actual, str) or not actual.startswith(prefix) or not actual.endswith("]"):
                self.diagnostics.append(SemanticDiagnostic(
                    "V1072", "declassify requires Secret[T, Category] input",
                    expression.arguments[0].span,
                ))
                return True, None
            inner = _security_wrapper_inner(actual, "Secret")
            return True, inner

        if expression.name == "open_resource":
            if expression.arguments:
                self.diagnostics.append(SemanticDiagnostic(
                    "V1073", "open_resource currently takes no arguments", expression.span
                ))
                return True, None
            return True, "Capability[FilesystemPath]"

        if expression.name in {"close_resource", "use_resource"}:
            if len(expression.arguments) != 1:
                self.diagnostics.append(SemanticDiagnostic(
                    "V1073", f"{expression.name} expects one resource handle", expression.span
                ))
                return True, None
            actual = self._typed_expression(expression.arguments[0])
            if actual != "Capability[FilesystemPath]":
                self.diagnostics.append(SemanticDiagnostic(
                    "V1073", f"{expression.name} requires Capability[FilesystemPath]",
                    expression.arguments[0].span,
                ))
            return True, None

        if expression.name in {"grant_capability", "authorize_capability"}:
            if len(expression.arguments) != 2:
                self.diagnostics.append(SemanticDiagnostic(
                    "V1074", f"{expression.name} expects resource and action strings", expression.span
                ))
                return True, None
            for argument in expression.arguments:
                self.expect_at(
                    self._typed_expression(argument), VerityType.STRING, argument.span,
                    "capability metadata",
                )
            return True, None

        sink_specs = {
            "html_sink": ("Sanitized[", ", HtmlText]"),
            "sink_html": ("Sanitized[", ", HtmlText]"),
            "url_sink": ("Sanitized[", ", UrlComponent]"),
            "sink_url": ("Sanitized[", ", UrlComponent]"),
            "shell_sink": ("Sanitized[", ", ShellArgument]"),
            "sink_shell": ("Sanitized[", ", ShellArgument]"),
            "exec_sink": ("Sanitized[", ", ShellArgument]"),
            "sink_exec": ("Sanitized[", ", ShellArgument]"),
        }
        if expression.name in sink_specs:
            if len(expression.arguments) != 1:
                self.diagnostics.append(SemanticDiagnostic(
                    "V1075", f"{expression.name} expects one context-sanitized argument",
                    expression.span,
                ))
                return True, None
            actual = self._typed_expression(expression.arguments[0])
            prefix, suffix = sink_specs[expression.name]
            if not isinstance(actual, str) or not actual.startswith(prefix) or not actual.endswith(suffix):
                self.diagnostics.append(SemanticDiagnostic(
                    "V1075", f"{expression.name} requires a matching Sanitized[T, Context] value",
                    expression.arguments[0].span,
                ))
            return True, None

        if expression.name in {"public_sink", "sink_public", "network_sink", "sink_network"}:
            if len(expression.arguments) != 1:
                self.diagnostics.append(SemanticDiagnostic(
                    "V1076", f"{expression.name} expects one argument", expression.span
                ))
                return True, None
            actual = self._typed_expression(expression.arguments[0])
            if isinstance(actual, str) and actual.startswith("Secret["):
                self.diagnostics.append(SemanticDiagnostic(
                    "V1076", f"{expression.name} cannot receive a Secret[T, Category] value",
                    expression.arguments[0].span,
                ))
            return True, None

        if expression.name in {"sql_sink", "sink_sql"}:
            if len(expression.arguments) != 2:
                self.diagnostics.append(SemanticDiagnostic(
                    "V1077", "sql_sink expects query value and registered API name", expression.span
                ))
                return True, None
            self._typed_expression(expression.arguments[0])
            self.expect_at(
                self._typed_expression(expression.arguments[1]), VerityType.STRING,
                expression.arguments[1].span, "SQL API name",
            )
            return True, None

        if expression.name in {"path_sink", "sink_path"}:
            if len(expression.arguments) != 5:
                self.diagnostics.append(SemanticDiagnostic(
                    "V1078", "path_sink expects value, path, capability, validator and action",
                    expression.span,
                ))
                return True, None
            actual = self._typed_expression(expression.arguments[0])
            if actual != "Trusted[String, FilesystemPath]":
                self.diagnostics.append(SemanticDiagnostic(
                    "V1078", "path_sink requires Trusted[String, FilesystemPath]",
                    expression.arguments[0].span,
                ))
            for argument in expression.arguments[1:]:
                self.expect_at(
                    self._typed_expression(argument), VerityType.STRING, argument.span,
                    "path-safety metadata",
                )
            return True, None

        return False, None

    def _call_expression(
        self,
        expression: CallExpression,
        expected_type: VerityType | str | None = None,
    ) -> VerityType | str | None:
        if "." in expression.name:
            receiver_name, member_name = expression.name.split(".", 1)
            receiver_binding = next(
                (scope[receiver_name] for scope in reversed(self.scopes) if receiver_name in scope),
                None,
            )
            if receiver_binding is not None:
                receiver_type = self._type_label(receiver_binding.type)
                # Source-level Object[T] method calls against interop manifests.
                # Returns (True, type_or_None) when the receiver is Object[...],
                # (False, None) when the receiver is not an Object type.
                is_object, object_result = self._object_method_call(
                    expression, receiver_name, member_name, receiver_type
                )
                if is_object:
                    return object_result
                candidates = [
                    item for item in self.functions.values()
                    if item.name == member_name and item.parameters
                    and item.parameters[0].type_reference is not None
                    and self._reference_label(item.parameters[0].type_reference) == receiver_type
                ]
                if len(candidates) != 1:
                    self.diagnostics.append(SemanticDiagnostic(
                        "V1079",
                        f"method '{member_name}' is {'ambiguous' if candidates else 'not declared'} for receiver type '{receiver_type}'",
                        expression.span,
                    ))
                    for argument in expression.arguments:
                        self._typed_expression(argument)
                    return None
                method = candidates[0]
                rewritten = CallExpression(
                    method.name,
                    (NameExpression(receiver_name, expression.span), *expression.arguments),
                    expression.span,
                )
                return self._call_expression(rewritten, expected_type)
            return self._external_call_expression(expression)
        handled, result = self._security_intrinsic(expression)
        if handled:
            return result
        if expression.name in {"move", "borrow", "borrow_mut", "release"}:
            return self._ownership_intrinsic(expression)
        function = self.functions.get(expression.name)
        if function is None:
            constructor_type = self._constructor_call(expression, expected_type)
            if constructor_type is not None:
                return constructor_type
            self.diagnostics.append(
                SemanticDiagnostic(
                    "V1024",
                    f"unknown function '{expression.name}'",
                    expression.span,
                )
            )
            for argument in expression.arguments:
                self._typed_expression(argument)
            return None
        if len(expression.arguments) != len(function.parameters):
            self.diagnostics.append(
                SemanticDiagnostic(
                    "V1025",
                    f"function '{expression.name}' expects {len(function.parameters)} arguments, "
                    f"got {len(expression.arguments)}",
                    expression.span,
                )
            )
        substitutions: dict[str, VerityType | str] = {}
        variables = frozenset(function.type_parameters)
        if expected_type is not None and function.return_type_reference is not None:
            self._match_type_reference(
                function.return_type_reference,
                expected_type,
                variables,
                substitutions,
            )
        for index, argument in enumerate(expression.arguments):
            if index >= len(function.parameters):
                self._typed_expression(argument)
                continue
            parameter = function.parameters[index]
            reference = parameter.type_reference
            expected_argument: VerityType | str | None = None
            if reference is not None:
                expected_argument = self._instantiate_type_reference(
                    reference, substitutions
                )
            actual = self._typed_expression(argument, expected_argument)
            if actual is None:
                continue
            if reference is None:
                expected = _VALUE_TYPES.get(parameter.type_name, parameter.type_name)
                compatible = actual == expected
            else:
                compatible = self._match_type_reference(
                    reference, actual, variables, substitutions
                )
            if reference is not None and reference.predicate is not None:
                self.obligations.append(
                    RefinementObligation(
                        "argument", reference.predicate, argument, argument.span
                    )
                )
            if not compatible:
                expected_label = (
                    self._reference_label(reference)
                    if reference is not None
                    else parameter.type_name
                )
                self.diagnostics.append(
                    SemanticDiagnostic(
                        "V1026",
                        f"argument {index + 1} to '{expression.name}' expects "
                        f"{expected_label}, got {self._type_label(actual)}",
                        argument.span,
                    )
                )
        unresolved = sorted(variables - substitutions.keys())
        if unresolved:
            self.diagnostics.append(
                SemanticDiagnostic(
                    "V1034",
                    f"cannot infer type parameter(s) {', '.join(unresolved)} "
                    f"for function '{expression.name}'",
                    expression.span,
                )
            )
        if function.effects and self.pure_context:
            self.diagnostics.append(
                SemanticDiagnostic(
                    "V1040",
                    f"effectful function '{function.name}' is not allowed in a pure expression",
                    expression.span,
                )
            )
        elif function.effects:
            self.observed_effects.update(function.effects)
        if function.return_type_reference is not None:
            return self._instantiate_type_reference(
                function.return_type_reference, substitutions
            )
        return _VALUE_TYPES.get(function.return_type, function.return_type)

    def _object_method_call(
        self,
        expression: CallExpression,
        receiver_name: str,
        member_name: str,
        receiver_type: str,
    ) -> tuple[bool, VerityType | str | None]:
        """Resolve source-level method calls on interop Object[T] handles.

        Returns (True, return_type) when the receiver is a declared Object type
        (return_type may be None when the method is missing or ill-typed).
        Returns (False, None) when the receiver is not an Object type so the
        caller can try other resolutions (Verity methods / external functions).
        """
        if not receiver_type.startswith("Object[") or not receiver_type.endswith("]"):
            return False, None
        object_type_name = receiver_type[len("Object[") : -1].strip()
        if not object_type_name or "[" in object_type_name:
            return False, None

        # Search all imported manifests for a matching Object type + method.
        contract = None
        for manifest in self.external_modules.values():
            objects = getattr(manifest, "objects", {}) or {}
            methods = objects.get(object_type_name)
            if methods is None:
                continue
            for method in methods:
                if method.name == member_name:
                    contract = method
                    break
            if contract is not None:
                break

        if contract is None:
            # Receiver is Object[T] but method is not declared → hard error.
            self.diagnostics.append(SemanticDiagnostic(
                "V1081",
                f"method '{member_name}' is not declared for Object[{object_type_name}]",
                expression.span,
            ))
            for argument in expression.arguments:
                self._typed_expression(argument)
            return True, None

        def boundary_type_name(spec: object) -> str:
            name = getattr(spec, "name", str(spec))
            arguments = getattr(spec, "arguments", ()) or ()
            if not arguments:
                return name
            return name + "[" + ", ".join(
                boundary_type_name(item) for item in arguments
            ) + "]"

        # Method contracts do not include the implicit self/handle parameter.
        if len(expression.arguments) != len(contract.parameters):
            self.diagnostics.append(SemanticDiagnostic(
                "V1082",
                f"Object[{object_type_name}].{member_name} expects "
                f"{len(contract.parameters)} arguments, got {len(expression.arguments)}",
                expression.span,
            ))
        for index, argument in enumerate(expression.arguments):
            actual = self._typed_expression(argument)
            if index >= len(contract.parameters) or actual is None:
                continue
            expected = contract.parameters[index].type
            expected_type: VerityType | str = _VALUE_TYPES.get(
                expected.name, boundary_type_name(expected)
            )
            if actual != expected_type:
                self.diagnostics.append(SemanticDiagnostic(
                    "V1083",
                    f"argument {index + 1} to Object[{object_type_name}].{member_name} "
                    f"expects {expected}, got {self._type_label(actual)}",
                    argument.span,
                ))
        if getattr(contract, "async_call", False):
            self.diagnostics.append(SemanticDiagnostic(
                "V1075",
                f"Object[{object_type_name}].{member_name} is asynchronous; "
                "source-level async/await is not supported yet",
                expression.span,
            ))
        effect = getattr(contract, "effect", "unknown")
        if effect != "pure":
            if self.pure_context:
                self.diagnostics.append(SemanticDiagnostic(
                    "V1074",
                    f"Object[{object_type_name}].{member_name} has {effect!r} effect "
                    "and is not allowed in a pure expression",
                    expression.span,
                ))
            else:
                self.observed_effects.update({
                    "io": {"IO"},
                    "state": {"State"},
                    "unknown": {"IO", "State", "Unsafe"},
                }.get(effect, {"IO", "State", "Unsafe"}))
        returns = contract.returns
        return True, _VALUE_TYPES.get(returns.name, boundary_type_name(returns))

    def _external_call_expression(
        self, expression: CallExpression
    ) -> VerityType | str | None:
        alias, function_name = expression.name.split(".", 1)
        manifest = self.external_modules.get(alias)
        if manifest is None:
            self.diagnostics.append(SemanticDiagnostic(
                "V1070",
                f"unresolved Python import alias '{alias}' in foreign call",
                expression.span,
            ))
            for argument in expression.arguments:
                self._typed_expression(argument)
            return None
        contracts = {
            contract.name: contract for contract in getattr(manifest, "functions", ())
        }
        contract = contracts.get(function_name)
        if contract is None:
            self.diagnostics.append(SemanticDiagnostic(
                "V1071",
                f"Python function '{function_name}' is not declared by import '{alias}'",
                expression.span,
            ))
            for argument in expression.arguments:
                self._typed_expression(argument)
            return None
        if contract.async_call:
            self.diagnostics.append(SemanticDiagnostic(
                "V1075",
                f"external function '{expression.name}' is asynchronous; "
                "source-level async/await is not supported yet",
                expression.span,
            ))
        def boundary_type_name(spec: object) -> str:
            name = spec.name
            arguments = spec.arguments
            if not arguments:
                return name
            return name + "[" + ", ".join(
                boundary_type_name(item) for item in arguments
            ) + "]"

        if len(expression.arguments) != len(contract.parameters):
            self.diagnostics.append(SemanticDiagnostic(
                "V1072",
                f"external function '{expression.name}' expects "
                f"{len(contract.parameters)} arguments, got {len(expression.arguments)}",
                expression.span,
            ))
        for index, argument in enumerate(expression.arguments):
            actual = self._typed_expression(argument)
            if index >= len(contract.parameters) or actual is None:
                continue
            expected = contract.parameters[index].type
            expected_type: VerityType | str = _VALUE_TYPES.get(
                expected.name, boundary_type_name(expected)
            )
            if actual != expected_type:
                self.diagnostics.append(SemanticDiagnostic(
                    "V1073",
                    f"argument {index + 1} to external function '{expression.name}' "
                    f"expects {expected}, got {self._type_label(actual)}",
                    argument.span,
                ))
        effect = contract.effect
        if effect != "pure":
            if self.pure_context:
                self.diagnostics.append(SemanticDiagnostic(
                    "V1074",
                    f"external function '{expression.name}' has {effect!r} effect "
                    "and is not allowed in a pure expression",
                    expression.span,
                ))
            else:
                self.observed_effects.update({
                    "io": {"IO"},
                    "state": {"State"},
                    "unknown": {"IO", "State", "Unsafe"},
                }[effect])
        return _VALUE_TYPES.get(
            contract.returns.name, boundary_type_name(contract.returns)
        )

    def _ownership_intrinsic(
        self, expression: CallExpression
    ) -> VerityType | str | None:
        """Type and track source-level ownership operations."""
        if self.pure_context:
            self.diagnostics.append(SemanticDiagnostic(
                "V1067", "ownership operations are forbidden in pure expressions",
                expression.span,
            ))
            return None
        if len(expression.arguments) != 1 or not isinstance(expression.arguments[0], NameExpression):
            self.diagnostics.append(SemanticDiagnostic(
                "V1053", f"'{expression.name}' requires exactly one binding name", expression.span
            ))
            return None
        name = expression.arguments[0].name
        if expression.name == "release":
            record = self.borrow_bindings.pop(name, None)
            if record is None:
                self.diagnostics.append(SemanticDiagnostic(
                    "V1054", f"'{name}' is not a live borrow", expression.span
                ))
                return None
            owner, _kind = record
            active = self.owner_borrows.get(owner, {})
            active.pop(name, None)
            if not active:
                self.owner_borrows.pop(owner, None)
            self.released_borrows.add(name)
            return "Unit"
        binding = self._lookup_typed(name, expression.span)
        if binding is None:
            return None
        if name in self.borrow_bindings:
            self.diagnostics.append(SemanticDiagnostic(
                "V1065", "borrow handles cannot be moved or reborrowed implicitly",
                expression.span,
            ))
            return None
        if name in self.moved_bindings:
            self.diagnostics.append(SemanticDiagnostic(
                "V1050", f"use of moved binding '{name}'", expression.span
            ))
            return None
        active = self.owner_borrows.get(name, {})
        if expression.name == "move":
            if active:
                self.diagnostics.append(SemanticDiagnostic(
                    "V1055", f"cannot move '{name}' while it is borrowed", expression.span
                ))
                return None
            self.moved_bindings.add(name)
            return binding.type
        active = self.owner_borrows.setdefault(name, {})
        kind = "mutable" if expression.name == "borrow_mut" else "shared"
        if kind == "mutable" and active:
            self.diagnostics.append(SemanticDiagnostic(
                "V1056", f"mutable borrow of '{name}' requires exclusive access", expression.span
            ))
            return None
        if kind == "shared" and "mutable" in active.values():
            self.diagnostics.append(SemanticDiagnostic(
                "V1057", f"shared borrow of '{name}' conflicts with mutable borrow", expression.span
            ))
            return None
        self.pending_borrow = (name, kind)
        return f"Borrow[{self._type_label(binding.type)}]"

    def _constructor_call(
        self,
        expression: CallExpression,
        expected_type: VerityType | str | None = None,
    ) -> VerityType | str | None:
        builtin_specs = {
            "None": ("Option", ("T",), ()),
            "Some": ("Option", ("T",), ("T",)),
            "Ok": ("Result", ("T", "E"), ("T",)),
            "Err": ("Result", ("T", "E"), ("E",)),
        }
        declaration_variant = self.constructors.get(expression.name)
        if declaration_variant is not None:
            declaration, variant = declaration_variant
            parent_name = declaration.name
            type_parameters = declaration.type_parameters
            fields = variant.fields
            field_types = tuple(field.type for field in fields)
        elif expression.name in builtin_specs:
            parent_name, type_parameters, builtin_fields = builtin_specs[expression.name]
            field_types = tuple(
                TypeReference(name, (), expression.span) for name in builtin_fields
            )
        else:
            return None

        if len(expression.arguments) != len(field_types):
            self.diagnostics.append(
                SemanticDiagnostic(
                    "V1028",
                    f"constructor '{expression.name}' expects {len(field_types)} arguments, "
                    f"got {len(expression.arguments)}",
                    expression.span,
                )
            )

        substitutions: dict[str, VerityType | str] = {}
        if expected_type is not None:
            expected_name, expected_arguments = self._split_type_label(
                self._type_label(expected_type)
            )
            if expected_name == parent_name and len(expected_arguments) == len(type_parameters):
                for parameter, argument_label in zip(type_parameters, expected_arguments):
                    substitutions[parameter] = _VALUE_TYPES.get(
                        argument_label, argument_label
                    )
        variables = frozenset(type_parameters)
        for index, argument in enumerate(expression.arguments):
            actual = self._typed_expression(argument)
            if index >= len(field_types) or actual is None:
                continue
            expected_reference = field_types[index]
            if expected_reference.predicate is not None:
                self.obligations.append(
                    RefinementObligation(
                        "constructor_argument",
                        expected_reference.predicate,
                        argument,
                        argument.span,
                    )
                )
            if not self._match_type_reference(
                expected_reference, actual, variables, substitutions
            ):
                self.diagnostics.append(
                    SemanticDiagnostic(
                        "V1027",
                        f"argument {index + 1} to constructor '{expression.name}' "
                        f"expects {self._reference_label(expected_reference)}, "
                        f"got {self._type_label(actual)}",
                        argument.span,
                    )
                )

        missing = sorted(set(type_parameters) - set(substitutions))
        if missing:
            self.diagnostics.append(
                SemanticDiagnostic(
                    "V1029",
                    f"cannot infer type parameter(s) {', '.join(missing)} "
                    f"for constructor '{expression.name}'",
                    expression.span,
                )
            )
        result_reference = TypeReference(
            parent_name,
            tuple(
                TypeReference(parameter, (), expression.span)
                for parameter in type_parameters
            ),
            expression.span,
        )
        return self._instantiate_type_reference(result_reference, substitutions)

    def _typed_expression(
        self,
        expression: Expression,
        expected_type: VerityType | str | None = None,
    ) -> VerityType | str | None:
        if isinstance(expression, IntegerLiteral):
            return VerityType.INT
        if isinstance(expression, StringLiteral):
            return VerityType.STRING
        if isinstance(expression, BooleanLiteral):
            return VerityType.BOOL
        if isinstance(expression, AttributeExpression):
            receiver_type = self._typed_expression(expression.receiver)
            if receiver_type is None:
                return None
            type_name, type_arguments = self._split_type_label(self._type_label(receiver_type))
            declaration = self.type_declarations.get(type_name)
            if declaration is None or len(declaration.variants) != 1:
                self.diagnostics.append(SemanticDiagnostic(
                    "V1078",
                    f"attribute '{expression.attribute}' is not a field of nominal record type '{type_name}'",
                    expression.span,
                ))
                return None
            if declaration.type_parameters:
                substitutions = dict(zip(declaration.type_parameters, type_arguments))
            else:
                substitutions = {}
            fields = declaration.variants[0].fields
            field = next((item for item in fields if item.name == expression.attribute), None)
            if field is None:
                self.diagnostics.append(SemanticDiagnostic(
                    "V1080",
                    f"nominal type '{type_name}' has no field '{expression.attribute}'",
                    expression.span,
                ))
                return None
            return self._instantiate_type_reference(field.type, substitutions)
        if isinstance(expression, CallExpression):
            return self._call_expression(expression, expected_type)
        if isinstance(expression, NameExpression):
            if expression.name in self.moved_bindings:
                self.diagnostics.append(SemanticDiagnostic(
                    "V1050", f"use of moved binding '{expression.name}'", expression.span
                ))
                return None
            if expression.name in self.released_borrows:
                self.diagnostics.append(SemanticDiagnostic(
                    "V1051", f"use of released borrow '{expression.name}'", expression.span
                ))
                return None
            for scope in reversed(self.scopes):
                binding = scope.get(expression.name)
                if binding is not None:
                    active = self.owner_borrows.get(expression.name, {})
                    if "mutable" in active.values():
                        self.diagnostics.append(SemanticDiagnostic(
                            "V1052",
                            f"cannot access '{expression.name}' while it has an active mutable borrow",
                            expression.span,
                        ))
                    if self.refinement_context and binding.mutable:
                        self.diagnostics.append(
                            SemanticDiagnostic(
                                "V1043",
                                f"refinement predicate cannot read mutable binding '{expression.name}'",
                                expression.span,
                            )
                        )
                    return binding.type
            self.diagnostics.append(
                SemanticDiagnostic(
                    "V1001",
                    f"undefined name '{expression.name}'",
                    expression.span,
                )
            )
            return None
        if isinstance(expression, UnaryExpression):
            operand_type = self._typed_expression(expression.operand)
            expected = VerityType.BOOL if expression.operator == "not" else VerityType.INT
            context = "'not'" if expression.operator == "not" else "unary '-'"
            self.expect_at(operand_type, expected, expression.operand.span, context)
            return expected
        if isinstance(expression, BinaryExpression):
            expected = (
                VerityType.BOOL
                if expression.operator in {"and", "or"}
                else VerityType.INT
            )
            context = "boolean operator" if expected == VerityType.BOOL else "arithmetic"
            self.expect_at(
                self._typed_expression(expression.left),
                expected,
                expression.left.span,
                context,
            )
            self.expect_at(
                self._typed_expression(expression.right),
                expected,
                expression.right.span,
                context,
            )
            return expected
        if isinstance(expression, ComparisonExpression):
            left_type = self._typed_expression(expression.left)
            right_type = self._typed_expression(expression.right)
            if left_type is not None and right_type is not None and left_type != right_type:
                self.diagnostics.append(
                    SemanticDiagnostic(
                        "V1004",
                        "comparison operands must have the same type",
                        expression.span,
                    )
                )
            elif (
                expression.operator in {"<", "<=", ">", ">="}
                and left_type not in {None, VerityType.INT, VerityType.STRING}
            ):
                self.diagnostics.append(
                    SemanticDiagnostic(
                        "V1005",
                        "ordered comparisons require Int or String operands",
                        expression.span,
                    )
                )
            return VerityType.BOOL
        return None

    def _lookup_typed(self, name: str, span: SourceSpan) -> _Binding | None:
        for scope in reversed(self.scopes):
            if name in scope:
                return scope[name]
        self.diagnostics.append(
            SemanticDiagnostic("V1001", f"undefined name '{name}'", span)
        )
        return None

    def _declare_typed(
        self,
        name: str,
        value_type: VerityType | str,
        mutable: bool,
        span: SourceSpan,
    ) -> None:
        scope = self.scopes[-1]
        if name in scope:
            self.diagnostics.append(
                SemanticDiagnostic(
                    "V1002",
                    f"name '{name}' is already declared in this scope",
                    span,
                )
            )
            return
        scope[name] = _Binding(value_type, mutable)

    def suite(self, statements: tuple[Statement, ...]) -> bool:
        returns = False
        for statement in statements:
            if returns:
                self.diagnostics.append(
                    SemanticDiagnostic(
                        "V1011",
                        "unreachable statement after unconditional return",
                        statement.span,
                    )
                )
                continue
            returns = self.statement(statement)
            if self.pending_borrow is not None:
                self.diagnostics.append(SemanticDiagnostic(
                    "V1066",
                    "borrow expressions must directly initialize an immutable let binding",
                    statement.span,
                ))
                self.pending_borrow = None
        return returns

    def _match_statement(self, statement: MatchStatement) -> bool:
        subject_type = self._typed_expression(statement.subject)
        if subject_type is None:
            return False
        parent_name, subject_arguments = self._split_type_label(
            self._type_label(subject_type)
        )
        builtin_parameters: tuple[str, ...] = ()
        builtin_variants: dict[str, tuple[TypeReference, ...]] = {}
        if parent_name == "Option":
            builtin_parameters = ("T",)
            builtin_variants = {
                "None": (),
                "Some": (TypeReference("T", (), statement.span),),
            }
        elif parent_name == "Result":
            builtin_parameters = ("T", "E")
            builtin_variants = {
                "Ok": (TypeReference("T", (), statement.span),),
                "Err": (TypeReference("E", (), statement.span),),
            }

        declaration = self.type_declarations.get(parent_name)
        if declaration is None and not builtin_variants:
            self.diagnostics.append(
                SemanticDiagnostic(
                    "V1035",
                    f"match subject type '{self._type_label(subject_type)}' is not a closed sum type",
                    statement.subject.span,
                )
            )
            for case in statement.cases:
                self.scopes.append({})
                self.suite(case.body)
                self.scopes.pop()
            return False

        if declaration is not None:
            parameters = declaration.type_parameters
            variants = {
                variant.name: tuple(field.type for field in variant.fields)
                for variant in declaration.variants
            }
        else:
            parameters = builtin_parameters
            variants = builtin_variants

        if len(subject_arguments) != len(parameters):
            self.diagnostics.append(
                SemanticDiagnostic(
                    "V1035",
                    f"match subject has malformed type arguments for '{parent_name}'",
                    statement.subject.span,
                )
            )
            return False
        substitutions: dict[str, VerityType | str] = {
            parameter: _VALUE_TYPES.get(argument, argument)
            for parameter, argument in zip(parameters, subject_arguments)
        }

        covered: set[str] = set()
        wildcard_seen = False
        all_cases_return = True
        # Match arms are mutually exclusive control-flow successors. Analyze
        # every arm from the same incoming ownership state, then conservatively
        # join moves and require borrow lifetimes to agree across all arms.
        moved_before = set(self.moved_bindings)
        borrows_before = {owner: dict(items) for owner, items in self.owner_borrows.items()}
        borrow_names_before = dict(self.borrow_bindings)
        released_before = set(self.released_borrows)
        case_states = []
        for case in statement.cases:
            self.moved_bindings = set(moved_before)
            self.owner_borrows = {owner: dict(items) for owner, items in borrows_before.items()}
            self.borrow_bindings = dict(borrow_names_before)
            self.released_borrows = set(released_before)
            self.scopes.append({})
            if isinstance(case.pattern, WildcardPattern):
                if wildcard_seen:
                    self.diagnostics.append(
                        SemanticDiagnostic(
                            "V1036", "duplicate wildcard match case", case.pattern.span
                        )
                    )
                wildcard_seen = True
            elif isinstance(case.pattern, ConstructorPattern):
                pattern = case.pattern
                if wildcard_seen:
                    self.diagnostics.append(
                        SemanticDiagnostic(
                            "V1036",
                            "match case is unreachable after a wildcard case",
                            pattern.span,
                        )
                    )
                field_types = variants.get(pattern.name)
                if field_types is None:
                    self.diagnostics.append(
                        SemanticDiagnostic(
                            "V1036",
                            f"constructor '{pattern.name}' is not a variant of '{parent_name}'",
                            pattern.span,
                        )
                    )
                else:
                    if pattern.name in covered:
                        self.diagnostics.append(
                            SemanticDiagnostic(
                                "V1036",
                                f"duplicate match case for constructor '{pattern.name}'",
                                pattern.span,
                            )
                        )
                    covered.add(pattern.name)
                    if len(pattern.bindings) != len(field_types):
                        self.diagnostics.append(
                            SemanticDiagnostic(
                                "V1037",
                                f"pattern '{pattern.name}' expects {len(field_types)} "
                                f"binding(s), got {len(pattern.bindings)}",
                                pattern.span,
                            )
                        )
                    for binding_name, field_type in zip(pattern.bindings, field_types):
                        if binding_name == "_":
                            continue
                        value_type = self._instantiate_type_reference(
                            field_type, substitutions
                        )
                        self._declare_typed(
                            binding_name, value_type, False, pattern.span
                        )
            case_returns = self.suite(case.body)
            all_cases_return = case_returns and all_cases_return
            case_states.append((
                set(self.moved_bindings),
                {owner: dict(items) for owner, items in self.owner_borrows.items()},
                dict(self.borrow_bindings),
                set(self.released_borrows),
            ))
            self.scopes.pop()

        if case_states:
            self.moved_bindings = set().union(*(state[0] for state in case_states))
            borrow_states_match = all(
                state[1] == case_states[0][1]
                and state[2] == case_states[0][2]
                and (state[3] & set(borrow_names_before))
                == (case_states[0][3] & set(borrow_names_before))
                for state in case_states[1:]
            )
            if not borrow_states_match:
                self.diagnostics.append(SemanticDiagnostic(
                    "V1061",
                    "ownership borrow state differs across match cases; branch-dependent borrows/releases are unsupported",
                    statement.span,
                ))
                self.owner_borrows = {owner: dict(items) for owner, items in borrows_before.items()}
                self.borrow_bindings = dict(borrow_names_before)
            else:
                self.owner_borrows = {owner: dict(items) for owner, items in case_states[0][1].items()}
                self.borrow_bindings = dict(case_states[0][2])
            released_join = set.intersection(*(state[3] for state in case_states))
            self.released_borrows = released_before | (released_join & set(borrow_names_before))

        exhaustive = wildcard_seen or covered == set(variants)
        if not exhaustive:
            missing = sorted(set(variants) - covered)
            self.diagnostics.append(
                SemanticDiagnostic(
                    "V1038",
                    "non-exhaustive match; missing case(s): " + ", ".join(missing),
                    statement.span,
                )
            )
        return exhaustive and all_cases_return

    def statement(self, statement: Statement) -> bool:
        if isinstance(statement, ExpressionStatement):
            allowed_calls = {
                "release", "html_sink", "sink_html", "url_sink", "sink_url",
                "shell_sink", "sink_shell", "exec_sink", "sink_exec",
                "sql_sink", "sink_sql", "path_sink", "sink_path",
                "public_sink", "sink_public", "network_sink", "sink_network",
                "close_resource", "use_resource", "grant_capability",
                "authorize_capability",
            }
            if not (
                isinstance(statement.expression, CallExpression)
                and statement.expression.name in allowed_calls
            ):
                self.diagnostics.append(SemanticDiagnostic(
                    "V1068",
                    "only release or a recognized security intrinsic may be used as an expression statement",
                    statement.span,
                ))
            else:
                self._typed_expression(statement.expression)
            return False
        if isinstance(statement, MatchStatement):
            return self._match_statement(statement)
        if isinstance(statement, LetStatement):
            reference = statement.type_reference
            if reference is not None:
                self._validate_type_reference(
                    reference, self.function_type_parameters, self.type_arities
                )
                self._validate_refinement_tree(reference, context="local binding")
                declared: VerityType | str = self._reference_label(reference)
                declared = _VALUE_TYPES.get(declared, declared)
            elif statement.type_name is not None:
                declared = _VALUE_TYPES[statement.type_name]
            else:
                diagnostics_before = len(self.diagnostics)
                actual = self._typed_expression(statement.value)
                if actual is None:
                    if len(self.diagnostics) == diagnostics_before:
                        self.diagnostics.append(
                            SemanticDiagnostic(
                                "V1030",
                                f"cannot infer the type of binding '{statement.name}'",
                                statement.span,
                            )
                        )
                    return False
                declared = actual
            actual = (
                self._typed_expression(statement.value, declared)
                if reference is not None or statement.type_name is not None
                else declared
            )
            if (
                reference is not None
                and reference.predicate is not None
                and actual is not None
            ):
                self.obligations.append(
                    RefinementObligation(
                        "binding", reference.predicate, statement.value, statement.value.span
                    )
                )
            if actual is not None and declared != actual:
                self.diagnostics.append(
                    SemanticDiagnostic(
                        "V1006",
                        f"cannot bind {self._type_label(actual)} expression to "
                        f"{self._type_label(declared)} variable",
                        statement.value.span,
                    )
                )
            self._declare_typed(
                statement.name, declared, statement.mutable, statement.span
            )
            if isinstance(statement.value, NameExpression) and statement.value.name in self.borrow_bindings:
                self.diagnostics.append(SemanticDiagnostic(
                    "V1065", "borrow handles cannot be copied into another binding",
                    statement.value.span,
                ))
            if self.pending_borrow is not None:
                if (
                    not statement.mutable
                    and isinstance(statement.value, CallExpression)
                    and statement.value.name in {"borrow", "borrow_mut"}
                ):
                    owner, kind = self.pending_borrow
                    self.pending_borrow = None
                    self.borrow_bindings[statement.name] = (owner, kind)
                    self.owner_borrows.setdefault(owner, {})[statement.name] = kind
                else:
                    self.diagnostics.append(SemanticDiagnostic(
                        "V1066",
                        "borrow expressions must directly initialize an immutable let binding",
                        statement.value.span,
                    ))
                    self.pending_borrow = None
            return False
        if isinstance(statement, AssignmentStatement):
            binding = self._lookup_typed(statement.name, statement.span)
            actual = self._typed_expression(
                statement.value, binding.type if binding is not None else None
            )
            if binding is not None:
                if self.owner_borrows.get(statement.name):
                    self.diagnostics.append(SemanticDiagnostic(
                        "V1058",
                        f"cannot assign to '{statement.name}' while it is borrowed",
                        statement.span,
                    ))
                if not binding.mutable:
                    self.diagnostics.append(
                        SemanticDiagnostic(
                            "V1007",
                            f"cannot assign to immutable binding '{statement.name}'",
                            statement.span,
                        )
                    )
                if actual is not None and actual != binding.type:
                    self.diagnostics.append(
                        SemanticDiagnostic(
                            "V1008",
                            f"assignment has type {self._type_label(actual)}; '{statement.name}' has type {self._type_label(binding.type)}",
                            statement.value.span,
                        )
                    )
            if (
                binding is not None
                and statement.name in self.moved_bindings
                and binding.mutable
                and actual == binding.type
                and not self.owner_borrows.get(statement.name)
            ):
                self.moved_bindings.discard(statement.name)
            return False
        if isinstance(statement, ReturnStatement):
            if isinstance(statement.value, NameExpression) and statement.value.name in self.borrow_bindings:
                self.diagnostics.append(SemanticDiagnostic(
                    "V1064", "borrowed references cannot escape their owning function",
                    statement.value.span,
                ))
            if statement.value is None:
                self.diagnostics.append(
                    SemanticDiagnostic(
                        "V1009",
                        "return requires a value in the current language version",
                        statement.span,
                    )
                )
                return True
            actual = self._typed_expression(statement.value, self.return_type)
            if (
                self.return_type_reference is not None
                and self.return_type_reference.predicate is not None
                and actual is not None
            ):
                self.obligations.append(
                    RefinementObligation(
                        "return",
                        self.return_type_reference.predicate,
                        statement.value,
                        statement.value.span,
                    )
                )
            if actual is not None and self.return_type is not None and actual != self.return_type:
                self.diagnostics.append(
                    SemanticDiagnostic(
                        "V1010",
                        f"return type is {self._type_label(actual)}; "
                        f"function declares {self._type_label(self.return_type)}",
                        statement.span,
                    )
                )
            return True
        if isinstance(statement, AssertStatement):
            self.expect_at(
                self._typed_expression(statement.condition),
                VerityType.BOOL,
                statement.condition.span,
                "assert",
            )
            return False
        if isinstance(statement, IfStatement):
            self.expect_at(
                self._typed_expression(statement.condition),
                VerityType.BOOL,
                statement.condition.span,
                "if condition",
            )
            moved_before = set(self.moved_bindings)
            borrows_before = {owner: dict(items) for owner, items in self.owner_borrows.items()}
            borrow_names_before = dict(self.borrow_bindings)
            released_before = set(self.released_borrows)
            self.scopes.append({})
            then_returns = self.suite(statement.then_body)
            then_moved = set(self.moved_bindings)
            then_borrows = {owner: dict(items) for owner, items in self.owner_borrows.items()}
            then_borrow_names = dict(self.borrow_bindings)
            then_released = set(self.released_borrows)
            self.scopes.pop()
            self.moved_bindings = set(moved_before)
            self.owner_borrows = {owner: dict(items) for owner, items in borrows_before.items()}
            self.borrow_bindings = dict(borrow_names_before)
            self.released_borrows = set(released_before)
            if statement.else_body:
                self.scopes.append({})
                else_returns = self.suite(statement.else_body)
                else_moved = set(self.moved_bindings)
                else_borrows = {owner: dict(items) for owner, items in self.owner_borrows.items()}
                else_borrow_names = dict(self.borrow_bindings)
                else_released = set(self.released_borrows)
                self.scopes.pop()
            else:
                else_returns = False
                else_moved = set(moved_before)
                else_borrows = {owner: dict(items) for owner, items in borrows_before.items()}
                else_borrow_names = dict(borrow_names_before)
                else_released = set(released_before)
            branch_states_match = (
                then_borrows == else_borrows
                and then_borrow_names == else_borrow_names
                and (then_released & set(borrow_names_before))
                == (else_released & set(borrow_names_before))
            )
            if not branch_states_match:
                self.diagnostics.append(SemanticDiagnostic(
                    "V1061",
                    "ownership state differs across conditional branches; branch-dependent borrows/releases are unsupported",
                    statement.span,
                ))
            self.moved_bindings = then_moved | else_moved
            if branch_states_match:
                self.owner_borrows = {owner: dict(items) for owner, items in then_borrows.items()}
                self.borrow_bindings = dict(then_borrow_names)
                self.released_borrows = released_before | (
                    then_released & set(borrow_names_before)
                )
            else:
                self.owner_borrows = {owner: dict(items) for owner, items in borrows_before.items()}
                self.borrow_bindings = dict(borrow_names_before)
                self.released_borrows = released_before | (
                    then_released & set(borrow_names_before)
                ) | (else_released & set(borrow_names_before))
            return then_returns and else_returns
        if isinstance(statement, WhileStatement):
            self.expect_at(
                self._typed_expression(statement.condition),
                VerityType.BOOL,
                statement.condition.span,
                "while condition",
            )
            moved_before = set(self.moved_bindings)
            borrows_before = {owner: dict(items) for owner, items in self.owner_borrows.items()}
            borrow_names_before = dict(self.borrow_bindings)
            released_before = set(self.released_borrows)
            self.scopes.append({})
            previous_pure = self.pure_context
            self.pure_context = True
            try:
                for invariant in statement.invariants:
                    self.expect_at(
                        self._typed_expression(invariant),
                        VerityType.BOOL,
                        invariant.span,
                        "loop invariant",
                    )
            finally:
                self.pure_context = previous_pure
            self.suite(statement.body)
            loop_moved = set(self.moved_bindings)
            loop_borrows = {owner: dict(items) for owner, items in self.owner_borrows.items()}
            loop_borrow_names = dict(self.borrow_bindings)
            loop_released = set(self.released_borrows)
            self.scopes.pop()
            if loop_borrows != borrows_before or loop_borrow_names != borrow_names_before or (loop_released & set(borrow_names_before)) != released_before:
                self.diagnostics.append(SemanticDiagnostic(
                    "V1062",
                    "ownership state changes across loop iterations; borrow/release flow is unsupported",
                    statement.span,
                ))
            self.moved_bindings = moved_before | loop_moved
            self.owner_borrows = {owner: dict(items) for owner, items in borrows_before.items()}
            self.borrow_bindings = dict(borrow_names_before)
            self.released_borrows = released_before | (loop_released & set(borrow_names_before))
            return False
        return False

    def function(self, function: FunctionDeclaration) -> None:
        self.scopes = [{}]
        self.moved_bindings = set()
        self.owner_borrows = {}
        self.borrow_bindings = {}
        self.released_borrows = set()
        self.pending_borrow = None
        self.function_type_parameters = frozenset(function.type_parameters)
        self.observed_effects = set()
        self.return_type_reference = function.return_type_reference
        self.return_type = (
            _VALUE_TYPES[function.return_type]
            if function.return_type in _VALUE_TYPES
            else self._reference_label(function.return_type_reference)
            if function.return_type_reference is not None
            else function.return_type
        )
        for parameter in function.parameters:
            parameter_type = (
                _VALUE_TYPES[parameter.type_name]
                if parameter.type_name in _VALUE_TYPES
                else self._reference_label(parameter.type_reference)
                if parameter.type_reference is not None
                else parameter.type_name
            )
            self._declare_typed(
                parameter.name,
                parameter_type,
                False,
                parameter.span,
            )
        for parameter in function.parameters:
            if parameter.type_reference is not None:
                self._validate_refinement_tree(
                    parameter.type_reference,
                    context=f"parameter '{parameter.name}'",
                )
        if function.return_type_reference is not None:
            self._validate_refinement_tree(
                function.return_type_reference, context="function result"
            )
        # Contracts are part of the function's logical interface.  Type them
        # in a pure context so an effectful call or ownership operation cannot
        # become an assumption/guarantee in the verification engine.
        previous_pure = self.pure_context
        self.pure_context = True
        try:
            for clause in function.requires:
                self.expect_at(
                    self._typed_expression(clause),
                    VerityType.BOOL,
                    clause.span,
                    "requires clause",
                )
            for clause in function.ensures:
                self.scopes.append({"result": _Binding(self.return_type, False)})
                try:
                    self.expect_at(
                        self._typed_expression(clause),
                        VerityType.BOOL,
                        clause.span,
                        "ensures clause",
                    )
                finally:
                    self.scopes.pop()
        finally:
            self.pure_context = previous_pure

        if not self.suite(function.body):
            self.diagnostics.append(
                SemanticDiagnostic(
                    "V1012",
                    f"function '{function.name}' may finish without returning a value",
                    function.span,
                )
            )
        if any(self.owner_borrows.values()):
            self.diagnostics.append(SemanticDiagnostic(
                "V1063", "function exits with one or more live borrows", function.span
            ))
        undeclared_effects = self.observed_effects - set(function.effects)
        if undeclared_effects:
            self.diagnostics.append(
                SemanticDiagnostic(
                    "V1031",
                    f"function '{function.name}' uses undeclared effect(s): "
                    + ", ".join(sorted(undeclared_effects)),
                    function.span,
                )
            )
        self.scopes = []
        self.return_type = None
        self.return_type_reference = None
        self.function_type_parameters = frozenset()
        self.observed_effects = set()

    def _validate_module_namespace(self, module: ModuleUnit) -> None:
        value_bindings: dict[str, str] = {
            "None": "built-in constructor",
            "Some": "built-in constructor",
            "Ok": "built-in constructor",
            "Err": "built-in constructor",
        }
        type_bindings: set[str] = {"Int", "Bool", "String", "Option", "Result"}

        def add_value(name: str, member_kind: str, span: SourceSpan) -> None:
            previous = value_bindings.get(name)
            if previous is not None:
                code = (
                    "V1015"
                    if member_kind == "function" and previous == "function"
                    else "V1019"
                    if member_kind == "constructor" or previous == "constructor"
                    else "V1017"
                )
                self.diagnostics.append(
                    SemanticDiagnostic(
                        code,
                        f"module-level value '{name}' conflicts with an existing {previous}",
                        span,
                    )
                )
            else:
                value_bindings[name] = member_kind

        for member in module.members:
            if isinstance(member, FunctionDeclaration):
                add_value(member.name, "function", member.span)
            elif isinstance(member, AlgebraicTypeDeclaration):
                if member.name in type_bindings:
                    self.diagnostics.append(
                        SemanticDiagnostic(
                            "V1018",
                            f"type name '{member.name}' is already reserved or declared",
                            member.span,
                        )
                    )
                else:
                    type_bindings.add(member.name)
                for variant in member.variants:
                    add_value(variant.name, "constructor", variant.span)
            else:
                add_value(member.alias or member.module_path[-1], "import", member.span)

    def _validate_type_reference(
        self,
        reference: TypeReference,
        parameters: frozenset[str],
        type_arities: dict[str, int],
    ) -> None:
        primitive_names = {"Int", "Bool", "String"}
        if reference.name in parameters or reference.name in primitive_names:
            expected = 0
        else:
            expected = type_arities.get(reference.name)
            if expected is None:
                # Nominal Object type arguments (Object[Counter]) are allowed
                # when they are simple identifiers; methods are checked later
                # against interop manifests. Unknown free-standing type names
                # remain errors.
                if reference.arguments:
                    self.diagnostics.append(
                        SemanticDiagnostic(
                            "V1020",
                            f"unknown type name '{reference.name}'",
                            reference.span,
                        )
                    )
                else:
                    # Permit nominal identifiers used only as Object[...] args.
                    # They are not general type constructors.
                    interop_object_names = set()
                    for manifest in self.external_modules.values():
                        interop_object_names.update(getattr(manifest, "objects", {}) or {})
                    if reference.name not in interop_object_names:
                        self.diagnostics.append(
                            SemanticDiagnostic(
                                "V1020",
                                f"unknown type name '{reference.name}'",
                                reference.span,
                            )
                        )
                for argument in reference.arguments:
                    self._validate_type_reference(argument, parameters, type_arities)
                return

        if len(reference.arguments) != expected:
            self.diagnostics.append(
                SemanticDiagnostic(
                    "V1021",
                    f"type '{reference.name}' expects {expected} type arguments, "
                    f"got {len(reference.arguments)}",
                    reference.span,
                )
            )
        for argument in reference.arguments:
            self._validate_type_reference(argument, parameters, type_arities)

    def _validate_type_declarations(self, module: ModuleUnit) -> None:
        type_arities = dict(_BUILTIN_TYPE_ARITIES)
        for declaration in module.type_declarations:
            if declaration.name not in _BUILTIN_TYPE_NAMES:
                type_arities.setdefault(declaration.name, len(declaration.type_parameters))

        for declaration in module.type_declarations:
            if len(set(declaration.type_parameters)) != len(declaration.type_parameters):
                self.diagnostics.append(
                    SemanticDiagnostic(
                        "V1022",
                        f"type '{declaration.name}' declares duplicate type parameters",
                        declaration.span,
                    )
                )
            reserved_parameters = set(declaration.type_parameters) & (
                _BUILTIN_TYPE_NAMES | type_arities.keys()
            )
            if reserved_parameters:
                self.diagnostics.append(
                    SemanticDiagnostic(
                        "V1022",
                        f"type '{declaration.name}' uses reserved type parameter names",
                        declaration.span,
                    )
                )
            parameters = frozenset(declaration.type_parameters)
            for variant in declaration.variants:
                field_names: set[str] = set()
                for field in variant.fields:
                    if field.name in field_names:
                        self.diagnostics.append(
                            SemanticDiagnostic(
                                "V1023",
                                f"constructor '{variant.name}' repeats field '{field.name}'",
                                field.span,
                            )
                        )
                    field_names.add(field.name)
                    self._validate_type_reference(
                        field.type, parameters, type_arities
                    )
                    self._validate_refinement_tree(
                        field.type, context=f"field '{field.name}'"
                    )

    def _validate_function_signatures(self, module: ModuleUnit) -> None:
        type_arities = dict(_BUILTIN_TYPE_ARITIES)
        for declaration in module.type_declarations:
            type_arities.setdefault(declaration.name, len(declaration.type_parameters))

        supported_effects = {"IO", "State", "Network", "Unsafe"}
        for function in module.declarations:
            if len(set(function.effects)) != len(function.effects):
                self.diagnostics.append(
                    SemanticDiagnostic(
                        "V1033",
                        f"function '{function.name}' declares duplicate effects",
                        function.span,
                    )
                )
            unknown_effects = set(function.effects) - supported_effects
            if unknown_effects:
                self.diagnostics.append(
                    SemanticDiagnostic(
                        "V1032",
                        f"function '{function.name}' declares unknown effect(s): "
                        + ", ".join(sorted(unknown_effects)),
                        function.span,
                    )
                )
            if len(set(function.type_parameters)) != len(function.type_parameters):
                self.diagnostics.append(
                    SemanticDiagnostic(
                        "V1022",
                        f"function '{function.name}' declares duplicate type parameters",
                        function.span,
                    )
                )
            reserved = set(function.type_parameters) & (
                _BUILTIN_TYPE_NAMES | type_arities.keys()
            )
            if reserved:
                self.diagnostics.append(
                    SemanticDiagnostic(
                        "V1022",
                        f"function '{function.name}' uses reserved type parameter names",
                        function.span,
                    )
                )
            parameters = frozenset(function.type_parameters)
            for parameter in function.parameters:
                if parameter.type_reference is not None:
                    self._validate_type_reference(
                        parameter.type_reference, parameters, type_arities
                    )
            if function.return_type_reference is not None:
                self._validate_type_reference(
                    function.return_type_reference, parameters, type_arities
                )

    def run(self, root: ASTNode) -> SemanticResult:
        if root.kind != "start":
            self.error("V1013", "expected a module as the compilation unit", root)
            return SemanticResult(tuple(self.diagnostics), tuple(self.obligations))
        module_count = sum(child.kind == "module_decl" for child in root.children)
        if module_count != 1:
            self.error("V1014", "a source file must contain exactly one module declaration", root)
            return SemanticResult(tuple(self.diagnostics), tuple(self.obligations))

        module = module_from_ast(root)
        self._validate_module_namespace(module)
        self.functions = {function.name: function for function in module.declarations}
        self.constructors = {
            variant.name: (declaration, variant)
            for declaration in module.type_declarations
            for variant in declaration.variants
        }
        self.type_declarations = {
            declaration.name: declaration for declaration in module.type_declarations
        }
        self.type_arities = dict(_BUILTIN_TYPE_ARITIES)
        self.type_arities.update(
            (declaration.name, len(declaration.type_parameters))
            for declaration in module.type_declarations
        )
        self._validate_type_declarations(module)
        self._validate_function_signatures(module)
        for imported in module.imports:
            alias = imported.alias or imported.module_path[-1]
            manifest = self.external_modules.get(alias)
            if manifest is None:
                self.diagnostics.append(SemanticDiagnostic(
                    "V1016",
                    f"import '{'.'.join(imported.module_path)}' has no Python interop manifest",
                    imported.span,
                ))
            elif getattr(manifest, "module", None) != ".".join(imported.module_path):
                self.diagnostics.append(SemanticDiagnostic(
                    "V1075",
                    f"Python interop manifest for '{alias}' declares a different module",
                    imported.span,
                ))
        for function in module.declarations:
            self.function(function)
        return SemanticResult(tuple(self.diagnostics), tuple(self.obligations))


def analyze_ast(
    root: ASTNode, *, external_modules: dict[str, object] | None = None
) -> SemanticResult:
    """Perform static checks, optionally resolving declared Python FFI imports.

    External manifests supply interface assumptions only; they do not prove
    the behavior of imported Python implementations.
    """
    return _Analyzer(external_modules=external_modules).run(root)
