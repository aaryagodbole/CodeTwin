"""Tests for `codetwin flaky` command and grouping helper."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from codetwin.cli import main
from codetwin.commands.flaky import group
from codetwin.engine import Engine


def test_flaky_lists_test_with_pass_and_fail_on_same_commit(toy_repo: Path, capsys: Any) -> None:
    """A test that both passes and fails on the same commit appears in `flaky` and `flaky --json`."""
    main(["-C", str(toy_repo), "init"])
    with Engine(toy_repo) as eng:
        eng.store.add_outcomes("abc1234567890", {"tests/test_price.py": []}, "ci")
        eng.store.add_outcomes(
            "abc1234567890",
            {"tests/test_price.py": ["tests/test_price.py::test_total"]},
            "ci",
        )

    capsys.readouterr()
    assert main(["-C", str(toy_repo), "flaky", "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out == {
        "flaky": [
            {
                "test": "tests/test_price.py",
                "passes": 1,
                "failures": 1,
                "commits": 1,
                "last_sha": "abc1234567890",
            }
        ]
    }

    assert main(["-C", str(toy_repo), "flaky"]) == 0
    text = capsys.readouterr().out.strip()
    assert text == "tests/test_price.py  passed 1x, failed 1x on 1 commit (abc1234567)"


def test_flaky_fresh_repo_prints_empty_message(toy_repo: Path, capsys: Any) -> None:
    """A fresh repo with no flaky outcomes prints the expected empty message."""
    main(["-C", str(toy_repo), "init"])
    capsys.readouterr()
    assert main(["-C", str(toy_repo), "flaky"]) == 0
    out = capsys.readouterr().out.strip()
    assert out == ("no flaky tests found (flakiness is read from recorded outcomes of the same commit; "
                   "codetwin why TEST --rerun 5 diagnoses a single test)")

    assert main(["-C", str(toy_repo), "flaky", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == {"flaky": []}


def test_group_aggregates_commits_and_sorts_by_failures() -> None:
    """group() sums passes/failures, counts distinct commits, keeps last_sha, and sorts by failures desc."""
    rows = [
        {"sha": "1111111111aaaa", "test": "tests/test_a.py", "passes": 2, "failures": 1},
        {"sha": "2222222222bbbb", "test": "tests/test_a.py", "passes": 1, "failures": 2},
        {"sha": "3333333333cccc", "test": "tests/test_b.py", "passes": 3, "failures": 5},
    ]
    res = group(rows)
    assert res == [
        {
            "test": "tests/test_b.py",
            "passes": 3,
            "failures": 5,
            "commits": 1,
            "last_sha": "3333333333cccc",
        },
        {
            "test": "tests/test_a.py",
            "passes": 3,
            "failures": 3,
            "commits": 2,
            "last_sha": "2222222222bbbb",
        },
    ]


def test_working_tree_outcomes_are_not_reported_as_flaky(toy_repo: Path, capsys: Any) -> None:
    """Pass and fail recorded only under 'working-tree' must not be reported as flaky."""
    main(["-C", str(toy_repo), "init"])
    with Engine(toy_repo) as eng:
        eng.store.add_outcomes("working-tree", {"tests/test_price.py": []}, "ci")
        eng.store.add_outcomes(
            "working-tree",
            {"tests/test_price.py": ["tests/test_price.py::test_total"]},
            "ci",
        )

    capsys.readouterr()
    assert main(["-C", str(toy_repo), "flaky"]) == 0
    assert capsys.readouterr().out.strip() == (
        "no flaky tests found (flakiness is read from recorded outcomes of the same commit; "
        "codetwin why TEST --rerun 5 diagnoses a single test)"
    )

    assert main(["-C", str(toy_repo), "flaky", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == {"flaky": []}


def test_real_commit_flaky_excludes_working_tree_from_commits(toy_repo: Path, capsys: Any) -> None:
    """Real-commit flaky rows are still reported when working-tree rows exist, without counting working-tree."""
    main(["-C", str(toy_repo), "init"])
    with Engine(toy_repo) as eng:
        eng.store.add_outcomes("abc1234567890", {"tests/test_price.py": []}, "ci", when=1.0)
        eng.store.add_outcomes(
            "abc1234567890",
            {"tests/test_price.py": ["tests/test_price.py::test_total"]},
            "ci",
            when=2.0,
        )
        eng.store.add_outcomes("working-tree", {"tests/test_price.py": []}, "ci", when=3.0)
        eng.store.add_outcomes(
            "working-tree",
            {"tests/test_price.py": ["tests/test_price.py::test_total"]},
            "ci",
            when=4.0,
        )

    capsys.readouterr()
    assert main(["-C", str(toy_repo), "flaky", "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out == {
        "flaky": [
            {
                "test": "tests/test_price.py",
                "passes": 1,
                "failures": 1,
                "commits": 1,
                "last_sha": "abc1234567890",
            }
        ]
    }
