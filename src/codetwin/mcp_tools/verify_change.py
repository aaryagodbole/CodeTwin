from ..engine import Engine


def register(mcp, root: str) -> None:
    @mcp.tool()
    def verify_change(alpha: float | None = None, check_new_tests: bool = False) -> dict:
        """Decide whether the current working-tree change can proceed with a selected set of tests.
        Returns proceed, or run_more (run the broader selection), the estimated residual risk, the
        selected tests, the reasons (including what the analysis cannot see) and extra report sections.

        With check_new_tests, also runs the change's new or edited test files on the base commit and adds
        `new_tests`: {fail_on_base, pass_on_base, not_loaded}. A test that passes on the base too checks behaviour
        that already existed, not the change. This runs tests, so it is slower and off by default."""
        with Engine(root) as eng:
            dec = eng.select(alpha=alpha)
            d = dec.to_dict()
            if check_new_tests:
                from ..evidence.new_tests import check_new_tests as run_check
                d["new_tests"] = run_check(eng.change())
        d["decision"] = "proceed" if d["decision"] == "proceed" else "run_more"
        return d
