# M4 Security Verification Engine — Acceptance Reassessment

Date: 2026-12-21

Status: **M4 ACCEPTED — RESTRICTED SECURITY IR AND BOUNDED SOURCE FRONTEND CLOSED**

M4 now has an executable, fail-closed Security IR v1 engine; invariant
source-level security types; bounded .vpy lowering with explicit security
intrinsics and structured if/while CFGs; narrowly verified interprocedural
wrappers; source/IR hash-bound reports; policy roots; CLI/API tooling; and
adversarial regression tests.

Acceptance applies to the explicitly documented profile below. It is not a
claim that arbitrary Verity, Python, native code or dependencies are secure.

## Feature acceptance

| Required feature | Accepted restricted implementation | Explicit boundary |
|---|---|---|
| Taint analysis | Untrusted-by-default parameters, sources, assignment/transform propagation, CFG joins and loop fixpoints | Imports, heap aliasing, callbacks, dynamic dispatch and arbitrary Python are unsupported |
| Trust-boundary types | Invariant `Untrusted[T]` and `Trusted[T, Domain]`; policy-bound source origins and validators | No implicit trust upgrade; trusted source annotations require exact policy binding |
| Information flow | Separate secret labels; direct and CFG condition-edge implicit-flow tracking; public/network sink checks | Conservative control joins can overtaint; exceptions, concurrency and side channels are not modeled |
| Sanitizer verification | Closed HTML, URL and shell sanitizer primitives; source-level type checking; transparent one-parameter wrapper summaries | Arbitrary sanitizer bodies and multi-parameter wrappers are unsupported |
| Sink analysis | HTML, URL, shell, exec, SQL, path, public and network sinks | Only explicit supported sink intrinsics/IR operations are analyzed |
| Path safety | Policy-bound containment validator, directory capability/action, canonical relative path checks; POSIX, Windows-drive and UNC traversal rejection | Symlink races, dynamic filesystem resolution and OS-specific ACL semantics are unsupported |
| SQL safety | Tainted SQL requires an API registered in the parameterized_apis policy root | Registration is a trusted policy assertion; arbitrary database-driver implementations are not independently inspected |
| Resource analysis | CFG open/use/close state, branch joins, loops, use-after-close, double-close and exit leak detection | Aliasing, exception unwinding, RAII, async cancellation and concurrency are unsupported |
| Secret handling | Secret categories propagate separately; policy-gated declassification and sink-channel release; public/network leak findings | Cryptographic erasure, memory disclosure and side-channel analysis are unsupported |
| Permission models | Invariant `Capability[Resource]`, explicit grants/authorization and capability intersection at CFG joins | Dynamic principals, delegation, revocation, OS ACLs and distributed authorization are unsupported |

## Source-language interface

Security type constructors are recognized by the frontend:

- `Untrusted[T]`
- `Trusted[T, Domain]`
- `Sanitized[T, Context]`
- `Secret[T, Category]`
- `Capability[Resource]`

Built-in label types include `HtmlText`, `UrlComponent`,
`ShellArgument`, `Credential`, `PersonalData`, `SessionState`,
`FilesystemPath` and `ValidatedInput`.

Ordinary assignment and return checking is invariant. A source annotation
cannot forge a trust or sanitizer transition. Sanitizer and sink intrinsics
are type checked; secret values cannot flow directly to public/network sinks.

The source audit command is:

```bash
verity security-audit examples/security/web_input.vpy --source
verity security-audit examples/security/web_input.vpy --source --policy examples/security/policy.json
```

Supported source intrinsics include `html_escape`, `url_encode`,
`shell_arg`, `validate_input`, `validate_path`, `declassify`,
typed sink calls, resource open/use/close and capability grant/authorization.
The source frontend lowers `if` and `while` to Security IR CFGs, tracks
implicit flow through branch conditions, and handles loops using the bounded
dataflow fixpoint. Same-module summaries are accepted only for transparent
one-parameter wrappers around trusted primitives whose declared source and
result security types match the exact transition.

Unknown calls, imports, match lowering, sanitized parameters without
call-site provenance, capability parameters without explicit grants and
unsupported constructs yield `UNKNOWN`.

## Tooling and evidence

- Python API: `verity.security.analyze_security_ir`
- Source API: `verity.security_lowering.analyze_source_security`
- CLI: `verity security-audit <file> [--source] [--policy policy.json]`
- Report schema: `verity-security-report/1.0`
- Statuses: `ANALYZED`, `FAILED`, `UNKNOWN`
- Reports include SHA-256 bindings for the exact source text (source mode)
  and canonical lowered Security IR. These hashes bind artifacts; they are
  not formal proof certificates or a canonical typed-IR proof.
- Policy roots: `trusted_sources`, `trusted_validators`,
  `parameterized_apis`, `declassifications`.
- Examples: `examples/security/web_input.vpy`,
  `examples/security/policy.json`, and
  `examples/security/untrusted-html.json`.

Adversarial regression coverage includes forged sanitizer/validator identities,
unbound trust assumptions, direct and implicit-flow leaks, SQL API registration,
path traversal and authorization, resource misuse/leaks, capability branch
joins, unsupported call summaries, malformed IR and policy-root tampering.

## Post-M4 expansion backlog

These are outside the accepted M4 profile and must remain unsupported/UNKNOWN
until implemented and independently tested:

1. Carry security labels as dedicated fields in canonical typed IR v0.3 and
   bind the analysis to the canonical typed-IR hash and source map.
2. Broaden source lowering to match statements, deserialization, project-wide
   imports, full database/filesystem APIs and general interprocedural call graphs.
3. Independently checked contracts for arbitrary user-defined sanitizer
   implementations, sources, sinks, secret flows, capabilities and resource
   ownership transitions.
4. Model exceptional exits, callbacks, aliasing, concurrency and hosted
   Python/native FFI boundaries.
5. Add project-level security diagnostics, SARIF output and agent-facing
   remediation tooling.

A clean result is valid only for the supported source/IR profile. It is not a
proof that arbitrary source code, generated Python, native code or dependencies
are secure.
