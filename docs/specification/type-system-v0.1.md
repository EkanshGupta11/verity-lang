# Advanced Type System Design v0.1

**Status:** initial M2 design baseline. This document specifies intended semantics;
it does not claim that the source language currently accepts these constructs.

## Design goals

Verity's type system must be explicit, statically checked, deterministic, and
independent of Python's dynamic type behavior. Unsupported types must fail
closed; the compiler must never silently erase a type to `Any`, `object`, or
an unchecked dynamic value.

The type algebra and semantic rules must not depend on an IDE, editor plugin,
parser generator, or Python runtime implementation.

## Type forms

The structural type algebra starts with:

- Primitive types: `Int`, `Bool`, and `String`.
- Type variables: universally quantified names such as `T` and `E`.
- Applied types: a named constructor with a fixed sequence of type arguments.
- Refinement types: a base type paired with a restricted predicate.
- Function types: parameter types, result type, and an effect set.

Built-in applied types are:

- `Option[T]`: `Some(T)` or `None`.
- `Result[T, E]`: `Ok(T)` or `Err(E)`.

These are explicit sum types. There is no implicit null value, nullable
reference conversion, or implicit unwrapping.

The implementation now provides structural representations, recursive
substitution, free-variable collection, constructor-arity validation, and a
structural unifier with an occurs check. Source-level generic declarations,
calls, ADTs, Option/Result constructors, bounded local inference, and
exhaustive constructor matching are described in
[Advanced Static Semantics v0.2](advanced-static-semantics-v0.2.md).

## Algebraic data types and generics

User-defined algebraic data types are closed sets of named constructors.
Generic parameters are declared explicitly and instantiated consistently.
Constructor declarations must be checked for duplicate names, duplicate type
parameters, and references to undeclared type variables.

Pattern matching over a closed ADT must be exhaustive. A wildcard may make a
match exhaustive, but unreachable or duplicate cases should be diagnosed.
Exhaustiveness must be computed from the ADT definition, not inferred from
runtime Python behavior.

## Refinement types

A refinement type has the conceptual form:

`{ value: T | predicate(value) }`

The predicate language is a deliberately restricted, pure subset of Verity
expressions. It may refer to the bound value and immutable values explicitly
captured from the surrounding scope. It may not perform I/O, mutate state,
call effectful functions, or access untrusted Python objects.

Refinement checking has two distinct obligations:

1. **Well-formedness:** the predicate is Boolean, type-correct, pure, and only
   refers to values in scope.
2. **Use-site proof:** a value entering the refined type must satisfy the
   predicate, established by a supported proof, a checked constructor, or an
   explicit runtime validation boundary.

A declared refinement is not automatically true. The compiler must not treat
a refinement annotation as proof. If the proof engine cannot establish an
obligation, compilation must report an explicit unknown/unproven result rather
than silently accept it as verified.

Refinement subtyping is implication: `A <: {x: T | P(x)}` requires that
values of `A` are known to satisfy `P`. The initial refinement implementation
will support only a documented decidable fragment.

## Type inference

Inference is local and constrained. Explicit function signatures remain the
module boundary contract. The compiler may infer local binding types and
generic arguments where constraints yield one unambiguous solution.

Inference must reject unresolved or ambiguous variables rather than defaulting
to dynamic types. Error messages should identify the source expression and
the constraints that could not be solved.

## Ownership, borrowing, and effects

Ownership and borrowing semantics must be selected before mutable aggregate
values or resource-bearing Python interop are introduced. The design target is
a small, explicit model: one mutable owner or multiple immutable borrows,
with no mutation while incompatible borrows are live. Lifetimes and escape
rules must be specified before they are enforced.

Effects are part of function types. The initial effect vocabulary is expected
to distinguish at least pure computation, state mutation, I/O, and unsafe
foreign interaction. Effect inference may be conservative, but declared
effects must be checked transitively through calls. Refinement predicates and
contracts are pure.

## Planned implementation order

1. Structural type algebra and constructor validation.
2. Type declaration AST and generic ADT well-formedness.
3. Function-call expressions and generic function signatures.
4. `Option`/`Result` constructors and explicit handling.
5. Refinement predicate AST, purity checking, and proof obligations.
6. Integrate structural unification into general semantic inference and improve
   ambiguity diagnostics.
7. Pattern matching and exhaustiveness (implemented for constructor patterns;
   nested patterns, guards, and IR lowering remain future work).
8. Effects (declared-set checking is implemented); ownership/borrowing
   enforcement remains future work before resource-sensitive FFI.

## Non-goals for the first M2 increments

- No implicit `Any` or dynamic fallback.
- No claim of refinement proof from annotations alone.
- No implicit nullable values or unchecked unwrap.
- No Rust-style borrow checker claim before a formal lifetime/aliasing model.
- No effect erasure at the Python backend boundary.
