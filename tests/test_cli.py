from __future__ import annotations

import io
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from merge_traps import Finding, __version__
from merge_traps import cli
from merge_traps.cli import main


def test_main_version(capsys):
    exit_code = main(["--version"])

    captured = capsys.readouterr()
    assert exit_code == 0
    assert captured.out == f"merge-traps {__version__}\n"
    assert captured.err == ""


def test_main_reads_stdin_and_formats_findings(monkeypatch, capsys):
    monkeypatch.setattr("sys.stdin", io.StringIO("Partially fixes #12.\n"))

    exit_code = main(["pr-body", "-"])

    captured = capsys.readouterr()
    assert exit_code == 1
    assert captured.out == (
        "1:11 closing-keyword-in-prose GitHub will close #12 at merge. GitHub ignores the hedge.\n"
    )
    assert captured.err == ""


def test_main_returns_0_for_clean_input(tmp_path, capsys):
    path = tmp_path / "body.txt"
    path.write_text("No closing language here.\n", encoding="utf-8")

    exit_code = main(["pr-body", str(path)])

    captured = capsys.readouterr()
    assert exit_code == 0
    assert captured.out == ""
    assert captured.err == ""


def test_main_returns_2_for_missing_file(capsys):
    exit_code = main(["pr-body", "missing-file.txt"])

    captured = capsys.readouterr()
    assert exit_code == 2
    assert captured.out == ""
    assert captured.err != ""


def test_main_formats_multiple_findings_per_line(capsys, monkeypatch):
    text = "Resolved by close and fixes."
    monkeypatch.setattr("sys.stdin", io.StringIO(text))
    with patch.object(cli, "check_text", autospec=True) as check:
        check.return_value = [
            Finding(
                rule="closing-keyword-in-prose",
                line=1,
                column=13,
                message="First finding.",
            ),
            Finding(
                rule="closing-keyword-in-prose",
                line=1,
                column=23,
                message="Second finding.",
            ),
        ]

        exit_code = main(["pr-body"])

        check.assert_called_once_with(text)

    captured = capsys.readouterr()
    assert exit_code == 1
    assert captured.out == (
        "1:13 closing-keyword-in-prose First finding.\n"
        "1:23 closing-keyword-in-prose Second finding.\n"
    )
    assert captured.err == ""


def test_workflows_reports_findings_with_file_line_and_column(tmp_path, capsys):
    workflow = tmp_path / "ci.yml"
    finding = SimpleNamespace(
        path=workflow,
        line=5,
        column=3,
        rule="gate-skipped-on-failure",
        message="Gate can be skipped.",
    )
    with patch.object(
        cli, "check_workflows", autospec=True, return_value=[finding]
    ) as check:
        exit_code = main(["workflows", str(tmp_path)])

    check.assert_called_once_with(tmp_path, required=[])
    captured = capsys.readouterr()
    assert exit_code == 1
    assert captured.out == (
        f"{workflow}:5:3 gate-skipped-on-failure Gate can be skipped.\n"
    )
    assert captured.err == ""


def test_workflows_reports_actual_columns_for_both_gate_rules(tmp_path, capsys):
    workflow = tmp_path / "ci.yml"
    workflow.write_text(
        """jobs:
  skipped:
    needs: test
    steps:
      - run: echo "${{ needs.test.result }}"
  cancelled:
    needs: test
    if: always()
    steps:
      - run: test "${{ needs.test.result }}" != "failure"
""",
        encoding="utf-8",
    )

    exit_code = main(["workflows", str(tmp_path)])

    captured = capsys.readouterr()
    assert exit_code == 1
    assert captured.out == (
        f"{workflow}:2:3 gate-skipped-on-failure "
        "Gate 'skipped' is skipped when a needed job fails; "
        "GitHub then reports it as passing.\n"
        f"{workflow}:6:3 gate-ignores-cancelled "
        "Gate 'cancelled' can pass when a needed job is cancelled.\n"
    )
    assert captured.err == ""


def test_workflows_returns_0_for_clean_workflow(tmp_path, capsys):
    with patch.object(cli, "check_workflows", autospec=True, return_value=[]) as check:
        exit_code = main(["workflows", str(tmp_path)])

    check.assert_called_once_with(tmp_path, required=[])
    captured = capsys.readouterr()
    assert exit_code == 0
    assert captured.out == ""
    assert captured.err == ""


def test_workflows_passes_required_names(tmp_path, capsys):
    with patch.object(cli, "check_workflows", autospec=True, return_value=[]) as check:
        exit_code = main(
            [
                "workflows",
                str(tmp_path),
                "--required",
                "Required Gate",
                "--required",
                "gate",
            ]
        )

    check.assert_called_once_with(tmp_path, required=["Required Gate", "gate"])
    captured = capsys.readouterr()
    assert exit_code == 0
    assert captured.out == ""
    assert captured.err == ""


