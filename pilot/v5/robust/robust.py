"""Exploratory robustness analyses R1-R5 of PROTOCOL.md."""
import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent)); sys.path.insert(0, str(HERE.parent.parent))
import main_v5 as M  # noqa: E402
A = M.A
PY, V5, PR, OUT = sys.argv[1:5]


def load():
    alldata, allgroup, source = M.load_sources(PY, V5, PR)
    data = {p: cs for p, cs in alldata.items() if source[p] == "history"}
    group = {p: allgroup[p] for p in data}
    lang = lambda g: g.split(" ")[0]  # noqa: E731
    models = {}
    for g in set(group.values()):
        tr = [c for q, qs in alldata.items() if lang(allgroup[q]) != lang(g) for c in qs]
        models[g] = A.train(tr)
    full = {}
    for p in data:
        d = Path(V5) / p[3:] if p.startswith("v5:") else Path(PY) / p
        try:
            meta = json.loads((d / "meta.json").read_text())
            wt = meta.get("window_tests")
            full[p] = (len(set(wt)) <= len(set(data[p][0]["universe"]))) if wt else None
        except Exception:
            full[p] = None
    return data, group, models, full


def macro(per_group):
    keys = next(iter(per_group.values())).keys()
    return {k: float(np.mean([v[k] for v in per_group.values()])) for k in keys}


def run_methods(data, group, models, alpha=0.10, which=("aci", "anch", "abst")):
    """per project list of dicts with miss/saved for fc, line, aci, anch, abst and r, mutant coverage."""
    out = {}
    for p, cs in data.items():
        m = models[group[p]]
        calib, test = A.split(cs); k = len(calib)
        recal = A.fit_recalibration(calib, m)
        aci = M.online(cs, k, m, alpha, False, "aci")
        anc = M.online(cs, k, m, alpha, True, "aci")
        recs = []
        for c, (s_aci, _), (s_anc, _) in zip(test, aci, anc):
            b = A.baseline_sets(c)
            r = A.residual_risk(c, A.scores_of(m, c), s_aci, recal)
            s_ab = s_aci | M.file_cov(c) | A.forced(c) if r > alpha else s_aci
            sets = {"fc": b["File coverage"], "line": b["Line coverage"], "aci": s_aci, "anch": s_anc, "abst": s_ab}
            rec = {"r": r}
            muts = [set(x.get("killers") or []) for x in (c.get("mutants") or []) if x.get("killers")]
            for nm, S in sets.items():
                rec[nm] = (M.miss(c, S), A.evaluate_set(c, S)["time_red"],
                           (sum(1 for kl in muts if kl & S) / len(muts)) if muts else None)
            recs.append(rec)
        out[p] = recs
    return out


def by_group(data, group, recs, fn, keep=lambda p: True):
    per = {}
    for g in sorted(set(group.values())):
        ps = [p for p in data if group[p] == g and keep(p)]
        rs = [r for p in ps for r in recs[p]]
        if rs:
            v = fn(rs)
            if v is not None:
                per[g] = v
    return per


def auc(scores, labels):
    pos = [s for s, l in zip(scores, labels) if l]; neg = [s for s, l in zip(scores, labels) if not l]
    if not pos or not neg:
        return None
    gt = sum((p > n) + 0.5 * (p == n) for p in pos for n in neg)
    return gt / (len(pos) * len(neg))


