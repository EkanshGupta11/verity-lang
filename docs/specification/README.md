# Verity Language Specification

**Version:** 0.1-draft  
**Status:** design baseline; subject to revision  
**Source extension:** `.vpy`

This document defines the initial design constraints for Verity. It is a language specification draft, not evidence that the compiler or verifier already implements these rules.

## 1. Goals

Verity is a new, indentation-sensitive, statically checked language targeting the CPython ecosystem. Its objectives are:

1. General-purpose, modular formal specification of program behavior.
2. Security-oriented types, effects, and information-flow properties.
3. Explicit boundaries around dynamic Python code and external dependencies.
4. A compiler pipeline that separates parsing, semantic analysis, verification, and code generation.
5. Sound status reporting relative to a documented formal model and trusted computing base.

## 2. Initial execution and trust model

The initial backend is CPython. Generated Python is an execution artifact, not a proof of compiler correctness. Until translation validation or a verified backend exists, a proof about Verity's intermediate representation does not by itself prove that generated Python preserves that proof.

The trusted computing base initially includes:
- the Verity front end and semantic analyzer;
- the intermediate-representation and verification-condition generators;
- the SMT solver and its integration;
- the Python code generator and CPython runtime for execution claims;
- explicitly trusted external specifications and runtime primitives.

The project must document these assumptions in every verification report.

## 3. Source model

A source file has the `.vpy` extension. A module consists of a module declaration, imports, type declarations, and function declarations. The initial grammar is specified in [grammar.ebnf](grammar.ebnf).

The language uses significant indentation. Tabs are rejected in indentation; spaces are required. Newlines terminate simple statements. Parenthesized expressions may span lines in later grammar revisions.

## 4. Core declarations

### 4.1 Modules and functions

```verity
module arithmetic

fn add(a: Int, b: Int) -> Int:
    return a + b
```

A function has typed parameters and an explicit return type. The initial core supports `Int`, `Bool`, and `String`. Additional types are introduced only with specified semantics.

### 4.2 Bindings and mutability

- `let name: Type = expression` declares an immutable local.
- `var name: Type = expression` declares a mutable local.
- Assignment to a `let` binding is a static error.
- Assignment to a `var` binding is permitted only when the assigned expression is type-compatible.

### 4.3 Contracts

Contracts are function clauses:
- `requires expression` declares a precondition.
- `ensures expression` declares a postcondition.
- In an `ensures` clause, `result` denotes the normal return value.
- Contract expressions are pure and side-effect free.
- Contract expressions must have type `Bool`.

For a function with precondition P, body C, and postcondition Q, the initial partial-correctness obligation is: for all states satisfying P, if C terminates normally, Q holds in the resulting state. Termination is a separate property and is not implied by partial correctness.

Contracts are specifications, not automatically established facts. They become verified only when all required proof obligations are discharged under the declared assumptions.

### 4.4 Assertions and invariants

- `assert expression` introduces a proof obligation at that program point.
- `invariant expression` is permitted only in a loop body and must be established before the first iteration and preserved by each iteration.
- Loop termination is not assumed; a termination proof requires a well-founded ranking function and will be introduced in a later specification revision.

## 5. Type-system baseline

The initial core uses nominal primitive types:
- `Int`: mathematical integers in the verification model; backend representation and overflow behavior must be made explicit before machine-bounded integers are introduced.
- `Bool`: logical truth values.
- `String`: immutable Unicode text.

No implicit coercions are permitted in the core. The v0.1 implementation requires explicit types for parameters and local bindings; local type inference is deferred.

Future types such as `Bytes`, `Path`, `List[T]`, `Option[T]`, `Result[T, E]`, refinement types, and taint-qualified values require separate normative definitions.

## 6. Expression and evaluation semantics

Expressions are side-effect free in the initial core. Evaluation is left-to-right. Integer arithmetic uses mathematical-integer semantics in the verifier. The compiler must not silently map these semantics to an incompatible bounded representation.

The initial expression subset is integer, Boolean, and string literals; identifiers; unary negation/not; addition, subtraction, multiplication, floor division (`//`), modulo (`%`); comparisons; equality; and Boolean conjunction/disjunction. Division-by-zero behavior must be specified before executable code generation. Function calls, collection literals, and attribute access remain excluded.

## 7. Verification statuses

Every obligation receives exactly one status:
- `VERIFIED`: the obligation was established by the configured proof process under recorded assumptions.
- `FAILED`: a concrete counterexample or invalid obligation was established.
- `UNKNOWN`: the solver or proof process could not establish either outcome.
- `UNVERIFIED`: the obligation was not attempted or is outside the supported fragment.

A build requiring verification must fail closed if any mandatory obligation is not `VERIFIED`. Passing tests, successful parsing, or successful code generation must never be reported as formal verification.

## 8. Python interoperability

Python interoperability is an explicit foreign-function boundary, not implicit access to arbitrary Python objects. Each imported function must have a declared interface. Unless a boundary has a trusted specification and validated runtime contract, its behavior is unverified and tainted as an external assumption.

The first release will not promise compatibility with arbitrary Python syntax, reflection, monkey-patching, dynamic imports, or unrestricted object mutation.

## 9. Security model

Security properties must be stated precisely and tied to a model. A label such as `Untrusted` is meaningful only when its propagation rules and sink policies are defined. A function named `is_safe` is not evidence of safety.

Initial research targets include:
- explicit trust-boundary modeling;
- taint propagation and sanitization specifications;
- path containment under a defined filesystem model;
- parameterized SQL APIs with trusted semantics;
- resource lifecycle properties.

The compiler must distinguish verified properties from assumptions about the operating system, Python runtime, external libraries, and deployment environment.

The M2 structural type model, generic calls, ADTs, and current effect rules are
specified in [Advanced Type System Design v0.1](type-system-v0.1.md) and
[Ownership, Borrowing, and Effects v0.1](ownership-effects-v0.1.md). These
documents distinguish implemented checks from planned ownership enforcement.

## 10. Conformance

A conforming implementation must:
1. reject syntax outside the specified grammar;
2. reject statically ill-typed programs in the supported core;
3. preserve source locations in diagnostics;
4. account for every mandatory verification obligation;
5. never upgrade `UNKNOWN` or `UNVERIFIED` to `VERIFIED`;
6. state backend and trusted-computing-base assumptions;
7. include positive and negative conformance tests.

## 11. Versioning

Changes to syntax, typing, evaluation, contract interpretation, or verification status semantics require a specification revision and corresponding conformance tests.

## Implemented subset

The initial core behavior is documented in [Core Static Semantics v0.1](static-semantics-v0.1.md). The current advanced analyzer subset is documented in [Advanced Static Semantics v0.2](advanced-static-semantics-v0.2.md). Both are implementation-level subsets, not the complete language semantics.
