"""`codetwin flaky`: tests that both passed and failed on the same commit."""
from __future__ import annotations

from typing import Any

from ..store.db import group_flaky as group
from ._util import engine, print_json

NAME, HELP, ORDER = "flaky", "tests that passed and failed on the same commit (their failures are not evidence)", 59


def add_arguments(p: Any) -> None:
    p.add_argument("--json", action="store_true", help="machine-readable output")


def run(args: Any) -> int:
    with engine(args) as eng:
        rows = eng.store.flaky_tests()
    grouped = group(rows)
    if args.json:
        print_json({"flaky": grouped})
        return 0
    if not grouped:
        print("no flaky tests found (flakiness is read from recorded outcomes of the same commit; "
              "codetwin why TEST --rerun 5 diagnoses a single test)")
        return 0
    for item in grouped:
        commits = item["commits"]
        unit = "commit" if commits == 1 else "commits"
        sha = item["last_sha"][:10]
        print(f"{item['test']}  passed {item['passes']}x, failed {item['failures']}x on {commits} {unit} ({sha})")
    return 0