def test_workflows_required_before_directory(tmp_path, capsys):
    workflow = tmp_path / "ci.yml"
    workflow.write_text("jobs:\n  gate:\n    needs: test\n", encoding="utf-8")

    exit_code = main(["workflows", "--required", "gate", str(tmp_path)])

    captured = capsys.readouterr()
    assert exit_code == 1
    assert captured.out == (
        f"{workflow}:2:3 gate-skipped-on-failure "
        "Gate 'gate' is skipped when a needed job fails; "
        "GitHub then reports it as passing.\n"
    )
    assert captured.err == ""


def test_workflows_unreadable_yaml_prints_one_line(tmp_path, capsys):
    workflow = tmp_path / "broken.yml"
    workflow.write_text("name: [unterminated\n", encoding="utf-8")

    exit_code = main(["workflows", str(tmp_path)])

    captured = capsys.readouterr()
    assert exit_code == 1
    assert len(captured.out.splitlines()) == 1
    assert captured.out.startswith(f"{workflow}:2:1 workflow-unreadable ")
    assert captured.err == ""


def test_workflows_returns_2_for_missing_directory(tmp_path, capsys):
    directory = tmp_path / "missing"
    with patch.object(
        cli,
        "check_workflows",
        autospec=True,
        side_effect=FileNotFoundError(str(directory)),
    ) as check:
        exit_code = main(["workflows", str(directory)])

    check.assert_called_once_with(directory, required=[])
    captured = capsys.readouterr()
    assert exit_code == 2
    assert captured.out == ""
    assert captured.err.startswith("merge-traps: ")


def test_branch_reports_findings_with_file_line_and_column(
    tmp_path, capsys, monkeypatch
):
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    finding = SimpleNamespace(
        path=Path("unused"),
        line=0,
        column=0,
        rule="pushed-after-merge",
        message=(
            "2 commits were pushed after PR #17 merged at 2026-01-02T03:04:05Z "
            "into main; those commits are not part of what merged."
        ),
    )
    with patch.object(
        cli, "check_branch", autospec=True, return_value=[finding]
    ) as check:
        exit_code = main(["branch", "--repo", "octo-org/octo-repo", "--branch", "main"])

    check.assert_called_once_with(
        "octo-org/octo-repo",
        "main",
        token=None,
    )
    captured = capsys.readouterr()
    assert exit_code == 1
    assert captured.out == (
        "0:0 pushed-after-merge "
        "2 commits were pushed after PR #17 merged at 2026-01-02T03:04:05Z "
        "into main; those commits are not part of what merged.\n"
    )
    assert captured.err == ""


def test_branch_forwards_github_token(monkeypatch, capsys):
    monkeypatch.setenv("GITHUB_TOKEN", "fake-token")
    with patch.object(cli, "check_branch", autospec=True, return_value=[]) as check:
        exit_code = main(
            ["branch", "--repo", "octo-org/octo-repo", "--branch", "feature"]
        )

    check.assert_called_once_with("octo-org/octo-repo", "feature", token="fake-token")
    captured = capsys.readouterr()
    assert exit_code == 0
    assert captured.out == ""
    assert captured.err == ""


def test_branch_returns_2_for_api_failure(capsys, monkeypatch):
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    with patch.object(cli, "check_branch", autospec=True) as check:
        check.side_effect = cli.HTTPError(
            url="https://api.github.com/repos/octo-org/octo-repo",
            code=500,
            msg="Internal Server Error",
            hdrs=None,
            fp=None,
        )

        exit_code = main(["branch", "--repo", "octo-org/octo-repo", "--branch", "main"])

    check.assert_called_once_with(
        "octo-org/octo-repo",
        "main",
        token=None,
    )
    captured = capsys.readouterr()
    assert exit_code == 2
    assert captured.out == ""
    assert captured.err == "merge-traps: HTTP 500\n"


def test_branch_returns_2_for_unreadable_repository(capsys, monkeypatch):
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    calls = []

    def fake_fetch(url, headers):
        calls.append((url, headers))
        return 404, b'{"message": "Not Found"}'

    real_check_branch = cli.check_branch
    with patch.object(
        cli,
        "check_branch",
        side_effect=lambda repo, branch, token: real_check_branch(
            repo, branch, token, fetch=fake_fetch
        ),
    ):
        exit_code = main(["branch", "--repo", "octo-org/octo-repo", "--branch", "main"])

    captured = capsys.readouterr()
    assert exit_code == 2
    assert captured.out == ""
    assert captured.err == (
        "merge-traps: HTTP 404: repository not found or cannot be read "
        "without a token; set GITHUB_TOKEN\n"
    )
    assert calls == [
        (
            "https://api.github.com/repos/octo-org/octo-repo/pulls?"
            "state=all&head=octo-org%3Amain&per_page=100&page=1",
            {},
        )
    ]


