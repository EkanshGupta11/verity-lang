# Verity Project Manifest v0.1

Status: specification draft. The CLI does not yet read this manifest.

## File and discovery

A project may contain one `verity.toml` at its root. Discovery walks upward from the input file until it finds the manifest or reaches the filesystem root. Explicit `--project` selection overrides discovery. The compiler must never execute manifest content.

## Schema

The manifest uses TOML and requires `manifest-version = 1`, `name`, and `source-roots`. Optional keys are `entry-points`, `targets`, `dependencies`, `tests`, `exclude`, and `toolchain`.

```toml
manifest-version = 1
name = "example-app"
source-roots = ["src"]
entry-points = ["src/main.vpy"]
exclude = [".git", ".venv", "build", "dist", "__pycache__"]

[targets.python]
kind = "hosted-python"
python = ">=3.11"

[[tests]]
name = "unit"
paths = ["tests"]
command = ["verity", "test", "--profile", "unit"]
```

## Dependency and trust model

Dependencies are declared by canonical package name, version constraint, source, and optional content digest. A dependency is not trusted or verified merely because it appears in the manifest. Python packages and native libraries are external code and remain outside Verity's proof claims unless a separately checked interface contract is supplied.

Path values must be relative to the project root. Absolute paths, parent traversal, symlink escapes, duplicate keys, unknown mandatory fields, and malformed constraints are errors. The context command must apply excludes before reading file contents and must never include likely secret files such as `.env`, private keys, credentials, or files ignored by Git unless explicitly requested.

## Deterministic project context

`verity project context --format json` will emit a versioned summary with manifest identity, source files, module declarations, public signatures, dependency edges, target profiles, test commands, and compiler capabilities. It must be bounded by configurable file and byte limits. It must not include source bodies by default.

## Exit behavior

Manifest errors use stable `V2xxx` diagnostic codes and non-zero exit status. Missing manifests are not errors for single-file commands. A project-context request without a manifest returns a structured `V2001` diagnostic.