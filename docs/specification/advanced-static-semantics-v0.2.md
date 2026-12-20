# Advanced Static Semantics v0.2

**Status:** normative for the implemented M2 analyzer subset. This document
describes static analysis behavior; it does not claim formal proof or backend
support for every accepted construct.

## 1. Type forms

The structural type model contains primitive types (`Int`, `Bool`,
`String`), type variables, applied types, refinement types, and function
types with effect sets. Built-in applied types are `Option[T]` and
`Result[T, E]`. User ADTs are closed sum types with explicitly declared
constructors and named fields.

Type constructors are nominal. Their arity is checked recursively, including
nested applied types. Type variables are scoped to the generic function or ADT
declaration that introduces them. Unknown constructors and unbound variables
are errors.

## 2. Generic functions and calls

A generic function declares its type variables explicitly:

```verity
fn identity[T](value: T) -> T:
    return value
```

Calls are module-local. The analyzer checks argument count and matches
structural parameter types against argument types. Repeated occurrences of a
type variable must resolve consistently. A concrete expected result type may
also constrain generic variables. Unresolved generic variables are diagnosed;
the analyzer does not default them to a dynamic type.

## 3. ADT and built-in sum constructors

A user-defined constructor is called by name:

```verity
type Box[T] = Boxed(value: T)

fn make() -> Box[Int]:
    return Boxed(42)
```

The analyzer checks field count and field types. Type arguments are inferred
from fields or supplied by an expected return/local/parameter type. A generic
nullary constructor requires an expected type when its type variables cannot
otherwise be inferred.

Built-in sum constructors are explicit:

- `None()` and `Some(value)` construct `Option[T]`.
- `Ok(value)` and `Err(error)` construct `Result[T, E]`.

An expected type may provide the otherwise-missing type argument for
`None()`, `Ok(value)`, or `Err(error)`. There is no null literal, implicit
nullable conversion, or implicit unwrapping.

## 4. Local inference

A `let` or `var` binding may have an explicit structural annotation or omit
it:

```verity
let answer = identity(42)
```

When omitted, the initializer determines the binding type. This is bounded
initializer-based inference. It does not solve arbitrary mutually dependent
constraints, infer missing public function signatures, or default unresolved
types to `Any`.

The parser-independent type algebra also exposes structural unification with
an occurs check. General semantic inference is not yet delegated to that API.

## 5. Refinement predicates and obligations

A type reference may include a restricted predicate:

```verity
fn positive(value: Int where value > 0) -> Int:
    return value
```

The predicate is checked in a scope containing a synthetic immutable binding
named `value` with the base type, plus immutable values captured from the
surrounding scope. It must type-check as `Bool`. Mutable captures and calls to
functions with non-empty effect sets are rejected. Nested refinement arguments
are rejected in this M2 subset.

The analyzer emits use-site obligations for refined local initializers,
function arguments, constructor fields, and function return values. Each
obligation carries the predicate and the value expression and is explicitly
labelled `UNVERIFIED`. Analysis does not prove these obligations. A successful
`verity analyze` therefore reports them separately; the compiler rejects
refined signatures and bindings because IR schema 0.2 cannot preserve the
obligations. The verifier must discharge supported obligations before a
future verified build can accept them.

## 6. Exhaustive constructor matching

A `match` statement accepts a closed ADT, `Option`, or `Result` subject.
Cases use constructor patterns with positional field binders, or the wildcard
pattern `_`:

```verity
fn unwrap(value: Option[Int]) -> Int:
    match value:
        case Some(item):
            return item
        case None():
            return 0
```

The analyzer:
- resolves each constructor against the subject's declared sum type;
- checks pattern field arity;
- binds payload names in a case-local scope with instantiated field types;
- rejects unknown, duplicate, and unreachable cases;
- requires every constructor to be covered unless a wildcard case is present;
- uses exhaustive, all-returning cases in function return-path analysis.

Nested patterns, literal patterns, guards, and open/extensible sum types are
not part of this subset.

## 7. Function effects

A function may declare an upper bound on its effect set:

```verity
fn send() -> Int !{IO, Network}:
    return 1
```

The closed effect vocabulary is `IO`, `State`, `Network`, and `Unsafe`.
Calls propagate the callee's declared effects. A caller must declare every
effect propagated through its module-local call graph. Unknown and duplicate
effect names are rejected.

The current language has no concrete I/O, network, or unsafe primitive
operations and no effect-polymorphic functions. Effect annotations therefore
describe and constrain declared call effects; they are not a security proof.
Contracts and future refinement predicates must remain pure.

## 8. Ownership boundary

The current core has immutable value types and local rebinding semantics.
Resource ownership, move checking, borrow lifetimes, and alias analysis are not
implemented. The normative design constraints are in
[Ownership, Borrowing, and Effects v0.1](ownership-effects-v0.1.md).
Resource-bearing FFI and mutable aggregate APIs remain unsupported.

## 9. IR and backend boundary

IR schema 0.2 represents only the primitive core. It cannot represent ADT
values, generic calls, structural local types, declared effects, or match
control flow. The lowerer rejects these constructs explicitly. A successful
`verity analyze` result for an M2 construct is not a promise that
`verity compile` can lower it.

Generated Python manifests remain `UNVERIFIED`. Static type analysis,
runtime contract checks, and formal proof are distinct claims.

## 10. Diagnostics

| Code | Meaning |
| --- | --- |
| V1020 | Unknown type name |
| V1021 | Type-constructor arity mismatch |
| V1022 | Duplicate or reserved type parameter |
| V1023 | Duplicate constructor field |
| V1024 | Unknown function |
| V1025 | Function-call arity mismatch |
| V1026 | Function argument type mismatch |
| V1027 | ADT/built-in constructor field type mismatch |
| V1028 | Constructor-call arity mismatch |
| V1029 | Constructor type argument cannot be inferred |
| V1030 | Local binding type cannot be inferred |
| V1031 | Function uses an undeclared effect |
| V1032 | Unknown effect name |
| V1033 | Duplicate effect annotation |
| V1034 | Generic function type argument cannot be inferred |
| V1035 | Match subject is not a supported closed sum type |
| V1036 | Unknown, duplicate, or unreachable match case |
| V1037 | Constructor pattern arity mismatch |
| V1038 | Non-exhaustive match |
| V1040 | Effectful function call in a refinement predicate |
| V1041 | Refinement predicate is not Boolean |
| V1042 | Nested refinement type is unsupported |
| V1043 | Refinement predicate reads a mutable binding |
