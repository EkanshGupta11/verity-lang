# Native Hosted and Freestanding Architecture v0.1

Status: architecture plan. Verity currently has no native, freestanding, or bare-metal backend.

## Backend separation

Keep the typed source and semantic model target-independent. Define a validated backend-neutral lowered IR boundary. The Python backend remains the initial hosted backend. A future native backend may use LLVM or Cranelift, but backend selection must not alter source-level type or ownership semantics.

## Hosted native milestone

First native target: one explicitly pinned desktop target triple. Required work includes target configuration, ABI specification, object emission, linker invocation, runtime startup, panic/abort policy, debug information, reproducible toolchain identity, and executable integration tests. No native target is supported until CI builds and executes a minimal program.

## ABI and FFI

Every exported/imported symbol must declare calling convention, parameter and result layout, alignment, ownership, nullability, error behavior, unwind behavior, and effect set. C ABI is the initial interoperability target. Aggregate layout must be explicit and versioned. Opaque handles are preferred over exposing compiler-private layouts.

Unsafe FFI must be isolated behind explicit unsafe declarations. Safe callers may rely only on validated contracts; a contract on an unsafe implementation is an assumption until separately reviewed or verified. Foreign exceptions and panics must not unwind across an ABI boundary unless the ABI explicitly supports it.

## Freestanding profile

Freestanding compilation must not link or import Python, assume an allocator, assume an operating system, or insert hidden startup code. The target profile must state available intrinsics, memory model, panic behavior, stack requirements, and runtime hooks. A no_std-like profile is a target capability, not a global language mode.

## Bare-metal and OS gates

1. Native hosted executable and cross-target CI.
2. C ABI import/export and ownership-safe opaque handles.
3. Freestanding startup and deterministic entry point.
4. QEMU serial hello-world with no host runtime.
5. Explicit memory layout, allocator interfaces, atomics, and memory ordering.
6. Volatile/MMIO and DMA abstractions isolated behind unsafe APIs.
7. Interrupt and driver interfaces with target-specific validation.
8. Kernel experiments only after emulator regression and safety-boundary tests.

## Verification boundary

Native code generation is not a proof. The verifier must identify target-specific assumptions, unsafe blocks, external calls, inline assembly, and runtime intrinsics. Unsupported target semantics produce UNKNOWN. No claim of OS suitability follows from compiling a freestanding hello-world.