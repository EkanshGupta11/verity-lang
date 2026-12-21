# Modular Pure-Call Verification — M3 Design

Status: partially implemented. The restricted modular-call rules below are
implemented and tested for supported v0.3 call sites, including nested calls
inside callee preconditions and postconditions. Unsupported contexts,
recursive components, and incomplete callee proofs remain `UNKNOWN`.

## Scope of the first call profile

The first modular-call slice is deliberately restricted to calls that are:

- statically resolved to a function identity in the same typed IR v0.3 module;
- either monomorphic or specialized at a concrete monomorphic generic call site;
- pure (the callee and call expression have no effects or ownership operations);
- over the existing SMT-supported `Int` and `Bool` types;
- part of an acyclic call graph;
- backed by a callee body whose own proof result is `VERIFIED`.

External functions, missing bodies, recursive strongly connected components,
effectful specification calls, and calls whose callee proof is `FAILED` or
`UNKNOWN` remain unsupported. Scalar by-value Int/Bool effectful calls have a
separate narrow executable-call profile; it does not extend to specifications. A source-level contract is not trusted merely
because it exists: the callee implementation must be verified against it.

## Contract rule

For a callee with parameter identities `p_1 ... p_n`, result placeholder
`r_f`, precondition `P_f`, and postcondition `Q_f`, a call
`f(a_1, ... a_n)` introduces a fresh symbolic result `r_call`.

Capture-free identity substitution produces:

```text
P_call = P_f[p_1 := a_1, ..., p_n := a_n]
Q_call = Q_f[p_1 := a_1, ..., p_n := a_n, r_f := r_call]
```

The call-site rule is:

```text
D(arguments)
AND D(P_call)
AND P_call
AND (D(Q_call) AND Q_call => continuation[r_call])
```

The implication is essential. The postcondition constrains every possible
normal result; the verifier must not choose a convenient result or assume a
stronger property than the callee contract guarantees. The caller must prove
the callee precondition. The callee's independently discharged contract
establishes the postcondition for every normal return.

The callee proof is partial correctness. A non-terminating call does not
produce a normal return and therefore cannot falsify the caller's partial
correctness claim. Exceptions and effectful behavior are outside this slice.

## Calls in function contracts and loop invariants

Calls in `requires`/`ensures` clauses and loop invariants are supported only
when the verified callee's postconditions contain one unambiguous equality
that determines the call result, such as `result == true` or
`result == value > 0`. The verifier substitutes that expression for the
fresh result placeholder before constructing the caller's specification.
This prevents verifier-local call-result symbols from escaping into the
caller's public contract or persisting incorrectly across loop iterations.

The callee's preconditions remain explicit obligations/requirements, and its
other postconditions remain assumptions only after those preconditions are
satisfied. Calls in loop invariants are modeled again through the invariant WP
at loop entry and preservation. Effectful calls remain unsupported in specification contexts. Nested calls
inside a callee's own specification are now recursively prepared when each
nested callee has already been verified and each call result is determined by
one unambiguous direct equality. Every nested layer must satisfy the same
precondition and result-determination checks. An unresolved call or a result
that is not uniquely determined by a direct result equality remains UNKNOWN. These restrictions are intentional
soundness boundaries, not general support for arbitrary calls in contracts.

## Evaluation order and freshness

Arguments are evaluated left-to-right according to Verity's expression
semantics. Nested calls are processed in evaluation order. Every call
occurrence receives a distinct, deterministic verifier-local result identity;
it must never alias a source `SymbolId`, another call result, or a result
placeholder from another function.

The WP builder must preserve source spans for call precondition and
postcondition obligations. Fresh identities must be allocated independently
of source spelling and remain stable for a fixed typed IR input and verifier
version.

## Module proof order

1. Validate the complete typed IR module before proof generation.
2. Build a call graph from resolved `FunctionId` references.
3. Compute strongly connected components. Recursive components are
   unsupported in the initial slice; do not use a recursive contract as an
   axiom.
4. Verify callees before callers in reverse topological order.
5. A caller may consume a callee contract only when that callee's complete
   report is `VERIFIED`.
6. If any required callee is `FAILED`, the caller cannot be reported
   `VERIFIED`; if it is `UNKNOWN`, the caller remains `UNKNOWN`.
7. Module status remains fail-closed and reports the underlying callee
   dependency that prevented a proof.

A failed callee's counterexample remains attached to the callee report. It
must not be misreported as a caller counterexample.

## Soundness regression requirements

Before enabling `VERIFIED` for calls, tests must demonstrate:

- a valid helper contract is used to prove a caller postcondition;
- a caller violating the helper precondition is `FAILED`;
- a weak helper postcondition cannot prove a stronger caller claim;
- an unverified or false helper contract cannot be consumed as an axiom;
- two calls with different arguments use distinct result symbols;
- nested calls preserve left-to-right substitution and source locations;
- direct and mutual recursion remain `UNKNOWN`;
- unresolved generic instantiations, effectful calls outside the narrow
  scalar profile, external calls, and unsupported-theory calls remain
  `UNKNOWN`; concrete monomorphic generic specializations are supported;
- malformed call identities and mismatched signatures are rejected by IR
  validation before proof generation;
- solver timeout, `unknown`, and adapter failure never become `VERIFIED`.

No implementation may mark a caller complete merely because its callee has a
contract. The proof dependency and all call-site obligations are part of the
trusted verification boundary.
