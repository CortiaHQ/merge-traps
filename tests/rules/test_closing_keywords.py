import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from merge_traps.rules.closing_keywords import check_text


def test_plain_closings_are_ignored():
    for text in (
        "Fixes #12.",
        "This fixes #12.",
        "We fixed: #508 last week",
        "This PR fixes #12 by adding a check.",
        "Closes: #12 and #13",
        "- Fixes #3, #4",
        "1. Resolves owner/repo#34",
        "Fixes https://github.com/owner/repo/issues/56",
        "This resolves owner/repo#34.",
        "This closes https://github.com/owner/repo/issues/56.",
        "This is related to #78, but does not close it.",
    ):
        assert check_text(text) == [], text


def test_negations_are_reported():
    for text, reference in (
        ("This does not fix #12.", "#12"),
        ("We never fixed #13.", "#13"),
        ("We don't resolve #14.", "#14"),
    ):
        findings = check_text(text)
        assert len(findings) == 1
        assert findings[0].message == (
            f"GitHub will close {reference} at merge. GitHub ignores the negation."
        )


def test_each_hedge_is_reported():
    for hedge in ("partially", "partly", "half", "help", "helps", "may", "might"):
        findings = check_text(f"We {hedge} fix #12.")
        assert len(findings) == 1, hedge
        assert findings[0].message == (
            "GitHub will close #12 at merge. GitHub ignores the hedge."
        )
    for text in ("Partially fixes #12.", "This might resolve #12."):
        findings = check_text(text)
        assert len(findings) == 1
        assert findings[0].message == (
            "GitHub will close #12 at merge. GitHub ignores the hedge."
        )


def test_only_the_three_preceding_words_count():
    for text in ("Partially, fixes #12.", "Partially we fix #12."):
        assert len(check_text(text)) == 1
    assert check_text("Partially we really do fix #12.") == []
    assert check_text("Not we really do fix #12.") == []


def test_negation_takes_precedence_over_hedge():
    findings = check_text("This might not fix #12.")
    assert len(findings) == 1
    assert findings[0].message.endswith("GitHub ignores the negation.")


def test_issue_number_references_are_supported():
    findings = check_text(
        "We never fixed: #508 last week and might resolve #124 today."
    )
    assert len(findings) == 2
    assert findings[0].message == (
        "GitHub will close #508 at merge. GitHub ignores the negation."
    )
    assert findings[1].message == (
        "GitHub will close #124 at merge. GitHub ignores the hedge."
    )
    assert all(finding.rule == "closing-keyword-in-prose" for finding in findings)


def test_owner_repo_references_are_supported():
    findings = check_text(
        "We might resolve owner/repo#9 too and may fix org/project#88 today."
    )
    assert len(findings) == 2
    assert "owner/repo#9" in findings[0].message
    assert "org/project#88" in findings[1].message


def test_github_com_urls_are_supported():
    findings = check_text(
        "We might fix https://github.com/owner/repo/issues/10 and "
        "may resolve https://github.com/org/project/pull/11 today."
    )
    assert len(findings) == 2
    assert "github.com/owner/repo/issues/10" in findings[0].message
    assert "github.com/org/project/pull/11" in findings[1].message


def test_false_positives_are_ignored():
    assert check_text("prefix #12\n") == []
    assert check_text("fixture #3\n") == []
    assert check_text("This discusses #12, but does not close anything.\n") == []
    assert check_text("Closing soon, but not yet.\n") == []
    assert check_text("We will resolve this later.\n") == []


def test_case_variants_are_detected():
    verbs = (
        "close",
        "closes",
        "closed",
        "fix",
        "fixes",
        "fixed",
        "resolve",
        "resolves",
        "resolved",
    )
    for verb in verbs:
        for variant in (verb, verb.upper(), verb[0].upper() + verb[1:]):
            findings = check_text(f"We NEVER {variant}: #7 today.\n")
            assert len(findings) == 1
            assert findings[0].message == (
                "GitHub will close #7 at merge. GitHub ignores the negation."
            )


def test_code_is_checked_and_positions_are_reported():
    findings = check_text("`we might fix #12`\n```\nwe might fix #13\n```\n")
    assert len(findings) == 2
    assert (findings[0].line, findings[0].column) == (1, 11)
    assert (findings[1].line, findings[1].column) == (3, 10)
