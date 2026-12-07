"""CT008: a file that nearly always changed together with a changed file did not change this time.

Mines the repository's own history the way ROSE does (Zimmermann et al., "Mining Version Histories to Guide
Software Changes", ICSE 2004): for each changed file A and every other file B, confidence = commits that changed
both / commits that changed A. A partner with enough shared commits and high confidence that is missing from this
change may have been forgotten (a caller, a registry, a twin implementation, its test). It is a hint from history,
not proof, so it is low severity and says how many commits it rests on.

Left out on purpose: merge commits (their files repeat their branch's commits), commits touching more than
MAX_COMMIT_FILES files (bulk renames and reformatting couple everything with everything), partners that no longer
exist, and partners of another file type than every changed file (a CHANGELOG is not a forgotten code change).
"""
from __future__ import annotations

import subprocess
from collections import Counter
from pathlib import Path

from ..context import ReviewContext
from ..model import Finding, Severity

NAME = "forgotten_change"
DEFAULT = True

HISTORY = 2000            # newest non-merge commits read
MAX_COMMIT_FILES = 30
MIN_SHARED = 3            # commits that changed both files
MIN_CONFIDENCE = 0.5      # share of the changed file's commits that also changed the partner
PER_FILE = 3              # partners reported per changed file


def history(root: Path | str, rev: str = "HEAD", limit: int = HISTORY) -> list[set[str]]:
    """Files of each non-merge commit reachable from `rev`, newest first, paths relative to `root`."""
    if rev.startswith("-"):
        return []
    r = subprocess.run(["git", "log", "--no-merges", "--relative", "-z", "--name-only", "--format=%x1e", "-n",
                        str(limit), rev, "--"], cwd=root, capture_output=True, text=True, check=False)
    if r.returncode != 0:
        return []
    commits = [{p.strip("\n") for p in c.split("\0") if p.strip("\n")} for c in r.stdout.split("\x1e")]
    return [c for c in commits if c and len(c) <= MAX_COMMIT_FILES]


def partners(commits: list[set[str]], changed: set[str], min_shared: int = MIN_SHARED,
             min_confidence: float = MIN_CONFIDENCE) -> dict[str, list[tuple[str, int, int]]]:
    """For each changed file: [(partner, shared commits, commits of the file)], most confident first."""
    out: dict[str, list[tuple[str, int, int]]] = {}
    for a in sorted(changed):
        mine = [c for c in commits if a in c]
        together = Counter(b for c in mine for b in c if b not in changed)
        found = [(b, n, len(mine)) for b, n in together.items() if n >= min_shared and n / len(mine) >= min_confidence]
        found.sort(key=lambda x: (-x[1] / x[2], -x[1], x[0]))
        if found:
            out[a] = found
    return out


def analyze(ctx: ReviewContext) -> list[Finding]:
    root = Path(ctx.root)
    changed = set(ctx.changed)
    if not changed:
        return []
    suffixes = {Path(f).suffix for f in changed}
    out: list[Finding] = []
    # History up to the commit the review compares with: the commits under review must not explain themselves.
    for a, found in partners(history(root, ctx.options.get("history_rev") or "HEAD"), changed).items():
        kept = [(b, n, m) for b, n, m in found if Path(b).suffix in suffixes and (root / b).is_file()][:PER_FILE]
        for b, n, m in kept:
            out.append(Finding(
                rule="CT008", severity=Severity.LOW,
                title=f"`{b}` usually changes with `{a}` but not in this change",
                message=f"In this repository's history, {n} of the {m} commits that changed `{a}` also changed "
                        f"`{b}` ({n / m:.0%}). This change leaves `{b}` alone. Check whether it needs the same "
                        "update; if not, ignore this hint.",
                path=a,
                evidence=[f"{n} of {m} non-merge commits that changed `{a}` also changed `{b}`",
                          "history pattern only: no import or test links the two files for this finding"],
                suggestion=f"Open `{b}` and check whether it needs a matching change."))
    return out
