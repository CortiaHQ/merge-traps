"""Command-line interface for merge-traps."""

import argparse
import json
import os
import sys
from collections.abc import Sequence
from pathlib import Path
from urllib.error import HTTPError

from merge_traps import __version__
from merge_traps.rules.closing_keywords import check_text
from merge_traps.rules.merged_branch import check_branch
from merge_traps.rules.skipped_gate import check_workflows
from merge_traps.rules.stale_base import StaleBaseError, check_range
from merge_traps.rules.test_body_swap import check_range as check_test_body_swap_range


def main(argv: Sequence[str] | None = None) -> int:
    """Return 0 for clean input, 1 for findings, or 2 for an error."""
    parser = argparse.ArgumentParser(prog="merge-traps")
    parser.add_argument(
        "--version", action="version", version=f"merge-traps {__version__}"
    )
    commands = parser.add_subparsers(dest="command", required=True)
    pr_body = commands.add_parser("pr-body", help="check a pull request body")
    pr_body.add_argument(
        "path",
        nargs="?",
        default="-",
        metavar="PATH",
        help="file to check (default: stdin; use - for stdin)",
    )

    workflows = commands.add_parser("workflows", help="check workflow files")
    workflows.add_argument(
        "directory",
        nargs="?",
        default=".github/workflows",
        metavar="DIR",
        help="workflow directory (default: .github/workflows)",
    )
    workflows.add_argument(
        "--required",
        action="append",
        default=[],
        metavar="NAME",
        help="job name or ID required to pass (repeat for multiple jobs)",
    )

    branch = commands.add_parser("branch", help="check a merged branch")
    branch.add_argument("--repo", required=True, metavar="OWNER/NAME")
    branch.add_argument("--branch", required=True, metavar="NAME")

    stale_base = commands.add_parser("stale-base", help="check for stale-base removals")
    stale_base.add_argument("--base", required=True, metavar="REF")
    stale_base.add_argument("--head", required=True, metavar="REF")
    stale_base.add_argument("--created-at", default="", metavar="ISO")
    stale_base.add_argument("--pr-body-file", metavar="PATH")
    stale_base.add_argument("--repo", default=".", metavar="DIR")

    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code)

    try:
        if args.command == "workflows":
            findings = check_workflows(Path(args.directory), required=args.required)
        elif args.command == "branch":
            findings = check_branch(
                args.repo, args.branch, token=os.environ.get("GITHUB_TOKEN")
            )
        elif args.command == "stale-base":
            body = (
                Path(args.pr_body_file).read_text(encoding="utf-8")
                if args.pr_body_file
                else ""
            )
            findings = check_range(
                Path(args.repo),
                args.base,
                args.head,
                created_at=args.created_at,
                body=body,
            )
            findings.extend(
                check_test_body_swap_range(
                    Path(args.repo), args.base, args.head, body=body
                )
            )
        else:
            text = (
                sys.stdin.read()
                if args.path == "-"
                else Path(args.path).read_text(encoding="utf-8")
            )
            findings = check_text(text)
    except HTTPError as exc:
        message = f"merge-traps: HTTP {exc.code}"
        if exc.code == 404:
            message += f": {exc.reason}"
        elif exc.code == 403 and exc.fp is not None:
            try:
                detail = json.loads(exc.read()).get("message")
            except (ValueError, AttributeError):
                detail = None
            if isinstance(detail, str):
                message += f": {detail}"
        print(message, file=sys.stderr)
        return 2
    except StaleBaseError as exc:
        print(
            f"merge-traps: {exc}\nThis check needs full git history.", file=sys.stderr
        )
        return 2
    except (OSError, UnicodeError) as exc:
        print(f"merge-traps: {exc}", file=sys.stderr)
        return 2

    for finding in findings:
        location = f"{finding.line}:{getattr(finding, 'column', 1)}"
        if args.command in ("workflows", "stale-base"):
            location = f"{finding.path}:{location}"
        print(f"{location} {finding.rule} {finding.message}")
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
