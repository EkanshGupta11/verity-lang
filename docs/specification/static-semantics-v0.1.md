# Core Static Semantics v0.1

This document records the original M1 primitive-core behavior. M2 extends
that subset with generics, ADTs, constructor expressions, refinement
obligations, effects, and exhaustive matching; see
[Advanced Static Semantics v0.2](advanced-static-semantics-v0.2.md) for current
behavior. Neither document claims formal verification.

## Primitive types

The initial type universe is:

- `Int`: arbitrary-precision mathematical integers at the language level.
- `Bool`: `true` and `false`.
- `String`: double-quoted string literals.

Every function parameter, local binding, and function result has an explicit
primitive type. Type inference is not part of this version.

## Expressions

| Expression | Operand requirements | Result |
| --- | --- | --- |
| `+`, `-`, `*`, `//`, `%` | two `Int` values | `Int` |
| unary `-` | `Int` | `Int` |
| `and`, `or`, `not` | `Bool` | `Bool` |
| `==`, `!=` | operands of the same type | `Bool` |
| `<`, `<=`, `>`, `>=` | two `Int` or two `String` values | `Bool` |

There are no implicit conversions. The current grammar does not include
function-call expressions.

## Bindings and scopes

- Parameters and top-level function-body declarations share a function scope.
- `let` declares an immutable binding.
- `var` declares a mutable binding.
- Reassignment is permitted only for `var` bindings and must preserve type.
- Each `if` branch and `while` body has a nested lexical scope.
- A name declared in a nested block is not visible after that block.
- A declaration may not duplicate a name already declared in the same scope.
  Shadowing an outer scope is currently permitted.

Bindings must be initialized at declaration. Definite-assignment analysis is
therefore not needed for this subset.

## Module-level names and imports

Top-level functions and import bindings share one module namespace. An
explicit import alias is the binding name; without an alias, the final
component of the qualified import path is used. Two imports may refer to the
same module when they bind distinct names. Reusing an import binding name, or
colliding with a function name, is an error. Imports are still unresolved by
this analyzer, so each import also receives the unresolved-import diagnostic.

## Contracts and control flow

- `requires` and `ensures` expressions must have type `Bool`.
- Function parameters are in scope in both contract clauses.
- The special name `result` is available only in `ensures` and has the
  function's declared return type.
- Every function must return a value matching its declared type.
- A function is considered to return on all paths only when its statement
  sequence returns, or an `if` with an `else` has returning suites on both
  branches.
- A `while` loop is not assumed to execute, so a return inside a loop does
  not establish that the enclosing function returns.
- Loop invariants must be Boolean expressions.

## Diagnostic identifiers

| Code | Meaning |
| --- | --- |
| V1001 | Undefined name |
| V1002 | Duplicate declaration in the same scope |
| V1003 | Expected a different primitive type |
| V1004 | Comparison operands have different types |
| V1005 | Ordered comparison on an unsupported type |
| V1006 | Initializer type differs from declared binding type |
| V1007 | Assignment to immutable binding |
| V1008 | Assignment type differs from binding type |
| V1009 | Return without a value |
| V1010 | Return expression type differs from function result type |
| V1011 | Unreachable statement after an unconditional return |
| V1012 | Function may complete without returning |
| V1013 | Analyzer input is not a module |
| V1014 | Module declaration count is not one |
| V1015 | Duplicate function declaration |
| V1016 | Import not yet resolved by the analyzer |
| V1017 | Conflicting module-level import binding |

## Explicit limitations

This pass does not yet validate function calls, resolve imports, resolve imported modules beyond checking module-level binding-name
collisions, contract purity, arithmetic overflow, division-by-zero behavior,
termination, or runtime behavior. It does not generate verification conditions
and does not prove that contracts hold. A successful analysis is not a proof
or a security guarantee.
