"""Section: the changed test files, with a digest of each as the decision saw it.

`codetwin learn` compares the working tree with it for a change that edited only tests: a selected test that was
edited again (or reverted) after `select` is a different change, and labelling the decision "nothing missed" would
count it for the wrong change. Only a decision of such a change keeps the digests. Decisions stored before this
section existed are checked by file name only.
"""
from __future__ import annotations

import hashlib
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from . import Context

NAME = "changed_tests"
PUBLISH = False    # a digest of a file says nothing a decision needs to share


def digests(root: str | Path, diff: Mapping[str, Any], is_test: Callable[[str], bool]) -> dict[str, str]:
    """Test file -> digest of its bytes now ("deleted" for a deleted file), for every changed test file."""
    out: dict[str, str] = {}
    for f, d in sorted(diff.items()):
        if not is_test(f):
            continue
        if d.status == "D":
            out[f] = "deleted"
            continue
        try:
            out[f] = hashlib.sha256((Path(root) / f).read_bytes()).hexdigest()[:16]
        except OSError:
            out[f] = "unreadable"
    return out


def contribute(ctx: Context) -> dict:
    if ctx.lang is None:      # a Context built by hand: nothing says which files are tests
        return {"summary": "no language, so no test files were told apart"}
    if getattr(ctx.decision, "mode", None) != "no-source-change":     # only such a decision is checked by `learn`
        return {"summary": "digests are kept for changes that edit only tests"}
    files = digests(ctx.cfg.root, ctx.diff, ctx.lang.is_test)
    return {"files": files, "summary": f"{len(files)} changed test files"}
