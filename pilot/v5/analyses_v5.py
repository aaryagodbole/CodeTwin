"""Study v5: analyses A3 (test error budget), A4 (drift alarm) and A5 (blind-spot price tag) of
pilot/v5/PREREGISTRATION.md, on the per-change records of any study (pilot/data, pilot/v4/data, pilot/v5/data).

Every number is reported per language group and as the macro-average over groups (each group weighted equally).
The test-level risk model is trained leave-one-language-out (--training lolo, the pre-registered setting);
--training lopo (leave-one-project-out) exists only to check the code on a single-language data set and is not
reported.

Usage: python analyses_v5.py --data DIR --groups groups.json [--training lolo] [--out results_v5.json]
       groups.json maps project name -> language group, e.g. {"click": "python", "gin": "go", ...}
"""
from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import analyze as A  # noqa: E402

ALPHAS = [0.05, 0.10, 0.20]
MAIN_ALPHA = 0.10
B_RESAMPLES = 10_000
TRIGGERS = ["dynamic_call", "untested_change", "static_runtime_conflict", "module_level_change"]
# A4
CUSUM_H = 2.0
VIOL_WINDOW, VIOL_MARGIN = 20, 0.05
# A3
BUDGET_W = 30


def models_for(data, group_of, training):
    """Test-level model and recalibration for every project, trained without its language (lolo) or project."""
    out = {}
    for p, cs in data.items():
        if training == "lolo":
            train_set = [c for q, qs in data.items() if group_of[q] != group_of[p] for c in qs]
        else:
            train_set = [c for q, qs in data.items() if q != p and group_of[q] == group_of[p] for c in qs]
        calib, _ = A.split(cs)
        m = A.train(train_set) if train_set else None
        out[p] = (m, A.fit_recalibration(calib, m))
    return out


def miss(c, sel):
    return 0.0 if c["affected"] <= sel else 1.0


# ------------------------------------------------------------------ A5 blind-spot price tag
def price_tag(data, group_of, models):
    rows = {}                                    # group -> list of (trigger flags, risk flag, miss)
    for p, cs in data.items():
        m, recal = models[p]
        _, test = A.split(cs)
        for c in test:
            sel = A.baseline_sets(c)["Line coverage"]
            s = A.scores_of(m, c)
            flags = {k: bool(c["trig_line"].get(k)) for k in TRIGGERS}
            flags["risk"] = A.residual_risk(c, s, sel, recal) > MAIN_ALPHA
            rows.setdefault(group_of[p], []).append((flags, miss(c, sel)))
    rng = np.random.default_rng(0)
    res = {}
    for g, rs in rows.items():
        y = np.array([r[1] for r in rs])
        res[g] = {"changes": len(rs), "misses": int(y.sum())}
        for k in TRIGGERS + ["risk"]:
            f = np.array([r[0][k] for r in rs])
            def delta(idx):
                ff, yy = f[idx], y[idx]
                if ff.all() or (~ff).all():
                    return np.nan
                return yy[ff].mean() - yy[~ff].mean()
            d = delta(np.arange(len(rs)))
            boots = [delta(rng.integers(0, len(rs), len(rs))) for _ in range(B_RESAMPLES)]
            boots = np.array([b for b in boots if not np.isnan(b)])
            res[g][k] = {"delta": None if np.isnan(d) else float(d),
                         "ci": [float(np.percentile(boots, 2.5)), float(np.percentile(boots, 97.5))] if len(boots) else None,
                         "share_of_misses_with_k": float(y[f].sum() / y.sum()) if y.sum() else None,
                         "fires": float(f.mean())}
    return res


# ------------------------------------------------------------------ A4 drift alarm
def drift_alarm(data, group_of, models):
    res = {}
    for a in ALPHAS:
        k_, h = a / 2, CUSUM_H
        per_group = {}
        for p, cs in data.items():
            m, _ = models[p]
            calib, test = A.split(cs)
            lam = A.crc_threshold(calib, m, a)
            e = [miss(c, A.calibrated_set(c, A.scores_of(m, c), lam)) for c in test]
            alarms, S = [], 0.0
            for t, et in enumerate(e):
                S = max(0.0, S + et - a - k_)
                if S > h:
                    alarms.append(t)
                    S = 0.0
            viol_ends = [t for t in range(VIOL_WINDOW - 1, len(e))
                         if np.mean(e[t - VIOL_WINDOW + 1:t + 1]) > a + VIOL_MARGIN]
            # violation periods: maximal runs of window ends
            periods = []
            for t in viol_ends:
                if periods and t == periods[-1][1] + 1:
                    periods[-1][1] = t
                else:
                    periods.append([t, t])
            caught = sum(any(end - VIOL_WINDOW < al <= end for al in alarms) for _, end in periods)
            false = sum(not any(st - VIOL_WINDOW + 1 <= al + VIOL_WINDOW and al <= en for st, en in periods)
                        for al in alarms)
            g = per_group.setdefault(group_of[p], {"projects": 0, "test_changes": 0, "alarms": 0,
                                                   "violation_periods": 0, "periods_caught": 0, "false_alarms": 0,
                                                   "static_miss": []})
            g["projects"] += 1
            g["test_changes"] += len(e)
            g["alarms"] += len(alarms)
            g["violation_periods"] += len(periods)
            g["periods_caught"] += caught
            g["false_alarms"] += false
            g["static_miss"] += e
        for g in per_group.values():
            g["static_miss"] = float(np.mean(g["static_miss"])) if g["static_miss"] else None
        res[str(a)] = per_group
    return res


