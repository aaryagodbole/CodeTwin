"""`codetwin flaky`: tests that both passed and failed on the same commit."""
from __future__ import annotations

from typing import Any

from ._util import engine, print_json

NAME, HELP, ORDER = "flaky", "tests that passed and failed on the same commit (their failures are not evidence)", 59


def add_arguments(p: Any) -> None:
    p.add_argument("--json", action="store_true", help="machine-readable output")


def group(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Group per-(commit, test) flaky rows into one summary dict per test, sorted by failures."""
    grouped: dict[str, dict[str, Any]] = {}
    for row in rows:
        test = row["test"]
        if test not in grouped:
            grouped[test] = {
                "test": test,
                "passes": 0,
                "failures": 0,
                "commits": 0,
                "last_sha": row["sha"],
            }
        grouped[test]["passes"] += row["passes"]
        grouped[test]["failures"] += row["failures"]
        grouped[test]["commits"] += 1
        # Store.flaky_tests() orders by (test, revision.recorded, revision.id) ascending,
        # so the last row seen for a test is its most recent flaky commit.
        grouped[test]["last_sha"] = row["sha"]
    res = list(grouped.values())
    res.sort(key=lambda x: x["failures"], reverse=True)
    return res


def run(args: Any) -> int:
    with engine(args) as eng:
        rows = eng.store.flaky_tests()
    grouped = group(rows)
    if args.json:
        print_json({"flaky": grouped})
        return 0
    if not grouped:
        print("no flaky tests found (codetwin why TEST --rerun 5 checks a test)")
        return 0
    for item in grouped:
        commits = item["commits"]
        unit = "commit" if commits == 1 else "commits"
        sha = item["last_sha"][:10]
        print(f"{item['test']}  passed {item['passes']}x, failed {item['failures']}x on {commits} {unit} ({sha})")
    return 0
