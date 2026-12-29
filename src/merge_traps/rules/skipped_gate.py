"""Detect workflow gates that can be skipped or pass after cancellation."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from yaml.nodes import MappingNode


@dataclass(frozen=True)
class Finding:
    rule: str
    path: Path
    line: int
    column: int
    message: str


_RESULT_REFERENCE = re.compile(r"\bneeds\.(?:\*|[A-Za-z_][\w-]*)\.result\b")
_ALWAYS = re.compile(r"\balways\s*\(\s*\)", re.IGNORECASE)
_NOT_CANCELLED = re.compile(r"!\s*cancelled\s*\(\s*\)", re.IGNORECASE)
_FAILURE = re.compile(r"\bfailure\b(?!\s*\()", re.IGNORECASE)
_CANCELLED = re.compile(r"\bcancelled\b", re.IGNORECASE)
_SUCCESS = re.compile(r"\bsuccess\b", re.IGNORECASE)


def _text(value: Any) -> str:
    """Collect string values from step data, including nested fields."""
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        return " ".join(_text(item) for item in value.values())
    if isinstance(value, list):
        return " ".join(_text(item) for item in value)
    return ""


def _mentions_result_word(value: Any, word: re.Pattern[str]) -> bool:
    """Check whether one condition or step value mentions a needed result and word."""
    if isinstance(value, str):
        return bool(_RESULT_REFERENCE.search(value) and word.search(value))
    if isinstance(value, dict):
        return any(_mentions_result_word(item, word) for item in value.values())
    if isinstance(value, list):
        return any(_mentions_result_word(item, word) for item in value)
    return False


def _job_lines(source: str) -> dict[str, tuple[int, int]]:
    """Find the source line and column of each job key."""
    document = yaml.compose(source, Loader=yaml.SafeLoader)
    if not isinstance(document, MappingNode):
        return {}

    for key, value in document.value:
        if key.value == "jobs" and isinstance(value, MappingNode):
            return {
                str(job_key.value): (
                    job_key.start_mark.line + 1,
                    job_key.start_mark.column + 1,
                )
                for job_key, _ in value.value
            }
    return {}


def check_workflow(
    path: str | Path, required: tuple[str, ...] | list[str] = ()
) -> list[Finding]:
    """Check one workflow, reporting invalid or unreadable YAML as a finding."""
    path = Path(path)
    try:
        source = path.read_text(encoding="utf-8")
        workflow = yaml.safe_load(source)
        lines = _job_lines(source)
    except (OSError, UnicodeError, yaml.YAMLError) as exc:
        mark = getattr(exc, "problem_mark", None)
        return [
            Finding(
                rule="workflow-unreadable",
                path=path,
                line=mark.line + 1 if mark is not None else 1,
                column=1,
                message=f"Cannot read workflow: {' '.join(str(exc).splitlines())}",
            )
        ]

    if not isinstance(workflow, dict):
        return []
    jobs = workflow.get("jobs")
    if not isinstance(jobs, dict):
        return []

    required_names = set(required)
    findings: list[Finding] = []
    for job_id, job in jobs.items():
        if not isinstance(job_id, str) or not isinstance(job, dict):
            continue
        if not job.get("needs"):
            continue

        condition = job.get("if")
        condition_text = condition if isinstance(condition, str) else ""
        step_text = _text(job.get("steps", []))
        name = job.get("name")
        is_gate = (
            bool(_RESULT_REFERENCE.search(step_text))
            or job_id in required_names
            or (isinstance(name, str) and name in required_names)
        )
        if not is_gate:
            continue

        line, column = lines.get(job_id, (1, 1))
        if not (
            _ALWAYS.search(condition_text) or _NOT_CANCELLED.search(condition_text)
        ):
            findings.append(
                Finding(
                    rule="gate-skipped-on-failure",
                    path=path,
                    line=line,
                    column=column,
                    message=(
                        f"Gate {job_id!r} is skipped when a needed job fails; "
                        "GitHub then reports it as passing."
                    ),
                )
            )

        values = (condition_text, job.get("steps", []))
        if (
            any(_mentions_result_word(value, _FAILURE) for value in values)
            and not any(_mentions_result_word(value, _CANCELLED) for value in values)
            and not any(_mentions_result_word(value, _SUCCESS) for value in values)
        ):
            findings.append(
                Finding(
                    rule="gate-ignores-cancelled",
                    path=path,
                    line=line,
                    column=column,
                    message=f"Gate {job_id!r} can pass when a needed job is cancelled.",
                )
            )

    return findings


def check_workflows(
    directory: str | Path, required: tuple[str, ...] | list[str] = ()
) -> list[Finding]:
    """Check YAML workflows in filename order."""
    directory = Path(directory)
    if directory.is_file():
        return check_workflow(directory, required=required)

    files = sorted(
        (
            entry
            for entry in directory.iterdir()
            if entry.is_file() and entry.suffix.lower() in {".yml", ".yaml"}
        ),
        key=lambda entry: entry.name,
    )
    findings: list[Finding] = []
    for path in files:
        findings.extend(check_workflow(path, required=required))
    return findings
