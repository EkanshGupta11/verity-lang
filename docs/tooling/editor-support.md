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

For integrations that need lexical information such as syntax highlighting,
inspect the stable Python API: `verity.frontend.parser.tokenize_source(source)`.
It returns immutable tokens with stable categories, exact lexemes, and source
spans. It shares the compiler's lexer rather than introducing an editor-specific
or independently maintained grammar.

For editor integrations that consume structured diagnostics, use:

```sh
verity analyze path/to/file.vpy --diagnostics-format json
```

The JSON output has a `schema_version`, source path, tool identifier, and
individual diagnostics with stable codes, severity, message, and zero-based
ranges. It is designed as a small editor-neutral contract; LSP conversion can
be layered over it without making the compiler depend on an editor.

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
- `verity analyze FILE --diagnostics-format json` emits schema-versioned,
  editor-neutral JSON diagnostics. Positions are zero-based and use the
  LSP-compatible `line` / `character` shape. Syntax errors from `verity check`
  can also be emitted as JSON; their range is currently `null` because the
  parser exception does not yet expose a stable structured span.
- Verity's compiler and verifier remain the source of truth. Editor plugins
  must not independently reimplement parsing or type checking.
