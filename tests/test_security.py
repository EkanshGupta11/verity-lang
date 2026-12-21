from verity.security import SecurityIRError, analyze_security_ir


def program(instructions, **extra):
    return {"schema": "verity-security-ir", "schema_version": "1.0", "entry": "entry",
            "blocks": [{"id": "entry", "instructions": instructions, "successors": []}], **extra}


def codes(report):
    return {finding.code for finding in report.findings}


def test_taint_propagates_through_assignments_to_html_sink():
    report = analyze_security_ir(program([
        {"op": "source", "target": "raw", "origin": "http"},
        {"op": "assign", "target": "copy", "inputs": ["raw"]},
        {"op": "sink", "kind": "html", "inputs": ["copy"]},
    ]))
    assert report.status == "FAILED"
    assert "SEC-TAINTED-HTML" in codes(report)


def test_sanitizer_is_sink_context_specific():
    report = analyze_security_ir(program([
        {"op": "source", "target": "raw"},
        {"op": "sanitize", "target": "escaped", "inputs": ["raw"],
         "sanitizer": "verity.html_escape", "context": "html_text"},
        {"op": "sink", "kind": "html", "inputs": ["escaped"]},
        {"op": "sink", "kind": "sql", "inputs": ["escaped"], "parameterized": False},
    ]))
    assert codes(report) == {"SEC-SQL-INJECTION"}


def test_validator_requires_exact_policy_binding():
    report = analyze_security_ir(program([
        {"op": "source", "target": "raw"},
        {"op": "validate", "target": "checked", "inputs": ["raw"],
         "validator": "path_check", "predicate": "beneath_root"},
        {"op": "sink", "kind": "public", "inputs": ["checked"]},
    ], trusted_validators={"path_check": "beneath_root"}))
    assert report.status == "ANALYZED"
    assert not report.findings


def test_untrusted_validator_cannot_upgrade_trust():
    report = analyze_security_ir(program([
        {"op": "source", "target": "raw"},
        {"op": "validate", "target": "checked", "inputs": ["raw"],
         "validator": "fake", "predicate": "safe"},
    ]))
    assert "SEC-VALIDATOR-UNTRUSTED" in codes(report)


def test_secret_leak_and_policy_gated_declassification():
    denied = analyze_security_ir(program([
        {"op": "source", "target": "secret", "secret": "credential"},
        {"op": "sink", "kind": "public", "inputs": ["secret"]},
    ]))
    assert "SEC-SECRET-LEAK" in codes(denied)
    allowed = analyze_security_ir(program([
        {"op": "source", "target": "aggregate", "secret": "aggregate"},
        {"op": "declassify", "target": "released", "inputs": ["aggregate"],
         "category": "aggregate", "reason": "approved aggregate release"},
        {"op": "sink", "kind": "public", "inputs": ["released"]},
    ], declassifications=["aggregate"]))
    assert allowed.status == "ANALYZED"


def test_raw_sql_and_unsafe_path_are_rejected():
    sql = analyze_security_ir(program([
        {"op": "source", "target": "user_input"},
        {"op": "sink", "kind": "sql", "inputs": ["user_input"], "parameterized": False},
    ]))
    path = analyze_security_ir(program([
        {"op": "source", "target": "filename"},
        {"op": "sink", "kind": "path", "inputs": ["filename"],
         "directory_capability": "uploads", "literal_path": "../../etc/passwd"},
    ]))
    assert "SEC-SQL-INJECTION" in codes(sql)
    assert "SEC-PATH-TRAVERSAL" in codes(path)


def test_resource_use_after_close_and_leak():
    use_after_close = analyze_security_ir(program([
        {"op": "resource_open", "target": "fd"},
        {"op": "resource_close", "handle": "fd"},
        {"op": "resource_use", "handle": "fd"},
    ]))
    leak = analyze_security_ir(program([{"op": "resource_open", "target": "socket"}]))
    assert "SEC-RESOURCE-USE-AFTER-CLOSE" in codes(use_after_close)
    assert "SEC-RESOURCE-LEAK" in codes(leak)


def test_capability_authorization_requires_grant_on_every_path():
    data = {"schema": "verity-security-ir", "schema_version": "1.0", "entry": "entry",
            "blocks": [
                {"id": "entry", "instructions": [], "successors": ["grant", "skip"]},
                {"id": "grant", "instructions": [
                    {"op": "capability_grant", "capability": "fs", "actions": ["write"]}],
                 "successors": ["join"]},
                {"id": "skip", "instructions": [], "successors": ["join"]},
                {"id": "join", "instructions": [
                    {"op": "authorize", "capability": "fs", "action": "write"}],
                 "successors": []},
            ],
            "capability_grants": {"fs": ["write"]}}
    report = analyze_security_ir(data)
    assert "SEC-AUTHORIZATION-DENIED" in codes(report)


