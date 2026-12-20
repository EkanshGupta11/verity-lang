# Verification Model v0.1 — Specification and Partial Implementation

This document defines Verity's initial proof fragment. Structural IR
validation, identity-based expression substitution, definedness-aware
weakest-precondition generation, a restricted Z3 adapter, counterexample
extraction, and function-level `VERIFIED` / `FAILED` / `UNKNOWN` reporting
are implemented for the restricted Int/Bool typed executable IR v0.3 profile.
The legacy v0.2 proof path remains a compatibility profile. Proof certificates
and independent proof checking are not implemented; generated Python
continues to be marked `UNVERIFIED`.

The design is deliberately smaller than general-purpose program verification.
Unsupported theories and incomplete WP fragments remain `UNKNOWN`, never
successful proofs.

## 1. Verification claim

The first verifier will target **partial functional correctness** of a
restricted, sequential Verity function:

- if execution starts in a state satisfying the function's preconditions;
- and execution follows the defined core-language semantics;
- then every normally returning execution satisfies every postcondition;
- and no modeled expression-definedness check fails along that execution.

This claim does **not** prove termination, resource bounds, absence of
operating-system failures, correctness of Python dependencies, or security
properties outside the modeled fragment.

A function that can loop forever may still satisfy a partial-correctness
proof. Termination requires a separate ranking-function discipline and is
explicitly out of scope for this first proof fragment.

## 2. Mathematical domains and expression definedness

The initial proof theory uses:

- `Int`: mathematical integers (`Z`), with no machine overflow;
- `Bool`: classical true/false values.

The Python backend's arbitrary-precision integers match the intended integer
range, but that alone does not validate the complete source-to-Python
translation.

Strings remain statically type-checked but are outside the first SMT proof
profile. A function whose proof depends on string operations must receive
`UNKNOWN`/unsupported-theory status, never a successful proof.

Expressions are pure in v0.1: there are no calls, assignments, I/O, or other
effects inside expressions.

Every expression has a definedness predicate `D(e)`:

- literals and resolved variables are defined;
- unary and ordinary binary operators require their operands to be defined;
- eager arithmetic and comparison expressions require both operands to be
  defined;
- `a and b` requires `D(a)` and `a => D(b)`, matching Python short-circuit
  evaluation;
- `a or b` requires `D(a)` and `not a => D(b)`;
- `a // b` and `a % b` additionally require `b != 0` whenever the operator
  is evaluated.

Contract and invariant formulas are not assumed total merely because they type
check. Their definedness is included in the corresponding proof obligations.

Floor division and modulo use mathematical floor semantics, matching Python's
integer `//` and `%` behavior for negative operands. The SMT adapter must
encode this explicitly because SMT integer division/remainder conventions do
not in general match Python's negative-operand behavior. Division by zero is
an exceptional execution, not an arbitrary mathematical value. The verifier
must prove its absence for the supported proof claim.

## 3. Function contracts

Let `P` be the conjunction of all `requires` clauses. With no preconditions,
`P = true`.

Let `Q` be the conjunction of all `ensures` clauses. With no postconditions,
`Q = true`.

The special identifier `result` in an `ensures` clause denotes the value
returned by that particular normal return. It is not a mutable program
variable. It is unavailable in `requires`.

The function-level obligations are:

```text
true  =>  D(P)
P     =>  wp(function_body, Q)
```

The first obligation ensures that the caller can evaluate the precondition
itself for every input state. The second proves the body under that
precondition. A function with multiple return sites must establish the
postcondition at every site. If a function has no postconditions, `Q = true`.

## 4. Weakest-precondition rules

The following rules describe the intended core. `Q[x := e]` means capture-free
substitution of expression `e` for the binding identity `x` in `Q`.
Substitution is over resolved binding identities, not source spelling.

### Return

```text
wp(return e, Q) = D(e) AND D(Q[result := e]) AND Q[result := e]
```

### Assignment

For a mutable binding `x`:

```text
wp(x = e, Q) = D(e) AND Q[x := e]
```

### Initialized declaration

A `let` or `var` declaration introduces a fresh lexical binding identity
`x_new`. Its initializer is evaluated before the new binding is introduced:

```text
wp(let/var x = e, Q) = D(e) AND Q[x_new := e]
```

This rule depends on unique binding identities. Textual variable names are not
sufficient because the language currently permits lexical shadowing.

### Assertion

```text
wp(assert a, Q) = D(a) AND a AND Q
```

### Conditional

For `if c: T else: E` (an absent `else` is an empty statement sequence):

```text
wp(if c then T else E, Q) =
    D(c)
    AND (c  => wp(T, Q))
    AND (not c => wp(E, Q))
```

### Sequential composition

```text
wp(S1; S2, Q) = wp(S1, wp(S2, Q))
```

The implementation must preserve source locations for every generated
obligation so counterexamples and diagnostics can point back to `.vpy` code.

## 5. Loops and invariants

A loop is not verified by unrolling it a fixed number of times. For:

```text
while c:
    invariant I
    body
```

the verifier generates these obligations:

1. **Initiation:** the pre-loop state establishes a well-defined invariant.
   `P_loop => D(I) AND I`
