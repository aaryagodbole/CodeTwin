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
