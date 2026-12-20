# Editor-independent tooling

Verity source files use the `.vpy` extension. The language is designed to be
edited in any text editor or IDE; no proprietary editor, extension, workspace
format, or project generator is required.

## Portable baseline

The supported integration surface is the command-line interface:

- `verity check path/to/file.vpy` parses syntax.
- `verity analyze path/to/file.vpy` runs the implemented static checks.
- `verity ir path/to/file.vpy` prints typed intermediate representation.
- `verity compile path/to/file.vpy -o build/file.py` compiles the supported
  subset to Python.

Install Verity into the Python environment used by the project:

```sh
python -m pip install -e ".[dev]"
```

If the `verity` executable is not on the editor's PATH, invoke it through the
same interpreter instead:

```sh
python -m verity.cli analyze path/to/file.vpy
```

The latter form is intended as a portable fallback for IDE tasks, external
tool configurations, terminal panes, and build scripts. It does not depend on
a particular editor's task system.

## Formatting conventions

The repository includes an `.editorconfig` so compatible editors can apply
consistent UTF-8, LF, four-space indentation for source files, and two-space
indentation for configuration and documentation. Editors without EditorConfig
support can apply those settings manually; they do not affect language
semantics.

## Editor integration policy

Verity must remain usable without editor-specific integration. Future editor
support will be layered on top of stable, editor-neutral interfaces:

1. A machine-readable diagnostic format from the CLI.
2. A Language Server Protocol (LSP) server for diagnostics, completion,
   hover information, and go-to-definition.
3. Optional editor extensions or configuration examples that consume those
   standard interfaces.

The LSP server is planned, not currently implemented. No editor-specific
extension is required today, and no editor integration should become a
runtime or compiler dependency.

## Current limitations

- Syntax highlighting, completion, hover, and live diagnostics are not yet
  provided by a Verity language server.
- The CLI currently reports diagnostics for humans; a stable JSON diagnostic
  schema is a future milestone.
- Verity's compiler and verifier remain the source of truth. Editor plugins
  must not independently reimplement parsing or type checking.
