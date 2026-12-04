"""Study v5, RQ3 (evidence quality), per language group: how strong are the tests that arrive with a change?

Reads the commit records of mixed_collect.py / scale_collect.py (DATA/<project>/commits/*.json), which hold two
language-neutral checks run through the language adapters:
  fail_on_base  each added or changed test file, run on the parent version: True = fails there (it shows the change
                was needed), False = passes there too ("self-confirming"), None = no result
  mutants       extreme mutants of changed functions (body replaced by an early default return), with the test
                files that kill them
Reported per group and macro-averaged over groups:
  changes with co-changed tests, share of those whose co-changed tests ALL pass on the parent (self-confirming),
  share of co-changed test files that pass on the parent, extreme mutants killed / tried, and how many killed
  mutants a co-changed test kills when the change's co-changed tests fail on the parent vs. when they all pass.

Usage: python evidence_v5.py --data DIR --groups groups.json --out results_evidence.json
"""
from __future__ import annotations

import argparse
import glob
import json
import os
from collections import defaultdict


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--groups", required=True)
    ap.add_argument("--out", default="results_evidence.json")
    a = ap.parse_args()
    group_of = json.load(open(a.groups))
    g = defaultdict(lambda: defaultdict(float))
    for proj, grp in group_of.items():
        for f in sorted(glob.glob(os.path.join(a.data, proj, "commits", "*.json"))):
            r = json.load(open(f))
            if r.get("evidence_check_error"):
                continue
            s = g[grp]
            s["changes"] += 1
            fob = {t: v for t, v in (r.get("fail_on_base") or {}).items() if v is not None}
            if fob:
                s["with_tests"] += 1
                s["test_files"] += len(fob)
                s["test_files_pass_on_base"] += sum(1 for v in fob.values() if v is False)
                all_pass = all(v is False for v in fob.values())
                s["self_confirming"] += all_pass
            muts = r.get("mutants") or []
            tried = [m for m in muts if m.get("status") in ("killed", "survived")]
            s["mut_tried"] += len(tried)
            killed = [m for m in tried if m.get("status") == "killed"]
            s["mut_killed"] += len(killed)
            if fob and killed:
                co = set(fob)
                by_co = sum(1 for m in killed if co & set(m.get("killers", [])))
                key = "selfconf" if all(v is False for v in fob.values()) else "failbase"
                s[f"killed_{key}"] += len(killed)
                s[f"killed_by_co_{key}"] += by_co
    out = {}
    for grp, s in sorted(g.items()):
        def ratio(x, y):
            return s[x] / s[y] if s[y] else None
        out[grp] = {"changes": int(s["changes"]), "changes_with_tests": int(s["with_tests"]),
                    "self_confirming_changes": int(s["self_confirming"]),
                    "self_confirming_rate": ratio("self_confirming", "with_tests"),
                    "test_files": int(s["test_files"]), "test_file_pass_on_base_rate": ratio("test_files_pass_on_base", "test_files"),
                    "mutants_tried": int(s["mut_tried"]), "mutants_killed": int(s["mut_killed"]),
                    "mutant_kill_rate": ratio("mut_killed", "mut_tried"),
                    "co_kill_rate_failbase": ratio("killed_by_co_failbase", "killed_failbase"),
                    "co_kill_rate_selfconf": ratio("killed_by_co_selfconf", "killed_selfconf"),
                    "killed_failbase": int(s["killed_failbase"]), "killed_selfconf": int(s["killed_selfconf"])}

    def macro(k):
        v = [x[k] for x in out.values() if x[k] is not None]
        return sum(v) / len(v) if v else None
    out["_macro"] = {k: macro(k) for k in ("self_confirming_rate", "test_file_pass_on_base_rate", "mutant_kill_rate",
                                           "co_kill_rate_failbase", "co_kill_rate_selfconf")}
    json.dump(out, open(a.out, "w"), indent=1)
    print(f"{'group':11} {'chg':>5} {'w/tests':>7} {'selfconf':>9} {'filePass':>8} {'mutK/T':>10} {'coKill fb':>9} {'coKill sc':>9}")
    for grp, x in out.items():
        f = lambda v: "   -  " if v is None else f"{100 * v:5.1f}%"  # noqa: E731
        if grp == "_macro":
            print(f"{'MACRO':11} {'':>5} {'':>7} {f(x['self_confirming_rate']):>9} {f(x['test_file_pass_on_base_rate']):>8} "
                  f"{f(x['mutant_kill_rate']):>10} {f(x['co_kill_rate_failbase']):>9} {f(x['co_kill_rate_selfconf']):>9}")
            continue
        print(f"{grp:11} {x['changes']:>5} {x['changes_with_tests']:>7} {f(x['self_confirming_rate']):>9} "
              f"{f(x['test_file_pass_on_base_rate']):>8} {x['mutants_killed']:>4}/{x['mutants_tried']:<5} "
              f"{f(x['co_kill_rate_failbase']):>9} {f(x['co_kill_rate_selfconf']):>9}")


if __name__ == "__main__":
    main()
