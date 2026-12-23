# M5 acceptance audit — Python interoperability

**Decision: M5 core is accepted for the documented interoperability profile.**
This is a bounded milestone acceptance, not a claim of full Python compatibility,
a sandbox, or proof of foreign implementation behavior.

## Acceptance matrix

| Requirement | Result | Evidence / boundary |
|---|---|---|
| Python module imports | PASS | Explicit source imports bind to caller-supplied manifests; aliases and module identities are checked. Import-time Python code executes and is an explicit trust boundary. |
| Python function calls | PASS | Qualified calls resolve only manifest-declared functions; positional arity and source argument types are checked. |
| Typed FFI | PASS (bounded) | Source compiler supports scalar Int, Bool, String calls. Runtime additionally checks Float, Bytes, Optional, List, Tuple, Dict, nominal Object, Callback, and Resource contracts. Unsupported source types fail closed. |
| External function contracts | PASS (runtime-enforced) | Bounded requires/ensures predicates, contract fingerprints, backend binding checks, exception normalization, and explicit assumption records. Runtime checks are not proofs. |
| Python object interoperability | PASS (runtime API) | Opaque nominal handles, allowlisted method contracts, nominal identity checks, resource adoption, and explicit resource ownership operations. Object method syntax is not part of the current source grammar. |
| Dependency specifications | PARTIAL | Direct constraints/markers and exact direct locks are implemented. `verity deps lock/verify` now resolves active transitive dependencies from the installed environment and hashes installed files; it does not resolve against package indexes, hash wheel/sdist artifacts, or install packages. |
| Runtime boundary checks | PASS | Argument/return checks, nested supported types, pre/postconditions, async dispatch, typed callback handles/scopes, resource borrow/consume/scopes, and redacted foreign exceptions. |
| Unverified external code treatment | PASS | Trust labels are caller assumptions; imported implementations remain UNVERIFIED; verification returns UNKNOWN when external implementations are referenced. |

## Required invariants

1. No Python implementation is promoted to VERIFIED by a manifest trust label.
2. No external postcondition is used as a proof axiom by the Verity verifier.
3. Generated Python remains UNVERIFIED.
4. Unsupported source-level interop types and constructs fail closed.
5. Runtime contract checks do not establish purity, total correctness, isolation,
   or implementation safety.
6. Importing a module can execute arbitrary import-time Python code. The current
   implementation is not a sandbox.

## Deferred expansion (not a blocker for this bounded M5 profile)

The following are intentionally outside the accepted M5 source/runtime profile
and remain explicit future work rather than silently supported behavior:

- Source-level object attribute/method syntax and typed lowering of method calls.
- Verity closures as Python callbacks and compiler-enforced callback lifetime analysis (runtime callback scopes exist).
- Source-level async/await and structured task semantics.
- Automatic resource cleanup and proof integration with Verity ownership.
- Package-index dependency resolution, wheel/sdist artifact hashes, and package installation (the installed-environment transitive lock is implemented; PEP 508 markers are evaluated).
- Source-level mapping of declared external exceptions into Result values.

These features require grammar, type-system, IR, verifier, and/or package
manager design beyond the current FFI boundary. They must not be inferred from
the existence of runtime helper APIs.

## Verification evidence

The CI run for commit `4d9ceecc4e181095d3899a310e505e4d803d96f7`
completed successfully on Python 3.11, 3.12, and 3.13, including the test and
format/lint steps:
https://github.com/EkanshGupta11/verity-lang/actions/runs/51152723318

This audit closes **M5 core** only. The deferred expansion list remains open;
it is not represented as implemented or completed.
