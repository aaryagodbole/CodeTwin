"""Test time saved, in money: `codetwin savings --cost`, `GET /api/savings?cost=true` and the dashboard card.

An estimate with its assumptions shown, never a measured bill. It prices the test time selection saved at the
per-minute rate of one runner type, and scales the observed window of decisions to a week and a month. It is always
returned together with the observed miss rate, never alone (#158).
"""
from __future__ import annotations

import math
from typing import Any

# GitHub-hosted standard runners, USD per minute (docs.github.com/en/billing/reference/actions-runner-pricing,
# rates from 1 January 2026). Check the live page: prices change. Override in .codetwin.toml under [cost].
GITHUB_RATES = {"linux": 0.006, "linux-arm": 0.005, "linux-slim": 0.002, "windows": 0.010, "macos": 0.062}
DEFAULT_RUNNER = "linux"
RATES_AS_OF = "2026-01-01"
DAY = 86400.0
MIN_DAYS = 1.0          # a window shorter than this is not scaled to a week or month


def rate(section: dict | list) -> tuple[str, float, str]:
    """(runner, USD per minute, where the rate came from) from the [cost] table of .codetwin.toml:

        [cost]
        runner = "linux"              # a key of GITHUB_RATES or of `rates`
        price_per_minute = 0.008      # optional: overrides the runner's rate
        rates = { gpu = 0.07 }        # optional: own runner types or rates
    """
    sec = section if isinstance(section, dict) else {}
    rates = {**GITHUB_RATES, **{str(k): float(v) for k, v in (sec.get("rates") or {}).items()}}
    runner = str(sec.get("runner", DEFAULT_RUNNER))
    if sec.get("price_per_minute") is not None:
        price = float(sec["price_per_minute"])
        source = "price_per_minute in .codetwin.toml"
    elif runner in rates:
        price = rates[runner]
        source = (f"GitHub-hosted {runner} runner rate as of {RATES_AS_OF}" if runner in GITHUB_RATES
                  and runner not in (sec.get("rates") or {}) else "rates in .codetwin.toml")
    else:
        raise ValueError(f"[cost] runner {runner!r} has no rate; known: {', '.join(sorted(rates))}, or set "
                         "price_per_minute")
    if not math.isfinite(price) or price < 0:
        raise ValueError(f"[cost] price per minute must be a finite number >= 0, got {price}")
    return runner, price, source


def estimate(data: dict, section: dict | list) -> dict[str, Any]:
    """Money saved for the output of `savings.savings()` (which must carry `first_recorded`/`last_recorded`)."""
    runner, price, source = rate(section)
    saved_min = data["seconds_saved"] / 60.0
    span = (data.get("last_recorded") or 0) - (data.get("first_recorded") or 0)
    days = span / DAY if data.get("decisions", 0) > 1 else 0.0
    total = saved_min * price
    scaled = days >= MIN_DAYS
    per_day = total / days if scaled else None
    assumptions = [
        f"{runner} runner at {price:g} USD per minute ({source})",
        "one CI job per decision; a matrix of N jobs saves about N times as much",
        "saved time = full recorded suite time minus the selected tests' recorded time, per decision",
    ]
    if scaled:
        assumptions.append(f"week and month scaled from {days:.1f} days of decisions (30-day month)")
    else:
        assumptions.append(f"decisions span less than {MIN_DAYS:g} day: not scaled to a week or month")
    if data.get("skipped"):
        assumptions.append(f"{data['skipped']} decisions without their recorded run are left out")
    return {
        "currency": "USD", "runner": runner, "price_per_minute": price, "source": source,
        "saved_total": round(total, 2),
        "saved_per_week": round(per_day * 7, 2) if per_day is not None else None,
        "saved_per_month": round(per_day * 30, 2) if per_day is not None else None,
        "days_observed": round(days, 1),
        "assumptions": assumptions,
        # shown with the money, never without it
        "missed": data["missed"], "labelled": data["labelled"],
    }
