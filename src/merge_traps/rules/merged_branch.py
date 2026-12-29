"""Detect commits pushed to a branch after its latest merged pull request."""

from __future__ import annotations

from urllib.error import HTTPError
from urllib.parse import quote, urlencode

from merge_traps import Finding
from merge_traps.github_api import get_json


def _sha(value: object) -> str | None:
    if not isinstance(value, dict):
        return None
    sha = value.get("sha")
    if isinstance(sha, str):
        return sha
    return _sha(value.get("commit")) or _sha(value.get("object"))


def check_branch(
    repo: str, branch: str, token: str | None = None, fetch=None
) -> list[Finding]:
    """Report commits added to a branch after its latest pull request merged."""
    base = f"repos/{quote(repo, safe='/')}"
    owner = repo.split("/", 1)[0]
    pulls: list[dict] = []
    page = 1

    while True:
        query = urlencode(
            {
                "state": "all",
                "head": f"{owner}:{branch}",
                "per_page": 100,
                "page": page,
            }
        )
        result = get_json(f"{base}/pulls?{query}", token, fetch=fetch)
        if result is None:
            raise HTTPError(
                f"https://api.github.com/{base}/pulls",
                404,
                "repository not found or cannot be read without a token; set GITHUB_TOKEN",
                None,
                None,
            )
        if not isinstance(result, list):
            break
        pulls.extend(pr for pr in result if isinstance(pr, dict))
        if len(result) < 100:
            break
        page += 1

    if any(pr.get("state") == "open" for pr in pulls):
        return []

    merged = [pr for pr in pulls if pr.get("merged_at") and _sha(pr.get("head"))]
    if not merged:
        return []

    latest = max(merged, key=lambda pr: pr["merged_at"])
    merged_sha = _sha(latest["head"])

    branch_state = get_json(
        f"{base}/branches/{quote(branch, safe='')}", token, fetch=fetch
    )
    if not isinstance(branch_state, dict):
        return []

    head_sha = _sha(branch_state)
    if not head_sha or head_sha == merged_sha:
        return []

    comparison = get_json(
        f"{base}/compare/{merged_sha}...{head_sha}", token, fetch=fetch
    )
    if not isinstance(comparison, dict):
        return []

    ahead_by = comparison.get("ahead_by")
    if not isinstance(ahead_by, int) or ahead_by <= 0:
        return []

    base_query = urlencode({"state": "all", "base": branch, "per_page": 1})
    base_pulls = get_json(f"{base}/pulls?{base_query}", token, fetch=fetch)
    if isinstance(base_pulls, list) and base_pulls:
        return []

    number = latest["number"]
    merged_at = latest["merged_at"]
    base_ref = latest["base"]["ref"]
    return [
        Finding(
            rule="pushed-after-merge",
            line=0,
            column=0,
            message=(
                f"{ahead_by} {'commit was' if ahead_by == 1 else 'commits were'} "
                f"pushed after PR #{number} merged at "
                f"{merged_at} into {base_ref}; those commits are not part of what merged."
            ),
        )
    ]
