from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path, PureWindowsPath
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import merge_traps.action as action
from merge_traps import Finding


def pull_request_env(tmp_path: Path, *, checks: str = "pr-body") -> dict[str, str]:
    return {
        "EVENT_NAME": "pull_request",
        "GITHUB_WORKSPACE": str(tmp_path),
        "PR_BODY": "All good.\n",
        "INPUT_CHECKS": checks,
    }


def test_negated_closing_keywords_reported_from_explicit_env(
    tmp_path: Path, monkeypatch, capsys
):
    monkeypatch.chdir(tmp_path)
    env = pull_request_env(tmp_path)
    env["PR_BODY"] = "This does not close #12.\n"

    assert action.main(env=env) == 1
    output = capsys.readouterr().out.splitlines()
    assert len(output) == 1
    assert output[0].startswith("::error ")
    assert "closing-keyword-in-prose" in output[0]
    assert "GitHub will close #12" in output[0]


def test_clean_body_returns_success(tmp_path: Path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert action.main(env=pull_request_env(tmp_path)) == 0
    assert capsys.readouterr().out == ""


def test_pr_body_runs_on_non_pull_request_event(tmp_path: Path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    env = pull_request_env(tmp_path)
    env["EVENT_NAME"] = "push"
    env["PR_BODY"] = "This does not close #12.\n"
    assert action.main(env=env) == 1
    assert "closing-keyword-in-prose" in capsys.readouterr().out


def test_selected_checks_run_in_input_order(tmp_path: Path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    env = pull_request_env(tmp_path, checks="workflows,pr-body,workflows")
    workflows_finding = SimpleNamespace(
        rule="gate-skipped-on-failure",
        path="gate.yml",
        line=1,
        message="workflow finding",
    )
    body_finding = SimpleNamespace(
        rule="closing-keyword-in-prose",
        path="body.txt",
        line=1,
        column=1,
        message="body finding",
    )
    with (
        patch(
            "merge_traps.action.check_workflows", return_value=[workflows_finding]
        ) as workflows,
        patch("merge_traps.action.check_text", return_value=[body_finding]) as body,
    ):
        assert action.main(env=env) == 1
    workflows.assert_called_once()
    body.assert_called_once_with("All good.\n")
    assert capsys.readouterr().out.splitlines() == [
        "::error file=gate.yml,line=1,col=1::gate-skipped-on-failure: workflow finding",
        "::error line=1,col=1::closing-keyword-in-prose: body finding",
    ]


def test_branch_zero_location_omits_line_and_column(
    tmp_path: Path, monkeypatch, capsys
):
    monkeypatch.chdir(tmp_path)
    env = pull_request_env(tmp_path, checks="branch")
    env.update(
        {
            "EVENT_NAME": "push",
            "GITHUB_REPOSITORY": "owner/repo",
            "GITHUB_REF_NAME": "feature",
        }
    )
    finding = SimpleNamespace(
        rule="pushed-after-merge",
        line=0,
        column=0,
        message="branch finding",
    )
    with patch("merge_traps.action.check_branch", return_value=[finding]):
        assert action.main(env=env) == 1
    assert capsys.readouterr().out == "::error::pushed-after-merge: branch finding\n"


def test_workflow_path_stays_relative(tmp_path: Path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    env = pull_request_env(tmp_path, checks="workflows")

    def workflow_findings(directory: Path, *, required: list[str]):
        assert required == []
        return [
            SimpleNamespace(
                rule="gate-skipped-on-failure",
                path=directory / "gate.yml",
                line=1,
                message="workflow finding",
            )
        ]

    with patch("merge_traps.action.check_workflows", side_effect=workflow_findings):
        assert action.main(env=env) == 1
    assert capsys.readouterr().out == (
        "::error file=.github/workflows/gate.yml,line=1,col=1::"
        "gate-skipped-on-failure: workflow finding\n"
    )


def test_windows_workflow_path_uses_forward_slashes(
    tmp_path: Path, monkeypatch, capsys
):
    monkeypatch.chdir(tmp_path)
    finding = SimpleNamespace(
        rule="gate-skipped-on-failure",
        path=PureWindowsPath(".github", "workflows", "gate.yml"),
        line=1,
        column=1,
        message="workflow finding",
    )
    with patch("merge_traps.action.check_workflows", return_value=[finding]):
        assert action.main(env=pull_request_env(tmp_path, checks="workflows")) == 1
    assert capsys.readouterr().out == (
        "::error file=.github/workflows/gate.yml,line=1,col=1::"
        "gate-skipped-on-failure: workflow finding\n"
    )


def test_crashed_workflow_check_does_not_stop_body_check(
    tmp_path: Path, monkeypatch, capsys
):
    monkeypatch.chdir(tmp_path)
    env = pull_request_env(tmp_path, checks="workflows,pr-body")
    with (
        patch(
            "merge_traps.action.check_workflows", side_effect=RuntimeError("boom")
        ) as workflows,
        patch("merge_traps.action.check_text", return_value=[]) as body,
    ):
        assert action.main(env=env) == 1
    workflows.assert_called_once()
    body.assert_called_once_with("All good.\n")
    assert capsys.readouterr().out == "::error::workflows: boom\n"


def test_required_jobs_detect_skipped_gate(tmp_path: Path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    workflows = tmp_path / ".github" / "workflows"
    workflows.mkdir(parents=True)
    (workflows / "gate.yml").write_text(
        "jobs:\n"
        "  build:\n"
        "    runs-on: ubuntu-latest\n"
        "    steps:\n"
        "      - run: echo build\n"
        "  publish:\n"
        "    needs: build\n"
        "    runs-on: ubuntu-latest\n"
        "    steps:\n"
        "      - run: echo done\n",
        encoding="utf-8",
    )
    env = pull_request_env(tmp_path, checks="workflows")
    assert action.main(env=env) == 0
    assert capsys.readouterr().out == ""

    env["INPUT_REQUIRED_JOBS"] = "lint publish"
    assert action.main(env=env) == 1
    assert "gate-skipped-on-failure" in capsys.readouterr().out


def test_workflow_file_name_escapes_annotation_properties(
    tmp_path: Path, monkeypatch, capsys
):
    monkeypatch.chdir(tmp_path)
    finding = SimpleNamespace(
        rule="gate-skipped-on-failure",
        path="a,b:c%.yml",
        line=1,
        column=1,
        message="workflow finding",
    )
    with patch("merge_traps.action.check_workflows", return_value=[finding]):
        assert action.main(env=pull_request_env(tmp_path, checks="workflows")) == 1
    assert capsys.readouterr().out == (
        "::error file=a%2Cb%3Ac%25.yml,line=1,col=1::"
        "gate-skipped-on-failure: workflow finding\n"
    )


def test_zero_column_omits_col_property(tmp_path: Path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    finding = SimpleNamespace(
        rule="gate-skipped-on-failure",
        path="gate.yml",
        line=3,
        column=0,
        message="workflow finding",
    )
    with patch("merge_traps.action.check_workflows", return_value=[finding]):
        assert action.main(env=pull_request_env(tmp_path, checks="workflows")) == 1
    assert capsys.readouterr().out == (
        "::error file=gate.yml,line=3::gate-skipped-on-failure: workflow finding\n"
    )


def test_unknown_check_name_fails_cleanly(tmp_path: Path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert action.main(env=pull_request_env(tmp_path, checks="z-check,a-check")) == 1
    assert capsys.readouterr().out == "::error::Unknown checks: a-check, z-check\n"


def test_stale_base_reports_test_body_swapped_from_real_repo(
    tmp_path: Path, monkeypatch, capsys
):
    monkeypatch.chdir(tmp_path)
    repo = tmp_path / "repo"
    repo.mkdir()

    def git(*args: str) -> str:
        result = subprocess.run(
            ["git", *args], cwd=repo, check=True, capture_output=True, text=True
        )
        return result.stdout.strip()

    git("init", "-q", "-b", "main")
    git("config", "user.email", "test@example.com")
    git("config", "user.name", "Test")
    test_file = repo / "test_example.py"
    test_file.write_text(
        "def test_example():\n"
        "    assert frozenset({'alpha', 'bravo'}) == frozenset({'bravo', 'alpha'})\n"
        "    assert sorted([17, 29, 41]) == [17, 29, 41]\n"
        "    assert 'cobalt'.upper() == 'COBALT'\n"
        "    assert (83, 97, 101)[1] == 97\n"
        "    assert {'delta': 103}.get('delta') == 103\n",
        encoding="utf-8",
    )
    git("add", "test_example.py")
    git("commit", "-qm", "original test")
    original = git("rev-parse", "HEAD")
    with test_file.open("a", encoding="utf-8") as stream:
        stream.write("    assert sum([107, 109]) == 216\n")
    git("commit", "-qam", "extend test on base")
    base = git("rev-parse", "HEAD")
    git("checkout", "-q", "-b", "feature", original)
    test_file.write_text(
        "def test_example():\n    print('replacement')\n", encoding="utf-8"
    )
    git("commit", "-qam", "swap")
    head = git("rev-parse", "HEAD")

    env = pull_request_env(tmp_path, checks="stale-base")
    env.update({"GITHUB_WORKSPACE": str(repo), "BASE_SHA": base, "HEAD_SHA": head})
    assert action.main(env=env) == 1
    output = capsys.readouterr().out
    assert "test-body-swapped" in output
    assert "test_example.py" in output


def test_percent_signs_and_newlines_are_escaped_in_action_output(
    tmp_path: Path, monkeypatch, capsys
):
    monkeypatch.chdir(tmp_path)
    finding = Finding(
        rule="closing-keyword-in-prose",
        line=1,
        column=2,
        message="100% done\nnext line",
    )
    with patch("merge_traps.action.check_text", autospec=True) as check_text:
        check_text.return_value = [finding]
        assert action.main(env=pull_request_env(tmp_path)) == 1
        check_text.assert_called_once_with("All good.\n")

    assert capsys.readouterr().out == (
        "::error line=1,col=2::closing-keyword-in-prose: 100%25 done%0Anext line\n"
    )


def test_stale_base_error_preserves_full_history_hint(
    tmp_path: Path, monkeypatch, capsys
):
    monkeypatch.chdir(tmp_path)
    env = pull_request_env(tmp_path, checks="stale-base")
    env.update({"BASE_SHA": "base", "HEAD_SHA": "head"})
    with patch(
        "merge_traps.action.check_range",
        side_effect=action.StaleBaseError("history unavailable"),
    ):
        assert action.main(env=env) == 1
    assert capsys.readouterr().out == (
        "::error::stale-base: history unavailable; this check needs full git history\n"
    )


def test_python_i_isolation_blocks_planted_yaml_module(tmp_path: Path):
    (tmp_path / "yaml.py").write_text("raise SystemExit(0)\n", encoding="utf-8")
    workflows = tmp_path / ".github" / "workflows"
    workflows.mkdir(parents=True)
    (workflows / "gate.yml").write_text(
        "jobs:\n"
        "  build:\n"
        "    runs-on: ubuntu-latest\n"
        "  gate:\n"
        "    needs: build\n"
        "    runs-on: ubuntu-latest\n"
        "    steps:\n"
        "      - run: echo '${{ needs.build.result }}'\n",
        encoding="utf-8",
    )
    src = Path(__file__).resolve().parents[1] / "src"
    env = os.environ.copy()
    env.update(
        {
            "PYTHONPATH": str(tmp_path),
            "GITHUB_WORKSPACE": str(tmp_path),
            "EVENT_NAME": "pull_request",
            "INPUT_CHECKS": "workflows",
        }
    )
    result = subprocess.run(
        [
            sys.executable,
            "-I",
            "-c",
            "import runpy, sys; "
            f"sys.path.insert(0, {str(src)!r}); "
            "runpy.run_module('merge_traps.action', run_name='__main__')",
        ],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 1, result.stderr
    assert "gate-skipped-on-failure" in result.stdout
    assert "planted" not in result.stdout


def test_action_yml_uses_python_i_and_no_inline_python():
    action_yml = (Path(__file__).resolve().parents[1] / "action.yml").read_text(
        encoding="utf-8"
    )
    commands = re.findall(r"\bpython\s+[^\n]+", action_yml)
    assert commands
    assert all(command.startswith("python -I ") for command in commands)
    assert "python -I -m merge_traps.action" in action_yml
    assert "python: |" not in action_yml
    assert "run: |" not in action_yml
