from verity.frontend.parser import parse_ast
from verity.security_lowering import analyze_source_security


def codes(report):
    return {item.code for item in report.findings}


def test_source_lowering_tracks_untrusted_parameters_to_html_sink():
    source = """module source_security

fn render(user_input: Untrusted[String]) -> Untrusted[String]:
    html_sink(user_input)
    return user_input
"""
    report = analyze_source_security(parse_ast(source, filename="source.vpy"))
    assert report.status == "FAILED"
    assert "SEC-TAINTED-HTML" in codes(report)


def test_source_lowering_accepts_contextual_sanitizer_before_html_sink():
    source = """module source_security

fn render(user_input: Untrusted[String]) -> Untrusted[String]:
    let escaped = html_escape(user_input)
    html_sink(escaped)
    return user_input
"""
    report = analyze_source_security(parse_ast(source, filename="source.vpy"))
    assert report.status == "ANALYZED", report.unsupported
    assert not report.findings


def test_source_lowering_requires_registered_parameterized_sql_api():
    source = """module source_security

fn lookup(query: Untrusted[String]) -> Untrusted[String]:
    sql_sink(query, "db.query")
    return query
"""
    denied = analyze_source_security(parse_ast(source), {"parameterized_apis": []})
    assert "SEC-SQL-INJECTION" in codes(denied)
    allowed = analyze_source_security(parse_ast(source), {"parameterized_apis": ["db.query"]})
    assert allowed.status == "ANALYZED"


def test_source_lowering_requires_bound_path_validation_and_capability():
    source = """module source_security

fn save(filename: Untrusted[String]) -> Untrusted[String]:
    let checked = validate_path(filename, "beneath_uploads", "beneath:uploads")
    grant_capability("uploads", "write")
    path_sink(checked, "avatar.png", "uploads", "beneath_uploads", "write")
    return filename
"""
    policy = {
        "trusted_validators": {"beneath_uploads": "beneath:uploads"},
        "capability_grants": {"uploads": ["write"]},
    }
    report = analyze_source_security(parse_ast(source), policy)
    assert report.status == "ANALYZED", report.unsupported
    assert not report.findings


def test_source_lowering_tracks_secrets_and_resource_lifecycles():
    source = """module source_security

fn leak(token: Secret[String, Credential]) -> Secret[String, Credential]:
    public_sink(token)
    let handle = open_resource()
    close_resource(handle)
    return token
"""
    report = analyze_source_security(parse_ast(source))
    assert report.status == "FAILED"
    assert "SEC-SECRET-LEAK" in codes(report)
    assert not any(item.code == "SEC-RESOURCE-LEAK" for item in report.findings)


def test_source_lowering_does_not_assume_sanitized_annotation_is_evidence():
    source = """module source_security

fn render(value: Sanitized[String, HtmlText]) -> Sanitized[String, HtmlText]:
    html_sink(value)
    return value
"""
    report = analyze_source_security(parse_ast(source))
    assert report.status == "UNKNOWN"
    assert any("cannot assert sanitizer evidence" in item for item in report.unsupported)


def test_source_lowering_unknown_calls_and_control_flow_fail_closed():
    source = """module source_security

fn unsafe(value: Untrusted[String]) -> Untrusted[String]:
    let result = unknown_wrapper(value)
    if value == "yes":
        html_sink(result)
    return value
"""
    report = analyze_source_security(parse_ast(source))
    assert report.status == "UNKNOWN"
    assert any("no verified security summary" in item for item in report.unsupported)
    assert not any("structured control flow" in item for item in report.unsupported)


def test_source_lowering_tracks_implicit_taint_through_if_branches():
    source = """module source_security

fn render(user_input: Untrusted[String], condition: Bool) -> Untrusted[String]:
    let fixed = "constant"
    if condition:
        html_sink(fixed)
    return user_input
"""
    report = analyze_source_security(parse_ast(source))
    assert report.status == "FAILED"
    assert "SEC-TAINTED-HTML" in codes(report)


def test_source_lowering_tracks_secret_control_flow_after_branch():
    source = """module source_security

fn decide(flag: Bool, token: Secret[String, SessionState]) -> Secret[String, SessionState]:
    if flag:
        let local = true
    public_sink(token)
    return token
"""
    report = analyze_source_security(parse_ast(source))
    assert report.status == "FAILED"
    assert "SEC-SECRET-LEAK" in codes(report)


def test_source_lowering_handles_loop_resource_close():
    source = """module source_security

fn lifecycle(value: Untrusted[String], again: Bool) -> Untrusted[String]:
    let handle = open_resource()
    while again:
        use_resource(handle)
        close_resource(handle)
    return value
"""
    report = analyze_source_security(parse_ast(source))
    assert report.status == "FAILED"
    assert any(item.code in {"SEC-RESOURCE-USE-AFTER-CLOSE", "SEC-RESOURCE-CLOSE", "SEC-RESOURCE-LEAK"}
               for item in report.findings)


def test_verified_interprocedural_sanitizer_wrapper_summary():
    source = """module source_security

fn escape(raw: Untrusted[String]) -> Sanitized[String, HtmlText]:
    return html_escape(raw)

fn render(raw: Untrusted[String]) -> Untrusted[String]:
    let safe = escape(raw)
    html_sink(safe)
    return raw
"""
    report = analyze_source_security(parse_ast(source))
    assert report.status == "ANALYZED", report.unsupported
    assert not report.findings


def test_unknown_interprocedural_call_does_not_receive_a_security_summary():
    source = """module source_security

fn wrapper(raw: Untrusted[String]) -> String:
    return raw

fn render(raw: Untrusted[String]) -> Untrusted[String]:
    let safe = wrapper(raw)
    html_sink(safe)
    return raw
"""
    report = analyze_source_security(parse_ast(source))
    assert report.status == "UNKNOWN"
    assert any("no verified security summary" in item for item in report.unsupported)


def test_interprocedural_sanitizer_summary_cannot_wrap_untrusted_primitive_type():
    source = """module source_security

fn fake(raw: String) -> Sanitized[String, HtmlText]:
    return html_escape(raw)

fn render(raw: Untrusted[String]) -> Untrusted[String]:
    let safe = fake(raw)
    html_sink(safe)
    return raw
"""
    report = analyze_source_security(parse_ast(source))
    assert report.status == "UNKNOWN"
    assert any("no verified security summary" in item for item in report.unsupported)


def test_verified_interprocedural_path_validator_summary_requires_policy_binding():
    source = """module source_security

fn beneath(raw: Untrusted[String]) -> Trusted[String, FilesystemPath]:
    return validate_path(raw, "beneath_uploads", "beneath:uploads")

fn save(raw: Untrusted[String]) -> Untrusted[String]:
    let checked = beneath(raw)
    grant_capability("uploads", "read")
    path_sink(checked, "avatar.png", "uploads", "beneath_uploads", "read")
    return raw
"""
    policy = {
        "trusted_validators": {"beneath_uploads": "beneath:uploads"},
        "capability_grants": {"uploads": ["read"]},
    }
    report = analyze_source_security(parse_ast(source), policy)
    assert report.status == "ANALYZED", report.unsupported
