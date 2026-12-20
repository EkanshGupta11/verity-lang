# Verity

**A Python-oriented language for formal verification and security engineering.**

Verity is an experimental programming-language research project. It aims to combine a purpose-built, Python-inspired syntax with static semantics, formal contracts, SMT-backed verification, and explicit interoperability with the Python ecosystem.

> **Status:** early research prototype. No correctness or security guarantees are currently provided. Features described as planned are not implemented until documented otherwise.

## Design direction

- A new indentation-sensitive language with `.vpy` source files.
- A statically checked core with explicit types and controlled Python FFI boundaries.
- A typed intermediate representation as the boundary between front-end analysis and verification/code generation.
- Hoare-style contracts, verification-condition generation, and SMT solving.
- Security properties expressed as specifications and checked against explicit models.
- Conservative reporting: `UNKNOWN` is never treated as `VERIFIED`.

## Repository status

The project is being developed in small, testable milestones. The first milestone defines the language's core syntax and semantics before expanding the compiler.

## Current prototype

Install the development package and parse a source file:

```bash
python -m pip install -e ".[dev]"
verity check examples/arithmetic.vpy
```

The current command performs syntax parsing only. Static type checking, code generation, formal proofs, and security verification are not implemented yet. See [implementation status](docs/implementation-status.md).

See:
- [Language specification](docs/specification/README.md)
- [Architecture](docs/architecture/README.md)
- [Roadmap](docs/roadmap.md)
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

The analyzer currently checks the supported primitive types, expression operators,
bindings, assignments, Boolean conditions, contracts, and conservative return paths.
It does not yet type-check function calls or imports, generate executable code,
prove contracts, or establish security properties. Passing analysis is not a formal
verification result.