def test_unknown_operations_never_yield_clean_report():
    report = analyze_security_ir(program([{"op": "dynamic_eval", "target": "x"}]))
    assert report.status == "UNKNOWN"
    assert report.unsupported


def test_invalid_schema_is_rejected():
    try:
        analyze_security_ir({})
    except SecurityIRError:
        return
    raise AssertionError("invalid schema was accepted")

def test_trusted_source_requires_policy_root_binding():
    unbound = analyze_security_ir(program([
        {"op": "source", "target": "config", "trust": "trusted",
         "origin": "config_file", "domain": "deployment"},
        {"op": "sink", "kind": "public", "inputs": ["config"]},
    ]))
    assert "SEC-TRUST-ASSUMPTION-UNBOUND" in codes(unbound)
    bound = analyze_security_ir(program([
        {"op": "source", "target": "config", "trust": "trusted",
         "origin": "config_file", "domain": "deployment"},
        {"op": "sink", "kind": "public", "inputs": ["config"]},
    ], trusted_sources={"config_file": "deployment"}))
    assert bound.status == "ANALYZED"


def test_path_sink_requires_matching_directory_capability():
    report = analyze_security_ir(program([
        {"op": "capability_grant", "capability": "uploads", "actions": ["read"]},
        {"op": "source", "target": "name"},
        {"op": "sink", "kind": "path", "inputs": ["name"],
         "directory_capability": "uploads", "literal_path": "avatar.png",
         "required_action": "write"},
    ], capability_grants={"uploads": ["read"]}))
    assert "SEC-PATH-CAPABILITY" in codes(report)

def test_path_sink_requires_trusted_containment_validator():
    report = analyze_security_ir(program([
        {"op": "source", "target": "path"},
        {"op": "validate", "target": "checked", "inputs": ["path"],
         "validator": "beneath_uploads", "predicate": "beneath:uploads"},
        {"op": "capability_grant", "capability": "uploads", "actions": ["read"]},
        {"op": "sink", "kind": "path", "inputs": ["checked"],
         "directory_capability": "uploads", "required_validator": "beneath_uploads",
         "literal_path": "avatar.png"},
    ], trusted_validators={"beneath_uploads": "beneath:uploads"},
       capability_grants={"uploads": ["read"]}))
    assert report.status == "ANALYZED"
    assert not report.findings


def test_sql_parameterization_marker_requires_registered_api():
    report = analyze_security_ir(program([
        {"op": "source", "target": "user_input"},
        {"op": "sink", "kind": "sql", "inputs": ["user_input"],
         "parameterized": True, "api": "fake.query"},
    ]))
    assert "SEC-SQL-INJECTION" in codes(report)
    safe = analyze_security_ir(program([
        {"op": "source", "target": "user_input"},
        {"op": "sink", "kind": "sql", "inputs": ["user_input"], "api": "db.query"},
    ], parameterized_apis=["db.query"]))
    assert safe.status == "ANALYZED"

def test_malformed_untrusted_ir_never_crashes_or_passes():
    malformed = program([{"op": ["not", "an", "opcode"], "target": "x"}])
    report = analyze_security_ir(malformed)
    assert report.status == "UNKNOWN"
    malformed_entry = {"schema": "verity-security-ir", "schema_version": "1.0",
                       "entry": [], "blocks": [{"id": "entry", "instructions": []}]}
    try:
        analyze_security_ir(malformed_entry)
    except SecurityIRError:
        return
    raise AssertionError("malformed entry was accepted")

def test_secret_control_dependency_cannot_leak_to_public_sink():
    data = {
        "schema": "verity-security-ir", "schema_version": "1.0", "entry": "entry",
        "blocks": [
            {"id": "entry", "instructions": [
                {"op": "source", "target": "flag", "trust": "trusted",
                 "origin": "auth_state", "domain": "session", "secret": "session_state"},
                {"op": "constant", "target": "message"},
            ], "successors": [
                {"target": "yes", "condition": "flag"},
                {"target": "no", "condition": "flag"},
            ]},
            {"id": "yes", "instructions": [
                {"op": "sink", "kind": "public", "inputs": ["message"]}],
             "successors": []},
            {"id": "no", "instructions": [
                {"op": "sink", "kind": "public", "inputs": ["message"]}],
             "successors": []},
        ],
        "trusted_sources": {"auth_state": "session"},
    }
    report = analyze_security_ir(data)
    assert "SEC-SECRET-LEAK" in codes(report)

