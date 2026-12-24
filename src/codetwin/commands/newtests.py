"""`codetwin newtests`: do the change's new or edited tests fail without the change? (#124)"""
from __future__ import annotations

from typing import Any

from ..evidence.new_tests import check_new_tests
from ._util import engine, print_json

DEFAULT_TIMEOUT = 300       # seconds per test file
NAME, HELP, ORDER = "newtests", "run the change's new or edited tests on the base: a test that passes there checks nothing new", 36


def add_arguments(p: Any) -> None:
    p.add_argument("--base", help="recorded commit to compare with (default: latest recorded)")
    p.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT, help="seconds per test file")
    p.add_argument("--json", action="store_true", help="machine-readable output")


def run(args: Any) -> int:
    with engine(args) as eng:
        res = check_new_tests(eng.change(args.base), args.timeout)
    if args.json:
        print_json(res)
        return 0
    print(res["summary"])
    for key, label in (("fail_on_base", "fails on the base (checks the change)"),
                       ("pass_on_base", "passes on the base too (checks behaviour that already existed)"),
                       ("not_loaded", "could not be run on the base")):
        for t in res[key]:
            print(f"  {t}: {label}")
    return 0
