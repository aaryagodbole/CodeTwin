"""Descriptive: time saved per project for ACI and anchored ACI at each target (for a distribution figure)."""
import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent)); sys.path.insert(0, str(HERE.parent.parent))
import main_v5 as M  # noqa: E402
A = M.A
PY, V5, PR, OUT = sys.argv[1:5]
alldata, allgroup, source = M.load_sources(PY, V5, PR)
data = {p: cs for p, cs in alldata.items() if source[p] == "history"}
group = {p: allgroup[p] for p in data}
lang = lambda g: g.split(" ")[0]  # noqa: E731
models = {g: A.train([c for q, qs in alldata.items() if lang(allgroup[q]) != lang(g) for c in qs]) for g in set(group.values())}
res = {}
for a in (0.05, 0.10, 0.20):
    for anch in (False, True):
        key = f"{'anchored' if anch else 'aci'} {a}"; res[key] = {}
        for p, cs in data.items():
            calib, test = A.split(cs); k = len(calib)
            sv = [A.evaluate_set(c, sel)["time_red"] for c, (sel, _) in zip(test, M.online(cs, k, models[group[p]], a, anch, "aci"))]
            res[key][p] = float(np.mean(sv)) if sv else 0.0
        print(key, "median", round(float(np.median(list(res[key].values()))), 3), flush=True)
fc = {}
for p, cs in data.items():
    _, test = A.split(cs)
    fc[p] = float(np.mean([A.evaluate_set(c, A.baseline_sets(c)["File coverage"])["time_red"] for c in test]))
res["file coverage"] = fc
Path(OUT).write_text(json.dumps(res, indent=1))
