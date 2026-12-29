from __future__ import annotations

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from merge_traps.rules.skipped_gate import check_workflow, check_workflows


def write_workflow(
    root: Path,
    name: str,
    content: str,
    *,
    relative_dir: str = "",
) -> Path:
    path = root / relative_dir / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def test_skipped_gate_detects_jobs_skipped_by_failures_and_respects_required_jobs(
    tmp_path: Path,
) -> None:
    workflow = write_workflow(
        tmp_path,
        "workflow.yml",
        """
name: ci
on: [push]
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - run: echo build
  test:
    runs-on: ubuntu-latest
    needs: build
    if: failure()
    steps:
      - run: echo test
  deploy:
    runs-on: ubuntu-latest
    needs: [build, test]
    steps:
      - run: echo "${{ needs.test.result }}"
  notify:
    runs-on: ubuntu-latest
    needs: [build, test]
    if: ${{ !cancelled() }}
    steps:
      - run: echo notify
  cleanup:
    runs-on: ubuntu-latest
    needs: [build]
    steps:
      - run: echo cleanup
""".strip()
        + "\n",
    )

    findings = check_workflows(tmp_path, required=["cleanup"])

    assert [f.path for f in findings] == [workflow, workflow]
    assert [f.rule for f in findings] == [
        "gate-skipped-on-failure",
        "gate-skipped-on-failure",
    ]
    assert [f.line for f in findings] == [14, 25]
    assert [f.column for f in findings] == [3, 3]
    assert [f.message for f in findings] == [
        "Gate 'deploy' is skipped when a needed job fails; GitHub then reports it as passing.",
        "Gate 'cleanup' is skipped when a needed job fails; GitHub then reports it as passing.",
    ]


def test_skipped_gate_suppresses_always_and_not_cancelled_jobs_and_flags_non_gates(
    tmp_path: Path,
) -> None:
    workflow = write_workflow(
        tmp_path,
        "workflow.yml",
        """
name: ci
on: [push]
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - run: echo build
  gate:
    runs-on: ubuntu-latest
    needs: build
    if: always()
    steps:
      - run: echo "${{ needs.build.result }}"
  safe:
    runs-on: ubuntu-latest
    needs: build
    if: ${{ !cancelled() }}
    steps:
      - run: echo "${{ needs.build.result }}"
  plain:
    runs-on: ubuntu-latest
    needs: build
    if: github.ref == 'refs/heads/main'
    steps:
      - run: echo plain
  risky:
    runs-on: ubuntu-latest
    needs: build
    steps:
      - run: echo "${{ needs.build.result }}"
""".strip()
        + "\n",
    )

    findings = check_workflows(tmp_path)

    assert [f.path for f in findings] == [workflow]
    assert [f.rule for f in findings] == ["gate-skipped-on-failure"]
    assert [f.line for f in findings] == [26]
    assert [f.column for f in findings] == [3]
    assert [f.message for f in findings] == [
        "Gate 'risky' is skipped when a needed job fails; GitHub then reports it as passing."
    ]


def test_skipped_gate_continues_past_unreadable_yaml_and_keeps_directory_order(
    tmp_path: Path,
) -> None:
    early = write_workflow(
        tmp_path,
        "a-early.yml",
        """
name: early
on: [push]
jobs:
  cleanup:
    runs-on: ubuntu-latest
    needs: build
    steps:
      - run: echo cleanup
""".strip()
        + "\n",
    )
    bad = write_workflow(tmp_path, "broken.yml", "name: [unterminated\n")
    late = write_workflow(
        tmp_path,
        "z-late.yaml",
        """
name: late
on: [push]
jobs:
  deploy:
    runs-on: ubuntu-latest
    needs: build
    if: always()
    steps:
      - run: test "${{ needs.build.result }}" != "failure"
""".strip()
        + "\n",
    )

    findings = check_workflows(tmp_path, required=["cleanup"])

    assert [f.path for f in findings] == [early, bad, late]
    assert [f.rule for f in findings] == [
        "gate-skipped-on-failure",
        "workflow-unreadable",
        "gate-ignores-cancelled",
    ]
    assert [f.line for f in findings] == [4, 2, 4]
    assert [f.column for f in findings] == [3, 1, 3]
    assert findings[0].message == (
        "Gate 'cleanup' is skipped when a needed job fails; "
        "GitHub then reports it as passing."
    )
    assert findings[1].message.startswith("Cannot read workflow:")
    assert findings[2].message == (
        "Gate 'deploy' can pass when a needed job is cancelled."
    )


