from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from merge_traps.rules.stale_base import check_range


_INITIAL = "2024-01-01T00:00:00+00:00"
_BASE = "2024-01-02T00:00:00+00:00"
_MAIN_UPDATE = "2024-01-03T00:00:00+00:00"
_FEATURE = "2024-01-04T00:00:00+00:00"
_MERGE = "2024-01-05T00:00:00+00:00"
_AFTER_MERGE = "2024-01-06T00:00:00+00:00"
_PARSER = (
    "def parse():\n"
    "    value = 1\n"
    "    value += 2\n"
    "    value += 3\n"
    "    return value\n"
    "# parser ready\n"
)


def _git(repo: Path, *args: str, date: str | None = None) -> str:
    env = {
        "GIT_AUTHOR_NAME": "Test",
        "GIT_AUTHOR_EMAIL": "test@example.com",
        "GIT_COMMITTER_NAME": "Test",
        "GIT_COMMITTER_EMAIL": "test@example.com",
    }
    if date is not None:
        env["GIT_AUTHOR_DATE"] = date
        env["GIT_COMMITTER_DATE"] = date

    result = subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
        env={**subprocess.os.environ, **env},
    )
    return result.stdout


def _init_repo(repo: Path) -> None:
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.name", "Test")
    _git(repo, "config", "user.email", "test@example.com")


def _commit(repo: Path, path: str, content: str, message: str, date: str) -> str:
    file_path = repo / path
    file_path.parent.mkdir(parents=True, exist_ok=True)
    file_path.write_text(content, encoding="utf-8")
    _git(repo, "add", path)
    _git(repo, "commit", "-m", message, date=date)
    return _git(repo, "rev-parse", "HEAD").strip()


@pytest.fixture()
def repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    _init_repo(repo)
    _commit(repo, "app.py", "alpha\nbeta\ngamma\n", "Initial commit", _INITIAL)
    return repo


def test_stale_base_reports_later_main_deletion(repo: Path) -> None:
    _commit(repo, "parser.py", _PARSER, "Add parser (#12)", _MAIN_UPDATE)
    _git(repo, "switch", "-c", "feature")
    _commit(repo, "parser.py", "", "Remove parser", _FEATURE)

    findings = check_range(repo, "main", "feature", created_at=_BASE)

    assert len(findings) == 1
    assert findings[0].rule == "stale-base-removal"
    assert findings[0].path == "parser.py"
    assert findings[0].line == 1
    assert findings[0].count == 6
    assert "#12" in findings[0].message
    assert "Add parser (#12)" in findings[0].message


def test_stale_base_suppresses_by_body_and_message(repo: Path) -> None:
    landing = _commit(repo, "parser.py", _PARSER, "Add parser (#12)", _MAIN_UPDATE)
    _git(repo, "switch", "-c", "feature")
    _commit(repo, "parser.py", "", f"Remove parser {landing[:10]}", _FEATURE)

    assert check_range(repo, "main", "feature", created_at=_BASE) == []

    _git(repo, "commit", "--amend", "-m", "Remove parser", date=_FEATURE)
    assert (
        check_range(repo, "main", "feature", created_at=_BASE, body="reverts #12") == []
    )
    assert len(check_range(repo, "main", "feature", created_at=_BASE)) == 1


def test_stale_base_cutoff_uses_branch_point(repo: Path) -> None:
    _commit(repo, "parser.py", _PARSER, "Add parser (#12)", _BASE)
    _git(repo, "switch", "-c", "feature")
    _commit(repo, "parser.py", "", "Remove parser", _FEATURE)

    assert check_range(repo, "main", "feature", created_at=_MAIN_UPDATE) == []


def test_stale_base_ignores_lines_added_and_removed_only_on_head(repo: Path) -> None:
    _git(repo, "switch", "-c", "feature")
    _commit(repo, "parser.py", _PARSER, "Add temporary parser", _MAIN_UPDATE)
    _commit(repo, "parser.py", "", "Remove temporary parser", _FEATURE)

    assert check_range(repo, "main", "feature", created_at=_BASE) == []


def test_stale_base_ignores_lines_not_deleted_from_merge_base(repo: Path) -> None:
    _commit(repo, "parser.py", _PARSER, "Add parser (#12)", _MAIN_UPDATE)
    _git(repo, "switch", "-c", "feature")
    _commit(repo, "app.py", "feature\n", "Feature work", _FEATURE)
    _git(repo, "switch", "main")
    _commit(repo, "parser.py", "", "Remove parser from main", _MERGE)

    assert check_range(repo, "main", "feature", created_at=_BASE) == []


def test_stale_base_does_not_suppress_unrelated_landing(repo: Path) -> None:
    _commit(repo, "parser.py", _PARSER, "Add parser (#12)", _MAIN_UPDATE)
    _git(repo, "switch", "-c", "feature")
    _commit(repo, "parser.py", "", "Remove parser", _FEATURE)

    assert (
        len(check_range(repo, "main", "feature", created_at=_BASE, body="stale base"))
        == 1
    )


def test_stale_base_reports_five_substantive_lines(repo: Path) -> None:
    _commit(
        repo,
        "parser.py",
        "one\ntwo\nthree\nfour\nfive\n",
        "Add parser (#12)",
        _MAIN_UPDATE,
    )
    _git(repo, "switch", "-c", "feature")
    _commit(repo, "parser.py", "", "Remove parser", _FEATURE)

    findings = check_range(repo, "main", "feature", created_at=_BASE)

    assert len(findings) == 1
    assert findings[0].count == 5
    assert "#12" in findings[0].message


@pytest.mark.parametrize(
    "content",
    [
        "one\ntwo\nthree\nfour\n",
        "one\ntwo\nthree\n\n\n\n",
        "one\ntwo\nthree\n{}\n[]\n()\n",
    ],
)
def test_stale_base_filters_short_blank_and_bracket_only_groups(
    repo: Path, content: str
) -> None:
    _commit(repo, "parser.py", content, "Add parser (#12)", _MAIN_UPDATE)
    _git(repo, "switch", "-c", "feature")
    _commit(repo, "parser.py", "", "Remove parser", _FEATURE)

    assert check_range(repo, "main", "feature", created_at=_BASE) == []


def test_stale_base_attributes_merge_commit_history(repo: Path) -> None:
    _git(repo, "switch", "-c", "contributor")
    _commit(repo, "parser.py", _PARSER, "Add parser", _MAIN_UPDATE)
    _git(repo, "switch", "main")
    _git(
        repo,
        "merge",
        "--no-ff",
        "contributor",
        "-m",
        "Merge pull request #12 from contributor",
        date=_MERGE,
    )
    merge_sha = _git(repo, "rev-parse", "HEAD").strip()
    _git(repo, "switch", "-c", "feature")
    _commit(repo, "parser.py", "", "Remove parser", _AFTER_MERGE)

    findings = check_range(repo, "main", "feature", created_at=_BASE)

    assert len(findings) == 1
    assert findings[0].commit == merge_sha
    assert findings[0].count == 6
    assert "#12" in findings[0].message
    assert "Merge pull request #12" in findings[0].message
