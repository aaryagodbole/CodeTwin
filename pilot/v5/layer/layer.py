"""Exploratory analysis of PROTOCOL.md: the calibration layer on several bases and scores."""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent)); sys.path.insert(0, str(HERE.parent.parent))
import main_v5 as M  # noqa: E402
A = M.A

ALPHAS = [0.05, 0.10, 0.20]
GAMMA = 0.02
MIN_N5 = 19


def bases(c):
    b = A.baseline_sets(c)
    return {"suite": set(c["universe"]), "file coverage": b["File coverage"], "line coverage": b["Line coverage"],
            "static import": b["Static import"]}


def sel(c, U, s, lam, absolute):
    F = A.forced(c)
    if lam < 0:
        return set(c["universe"]) if absolute else (F | U)
    return F | {t for t in U if s[t] >= lam}


def excess(c, U, S):
    F = A.forced(c)
    return 1.0 if (c["affected"] <= (F | U)) and not (c["affected"] <= S) else 0.0


def threshold(cal, base_of, score_of, alpha, absolute):
    n = len(cal)
    if n == 0:
        return -1.0
    mins = []
    for c in cal:
        U, s, F = base_of(c), score_of(c), A.forced(c)
        need = [t for t in c["affected"] if t not in F]
        if not absolute and any(t not in U for t in need):
            mins.append(-float("inf"))            # base misses: excess loss 0 at every threshold
            continue
        ps = [s[t] for t in need if t in s]
        mins.append(min(ps) if ps else float("inf"))
    cands = sorted({0.0, 1.0} | {m for m in mins if m not in (float("inf"), -float("inf"))})
    best = -1.0
    for lam in cands:
        risk = sum(1 for m in mins if m != -float("inf") and lam > m) / n
        if n / (n + 1) * risk + 1 / (n + 1) <= alpha:
            best = max(best, lam)
    return best


def main():
    pr = sys.argv[4] if len(sys.argv) > 4 else None
    alldata, allgroup, source = M.load_sources(sys.argv[1] if sys.argv[1] != "-" else None, sys.argv[2], pr)
    out_path = sys.argv[3]
    lang = lambda g: g.split(" ")[0]  # noqa: E731
    data = {p: cs for p, cs in alldata.items() if source[p] == "history"}
    group = {p: allgroup[p] for p in data}
    groups = sorted(set(group.values()))
    print({g: sum(1 for p in data if group[p] == g) for g in groups}, flush=True)
    models = {}
    for g in groups:   # as in the main study: trained on every other language, pull requests included
        tr = [c for q, qs in alldata.items() if lang(allgroup[q]) != lang(g) for c in qs]
        models[g] = A.train(tr) if tr else None
    rows = {}
    def add(key, p, rec):
        rows.setdefault(key, {}).setdefault(p, []).append(rec)
    nsize = {}
    for p, cs in data.items():
        m = models[group[p]]
        calib, test = A.split(cs)
        k = len(calib); nsize[p] = k
        scorers = {"model": lambda c, m=m: A.scores_of(m, c),
                   "cochange": lambda c: {t: float(c["rows"][t]["cochange"]) for t in c["universe"]}}
        for c in test:
            for bn, U in bases(c).items():
                F = A.forced(c)
                B = set(c["universe"]) if bn == "suite" else (F | U)
                add(("base", bn), p, (M.miss(c, B), A.evaluate_set(c, B)["time_red"]))
        for bn in ("suite", "file coverage", "line coverage", "static import"):
            absolute = bn == "suite"
            base_of = (lambda c, bn=bn: bases(c)[bn])
            for sn, score_of in scorers.items():
                for a in ALPHAS:
                    a_t = a
                    for j in range(k, len(cs)):
                        cal = cs[max(0, j - k): j]
                        lam = threshold(cal, base_of, score_of, min(a_t, 1.0), absolute) if a_t > 0 else -1.0
                        c = cs[j]; U = base_of(c)
                        S = sel(c, U, score_of(c), lam, absolute)
                        ex = M.miss(c, S) if absolute else excess(c, U, S)
                        add((bn, sn, a), p, (M.miss(c, S), A.evaluate_set(c, S)["time_red"], ex))
                        a_t += GAMMA * (a - ex)
    def agg(key, keep=lambda p: True):
        per = {}
        for g in groups:
            vals = [r for p, rs in rows[key].items() if group[p] == g and keep(p) for r in rs]
            if vals:
                per[g] = {"n": len(vals), "miss": sum(v[0] for v in vals) / len(vals),
                          "saved": sum(v[1] for v in vals) / len(vals)}
                if len(vals[0]) > 2:
                    per[g]["excess"] = sum(v[2] for v in vals) / len(vals)
        mac = {x: sum(v[x] for v in per.values()) / len(per) for x in per[next(iter(per))] if x != "n"} if per else {}
        return {"groups": per, "macro": mac}
    res = {"projects": len(data), "calib_sizes": nsize, "all": {}, "long_calib": {}}
    for key in rows:
        name = " | ".join(str(x) for x in key)
        res["all"][name] = agg(key)
        res["long_calib"][name] = agg(key, lambda p: nsize[p] >= MIN_N5)
    fc = res["all"]["base | file coverage"]["macro"]
    print("SANITY file coverage macro", {k: round(v * 100, 1) for k, v in fc.items()}, flush=True)
    Path(out_path).write_text(json.dumps(res, indent=1))
    print("wrote", out_path)


if __name__ == "__main__":
    main()