def test_sanitizer_does_not_erase_implicit_control_taint():
    data = {
        "schema": "verity-security-ir", "schema_version": "1.0", "entry": "entry",
        "blocks": [
            {"id": "entry", "instructions": [
                {"op": "source", "target": "flag"},
                {"op": "source", "target": "message"},
                {"op": "sanitize", "target": "escaped", "inputs": ["message"],
                 "sanitizer": "verity.html_escape", "context": "html_text"},
            ], "successors": [{"target": "render", "condition": "flag"}]},
            {"id": "render", "instructions": [
                {"op": "sink", "kind": "html", "inputs": ["escaped"]}],
             "successors": []},
        ],
    }
    report = analyze_security_ir(data)
    assert "SEC-TAINTED-HTML" in codes(report)

def test_unresolved_control_dependency_is_unknown():
    data = {
        "schema": "verity-security-ir", "schema_version": "1.0", "entry": "entry",
        "blocks": [
            {"id": "entry", "instructions": [], "successors": [
                {"target": "exit", "condition": "missing_flag"}]},
            {"id": "exit", "instructions": [], "successors": []},
        ],
    }
    report = analyze_security_ir(data)
    assert report.status == "UNKNOWN"
    assert any("not defined" in item for item in report.unsupported)

def test_windows_and_unc_paths_are_not_misread_as_safe_posix_paths():
    for path in (r"C:\\Windows\\system.ini", r"\\\\server\\share\\file"):
        report = analyze_security_ir(program([
            {"op": "source", "target": "path"},
            {"op": "sink", "kind": "path", "inputs": ["path"],
             "directory_capability": "root", "literal_path": path},
        ]))
        assert "SEC-PATH-TRAVERSAL" in codes(report)


def test_capability_grant_requires_trusted_policy_root():
    report = analyze_security_ir(program([
        {"op": "capability_grant", "capability": "admin", "actions": ["write"]},
        {"op": "authorize", "capability": "admin", "action": "write"},
    ]))
    assert "SEC-CAPABILITY-GRANT-UNBOUND" in codes(report)
    assert "SEC-AUTHORIZATION-DENIED" in codes(report)


def test_malformed_capability_policy_is_fail_closed_without_crashing():
    report = analyze_security_ir(program([
        {"op": "capability_grant", "capability": "admin", "actions": ["write"]},
    ], capability_grants={"admin": [{"not": "a string"}]}))
    assert "SEC-CAPABILITY-GRANT-UNBOUND" in codes(report)


def test_unknown_ir_root_fields_are_rejected():
    malformed = program([], caller_claims_secure=True)
    try:
        analyze_security_ir(malformed)
    except SecurityIRError:
        return
    raise AssertionError("unknown root policy field was ignored")


def test_non_json_security_ir_values_are_rejected():
    malformed = program([], trusted_sources={"origin": {1, 2, 3}})
    try:
        analyze_security_ir(malformed)
    except SecurityIRError:
        return
    raise AssertionError("non-JSON IR value was accepted")


def test_secret_cannot_reach_html_or_sql_sinks_after_sanitization():
    html = analyze_security_ir(program([
        {"op": "source", "target": "secret", "secret": "credential"},
        {"op": "sanitize", "target": "escaped", "inputs": ["secret"],
         "sanitizer": "verity.html_escape", "context": "html_text"},
        {"op": "sink", "kind": "html", "inputs": ["escaped"]},
    ]))
    sql = analyze_security_ir(program([
        {"op": "source", "target": "secret", "secret": "credential"},
        {"op": "sink", "kind": "sql", "inputs": ["secret"], "api": "db.query"},
    ], parameterized_apis=["db.query"]))
    assert "SEC-SECRET-SINK" in codes(html)
    assert "SEC-SECRET-SINK" in codes(sql)


def test_secret_channel_approval_is_policy_bound_not_a_boolean_marker():
    forged = analyze_security_ir(program([
        {"op": "source", "target": "token", "secret": "credential"},
        {"op": "sink", "kind": "network", "inputs": ["token"],
         "approved_channel": True},
    ]))
    assert "SEC-SECRET-EXFILTRATION" in codes(forged)

    approved = analyze_security_ir(program([
        {"op": "source", "target": "token", "secret": "credential"},
        {"op": "sink", "kind": "network", "inputs": ["token"],
         "channel": "trusted_mailer"},
    ], secret_channels={"trusted_mailer": ["credential"]}))
    assert approved.status == "ANALYZED"
    assert not approved.findings
