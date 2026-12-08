"""Replay labelled history under other risk targets: what the calibrated threshold alone would have run and missed.

Every labelled change keeps each candidate test's score and which tests `learn` found affected, so a different
target alpha can be replayed exactly, in order, without running anything: before each change the CRC threshold is
computed from the changes before it (as `select` does), the change runs its forced tests plus every test scoring at
or above the threshold, and it misses if an affected test scored below. Two parts of the real pipeline are left out
on purpose, so the curve shows the threshold's own trade-off: the adaptive level (alpha_t) and the abstain safety net
(the broader run when the estimated residual risk is above the target). `actual` reports what really happened.
"""
from __future__ import annotations

import math

from ..store.db import CALIBRATION_WINDOW
from .calibration import crc_threshold

UNCALIBRATED_THRESHOLD = 0.5            # same as engine.UNCALIBRATED_THRESHOLD (not imported: engine imports risk)
ALPHAS = (0.02, 0.05, 0.10, 0.15, 0.20, 0.30)


def _min_affected(c: dict) -> float:
    s = [c["scores"][t] for t in c["affected"] if t in c["scores"] and t not in c["forced"]]
    return min(s) if s else math.inf


def _cost(tests, durations: dict[str, float]) -> float:
    return sum(durations.get(t, 0.0) for t in tests)


def replay(changes: list[dict], alpha: float, durations: dict[str, dict[str, float]]) -> dict:
    """`changes`: Store.labelled_changes() (oldest first); `durations`: base sha -> test file -> seconds."""
    calib: list[float] = []
    ran = total = misses = 0
    secs = secs_total = 0.0
    for c in changes:
        window = calib[-CALIBRATION_WINDOW:]
        lam = crc_threshold(window, alpha) if len(window) >= math.ceil(1 / alpha) else UNCALIBRATED_THRESHOLD
        sel = set(c["scores"]) if lam < 0 else c["forced"] | {t for t, s in c["scores"].items() if s >= lam}
        misses += bool(c["affected"] - sel)
        ran, total = ran + len(sel), total + len(c["scores"])
        d = durations.get(c["base"], {})
        secs, secs_total = secs + _cost(sel, d), secs_total + _cost(c["scores"], d)
        calib.append(_min_affected(c))
    n = len(changes)
    return {"alpha": alpha, "changes": n, "misses": misses, "miss_rate": misses / n if n else 0.0,
            "run_share": ran / total if total else 1.0, "seconds_share": secs / secs_total if secs_total else None}


def actual(changes: list[dict], durations: dict[str, dict[str, float]]) -> list[dict]:
    """What each change really ran (abstains included), with the size and cost of the full suite it replaced."""
    out = []
    for c in changes:
        d = durations.get(c["base"], {})
        out.append({"id": c["id"], "verdict": c["verdict"], "missed": c["missed"], "ran": len(c["selected"]),
                    "total": len(c["scores"]), "ran_seconds": round(_cost(c["selected"], d), 3),
                    "total_seconds": round(_cost(c["scores"], d), 3)})
    return out
