# AI-First and Systems-Language Direction

## Product objective

Verity is intended to be a Python-oriented language for building substantial
software in AI/ML, cybersecurity, automation, and general application
engineering, while retaining a path to systems programming and eventually
operating-system development.

The goal is not to promise that an AI agent can safely one-shot arbitrary
software. The goal is to make Verity unusually legible to both humans and
coding agents: explicit semantics, stable machine-readable interfaces,
deterministic builds, actionable diagnostics, reproducible tests, and clear
verification status. An agent must be able to discover project structure,
understand supported APIs, make bounded changes, run checks, and interpret
failures without relying on an IDE-specific extension or undocumented
conventions.

## AI-agent compatibility requirements

These are language and toolchain requirements, not a special syntax mode.

### Stable machine interfaces

- Versioned JSON schemas for diagnostics, tokens, typed AST, IR, build
  manifests, verification reports, and test results.
- Stable diagnostic codes, exact source ranges, related locations, and
  machine-readable suggested fixes where a fix is semantics-preserving.
- Deterministic formatting, serialization, symbol identities, and build
  outputs where practical.
- A documented compiler-driver interface for check, analyze, format, build,
  test, verify, inspect, and project-context operations.
- A machine-readable capability/profile query so agents can discover the
  supported language version, targets, features, backends, and verification
  limits before generating code.
- Explicit exit codes and structured stdout/stderr behavior; progress output
  must not corrupt machine-readable output.

### Project understanding and safe editing

- A project manifest describing modules, dependencies, targets, tests,
  generated files, and compiler constraints.
- A project-context command that emits a bounded, deterministic summary of
  project structure, public APIs, dependency edges, diagnostics, and build
  instructions. It must respect ignore rules and avoid exposing secrets.
- Symbol-aware navigation and references through an editor-neutral LSP.
- Formatter and syntax-aware refactoring tools so agents do not need brittle
  text-only rewrites for routine changes.
- Incremental compilation and test selection based on dependency graphs.
- Stable APIs for diagnostics and verification reports, including precise
  UNKNOWN reasons rather than vague success/failure output.
- A test runner with machine-readable test discovery, results, failure traces,
  and reproducible seeds.
- Documentation and examples that are parseable and executable in CI.

### Python and AI ecosystem compatibility

- Typed Python interoperability rather than an isolated replacement for the
  Python ecosystem.
- Import and dependency support with explicit trusted/untrusted boundaries.
- Interoperation with Python libraries used in data science, ML, deep
  learning, scientific computing, visualization, and cybersecurity.
- First-class tensor, array, data-pipeline, model, and accelerator interfaces
  should be designed with backend and ownership semantics, not hard-coded to
  one framework.
- Async/concurrency, streaming, serialization, and process APIs suitable for
  long-running AI and security workloads.
- Reproducible environments, lockfiles, native extension support, and clear
  dependency provenance.
- No claim that Python libraries or generated Python are formally verified
  merely because they are called from Verity.

## Systems and operating-system capability requirements

The current Python backend is not an OS-development backend. OS support
requires a separate native compilation and runtime track; it must not be
claimed until the relevant target and execution tests exist.

### Language foundations

- Explicit representation and layout rules for structs, enums, unions, and
  packed data.
- A stable, documented ABI and calling conventions.
- Ownership and borrowing rules that can represent buffers, devices, handles,
  and other resources without hidden garbage-collector assumptions.
- Explicit allocation, deallocation, allocator interfaces, and no-allocator
  operation for constrained targets.
- Atomics, memory ordering, concurrency primitives, and a documented memory
   model.
- Explicit unsafe capabilities for raw pointers, volatile memory, MMIO,
  interrupt handlers, inline assembly, and hardware-specific operations.
- Auditable boundaries around unsafe code; safe code must not gain safety
  claims from unverified unsafe implementations.

### Compiler and target infrastructure

- A native backend (for example LLVM or Cranelift) with a documented
  intermediate representation and validation boundary.
- Cross-compilation, target triples, linker integration, object formats, and
  reproducible toolchain configuration.
- Freestanding builds with no Python runtime, no mandatory standard library,
  and no hidden runtime startup.
- C ABI interoperability for bootloaders, firmware, kernels, and existing
  drivers, with explicit contracts at the boundary.
- Debug information, symbol files, panic/abort policy, stack layout, and
  low-level diagnostics.
- Hardware and emulator test infrastructure, including QEMU-based tests and
  target-specific CI.

### OS-development milestones

1. Native hosted executable for a supported desktop target.
2. C ABI and safe/unsafe FFI with explicit contracts.
3. Freestanding no-standard-library runtime and deterministic startup.
4. Bare-metal hello-world and serial output under an emulator.
5. Memory layout, allocators, synchronization, and interrupt abstractions.
6. Driver-facing MMIO and DMA APIs with strict unsafe boundaries.
7. Kernel examples and emulator regression suites.
8. Only then evaluate a Verity-written experimental kernel.

## Design principles

1. **Python-friendly, not Python-bound.** The language should interoperate with
   Python and its ecosystem while allowing native targets to avoid Python.
2. **One language, multiple execution profiles.** Hosted Python, hosted native,
   and freestanding targets must have explicit capability profiles; code that
   assumes a runtime facility must not silently compile for a bare-metal
   target.
3. **Verification status is compositional and honest.** Verified Verity code,
   trusted external interfaces, unverified Python, and unsafe native code
   remain distinct in reports and artifacts.
4. **No dynamic escape hatch by accident.** Dynamic behavior requires explicit
   dynamic types or boundary declarations, with checks and diagnostics.
5. **AI agents are tool users, not trusted authorities.** Compiler, tests,
   verifier, and policy checks remain the source of truth; generated code is
   not accepted merely because an agent produced it.
6. **Performance is measured.** Native and AI workloads require benchmark
   suites, allocation and latency visibility, and regression thresholds.
7. **Portable by default.** CLI and standard protocols remain primary; no
   proprietary IDE or model provider is required.

## Scope sequencing

The immediate priority remains completing M3 soundness and independently
checkable evidence. The required sequence is:

1. Complete M3, including sound modular call verification and independently
   checkable proof evidence for the supported fragment.
2. Complete the AI-agent development deliverables: capability discovery,
   project manifests/context, stable compiler-driver interfaces, LSP,
   formatter/refactoring, build/test integration, and deterministic,
   machine-readable diagnostics and verification reports.
3. Complete the systems/OS foundation: native hosted compilation, ABI and
   explicit unsafe/FFI boundaries, freestanding runtime and startup, emulator
   execution, memory/layout/allocation/concurrency primitives, and the
   documented kernel/driver-facing milestones.
4. Only after those gates, begin M4's dedicated security verification engine.
   M4 remains a critical requirement, but its implementation must build on
   completed verification, agent tooling, and systems execution semantics.

Python ecosystem interoperability remains a parallel product requirement and
must not be sacrificed to the systems track. AI-agent interfaces are
introduced incrementally through stable diagnostics, project metadata, LSP,
formatter, build graph, and machine-readable test/verification reports; they
are not deferred to a final plugin.

A feature is not considered supported because it appears in this document.
Each item needs a normative design, implementation, positive and negative
tests, documented limitations, and CI evidence.
