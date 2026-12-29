from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from merge_traps.rules.merged_branch import check_branch


PULLS_URL = (
    "https://api.github.com/repos/octo/merge-traps/pulls?"
    "state=all&head=octo%3Afeature&per_page=100&page=1"
)
BRANCH_URL = "https://api.github.com/repos/octo/merge-traps/branches/feature"
BASE_PULLS_URL = (
    "https://api.github.com/repos/octo/merge-traps/pulls?"
    "state=all&base=feature&per_page=1"
)


class FakeGitHub:
    def __init__(self, data: dict[str, tuple[int, Any]]):
        self.data = data
        self.calls: list[tuple[str, dict[str, str]]] = []

    def fetch(self, url: str, headers: dict[str, str]) -> tuple[int, bytes]:
        self.calls.append((url, headers))
        if url not in self.data:
            raise AssertionError(f"unexpected URL: {url}")
        status, payload = self.data[url]
        return status, json.dumps(payload).encode()


@pytest.mark.parametrize("count", [1, 2])
def test_merged_pr_with_later_commits_reports_push_after_merge(count: int) -> None:
    comparison_url = (
        "https://api.github.com/repos/octo/merge-traps/compare/abc123...def456"
    )
    github = FakeGitHub(
        {
            PULLS_URL: (
                200,
                [
                    {
                        "number": 17,
                        "state": "closed",
                        "merged_at": "2024-01-02T03:04:05Z",
                        "base": {"ref": "main"},
                        "head": {"sha": "abc123"},
                    }
                ],
            ),
            BRANCH_URL: (200, {"commit": {"sha": "def456"}}),
            comparison_url: (200, {"ahead_by": count}),
            BASE_PULLS_URL: (200, []),
        }
    )

    findings = check_branch(
        "octo/merge-traps", "feature", token="fake-token", fetch=github.fetch
    )

    assert github.calls == [
        (url, {"Authorization": "Bearer fake-token"})
        for url in (PULLS_URL, BRANCH_URL, comparison_url, BASE_PULLS_URL)
    ]
    assert len(findings) == 1
    finding = findings[0]
    assert finding.rule == "pushed-after-merge"
    assert finding.line == 0
    assert finding.column == 0
    assert (
        f"{count} {'commit was' if count == 1 else 'commits were'}" in finding.message
    )
    assert "PR #17" in finding.message
    assert "2024-01-02T03:04:05Z" in finding.message
    assert "main" in finding.message
    assert "not part of what merged" in finding.message


@pytest.mark.parametrize("state", ["open", "closed"])
def test_branch_used_as_pr_base_yields_no_finding(state: str) -> None:
    comparison_url = (
        "https://api.github.com/repos/octo/merge-traps/compare/abc123...def456"
    )
    github = FakeGitHub(
        {
            PULLS_URL: (
                200,
                [
                    {
                        "number": 17,
                        "state": "closed",
                        "merged_at": "2024-01-02T03:04:05Z",
                        "base": {"ref": "main"},
                        "head": {"sha": "abc123"},
                    }
                ],
            ),
            BRANCH_URL: (200, {"commit": {"sha": "def456"}}),
            comparison_url: (200, {"ahead_by": 1}),
            BASE_PULLS_URL: (200, [{"number": 19, "state": state}]),
        }
    )

    assert check_branch("octo/merge-traps", "feature", fetch=github.fetch) == []
    assert github.calls == [
        (PULLS_URL, {}),
        (BRANCH_URL, {}),
        (comparison_url, {}),
        (BASE_PULLS_URL, {}),
    ]


def test_merged_pr_matching_head_yields_no_finding() -> None:
    github = FakeGitHub(
        {
            PULLS_URL: (
                200,
                [
                    {
                        "number": 18,
                        "state": "closed",
                        "merged_at": "2024-01-02T03:04:05Z",
                        "base": {"ref": "main"},
                        "head": {"sha": "abc123"},
                    }
                ],
            ),
            BRANCH_URL: (200, {"commit": {"sha": "abc123"}}),
        }
    )

    assert check_branch("octo/merge-traps", "feature", fetch=github.fetch) == []
    assert github.calls == [(PULLS_URL, {}), (BRANCH_URL, {})]


def test_deleted_branch_yields_no_finding() -> None:
    github = FakeGitHub(
        {
            PULLS_URL: (
                200,
                [
                    {
                        "number": 18,
                        "state": "closed",
                        "merged_at": "2024-01-02T03:04:05Z",
                        "base": {"ref": "main"},
                        "head": {"sha": "abc123"},
                    }
                ],
            ),
            BRANCH_URL: (404, {"message": "Not Found"}),
        }
    )

    assert check_branch("octo/merge-traps", "feature", fetch=github.fetch) == []
    assert github.calls == [(PULLS_URL, {}), (BRANCH_URL, {})]


def test_open_pr_yields_no_finding() -> None:
    github = FakeGitHub(
        {
            PULLS_URL: (
                200,
                [
                    {
                        "number": 18,
                        "state": "closed",
                        "merged_at": "2024-01-02T03:04:05Z",
                        "base": {"ref": "main"},
                        "head": {"sha": "abc123"},
                    },
                    {
                        "number": 19,
                        "state": "open",
                        "merged_at": None,
                        "base": {"ref": "main"},
                        "head": {"sha": "def456"},
                    },
                ],
            ),
        }
    )

    assert check_branch("octo/merge-traps", "feature", fetch=github.fetch) == []
    assert github.calls == [(PULLS_URL, {})]


@pytest.mark.parametrize("numbers", [[20], [20, 21]])
def test_closed_unmerged_prs_yield_no_finding(numbers: list[int]) -> None:
    github = FakeGitHub(
        {
            PULLS_URL: (
                200,
                [
                    {
                        "number": number,
                        "state": "closed",
                        "merged_at": None,
                        "base": {"ref": "main"},
                        "head": {"sha": "abc123"},
                    }
                    for number in numbers
                ],
            ),
        }
    )

    assert check_branch("octo/merge-traps", "feature", fetch=github.fetch) == []
    assert github.calls == [(PULLS_URL, {})]


def test_unreadable_repository_raises_on_pulls_404() -> None:
    github = FakeGitHub({PULLS_URL: (404, {"message": "Not Found"})})

    with pytest.raises(Exception, match="GITHUB_TOKEN") as error:
        check_branch("octo/merge-traps", "feature", fetch=github.fetch)

    assert error.value.code == 404
    assert github.calls == [(PULLS_URL, {})]


def test_distinct_head_with_zero_ahead_yields_no_finding() -> None:
    comparison_url = (
        "https://api.github.com/repos/octo/merge-traps/compare/abc123...def456"
    )
    github = FakeGitHub(
        {
            PULLS_URL: (
                200,
                [
                    {
                        "number": 17,
                        "state": "closed",
                        "merged_at": "2024-01-02T03:04:05Z",
                        "base": {"ref": "main"},
                        "head": {"sha": "abc123"},
                    }
                ],
            ),
            BRANCH_URL: (200, {"commit": {"sha": "def456"}}),
            comparison_url: (200, {"ahead_by": 0}),
        }
    )

    assert check_branch("octo/merge-traps", "feature", fetch=github.fetch) == []
    assert github.calls == [
        (PULLS_URL, {}),
        (BRANCH_URL, {}),
        (comparison_url, {}),
    ]
