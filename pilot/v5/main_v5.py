"""Study v5 main analysis: every language group under one protocol, with the pre-registered analyses A1
(coverage-anchored selection) and A2 (DtACI) next to the earlier methods (pilot/v5/PREREGISTRATION.md).

Sources (any may be missing):
  --py DIR      Python history and larger projects (pilot/data layout, loaded with pilot/analyze.py)
  --v5 DIR      single-language and mixed-language histories (pilot/v5/data, loaded like pilot/v4/data)
  --v4 DIR      multi-language pull requests of study v4 (reported separately: different protocol)

Groups: Python projects -> "python"; v5 single-language projects -> their language; v5 mixed -> "mixed";
v4 projects -> "<language> (PR)". The model of a project is trained on the projects of every other group
(leave-one-language-out). Headline numbers are macro-averages over the history groups (each group weight 1).

Usage: python main_v5.py --py ../data --v5 data --v4 ../v4/data --out results_main_v5.json
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent / "v4"))
import analyze as A  # noqa: E402

ALPHAS = [0.05, 0.10, 0.20]
GAMMA = 0.02
DT_GAMMAS = [0.001, 0.002, 0.004, 0.008, 0.016, 0.032, 0.064, 0.128]
DT_ETA, DT_SIGMA = 2.0, 1 / 80


# ------------------------------------------------------------------ loading
def load_sources(py, v5, v4):
    data, group, source = {}, {}, {}
    if py:
        A.DATA = Path(py).resolve()
        for p in sorted(d.name for d in A.DATA.iterdir() if (d / "meta.json").exists()):
            _, cs, _, _ = A.load_changes(p)
            if cs:
                data[p], group[p], source[p] = cs, "python", "history"
    for d, kind in ((v5, "v5"), (v4, "v4")):
        if not d:
            continue
        import analyze_v4 as V
        V.DATA = Path(d).resolve()
        V.an.DATA = V.DATA
        V.LANG.clear()
        for p in sorted(x.name for x in V.DATA.iterdir() if (x / "meta.json").exists()):
            _, cs, _, _ = V.an.load_changes(p)
            if not cs:
                continue
            lang = (json.loads((V.DATA / p / "lang.json").read_text()).get("language") or "?") \
                if (V.DATA / p / "lang.json").exists() else "?"
            key = f"{kind}:{p}"
            data[key] = cs
            if kind == "v5":
                group[key] = "mixed" if p.startswith("mixed_") else lang
                source[key] = "history"
            else:
                group[key] = f"{lang} (PR)"
                source[key] = "pr"
    return data, group, source


# ------------------------------------------------------------------ selections
def miss(c, sel):
    return 0.0 if c["affected"] <= sel else 1.0


def file_cov(c):
    return {t for t in c["universe"] if c["rows"][t]["cov_file"] > 0}


def anchored_set(c, s, lam):
    base = A.forced(c) | file_cov(c)
    if lam < 0:
        return base
    return A.forced(c) | {t for t in file_cov(c) if s[t] >= lam}


def crc_anchored(calib, model, alpha):
    n = len(calib)
    if n == 0:
        return -1.0
    mins = []
    for c in calib:
        s, F, FC = A.scores_of(model, c), A.forced(c), file_cov(c)
        need = [t for t in c["affected"] if t not in F]
        if any(t not in FC for t in need):
            mins.append(-math.inf)                     # missed at every threshold
        else:
            ps = [s[t] for t in need if t in s]
            mins.append(min(ps) if ps else math.inf)
    cands = sorted(set([0.0] + [m for m in mins if m not in (math.inf, -math.inf)] + [1.0]))
    best = -1.0
    for lam in cands:
        risk = sum(1 for m in mins if lam > m) / n
        if n / (n + 1) * risk + 1 / (n + 1) <= alpha:
            best = max(best, lam)
    return best


def online(cs, k, model, alpha, anchored, mode):
    """mode: 'aci' (one step size) or 'dtaci' (experts). Returns [(selection, level)] for cs[k:]."""
    thr = crc_anchored if anchored else A.crc_threshold
    mk = (lambda c, s, lam: anchored_set(c, s, lam)) if anchored else A.calibrated_set
    out = []
    if mode == "aci":
        a_t = alpha
        for j in range(k, len(cs)):
            cal = cs[max(0, j - k): j]
            lam = thr(cal, model, min(a_t, 1.0)) if a_t > 0 else -1.0
            c = cs[j]
            sel = mk(c, A.scores_of(model, c), lam)
            out.append((sel, a_t))
            a_t += GAMMA * (alpha - miss(c, sel))
        return out
    K = len(DT_GAMMAS)
    levels, w = [alpha] * K, np.ones(K) / K
    for j in range(k, len(cs)):
        cal = cs[max(0, j - k): j]
        c, s = cs[j], A.scores_of(model, cs[j])
        def sel_at(level):
            lam = thr(cal, model, min(level, 1.0)) if level > 0 else -1.0
            return mk(c, s, lam)
        level = float(np.dot(w, levels))
        sel = sel_at(level)
        out.append((sel, level))
        # largest level whose selection is still safe (selections shrink as the level grows)
        lo, hi = 0.0, 1.0
        if miss(c, sel_at(0.0)):
            beta = 0.0
        else:
            for _ in range(12):
                mid = (lo + hi) / 2
                lo, hi = (mid, hi) if not miss(c, sel_at(mid)) else (lo, mid)
            beta = lo
        def pinball(b, th):
            d = b - th
            return alpha * d - min(0.0, d)
        losses = np.array([pinball(beta, a) for a in levels])
        w = w * np.exp(-DT_ETA * losses)
        w = w / w.sum() if w.sum() > 0 else np.ones(K) / K
        w = (1 - DT_SIGMA) * w + DT_SIGMA / K
        errs = [miss(c, sel_at(a)) for a in levels]
        levels = [a + g * (alpha - e) for a, g, e in zip(levels, DT_GAMMAS, errs)]
    return out


# ------------------------------------------------------------------ evaluation
def evaluate(data, group, source):
    models = {}
    for p, cs in data.items():
        train_set = [c for q, qs in data.items() if group[q].split(" ")[0] != group[p].split(" ")[0] for c in qs]
        calib, _ = A.split(cs)
        m = A.train(train_set) if train_set else None
        models[p] = (m, A.fit_recalibration(calib, m))
    rows = {}                                           # method -> project -> [(miss, time_saved)]
    def add(meth, p, c, sel):
        rows.setdefault(meth, {}).setdefault(p, []).append((miss(c, sel), A.evaluate_set(c, sel)["time_red"]))
    for p, cs in data.items():
        m, recal = models[p]
        calib, test = A.split(cs)
        k = len(calib)
        for c in test:
            b = A.baseline_sets(c)
            add("file coverage", p, c, b["File coverage"])
            add("line coverage", p, c, b["Line coverage"])
        for a in ALPHAS:
            lam = A.crc_threshold(calib, m, a)
            lam_an = crc_anchored(calib, m, a)
            for c in test:
                s = A.scores_of(m, c)
                add(f"static {a}", p, c, A.calibrated_set(c, s, lam))
                add(f"static anchored {a}", p, c, anchored_set(c, s, lam_an))
            for anch in (False, True):
                for mode in ("aci", "dtaci"):
                    name = f"{mode}{' anchored' if anch else ''} {a}"
                    for c, (sel, _) in zip(test, online(cs, k, m, a, anch, mode)):
                        add(name, p, c, sel)
                        if mode == "aci" and not anch:
                            rc = A.residual_risk(c, A.scores_of(m, c), sel, recal)
                            add(f"aci+abstain {a}", p, c, sel | file_cov(c) | A.forced(c) if rc > a else sel)
                            # exploratory (not pre-registered): how often the rule abstains, and whether
                            # the misses of ACI alone came with r(c) > alpha (flagged) or without (silent)
                            ms = miss(c, sel)
                            for nm, v in (("abstain rate", rc > a), ("flagged miss", ms and rc > a),
                                          ("silent miss", ms and not rc > a)):
                                rows.setdefault(f"aci {nm} {a}", {}).setdefault(p, []).append((float(v), 0.0))
    groups = sorted(set(group.values()))
    res = {"groups": {g: sorted(p for p in data if group[p] == g) for g in groups}, "methods": {}}
    for meth, per_p in rows.items():
        out = {}
        for g in groups:
            vals = [x for p in per_p if group[p] == g for x in per_p[p]]
            if vals:
                out[g] = {"n": len(vals), "miss": float(np.mean([v[0] for v in vals])),
                          "saved": float(np.mean([v[1] for v in vals]))}
        hist = [g for g in out if not g.endswith("(PR)")]
        out["_macro_history"] = {"groups": len(hist), "miss": float(np.mean([out[g]["miss"] for g in hist])) if hist else None,
                                 "saved": float(np.mean([out[g]["saved"] for g in hist])) if hist else None}
        res["methods"][meth] = out
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--py"); ap.add_argument("--v5"); ap.add_argument("--v4")
    ap.add_argument("--out", default="results_main_v5.json")
    a = ap.parse_args()
    data, group, source = load_sources(a.py, a.v5, a.v4)
    print({g: sum(1 for p in data if group[p] == g) for g in sorted(set(group.values()))}, flush=True)
    res = evaluate(data, group, source)
    Path(a.out).write_text(json.dumps(res, indent=1))
    print(f"wrote {a.out}")


if __name__ == "__main__":
    main()
