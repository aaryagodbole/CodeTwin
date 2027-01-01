"""Show total test time saved by selection and how often a selection missed a test."""
from __future__ import annotations

import argparse

from ..savings import savings
from ._util import engine, print_json

NAME, HELP, ORDER = "savings", "test time saved by selection, and how often it missed", 61


def add_arguments(p: argparse.ArgumentParser) -> None:
    p.add_argument("--json", action="store_true", help="machine-readable JSON summary")
    p.add_argument("--cost", action="store_true",
                   help="also estimate money saved per week and month ([cost] in .codetwin.toml; see docs/cost.md)")


def run(args: argparse.Namespace) -> int:
    with engine(args) as eng:
        data = savings(eng.store)
        if args.cost:
            from ..cost import estimate
            try:
                data["cost"] = estimate(data, eng.cfg.raw.get("cost", {}))
            except ValueError as e:
                raise SystemExit(f"codetwin savings: {e}") from None

    if args.json:
        print_json(data)
        return 0

    saved_min = round(data["seconds_saved"] / 60)
    full_min = round(data["seconds_full"] / 60)
    pct = round(data["percent_saved"])
    msg = (
        f"{data['decisions']} decisions · saved {saved_min} min of {full_min} ({pct}%) · "
        f"{data['abstentions']} abstentions · "
        f"{data['missed']} of {data['labelled']} labelled selections missed a test"
    )
    if data["skipped"]:
        msg += f" · {data['skipped']} skipped (run missing)"
    print(msg)
    if args.cost:
        c = data["cost"]
        line = f"estimated {c['saved_total']:.2f} {c['currency']} saved"
        if c["saved_per_month"] is not None:
            line += f" · about {c['saved_per_week']:.2f} per week, {c['saved_per_month']:.2f} per month"
        print(line + f" · {c['missed']} of {c['labelled']} labelled selections missed a test")
        for a in c["assumptions"]:
            print(f"  assumes: {a}")
    return 0
