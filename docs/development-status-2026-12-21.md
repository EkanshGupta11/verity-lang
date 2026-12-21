# Development Status Snapshot — 2026-12-21

> **Update:** Current main includes modular contract composition for verified
> callees in executable expressions, concrete and transitive generic
> specialization, finite ADT/Option/Result matching, directly recursive ADT
> fields, scalar effectful-call contracts under strict by-value restrictions,
> calls in loop guards, ownership dataflow validation, and a hash-bound
> `verity verify --evidence` envelope with a narrow independent checker.
> CI currently passes 497 tests on Python 3.11, 3.12, and 3.13. M3 is still
> **in progress**: calls in function contracts and loop invariants, mutually
> recursive ADT groups, recursive function induction, a general independent
> arithmetic proof checker, SMT ownership-state theorems, and IR-to-backend
> translation validation remain incomplete. See `docs/implementation-status.md`
> for the authoritative implemented/unsupported boundary.

This snapshot records repository state after the M3/toolchain development
session. It distinguishes implemented code, design documents, and work that
remains unimplemented. A design document is not a supported feature.

## 1. M3 modular verification

Implemented in this session:
- deterministic typed-IR v0.3 call-graph extraction;
- strongly connected component detection for direct and mutual recursion;
- deterministic callee-before-caller traversal order;
- tests for acyclic ordering, direct recursion, and mutual recursion.

Not implemented:
- call-site precondition obligations;
- capture-free substitution of callee postconditions;
- fresh symbolic call-result identities;
- callee-before-caller proof composition;
- verified-callee-only contract consumption.

The call-graph module is analysis infrastructure only. It must not be used as
evidence that a call is verified. Until modular WP and SMT rules are
implemented and adversarially tested, calls remain UNKNOWN as specified in
`docs/verification/modular-pure-call-verification.md`.

## 2. Independent proof evidence

Implemented in this session:
- a strict UTF-8 JSON envelope reader;
- duplicate-key rejection;
- exact top-level field validation;
- source and IR SHA-256 format validation;
- byte and nesting limits;
- fail-closed status behavior.

The reader returns UNKNOWN for every structurally valid artifact because the
independent proof calculus and checker do not yet exist. It never returns
CHECKED. The format design is in
`docs/verification/m3-proof-evidence-format.md`.

Not implemented:
- normative proof-expression grammar and arithmetic theory lemmas;
- independent proof DAG checker;
- evidence export from compiler verification;
- independently generated certificates and cross-version reproducibility.

## 3. AI-agent tooling

Implemented in this session:
- `verity capabilities` JSON/text command with a versioned, machine-readable
  capability profile;
- regression test confirming unsupported targets and verification facilities
  are explicitly marked as not implemented.

Not implemented:
- project manifest parser and project-context command;
- stable diagnostic schema for every command and every error path;
- LSP server, formatter, syntax-aware refactoring;
- dependency graph, incremental build, and test selection.

The manifest design is documented in
`docs/tooling/project-manifest-v0.1.md`. Capability output is the current
source of truth for implemented command support.

## 4. Python AI/ML and cybersecurity interoperability

Design requirements are documented in
`docs/interop/python-ecosystem-v0.1.md`.

No new Python import FFI, tensor runtime, accelerator backend, native extension
ABI, or security-specific Python interop has been implemented in this session.
Generated Python and external Python packages remain outside Verity's formal
verification claims.

## 5. Native hosted compiler and ABI/FFI

Architecture requirements are documented in
`docs/architecture/native-hosted-and-freestanding-v0.1.md`.

No native backend, C ABI implementation, object emitter, linker integration,
or native executable target has been implemented. The current executable
backend remains generated Python.

## 6. Freestanding and OS foundations

The native/freestanding architecture document defines the staged target
sequence and emulator gates. There is currently no freestanding runtime,
bare-metal target, QEMU test, MMIO/DMA API, interrupt model, or kernel support.

## 7. M4 security verification

The M4 design is documented in
`docs/verification/m4-security-engine-design.md`. It covers taint, trust
boundaries, information flow, sanitizers, resource lifecycle, path/command
safety, database safety, and capabilities.

M4 implementation has not started. It remains gated on M3 proof composition
and evidence, stable AI-agent interfaces, and explicit Python/native trust
boundaries. No security guarantee should be inferred from this design.

## CI and quality gate

The new tests are part of the existing Python 3.11, 3.12, and 3.13 CI matrix.
The call-graph tests passed in the test stage of an earlier run, but that run
failed the Ruff stage due to a lint issue subsequently fixed. The latest
commits must complete CI before this snapshot can be treated as a green
baseline. Do not infer a passing matrix from an individual successful job or
from an earlier commit.
