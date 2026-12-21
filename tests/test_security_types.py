from verity.security_types import (
    SecurityTypeError,
    declassify_type,
    require_capability,
    sanitize_type,
    security_assignable,
    validate_trust_type,
)
from verity.types import AppliedType, PrimitiveType


STRING = PrimitiveType("String")
HTML = AppliedType("HtmlText", ())
URL = AppliedType("UrlComponent", ())
CREDENTIAL = AppliedType("Credential", ())
UPLOADS = AppliedType("FilesystemPath", ())


def test_security_wrappers_are_invariant_and_cannot_be_forged_by_assignment():
    untrusted = AppliedType("Untrusted", (STRING,))
    trusted = AppliedType("Trusted", (STRING, AppliedType("SessionState", ())))
    sanitized = AppliedType("Sanitized", (STRING, HTML))
    assert security_assignable(untrusted, untrusted)
    assert not security_assignable(untrusted, trusted)
    assert not security_assignable(untrusted, sanitized)
    assert not security_assignable(trusted, STRING)
    assert not security_assignable(sanitized, AppliedType("Sanitized", (STRING, URL)))


def test_sanitizer_transition_is_context_bound_and_preserves_secret_label():
    raw = AppliedType("Untrusted", (STRING,))
    transition = sanitize_type(raw, HTML, evidence="html_escape call")
    assert transition.result == AppliedType("Sanitized", (STRING, HTML))
    secret = AppliedType("Secret", (STRING, CREDENTIAL))
    try:
        sanitize_type(secret, HTML, evidence="html_escape")
    except SecurityTypeError:
        return
    raise AssertionError("sanitization erased a secret label")


def test_trust_upgrade_requires_untrusted_input_and_evidence():
    raw = AppliedType("Untrusted", (STRING,))
    transition = validate_trust_type(raw, UPLOADS, evidence="verified path predicate")
    assert transition.result == AppliedType("Trusted", (STRING, UPLOADS))
    try:
        validate_trust_type(STRING, UPLOADS, evidence="validator")
    except SecurityTypeError:
        return
    raise AssertionError("plain value was upgraded to trusted")


def test_declassification_is_category_and_reason_gated():
    secret = AppliedType("Secret", (STRING, CREDENTIAL))
    allowed = declassify_type(
        secret, approved_categories=frozenset({"Credential"}), reason="approved aggregate"
    )
    assert allowed.result == STRING
    try:
        declassify_type(secret, approved_categories=frozenset(), reason="release")
    except SecurityTypeError:
        return
    raise AssertionError("unapproved category was declassified")


def test_capability_type_is_resource_specific():
    cap = AppliedType("Capability", (UPLOADS,))
    require_capability(cap, UPLOADS)
    try:
        require_capability(cap, AppliedType("Credential", ()))
    except SecurityTypeError:
        return
    raise AssertionError("capability for one resource authorized another")
