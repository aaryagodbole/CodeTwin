"""Read models: every number the dashboard shows, defined once.

The local API (`codetwin serve`) serialises these; `codetwin push` takes its numbers from here too, so the cloud
shows the same values as the local API for the same project. A view is a plain dict with JSON-safe values: NaN and
infinity become None and list fields are never null.
"""
from __future__ import annotations

import math
from typing import Any

DECISION_KEYS = ["id", "recorded", "base", "mode", "alpha", "alpha_t", "threshold", "residual_risk", "decision",
                 "selected", "reasons", "missed"]

_NAN_KEYS = ("threshold", "residual_risk", "alpha", "alpha_t")


def _finite(x: Any) -> Any:
    return None if isinstance(x, float) and not math.isfinite(x) else x


def decision_row(d: dict) -> dict:
    """One decision as the decisions list shows it."""
    out = {k: d.get(k) for k in DECISION_KEYS}
    for k in _NAN_KEYS:
        out[k] = _finite(out.get(k))
    # The keys are always present (from DECISION_KEYS), so a missing list is None here: default it explicitly.
    out["selected"] = out.get("selected") or []
    out["reasons"] = out.get("reasons") or []
    return out


def decision_detail(store: Any, decision_id: int) -> dict | None:
    """One decision with its per-test risk scores and report sections, or None when there is no such decision.

    `sections` has the same name and shape as in the cloud API, but holds only `trust`, the one the dashboard shows:
    others can quote source lines or name connected repositories, and this endpoint does not authenticate readers."""
    d = store.decision(decision_id)
    if d is None:
        return None
    return {**decision_row(d), "scores": {k: _finite(s) for k, s in store.scores(decision_id).items()},
            "sections": {k: v for k, v in (d.get("extras") or {}).items() if k == "trust"}}


def run_numbers(run: Any) -> dict:
    """What the dashboard shows about a recorded run: how many test files it saw and its wall time. `run` is a
    `TestRun` or the lighter `Store.run_timing()` dict (`codetwin push`), which counts the same test files."""
    if not run:
        return {"test_files": 0, "suite_seconds": None}
    if isinstance(run, dict):
        return {"test_files": run["test_files"], "suite_seconds": _finite(run["wall"])}
    covered = getattr(run, "covered", None) or {}
    return {"test_files": len(set(run.durations) | set(covered)), "suite_seconds": _finite(run.wall)}


def run_summaries(store: Any, limit: int = 100) -> list[dict]:
    """Recorded runs, newest first, with JSON-safe wall times (`covered_files` counts per-test coverage only)."""
    return [{**row, "suite_seconds": _finite(row.get("suite_seconds"))} for row in store.run_summaries(limit)]


def run_detail(store: Any, sha: str) -> dict | None:
    """One recorded run with `durations` sorted slowest first (null durations last) and `failing_cases`."""
    row = store.run_detail(sha)
    if row is None:
        return None
    durations_map: dict[str, float | None] = {t: _finite(s) for t, s in row["durations"].items()}
    ordered = sorted(
        durations_map.items(),
        key=lambda kv: (kv[1] is None, -(kv[1] if kv[1] is not None else 0.0), kv[0]),
    )
    return {
        **row,
        "suite_seconds": _finite(row.get("suite_seconds")),
        "durations": dict(ordered),
    }


def summary(eng: Any) -> dict:
    """The overview: target and adaptive level, the newest complete recorded run, and decision counts."""
    ch = eng.change(require_run=False)
    run = ch.prev
    return {"root": str(eng.root), "packages": eng.cfg.packages, "alpha": eng.cfg.alpha,
            "alpha_t": eng.ledger.alpha_t(), "calibration_size": eng.ledger.size(),
            "recorded_commit": ch.base if run is not None else None, **run_numbers(run), **eng.store.counts()}


def calibration(store: Any) -> dict:
    """Observed miss rate of labelled calibrated decisions over time, against the target and the level."""
    rows = store.labelled("calibrated")
    points, misses = [], 0
    for i, (did, alpha, alpha_t, missed) in enumerate(rows, 1):
        misses += missed
        points.append({"n": i, "decision_id": did, "alpha": alpha, "alpha_t": alpha_t, "observed_miss_rate": misses / i})
    return {"points": points, "labelled": len(rows), "misses": misses}
