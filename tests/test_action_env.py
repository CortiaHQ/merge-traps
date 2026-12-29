from __future__ import annotations

from merge_traps.action_env import branch_target


def test_branch_target_for_push_event() -> None:
    assert branch_target(
        {
            "EVENT_NAME": "push",
            "GITHUB_REPOSITORY": "owner/repo",
            "GITHUB_REF_NAME": "feature",
        }
    ) == ("owner/repo", "feature")


def test_branch_target_for_pull_request_event() -> None:
    assert (
        branch_target(
            {
                "EVENT_NAME": "pull_request",
                "GITHUB_REPOSITORY": "owner/repo",
                "GITHUB_REF_NAME": "feature",
            }
        )
        is None
    )


def test_branch_target_for_empty_repository_push_event() -> None:
    assert (
        branch_target(
            {
                "EVENT_NAME": "push",
                "GITHUB_REPOSITORY": "",
                "GITHUB_REF_NAME": "feature",
            }
        )
        is None
    )


def test_branch_target_for_empty_branch_name_push_event() -> None:
    assert (
        branch_target(
            {
                "EVENT_NAME": "push",
                "GITHUB_REPOSITORY": "owner/repo",
                "GITHUB_REF_NAME": "",
            }
        )
        is None
    )
