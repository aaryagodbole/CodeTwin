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


def rate(section: object) -> tuple[str, float, str]:
    """(runner, USD per minute, where the rate came from) from the [cost] table of .codetwin.toml:

        [cost]
        runner = "linux"              # a key of GITHUB_RATES or of `rates`
        price_per_minute = 0.008      # optional: overrides the runner's rate
        rates = { gpu = 0.07 }        # optional: own runner types or rates
    """
    # only an absent value takes a default: `[[cost]]` or `rates = false` must fail, not price the Linux rate
    if not isinstance(section, dict):
        raise ValueError("[cost] must be a table")
    sec = section
    own = sec.get("rates", {})
    if not isinstance(own, dict):
        raise ValueError("[cost] rates must be a table of runner = price per minute")
    rates = {**GITHUB_RATES, **{str(k): _price(v, f"rates.{k}") for k, v in own.items()}}
    runner = str(sec.get("runner", DEFAULT_RUNNER))
    if sec.get("price_per_minute") is not None:
        price = _price(sec["price_per_minute"], "price_per_minute")
        source = "price_per_minute in .codetwin.toml"
    elif runner in rates:
        price = rates[runner]
        source = (f"GitHub-hosted {runner} runner rate as of {RATES_AS_OF}" if runner in GITHUB_RATES
                  and runner not in own else "rates in .codetwin.toml")
    else:
        raise ValueError(f"[cost] runner {runner!r} has no rate; known: {', '.join(sorted(rates))}, or set "
                         "price_per_minute")
    return runner, price, source


def _price(v: object, name: str) -> float:
    # bool is an int in Python: `price_per_minute = true` must not become 1 USD per minute
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v < 0:
        raise ValueError(f"[cost] {name} must be a finite number >= 0, got {v!r}")
    return float(v)


def estimate(data: dict, section: object) -> dict[str, Any]:
    """Money saved for the output of `savings.savings()` (which must carry `first_recorded`/`last_recorded`)."""
    runner, price, source = rate(section)
    saved_min = data["seconds_saved"] / 60.0
    span = (data.get("last_recorded") or 0) - (data.get("first_recorded") or 0)
    counted = data.get("decisions", 0) - data.get("skipped", 0)
    days = span / DAY if counted > 1 else 0.0
    total = saved_min * price
    scaled = days >= MIN_DAYS
    # n decisions span n-1 intervals: the rate is (n-1)/n of the total per observed day
    per_day = total * (counted - 1) / counted / days if scaled else None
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
