"""Compute test time saved by selection across stored decisions."""
from __future__ import annotations

from typing import Any


def savings(store: Any, limit: int | None = None) -> dict:
    """Test-time savings and outcome summary across stored decisions (all stored decisions by default).

    For each decision, compares full recorded suite time (`durations` of its base run) against the durations of
    `selected` tests. Decisions whose base run is missing from the store are counted in `skipped` and left out of the
    duration totals.
    """
    durations_by_sha: dict[str, dict[str, float] | None] = {}
    if limit is not None and limit <= 0:
        rows = []
    else:
        with store._tx(immediate=False):
            rows = store.decisions(limit)
            # One query per 500 bases, not two per base: the overview asks for this on every load.
            found = store.durations_many(d["base"] for d in rows)
            for base in {d["base"] for d in rows}:
                durations_by_sha[base] = found.get(base)

    seconds_full = 0.0
    seconds_saved = 0.0
    skipped = 0
    times: list[float] = []      # decisions whose saved time is counted: the window the money covers
    abstentions = 0
    labelled = 0
    missed = 0

    for d in rows:
        if d.get("decision") == "abstain":
            abstentions += 1
        m = d.get("missed")
        if m is not None:
            labelled += 1
            if m is True:
                missed += 1

        run_durations = durations_by_sha[d["base"]]
        if run_durations is None:
            skipped += 1
            continue

        if isinstance(d.get("recorded"), (int, float)):
            times.append(d["recorded"])
        full = sum(run_durations.values())
        selected = sum(run_durations.get(t, 0.0) for t in set(d.get("selected") or []))
        seconds_full += full
        seconds_saved += full - selected

    percent_saved = round(100.0 * seconds_saved / seconds_full, 1) if seconds_full > 0 else 0.0
    return {
        "decisions": len(rows),
        "seconds_full": round(seconds_full, 3),
        "seconds_saved": round(seconds_saved, 3),
        "percent_saved": percent_saved,
        "abstentions": abstentions,
        "labelled": labelled,
        "missed": missed,
        "skipped": skipped,
        "first_recorded": min(times) if times else None,
        "last_recorded": max(times) if times else None,
    }
