"""Show total test time saved by selection and how often a selection missed a test."""
from __future__ import annotations

import argparse

from ..savings import savings
from ._util import engine, print_json

NAME, HELP, ORDER = "savings", "test time saved by selection, and how often it missed", 61


def add_arguments(p: argparse.ArgumentParser) -> None:
    p.add_argument("--json", action="store_true", help="machine-readable JSON summary")


def run(args: argparse.Namespace) -> int:
    with engine(args) as eng:
        data = savings(eng.store)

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
    return 0
