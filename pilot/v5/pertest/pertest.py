"""Exploratory: per-test versus per-change static calibration (PROTOCOL.md)."""
import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent)); sys.path.insert(0, str(HERE.parent.parent))
import main_v5 as M  # noqa: E402
A = M.A
PY, V5, PR, OUT = sys.argv[1:5]
ALPHAS = [0.05, 0.10, 0.20]


def pertest_threshold(cal, m, alpha):
    scores = []
    for c in cal:
        s, F = A.scores_of(m, c), A.forced(c)
        scores += [s[t] for t in c["affected"] if t not in F and t in s]
    n = len(scores)
    if n == 0:
        return -1.0
    best = -1.0
    for lam in sorted({0.0, 1.0} | set(scores)):
        risk = sum(1 for x in scores if lam > x) / n
        if n / (n + 1) * risk + 1 / (n + 1) <= alpha:
            best = max(best, lam)
    return best


def main():
    alldata, allgroup, source = M.load_sources(PY, V5, PR)
    data = {p: cs for p, cs in alldata.items() if source[p] == "history"}
    group = {p: allgroup[p] for p in data}
    lang = lambda g: g.split(" ")[0]  # noqa: E731
    models = {g: A.train([c for q, qs in alldata.items() if lang(allgroup[q]) != lang(g) for c in qs]) for g in set(group.values())}
    rows = {}
    for p, cs in data.items():
        m = models[group[p]]; calib, test = A.split(cs)
        for a in ALPHAS:
            for kind, lam in (("per-test", pertest_threshold(calib, m, a)), ("per-change", A.crc_threshold(calib, m, a))):
                for c in test:
                    s, F = A.scores_of(m, c), A.forced(c)
                    sel = A.calibrated_set(c, s, lam)
                    need = [t for t in c["affected"] if t not in F]
                    tm = (sum(1 for t in need if t not in sel), len(need))
                    rows.setdefault((kind, a), {}).setdefault(p, []).append((M.miss(c, sel), A.evaluate_set(c, sel)["time_red"], tm))
    groups = sorted(set(group.values())); res = {}
    for (kind, a), per in rows.items():
        pg = {}
        for g in groups:
            v = [x for p, xs in per.items() if group[p] == g for x in xs]
            if v:
                miss_t = sum(x[2][0] for x in v); tot_t = sum(x[2][1] for x in v)
                pg[g] = {"n": len(v), "change_miss": float(np.mean([x[0] for x in v])), "saved": float(np.mean([x[1] for x in v])),
                         "test_miss": miss_t / tot_t if tot_t else 0.0}
        mac = {k: float(np.mean([x[k] for x in pg.values()])) for k in ("change_miss", "test_miss", "saved")}
        res[f"{kind} | {a}"] = {"groups": pg, "macro": mac, "over": [g for g, x in pg.items() if x["change_miss"] > a + 1e-9]}
        print(kind, a, {k: round(100 * v, 1) for k, v in mac.items()}, "over", len(res[f"{kind} | {a}"]["over"]), flush=True)
    Path(OUT).write_text(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
