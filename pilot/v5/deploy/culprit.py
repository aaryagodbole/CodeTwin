"""Pre-registered analysis A6 (pilot/v5/PREREGISTRATION.md): conformal culprit set, as written there."""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import main_v5 as M  # noqa: E402

A = M.A
B, ALPHAS = 4, [0.05, 0.10, 0.20]


def first_detected(c):
    for m in c["mutants"]:
        k = sorted(m.get("killers") or [])
        if k:
            return k[0]
    return None


def main(datadir, out):
    data, group, _ = M.load_sources(None, datadir, None)
    gmodel = {}
    for g in sorted(set(group.values())):
        train_set = [c for q, qs in data.items() if group[q] != g for c in qs]
        gmodel[g] = A.train(train_set) if train_set else None
    per = {}
    for p, cs in data.items():
        m = gmodel[group[p]]
        k = len(A.split(cs)[0])                       # first k changes calibrate
        scores = [A.scores_of(m, c) for c in cs]
        calib, test = [], []
        for j in range(B - 1, len(cs)):
            f = first_detected(cs[j])
            if f is None:
                continue
            s = [float(scores[i].get(f, 0.0)) for i in range(j - B + 1, j + 1)]   # s_m = p_m(f); 0 if f unknown to m
            (calib if j < k else test).append(s)       # culprit is the last change of the batch
        per[p] = (calib, test)
    res = {}
    for a in ALPHAS:
        rows = {}
        for p, (calib, test) in per.items():
            if not test:
                continue
            cul = sorted(s[-1] for s in calib)
            r = math.floor(a * (len(cul) + 1))
            q = cul[r - 1] if r >= 1 else -math.inf   # r-th smallest culprit score
            for s in test:
                chosen = [x >= q for x in s]
                rows.setdefault(group[p], []).append((chosen[-1], sum(chosen)))
        g_out = {g: {"batches": len(v), "coverage": sum(c for c, _ in v) / len(v), "size": sum(z for _, z in v) / len(v)}
                 for g, v in rows.items()}
        macro = {k2: sum(x[k2] for x in g_out.values()) / len(g_out) for k2 in ("coverage", "size")}
        res[str(a)] = {"groups": g_out, "macro": macro, "trivial_size": B}
        print(a, {k2: round(v, 3) for k2, v in macro.items()},
              {g: (v["batches"], round(v["coverage"], 3), round(v["size"], 2)) for g, v in g_out.items()}, flush=True)
    Path(out).write_text(json.dumps(res, indent=1))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