2. **Guard definedness:** evaluating the loop condition is defined whenever
   the invariant holds. `D(I) AND I => D(c)`
3. **Preservation:** one body execution from an invariant state with a true
   guard re-establishes a well-defined invariant.
   `D(I) AND I AND c => wp(body, D(I) AND I)`
4. **Exit:** an invariant state with a false guard establishes the
   continuation's required condition.
   `D(I) AND I AND not c => Q`

For multiple invariant clauses, `I` is their conjunction. Nested loops add
their own obligations under the path conditions established by the enclosing
proof. A loop without an invariant is not guessed or silently unrolled: its
proof result is `UNKNOWN`/unsupported for this fragment.

The implementation emits guard-definedness, preservation, and exit VCs. The
invariant initiation condition is carried by the enclosing function-contract
WP, so the statements preceding the loop must establish the invariant. A loop
without an invariant is marked incomplete. A return inside a loop body is
currently outside the supported control-flow fragment and also marks the WP
result incomplete.

These obligations establish partial correctness, not loop termination.

## 6. Binding identity is a prerequisite

Typed executable IR v0.3 assigns a `SymbolId` to each parameter and local
declaration. Every variable reference and assignment carries that identity;
source spelling is retained for diagnostics and readable IR output. IDs are
deterministically allocated in source traversal order and are unique within a
lowered module. They are not persistent identifiers across source edits or
compiler revisions.

The postcondition pseudo-variable `result` is represented by a distinct
`IRResult` node rather than a source-name lookup. This prevents it from
aliasing a parameter or local that happens to have the same spelling.

The v0.3 representation is the prerequisite for capture-free substitution
over binding identities. Before WP generation, the verifier must still
validate the symbol table, ensure every reference resolves to the declared
identity, and preserve lexical scope and source locations. The IR revision
removes the name-aliasing obstacle; it does not itself constitute a proof
engine or establish verifier soundness.

The initial generator emits source-located formulas for the supported subset.
It explicitly adds non-zero predicates for floor division and modulo. String
theory is marked unsupported. Formula generation is not a proof and must not
be reported as `VERIFIED`.

## 7. Solver profile and verdicts

The implemented v0.3 SMT adapter supports only explicitly encoded `Int` and
`Bool` expressions and formulas. It does not silently coerce unsupported
strings, ADTs, calls, effects, or ownership state into uninterpreted values.
Unsupported constructs and theories make the function `UNKNOWN`.

Each obligation is a proof query: ask whether its negation is satisfiable.

- `unsat`: that obligation is discharged and reported `VERIFIED`;
- `sat`: retain a stable, symbol-identified model as a counterexample and
  report `FAILED`;
- `unknown`, timeout, resource exhaustion, or solver error: report
  `UNKNOWN`;
- unsupported syntax, type, or theory: report `UNKNOWN` with a diagnostic.

The adapter encodes Python floor-division and modulo semantics over SMT
integers, including negative operands. It treats solver division as a total
SMT operation only inside a VC that separately proves the source divisor is
nonzero; this prevents the solver's zero-divisor convention from becoming a
source-language guarantee.

Reports include source spans, counterexamples, the proof-profile identifier,
Z3 version, and configured timeout. A missing optional Z3 installation also
produces `UNKNOWN`.

Function-level verdicts:

- `VERIFIED`: every generated obligation is discharged and the supported
  proof profile is complete for the function;
- `FAILED`: at least one obligation has a satisfiable counterexample;
- `UNKNOWN`: an obligation could not be decided or the proof profile is
  incomplete;
- `UNVERIFIED`: no proof was requested or no verifier result is available.

A solver's `unknown` is never a proof. An empty obligation list is not
automatically a proof; the verifier must first establish that the function
belongs to the supported fragment and that all required obligations were
generated.

## 8. Source proof versus executable assurance

A `VERIFIED` result initially means that the function's typed-IR behavior
satisfies its contracts under this document's semantics and stated
assumptions. It does **not** prove that generated Python behaves identically.

The Python backend manifest must continue to say `UNVERIFIED` until Verity
has translation validation or a verified backend connecting the source/IR
semantics to CPython execution. Runtime contract checks are useful diagnostics,
not proof evidence.

The trusted computing base for the first verifier includes symbol resolution,
typed-IR construction, VC generation, SMT encoding, the solver and its
version, and the semantics specified here. Proof artifacts should record
these versions and assumptions. An independent proof checker is a later
assurance goal.

## 9. Explicitly excluded from v0.1 proof profile

- function calls, recursion, imports, and external Python functions;
- string-theory proofs;
- exceptions other than modeled division/modulo definedness;
- heap objects, aliasing, mutable collections, and object invariants;
- concurrency, async execution, and inter-process behavior;
- termination and resource bounds;
- taint, information-flow, and other security properties;
- proof of the generated Python translation.

The next M3 call-verification design is specified in [Modular Pure-Call Verification](../verification/modular-pure-call-verification.md). Its rules are design constraints only; calls remain outside the implemented proof profile until the implementation and regression gates pass.

These are future language/verifier milestones, not implicit guarantees.
