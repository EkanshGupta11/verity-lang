# M6 — Compiler and execution system

**Status: active; initial reliability foundations implemented, milestone not complete.**

M6 separates compiler correctness claims from generated-program execution. Typed IR verification does not imply that emitted Python preserves the source program. Generated Python therefore remains marked UNVERIFIED unless a translation-validation profile explicitly checks the translation.

## Implemented in the current M6 slice

- `verity run program.vpy` compiles into an isolated temporary directory, emits a source map, executes the generated module, and invokes a zero-argument `main()` entrypoint when present. An integer return value becomes the CLI exit status. Runtime exceptions are rendered with `.vpy` source locations when the generated frame can be mapped. `--cache-dir`, `--ir-version`, and `--interop-manifest` are forwarded to compilation. Command-line argument injection into `main` is explicitly unsupported and rejected.

- `verity compile --cache-dir .verity/cache ...` enables a content-addressed generated-artifact cache.
- Cache keys include source content, compiler version, selected IR version, Python target version, and the content hashes of supplied interop manifests.
- Cached artifacts include generated Python, source-map entries, and backend manifest metadata. Cache writes are atomic and cache reads verify an artifact SHA-256 before reuse. Invalid or corrupted cache entries are treated as misses.
- `verity.runtime_errors.load_source_map` validates compiler source-map JSON.
- `verity.runtime_errors.format_mapped_traceback` maps generated Python traceback frames back to `.vpy` source ranges when given the generated filename and source map.

## Remaining M6 work

| Area | Status |
|---|---|
| Complete code generation | Partial; the Python backend intentionally supports a bounded typed-IR subset and rejects unsupported IR |
| Reliable source mapping | Improved but partial; `verity run` integrates the mapper for generated exceptions; complete mapping coverage and stable diagnostic schema remain |
| Runtime error reporting | Improved but partial; `verity run` prints mapped exceptions; generated runtime integration for all execution paths and stable diagnostic schema remain |
| `.vpy` stack traces | Improved but partial; CLI runner maps generated frames; traceback chaining and full nested-call coverage remain |
| Dependency handling | Partial; interop dependency locks exist, but the compiler build graph does not yet resolve/install full project dependencies |
| Build caching | Partial; content-addressed backend artifact cache is integrated behind `--cache-dir`; dependency graph and incremental invalidation are not complete |
| Incremental compilation | Not implemented; current cache is whole-module artifact caching, not function-level or dependency-aware incremental compilation |
| Reproducible builds | Partial; cache keys and artifact integrity are deterministic for declared inputs; hermetic toolchains, path-independent manifests, and reproducibility audits remain |
| Compiler optimization | Not implemented as a validated optimization pipeline |
| Translation validation | Partial; the independent generated-Python validator checks a restricted straight-line subset; control flow, calls, exceptions, ownership and full semantic equivalence remain unsupported |

## Cache usage

```bash
verity compile program.vpy -o build/program.py --source-map --cache-dir .verity/cache
```

Repeat the same command to reuse the cached generated artifact. Change the source, compiler version, IR version, Python target, or an interop manifest and the cache key changes. Cache integrity protects stored artifacts against accidental corruption; it is not a signature or a trust boundary against a malicious cache writer.

## Assurance boundary

- A verified IR module is not, by itself, evidence that generated Python is equivalent.
- The existing translation validator reports `UNKNOWN` or rejection outside its supported profile; it must not be interpreted as whole-language compiler verification.
- The source-map runtime formatter is diagnostic assistance, not a semantic assurance mechanism.
- Generated artifacts continue to carry `verification_status: UNVERIFIED`.
