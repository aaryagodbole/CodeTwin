"""Tests for `codetwin flaky` command and grouping helper."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from codetwin.cli import main
from codetwin.commands.flaky import group
from codetwin.engine import Engine
from codetwin.mcp_tools.get_flaky_tests import _normalise
from codetwin.mcp_tools.get_flaky_tests import register as register_mcp_flaky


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


class _FakeMCP:
    """Minimal MCP stub that captures @mcp.tool() decorated functions."""

    def __init__(self) -> None:
        self.tools: dict[str, Any] = {}

    def tool(self) -> Any:
        def decorator(fn: Any) -> Any:
            self.tools[fn.__name__] = fn
            return fn

        return decorator


def test_mcp_get_flaky_tests_empty_repo(toy_repo: Path) -> None:
    """A fresh repo returns an empty flaky list and '0 flaky tests' summary."""
    main(["-C", str(toy_repo), "init"])
    fake = _FakeMCP()
    register_mcp_flaky(fake, str(toy_repo))
    get_flaky_tests = fake.tools["get_flaky_tests"]

    assert get_flaky_tests() == {"flaky": [], "summary": "0 flaky tests"}
    assert get_flaky_tests(test="tests/other.py") == {
        "flaky": [],
        "summary": (
            "0 flaky tests (no flaky test file matches tests/other.py: "
            "it is not flaky or has no recorded outcomes; matching is by test file, a ::case suffix is ignored)"
        ),
    }


def test_mcp_get_flaky_tests_matches_cli_and_filters(toy_repo: Path, capsys: Any) -> None:
    """MCP get_flaky_tests returns the same rows as `codetwin flaky --json` and filters by test."""
    main(["-C", str(toy_repo), "init"])
    with Engine(toy_repo) as eng:
        eng.store.add_outcomes("abc1234567890", {"tests/test_price.py": []}, "ci")
        eng.store.add_outcomes(
            "abc1234567890",
            {"tests/test_price.py": ["tests/test_price.py::test_total"]},
            "ci",
        )

    fake = _FakeMCP()
    register_mcp_flaky(fake, str(toy_repo))
    get_flaky_tests = fake.tools["get_flaky_tests"]

    expected_row = {
        "test": "tests/test_price.py",
        "passes": 1,
        "failures": 1,
        "commits": 1,
        "last_sha": "abc1234567890",
    }

    res_all = get_flaky_tests()
    assert res_all == {"flaky": [expected_row], "summary": "1 flaky test"}

    # Filtered match returns the same row
    assert get_flaky_tests(test="tests/test_price.py") == {
        "flaky": [expected_row],
        "summary": "1 flaky test",
    }

    # Unmatched test returns empty list with clear summary
    assert get_flaky_tests(test="tests/other.py") == {
        "flaky": [],
        "summary": (
            "0 flaky tests (no flaky test file matches tests/other.py: "
            "it is not flaky or has no recorded outcomes; matching is by test file, a ::case suffix is ignored)"
        ),
    }

    # Rows are identical to `codetwin flaky --json`
    capsys.readouterr()
    assert main(["-C", str(toy_repo), "flaky", "--json"]) == 0
    cli_out = json.loads(capsys.readouterr().out)
    assert res_all["flaky"] == cli_out["flaky"]


def test_mcp_get_flaky_tests_ignores_working_tree_and_plural_summary(toy_repo: Path) -> None:
    """working-tree outcomes are excluded, and multiple flaky tests produce plural summary."""
    main(["-C", str(toy_repo), "init"])
    with Engine(toy_repo) as eng:
        eng.store.add_outcomes("working-tree", {"tests/test_price.py": []}, "ci")
        eng.store.add_outcomes(
            "working-tree",
            {"tests/test_price.py": ["tests/test_price.py::test_total"]},
            "ci",
        )

    fake = _FakeMCP()
    register_mcp_flaky(fake, str(toy_repo))
    get_flaky_tests = fake.tools["get_flaky_tests"]
    assert get_flaky_tests() == {"flaky": [], "summary": "0 flaky tests"}

    # Add two real-commit flaky tests to verify plural summary
    with Engine(toy_repo) as eng:
        for test_name, case_name in (
            ("tests/test_price.py", "tests/test_price.py::test_total"),
            ("tests/test_names.py", "tests/test_names.py::test_label"),
        ):
            eng.store.add_outcomes("abc1234567890", {test_name: []}, "ci")
            eng.store.add_outcomes("abc1234567890", {test_name: [case_name]}, "ci")

    res = get_flaky_tests()
    assert len(res["flaky"]) == 2
    assert res["summary"] == "2 flaky tests"


def test_mcp_get_flaky_tests_normalises_test_filter(toy_repo: Path, tmp_path: Path) -> None:
    """get_flaky_tests normalises node ids, ./, backslashes, and repo-relative or absolute paths."""
    main(["-C", str(toy_repo), "init"])
    with Engine(toy_repo) as eng:
        eng.store.add_outcomes("abc1234567890", {"tests/test_price.py": []}, "ci")
        eng.store.add_outcomes(
            "abc1234567890",
            {"tests/test_price.py": ["tests/test_price.py::test_total"]},
            "ci",
        )

    fake = _FakeMCP()
    register_mcp_flaky(fake, str(toy_repo))
    get_flaky_tests = fake.tools["get_flaky_tests"]

    expected = {
        "flaky": [
            {
                "test": "tests/test_price.py",
                "passes": 1,
                "failures": 1,
                "commits": 1,
                "last_sha": "abc1234567890",
            }
        ],
        "summary": "1 flaky test",
    }

    for variant in (
        "tests/test_price.py::test_total",
        "./tests/test_price.py",
        ".\\tests\\test_price.py",
        "tests\\test_price.py",
        str(toy_repo / "tests" / "test_price.py"),
        "tests/test_price.py::test_total[param]",
        "tests/./test_price.py",
        "tests//test_price.py",
        "tests/../tests/test_price.py",
    ):
        assert get_flaky_tests(test=variant) == expected, f"failed for variant: {variant}"

    # Absolute path outside the repository returns empty list without crashing
    outside = str(tmp_path / "elsewhere" / "tests" / "test_price.py")
    outside_res = get_flaky_tests(test=outside)
    assert outside_res["flaky"] == []
    assert outside_res["summary"].startswith("0 flaky tests (no flaky test file matches ")

    # An empty or blank test is no filter: every flaky test, not "0 flaky tests"
    for blank in ("", "   ", None):
        assert get_flaky_tests(test=blank) == expected, repr(blank)


def test_normalise_helper(toy_repo: Path) -> None:
    """Direct unit tests for _normalise helper."""
    root = str(toy_repo)
    assert _normalise("  ././tests\\test_price.py::test_a[1]  ", root) == "tests/test_price.py"
    assert _normalise(str(toy_repo / "tests" / "test_price.py"), root) == "tests/test_price.py"
    assert _normalise("   ", root) == ""
    assert _normalise("tests/../tests//./test_price.py", root) == "tests/test_price.py"
