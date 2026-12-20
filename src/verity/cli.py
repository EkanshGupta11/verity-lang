"""Command-line entry point for the Verity prototype."""

from __future__ import annotations

import argparse
import sys

from verity import __version__
from verity.frontend.ast import ASTNode
from verity.frontend.parser import VeritySyntaxError, parse_ast
from verity.frontend.semantic import analyze_ast
from verity.ir import format_ir
from verity.ir_lowering import IRLoweringError, lower_ast


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="verity",
        description="Verity language compiler and static-analysis prototype.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    subparsers = parser.add_subparsers(dest="command", required=True)

    check = subparsers.add_parser(
        "check",
        help="parse a .vpy file (syntax only; no type checking or proofs yet)",
    )
    check.add_argument("file", help="path to a Verity source file")

    analyze = subparsers.add_parser("analyze", help="run name resolution and static type checks")
    analyze.add_argument("file", help="path to a Verity source file")

    ir = subparsers.add_parser("ir", help="lower a valid source file and print its typed IR")
    ir.add_argument("file", help="path to a Verity source file")
    return parser


def _walk(node: ASTNode):
    yield node
    for child in node.children:
        yield from _walk(child)


def main() -> int:
    args = build_parser().parse_args()
    if args.command in {"check", "analyze", "ir"}:
        try:
            with open(args.file, encoding="utf-8") as source_file:
                tree = parse_ast(source_file.read(), filename=args.file)
        except (OSError, UnicodeError, VeritySyntaxError) as exc:
            print(f"verity: error: {exc}", file=sys.stderr)
            return 1
        functions = sum(1 for node in _walk(tree) if node.kind == "function_decl")
        if args.command == "ir":
            try:
                module = lower_ast(tree)
            except IRLoweringError as exc:
                print(f"verity: IR lowering failed: {exc}", file=sys.stderr)
                return 1
            print(format_ir(module))
            return 0
        if args.command == "analyze":
            result = analyze_ast(tree)
            for diagnostic in result.diagnostics:
                print(diagnostic.format(args.file), file=sys.stderr)
            if not result.ok:
                print(f"ANALYSIS FAILED: {len(result.diagnostics)} diagnostic(s)")
                return 1
            print(f"ANALYSIS OK: {args.file} ({functions} function(s))")
            print("Note: static checks only; no formal proof or security guarantee.")
            return 0
        print(f"SYNTAX OK: {args.file} ({functions} function(s))")
        print("Note: syntax parsing only; no type checking, verification, or security guarantees.")
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
