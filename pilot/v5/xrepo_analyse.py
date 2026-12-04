"""Study v5, RQ4 (repository boundaries): what each way of testing a library change catches in a client repository.

Input: the xrepo_<pair> folders written by crossrepo_collect.py / crossrepo_more.py.
Unit of analysis: a library mutant (an extreme mutant of a changed library function) that at least one client test
kills ("client-visible fault"). Strategies, for each library change:
  library-only CI   runs the library's own tests; sees no client test, so catches no client-visible fault
  all client tests  runs the client's whole test universe (catches every one, by construction; the cost reference)
  codetwin          the client tests CodeTwin's cross-repository analysis selects
  random (same n)   a random selection of the same size (expected catch probability, exact hypergeometric)
  codetwin+abstain  codetwin, but the whole universe when the analysis reports a blind spot for this change
A miss is "flagged" when the analysis reported a blind spot for that change, "silent" otherwise.

Usage: python xrepo_analyse.py DATA_DIR [DATA_DIR ...] --out results_xrepo.json
"""
from __future__ import annotations

import argparse
import glob
import json
import os
from math import comb

# the only unknown that every client has before `codetwin record` is run there; it says nothing about this change
GENERIC_UNKNOWN = "no recorded run in client"


def blind_spot(cr: dict) -> bool:
    return any(GENERIC_UNKNOWN not in (u if isinstance(u, str) else json.dumps(u)) for u in cr.get("unknowns", []))


def p_random(n: int, s: int, k: int) -> float:
    """Probability that s tests drawn from n include at least one of k killers."""
    if k == 0 or s == 0:
        return 0.0
    return 1.0 - comb(n - k, s) / comb(n, s) if s <= n - k else 1.0


