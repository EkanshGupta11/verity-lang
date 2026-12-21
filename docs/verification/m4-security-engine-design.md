# M4 Security Verification Engine — Design v0.1

Status: Security IR v1 restricted implementation exists. The engine is implemented behind an explicit JSON IR boundary; frontend lowering, first-class security types, interprocedural summaries and broader runtime/FFI semantics remain gated follow-up integration work. See m4-security-engine.md for the implemented profile and its fail-closed boundaries.

## Goal

M4 adds dedicated security semantics to ordinary type and contract verification. It must model how data enters a program, how trust changes, how sensitive values flow, and whether dangerous operations are authorized and correctly constrained.

## Security type vocabulary

- `Untrusted[T]`: data originating outside the current trust domain.
- `Validated[T, P]`: data for which predicate P has been established by a named validator.
- `Trusted[T, D]`: data accepted within trust domain D under an explicit policy.
- `Secret[T, C]`: sensitive data classified under category C.
- `Sanitized[T, S]`: data transformed by sanitizer S for a specific sink class; sanitization is not universal.
- `Capability[R]`: authority to perform resource/action R, passed explicitly rather than inferred from ambient access.

Trust conversion must require a checked validator or explicit trusted assumption. Casts, deserialization, string formatting, and Python interop must never silently erase taint.

## Analyses

1. **Taint propagation:** sources, transformations, assignments, returns, containers, closures, and interprocedural calls.
2. **Trust-boundary typing:** explicit source, validation, declassification, and sink transitions.
3. **Information flow:** secret-to-public flow rules, approved declassification, and path-sensitive control/data dependencies.
4. **Sanitizer validation:** sanitizer contracts are sink-specific, context-specific, and invalidated by transformations that break their guarantees.
5. **Resource lifecycle:** file/socket/process/lock/transaction handles, use-after-close, leaks, double-close, and exceptional exits.
6. **Path and command safety:** canonical path constraints, directory capabilities, shell argument separation, and injection-resistant APIs.
7. **Database safety:** parameterized query APIs and taint-aware query construction; raw SQL remains explicitly unsafe.
8. **Authorization:** capability checks, principal/resource/action relations, and policy-preserving call contracts.

## Interprocedural contract

Function summaries must expose sources, sinks, sanitizer effects, secret flows, capability requirements, and resource ownership transitions. A caller may consume a summary only when the callee's summary is validated under the same security profile. External Python/native functions default to UNKNOWN unless their boundary declarations are explicitly trusted.

## Soundness and status

Each analysis has an explicit supported subset and conservative join. If aliasing, reflection, dynamic dispatch, concurrency, native code, or Python behavior cannot be modeled, the affected result is UNKNOWN. A clean scan is not proof that a program is secure. Security reports distinguish proven properties, violated properties, assumptions, and unanalysed paths.

## Required adversarial tests

Tests must cover taint through aliases and containers, branch joins, loops, exceptions, callbacks, nested calls, deserialization, encoding/decoding, sanitizer misuse across sink contexts, secret leakage through control flow, declassification scope, resource leaks on early returns, capability forgery, path traversal, shell injection, SQL injection, and untrusted FFI. Negative tests must ensure unsupported constructs never yield VERIFIED.

## Implementation gates

The M3 restricted verification foundation is now accepted, and the standalone Security IR v1 source-to-sink core has been implemented with adversarial regression evidence. The remaining gates apply to full language integration: first-class security types, canonical typed-IR binding, frontend lowering, interprocedural summaries, and normative Python/native/exception/resource boundaries. Continue to add analyses only with independent regression evidence; unsupported behavior remains UNKNOWN.