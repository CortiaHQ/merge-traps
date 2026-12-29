"""Select a branch target from a GitHub Actions environment."""

from collections.abc import Mapping


def branch_target(env: Mapping[str, str]) -> tuple[str, str] | None:
    """Return the repository and ref name for a push event, if available."""
    if env.get("EVENT_NAME") != "push":
        return None

    repository = env.get("GITHUB_REPOSITORY", "")
    ref_name = env.get("GITHUB_REF_NAME", "")
    if not repository or not ref_name:
        return None

    return repository, ref_name
