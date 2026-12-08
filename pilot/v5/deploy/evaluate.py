"""RQ6: stale evidence and the promise monitor, on the main study's collected changes (PREREGISTRATION.md)."""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))                 # pilot/v5 (main_v5)
import main_v5 as M  # noqa: E402

A = M.A
KS = [0, 1, 2, 5, 10, 20]
ALPHAS = [0.05, 0.10, 0.20]
WINDOW, MIN_SEEN = 50, 20


def wilson_low(k: int, n: int, z: float = 1.96) -> float:
    if n == 0:
        return 0.0
    p = k / n
    den = 1 + z * z / n
    mid = (p + z * z / (2 * n)) / den
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return mid - half


def stale(data, group):
    V = sys.modules["analyze_v4"].an
    out = {}
    for key, cs in data.items():
        name = key.split(":", 1)[1]
        _, recs = V.load_project(name)
        parent = {r["sha"]: r["parent"] for r in recs}
        snaps = V.Snaps(name, keep=len(KS) + 4)
        _, test = A.split(cs)
        first = len(cs) - len(test)
        for j in range(max(first, 20), len(cs)):
            c = cs[j]
            U, Aff, F = set(c["universe"]), c["affected"], A.forced(c)
            changed = set(c["changed_src"])
            res = {}
            for k in KS:
                snap = snaps.get(parent.get(cs[j - k]["sha"], ""))
                if not snap or not snap["run"]["covered"]:
                    res = None
                    break
                cov = snap["run"]["covered"]
                sel = F | {t for t in U if t not in cov} | {t for t in U if t in cov and changed & set(cov[t])}
                res[k] = (not Aff <= sel, len(sel & U) / max(1, len(U)))
            if res:
                out.setdefault(group[key], []).append(res)
    return out


def promise(data, group):
    models = {}
    for p, cs in data.items():
        train_set = [c for q, qs in data.items() if group[q] != group[p] for c in qs]
        models[p] = A.train(train_set) if train_set else None
    cases = []
    for p, cs in data.items():
        calib, test = A.split(cs)
        m = models[p]
        for a in ALPHAS:
            lam = A.crc_threshold(calib, m, a)
            misses = [M.miss(c, A.calibrated_set(c, A.scores_of(m, c), lam)) for c in test]
            if len(misses) < MIN_SEEN:
                continue
            alert = None
            for i in range(MIN_SEEN, len(misses) + 1):
                w = misses[max(0, i - WINDOW):i]
                if wilson_low(sum(w), len(w)) > a:
                    alert = i; break
            broken = sum(misses) / len(misses) > a
            onset = None
            if broken:                       # first change after which the running rate stays above alpha
                run = [sum(misses[:i]) / i for i in range(1, len(misses) + 1)]
                for i in range(len(run)):
                    if all(r > a for r in run[i:]):
                        onset = i + 1; break
            cases.append({"project": p, "group": group[p], "alpha": a, "n": len(misses),
                          "rate": sum(misses) / len(misses), "broken": broken, "alert": alert, "onset": onset})
    return cases


if __name__ == "__main__":
    data, group, _ = M.load_sources(None, sys.argv[1], None)
    print({g: sum(1 for p in data if group[p] == g) for g in sorted(set(group.values()))}, flush=True)
    st = stale(data, group)
    st_sum = {g: {k: {"miss": sum(r[k][0] for r in rs) / len(rs), "selected": sum(r[k][1] for r in rs) / len(rs),
                      "n": len(rs)} for k in KS} for g, rs in st.items()}
    st_macro = {k: {m: sum(v[k][m] for v in st_sum.values()) / len(st_sum) for m in ("miss", "selected")} for k in KS}
    print("stale macro", {k: {m: round(x, 4) for m, x in v.items()} for k, v in st_macro.items()}, flush=True)
    pm = promise(data, group)
    br = [c for c in pm if c["broken"]]; ok = [c for c in pm if not c["broken"]]
    det = [c for c in br if c["alert"]]
    delays = sorted(c["alert"] - c["onset"] for c in det if c["onset"])
    pm_sum = {"cases": len(pm), "broken": len(br), "detected": len(det), "detection": len(det) / len(br) if br else None,
              "false_alarm": sum(1 for c in ok if c["alert"]) / len(ok) if ok else None, "not_broken": len(ok),
              "median_delay": delays[len(delays) // 2] if delays else None}
    print("promise", pm_sum, flush=True)
    Path(sys.argv[2]).write_text(json.dumps({"stale_groups": st_sum, "stale_macro": st_macro,
                                             "promise": pm_sum, "promise_cases": pm}, indent=1))
