"""Detect likely swaps of bodies between existing Python tests."""

from __future__ import annotations

import ast
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
import re

from merge_traps.rules.stale_base import _git


@dataclass(frozen=True)
class _Body:
    normalized: str
    tokens: tuple[str, ...]
    line: int


@dataclass(frozen=True)
class TestBodySwapFinding:
    __test__ = False

    path: str
    line: int
    message: str
    column: int = 1
    rule: str = "test-body-swapped"


def _test_bodies(source: str) -> dict[str, _Body]:
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return {}

    lines = source.splitlines()
    tests: dict[str, _Body] = {}

    def visit(node: ast.AST, prefix: str = "") -> None:
        if isinstance(node, ast.ClassDef):
            for child in node.body:
                visit(child, f"{prefix}{node.name}.")
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.name.startswith("test"):
                body = " ".join(" ".join(lines[node.lineno : node.end_lineno]).split())
                tests[f"{prefix}{node.name}"] = _Body(
                    body,
                    tuple(re.findall(r"[A-Za-z_]\w*|\d+", body)),
                    node.lineno,
                )
        else:
            for child in ast.iter_child_nodes(node):
                visit(child, prefix)

    visit(tree)
    return tests


def _declared_names(texts: str | list[str] | tuple[str, ...] | None) -> set[str]:
    if texts is None:
        return set()
    if isinstance(texts, str):
        texts = [texts]
    return {
        match.strip()
        for text in texts
        for match in re.findall(r"(?<!`)`([^`\n]+)`(?!`)", text)
    }


def check_sources(
    path: str,
    base_source: str,
    head_source: str,
    texts: str | list[str] | tuple[str, ...] = (),
) -> list[TestBodySwapFinding]:
    """Find existing tests whose bodies retain fewer than 30% of old tokens."""
    old = _test_bodies(base_source)
    new = _test_bodies(head_source)
    declarations = _declared_names(texts)
    findings: list[TestBodySwapFinding] = []

    for name in sorted(old.keys() & new.keys()):
        before, after = old[name], new[name]
        if (
            before.normalized == after.normalized
            or name.rsplit(".", 1)[-1] in declarations
        ):
            continue
        if len(before.tokens) < 20:
            continue
        common = sum((Counter(before.tokens) & Counter(after.tokens)).values())
        overlap = common / len(before.tokens)
        if overlap < 0.30:
            findings.append(
                TestBodySwapFinding(
                    path=path,
                    line=after.line,
                    message=(
                        f"Test `{name}` body changed ({overlap:.0%} overlap); "
                        "restore the test and add the new one beside it, or "
                        f"name `{name.rsplit('.', 1)[-1]}` in backticks to declare "
                        "the replacement."
                    ),
                )
            )
    return findings


def _is_test_file(path: str) -> bool:
    name = Path(path).name
    return name.endswith(".py") and (
        name.startswith("test_") or name.endswith("_test.py")
    )


def check_range(
    repo_dir: str | Path,
    base: str,
    head: str,
    body: str = "",
) -> list[TestBodySwapFinding]:
    """Scan changed Python tests between the merge base and head."""
    base_sha = _git(repo_dir, "rev-parse", "--verify", f"{base}^{{commit}}").strip()
    head_sha = _git(repo_dir, "rev-parse", "--verify", f"{head}^{{commit}}").strip()
    branch_point = _git(repo_dir, "merge-base", base_sha, head_sha).strip()
    changes = _git(
        repo_dir, "diff", "--name-only", "-z", "--no-renames", branch_point, head_sha
    ).split("\0")
    base_paths = set(
        _git(repo_dir, "ls-tree", "-r", "--name-only", "-z", branch_point).split("\0")
    )
    head_paths = set(
        _git(repo_dir, "ls-tree", "-r", "--name-only", "-z", head_sha).split("\0")
    )
    texts = (
        body,
        _git(repo_dir, "log", "--format=%B", f"{branch_point}..{head_sha}"),
    )
    findings: list[TestBodySwapFinding] = []
    for path in changes:
        if _is_test_file(path) and path in base_paths and path in head_paths:
            findings.extend(
                check_sources(
                    path,
                    _git(repo_dir, "show", f"{branch_point}:{path}"),
                    _git(repo_dir, "show", f"{head_sha}:{path}"),
                    texts=texts,
                )
            )
    return findings
