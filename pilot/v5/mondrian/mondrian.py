"""Exploratory: Mondrian (class-conditional) ACI versus marginal ACI, per blind-spot class."""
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


def cls(c):
    t = c.get("trig_line") or {}
    return "blind" if any(bool(v) for v in t.values()) else "clear"


def main():
    alldata, allgroup, source = M.load_sources(PY, V5, PR)
    data = {p: cs for p, cs in alldata.items() if source[p] == "history"}
    group = {p: allgroup[p] for p in data}
    lang = lambda g: g.split(" ")[0]  # noqa: E731
    models = {g: A.train([c for q, qs in alldata.items() if lang(allgroup[q]) != lang(g) for c in qs])
              for g in set(group.values())}
    rows = {}
    for p, cs in data.items():
        m = models[group[p]]
        calib, test = A.split(cs); k = len(calib)
        for a in ALPHAS:
            for c, (sel, _) in zip(test, M.online(cs, k, m, a, False, "aci")):
                rows.setdefault(("marginal", a, cls(c)), {}).setdefault(p, []).append(
                    (M.miss(c, sel), A.evaluate_set(c, sel)["time_red"]))
            for g in ("blind", "clear"):
                idx = [i for i, c in enumerate(cs) if cls(c) == g]
                kg = sum(1 for i in idx if i < k)
                a_t = a
                for i in idx:
                    if i < k:
                        continue
                    cal = [cs[j] for j in idx if j < i][-kg:] if kg else []
                    lam = A.crc_threshold(cal, m, min(a_t, 1.0)) if (a_t > 0 and cal) else -1.0
                    c = cs[i]
                    sel = A.calibrated_set(c, A.scores_of(m, c), lam)
                    e = M.miss(c, sel)
                    rows.setdefault(("mondrian", a, g), {}).setdefault(p, []).append((e, A.evaluate_set(c, sel)["time_red"]))
                    a_t += M.GAMMA * (a - e)
    groups = sorted(set(group.values()))
    res = {}
    for key, per in rows.items():
        pg = {}
        for gg in groups:
            v = [x for p, xs in per.items() if group[p] == gg for x in xs]
            if v:
                pg[gg] = {"n": len(v), "miss": float(np.mean([x[0] for x in v])), "saved": float(np.mean([x[1] for x in v]))}
        a = key[1]
        res[" | ".join(map(str, key))] = {"groups": pg, "macro": {k2: float(np.mean([x[k2] for x in pg.values()])) for k2 in ("miss", "saved")},
                                         "over": [gg for gg, x in pg.items() if x["miss"] > a + 1e-9], "n": sum(x["n"] for x in pg.values())}
    for k2 in sorted(res):
        r = res[k2]; print(k2, "n", r["n"], {x: round(100 * y, 1) for x, y in r["macro"].items()}, "over", r["over"], flush=True)
    Path(OUT).write_text(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
