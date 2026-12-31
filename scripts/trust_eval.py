"""Exploratory: were changes with more `trust` warnings missed more often? (#123)

Usage: python scripts/trust_eval.py ROOT --out docs/trust-evaluation.json [--workers 4]
ROOT is the extracted replication package of the study, version 3 (https://doi.org/10.5281/zenodo.24196585; see
docs/evaluation.md). Needs numpy and
scikit-learn, which CodeTwin itself does not.

Rule, fixed before the first run:
- Changes: the test part (after each project's calibration part) of every history project.
- Selection: ACI without abstention, as published, at targets 5%, 10% and 20%. 10% is the main one.
- Outcome: the selection missed at least one affected test.
- Warnings: the signals of report section `trust` that the study data can express, each by its nearest
  measure in the study (SIGNALS below). Not expressible: `weakcheck` (always unknown without running it), `freshness`
  (the study records every parent commit, so it is always ok) and `cross_repo` (single repositories).
- Main number: the chance that a missed change has more warnings than a change that was not missed (AUC, ties count
  half), computed within each language group and averaged over the groups that have both kinds. 0.5 means the warnings
  say nothing. 95% interval: 2,000 bootstrap samples of projects within groups.
The result is reported either way.
"""
from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import sys
from pathlib import Path
from typing import Any

import numpy as np

ALPHAS = (0.05, 0.10, 0.20)
SIGNALS = {
    "test_gaps": "a changed file is new, or no test ran any of its changed lines before",
    "changed_symbols": "a changed function was run by no test before (or a new file has no test that imports it)",
    "unknowns": "a changed file has dynamic constructs the analysis cannot follow",
    "change_risk": "the estimated residual risk of the selection is above the target",
}
_S: dict[str, Any] = {}      # study modules and data, inherited by the forked workers


def load(root: Path) -> None:
    sys.path[:0] = [str(root / "code/pilot/v5"), str(root / "code/pilot")]
    import main_v5
    data, group, source = main_v5.load_sources(str(root / "data/python"), str(root / "data/v5"),
                                               str(root / "data/pull_requests"))
    _S.update(M=main_v5, A=main_v5.A, data=data, group=group,
              history=[p for p in data if source[p] == "history"])


def language(group: str) -> str:
    return group.split(" ")[0]


def train(lang: str) -> tuple[str, Any]:
    """The study's risk model for one language: trained on every other language only."""
    data, group = _S["data"], _S["group"]
    return lang, _S["A"].train([c for p, cs in data.items() if language(group[p]) != lang for c in cs])


def rows_of(job: tuple[str, Any]) -> tuple[str, dict[float, list[tuple[bool, dict[str, bool]]]]]:
    """alpha -> [(missed, {signal: warns})] for the test changes of one project."""
    p, model = job
    A, M, cs = _S["A"], _S["M"], _S["data"][p]
    calib, test = A.split(cs)
    recal = A.fit_recalibration(calib, model)
    out = {}
    for a in ALPHAS:
        rows = []
        for c, (sel, _level) in zip(test, M.online(cs, len(calib), model, a, False, "aci"), strict=True):
            r = A.residual_risk(c, A.scores_of(model, c), sel, recal)
            rows.append((bool(M.miss(c, sel)), {
                "test_gaps": bool(c["trig_file"]["untested_change"]),
                "changed_symbols": bool(c["trig_line"]["untested_change"]),
                "unknowns": bool(c["trig_file"]["dynamic_call"]),
                "change_risk": bool(r > a)}))
        out[a] = rows
    return p, out


def auc(pos: np.ndarray, neg: np.ndarray) -> float:
    """P(value of a missed change > value of another change), ties half. Inputs: counts per value 0..n."""
    below = np.concatenate([[0.0], np.cumsum(neg)[:-1]])
    return float((pos * (below + neg / 2)).sum() / (pos.sum() * neg.sum()))


def summarise(rows: dict[str, list[tuple[bool, float]]], n_values: int, rng: np.random.Generator) -> dict:
    """Macro AUC over language groups with a bootstrap over projects. rows: project -> [(missed, value)]."""
    hist = {p: np.array([[sum(1 for m, v in r if m is miss and v == x) for x in range(n_values)]
                         for miss in (True, False)], dtype=float) for p, r in rows.items()}
    groups: dict[str, np.ndarray] = {}
    for g in sorted({_S["group"][p] for p in rows}):
        groups[g] = np.stack([hist[p] for p in rows if _S["group"][p] == g])

    def macro(pick: dict[str, np.ndarray]) -> tuple[float, dict[str, float]]:
        per = {}
        for g, h in groups.items():
            pos, neg = h[pick[g]].sum(0)
            if pos.sum() and neg.sum():
                per[g] = auc(pos, neg)
        return (float(np.mean(list(per.values()))) if per else float("nan")), per

    point, per = macro({g: np.arange(len(h)) for g, h in groups.items()})
    boot = [macro({g: rng.integers(0, len(h), len(h)) for g, h in groups.items()})[0] for _ in range(2000)]
    return {"auc": point, "ci95": [float(x) for x in np.nanpercentile(boot, [2.5, 97.5])], "groups": per}


def main() -> None:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("root", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--workers", type=int, default=4)
    args = ap.parse_args()
    load(args.root.resolve())
    group = _S["group"]
    projects = _S["history"]
    print(f"{len(projects)} projects, {sum(len(_S['data'][p]) for p in projects)} changes", flush=True)
    with mp.get_context("fork").Pool(args.workers) as pool:
        models = dict(pool.map(train, sorted({language(group[p]) for p in projects}), chunksize=1))
        got = dict(pool.map(rows_of, [(p, models[language(group[p])]) for p in projects], chunksize=1))
    res: dict[str, Any] = {"projects": len(projects), "signals": SIGNALS, "targets": {}}
    for a in ALPHAS:
        rng = np.random.default_rng(0)
        rows = {p: got[p][a] for p in projects}
        flat = [r for rs in rows.values() for r in rs]
        by_group = [[r for p in projects if group[p] == g for r in rows[p]] for g in sorted({group[p] for p in projects})]
        by_count = []
        for k in range(len(SIGNALS) + 1):
            m = [miss for miss, s in flat if sum(s.values()) == k]
            by_count.append({"warnings": k, "changes": len(m), "missed": sum(m),
                             "miss_rate": sum(m) / len(m) if m else None})
        per_signal = {}
        for name in SIGNALS:
            w, o = ([miss for miss, s in flat if s[name] is v] for v in (True, False))
            per_signal[name] = {"warns_on": len(w), "miss_rate_warning": sum(w) / len(w) if w else None,
                                "miss_rate_ok": sum(o) / len(o) if o else None,
                                **summarise({p: [(m, float(s[name])) for m, s in r] for p, r in rows.items()}, 2, rng)}
        res["targets"][str(a)] = {
            "changes": len(flat), "missed": sum(m for m, _ in flat),
            "macro_miss_rate": float(np.mean([np.mean([m for m, _ in g]) for g in by_group])),
            "warnings": summarise({p: [(m, float(sum(s.values()))) for m, s in r] for p, r in rows.items()},
                                  len(SIGNALS) + 1, rng),
            "by_count": by_count, "per_signal": per_signal}
    args.out.write_text(json.dumps(res, indent=1) + "\n", encoding="utf-8")
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
