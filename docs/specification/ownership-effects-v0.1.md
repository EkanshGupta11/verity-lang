# Ownership, Borrowing, and Effects v0.1

**Status:** normative design for the supported M2 value model. Core ownership
operations are implemented in source semantics, typed executable IR v0.3, and
the Python backend. Foreign resource handles and FFI ownership remain deferred
to M5.

This document makes the aliasing and effect assumptions explicit before Verity
adds mutable aggregate values or unrestricted Python interoperability.

## 1. Current value model

The implemented core has value semantics for `Int`, `Bool`, and `String`.
Strings and primitive values are immutable. `let` creates an immutable local
binding; `var` permits rebinding that local. Rebinding a local is not mutation
through an alias.

ADT values are currently treated as immutable structural values by the type
model. The language does not yet expose mutable fields, heap references,
pointers, interior mutability, or user-defined external resource handles.
The current ownership checker therefore enforces linear move/borrow lifetimes
for supported values, not arbitrary heap aliasing or foreign-resource rules.

## 2. Ownership model required for future resource types

When resource-bearing types are introduced, the initial ownership model is:

1. Every resource value has exactly one owning binding.
2. Moving a resource transfers ownership and invalidates the source binding.
3. Copying a resource is prohibited unless its type explicitly implements a
   compiler-trusted `Copy` capability.
4. A resource may be borrowed immutably by multiple readers, or mutably by one
   exclusive borrower, but never both at the same time.
5. A mutable borrow excludes all other live borrows of the same resource.
6. Borrowed references may not outlive their owner or escape the lexical region
   in which the borrow is established.
7. Returning, storing, or capturing a borrow is rejected unless a future
   explicit lifetime rule proves the owner outlives the destination.
8. Raw pointers and unchecked alias creation are confined to an explicit
   `Unsafe` boundary.

The first implementation should use lexical, non-escaping borrows and reject
ambiguous cases. It must not infer lifetimes from Python runtime behavior.

## 3. Aliasing and mutation

A mutable local binding controls rebinding of that name only. It does not grant
permission to mutate an object reachable through arbitrary aliases.

Before mutable aggregate fields are introduced, the language must define
whether the aggregate is uniquely owned, shared immutable, or protected by an
explicit synchronization primitive. Mutation through shared aliases is
otherwise rejected.

## 4. Effects

The initial closed effect vocabulary is:

- `IO`: interaction with files, terminals, or external streams.
- `State`: mutation of externally observable state.
- `Network`: network communication.
- `Unsafe`: operations whose safety depends on an external invariant or an
  unchecked foreign boundary.

An unannotated function is pure. A function may declare effects with
`!{IO, Network}`. Its call graph must not exceed the declared set. A caller
must declare every effect propagated by a callee. Effect annotations are
upper bounds, not evidence that an operation is safe.

The current analyzer validates effect names and propagates declared effects
through module-local calls. It does not yet model concrete I/O, network, state,
or unsafe primitives, and it does not support effect polymorphism.

## 5. Pure contexts

Contracts and refinement predicates are pure. They may not call functions
whose declared effect set is non-empty. Runtime assertions do not discharge
proof obligations, and an effect annotation does not establish a security
property.

## 6. Compatibility and fail-closed requirements

- No raw Python object may enter the typed core without an explicit FFI
  declaration.
- FFI resource ownership and release behavior must be declared before use.
- Unknown effects, unknown ownership capabilities, and unsupported aliasing
  constructs are errors.
- The compiler must not erase effect or ownership information when lowering
  to IR or generating Python.
- Core ownership operations are represented and enforced for the supported
  value model. Resource-bearing FFI and mutable aggregate APIs remain
  unsupported until their separate type and interoperability contracts land.

## 7. Initial checker implementation boundary

The repository contains a lexical ownership ledger in `verity.ownership`,
source-level semantic checks, typed IR v0.3 nodes, an independent IR ownership
dataflow validator, and generated Python runtime cells for the call forms
`move(name)`, `borrow(name)`, `borrow_mut(name)`, and
`release(borrow_name)`. The source checker and IR validator enforce
move/use-after-move rules, shared/exclusive borrow conflicts, owner access and
mutation restrictions while borrowed, release validity, rejection of borrow
aliasing/escape, prohibition of ownership operations in pure predicates, and
conservative branch/loop/match state joins. Conditional branch-dependent moves
carry explicit ownership-phi nodes; match arms conservatively union moved
states and require borrow states to agree. The backend enforces runtime move,
borrow, and release state as a defense-in-depth boundary. These semantics apply
to the supported Verity value model; external resource handles and FFI
ownership are deferred to M5. The ledger independently enforces:

- unique owner identities and use-after-move rejection;
- moves that invalidate the source and create a new owner identity;
- rejection of moves while any borrow is live;
- multiple simultaneous shared borrows;
- exclusive mutable borrows, with conflicts rejected in both directions;
- explicit borrow release;
- lexical region exit only after all borrows created in that region are
  released; and
- rejection of moves that target an outer lexical region;
- forkable ownership snapshots for independent control-flow successors; and
- exact ownership-state equality checks at branch joins and loop back-edges.

This is an executable checker component with positive and negative tests.
The source checker currently rejects divergent borrow/release states at
control-flow joins and conservatively treats a move on either branch as moved
after the join. Loop borrow state must be restored on every back-edge; moves
inside a loop are conservatively treated as moved after the loop. The current
syntax uses intrinsic calls rather than dedicated `move`, `&T`, or `&mut T`
operators. The current IR has ownership-phi nodes for conditional move joins. No
resource-bearing external source type or FFI transfer is supported, and no
claim is made that arbitrary Python objects obey Verity ownership rules.

The current M2 implementation also includes declared effect-set checking for
module-local calls and immutable value semantics for the supported core.