def analyse_pair(folder: str) -> dict:
    meta = json.load(open(os.path.join(folder, "meta.json")))
    universe = set(meta["universe"])
    n_changes = usable = visible_changes = behaviour_changes = abstained = 0
    muts = caught_ct = caught_ab = silent = flagged = 0
    exp_random = 0.0
    cost_ct = cost_ab = 0.0
    misses = []
    gt_tests = gt_hit = gt_silent = 0
    beh_tests = beh_hit = 0
    for f in sorted(glob.glob(os.path.join(folder, "changes", "*.json"))):
        r = json.load(open(f))
        n_changes += 1
        passing = {t for t, ok in r.get("outcomes_parent", {}).items() if ok}
        if not passing:
            continue
        usable += 1
        cr = (r.get("crossrepo") or [{}])[0]
        sel = set(cr.get("tests", {})) & universe
        spot = blind_spot(cr)
        abstained += spot
        sel_ab = universe if spot else sel
        cost_ct += len(sel) / len(universe)
        cost_ab += len(sel_ab) / len(universe)
        behaviour_changes += bool(r.get("behaviour_gt"))
        gt = (set(r.get("behaviour_gt", [])) | set(r.get("fault_gt", []))) & universe
        beh = set(r.get("behaviour_gt", [])) & universe
        beh_tests += len(beh)
        beh_hit += len(beh & sel)
        gt_tests += len(gt)
        gt_hit += len(gt & sel)
        gt_silent += 0 if spot else len(gt - sel)
        killed = [m for m in r.get("mutants", []) if m.get("killers")]
        visible_changes += bool(killed) or bool(r.get("behaviour_gt"))
        for m in killed:
            k = set(m["killers"]) & universe
            muts += 1
            hit = bool(k & sel)
            caught_ct += hit
            caught_ab += bool(k & sel_ab)
            exp_random += p_random(len(universe), len(sel), len(k))
            if not hit:
                if spot:
                    flagged += 1
                else:
                    silent += 1
                misses.append({"change": os.path.basename(f), "file": m.get("file"), "killers": sorted(k),
                               "flagged": spot})
    d = max(usable, 1)
    m = max(muts, 1)
    return {
        "pair": meta["pair"], "lib_lang": meta["lib_lang"], "client_lang": meta["client_lang"],
        "changes": n_changes, "usable_changes": usable, "universe": len(universe),
        "changes_with_client_visible_effect": visible_changes, "changes_with_behaviour_change": behaviour_changes,
        "client_visible_mutants": muts,
        "catch": {"library_only_ci": 0.0, "all_client_tests": 1.0 if muts else None,
                  "codetwin": caught_ct / m if muts else None, "random_same_size": exp_random / m if muts else None,
                  "codetwin_abstain": caught_ab / m if muts else None},
        "cost": {"all_client_tests": 1.0, "codetwin": cost_ct / d, "codetwin_abstain": cost_ab / d},
        "test_recall": gt_hit / gt_tests if gt_tests else None, "gt_tests": gt_tests,
        "silent_test_misses": gt_silent, "behaviour_tests": beh_tests, "behaviour_tests_selected": beh_hit,
        "abstention_rate": abstained / d, "misses_flagged": flagged, "misses_silent": silent, "misses": misses,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("data", nargs="+")
    ap.add_argument("--out", default="results_xrepo.json")
    a = ap.parse_args()
    pairs = []
    for d in a.data:
        for folder in sorted(glob.glob(os.path.join(d, "xrepo_*"))):
            if os.path.exists(os.path.join(folder, "meta.json")):
                pairs.append(analyse_pair(folder))
    ok = [p for p in pairs if p["usable_changes"] and p["client_visible_mutants"]]

    def macro(key, sub):
        vals = [p[key][sub] for p in ok if p[key][sub] is not None]
        return sum(vals) / len(vals) if vals else None

    summary = {
        "pairs": len(pairs), "pairs_with_client_visible_faults": len(ok),
        "macro_catch": {s: macro("catch", s) for s in ("library_only_ci", "all_client_tests", "codetwin",
                                                       "random_same_size", "codetwin_abstain")},
        "macro_cost": {s: macro("cost", s) for s in ("all_client_tests", "codetwin", "codetwin_abstain")},
        "changes_with_client_visible_effect": sum(p["changes_with_client_visible_effect"] for p in pairs),
        "usable_changes": sum(p["usable_changes"] for p in pairs),
        "misses_flagged": sum(p["misses_flagged"] for p in pairs),
        "misses_silent": sum(p["misses_silent"] for p in pairs),
        "macro_test_recall": (lambda v: sum(v) / len(v) if v else None)([p["test_recall"] for p in ok if p["test_recall"] is not None]),
        "silent_test_misses": sum(p["silent_test_misses"] for p in pairs),
    }
    json.dump({"summary": summary, "pairs": pairs}, open(a.out, "w"), indent=1)
    hdr = f"{'pair':18} {'langs':16} {'chg':>4} {'vis':>4} {'muts':>5} {'CT':>5} {'rand':>5} {'CT+ab':>6} " \
          f"{'costCT':>6} {'costAb':>6} {'abst':>5} {'flag':>4} {'silent':>6} {'tRec':>5} {'tSil':>4}"
    print(hdr)
    for p in pairs:
        c, k = p["catch"], p["cost"]
        f = lambda v: "  -  " if v is None else f"{v:5.2f}"  # noqa: E731
        print(f"{p['pair']:18} {p['lib_lang'] + '->' + p['client_lang']:16} {p['usable_changes']:>4} "
              f"{p['changes_with_client_visible_effect']:>4} {p['client_visible_mutants']:>5} {f(c['codetwin'])} "
              f"{f(c['random_same_size'])} {f(c['codetwin_abstain']):>6} {k['codetwin']:6.2f} {k['codetwin_abstain']:6.2f} "
              f"{p['abstention_rate']:5.2f} {p['misses_flagged']:>4} {p['misses_silent']:>6} {f(p['test_recall'])} {p['silent_test_misses']:>4}")
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
