import subprocess

from merge_traps.rules.test_body_swap import check_range, check_sources


OLD_BODY = "".join(f"    assert value_{index} == {index}\n" for index in range(10))
NEW_BODY = "".join(f"    result_{index} = make_{index}(100)\n" for index in range(10))


def source(name="test_x", body=OLD_BODY):
    return f"def {name}():\n{body}"


def test_unrelated_replacement_reports_overlap():
    findings = check_sources("test_parser.py", source(), source(body=NEW_BODY))

    assert len(findings) == 1
    assert findings[0].rule == "test-body-swapped"
    assert findings[0].path == "test_parser.py"
    assert findings[0].line == 1
    assert "test_x" in findings[0].message
    assert "0% overlap" in findings[0].message
    assert "restore the test and add the new one beside it" in findings[0].message
    assert "name `test_x` in backticks" in findings[0].message


def test_one_assertion_changed():
    changed = OLD_BODY.replace("value_0 == 0", "value_0 == 99")
    assert check_sources("test_parser.py", source(), source(body=changed)) == []


def test_short_old_body():
    assert (
        check_sources(
            "test_parser.py",
            source(body="    assert value == 1\n"),
            source(body=NEW_BODY),
        )
        == []
    )


def test_declared_replacement():
    assert (
        check_sources(
            "test_parser.py",
            source(),
            source(body=NEW_BODY),
            texts=("Replacing `test_x` deliberately.",),
        )
        == []
    )


def test_renamed_test():
    assert (
        check_sources(
            "test_parser.py", source(), source(name="test_new", body=NEW_BODY)
        )
        == []
    )


def test_same_method_name_in_different_classes():
    before = (
        f"class TestA:\n    {source().replace(chr(10), chr(10) + '    ').rstrip()}\n"
    )
    before += (
        f"class TestB:\n    {source().replace(chr(10), chr(10) + '    ').rstrip()}\n"
    )
    after = before.replace(
        f"class TestA:\n    {source().replace(chr(10), chr(10) + '    ').rstrip()}",
        f"class TestA:\n    {source(body=NEW_BODY).replace(chr(10), chr(10) + '    ').rstrip()}",
    )
    findings = check_sources("test_parser.py", before, after)

    assert len(findings) == 1
    assert "TestA.test_x" in findings[0].message
    assert "TestB.test_x" not in findings[0].message


def test_unparseable_head():
    assert check_sources("test_parser.py", source(), "def test_x(:\n") == []


def test_method_under_class_conditional():
    def conditional(body):
        method = source(body=body).replace("\n", "\n        ").rstrip()
        return f"class TestParser:\n    if True:\n        {method}\n"

    nested = (
        f"def helper():\n    {source().replace(chr(10), chr(10) + '    ').rstrip()}\n"
    )
    nested_new = (
        f"def helper():\n"
        f"    {source(body=NEW_BODY).replace(chr(10), chr(10) + '    ').rstrip()}\n"
    )
    findings = check_sources(
        "test_parser.py",
        conditional(OLD_BODY) + nested,
        conditional(NEW_BODY) + nested_new,
    )

    assert len(findings) == 1
    assert "TestParser.test_x" in findings[0].message
    assert findings[0].line == 3


def test_range_skips_added_and_deleted_test_files(tmp_path):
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

    deleted = tmp_path / "test_deleted.py"
    deleted.write_text(source(), encoding="utf-8")
    git("add", "test_deleted.py")
    git("commit", "-m", "Add old test")
    git("switch", "-c", "feature")
    git("rm", "test_deleted.py")
    added = tmp_path / "test_added.py"
    added.write_text(source(body=NEW_BODY), encoding="utf-8")
    git("add", "test_added.py")
    git("commit", "-m", "Replace test file")

    assert check_range(tmp_path, "main", "feature") == []
