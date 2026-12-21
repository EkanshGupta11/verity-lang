"""Conservative lowering from Verity source AST into Security IR v1.

The lowering intentionally accepts a small, explicit set of security intrinsics.
Unknown calls and control-flow constructs are reported as unsupported rather
than silently treated as safe.
"""
from __future__ import annotations

import ast as python_ast
from typing import Any

from verity.frontend.ast import (
    AssignmentStatement,
    AssertStatement,
    BinaryExpression,
    BooleanLiteral,
    CallExpression,
    ComparisonExpression,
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
    StringLiteral,
    UnaryExpression,
    WhileStatement,
    module_from_ast,
)
from verity.security import SecurityReport, analyze_security_ir


SINKS = {
    "html_sink": "html",
    "sink_html": "html",
    "url_sink": "url",
    "sink_url": "url",
    "shell_sink": "shell",
    "sink_shell": "shell",
    "exec_sink": "exec",
    "sink_exec": "exec",
    "sql_sink": "sql",
    "sink_sql": "sql",
    "path_sink": "path",
    "sink_path": "path",
    "public_sink": "public",
    "sink_public": "public",
    "network_sink": "network",
    "sink_network": "network",
}
SANITIZERS = {
    "html_escape": ("verity.html_escape", "html_text"),
    "url_encode": ("verity.url_component_encode", "url_component"),
    "shell_arg": ("verity.shell_arg", "shell_argument"),
}


def _tag(value: Any) -> str:
    if hasattr(value, "name"):
        return str(value.name)
    if hasattr(value, "constructor"):
        return str(value.constructor)
    return str(value)


def _literal(value: Expression) -> object | None:
    if isinstance(value, StringLiteral):
        try:
            return python_ast.literal_eval(value.lexeme)
        except (SyntaxError, ValueError):
            return None
    if isinstance(value, (IntegerLiteral, BooleanLiteral)):
        return value.value
    return None


def _names(value: Expression) -> list[str]:
    if isinstance(value, NameExpression):
        return [value.name]
    if isinstance(value, (UnaryExpression,)):
        return _names(value.operand)
    if isinstance(value, (BinaryExpression, ComparisonExpression)):
        return _names(value.left) + _names(value.right)
    if isinstance(value, CallExpression):
        return [name for item in value.arguments for name in _names(item)]
    return []


def _instruction_id(function: str, span: object) -> str:
    return f"{function}:{span.start_line}:{span.start_column}"


