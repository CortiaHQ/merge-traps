"""GitHub Actions entrypoint for the merge-traps checks."""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path, PurePath

from merge_traps.action_env import branch_target
from merge_traps.rules.closing_keywords import check_text
from merge_traps.rules.merged_branch import check_branch
from merge_traps.rules.skipped_gate import check_workflows
from merge_traps.rules.stale_base import StaleBaseError, check_range
from merge_traps.rules.test_body_swap import check_range as check_test_body_swap_range


DEFAULT_CHECKS = ("pr-body", "workflows", "branch")
CHECK_ORDER = (*DEFAULT_CHECKS, "stale-base")


def _escape(value: object, *, property_value: bool = False) -> str:
    text = str(value).replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    if property_value:
        text = text.replace(":", "%3A").replace(",", "%2C")
    return text


def _error(
    message: object, finding: object | None = None, *, include_file: bool = False
) -> None:
    properties = []
    if finding is not None:
        path = getattr(finding, "path", None)
        if include_file and path is not None:
            if isinstance(path, PurePath):
                path = path.as_posix()
            properties.append(f"file={_escape(path, property_value=True)}")
        if finding.line > 0:
            properties.append(f"line={finding.line}")
            column = getattr(finding, "column", 1)
            if column > 0:
                properties.append(f"col={column}")
    prefix = f" {','.join(properties)}" if properties else ""
    print(f"::error{prefix}::{_escape(message)}")


def main(env: Mapping[str, str] | None = None) -> int:
    """Run selected checks and return 1 for findings or an execution error."""
    if env is None:
        env = os.environ

    requested = env.get("INPUT_CHECKS", ",".join(DEFAULT_CHECKS))
    checks = dict.fromkeys(
        name.strip() for name in requested.split(",") if name.strip()
    )
    unknown = [name for name in checks if name not in CHECK_ORDER]
    if unknown:
        _error(f"Unknown checks: {', '.join(sorted(unknown))}")
        return 1

    event = env.get("EVENT_NAME", "")
    repository = Path(env.get("GITHUB_WORKSPACE", "."))
    body = env.get("PR_BODY", "")
    status = 0

    for check in checks:
        try:
            if check == "pr-body":
                findings = check_text(body)
            elif check == "workflows":
                findings = check_workflows(
                    Path(".github/workflows"),
                    required=env.get("INPUT_REQUIRED_JOBS", "").split(),
                )
            elif check == "branch":
                target = branch_target(env)
                findings = (
                    check_branch(*target, token=env.get("GITHUB_TOKEN"))
                    if target is not None
                    else []
                )
            else:
                if event != "pull_request":
                    continue
                base, head = env.get("BASE_SHA", ""), env.get("HEAD_SHA", "")
                if not base or not head:
                    raise ValueError("stale-base requires BASE_SHA and HEAD_SHA")
                findings = check_range(
                    repository,
                    base,
                    head,
                    created_at=env.get("PR_CREATED_AT", ""),
                    body=body,
                )
                findings.extend(
                    check_test_body_swap_range(repository, base, head, body=body)
                )
        except StaleBaseError as exc:
            _error(f"{check}: {exc}; this check needs full git history")
            status = 1
            continue
        except Exception as exc:
            _error(f"{check}: {exc}")
            status = 1
            continue

        for finding in findings:
            _error(
                f"{finding.rule}: {finding.message}",
                finding,
                include_file=check in ("workflows", "stale-base"),
            )
            status = 1

    return status


if __name__ == "__main__":
    raise SystemExit(main())