def main():
    data, group, models, full = load()
    print("projects", len(data), flush=True)
    res = {}
    recs = run_methods(data, group, models)
    # R1
    def rel(rs):
        r = np.array([x["r"] for x in rs]); y = np.array([x["aci"][0] for x in rs])
        ece = 0.0
        for lo in np.linspace(0, 0.8, 5):
            msk = (r >= lo) & (r < lo + 0.2 if lo < 0.8 else r <= 1.0)
            if msk.any():
                ece += msk.mean() * abs(r[msk].mean() - y[msk].mean())
        a = auc(list(r), list(y))
        return {"mean_r": float(r.mean()), "observed": float(y.mean()), "brier": float(((r - y) ** 2).mean()),
                "brier_const": float(((y.mean() - y) ** 2).mean()), "ece": float(ece),
                "auc": a if a is not None else float("nan"), "n": len(rs)}
    g1 = by_group(data, group, recs, rel)
    res["R1"] = {"groups": g1, "macro": {k: float(np.nanmean([v[k] for v in g1.values()])) for k in next(iter(g1.values()))}}
    print("R1", {k: round(v, 3) for k, v in res["R1"]["macro"].items()}, flush=True)
    # R2
    def fault(rs):
        rows = [x for x in rs if x["fc"][2] is not None]
        if not rows:
            return None
        return {nm: float(np.mean([x[nm][2] for x in rows])) for nm in ("fc", "line", "aci", "anch", "abst")} | {"n": len(rows)}
    g2 = by_group(data, group, recs, fault)
    res["R2"] = {"groups": g2, "macro": macro({g: {k: v for k, v in d.items() if k != "n"} for g, d in g2.items()})}
    print("R2", {k: round(v, 3) for k, v in res["R2"]["macro"].items()}, flush=True)
    # R5
    for name, keep in (("full_universe", lambda p: full[p] is True), ("sampled_universe", lambda p: full[p] is False)):
        def ms(rs):
            return {f"{nm}_{i}": float(np.mean([x[nm][j] for x in rs])) for nm in ("fc", "line", "aci", "anch")
                    for j, i in ((0, "miss"), (1, "saved"))}
        g5 = by_group(data, group, recs, ms, keep)
        res.setdefault("R5", {})[name] = {"projects": sum(1 for p in data if keep(p)), "groups": g5,
                                          "macro": macro(g5) if g5 else {}}
    print("R5", {k: (v["projects"], {kk: round(vv, 3) for kk, vv in v["macro"].items()}) for k, v in res["R5"].items()}, flush=True)
    # R3
    rng = np.random.default_rng(0)
    res["R3"] = {}
    for a in (0.05, 0.10, 0.20):
        ra = recs if a == 0.10 else run_methods(data, group, models, alpha=a)
        diffs = {p: (np.mean([x["anch"][1] - x["fc"][1] for x in ra[p]]), np.mean([x["anch"][0] - x["fc"][0] for x in ra[p]]),
                     len(ra[p])) for p in data if ra[p]}
        groups = sorted(set(group[p] for p in diffs))
        def mac(sample):
            sv, mv = [], []
            for g in groups:
                ps = sample[g]; w = np.array([diffs[p][2] for p in ps], float)
                sv.append(np.average([diffs[p][0] for p in ps], weights=w)); mv.append(np.average([diffs[p][1] for p in ps], weights=w))
            return np.mean(sv), np.mean(mv)
        base = {g: [p for p in diffs if group[p] == g] for g in groups}
        point = mac(base)
        boots = [mac({g: list(rng.choice(base[g], size=len(base[g]), replace=True)) for g in groups}) for _ in range(2000)]
        bs = np.array(boots)
        res["R3"][str(a)] = {"saved_diff": point[0], "saved_ci": list(np.percentile(bs[:, 0], [2.5, 97.5])),
                             "miss_diff": point[1], "miss_ci": list(np.percentile(bs[:, 1], [2.5, 97.5]))}
        print("R3", a, {k: (np.round(v, 4).tolist() if isinstance(v, list) else round(float(v), 4)) for k, v in res["R3"][str(a)].items()}, flush=True)
    # R4
    res["R4"] = {}
    g0, f0 = M.GAMMA, A.CALIB_FRAC
    for gam, frac in [(x, 0.4) for x in (0.005, 0.01, 0.02, 0.05)] + [(0.02, 0.3), (0.02, 0.5)]:
        M.GAMMA, A.CALIB_FRAC = gam, frac
        rr = run_methods(data, group, models)
        out = {}
        for nm in ("aci", "anch"):
            per = by_group(data, group, rr, lambda rs, nm=nm: {"miss": float(np.mean([x[nm][0] for x in rs])),
                                                                "saved": float(np.mean([x[nm][1] for x in rs]))})
            out[nm] = macro(per) | {"over": sum(1 for v in per.values() if v["miss"] > 0.10 + 1e-9)}
        res["R4"][f"gamma={gam},frac={frac}"] = out
        print("R4", gam, frac, {k: {kk: round(vv, 4) for kk, vv in v.items()} for k, v in out.items()}, flush=True)
    M.GAMMA, A.CALIB_FRAC = g0, f0
    Path(OUT).write_text(json.dumps(res, indent=1, default=float))
    print("wrote", OUT)


if __name__ == "__main__":
    main()
