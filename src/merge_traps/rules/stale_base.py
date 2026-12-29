"""Detect removals of lines that landed after a pull request was created."""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path


class StaleBaseError(RuntimeError):
    """The requested Git history could not be examined reliably."""


@dataclass(frozen=True)
class StaleBaseFinding:
    path: str
    line: int
    message: str
    commit: str
    count: int
    rule: str = "stale-base-removal"


_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+\d+(?:,\d+)? @@")
_BLAME_HEADER = re.compile(r"^(\^?[0-9a-f]{40,64}) (\d+) (\d+)(?: \d+)?$")
_SHA_REFERENCE = re.compile(r"(?<![0-9a-fA-F])[0-9a-fA-F]{7,64}(?![0-9a-fA-F])")
_PR_REFERENCE = re.compile(r"(?<!\w)#(\d+)\b|/pull/(\d+)\b", re.IGNORECASE)
_PR_IN_SUBJECT = re.compile(r"^Merge pull request #(\d+)\b|\(#(\d+)\)$", re.IGNORECASE)
_BRACKETS_ONLY = re.compile(r"[\s{}\[\]();,]+")
_LOCKFILE_NAMES = {
    "package-lock.json",
    "npm-shrinkwrap.json",
    "yarn.lock",
    "pnpm-lock.yaml",
    "pnpm-lock.yml",
    "bun.lock",
    "bun.lockb",
    "cargo.lock",
    "gemfile.lock",
    "poetry.lock",
    "pipfile.lock",
    "uv.lock",
    "composer.lock",
    "go.sum",
}