# ------------------------------------------------------------------ A3 test error budget
def error_budget(data, group_of, models):
    res = {}
    for a in ALPHAS:
        per_group = {}
        for p, cs in data.items():
            m, _ = models[p]
            calib, test = A.split(cs)
            lam_fixed = A.crc_threshold(calib, m, a)
            cache = {}
            def lam_at(level):
                key = round(level, 4)
                if key not in cache:
                    cache[key] = A.crc_threshold(calib, m, key) if key > 0 else -1.0
                return cache[key]
            g = per_group.setdefault(group_of[p], {"windows": 0, "over_budget_budget": 0, "over_budget_fixed": 0,
                                                   "misses_budget": [], "misses_fixed": [],
                                                   "saved_budget": [], "saved_fixed": []})
            for w0 in range(0, len(test) - BUDGET_W + 1, BUDGET_W):
                win = test[w0:w0 + BUDGET_W]
                B = a * BUDGET_W
                mb = mf = 0.0
                sb, sf = [], []
                for t, c in enumerate(win, start=1):
                    s = A.scores_of(m, c)
                    level = min(1.0, max(0.0, (B - mb) / (BUDGET_W - t + 1)))
                    sel_b = A.calibrated_set(c, s, lam_at(level))
                    sel_f = A.calibrated_set(c, s, lam_fixed)
                    mb += miss(c, sel_b)
                    mf += miss(c, sel_f)
                    sb.append(A.evaluate_set(c, sel_b)["time_red"])
                    sf.append(A.evaluate_set(c, sel_f)["time_red"])
                g["windows"] += 1
                g["over_budget_budget"] += mb > B
                g["over_budget_fixed"] += mf > B
                g["misses_budget"].append(mb)
                g["misses_fixed"].append(mf)
                g["saved_budget"] += sb
                g["saved_fixed"] += sf
        for g in per_group.values():
            for key in ("misses_budget", "misses_fixed", "saved_budget", "saved_fixed"):
                g[key] = float(np.mean(g[key])) if g[key] else None
        res[str(a)] = per_group
    return res


def macro(res_by_group, keys):
    vals = {k: [g[k] for g in res_by_group.values() if g.get(k) is not None] for k in keys}
    return {k: (float(np.mean(v)) if v else None) for k, v in vals.items()}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--groups", required=True)
    ap.add_argument("--training", choices=["lolo", "lopo"], default="lolo")
    ap.add_argument("--out", default="results_v5.json")
    args = ap.parse_args()
    A.DATA = Path(args.data).resolve()
    group_of = json.loads(Path(args.groups).read_text())
    random.seed(0)
    data = {}
    # projects of the Python study keep their co-change history in meta.json; the other studies store it per
    # change and are read with the loader of pilot/v4/analyze_v4.py (as in main_v5.py)
    sys.path.insert(0, str(HERE.parent / "v4"))
    import analyze_v4 as V
    V.DATA = V.an.DATA = A.DATA
    for p in group_of:
        meta = json.loads((A.DATA / p / "meta.json").read_text())
        loader = A.load_changes if "history" in meta else V.an.load_changes
        _, cs, _, _ = loader(p)
        if cs:
            data[p] = cs
    models = models_for(data, group_of, args.training)
    out = {"training": args.training, "groups": {g: sorted(p for p in data if group_of[p] == g) for g in set(group_of.values())},
           "A5_price_tag": price_tag(data, group_of, models),
           "A4_drift_alarm": drift_alarm(data, group_of, models),
           "A3_error_budget": error_budget(data, group_of, models)}
    for a in map(str, ALPHAS):
        out["A3_error_budget"][a]["_macro"] = macro(out["A3_error_budget"][a],
            ["misses_budget", "misses_fixed", "saved_budget", "saved_fixed"])
    Path(args.out).write_text(json.dumps(out, indent=1))
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
