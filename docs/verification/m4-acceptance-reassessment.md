# M4 Security Engine — Acceptance Reassessment

Date: 2026-12-21

Status: **M4 ACCEPTED — RESTRICTED SECURITY IR AND BOUNDED SOURCE FRONTEND CLOSED**

The M4 engine now has an executable, fail-closed Security IR v1 profile, invariant source-level security types, a bounded .vpy lowering frontend with explicit security intrinsics and CFG construction, narrowly verified interprocedural sanitizer/validator/declassification wrappers, a Python API, stable hash-bound JSON reports, a CLI command, policy-root semantics and adversarial regression tests. This closes the advertised restricted M4 profile. It does not claim that arbitrary .vpy, generated Python, native code or third-party dependencies have been security-verified.

## Feature acceptance

| Required feature | Implemented profile | Boundary |
|---|---|---|
| Taint analysis | Untrusted sources; assignment/transform propagation; CFG joins | Interprocedural summaries, heap aliasing, closures, dynamic dispatch and arbitrary Python remain UNKNOWN/not lowered |
| Trust-boundary types | Invariant Untrusted[T] and Trusted[T, Domain] source types; exact trusted source origin/domain policy; predicate-bound validators | Trust upgrades require policy-bound validator evidence; dynamic trust domains remain unsupported |
| Information flow | Separate secret labels; direct data flow and explicit CFG condition-edge control dependencies lowered from supported if/while; public/network sink checks | Conservative control-label joins may overtaint; exceptions, callbacks, concurrency and proof-producing declassification are not modeled |
| Sanitizer verification | Closed built-in sanitizer identities for HTML text, URL component and shell argument contexts; structurally verified one-parameter wrappers | Arbitrary sanitizer implementations, multi-parameter wrappers and complex helper bodies remain unsupported |
| Sink analysis | HTML, URL, shell, SQL, path, exec, public and network sinks | Only explicit Security IR sink operations are analyzed |
| Path safety | Source and IR checks require policy-bound containment validator, directory capability/action, canonical relative path metadata; rejects traversal | Dynamic filesystem resolution, symlinks, races, platform-specific paths and ambient filesystem semantics remain unsupported |
| SQL safety | Requires API name registered in trusted parameterized_apis policy root | Frontend lowering must prove the registered API really binds parameters; raw SQL APIs remain unsafe |
| Resource analysis | CFG open/use/close state, branch joins, loop fixpoints, use-after-close, double-close and exit leaks; Capability[Resource] type | Aliasing, exception unwinding, RAII/destructors, async cancellation and concurrent ownership remain unsupported |
| Secret handling | Secret categories propagate separately from taint; policy-gated declassification; public and unapproved network leak findings | Cryptographic erasure, side channels and host memory disclosure are not modeled |
| Permission models | Capability[Resource] type plus explicit capability grants and action checks; capability intersection at CFG joins | Dynamic principals, delegation, revocation, OS ACLs and distributed authorization are not modeled |

## Tooling and evidence

- API: `verity.security.analyze_security_ir`
- CLI: `verity security-audit <security-ir.json>`
- Output schema: `verity-security-report/1.0`
- Statuses: `ANALYZED`, `FAILED`, `UNKNOWN`. ANALYZED is not a universal secure verdict.
- Invalid schema, unsupported operations and bounded dataflow non-convergence
  do not produce a clean report.
- Policy roots are explicit inputs: trusted_sources, trusted_validators,
  parameterized_apis and declassifications.
- Example: `examples/security/untrusted-html.json`.
- Adversarial tests cover propagation, sanitizer context, forged validators,
  unbound trust assumptions, direct and control-flow secret leakage,
  declassification, SQL, path traversal/authorization, resource misuse/leaks,
  capability branch joins and malformed IR.

## Source-level integration delivered\n\nThe frontend now recognizes invariant security generic types and rejects ordinary assignment/return flows that would forge trust, sanitizer context, secret erasure or capability widening. A bounded `security-audit --source` lowering path maps explicit parameter labels and a closed set of security intrinsics into Security IR. Tests cover taint-to-sink flow, contextual sanitization, registered SQL APIs, path validation and capabilities, secret leaks, resource lifecycles, forged sanitized annotations, unknown calls and unsupported control flow. This closes the first source-integration slice, not arbitrary source analysis.\n\n## Remaining integration gates

M4 is not fully integrated into the Verity language until all of the following
are completed:

1. Carry security labels as dedicated fields in canonical typed IR v0.3, rather than relying only on generic wrapper types.
2. Lower source-level external inputs, deserialization, validators, sanitizer
   calls, SQL APIs, filesystem operations, resources, secrets and capabilities
   into Security IR automatically.
3. Bind Security IR to the canonical typed IR hash and source map; prevent
   callers from asserting trusted sanitizer/API identities outside the
   verified lowering boundary.
4. Add interprocedural summaries and independently checked contracts for
   sources, sinks, sanitizer effects, secret flows, capability requirements
   and resource ownership transitions.
5. Model exceptional exits, callbacks, aliasing and hosted Python/native FFI
   boundaries conservatively.
6. Add project-level security diagnostics and agent-facing explain/fix output.

Until those gates close, the engine must only claim analysis of the supplied
Security IR profile. No clean result may be promoted to a proof that arbitrary
source code is secure.
