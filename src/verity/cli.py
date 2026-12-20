"""Command-line entry point for the Verity prototype."""

from __future__ import annotations

import argparse
import sys

from verity import __version__
from verity.frontend.ast import ASTNode
from verity.frontend.parser import VeritySyntaxError, parse_ast


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="verity",
        description="Verity language research compiler (syntax prototype).",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    subparsers = parser.add_subparsers(dest="command", required=True)

    check = subparsers.add_parser(
        "check",
        help="parse a .vpy file (syntax only; no type checking or proofs yet)",
    )
    check.add_argument("file", help="path to a Verity source file")
    return parser



def _walk(node: ASTNode):
    yield node
    for child in node.children:
        yield from _walk(child)


def main() -> int:
    args = build_parser().parse_args()
    if args.command == "check":
        try:
            with open(args.file, encoding="utf-8") as source_file:
                tree = parse_ast(source_file.read(), filename=args.file)
        except (OSError, UnicodeError, VeritySyntaxError) as exc:
            print(f"verity: error: {exc}", file=sys.stderr)
            return 1
        functions = sum(1 for node in _walk(tree) if node.kind == "function_decl")
        print(f"SYNTAX OK: {args.file} ({functions} function(s))")
        print("Note: syntax parsing only; no type checking, verification, or security guarantees.")
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