def _git(repo_dir: str | Path, *args: str) -> str:
    try:
        result = subprocess.run(
            ["git", "-C", str(repo_dir), "--no-pager", *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="surrogateescape",
            check=False,
        )
    except OSError as exc:
        raise StaleBaseError(f"Cannot run Git: {exc}") from exc
    if result.returncode:
        detail = result.stderr.strip() or result.stdout.strip() or "Git command failed"
        raise StaleBaseError(f"{detail} (stale-base requires the complete Git history)")
    return result.stdout


def _date(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise StaleBaseError(f"Invalid created_at timestamp: {value!r}") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _lockfile(path: str) -> bool:
    name = Path(path).name.lower()
    return name in _LOCKFILE_NAMES or name.endswith(".lock")


def _substantive(text: str) -> bool:
    return bool(text.strip()) and _BRACKETS_ONLY.fullmatch(text) is None


def _deleted_lines(diff: str) -> list[tuple[int, str]]:
    """Return parent-file line numbers and text from a zero-context diff."""
    result: list[tuple[int, str]] = []
    old_line: int | None = None
    for record in diff.splitlines():
        match = _HUNK.match(record)
        if match:
            old_line = int(match.group(1))
        elif old_line is not None:
            if record.startswith("-"):
                result.append((old_line, record[1:]))
                old_line += 1
            elif record.startswith(" "):
                old_line += 1
            elif record.startswith(("+", "\\")):
                continue
            else:
                old_line = None
    return result


def _blame(
    repo_dir: str | Path, parent: str, path: str, start: int, end: int
) -> dict[int, tuple[str, int, str]]:
    output = _git(
        repo_dir,
        "blame",
        "--root",
        "--line-porcelain",
        "-L",
        f"{start},{end}",
        parent,
        "--",
        path,
    )
    result: dict[int, tuple[str, int, str]] = {}
    current: tuple[str, int, int] | None = None
    for record in output.splitlines():
        match = _BLAME_HEADER.fullmatch(record)
        if match:
            current = (
                match.group(1).lstrip("^"),
                int(match.group(2)),
                int(match.group(3)),
            )
        elif record.startswith("\t") and current is not None:
            source, source_line, final_line = current
            result[final_line] = (source, source_line, record[1:])
            current = None
    return result


def _declared(text: str, landing: str, subject: str) -> bool:
    if any(
        landing.startswith(match.group()) for match in _SHA_REFERENCE.finditer(text)
    ):
        return True
    numbers = {
        match.group(1) or match.group(2) for match in _PR_IN_SUBJECT.finditer(subject)
    }
    return bool(
        numbers
        and any(
            (match.group(1) or match.group(2)) in numbers
            for match in _PR_REFERENCE.finditer(text)
        )
    )


def check_range(
    repo_dir: str | Path,
    base: str,
    head: str,
    created_at: str = "",
    body: str = "",
) -> list[StaleBaseFinding]:
    """Find substantive lines removed from the merge base after PR creation."""
    if _git(repo_dir, "rev-parse", "--is-shallow-repository").strip() == "true":
        raise StaleBaseError("stale-base requires the complete Git history")

    base_sha = _git(repo_dir, "rev-parse", "--verify", f"{base}^{{commit}}").strip()
    head_sha = _git(repo_dir, "rev-parse", "--verify", f"{head}^{{commit}}").strip()
    branch_point = _git(repo_dir, "merge-base", base_sha, head_sha).splitlines()[0]
    commits = _git(
        repo_dir, "rev-list", "--reverse", "--topo-order", f"{branch_point}..{head_sha}"
    ).splitlines()
    dates = [_date(created_at)] if created_at else []
    dates.extend(
        _date(value)
        for value in _git(
            repo_dir, "log", "--format=%aI", f"{branch_point}..{head_sha}"
        ).splitlines()
    )
    if not dates:
        return []
    cutoff = min(dates)

    first_parent = _git(
        repo_dir, "rev-list", "--first-parent", "--reverse", branch_point
    ).splitlines()
    landing_cache: dict[str, str] = {}
    metadata_cache: dict[str, tuple[datetime, str]] = {}

    def metadata(sha: str) -> tuple[datetime, str]:
        if sha not in metadata_cache:
            output = _git(repo_dir, "show", "-s", "--format=%cI%n%s", sha)
            when, _, subject = output.partition("\n")
            metadata_cache[sha] = (_date(when), subject.strip())
        return metadata_cache[sha]

    def ancestor(older: str, newer: str) -> bool:
        process = subprocess.run(
            ["git", "-C", str(repo_dir), "merge-base", "--is-ancestor", older, newer],
            capture_output=True,
            check=False,
        )
        if process.returncode not in (0, 1):
            raise StaleBaseError(
                "Cannot determine Git ancestry (stale-base requires the complete Git history)"
            )
        return process.returncode == 0

    def landing(source: str) -> str:
        if source not in landing_cache:
            if not first_parent or not ancestor(source, base_sha):
                landing_cache[source] = source
            else:
                # An authored commit may have entered base through a later
                # merge. Attribute it to that first-parent landing instead.
                low, high = 0, len(first_parent) - 1
                while low < high:
                    middle = (low + high) // 2
                    if ancestor(source, first_parent[middle]):
                        high = middle
                    else:
                        low = middle + 1
                landing_cache[source] = first_parent[low]
        return landing_cache[source]

    declaration = (
        body
        + "\n"
        + "\n".join(
            _git(repo_dir, "show", "-s", "--format=%B", commit) for commit in commits
        )
    )
    groups: dict[tuple[str, str], set[int]] = {}
    locations: dict[tuple[str, str], int] = {}

    paths = _git(
        repo_dir, "diff", "--name-only", "-z", "--no-renames", branch_point, head_sha
    ).split("\0")
    for path in paths:
        if not path or _lockfile(path):
            continue
        diff = _git(
            repo_dir,
            "diff",
            "--no-ext-diff",
            "--no-textconv",
            "--no-renames",
            "--unified=0",
            branch_point,
            head_sha,
            "--",
            path,
        )
        deleted = [
            (number, text)
            for number, text in _deleted_lines(diff)
            if _substantive(text)
        ]
        if not deleted:
            continue
        blamed = _blame(
            repo_dir,
            branch_point,
            path,
            min(number for number, _ in deleted),
            max(number for number, _ in deleted),
        )
        for number, text in deleted:
            origin = blamed.get(number)
            if origin is None or origin[2] != text:
                continue
            source, _, _ = origin
            landed = landing(source)
            landed_at, subject = metadata(landed)
            if landed_at <= cutoff or _declared(declaration, landed, subject):
                continue
            key = (landed, path)
            groups.setdefault(key, set()).add(number)
            locations[key] = min(locations.get(key, number), number)

    findings: list[StaleBaseFinding] = []
    for (landed, path), lines in sorted(groups.items()):
        count = len(lines)
        if count < 5:
            continue
        _, subject = metadata(landed)
        numbers = {
            match.group(1) or match.group(2)
            for match in _PR_IN_SUBJECT.finditer(subject)
        }
        label = f"#{next(iter(numbers))}" if numbers else landed[:10]
        description = f"{label} ({subject})"
        findings.append(
            StaleBaseFinding(
                path=path,
                line=locations[(landed, path)],
                message=(
                    f"Stale-base removal: {count} {'line' if count == 1 else 'lines'} "
                    f"in {path} landed in {description} after PR creation"
                ),
                commit=landed,
                count=count,
            )
        )
    return findings