def test_branch_reports_github_rate_limit_message(capsys, monkeypatch):
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)

    def fake_fetch(url, headers):
        return 403, b'{"message": "API rate limit exceeded"}'

    real_check_branch = cli.check_branch
    with patch.object(
        cli,
        "check_branch",
        side_effect=lambda repo, branch, token: real_check_branch(
            repo, branch, token, fetch=fake_fetch
        ),
    ):
        exit_code = main(["branch", "--repo", "octo-org/octo-repo", "--branch", "main"])

    captured = capsys.readouterr()
    assert exit_code == 2
    assert captured.out == ""
    assert captured.err == "merge-traps: HTTP 403: API rate limit exceeded\n"


def test_stale_base_reports_finding_with_file_line_and_column(tmp_path, capsys):
    subprocess.run(["git", "init", "-q", "-b", "main", str(tmp_path)], check=True)

    def git(*args, date):
        subprocess.run(
            [
                "git",
                "-C",
                str(tmp_path),
                "-c",
                "user.name=Test",
                "-c",
                "user.email=test@example.com",
                *args,
            ],
            check=True,
            capture_output=True,
            env={
                **subprocess.os.environ,
                "GIT_AUTHOR_DATE": date,
                "GIT_COMMITTER_DATE": date,
            },
        )

    (tmp_path / "parser.py").write_text(
        "one\ntwo\nthree\nfour\nfive\nsix\n", encoding="utf-8"
    )
    git("add", "parser.py", date="2024-01-03T00:00:00+00:00")
    git("commit", "-m", "Add parser (#12)", date="2024-01-03T00:00:00+00:00")
    git("switch", "-c", "feature", date="2024-01-04T00:00:00+00:00")
    (tmp_path / "parser.py").write_text("", encoding="utf-8")
    git("commit", "-am", "Remove parser", date="2024-01-04T00:00:00+00:00")

    body_file = tmp_path / "body.txt"
    body_file.write_text("Reviewing the parser change.\n", encoding="utf-8")
    exit_code = main(
        [
            "stale-base",
            "--repo",
            str(tmp_path),
            "--base",
            "main",
            "--head",
            "feature",
            "--created-at",
            "2024-01-02T00:00:00Z",
            "--pr-body-file",
            str(body_file),
        ]
    )

    captured = capsys.readouterr()
    assert exit_code == 1
    assert captured.out == (
        "parser.py:1:1 stale-base-removal Stale-base removal: 6 lines "
        "in parser.py landed in #12 (Add parser (#12)) after PR creation\n"
    )
    assert captured.err == ""


def test_stale_base_reports_swapped_test(tmp_path, capsys):
    subprocess.run(["git", "init", "-q", "-b", "main", str(tmp_path)], check=True)

    def git(*args):
        subprocess.run(
            [
                "git",
                "-C",
                str(tmp_path),
                "-c",
                "user.name=Test",
                "-c",
                "user.email=test@example.com",
                *args,
            ],
            check=True,
            capture_output=True,
        )

    test_file = tmp_path / "test_parser.py"
    old_body = "".join(f"    assert value_{index} == {index}\n" for index in range(10))
    new_body = "".join(
        f"    result_{index} = make_{index}(100)\n" for index in range(10)
    )
    test_file.write_text(f"def test_parser():\n{old_body}", encoding="utf-8")
    git("add", "test_parser.py")
    git("commit", "-m", "Add parser test")
    git("switch", "-c", "feature")
    test_file.write_text(f"def test_parser():\n{new_body}", encoding="utf-8")
    git("commit", "-am", "Change parser test")

    exit_code = main(
        ["stale-base", "--repo", str(tmp_path), "--base", "main", "--head", "feature"]
    )

    captured = capsys.readouterr()
    assert exit_code == 1
    assert (
        "test_parser.py:1:1 test-body-swapped Test `test_parser` body changed "
        "(0% overlap)"
    ) in captured.out
    assert captured.err == ""


def test_stale_base_returns_2_for_unknown_ref(tmp_path, capsys):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subprocess.run(
        [
            "git",
            "-C",
            str(tmp_path),
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.com",
            "commit",
            "--allow-empty",
            "-qm",
            "Initial",
        ],
        check=True,
    )

    exit_code = main(
        [
            "stale-base",
            "--repo",
            str(tmp_path),
            "--base",
            "unknown-ref",
            "--head",
            "HEAD",
        ]
    )

    captured = capsys.readouterr()
    assert exit_code == 2
    assert captured.out == ""
    assert captured.err.startswith("merge-traps: ")
    assert "full git history" in captured.err


def test_main_returns_2_for_usage_error(capsys):
    exit_code = main(["unknown-command"])

    captured = capsys.readouterr()
    assert exit_code == 2
    assert captured.out == ""
    assert captured.err != ""
