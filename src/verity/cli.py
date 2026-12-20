"""Command-line entry point for the Verity prototype."""

from __future__ import annotations

import argparse
import sys

from verity import __version__
from verity.frontend.parser import VeritySyntaxError, parse_file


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


def main() -> int:
    args = build_parser().parse_args()
    if args.command == "check":
        try:
            tree = parse_file(args.file)
        except (OSError, UnicodeError, VeritySyntaxError) as exc:
            print(f"verity: error: {exc}", file=sys.stderr)
            return 1
        functions = sum(1 for node in tree.iter_subtrees_topdown() if node.data == "function_decl")
        print(f"SYNTAX OK: {args.file} ({functions} function(s))")
        print("Note: syntax parsing only; no type checking, verification, or security guarantees.")
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
