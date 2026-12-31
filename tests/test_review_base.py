"""`codetwin review` chooses the commit it diffs against once (#92)."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from codetwin.commands.review import review_base


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), "-c", "user.email=t@t", "-c", "user.name=t", *args],
                          capture_output=True, text=True, check=True).stdout.strip()


def _commit(repo: Path, text: str) -> str:
    (repo / "a.py").write_text(text)
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "c")
    return _git(repo, "rev-parse", "HEAD")


def test_a_pull_request_diffs_against_where_it_left_its_base(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A recorded base older than the PR's base must not bring in lines the PR did not change."""
    repo = tmp_path / "r"
    repo.mkdir()
    _git(repo, "init", "-q")
    recorded = _commit(repo, "x = 1\ny = 2\nz = 3\n")
    pr_base = _commit(repo, "x = 10\ny = 2\nz = 3\n")         # merged into the base branch after the recording
    _commit(repo, "x = 10\ny = 2\nz = 30\n")                  # the pull request's own change
    event = tmp_path / "event.json"
    event.write_text(json.dumps({"pull_request": {"number": 1, "base": {"sha": pr_base}}}), encoding="utf-8")
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(event))
    assert review_base(repo, recorded) == (pr_base, "HEAD")
    assert "+x = 10" not in _git(repo, "diff", pr_base, "HEAD", "--")     # not changed by the PR
    (repo / "a.py").write_text("x = 10\ny = 2\nz = 30\nw = 4\n")      # a CI step changed the working tree
    assert "+w = 4" not in _git(repo, "diff", *review_base(repo, recorded), "--")   # not a line of the PR
    monkeypatch.delenv("GITHUB_EVENT_PATH")
    assert review_base(repo, recorded) == (recorded, None)    # outside a pull request: recorded base to working tree


def test_a_moved_pull_request_base_diffs_from_the_merge_base_found_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The base branch moved on after the branch left it: the review diffs from the merge-base, which git is asked
    for once (#110)."""
    from codetwin.evidence import diff

    repo = tmp_path / "r"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    fork = _commit(repo, "x = 1\n")
    _git(repo, "checkout", "-q", "-b", "feature")
    _commit(repo, "x = 1\ny = 2\n")                            # the pull request's own change
    _git(repo, "checkout", "-q", "main")
    moved = _commit(repo, "x = 10\n")                         # the base branch moved on
    _git(repo, "checkout", "-q", "feature")
    event = tmp_path / "event.json"
    event.write_text(json.dumps({"pull_request": {"number": 1, "base": {"sha": moved}}}), encoding="utf-8")
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(event))
    calls: list[tuple[str, ...]] = []
    real = diff.git

    def counting(root: Path, *args: str) -> str:
        calls.append(args)
        return real(root, *args)

    monkeypatch.setattr(diff, "git", counting)
    assert review_base(repo, fork) == (fork, "HEAD")
    assert [a for a in calls if a[0] == "merge-base"] == [("merge-base", moved, "HEAD")]


def test_a_decision_with_malformed_changed_files_is_refused() -> None:
    """`"files": []` used to skip the check that the decision describes the current change (#80)."""
    from codetwin.commands.review import check_decision_files

    with pytest.raises(SystemExit, match="malformed"):
        check_decision_files(None, {"files": []}, {})    # type: ignore[arg-type]
    check_decision_files(None, {}, {})                   # type: ignore[arg-type]  # no saved files: nothing to compare


def test_files_recorded_earlier_in_the_pull_request_are_not_files_without_tests(
    toy_repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The store was recorded at an earlier commit of the same pull request: its review covers the whole pull
    request, the decision only what came after the recording (#110)."""
    from codetwin.cli import main

    root = ["-C", str(toy_repo)]
    main([*root, "init"])
    pr_base = _git(toy_repo, "rev-parse", "HEAD")
    (toy_repo / "src/shop/early.py").write_text("def early():\n    return 1\n")         # its test arrives with it
    (toy_repo / "tests/test_early.py").write_text(
        "from shop.early import early\n\n\ndef test_early():\n    assert early() == 1\n")
    (toy_repo / "src/shop/bare.py").write_text("def bare():\n    return 1\n")            # no test runs it
    _git(toy_repo, "add", "-A")
    _git(toy_repo, "commit", "-qm", "first commit of the pull request")
    main([*root, "record"])
    price = toy_repo / "src/shop/price.py"
    price.write_text(price.read_text().replace('i["price"]', 'i["price"] * 1'))
    _git(toy_repo, "commit", "-qam", "second commit")
    event = tmp_path / "event.json"
    event.write_text(json.dumps({"pull_request": {"number": 1, "base": {"sha": pr_base}}}), encoding="utf-8")
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(event))
    capsys.readouterr()
    assert main([*root, "review", "--format", "json"]) == 0
    out = json.loads(capsys.readouterr().out)
    files = {f["path"]: (f["in_decision"], f["recorded_tests"]) for f in out["files"]}
    assert files["src/shop/early.py"] == (False, 1) and files["src/shop/bare.py"] == (False, 0)
    assert files["src/shop/price.py"][0] is True
    assert any("src/shop/early.py" in n and "so not for" in n for n in out["notes"])
    main([*root, "review"])
    rows = {ln.split("`")[1]: ln for ln in capsys.readouterr().out.splitlines() if ln.startswith("| `src/shop/")}
    assert "1 test ran it when recorded" in rows["src/shop/early.py"]
    assert "| – |" in rows["src/shop/bare.py"]                    # recorded, but no test ever ran it
    # the pull request's own new test is checked, although it was recorded already
    assert main([*root, "newtests", "--json"]) == 0
    res = json.loads(capsys.readouterr().out)
    assert res["not_loaded"] == ["tests/test_early.py"] and not res["fail_on_base"] and not res["pass_on_base"]
    main([*root, "review", "--new-tests", "--format", "json"])
    assert json.loads(capsys.readouterr().out)["new_tests"] == res


def test_new_tests_of_a_pull_request_need_no_recording_and_put_back_uncommitted_edits(
    toy_repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The check starts from a copy of the working tree, so an edit that is not committed must be undone in it too."""
    from codetwin.cli import main

    main(["-C", str(toy_repo), "init"])
    pr_base = _git(toy_repo, "rev-parse", "HEAD")
    (toy_repo / "tests/test_qty.py").write_text(
        "from shop.price import total\n\n\ndef test_qty():\n    assert total([{'price': 2}]) == 4\n")
    _git(toy_repo, "add", "-A")
    _git(toy_repo, "commit", "-qm", "a test for the pull request")
    price = toy_repo / "src/shop/price.py"
    price.write_text(price.read_text().replace('i["price"]', 'i["price"] * 2'))          # not committed
    event = tmp_path / "event.json"
    event.write_text(json.dumps({"pull_request": {"number": 1, "base": {"sha": pr_base}}}), encoding="utf-8")
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(event))
    capsys.readouterr()
    assert main(["-C", str(toy_repo), "newtests", "--json"]) == 0
    res = json.loads(capsys.readouterr().out)
    assert res["fail_on_base"] == ["tests/test_qty.py"] and res["base"] == pr_base


def test_decision_scope_names_both_kinds_of_difference() -> None:
    from codetwin.commands.review import decision_scope

    assert decision_scope(["a.py"], ["a.py"], "f" * 40) == (set(), [])
    outside, notes = decision_scope(["a.py", "b.py"], ["b.py", "c.py"], "f" * 40)
    assert outside == {"a.py"} and len(notes) == 2
    assert "a.py" in notes[0] and "c.py" in notes[1] and "b.py" not in "".join(notes)
