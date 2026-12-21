# M3 acceptance reassessment

Date: 2026-12-21

Status: **OPEN — do not start M4**

This is an implementation-based reassessment of the ordered M3 work. A feature
is not accepted merely because a design document, data structure, or prototype
exists. Acceptance requires a bound source/IR path, conservative behavior for
unsupported cases, adversarial regression tests, and green CI.

## Stage-by-stage assessment

| Stage | Implemented evidence | Remaining acceptance gap | Status |
|---|---|---|---|
| 1. Independent proof checker | Exact Farkas checker, bounded Fourier–Motzkin certificate generation, canonical linear VC format, and independent bound-IR reconstruction for a restricted Int profile: straight-line bindings/assignments, conjunctive preconditions/postconditions, independently proved assertions, assertion-only inequality branches, bounded path expansion, restricted acyclic pure-Int call inlining for direct-return callees with result-determining postconditions, and one certificate per path/postcondition | Integrate the new pure-call inliner with the proof producer/evidence consumer so caller and callee obligations are jointly accepted; then broaden beyond direct-return callees to call preconditions, general mutable control flow, ADTs, effects, and broader arithmetic. | **PARTIAL — BLOCKING** |
| 2. Modular verification | Executable pure/effectful scalar call composition; restricted result-determined calls in contracts/invariants; verified nested specification-call composition in both callee preconditions and postconditions | General compositional specification calls beyond the result-determined pure subset, richer result definitions, sound behavior for all supported effects and generic call shapes; preserve UNKNOWN outside the proven subset. | **PARTIAL — BLOCKING** |
| 3. Ownership-state semantics | Independent transition kernel; IR-derived extractor; hash-bound evidence traces; verifier ownership obligation; branch/loop/match lexical scopes; top-level and nested branch ownership-phi reconstruction; scoped match-arm move tracking | Integrate ownership state into WP/SMT state predicates; complete all borrow/move/assignment/control-flow cases; validate every trace transition independently, including exceptional/early-return paths. | **PARTIAL — BLOCKING** |
| 4. Recursive functions and mutually recursive ADTs | Z3 mutually recursive ADT groups; structural induction for monomorphic and generic recursive function SCCs over one finite recursive ADT family when a concrete specialization exists; recursive calls preserve type parameters and pass pattern-bound recursive fields | More than one recursive parameter, explicit well-founded measures for non-ADT recursion, mutually recursive generic SCCs with differing type-parameter mappings, richer nested recursion patterns, and adversarial termination tests. | **PARTIAL — BLOCKING** |
| 5. Generated-Python translation validation | Independent Python AST comparison for pure straight-line and conditional functions with bindings, assignments, assertions, verifier-only pre/postcondition checks, and runtime cell initialization/read/set checks; CLI validate-python with stable JSON metadata | Validate calls, ADTs, effects, ownership operations, loops/matches, complete runtime helper behavior, and module-level behavior. | **PARTIAL — BLOCKING** |
| 6. Adversarial soundness and agent tooling | Certificate tamper tests, IR-bound evidence formula checks, nested ownership-phi tamper tests, non-structural-recursion rejection, generic recursion tests, generated-code/runtime-helper tamper tests, capability JSON, and validate-python JSON | Property-based/fuzz testing and systematic mutation testing across every IR/proof/evidence boundary, broader cross-version differential tests, stable JSON diagnostics for every agent-facing command, and project-level agent workflows. | **PARTIAL — BLOCKING** |
| 7. Acceptance reassessment | This document records the current implementation and gaps | Reassess after stages 1–6 close; require all acceptance tests and CI to pass before M3 closure. | **PERFORMED — M3 NOT ACCEPTED** |

## M3 closure gate

M3 may be closed only when all of the following are true:

1. For every advertised proof profile, the independent checker reconstructs the
   VC from bound typed IR, function contracts, and call summaries; it does not
   trust solver-provided formulas as the source of truth. The current restricted Int profile (including assertion-only inequality
   branches) is the first accepted subset.
2. Modular calls are compositional for every advertised supported call shape.
   Unsupported calls and effects remain UNKNOWN.
3. Ownership proof events are reconstructed from typed IR and ownership-state
   transitions are composed with value-state verification conditions. Scope,
   branch, loop, match, return, and borrow lifetimes have explicit checked rules.
4. Recursive verification has a sound induction/termination rule for every
   accepted recursive component. No recursion is accepted merely because a
   call is present in a verified-callee set.
5. Generated Python is independently validated against the bound IR for every
   advertised translation profile. Any unsupported generated construct yields
   UNKNOWN.
6. Adversarial tests demonstrate rejection of forged IR, forged certificates,
   mismatched proof formulas, invalid ownership traces, invalid recursion
   descent, and modified generated Python.
7. The complete supported test suite and Ruff checks pass on Python 3.11, 3.12,
   and 3.13. The final acceptance audit is committed.

## Ordered next work

The next work must continue at Stage 1, not skip ahead:

1. Expand independent WP/VC reconstruction beyond the now-implemented
   restricted Int proof profile with local bindings, assignments, assertions,
   and assertion-only inequality branches.
2. Expand modular specification-call composition while preserving fail-closed
   behavior.
3. Finish ownership-state/WP integration and close nested control-flow cases.
4. Extend recursive verification beyond the newly supported position-preserving
   multi-parameter structural descent subset, including explicit well-founded
   measures for non-ADT recursion and broader generic SCC type mappings.
5. Expand generated-Python translation validation to contracts, calls, control
   flow, ADTs, and ownership runtime operations.
6. Complete adversarial testing and agent-facing diagnostics.
7. Repeat this acceptance audit. Only then may M3 be closed and M4 begin.

## Explicit non-claims

- A checked Farkas certificate is not, by itself, a proof that the source
  function satisfies its contract.
- The structural recursion checker accepts only finite recursive ADT descent. Its
  multi-parameter rule requires corresponding-position descent for every recursive
  parameter; it is not a general termination prover.
- The restricted straight-line Python validator does not establish correctness
  of arbitrary generated Python or external Python packages.
- The ownership kernel is not yet a unified ownership-aware WP/SMT theorem.
- Verity does not yet provide arbitrary AI/ML, cybersecurity, native, bare-metal,
  or operating-system project verification.
