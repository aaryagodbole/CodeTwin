"""List stored selection decisions in the terminal (table, JSON or CSV)."""
from __future__ import annotations

import argparse
import csv
import sys
from datetime import datetime

from .. import views
from ._util import engine, print_json

NAME, HELP, ORDER = "decisions", "list stored decisions, newest first", 62

MAX_LIMIT = 2**63 - 1
CSV_COLUMNS = ["id", "recorded", "base", "mode", "decision", "residual_risk", "missed", "selected"]


def _positive_int(raw: str) -> int:
    value = int(raw)
    if value < 1 or value > MAX_LIMIT:
        raise argparse.ArgumentTypeError(f"must be between 1 and {MAX_LIMIT}")
    return value


def _missed_label(missed: bool | None) -> str:
    if missed is None:
        return "-"
    return "yes" if missed else "no"


def add_arguments(p: argparse.ArgumentParser) -> None:
    p.add_argument("--limit", type=_positive_int, default=20, help="maximum decisions to show (default: 20)")
    fmt = p.add_mutually_exclusive_group()
    fmt.add_argument("--json", action="store_true", help="machine-readable JSON array")
    fmt.add_argument("--csv", action="store_true", help="CSV table with selected tests joined by ';'")


def run(args: argparse.Namespace) -> int:
    with engine(args) as eng:
        rows = [views.decision_row(d) for d in eng.store.decisions(args.limit)]

    if args.json:
        print_json(rows)
        return 0

    if args.csv:
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8")
        writer = csv.writer(sys.stdout, lineterminator="\n")
        writer.writerow(CSV_COLUMNS)
        for d in rows:
            when = datetime.fromtimestamp(d["recorded"]).astimezone().isoformat(sep=" ", timespec="seconds")
            risk = "" if d["residual_risk"] is None else f"{d['residual_risk']:.4f}"
            writer.writerow([
                d["id"],
                when,
                d["base"],
                d["mode"],
                d["decision"],
                risk,
                _missed_label(d["missed"]),
                ";".join(d["selected"]),
            ])
        return 0

    if not rows:
        print("no decisions yet (run codetwin select)")
        return 0

    for d in rows:
        when = datetime.fromtimestamp(d["recorded"]).strftime("%Y-%m-%d %H:%M")
        risk = "-" if d["residual_risk"] is None else f"{d['residual_risk'] * 100:.1f}%"
        n = len(d["selected"])
        tests_label = f"{n} {'test' if n == 1 else 'tests'}"
        print(f"#{d['id']}  {when}  {d['decision']}  risk {risk}  {tests_label}  missed: {_missed_label(d['missed'])}")
    return 0
