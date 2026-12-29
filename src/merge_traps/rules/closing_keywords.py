"""Detect GitHub issue-closing keywords in pull request text."""

from __future__ import annotations

import re

from merge_traps import Finding

_VERBS = r"close|closes|closed|fix|fixes|fixed|resolve|resolves|resolved"
_SLUG = r"[A-Za-z0-9][A-Za-z0-9_.-]*"
_NUMBER = r"[1-9][0-9]*"
_REFERENCE = (
    rf"(?:https?://github\.com/{_SLUG}/{_SLUG}/(?:issues|pull)/{_NUMBER}"
    rf"|{_SLUG}/{_SLUG}#{_NUMBER}"
    rf"|#{_NUMBER})"
)
_MATCH = re.compile(
    rf"(?<!\w)(?P<verb>{_VERBS})\b:?[ \t]+"
    rf"(?P<reference>{_REFERENCE})(?!\w)",
    re.IGNORECASE,
)
_WORD = re.compile(r"\b(?:\w*n't|\w+)\b", re.IGNORECASE)
_HEDGES = {"partially", "partly", "half", "help", "helps", "may", "might"}


def _is_negated(line: str, start: int) -> bool:
    """Check the three words immediately before a closing verb."""
    words = _WORD.findall(line[:start])[-3:]
    return any(
        word.lower() in {"not", "never"} or word.lower().endswith("n't")
        for word in words
    )


def check_text(text: str) -> list[Finding]:
    """Find negated or hedged closing keywords followed by GitHub references."""
    findings: list[Finding] = []
    for line_number, line in enumerate(text.splitlines(), start=1):
        for match in _MATCH.finditer(line):
            start = match.start()
            negated = _is_negated(line, start)
            hedged = any(
                word.lower() in _HEDGES for word in _WORD.findall(line[:start])[-3:]
            )
            if not (negated or hedged):
                continue

            reference = match.group("reference")
            message = f"GitHub will close {reference} at merge."
            if negated:
                message += " GitHub ignores the negation."
            else:
                message += " GitHub ignores the hedge."

            findings.append(
                Finding(
                    rule="closing-keyword-in-prose",
                    line=line_number,
                    column=start + 1,
                    message=message,
                )
            )

    return findings
