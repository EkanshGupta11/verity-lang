# M3 Proof Evidence Format (Design v0.1)

Status: partially implemented. The strict envelope, hash binding, CLI export,
Boolean-constant checker, exact Farkas checker, bounded linear-certificate
generation, solver emission for a supported integer-linear subset, and
evidence-reader checking of those certificates exist. The evidence reader also
reconstructs and validates non-null ownership traces against the bound typed IR.
Function-level CHECKED is available only for a restricted monomorphic,
restricted Int profile with local bindings, assignments, independently checked assertion obligations, assertion-only inequality branches, and one checked certificate per path/postcondition with comparison contracts. The evidence producer
reconstructs the linear VC from typed IR, emits an exact certificate, and the
reader independently reconstructs the same VC before accepting it. Other
function profiles remain UNKNOWN.

## 1. Purpose

M3 requires proof evidence that can be checked independently of Verity's proof-condition generator. A solver result alone is not a portable proof artifact: it records what one solver reported, not a derivation that a small independent checker can validate.

The format separates source and typed-IR identity, the verification profile and assumptions, generated verification conditions, solver-produced evidence, independently checkable proof objects, and the independent checker's result.

A report without independently checked proof objects MUST NOT be labelled INDEPENDENTLY_CHECKED. Existing VERIFIED statuses retain their current profile-specific meaning and MUST NOT be silently upgraded.

## 2. Trust model

The compiler, frontend, IR lowerer, weakest-precondition generator, SMT translator, solver, and proof-artifact writer are untrusted with respect to the independent checker. The checker is the trusted computing base for validating the proof object, together with its parser and the formally specified arithmetic and logic semantics.

The checker MUST NOT trust a compiler-provided completeness boolean, a solver status string such as unsat, source comments or claimed contracts, source-to-IR mappings without validating their hashes and schema, or a proof object's claimed theorem without reconstructing it.

The checker MAY trust only explicitly versioned axioms and logic rules in the selected proof profile. External functions, Python calls, native code, unsafe operations, and effects are not axioms by default.

## 3. Artifact envelope

The serialized representation is UTF-8 JSON. The top-level object has exactly these required fields: schema (literal verity-proof-evidence), schema_version, profile, logic, module, source, functions, assumptions, and producer.

Unknown fields MUST be rejected by a strict v0.1 reader. Canonical JSON uses UTF-8, sorted object keys, no insignificant whitespace, and no NaN or Infinity. Semantically unordered arrays MUST be normalized before serialization. Hashes are lowercase hexadecimal SHA-256.

## 4. Identity and reproducibility

Each module record contains module name, IR schema version, canonical serialized IR SHA-256, source SHA-256, and source encoding (currently UTF-8).

Each function record contains stable function identity, function name, signature digest, body digest, contract digest, and ordered verification conditions.

A digest mismatch MUST reject the artifact. A digest only establishes byte identity; it does not establish semantic correctness.

## 5. Verification-condition record

Each condition contains a stable condition ID derived from function identity, condition kind, source span, and canonical formula digest; condition kind; source span using one-based line and column coordinates; canonical formula in the proof-profile expression language; declared free symbols and their types; assumptions in scope; and expected conclusion.

The checker MUST independently validate that every free symbol is declared, well-typed, and in scope. It MUST reject duplicate IDs, dangling symbol references, malformed spans, unsupported operators, and unrecognized formula nodes.

## 6. Proof object profile

The initial independent checker profile is deliberately narrower than the compiler's full IR: quantifier-free linear integer arithmetic and Boolean logic; equality and disequality; addition and subtraction; multiplication only when at least one operand is a literal constant; comparisons; conjunction, disjunction, negation, and implication.

Nonlinear multiplication, division, modulo, uninterpreted functions, arrays, ADTs, quantifiers, effects, and external calls are unsupported in v0.1. Unsupported input returns UNKNOWN; it MUST NOT be simplified away or treated as a successful proof.

The proof object is a deterministic resolution/DAG certificate over a normalized propositional abstraction with arithmetic theory lemmas. Each inference node names a rule from the versioned rule table and references only earlier nodes. The checker reconstructs every resolvent and theory lemma and checks the final contradiction. Cycles, forward references, unknown rules, unbound variables, and unverified theory lemmas are rejected.

The exact arithmetic theory-lemma encoding and rule table are prerequisites for implementation. Until that companion specification exists, no artifact may claim independently checkable arithmetic proof evidence.

### 6.1 Implemented arithmetic certificate kernel (limited)

The independent module `verity.verification.proof_checker` checks the
`farkas-linear-rational-v1` certificate shape. A certificate supplies a
finite variable list, rational linear constraints of the form
`sum(coefficients * variables) <= bound`, and one non-negative rational
multiplier per constraint. The checker recomputes the weighted sum using
exact fractions and accepts only when every variable coefficient cancels and
the resulting bound is strictly negative, deriving the contradiction
`0 <= negative`.

