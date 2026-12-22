# Verity

**A Python-oriented language for formal verification and security engineering.**

Verity is an experimental programming-language research project. It aims to combine a purpose-built, Python-inspired syntax with static semantics, formal contracts, SMT-backed verification, and explicit interoperability with the Python ecosystem.

> **Status:** early research prototype. No correctness or security guarantees are currently provided. Features described as planned are not implemented until documented otherwise.

## Design direction

- A new indentation-sensitive language with `.vpy` source files.
- A statically checked core with explicit types and controlled Python FFI boundaries.
- A typed intermediate representation as the boundary between front-end analysis and verification/code generation (typed executable IR v0.3 is the default compiler and verifier input; v0.2 remains an explicit compatibility proof profile).
- Hoare-style contracts, verification-condition generation, and restricted Z3 solving for the documented Int/Bool proof profile.
- Security properties expressed as specifications and checked against explicit models.
- Conservative reporting: `UNKNOWN` is never treated as `VERIFIED`.
- AI-agent-friendly tooling is a design goal: stable machine-readable diagnostics and IR, project-context discovery, deterministic builds, LSP, and structured test/verification results.
- Python ecosystem interoperability is a core direction for AI/ML, cybersecurity, and application projects; external Python code remains an explicit trust boundary.
- A future native/freestanding target is planned for systems programming and potential OS development. The current Python backend does not support kernel or bare-metal development.

See the [AI-first and systems-language direction](docs/architecture/ai-first-and-systems-language-direction.md) for the staged requirements and boundaries.

## Repository status

The project is being developed in small, testable milestones. The first milestone defines the language's core syntax and semantics before expanding the compiler.

## Current prototype

Install the development package and use the syntax or static-analysis command below. See [implementation status](docs/implementation-status.md) for the exact implemented subset and current verification boundary.

See:
- [Language specification](docs/specification/README.md)
- [Core static semantics v0.1](docs/specification/static-semantics-v0.1.md)
- [Advanced static semantics v0.2](docs/specification/advanced-static-semantics-v0.2.md)
- [Ownership, borrowing, and effects model](docs/specification/ownership-effects-v0.1.md)
- [Verification model v0.1 (restricted Z3 implementation)](docs/specification/verification-model-v0.1.md)
- [M4 Security Verification Engine](docs/verification/m4-security-engine.md)
- [M5 Python Interoperability](docs/verification/m5-python-interop.md)
- [M5 Acceptance Audit](docs/audits/m5-acceptance-audit-2026-12-23.md)
- [M4 Acceptance Reassessment](docs/verification/m4-acceptance-reassessment.md)
- [Architecture](docs/architecture/README.md)
- [Python backend v0.1](docs/backend-python-v0.1.md)
- [Roadmap](docs/roadmap.md)
- [Editor-independent tooling](docs/tooling/editor-support.md)
- [Contributing](CONTRIBUTING.md)

## Hello, world

A minimal Verity program is executable today:

```verity
module hello_world

fn hello() -> String:
    return "Hello, world!"
```

Save this as `hello_world.vpy`, then run:

```bash
verity analyze hello_world.vpy
verity compile hello_world.vpy -o build/hello_world.py
python -c "import runpy; print(runpy.run_path('build/hello_world.py')['hello']())"
```

This prints `Hello, world!`. The example is also kept in
[`examples/hello_world.vpy`](examples/hello_world.vpy) and exercised by CI.
The current language does not yet provide a built-in `print` function or a
standard library; output is performed by the Python host in this example.
Generated Python is executable but remains marked `UNVERIFIED`.

## Non-goals for the initial prototype

Verity is not a replacement for Rust, CPython, a general-purpose theorem prover, or a security scanner. It will not claim that arbitrary Python dependencies are verified. Native machine-code generation, full Python compatibility, and automatic proofs of arbitrary programs are out of scope for the initial versions. They remain longer-term research directions with separate acceptance gates, not current capabilities.

## License

The project license is to be selected after reviewing the implementation and dependency licensing.

## Current prototype commands

Install the development version:

```bash
python -m pip install -e ".[dev]"
```

Install the optional Z3 solver integration to use `verity verify`:

```bash
python -m pip install -e ".[dev,verification]"
```

Parse a source file without running semantic checks:

```bash
verity check examples/arithmetic.vpy
```

Run the current name-resolution and static type checks:

```bash
verity analyze examples/arithmetic.vpy
```

Inspect the validated typed intermediate representation (v0.3 by default):

```bash
verity ir examples/arithmetic.vpy
```

Run the restricted formal verifier:

```bash
verity verify examples/arithmetic.vpy
```


Run the Security IR v1 analyzer directly:

```bash
verity security-audit examples/security/untrusted-html.json
```

Audit Verity source with conservative built-in lowering:

```bash
verity security-audit examples/security/web_input.vpy --source
verity security-audit examples/security/web_input.vpy --source --policy examples/security/policy.json
```

Source-level security types include `Untrusted[T]`, `Trusted[T, Domain]`,
`Sanitized[T, Context]`, `Secret[T, Category]` and `Capability[Resource]`.
Security wrappers are invariant: ordinary assignments cannot upgrade trust,
assert sanitization, erase secret labels or widen capabilities. The source
lowerer recognizes explicit sanitizer, validator, sink, resource and capability
intrinsics. Unknown calls, imports, structured control flow and unverified
sanitized/capability parameters return UNKNOWN rather than being assumed safe.
The lowering is deliberately bounded; it is not a general arbitrary-Python
security analyzer.

The initial proof profile supports only the explicitly modelled Int/Bool IR
fragment. `VERIFIED` means all generated obligations were discharged;
`FAILED` includes a solver counterexample; `UNKNOWN` means the theory or
control flow is unsupported, the solver timed out, or no Z3 installation is
available. The verifier does not prove generated Python equivalent to Verity.

Compile the supported subset to Python, including a manifest and source map:

```bash
verity compile examples/arithmetic.vpy -o build/arithmetic.py --source-map
python -c "import runpy; ns = runpy.run_path('build/arithmetic.py'); print(ns['nonnegative_square'](4))"
```

The Python backend emits runtime checks for contracts and loop invariants. These checks are not formal proofs; the generated manifest marks the output `UNVERIFIED`.

The analyzer and typed IR v0.3 compiler support module-local generic
functions, generic ADTs, Option/Result constructors, initializer-based local
inference, declared effect propagation, exhaustive constructor-pattern
matching, refinements, contracts, loops/invariants, and the supported
move/borrow/release operations. Refinement obligations remain explicitly
`UNVERIFIED` until discharged by the formal verifier. Imports and constructs
outside the documented typed IR subset remain unsupported and fail closed.

The advanced M2 example demonstrates the implemented type-system subset:

```bash
verity analyze examples/advanced_types.vpy
verity ir examples/advanced_types.vpy
verity compile examples/advanced_types.vpy -o build/advanced_types.py --source-map
```

The generated Python manifest remains `UNVERIFIED`. The `verity verify` command uses typed IR v0.3 by default and currently proves
the primitive Int/Bool subset, including contracts, refinements, assignments,
assertions, conditionals, and invariant-based loops. Generic calls, ADT
constructors/matches, effects, and unsupported theories remain `UNKNOWN`.
The legacy v0.2 proof profile is available with `--ir-version 0.2`. Passing static analysis or runtime checks is not a formal
verification or security result.
