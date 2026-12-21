# M4 Security Verification Engine

Status: implemented restricted Security IR v1 analysis profile. This is a dedicated security engine, not a claim that arbitrary Verity or Python source is secure. The current source-to-Security-IR lowering boundary is explicit: source programs are not yet automatically translated into this IR. Unsupported operations produce UNKNOWN; a clean supported report is ANALYZED, not a universal security proof.

## Interface

Use the Python API or CLI:

    from verity.security import analyze_security_ir
    report = analyze_security_ir(security_ir_dict)
    print(report.to_json())

    verity security-audit program.security.json

Top-level JSON fields: schema=verity-security-ir, schema_version=1.0, entry, blocks, and optional policy roots trusted_sources, trusted_validators, parameterized_apis and declassifications. Blocks contain id, instructions, and successors. Successors may be block IDs or edges with target and condition fields. A condition edge propagates the condition's taint and secret labels as implicit-flow dependencies; the current join is conservative and can overtaint after merges. Instructions use explicit op names and optional stable ids.

## Implemented areas

| Area | Semantics in this profile |
|---|---|
| Taint | Untrusted source labels propagate through assignments, transformations and CFG joins. |
| Trust boundaries | External sources default to untrusted. Trusted sources require an exact origin/domain binding in trusted_sources. A validator can establish a named predicate only when that exact validator/predicate pair is bound in trusted_validators. |
| Information flow | Secret labels propagate; public and unapproved network sinks reject secret flow. Explicit declassification requires policy approval and a non-empty reason. |
| Sanitizers | A closed built-in registry recognizes HTML text escaping, URL component encoding and shell argument handling. Guarantees are context-specific. |
| Sinks | HTML, URL, shell, SQL, path, exec, public and network sinks are modeled. |
| Path safety | Paths require a policy-bound containment validator, a directory capability authorizing the requested action, and a non-absolute, non-traversing canonical path in this initial profile. Dynamic path containment is not guessed. |
| SQL safety | Tainted SQL values require an API name registered in the parameterized_apis policy root. A caller-supplied boolean marker is ignored; raw interpolation and unregistered APIs are rejected. |
| Resources | Explicit open/use/close operations detect use-after-close, double close, uncertain lifecycle states and exit leaks. |
| Secrets | Secret categories are tracked separately from ordinary taint; public leakage and unapproved network egress are detected. |
| Permissions | Explicit capabilities carry action sets. Authorization requires the action on every incoming CFG path (intersection at joins). |

## Soundness boundaries

- The engine consumes Security IR, not arbitrary Python AST or .vpy text. Frontend lowering and proof binding remain separate integration work.
- Validator and declassification policy roots are trusted inputs and must be version-controlled and reviewed by the application owner.
- Sanitizer primitives are a closed built-in registry. User wrappers, unrecognized encoders and FFI calls do not inherit sanitizer status.
- SQL parameterization is an explicit IR marker; future frontend lowering must emit it only for a real parameter-binding API.
- Path checks reject dynamic tainted path composition unless a future directory-capability refinement proves containment. String-prefix checks are not accepted as canonical containment proofs.
- Resource semantics cover explicit CFG lifecycle events. Exceptions, callbacks, concurrency, aliasing, destructors and implicit host resources remain unsupported and must be lowered conservatively.
- Dynamic principals, delegation, revocation, ambient OS permissions and distributed authorization are not modeled.
- Interprocedural summaries, exceptions, callbacks and arbitrary aliasing are not yet lowered into Security IR.\n- The security labels are IR-level semantics; first-class source syntax and static generic wrappers such as Untrusted[T], Secret[T,C] and Capability[R] are not yet integrated into the frontend type checker.
- Security reports describe only the supplied IR. They do not certify generated Python, external packages, runtime configuration or the operating system.

## Adversarial coverage

Regression tests exercise taint propagation, context-mismatched sanitization, forged validators, secret leakage, unauthorized declassification, raw SQL, path traversal, resource misuse/leaks, missing capability grants, branch-join authorization and unknown-operation fail-closed behavior.


## Source-level integration (bounded frontend profile)

The frontend now recognizes the built-in invariant security constructors:
`Untrusted[T]`, `Trusted[T, Domain]`, `Sanitized[T, Context]`,
`Secret[T, Category]` and `Capability[Resource]`. Ordinary assignment and
return checking is exact/invariant, so an untrusted value cannot be assigned
to a trusted or sanitized type, a secret cannot be silently erased, and a
capability cannot be widened. Built-in zero-arity labels include
`HtmlText`, `UrlComponent`, `ShellArgument`, `Credential`,
`PersonalData`, `SessionState` and `FilesystemPath`.

The source audit command is:

```bash
verity security-audit path/to/module.vpy --source
verity security-audit path/to/module.vpy --source --policy policy.json
```

Source lowering currently recognizes external function parameters, explicit
`html_escape`, `url_encode`, `shell_arg`, `validate_input`,
`validate_path`, `declassify`, sink intrinsics (for example
`html_sink(value)`, `sql_sink(value, "db.query")` and
`path_sink(value, "relative", "uploads", "beneath_uploads", "read")`),
resource open/use/close and explicit capability grant/authorization calls.
The policy file may provide only the four policy roots documented above;
it cannot override the generated IR schema, blocks or entry point.

This is a conservative source frontend, not general whole-program lowering.
Imports, structured control flow, unknown function calls, sanitized parameters
without call-site provenance, capability parameters without explicit grants,
and interprocedural summaries return UNKNOWN. Use explicit Security IR CFG
for structured flows until CFG lowering and independently checked call
summaries are implemented. Security analysis of generated Python, external
Python modules and native FFI is not claimed.