This is a sound infeasibility certificate for the supplied rational linear
system. Consequently it is also sound for an integer system represented by
those same inequalities, but it is incomplete: many integer-infeasible
systems are rationally feasible and cannot be certified by this kernel.
The checker also exposes strict bounded JSON parsing (including duplicate-key
and non-standard numeric-constant rejection), canonical JSON serialization, and
a sealed record whose SHA-256 digest is recomputed before the arithmetic proof
is checked.
A separate canonical `verity-linear-vc` profile now represents a restricted
integer-linear verification condition using declared integer variables,
integer literals, addition, subtraction, integer-constant scaling, comparison
assumptions, and one comparison goal. The independent checker reconstructs
the exact inequalities for the assumptions plus the negated goal, validates
the condition digest, and requires the Farkas certificate to match those
reconstructed inequalities exactly. Negated equality and unsupported
expressions are rejected rather than approximated. A strict JSON entrypoint rejects duplicate keys, non-standard numeric
constants, invalid UTF-8, and oversized or excessively nested proof payloads.

A bounded exact Fourier-Motzkin generator can now construct such
certificates for rationally infeasible systems. It tracks non-negative
multipliers back to the original inequalities, enforces an intermediate-row
limit, and validates every generated certificate with the independent kernel.
It returns no certificate when elimination cannot derive a contradiction;
it is not an integer-arithmetic decision procedure.

The module also defines a versioned `verity-linear-obligation` payload and
bound Farkas proof record. The independent checker verifies that the certificate
uses exactly the obligation's variables and constraints, that both payload
digests are intact, and that the obligation carries the expected verification-
condition digest supplied by the caller. This prevents a certificate for one
linear system or condition identity from being silently substituted for another.

This is an important binding layer, not yet a complete source-to-proof chain.
The evidence-envelope reader now invokes this checker for a supplied
`linear-farkas-v1` obligation proof, verifies the canonical formula digest,
and validates the certificate against the independently reconstructed
inequalities. A successful arithmetic check deliberately leaves the overall
function result UNKNOWN: the checker does not yet independently derive the
linear VC from the bound Verity IR or reconstruct the WP condition. That
source/IR-to-VC translation remains a trusted producer boundary, and the Z3
adapter does not yet emit this proof profile. No solver result is upgraded to
function-level independently CHECKED by this implementation.

## 7. Status model

The checker returns CHECKED only for the currently implemented trivial profile: a function with no preconditions, postconditions, or declared effects and exactly one return of a well-typed Int/Bool literal, where every exported obligation has a valid Boolean-constant-true proof object. The checker verifies the bound IR, signature/body/contract digests, formula digest, and the trivial function shape. REJECTED means malformed evidence, digest mismatch, or invalid proof object. UNKNOWN means any nontrivial function, missing proof object, unsupported logic/profile, resource limit, or checker inability to decide validity.

At module level, CHECKED is permitted only when every required condition has a CHECKED proof and all declarations and contracts pass structural validation. A missing condition, missing body, omitted function, unsupported construct, or untrusted external assumption prevents CHECKED.

These statuses are distinct from existing solver report statuses VERIFIED, FAILED, and UNKNOWN. Solver UNSAT is not equivalent to CHECKED.

## 8. Resource limits and hostile input

The checker MUST impose configurable limits on input bytes, nesting depth, node count, integer literal size, proof steps, and total checking time. Limits are reported as UNKNOWN, not REJECTED, unless the input is independently shown malformed. Parsing must not execute code or import project modules.

## 9. Required negative tests

Tests must reject or return UNKNOWN for modified source, IR, signature, body, contract, or condition digests; omitted and duplicated conditions; undeclared free symbols or type-confused symbols; a false theorem with fabricated solver UNSAT status; malformed, cyclic, forward-referencing, or unknown-rule proof DAGs; invalid arithmetic theory lemmas; unsupported operations hidden beneath supported expressions; truncated JSON, duplicate object keys, excessive nesting, and resource exhaustion; and proofs valid only after silently assuming external function behavior.

Positive tests must include independently generated certificates and metamorphic checks for canonical serialization and equivalent formulas.

## 10. Implementation gates

Implementation is not complete until there is a normative proof-expression grammar and arithmetic theory-lemma encoding; a standalone checker package with no dependency on the compiler or Z3; support for nontrivial Boolean and arithmetic certificates; strict parsing, canonicalization, hashing, and resource limits; positive and adversarial negative tests; cross-version reproducibility tests; CI fixtures; and documentation of the checker trusted computing base and every trusted axiom. The current Boolean-constant checker is deliberately not a general proof checker.

Until then, M3 independent proof evidence remains PARTIAL; solver VERIFIED is not equivalent to independent CHECKED.