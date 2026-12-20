# Python Ecosystem Interoperability v0.1

Status: architecture and staged implementation contract. No new Python FFI or tensor runtime is implied.

## Product requirement

Verity must remain useful alongside Python, not force AI/ML and cybersecurity projects to abandon the Python ecosystem. The initial hosted backend emits Python and therefore inherits Python runtime and dependency behavior. Generated Python, imported packages, native extensions, accelerator kernels, and external services are not formally verified by Verity.

## Interoperability layers

1. **Hosted call boundary:** explicit declarations for Python module/function imports, argument and result types, exceptions, effects, and trust status.
2. **Data interchange:** stable conversion rules for primitives, bytes, strings, sequences, mappings, records, and optional values. Conversion must reject unsupported or lossy representations unless explicitly requested.
3. **Buffer boundary:** explicit ownership and lifetime rules for contiguous and strided buffers, mutability, dtype, shape, alignment, and device placement.
4. **Native extension boundary:** versioned C ABI descriptors, opaque handles, explicit ownership transfer, error translation, and panic/exception containment.
5. **Accelerator boundary:** backend-neutral tensor operations and capability negotiation. Framework-specific adapters may target PyTorch, JAX, NumPy, or other libraries without making those frameworks part of the language core.

## AI/ML requirements

- Tensor shape and dtype metadata must be available to static analysis where declared.
- Device transfers and synchronization are explicit effects.
- Async data pipelines, streaming, cancellation, and backpressure must have specified semantics.
- Autodiff compatibility is an interop contract, not an assumption that Verity's verifier understands gradients.
- Model loading, serialization, checkpointing, and external kernels are explicit trust boundaries.
- No framework is hard-coded into core syntax or the compiler's semantic model.

## Cybersecurity requirements

- Byte buffers, sockets, files, processes, cryptographic APIs, and parsers require explicit effect and trust declarations.
- Untrusted bytes must not silently become trusted strings, paths, SQL fragments, shell commands, or deserialized objects.
- Python package provenance and native extension identity must be recorded in build metadata.
- External APIs default to UNKNOWN for formal verification unless their contracts are checked under a supported profile.

## Implementation gates

Before a boundary is marked supported: define its normative type and ownership mapping; implement runtime checks; add round-trip and adversarial tests; test exceptions and cancellation; test supported Python versions; document performance and copies; and ensure verification reports preserve the external/unverified boundary. Initial implementation should start with explicit Python imports and primitive/bytes conversions, not a tensor DSL.