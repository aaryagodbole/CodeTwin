"""MCP tool exposing tests that both passed and failed on the same commit."""
from __future__ import annotations

import posixpath
from pathlib import Path
from typing import Any

from ..engine import Engine
from ..store.db import group_flaky


def _normalise(test: str, root: str) -> str:
    """Normalise a test identifier (file path, Windows path, or `file::case` node id) to a repo-relative path."""
    # Strip surrounding whitespace and any ::case suffix (keep only the test file path)
    value = test.strip().split("::", 1)[0].strip()
    # Normalise Windows backslashes and strip any leading "./" prefixes
    value = value.replace("\\", "/")
    while value.startswith("./"):
        value = value[2:]
    if not value:
        return ""
    value = posixpath.normpath(value)      # collapse `..`, `//` and a `.` inside the path
    # If an absolute path inside the repository root was given, convert it to repo-relative POSIX form
    path = Path(value)
    if path.is_absolute():
        try:
            return path.resolve().relative_to(Path(root).resolve()).as_posix()
        except (ValueError, OSError):
            return value
    return value


def register(mcp: Any, root: str) -> None:
    @mcp.tool()
    def get_flaky_tests(test: str | None = None) -> dict[str, Any]:
        """Tests that both passed and failed on the same commit. A failure of a flaky test is not
        evidence of a regression; rerun it before changing code. Returns `flaky` (each row has
        `test`, `passes`, `failures`, `commits`, and `last_sha`, sorted by `failures` descending)
        and `summary`. Pass `test` as a test file path or `file::case` node id to check one test
        file; leave it out (or empty) for all. An empty list means no recorded same-commit pass/fail pair, not that the test is stable."""
        with Engine(root) as eng:
            rows = group_flaky(eng.store.flaky_tests())
        # An empty or blank `test` is no filter: agents often send "" for an optional argument, and "0 flaky tests"
        # would read as "stable".
        target = _normalise(test, root) if test is not None else ""
        if target:
            rows = [r for r in rows if r["test"] == target]
        n = len(rows)
        if target and n == 0:
            summary = (
                f"0 flaky tests (no flaky test file matches {target}: "
                "it is not flaky or has no recorded outcomes; matching is by test file, a ::case suffix is ignored)"
            )
        else:
            summary = "1 flaky test" if n == 1 else f"{n} flaky tests"
        return {"flaky": rows, "summary": summary}
