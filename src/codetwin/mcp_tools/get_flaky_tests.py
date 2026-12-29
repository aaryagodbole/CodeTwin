"""MCP tool exposing tests that both passed and failed on the same commit."""
from __future__ import annotations

from typing import Any

from ..engine import Engine
from ..store.db import group_flaky


def register(mcp: Any, root: str) -> None:
    @mcp.tool()
    def get_flaky_tests(test: str | None = None) -> dict[str, Any]:
        """Tests that both passed and failed on the same commit. A failure of a flaky test is not
        evidence of a regression; rerun it before changing code. Returns `flaky` (each row has
        `test`, `passes`, `failures`, `commits`, and `last_sha`, sorted by `failures` descending)
        and `summary`. Pass `test` to check one test file. An empty list means no recorded
        same-commit pass/fail pair, not that the test is stable."""
        with Engine(root) as eng:
            rows = group_flaky(eng.store.flaky_tests())
        if test is not None:
            rows = [r for r in rows if r["test"] == test]
        n = len(rows)
        if test is not None and n == 0:
            summary = f"0 flaky tests ({test} is not flaky or has no recorded outcomes)"
        else:
            summary = "1 flaky test" if n == 1 else f"{n} flaky tests"
        return {"flaky": rows, "summary": summary}