def _lower_function(
    function: FunctionDeclaration, policy: dict[str, Any]
) -> tuple[dict[str, Any], list[str]]:
    instructions: list[dict[str, Any]] = []
    unsupported: list[str] = []

    def add(op: str, span: object, **fields: Any) -> None:
        instructions.append({
            "op": op,
            "id": _instruction_id(function.name, span),
            **fields,
        })

    for parameter in function.parameters:
        reference = parameter.type_reference
        constructor = reference.name if reference is not None else ""
        arguments = reference.arguments if reference is not None else ()
        origin = f"{function.name}.{parameter.name}"
        source: dict[str, Any] = {
            "target": parameter.name,
            "origin": origin,
            "trust": "untrusted",
        }
        if constructor == "Trusted" and len(arguments) == 2:
            source.update({"trust": "trusted", "domain": _tag(arguments[1])})
        elif constructor == "Secret" and len(arguments) == 2:
            source["secret"] = _tag(arguments[1])
        elif constructor == "Sanitized":
            unsupported.append(
                f"{function.name}:{parameter.span.start_line}: Sanitized parameters require "
                "verified call-site provenance; annotations cannot assert sanitizer evidence"
            )
        elif constructor == "Capability":
            unsupported.append(
                f"{function.name}:{parameter.span.start_line}: Capability parameters require "
                "explicit capability-grant lowering"
            )
        add("source", parameter.span, **source)

    def lower_value(target: str, expression: Expression, span: object) -> None:
        if isinstance(expression, NameExpression):
            add("assign", span, target=target, inputs=[expression.name])
            return
        if isinstance(expression, (IntegerLiteral, StringLiteral, BooleanLiteral)):
            add("constant", span, target=target)
            return
        if isinstance(expression, CallExpression):
            if expression.name in SANITIZERS and len(expression.arguments) == 1:
                names = _names(expression.arguments[0])
                if len(names) != 1:
                    unsupported.append(
                        f"{function.name}:{span.start_line}: sanitizer input must be one named value"
                    )
                    return
                sanitizer, context = SANITIZERS[expression.name]
                add("sanitize", span, target=target, inputs=names,
                    sanitizer=sanitizer, context=context)
                return
            if expression.name in {"validate_input", "validate_path"} and len(expression.arguments) == 3:
                value, validator, predicate = expression.arguments
                names = _names(value)
                validator_name, predicate_name = _literal(validator), _literal(predicate)
                if len(names) == 1 and isinstance(validator_name, str) and isinstance(predicate_name, str):
                    add("validate", span, target=target, inputs=names,
                        validator=validator_name, predicate=predicate_name)
                    return
            if expression.name == "declassify" and len(expression.arguments) == 3:
                value, category, reason = expression.arguments
                names = _names(value)
                category_name, reason_text = _literal(category), _literal(reason)
                if len(names) == 1 and isinstance(category_name, str) and isinstance(reason_text, str):
                    add("declassify", span, target=target, inputs=names,
                        category=category_name, reason=reason_text)
                    return
            if expression.name == "open_resource":
                add("resource_open", span, target=target)
                return
            names = [name for item in expression.arguments for name in _names(item)]
            unsupported.append(
                f"{function.name}:{span.start_line}: call '{expression.name}' has no verified "
                "security summary"
            )
            if names:
                add("transform", span, target=target, inputs=names)
            else:
                add("constant", span, target=target)
            return
        names = _names(expression)
        if names:
            add("transform", span, target=target, inputs=names)
        else:
            add("constant", span, target=target)

    for statement in function.body:
        if isinstance(statement, LetStatement):
            lower_value(statement.name, statement.value, statement.span)
        elif isinstance(statement, AssignmentStatement):
            lower_value(statement.name, statement.value, statement.span)
        elif isinstance(statement, ExpressionStatement):
            expression = statement.expression
            if not isinstance(expression, CallExpression):
                unsupported.append(
                    f"{function.name}:{statement.span.start_line}: unsupported expression statement"
                )
                continue
            if expression.name in SINKS:
                if not expression.arguments:
                    unsupported.append(
                        f"{function.name}:{statement.span.start_line}: sink requires an argument"
                    )
                    continue
                names = _names(expression.arguments[0])
                if len(names) != 1:
                    unsupported.append(
                        f"{function.name}:{statement.span.start_line}: sink argument must be a named value"
                    )
                    continue
                kind = SINKS[expression.name]
                fields: dict[str, Any] = {"kind": kind, "inputs": names}
                if kind == "sql" and len(expression.arguments) > 1:
                    api = _literal(expression.arguments[1])
                    if isinstance(api, str):
                        fields["api"] = api
                if kind == "path" and len(expression.arguments) == 5:
                    path, capability, validator, action = (
                        _literal(expression.arguments[1]),
                        _literal(expression.arguments[2]),
                        _literal(expression.arguments[3]),
                        _literal(expression.arguments[4]),
                    )
                    fields.update({
                        "literal_path": path,
                        "directory_capability": capability,
                        "required_validator": validator,
                        "required_action": action,
                    })
                add("sink", statement.span, **fields)
            elif expression.name in {"close_resource", "use_resource"} and len(expression.arguments) == 1:
                names = _names(expression.arguments[0])
                if len(names) == 1:
                    add("resource_close" if expression.name == "close_resource" else "resource_use",
                        statement.span, handle=names[0])
                else:
                    unsupported.append(f"{function.name}:{statement.span.start_line}: resource handle must be a name")
            elif expression.name in {"grant_capability", "authorize_capability"} and len(expression.arguments) == 2:
                capability, action = (_literal(item) for item in expression.arguments)
                if isinstance(capability, str) and isinstance(action, str):
                    if expression.name == "grant_capability":
                        add("capability_grant", statement.span,
                            capability=capability, actions=[action])
                    else:
                        add("authorize", statement.span, capability=capability, action=action)
                else:
                    unsupported.append(f"{function.name}:{statement.span.start_line}: capability arguments must be string literals")
            else:
                unsupported.append(
                    f"{function.name}:{statement.span.start_line}: call '{expression.name}' "
                    "is not a recognized security intrinsic"
                )
        elif isinstance(statement, (ReturnStatement, AssertStatement)):
            continue
        elif isinstance(statement, (IfStatement, WhileStatement, MatchStatement)):
            unsupported.append(
                f"{function.name}:{statement.span.start_line}: structured control flow is not "
                "yet lowered to Security IR; use explicit Security IR CFG for this function"
            )
        else:
            unsupported.append(
                f"{function.name}:{statement.span.start_line}: unsupported source statement "
                f"{type(statement).__name__}"
            )

    ir: dict[str, Any] = {
        "schema": "verity-security-ir",
        "schema_version": "1.0",
        "entry": function.name,
        "blocks": [{"id": function.name, "instructions": instructions, "successors": []}],
    }
    for key in ("trusted_sources", "trusted_validators", "parameterized_apis", "declassifications"):
        if key in policy:
            ir[key] = policy[key]
    return ir, unsupported


def analyze_source_security(
    root: object, policy: dict[str, Any] | None = None
) -> SecurityReport:
    """Analyze source functions using conservative built-in security lowering."""
    module: ModuleUnit = module_from_ast(root)  # type: ignore[arg-type]
    policy = policy or {}
    reports: list[SecurityReport] = []
    unsupported: list[str] = []
    if module.imports:
        unsupported.extend("imports require interprocedural module summaries" for _ in module.imports)
    if not module.declarations:
        unsupported.append("source module contains no functions")
    for function in module.declarations:
        ir, lowering_unsupported = _lower_function(function, policy)
        report = analyze_security_ir(ir)
        reports.append(report)
        unsupported.extend(lowering_unsupported)
    findings = tuple(item for report in reports for item in report.findings)
    blocks = tuple(sorted({item for report in reports for item in report.analyzed_blocks}))
    unsupported.extend(item for report in reports for item in report.unsupported)
    status = "UNKNOWN" if unsupported else ("FAILED" if findings else "ANALYZED")
    return SecurityReport(status, findings, blocks, tuple(sorted(set(unsupported))))
