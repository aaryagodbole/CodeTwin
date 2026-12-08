"""Descriptive additions (not new hypotheses): per-group Wilson intervals of the main ACI results, the distribution
of calibration-set sizes, and the share of projects whose selection saves time at each target."""
import json
import sys
from math import sqrt
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent)); sys.path.insert(0, str(HERE.parent.parent))
import main_v5 as M  # noqa: E402
A = M.A
PY, V5, PR, MAIN, OUT = sys.argv[1:6]


def wilson(k, n, z=1.96):
    if n == 0:
        return (0.0, 0.0)
    p = k / n; d = 1 + z * z / n; c = (p + z * z / (2 * n)) / d; h = z * sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, c - h), min(1.0, c + h))


def main():
    res = {"wilson": {}}
    mr = json.load(open(MAIN))["methods"]
    for meth in ("aci 0.05", "aci 0.1", "aci 0.2", "aci anchored 0.05", "aci anchored 0.1", "aci anchored 0.2"):
        nn = {g: v["n"] for g, v in mr["file coverage"].items() if isinstance(v, dict) and "n" in v}
        res["wilson"][meth] = {g: {"n": nn[g], "miss": v["miss"], "ci": wilson(round(v["miss"] * nn[g]), nn[g])}
                               for g, v in mr[meth].items() if "(PR)" not in g and g in nn}
    alldata, allgroup, source = M.load_sources(PY, V5, PR)
    data = {p: cs for p, cs in alldata.items() if source[p] == "history"}
    group = {p: allgroup[p] for p in data}
    lang = lambda g: g.split(" ")[0]  # noqa: E731
    models = {g: A.train([c for q, qs in alldata.items() if lang(allgroup[q]) != lang(g) for c in qs]) for g in set(group.values())}
    sizes = {p: len(A.split(cs)[0]) for p, cs in data.items()}
    res["calib_sizes"] = {"min": min(sizes.values()), "median": float(np.median(list(sizes.values()))), "max": max(sizes.values()),
                          "le12": sum(1 for v in sizes.values() if v <= 12), "ge19": sum(1 for v in sizes.values() if v >= 19), "n": len(sizes)}
    res["useful"] = {}
    for a in (0.05, 0.10, 0.20):
        for anch in (False, True):
            per = []
            for p, cs in data.items():
                calib, test = A.split(cs); k = len(calib)
                sv = [A.evaluate_set(c, sel)["time_red"] for c, (sel, _) in zip(test, M.online(cs, k, models[group[p]], a, anch, "aci"))]
                per.append(float(np.mean(sv)) if sv else 0.0)
            key = f"{'anchored' if anch else 'aci'} {a}"
            res["useful"][key] = {"projects": len(per), "save_gt_10": sum(1 for x in per if x > 0.10),
                                  "save_le_1": sum(1 for x in per if x <= 0.01)}
            print(key, res["useful"][key], flush=True)
    print(res["calib_sizes"], flush=True)
    Path(OUT).write_text(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
