"""`codetwin explain`: the last decision with its reasons and report sections."""
from __future__ import annotations

from typing import Any

from ._util import engine, print_json

NAME, HELP, ORDER = "explain", "evidence behind the last decision", 60


def add_arguments(p: Any) -> None:
    p.add_argument("--new-tests", action="store_true",
                   help="also run the new or edited tests of the change, as it is now, on the decision's base commit "
                        "(runs tests; same as `codetwin newtests`)")


def run(args: Any) -> int:
    with engine(args) as eng:
        out = eng.explain()
        if args.new_tests and "base" in out:       # the base of the decision explained, not of a newer one
            from ..evidence.new_tests import check_new_tests
            out["new_tests"] = check_new_tests(eng.change(out["base"]))
        print_json(out)
    return 0
