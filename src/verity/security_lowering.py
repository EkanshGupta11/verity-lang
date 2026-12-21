"""Conservative lowering from Verity source AST into Security IR v1.

This frontend builds explicit basic blocks for if/while control flow and accepts
a closed set of security intrinsics. Unknown calls, imports and unsupported
constructs are reported as UNKNOWN rather than silently treated as safe.
"""
from __future__ import annotations

import ast as python_ast
import hashlib
import json
from typing import Any

from verity.frontend.ast import (
    AssertStatement,
    AssignmentStatement,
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
from verity.frontend.semantic import analyze_ast
from verity.security import Finding, SecurityIRError, SecurityReport, analyze_security_ir

SINKS = {
    "html_sink": "html", "sink_html": "html",
    "url_sink": "url", "sink_url": "url",
    "shell_sink": "shell", "sink_shell": "shell",
    "exec_sink": "exec", "sink_exec": "exec",
    "sql_sink": "sql", "sink_sql": "sql",
    "path_sink": "path", "sink_path": "path",
    "public_sink": "public", "sink_public": "public",
    "network_sink": "network", "sink_network": "network",
}
SANITIZERS = {
    "html_escape": ("verity.html_escape", "html_text"),
    "url_encode": ("verity.url_component_encode", "url_component"),
    "shell_arg": ("verity.shell_arg", "shell_argument"),
}


def _tag(value: Any) -> str:
    name = getattr(value, "name", None) or getattr(value, "constructor", None)
    arguments = getattr(value, "arguments", ())
    if name is not None:
        if arguments:
            return f"{name}[{', '.join(_tag(item) for item in arguments)}]"
        return str(name)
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
    if isinstance(value, UnaryExpression):
        return _names(value.operand)
    if isinstance(value, (BinaryExpression, ComparisonExpression)):
        return _names(value.left) + _names(value.right)
    if isinstance(value, CallExpression):
        return [name for item in value.arguments for name in _names(item)]
    return []


def _instruction_id(function: str, span: object) -> str:
    return f"{function}:{span.start_line}:{span.start_column}"


def _lower_function(
    function: FunctionDeclaration, policy: dict[str, Any], summaries: dict[str, dict[str, Any]]
) -> tuple[dict[str, Any], list[str]]:
    unsupported: list[str] = []
    blocks: dict[str, dict[str, Any]] = {
        function.name: {"id": function.name, "instructions": [], "successors": []}
    }
    active = blocks[function.name]
    serial = 0

    def add(op: str, span: object, **fields: Any) -> None:
        active["instructions"].append({
            "op": op, "id": _instruction_id(function.name, span), **fields,
        })

    def new_block(stem: str) -> dict[str, Any]:
        nonlocal serial
        serial += 1
        name = f"{function.name}.{stem}.{serial}"
        block = {"id": name, "instructions": [], "successors": []}
        blocks[name] = block
        return block

    for parameter in function.parameters:
        reference = parameter.type_reference
        constructor = reference.name if reference is not None else ""
        arguments = reference.arguments if reference is not None else ()
        origin = f"{function.name}.{parameter.name}"
        source: dict[str, Any] = {
            "target": parameter.name, "origin": origin, "trust": "untrusted",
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
            summary = summaries.get(expression.name)
            if summary is not None:
                names = [name for item in expression.arguments for name in _names(item)]
                if len(expression.arguments) != 1 or len(names) != 1:
                    unsupported.append(
                        f"{function.name}:{span.start_line}: call to summarized function "
                        f"'{expression.name}' has unsupported arguments"
                    )
                    return
                if summary["kind"] == "passthrough":
                    add("assign", span, target=target, inputs=names)
                elif summary["kind"] == "sanitize":
                    add("sanitize", span, target=target, inputs=names,
                        sanitizer=summary["sanitizer"], context=summary["context"])
                elif summary["kind"] == "validate":
                    add("validate", span, target=target, inputs=names,
                        validator=summary["validator"], predicate=summary["predicate"])
                elif summary["kind"] == "declassify":
                    add("declassify", span, target=target, inputs=names,
                        category=summary["category"], reason=summary["reason"])
                return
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
            if expression.name == "open_resource" and not expression.arguments:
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

    def condition_name(expression: Expression, span: object) -> str:
        if isinstance(expression, NameExpression):
            return expression.name
        name = f"$condition_{span.start_line}_{span.start_column}"
        if isinstance(expression, CallExpression):
            names = [item for arg in expression.arguments for item in _names(arg)]
            unsupported.append(
                f"{function.name}:{span.start_line}: calls in control conditions require a verified summary"
            )
        else:
            names = _names(expression)
        if names:
            add("transform", span, target=name, inputs=names)
        else:
            add("constant", span, target=name)
        return name

    def lower_statements(statements: tuple[Any, ...], start: dict[str, Any]) -> dict[str, Any]:
        nonlocal active
        current = start
        for statement in statements:
            active = current
            if isinstance(statement, (LetStatement, AssignmentStatement)):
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
                        unsupported.append(
                            f"{function.name}:{statement.span.start_line}: resource handle must be a name"
                        )
                elif expression.name in {"grant_capability", "authorize_capability"} and len(expression.arguments) == 2:
                    capability, action = (_literal(item) for item in expression.arguments)
                    if isinstance(capability, str) and isinstance(action, str):
                        if expression.name == "grant_capability":
                            add("capability_grant", statement.span,
                                capability=capability, actions=[action])
                        else:
                            add("authorize", statement.span, capability=capability, action=action)
                    else:
                        unsupported.append(
                            f"{function.name}:{statement.span.start_line}: capability arguments must be string literals"
                        )
                else:
                    unsupported.append(
                        f"{function.name}:{statement.span.start_line}: call '{expression.name}' "
                        "is not a recognized security intrinsic"
                    )
            elif isinstance(statement, (ReturnStatement, AssertStatement)):
                if isinstance(statement, ReturnStatement):
                    current["terminal"] = True
                    break
            elif isinstance(statement, IfStatement):
                cond = condition_name(statement.condition, statement.span)
                then_block = new_block(f"if{statement.span.start_line}.then")
                else_block = new_block(f"if{statement.span.start_line}.else")
                join_block = new_block(f"if{statement.span.start_line}.join")
                current["successors"] = [
                    {"target": then_block["id"], "condition": cond},
                    {"target": else_block["id"], "condition": cond},
                ]
                then_end = lower_statements(statement.then_body, then_block)
                else_end = lower_statements(statement.else_body, else_block)
                if not then_end.get("terminal"):
                    then_end["successors"].append(join_block["id"])
                if not else_end.get("terminal"):
                    else_end["successors"].append(join_block["id"])
                current = join_block
            elif isinstance(statement, WhileStatement):
                header = new_block(f"while{statement.span.start_line}.header")
                body = new_block(f"while{statement.span.start_line}.body")
                exit_block = new_block(f"while{statement.span.start_line}.exit")
                current["successors"] = [header["id"]]
                active = header
                cond = condition_name(statement.condition, statement.span)
                header["successors"] = [
                    {"target": body["id"], "condition": cond},
                    {"target": exit_block["id"], "condition": cond},
                ]
                body_end = lower_statements(statement.body, body)
                if not body_end.get("terminal"):
                    body_end["successors"].append(header["id"])
                current = exit_block
            elif isinstance(statement, MatchStatement):
                unsupported.append(
                    f"{function.name}:{statement.span.start_line}: match lowering is not yet supported"
                )
            else:
                unsupported.append(
                    f"{function.name}:{statement.span.start_line}: unsupported source statement "
                    f"{type(statement).__name__}"
                )
        return current

    final_block = lower_statements(function.body, blocks[function.name])
    active = final_block
    normalized_blocks = []
    for block in blocks.values():
        block.pop("terminal", None)
        normalized_blocks.append(block)
    ir: dict[str, Any] = {
        "schema": "verity-security-ir",
        "schema_version": "1.0",
        "entry": function.name,
        "blocks": normalized_blocks,
    }
    for key in ("trusted_sources", "trusted_validators", "parameterized_apis", "declassifications", "capability_grants"):
        if key in policy:
            ir[key] = policy[key]
    return ir, unsupported


def _verified_summaries(module: ModuleUnit) -> dict[str, dict[str, Any]]:
    """Infer only transparent one-parameter wrappers around trusted primitives."""
    summaries: dict[str, dict[str, Any]] = {}
    for function in module.declarations:
        if len(function.parameters) != 1 or len(function.body) != 1:
            continue
        statement = function.body[0]
        if not isinstance(statement, ReturnStatement) or statement.value is None:
            continue
        parameter = function.parameters[0]
        value = statement.value
        if isinstance(value, NameExpression) and value.name == parameter.name:
            if function.return_type_reference == parameter.type_reference:
                summaries[function.name] = {"kind": "passthrough"}
            continue
        if not isinstance(value, CallExpression):
            continue
        result_type = function.return_type_reference
        if len(value.arguments) == 1 and isinstance(value.arguments[0], NameExpression):
            if value.arguments[0].name != parameter.name:
                continue
            sanitizer = SANITIZERS.get(value.name)
            parameter_type = parameter.type_reference
            if (sanitizer and parameter_type is not None and parameter_type.name == "Untrusted"
                    and len(parameter_type.arguments) == 1
                    and result_type is not None and result_type.name == "Sanitized"
                    and len(result_type.arguments) == 2
                    and _tag(parameter_type.arguments[0]) == _tag(result_type.arguments[0])):
                expected_context = {
                    "html_text": "HtmlText",
                    "url_component": "UrlComponent",
                    "shell_argument": "ShellArgument",
                }[sanitizer[1]]
                if _tag(result_type.arguments[1]) == expected_context:
                    summaries[function.name] = {
                        "kind": "sanitize", "sanitizer": sanitizer[0],
                        "context": sanitizer[1],
                    }
            continue
        if len(value.arguments) == 3 and isinstance(value.arguments[0], NameExpression):
            if value.arguments[0].name != parameter.name:
                continue
            if value.name in {"validate_input", "validate_path"}:
                validator = _literal(value.arguments[1])
                predicate = _literal(value.arguments[2])
                if (isinstance(validator, str) and isinstance(predicate, str)
                        and result_type is not None and result_type.name == "Trusted"
                        and len(result_type.arguments) == 2):
                    summaries[function.name] = {
                        "kind": "validate", "validator": validator, "predicate": predicate,
                    }
            elif value.name == "declassify":
                category = _literal(value.arguments[1])
                reason = _literal(value.arguments[2])
                parameter_type = parameter.type_reference
                if (isinstance(category, str) and isinstance(reason, str)
                        and parameter_type is not None and parameter_type.name == "Secret"
                        and len(parameter_type.arguments) == 2
                        and category == _tag(parameter_type.arguments[1])
                        and result_type is not None and result_type.name == _tag(parameter_type.arguments[0])
                        and not result_type.arguments):
                    summaries[function.name] = {
                        "kind": "declassify", "category": category, "reason": reason,
                    }
    return summaries


def analyze_source_security(
    root: object, policy: dict[str, Any] | None = None, *, source_text: str | None = None
) -> SecurityReport:
    """Analyze source functions using conservative built-in security lowering."""
    module: ModuleUnit = module_from_ast(root)  # type: ignore[arg-type]
    if policy is None:
        policy = {}
    if not isinstance(policy, dict):
        raise SecurityIRError("security policy must be a JSON object")
    allowed_policy_roots = {
        "trusted_sources", "trusted_validators", "parameterized_apis",
        "declassifications", "capability_grants", "secret_channels",
    }
    unknown_roots = set(policy) - allowed_policy_roots
    if unknown_roots:
        raise SecurityIRError("unknown security policy root(s): " + ", ".join(sorted(map(str, unknown_roots))))
    semantic = analyze_ast(root)  # type: ignore[arg-type]
    semantic_findings: list[Finding] = []
    semantic_unsupported: list[str] = []
    for diagnostic in semantic.diagnostics:
        if diagnostic.code in {"V1070", "V1071", "V1072", "V1073", "V1074", "V1075", "V1076", "V1077", "V1078"}:
            semantic_findings.append(Finding(
                "SEC-TYPE-BOUNDARY", "error", "FAILED", diagnostic.message,
                "source", f"{diagnostic.span.start_line}:{diagnostic.span.start_column}",
                details={"semantic_code": diagnostic.code},
            ))
        else:
            semantic_unsupported.append(
                f"source type checking failed at {diagnostic.span.start_line}:"
                f"{diagnostic.span.start_column}: {diagnostic.code}: {diagnostic.message}"
            )
    reports: list[SecurityReport] = []
    lowered_irs: list[dict[str, Any]] = []
    unsupported: list[str] = list(semantic_unsupported)
    if module.imports:
        unsupported.extend("imports require interprocedural module summaries" for _ in module.imports)
    if not module.declarations:
        unsupported.append("source module contains no functions")
    summaries = _verified_summaries(module)
    for function in module.declarations:
        ir, lowering_unsupported = _lower_function(function, policy, summaries)
        lowered_irs.append(ir)
        report = analyze_security_ir(ir)
        reports.append(report)
        unsupported.extend(lowering_unsupported)
    findings = tuple(semantic_findings) + tuple(
        item for report in reports for item in report.findings
    )
    blocks = tuple(sorted({item for report in reports for item in report.analyzed_blocks}))
    unsupported.extend(item for report in reports for item in report.unsupported)
    status = "UNKNOWN" if unsupported else ("FAILED" if findings else "ANALYZED")
    ir_digest = hashlib.sha256(
        json.dumps(lowered_irs, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    ).hexdigest()
    source_digest = (
        hashlib.sha256(source_text.encode("utf-8")).hexdigest()
        if source_text is not None else None
    )
    return SecurityReport(
        status, findings, blocks, tuple(sorted(set(unsupported))),
        source_sha256=source_digest, security_ir_sha256=ir_digest,
    )
