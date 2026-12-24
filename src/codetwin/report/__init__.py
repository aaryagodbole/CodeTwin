"""Report sections added to every decision (auto-discovered).

A section module defines::

    NAME = "test_gaps"                          # key in Decision.extras and under "extras" in select --json
    def contribute(ctx: Context) -> dict: ...   # JSON-serialisable; put a one-line text in "summary"
    PUBLISH = True                              # optional: upload this section with `codetwin push`

``PUBLISH = True`` opts a section into reports sent to CodeTwin Cloud (docs/cloud.md). Only sections that hold
file paths, symbol names, line numbers, counts and their summary may opt in; never source text. The default is
not to upload (docs/data-policy.md).

Sections only read the context; they must not change the selection or the decision (that is
``selection.py``). Add a new file here for a new section; do not edit ``engine.py``.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ..plugins import discover


@dataclass
class Context:
    """Everything known when a decision is made. Only pre-change evidence (no look-ahead)."""
    cfg: Any                      # codetwin.config.Config
    store: Any                    # codetwin.store.db.Store
    base: str                     # recorded commit the change is compared with
    prev: Any                     # TestRun recorded at base
    diff: dict                    # file -> FileDiff (changed lines)
    rows: dict                    # test -> feature row
    scores: dict                  # test -> risk score
    decision: Any                 # codetwin.selection.Decision
    is_source: Any                # callable(path) -> bool
    facts_now: Any = None         # callable() -> static facts of the working tree
    impact: Any = None            # callable(files) -> Impact
    lang: Any = None              # codetwin.lang.base.Language of the project
    extra: dict = field(default_factory=dict)
    change: Any = None            # codetwin.change.ChangeContext: the same facts, cached (prefer it in new sections)
    sections: dict | None = None  # results of the other sections, for a section with READS_SECTIONS = True
    recal: Any = None             # Recalibrator the decision used (None: a section fits its own from the store)

    @classmethod
    def of(cls, change: Any, decision: Any, rows: dict, scores: dict) -> Context:
        """The context of one change. The fields above stay for existing sections; they read the change's cached
        values, so the working tree is parsed once however many sections ask."""
        return cls(cfg=change.cfg, store=change.store, base=change.base, prev=change.prev, diff=change.diff,
                   rows=rows, scores=scores, decision=decision, is_source=change.is_source,
                   facts_now=lambda: change.facts_now, impact=change.impact, lang=change.lang, change=change)


def publishable() -> set[str]:
    """Names of sections that opted in to `codetwin push` with ``PUBLISH = True``."""
    return {mod.NAME for mod in discover("codetwin.report") if getattr(mod, "PUBLISH", False) is True}


def build(ctx: Context, only: set[str] | None = None) -> dict[str, dict]:
    """Run every section (or only the named ones). A section that raises gives an "error" entry instead."""
    out: dict[str, dict] = {}
    mods = [m for m in discover("codetwin.report") if only is None or m.NAME in only]
    # A section that summarises the others (READS_SECTIONS = True, e.g. `trust`) runs after them and reads their
    # results from ctx.sections; the rest run first, in name order, and never see each other.
    for mod in [m for m in mods if not getattr(m, "READS_SECTIONS", False)] + \
               [m for m in mods if getattr(m, "READS_SECTIONS", False)]:
        if getattr(mod, "READS_SECTIONS", False):
            ctx.sections = dict(out)
        try:
            out[mod.NAME] = mod.contribute(ctx)
        except Exception as e:  # noqa: BLE001 - a broken section must be visible, not silently missing
            out[mod.NAME] = {"error": f"{type(e).__name__}: {e}", "summary": f"section failed: {e}"}
    return out
