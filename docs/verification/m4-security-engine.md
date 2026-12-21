# M4 Security Verification Engine

Status: implemented restricted Security IR v1 analysis profile. This is a dedicated security engine, not a claim that arbitrary Verity or Python source is secure. The current source-to-Security-IR lowering boundary is explicit: source programs are not yet automatically translated into this IR. Unsupported operations produce UNKNOWN; a clean supported report is ANALYZED, not a universal security proof.

## Interface

Use the Python API or CLI:

    from verity.security import analyze_security_ir
    report = analyze_security_ir(security_ir_dict)
    print(report.to_json())

    verity security-audit program.security.json

Top-level JSON fields: schema=verity-security-ir, schema_version=1.0, entry, blocks, and optional policy roots trusted_sources, trusted_validators, parameterized_apis, declassifications, capability_grants and secret_channels. Blocks contain id, instructions, and successors. Successors may be block IDs or edges with target and condition fields. A condition edge propagates the condition's taint and secret labels as implicit-flow dependencies; the current join is conservative and can overtaint after merges. Instructions use explicit op names and optional stable ids.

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
| Secrets | Secret categories are tracked separately from ordinary taint; public leakage and unapproved sink/channel egress are detected. Secret channels require exact category allowlists in the `secret_channels` policy root; caller-supplied boolean approval flags are ignored. |
| Permissions | Explicit capability grants must be a subset of the `capability_grants` policy root. Authorization requires the action on every incoming CFG path (intersection at joins). |

## Soundness boundaries

- The Security IR engine analyzes only the explicit schema v1 profile. The source frontend lowers only the documented .vpy subset.
- Trusted-source, validator, parameterized-API, declassification, capability-grant and secret-channel policy roots are trusted inputs and must be reviewed/version-controlled.
- Sanitizer primitives are a closed built-in registry. Only transparent one-parameter wrappers with exact source/result security types receive summaries.
- SQL parameterization is a policy-registered API assertion; the engine does not inspect arbitrary driver internals.
- Path checks reject dynamic tainted path composition unless a policy-bound validator and directory capability establish the supported containment profile. Symlinks, races and host-specific filesystem semantics remain unsupported.
- Resource semantics cover explicit CFG lifecycle events. Exceptions, callbacks, concurrency, aliasing, destructors and implicit host resources remain unsupported.
- Dynamic principals, delegation, revocation, ambient OS permissions and distributed authorization are not modeled.
- Reports bind exact source text (source mode) and lowered Security IR by SHA-256. This is artifact identity, not a formal proof certificate or a canonical typed-IR proof.
- Security analysis does not certify generated Python, external packages, runtime configuration or the operating system.

## Adversarial coverage

Regression tests exercise taint propagation, context-mismatched sanitization,
forged validators, secret and implicit-flow leakage, unauthorized
declassification, raw SQL, path traversal, resource misuse/leaks, missing
capability grants, branch-join authorization, unsupported call summaries and
malformed IR/policy inputs.

## Source-level integration

The frontend recognizes invariant `Untrusted[T]`, `Trusted[T, Domain]`,
`Sanitized[T, Context]`, `Secret[T, Category]` and
`Capability[Resource]` types. Ordinary assignment/return checking cannot
forge trust, sanitizer context, secret erasure or capability widening.

Run the source audit:

```bash
verity security-audit path/to/module.vpy --source
verity security-audit path/to/module.vpy --source --policy policy.json
```

The bounded lowering recognizes external function parameters, explicit
sanitizer/validator/declassification intrinsics, sink intrinsics, resource
lifecycle operations, capability grants/authorization, and if/while CFGs.
It propagates implicit-flow labels through branch conditions and accepts
transparent same-module one-parameter wrappers only when their body and
security type signature exactly match a registered primitive transition.

Imports, match lowering, unknown calls, sanitized parameters without
call-site provenance, capability parameters without explicit grants and
other unsupported source constructs produce UNKNOWN. This is not general
whole-program or arbitrary-Python security analysis.

