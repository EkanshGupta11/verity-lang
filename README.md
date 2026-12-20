# Verity

**A Python-oriented language for formal verification and security engineering.**

Verity is an experimental programming-language research project. It aims to combine a purpose-built, Python-inspired syntax with static semantics, formal contracts, SMT-backed verification, and explicit interoperability with the Python ecosystem.

> **Status:** early research prototype. No correctness or security guarantees are currently provided. Features described as planned are not implemented until documented otherwise.

## Design direction

- A new indentation-sensitive language with `.vpy` source files.
- A statically checked core with explicit types and controlled Python FFI boundaries.
- A typed intermediate representation as the boundary between front-end analysis and verification/code generation (IR v0.2 with deterministic module-local symbol identities now implemented).
- Hoare-style contracts, verification-condition generation, and SMT solving.
- Security properties expressed as specifications and checked against explicit models.
- Conservative reporting: `UNKNOWN` is never treated as `VERIFIED`.

## Repository status

The project is being developed in small, testable milestones. The first milestone defines the language's core syntax and semantics before expanding the compiler.

## Current prototype

Install the development package and use the syntax or static-analysis command below. See [implementation status](docs/implementation-status.md) for the exact implemented subset.

See:
- [Language specification](docs/specification/README.md)
- [Core static semantics v0.1](docs/specification/static-semantics-v0.1.md)
- [Advanced static semantics v0.2](docs/specification/advanced-static-semantics-v0.2.md)
- [Ownership, borrowing, and effects model](docs/specification/ownership-effects-v0.1.md)
- [Verification model v0.1 (design only)](docs/specification/verification-model-v0.1.md)
- [Architecture](docs/architecture/README.md)
- [Python backend v0.1](docs/backend-python-v0.1.md)
- [Roadmap](docs/roadmap.md)
- [Editor-independent tooling](docs/tooling/editor-support.md)
- [Contributing](CONTRIBUTING.md)

## Non-goals for the initial prototype

Verity is not a replacement for Rust, CPython, a general-purpose theorem prover, or a security scanner. It will not claim that arbitrary Python dependencies are verified. Native machine-code generation, full Python compatibility, and automatic proofs of arbitrary programs are out of scope for the initial versions.

## License

The project license is to be selected after reviewing the implementation and dependency licensing.

## Current prototype commands

Install the development version:

```bash
python -m pip install -e ".[dev]"
```

Parse a source file without running semantic checks:

```bash
verity check examples/arithmetic.vpy
```

Run the current name-resolution and static type checks:

```bash
verity analyze examples/arithmetic.vpy
```

Inspect the validated typed intermediate representation:

```bash
verity ir examples/arithmetic.vpy
```

Compile the supported subset to Python, including a manifest and source map:

```bash
verity compile examples/arithmetic.vpy -o build/arithmetic.py --source-map
python -c "import runpy; ns = runpy.run_path('build/arithmetic.py'); print(ns['nonnegative_square'](4))"
```

The Python backend emits runtime checks for contracts and loop invariants. These checks are not formal proofs; the generated manifest marks the output `UNVERIFIED`.

The analyzer now also checks module-local generic function calls, ADT and
Option/Result constructors, initializer-based local inference, declared effect
propagation, and exhaustive constructor-pattern matches over closed sum types.
Refinement predicates are checked for Boolean typing and purity; their use-site
proof obligations are reported as `UNVERIFIED`, not proved. Imports remain
unresolved.

The advanced M2 example demonstrates these checks:

```bash
verity analyze examples/advanced_types.vpy
```

It should report one unverified refinement obligation. The example is
intentionally rejected by `verity compile` because IR schema 0.2 cannot yet
represent ADTs, generic calls, effects, refinements, or match control flow.
Unsupported constructs fail closed rather than being erased during lowering.
Passing analysis is not a formal verification or security result.