def test_workflows_scans_given_directory_even_with_workflows_child(
    tmp_path: Path,
) -> None:
    direct = write_workflow(
        tmp_path,
        "direct.yml",
        "jobs:\n  gate:\n    needs: test\n",
    )
    write_workflow(
        tmp_path,
        "child.yml",
        "jobs:\n  gate:\n    needs: test\n",
        relative_dir=".github/workflows",
    )

    findings = check_workflows(tmp_path, required=["gate"])

    assert [f.path for f in findings] == [direct]
    assert [f.rule for f in findings] == ["gate-skipped-on-failure"]


def test_failure_function_is_not_a_failed_result(tmp_path: Path) -> None:
    workflow = write_workflow(
        tmp_path,
        "failure-function.yml",
        """jobs:
  gate:
    needs: test
    if: always()
    steps:
      - run: echo "${{ needs.test.result }} ${{ failure() }}"
""",
    )

    assert check_workflow(workflow) == []


def test_unrelated_failure_text_does_not_flag_protected_gate(tmp_path: Path) -> None:
    workflow = write_workflow(
        tmp_path,
        "protected.yml",
        """jobs:
  gate:
    needs: test
    if: always()
    steps:
      - run: echo failure
""",
    )

    assert check_workflow(workflow, required=["gate"]) == []


def test_unrelated_success_or_cancelled_does_not_hide_cancelled_gate(
    tmp_path: Path,
) -> None:
    workflow = write_workflow(
        tmp_path,
        "cancelled.yml",
        """jobs:
  logged_success:
    needs: test
    if: always()
    steps:
      - run: echo "lint success"
      - run: test "${{ needs.test.result }}" != "failure"
  step_success:
    needs: test
    if: always()
    steps:
      - if: success()
        run: test "${{ needs.test.result }}" != "failure"
  logged_cancelled:
    needs: test
    if: always()
    steps:
      - run: echo cancelled
      - run: test "${{ needs.test.result }}" != "failure"
""",
    )

    findings = check_workflow(workflow)

    assert [f.rule for f in findings] == ["gate-ignores-cancelled"] * 3
    assert [f.line for f in findings] == [2, 8, 14]


def test_required_job_name_makes_job_a_gate(tmp_path: Path) -> None:
    workflow = write_workflow(
        tmp_path,
        "named.yml",
        """
jobs:
  verify:
    name: Required Gate
    needs: build
    runs-on: ubuntu-latest
    steps:
      - run: echo verify
""".strip()
        + "\n",
    )

    findings = check_workflow(workflow, required=["Required Gate"])

    assert [f.path for f in findings] == [workflow]
    assert [f.rule for f in findings] == ["gate-skipped-on-failure"]
    assert [f.line for f in findings] == [2]
    assert [f.column for f in findings] == [3]


def test_if_only_result_read_does_not_make_job_a_gate(tmp_path: Path) -> None:
    workflow = write_workflow(
        tmp_path,
        "if-only.yml",
        """jobs:
  verify:
    needs: build
    if: needs.build.result == 'success'
    steps:
      - run: echo verify
""",
    )

    assert check_workflow(workflow) == []


def test_required_job_with_if_only_result_read_is_a_gate(tmp_path: Path) -> None:
    workflow = write_workflow(
        tmp_path,
        "required-if-only.yml",
        """jobs:
  verify:
    needs: build
    if: needs.build.result == 'success'
    steps:
      - run: echo verify
""",
    )

    findings = check_workflow(workflow, required=["verify"])

    assert [f.rule for f in findings] == ["gate-skipped-on-failure"]
    assert [f.path for f in findings] == [workflow]
    assert [f.line for f in findings] == [2]


def test_step_result_read_without_if_makes_job_a_gate(tmp_path: Path) -> None:
    workflow = write_workflow(
        tmp_path,
        "step-result.yml",
        """jobs:
  verify:
    needs: build
    steps:
      - run: echo "${{ needs.build.result }}"
""",
    )

    findings = check_workflow(workflow)

    assert [f.rule for f in findings] == ["gate-skipped-on-failure"]
    assert [f.path for f in findings] == [workflow]
    assert [f.line for f in findings] == [2]
