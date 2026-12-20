from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .checks.common import format_issues, run_checks
from .diff import generate_diff
from .files import HarnessError
from .finalize import finalize_task
from .tasks import SUPPORTED_TYPES, new_task


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m doc_harness", description="Portable technical documentation harness")
    subparsers = parser.add_subparsers(dest="command", required=True)

    new = subparsers.add_parser("new", help="create an isolated documentation task")
    new.add_argument("--id", required=True, dest="task_id")
    new.add_argument("--type", required=True, choices=sorted(SUPPORTED_TYPES))
    new.add_argument("--goal", required=True)
    new.add_argument("--language", default="ru", choices=["ru", "en"])
    new.add_argument("--source", required=True, action="append")
    new.add_argument("--document-type")
    new.add_argument("--input-mode")
    new.add_argument("--output-type")
    new.add_argument("--deliverable", action="append")
    new.add_argument("--requirement", action="append")
    new.add_argument("--api-documented", help="documented OpenAPI YAML path relative to source/")
    new.add_argument("--api-product", help="product OpenAPI YAML path relative to source/")

    for command, help_text in (("check", "run applicable checks"), ("diff", "compare source and work"), ("finalize", "validate and publish deliverables")):
        subparser = subparsers.add_parser(command, help=help_text)
        subparser.add_argument("task_dir", type=Path)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.command == "new":
            if bool(args.api_documented) != bool(args.api_product):
                raise HarnessError("--api-documented and --api-product must be provided together")
            api_comparison = None
            if args.api_documented:
                api_comparison = {"documented_file": args.api_documented, "product_file": args.api_product}
            task = new_task(
                args.task_id,
                args.type,
                args.goal,
                args.language,
                args.source,
                document_type=args.document_type,
                input_mode=args.input_mode,
                output_type=args.output_type,
                deliverables=args.deliverable,
                requirements=args.requirement,
                api_comparison=api_comparison,
            )
            print(task)
            return 0
        if args.command in {"check", "finalize"} and not args.task_dir.is_dir():
            raise HarnessError(f"task directory does not exist: {args.task_dir}")
        if args.command == "check":
            results = run_checks(args.task_dir)
        elif args.command == "diff":
            patch, changes = generate_diff(args.task_dir)
            print(f"{patch}\n{changes}")
            return 0
        else:
            results = finalize_task(args.task_dir)
        for result in results:
            print(f"{result.status.upper()}\t{result.name}")
        issues = format_issues(results)
        if issues:
            print(issues, file=sys.stderr)
        return 1 if any(result.issues for result in results) else 0
    except (HarnessError, OSError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
