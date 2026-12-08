"""Writes the numbers and tables of the Results section from the archived result files of study v5.

Every number of Sections 6 and 7 that comes from data is a macro defined here (results_v5.tex) or a cell of a
generated table (tab_*.tex), so the text can be regenerated when data is added.

Usage: python gen_results.py --main results_main_v5.json --a345 results_a345.json --evidence results_evidence.json
                             --xrepo results_xrepo_all.json --groups groups_v5.json
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
HIST = ["python", "go", "java", "javascript", "rust", "php", "ruby", "csharp", "kotlin", "mixed"]
PR = ["go (PR)", "java (PR)", "javascript (PR)", "rust (PR)"]
NAME = {"python": "Python", "go": "Go", "java": "Java", "javascript": "JS/TS", "rust": "Rust", "php": "PHP",
        "ruby": "Ruby", "csharp": "C\\#", "mixed": "Mixed", "go (PR)": "Go", "java (PR)": "Java",
        "javascript (PR)": "JS/TS", "rust (PR)": "Rust", "kotlin": "Kotlin"}
LANGWORD = {"python": "Python", "go": "Go", "java": "Java", "javascript": "JavaScript/TypeScript", "rust": "Rust",
            "php": "PHP", "ruby": "Ruby", "csharp": "C\\#", "mixed": "the mixed-language repositories",
            "kotlin": "Kotlin"}
CAMEL = {"python": "Py", "go": "Go", "java": "Java", "javascript": "JS", "rust": "Rust", "php": "Php", "ruby": "Ruby",
         "csharp": "Cs", "mixed": "Mixed", "kotlin": "Kt"}

macros: dict[str, str] = {}


def pct(x, d=1):
    return "--" if x is None else f"{100 * x:.{d}f}"


def m(name, value):
    assert name.isalpha(), name
    macros[name] = str(value)


def cell(r, g):
    if g not in r or r[g].get("miss") is None:
        return "--"
    return f"{pct(r[g]['miss'])}/{pct(r[g]['saved'], 0)}"


def main():
    ap = argparse.ArgumentParser()
    for k in ("main", "a345", "evidence", "xrepo", "groups"):
        ap.add_argument(f"--{k}", required=True)
    ap.add_argument("--xdecl", help="cross-repository results with the library's package names declared")
    ap.add_argument("--v5data", help="commit records, for the counts of the mixed-language repositories")
    a = ap.parse_args()
    if a.v5data:
        import glob
        recs = [json.load(open(f)) for f in glob.glob(f"{a.v5data}/mixed_*/commits/*.json")]
        cross = sum(1 for r in recs if len(set(r.get("source_languages_changed") or [])) >= 2)
        m("vMixedChanges", len(recs))
        m("vMixedCross", cross)
        m("vMixedCrossPct", pct(cross / len(recs)) if recs else "--")
    R = json.load(open(a.main))
    M, G = R["methods"], R["groups"]
    A = json.load(open(a.a345))
    E = json.load(open(a.evidence))
    X = json.load(open(a.xrepo))
    hist = [g for g in HIST if g in G and G[g]]
    pr = [g for g in PR if g in G and G[g]]

    # ---------------------------------------------------------------- subjects
    n_hist_proj = sum(len(G[g]) for g in hist)
    n_hist_changes = sum(M["line coverage"][g]["n"] for g in hist)
    n_pr_proj = sum(len(G[g]) for g in pr)
    n_pr_changes = sum(M["line coverage"][g]["n"] for g in pr)
    m("vHistGroups", len(hist))
    m("vHistLangs", len([g for g in hist if g != "mixed"]))
    m("vHistProjects", n_hist_proj)
    m("vHistTestChanges", n_hist_changes)
    m("vMixedProjects", len(G.get("mixed", [])))
    m("vPrProjects", n_pr_proj)
    m("vPrTestChanges", n_pr_changes)
    m("vPrGroups", len(pr))
    m("vAllProjects", n_hist_proj + n_pr_proj)
    m("vAllTestChanges", n_hist_changes + n_pr_changes)

    # ---------------------------------------------------------------- RQ1 / RQ2 macros (macro-average)
    def mac(method, key="miss"):
        return M[method]["_macro_history"][key]

    for method, tag in [("line coverage", "Line"), ("file coverage", "File"), ("static 0.05", "StaticFive"),
                        ("static 0.1", "StaticTen"), ("static 0.2", "StaticTwenty"), ("aci 0.05", "AciFive"),
                        ("aci 0.1", "AciTen"), ("aci 0.2", "AciTwenty"), ("aci anchored 0.05", "AncFive"),
                        ("aci anchored 0.1", "AncTen"), ("aci anchored 0.2", "AncTwenty"),
                        ("aci+abstain 0.05", "AbFive"), ("aci+abstain 0.1", "AbTen"), ("aci+abstain 0.2", "AbTwenty"),
                        ("dtaci 0.1", "DtTen"), ("dtaci anchored 0.1", "DtAncTen")]:
        m(f"v{tag}Miss", pct(mac(method)))
        m(f"v{tag}Saved", pct(mac(method, "saved")))
    for g in hist:
        c = CAMEL[g]
        m(f"vLineMiss{c}", pct(M["line coverage"][g]["miss"]))
        m(f"vStaticFiveMiss{c}", pct(M["static 0.05"][g]["miss"]))
        m(f"vAciTenMiss{c}", pct(M["aci 0.1"][g]["miss"]))
        m(f"vN{c}", M["line coverage"][g]["n"])
        m(f"vProj{c}", len(G[g]))
    # where the uncalibrated threshold and ACI are worst
    worst_static = max(hist, key=lambda g: M["static 0.05"][g]["miss"])
    m("vStaticWorstLang", LANGWORD[worst_static])
    m("vStaticWorstMiss", pct(M["static 0.05"][worst_static]["miss"]))
    over = [g for g in hist if M["static 0.05"][g]["miss"] > 0.05]
    m("vStaticOverFive", len(over))
    m("vStaticOverFiveList", " and ".join(LANGWORD[g] for g in over) if over else "no group")
    over10 = [g for g in hist if M["static 0.1"][g]["miss"] > 0.1 + 1e-9]
    m("vStaticOverTen", len(over10))
    m("vStaticOverTenList", ", ".join(LANGWORD[g] for g in over10[:-1]) + (" and " if len(over10) > 1 else "")
      + (LANGWORD[over10[-1]] if over10 else "no group"))
    m("vStaticWorstTenMiss", pct(max(M["static 0.1"][g]["miss"] for g in hist)))
    m("vLineSecondLang", LANGWORD[sorted(hist, key=lambda g: -M["line coverage"][g]["miss"])[1]])
    m("vLineSecondMiss", pct(sorted((M["line coverage"][g]["miss"] for g in hist), reverse=True)[1]))
    worst_line = max(hist, key=lambda g: M["line coverage"][g]["miss"])
    m("vLineWorstLang", LANGWORD[worst_line])
    m("vLineWorstMiss", pct(M["line coverage"][worst_line]["miss"]))
    m("vLineUnsafeGroups", len([g for g in hist if M["line coverage"][g]["miss"] > 0]))
    for alpha, tag in ((0.05, "Five"), (0.1, "Ten"), (0.2, "Twenty")):
        key = f"aci {alpha if alpha != 0.1 else 0.1}"
        key = {0.05: "aci 0.05", 0.1: "aci 0.1", 0.2: "aci 0.2"}[alpha]
        worst = max(hist, key=lambda g: M[key][g]["miss"])
        m(f"vAci{tag}WorstLang", LANGWORD[worst])
        m(f"vAci{tag}WorstMiss", pct(M[key][worst]["miss"]))
        m(f"vAci{tag}OverGroups", len([g for g in hist if M[key][g]["miss"] > alpha + 1e-9]))
    # anchored: groups where anchoring saved more time at the same target
    gain = {g: M["aci anchored 0.1"][g]["saved"] - M["aci 0.1"][g]["saved"] for g in hist}
    best = max(gain, key=gain.get)
    m("vAncGainLang", LANGWORD[best])
    m("vAncGainFrom", pct(M["aci 0.1"][best]["saved"], 0))
    m("vAncGainTo", pct(M["aci anchored 0.1"][best]["saved"], 0))
    # anchored and DtACI: (group, target) cases above the target, and by how much at most (percentage points)
    for meth, tag in (("aci anchored", "Anc"), ("dtaci", "Dt")):
        over = [(g, al) for al in (0.05, 0.1, 0.2) for g in hist if M[f"{meth} {al}"][g]["miss"] > al + 1e-9]
        m(f"v{tag}OverCases", len(over))
        m(f"v{tag}OverMax", pct(max((M[f"{meth} {al}"][g]["miss"] - al for g, al in over), default=0.0)))
        names = sorted({LANGWORD[g] for g, _ in over})
        m(f"v{tag}OverGroups", " and ".join(names) if names else "no group")
    # exploratory (not pre-registered): abstention rate, and the misses of ACI alone that r(c) flagged
    if "aci abstain rate 0.1" in M:
        for alpha, tag in ((0.05, "Five"), (0.1, "Ten"), (0.2, "Twenty")):
            m(f"vAbRate{tag}", pct(mac(f"aci abstain rate {alpha}")))
            fl, si = mac(f"aci flagged miss {alpha}"), mac(f"aci silent miss {alpha}")
            m(f"vAciFlagged{tag}", pct(fl / (fl + si), 0) if fl + si > 0 else "--")
        worst = max(hist, key=lambda g: M["aci abstain rate 0.1"][g]["miss"])
        m("vAbRateTenWorstLang", LANGWORD[worst])
        m("vAbRateTenWorst", pct(M["aci abstain rate 0.1"][worst]["miss"], 0))
    # pull requests
    for g in pr:
        c = CAMEL[g.split(" ")[0]]
        m(f"vPrAciTenMiss{c}", pct(M["aci 0.1"][g]["miss"]))
    prmac = lambda meth, key="miss": sum(M[meth][g][key] for g in pr) / len(pr)  # noqa: E731
    m("vPrAciTenMiss", pct(prmac("aci 0.1")))
    m("vPrAciTenSaved", pct(prmac("aci 0.1", "saved")))
    m("vPrLineMiss", pct(prmac("line coverage")))
    m("vPrAbTenMiss", pct(prmac("aci+abstain 0.1")))
    m("vPrAbTenSaved", pct(prmac("aci+abstain 0.1", "saved")))

    # ---------------------------------------------------------------- table: languages (history)
    rows = [("Line coverage", "line coverage"), ("File coverage", "file coverage"),
            ("Static threshold, $\\alpha$=0.05", "static 0.05"), ("Static threshold, $\\alpha$=0.10", "static 0.1"),
            ("ACI, $\\alpha$=0.05", "aci 0.05"), ("ACI, $\\alpha$=0.10", "aci 0.1"), ("ACI, $\\alpha$=0.20", "aci 0.2"),
            ("DtACI, $\\alpha$=0.10", "dtaci 0.1"),
            ("ACI anchored, $\\alpha$=0.05", "aci anchored 0.05"),
            ("ACI anchored, $\\alpha$=0.10", "aci anchored 0.1"),
            ("ACI anchored, $\\alpha$=0.20", "aci anchored 0.2"),
            ("ACI + abstention, $\\alpha$=0.05", "aci+abstain 0.05"),
            ("ACI + abstention, $\\alpha$=0.10", "aci+abstain 0.1")]
    cols = hist
    out = ["\\begin{tabular}{@{}l" + "r" * (len(cols) + 1) + "@{}}", "\\toprule",
           "\\textbf{Technique} & " + " & ".join(f"\\textbf{{{NAME[g]}}}" for g in cols) + " & \\textbf{Macro} \\\\",
           "\\midrule",
           "Projects & " + " & ".join(str(len(G[g])) for g in cols) + f" & {n_hist_proj} \\\\",
           "Test changes & " + " & ".join(str(M["line coverage"][g]["n"]) for g in cols) + f" & {n_hist_changes} \\\\",
           "\\midrule"]
    for label, key in rows:
        mm = M[key]["_macro_history"]
        out.append(f"{label} & " + " & ".join(cell(M[key], g) for g in cols)
                   + f" & {pct(mm['miss'])}/{pct(mm['saved'], 0)} \\\\")
        if key in ("file coverage", "static 0.1", "dtaci 0.1"):
            out.append("\\midrule")
    out += ["\\bottomrule", "\\end{tabular}"]
    (HERE / "tab_lang.tex").write_text("\n".join(out) + "\n")

    # ---------------------------------------------------------------- table: pull requests
    rows_pr = [("Line coverage", "line coverage"), ("Static threshold, $\\alpha$=0.10", "static 0.1"),
               ("ACI, $\\alpha$=0.10", "aci 0.1"), ("ACI anchored, $\\alpha$=0.10", "aci anchored 0.1"),
               ("ACI + abstention, $\\alpha$=0.10", "aci+abstain 0.1")]
    out = ["\\begin{tabular}{@{}l" + "r" * (len(pr) + 1) + "@{}}", "\\toprule",
           "\\textbf{Technique} & " + " & ".join(f"\\textbf{{{NAME[g]}}}" for g in pr) + " & \\textbf{Macro} \\\\",
           "\\midrule",
           "Repositories & " + " & ".join(str(len(G[g])) for g in pr) + f" & {n_pr_proj} \\\\",
           "Test changes & " + " & ".join(str(M["line coverage"][g]["n"]) for g in pr) + f" & {n_pr_changes} \\\\",
           "\\midrule"]
    for label, key in rows_pr:
        mi = sum(M[key][g]["miss"] for g in pr) / len(pr)
        sv = sum(M[key][g]["saved"] for g in pr) / len(pr)
        out.append(f"{label} & " + " & ".join(cell(M[key], g) for g in pr) + f" & {pct(mi)}/{pct(sv, 0)} \\\\")
    out += ["\\bottomrule", "\\end{tabular}"]
    (HERE / "tab_pr.tex").write_text("\n".join(out) + "\n")

    # ---------------------------------------------------------------- A5 price tag
    P = A["A5_price_tag"]
    pg = [g for g in hist if g in P]
    trig = [("risk", "Risk $r(c)>\\alpha$"), ("module_level_change", "Load-time change"),
            ("untested_change", "Untested change"), ("static_runtime_conflict", "Static/runtime conflict"),
            ("dynamic_call", "Unresolved call")]
    out = ["\\begin{tabular}{@{}l" + "r" * len(pg) + "@{}}", "\\toprule",
           "& " + " & ".join(f"\\textbf{{{NAME[g]}}}" for g in pg) + " \\\\", "\\midrule",
           "Test changes & " + " & ".join(str(P[g]["changes"]) for g in pg) + " \\\\",
           "Misses (line cov.) & " + " & ".join(str(P[g]["misses"]) for g in pg) + " \\\\", "\\midrule"]

    def tcell(v):
        if not v or v.get("delta") is None:
            return "--"
        lo, hi = v["ci"]
        star = "$^\\ast$" if lo > 0 else ("$^\\dagger$" if hi < 0 else "")
        return f"{100 * v['delta']:+.1f}{star}"
    for k, label in trig:
        out.append(f"{label} & " + " & ".join(tcell(P[g].get(k)) for g in pg) + " \\\\")
    out.append("\\midrule")
    out.append("Risk rule fires (\\%) & " + " & ".join(pct(P[g]["risk"]["fires"], 0) if P[g].get("risk") else "--"
                                                     for g in pg) + " \\\\")
    out += ["\\bottomrule", "\\end{tabular}"]
    (HERE / "tab_pricetag.tex").write_text("\n".join(out) + "\n")
    sig_risk = [g for g in pg if P[g].get("risk") and P[g]["risk"].get("ci") and P[g]["risk"]["ci"][0] > 0]
    m("vRiskSigGroups", len(sig_risk))
    _sig = [LANGWORD[g] for g in sig_risk]
    m("vRiskSigList", ", ".join(_sig[:-1]) + (" and " if len(_sig) > 1 else "") + (_sig[-1] if _sig else ""))
    m("vRiskDeltaPy", f"{100 * P['python']['risk']['delta']:.1f}")
    pos = [g for g in pg if P[g].get("risk") and P[g]["risk"].get("delta") is not None and P[g]["risk"]["delta"] > 0]
    m("vRiskPosGroups", len(pos))
    m("vPriceGroups", len(pg))
    for k, tag in (("module_level_change", "Mod"), ("untested_change", "Untested"), ("dynamic_call", "Dyn"),
                   ("static_runtime_conflict", "Conf")):
        sp = [g for g in pg if P[g].get(k) and P[g][k].get("ci") and P[g][k]["ci"][0] > 0]
        sn = [g for g in pg if P[g].get(k) and P[g][k].get("ci") and P[g][k]["ci"][1] < 0]
        m(f"v{tag}SigPos", len(sp))
        m(f"v{tag}SigNeg", len(sn))

    # ---------------------------------------------------------------- A3 / A4
    B = A["A3_error_budget"]
    for al, tag in (("0.05", "Five"), ("0.1", "Ten"), ("0.2", "Twenty")):
        w = sum(B[al][g]["windows"] for g in B[al] if not g.startswith("_"))
        ob = sum(B[al][g]["over_budget_budget"] for g in B[al] if not g.startswith("_"))
        of = sum(B[al][g]["over_budget_fixed"] for g in B[al] if not g.startswith("_"))
        m(f"vBudgetWindows{tag}", w)
        m(f"vBudgetOverRule{tag}", ob)
        m(f"vBudgetOverFixed{tag}", of)
        mm = B[al]["_macro"]
        m(f"vBudgetMissRule{tag}", f"{mm['misses_budget']:.1f}")
        m(f"vBudgetMissFixed{tag}", f"{mm['misses_fixed']:.1f}")
        m(f"vBudgetSavedRule{tag}", pct(mm["saved_budget"]))
        m(f"vBudgetSavedFixed{tag}", pct(mm["saved_fixed"]))
    # supplementary table: A3 and A4 per group at alpha = 0.10
    D = A["A4_drift_alarm"]
    gs = [g for g in HIST if g in B["0.1"] and not g.startswith("_")]
    out = ["\\begin{tabular}{@{}l" + "r" * len(gs) + "@{}}", "\\toprule",
           "& " + " & ".join(f"\\textbf{{{NAME[g]}}}" for g in gs) + " \\\\", "\\midrule",
           "\\multicolumn{%d}{@{}l}{\\textit{Error budget (A3), windows of 30 test changes}} \\\\" % (len(gs) + 1),
           "Windows & " + " & ".join(str(B["0.1"][g]["windows"]) for g in gs) + " \\\\",
           "Over budget, fixed level & " + " & ".join(str(B["0.1"][g]["over_budget_fixed"]) for g in gs) + " \\\\",
           "Over budget, budget rule & " + " & ".join(str(B["0.1"][g]["over_budget_budget"]) for g in gs) + " \\\\",
           "Time saved (\\%), fixed / rule & " + " & ".join(f"{pct(B['0.1'][g]['saved_fixed'], 0)}/{pct(B['0.1'][g]['saved_budget'], 0)}" for g in gs) + " \\\\",
           "\\midrule",
           "\\multicolumn{%d}{@{}l}{\\textit{Drift alarm (A4), static threshold}} \\\\" % (len(gs) + 1),
           "Static miss rate (\\%) & " + " & ".join(pct(D["0.1"][g]["static_miss"]) for g in gs) + " \\\\",
           "Violation periods & " + " & ".join(str(D["0.1"][g]["violation_periods"]) for g in gs) + " \\\\",
           "\\quad caught by an alarm & " + " & ".join(str(D["0.1"][g]["periods_caught"]) for g in gs) + " \\\\",
           "False alarms & " + " & ".join(str(D["0.1"][g]["false_alarms"]) for g in gs) + " \\\\",
           "\\bottomrule", "\\end{tabular}"]
    (HERE / "tab_budget_drift.tex").write_text("\n".join(out) + "\n")
    for al, tag in (("0.05", "Five"), ("0.1", "Ten"), ("0.2", "Twenty")):
        tot = {k: sum(g[k] for g in D[al].values()) for k in ("violation_periods", "periods_caught", "false_alarms", "alarms")}
        m(f"vDriftViol{tag}", tot["violation_periods"])
        m(f"vDriftCaught{tag}", tot["periods_caught"])
        m(f"vDriftFalse{tag}", tot["false_alarms"])
        m(f"vDriftAlarms{tag}", tot["alarms"])

    # ---------------------------------------------------------------- evidence quality
    eg = [g for g in HIST if g in E]
    out = ["\\begin{tabular}{@{}l" + "r" * (len(eg) + 1) + "@{}}", "\\toprule",
           "& " + " & ".join(f"\\textbf{{{NAME[g]}}}" for g in eg) + " & \\textbf{Macro} \\\\", "\\midrule"]
    mac = E["_macro"]
    out.append("Changes with co-changed tests & " + " & ".join(str(E[g]["changes_with_tests"]) for g in eg) + " & \\\\")
    out.append("\\quad all pass on parent (\\%) & " + " & ".join(pct(E[g]["self_confirming_rate"]) for g in eg)
               + f" & {pct(mac['self_confirming_rate'])} \\\\")
    out.append("Co-changed test files pass on parent (\\%) & " + " & ".join(pct(E[g]["test_file_pass_on_base_rate"]) for g in eg)
               + f" & {pct(mac['test_file_pass_on_base_rate'])} \\\\")
    out.append("\\midrule")
    out.append("Extreme mutants killed / run & " + " & ".join(f"{E[g]['mutants_killed']}/{E[g]['mutants_tried']}" for g in eg) + " & \\\\")
    out.append("Killed by a co-changed test (\\%): & & " + "& " * (len(eg) - 1) + "\\\\")
    out.append("\\quad tests fail on parent & " + " & ".join(pct(E[g]["co_kill_rate_failbase"]) for g in eg)
               + f" & {pct(mac['co_kill_rate_failbase'])} \\\\")
    out.append("\\quad tests all pass on parent & " + " & ".join(pct(E[g]["co_kill_rate_selfconf"]) for g in eg)
               + f" & {pct(mac['co_kill_rate_selfconf'])} \\\\")
    out += ["\\bottomrule", "\\end{tabular}"]
    (HERE / "tab_evidence.tex").write_text("\n".join(out) + "\n")
    m("vSelfConfRate", pct(mac["self_confirming_rate"]))
    m("vSelfConfFileRate", pct(mac["test_file_pass_on_base_rate"]))
    m("vCoKillFailBase", pct(mac["co_kill_rate_failbase"]))
    m("vCoKillSelfConf", pct(mac["co_kill_rate_selfconf"]))
    m("vMutKillRate", pct(mac["mutant_kill_rate"]))
    m("vEvidenceGroups", len(eg))
    m("vSelfConfChanges", sum(E[g]["self_confirming_changes"] for g in eg))
    m("vCoTestChanges", sum(E[g]["changes_with_tests"] for g in eg))
    lower = [g for g in eg if E[g]["co_kill_rate_selfconf"] is not None and E[g]["co_kill_rate_failbase"] is not None
             and E[g]["co_kill_rate_selfconf"] < E[g]["co_kill_rate_failbase"]]
    comparable = [g for g in eg if E[g]["co_kill_rate_selfconf"] is not None and E[g]["co_kill_rate_failbase"] is not None]
    m("vCoKillLowerGroups", len(lower))
    m("vCoKillComparableGroups", len(comparable))

    # ---------------------------------------------------------------- cross-repository
    pairs = [p for p in X["pairs"] if p["usable_changes"] and p["client_visible_mutants"]]
    LL = {"python": "Python", "go": "Go", "java": "Java", "javascript": "JS/TS", "rust": "Rust", "php": "PHP",
          "ruby": "Ruby", "csharp": "C\\#"}
    out = ["\\begin{tabular}{@{}llrrrrrrrr@{}}", "\\toprule",
           "\\textbf{Library $\\rightarrow$ client} & \\textbf{Lang.} & \\textbf{Chg.} & \\textbf{Vis.} & \\textbf{Faults} "
           "& \\textbf{Rand.} & \\textbf{CT} & \\textbf{CT+A} & \\textbf{Cost} & \\textbf{Recall} \\\\", "\\midrule"]
    for p in pairs:
        lang = LL[p["lib_lang"]] if p["lib_lang"] == p["client_lang"] else f"{LL[p['lib_lang']]}$\\rightarrow${LL[p['client_lang']]}"
        name = p["pair"].replace("-", " $\\rightarrow$ ", 1) if p["pair"] != "jackson" else "jackson-core $\\rightarrow$ databind"
        c = p["catch"]
        out.append(f"{name} & {lang} & {p['usable_changes']} & {p['changes_with_client_visible_effect']} & "
                   f"{p['client_visible_mutants']} & {pct(c['random_same_size'], 0)} & {pct(c['codetwin'], 0)} & "
                   f"{pct(c['codetwin_abstain'], 0)} & "
                   f"{pct(p['cost']['codetwin'], 0)} & {p['test_recall']:.2f} \\\\")
    s = X["summary"]
    out += ["\\midrule",
            f"Macro ({len(pairs)} pairs) & & {sum(p['usable_changes'] for p in pairs)} & "
            f"{sum(p['changes_with_client_visible_effect'] for p in pairs)} & {sum(p['client_visible_mutants'] for p in pairs)} & "
            f"{pct(s['macro_catch']['random_same_size'], 0)} & {pct(s['macro_catch']['codetwin'], 0)} & "
            f"{pct(s['macro_catch']['codetwin_abstain'], 0)} & "
            f"{pct(s['macro_cost']['codetwin'], 0)} & {s['macro_test_recall']:.2f} \\\\",
            "\\bottomrule", "\\end{tabular}"]
    (HERE / "tab_xrepo.tex").write_text("\n".join(out) + "\n")
    m("vXPairs", len(pairs))
    m("vXLangs", len({p["lib_lang"] for p in pairs} | {p["client_lang"] for p in pairs}))
    m("vXChanges", sum(p["usable_changes"] for p in pairs))
    vis = sum(p["changes_with_client_visible_effect"] for p in pairs)
    m("vXVisible", vis)
    m("vXVisiblePct", pct(vis / sum(p["usable_changes"] for p in pairs), 0))
    m("vXFaults", sum(p["client_visible_mutants"] for p in pairs))
    m("vXBehaviour", sum(p["changes_with_behaviour_change"] for p in pairs))
    m("vXBehaviourTests", sum(p.get("behaviour_tests", 0) for p in pairs))
    m("vXBehaviourSelected", sum(p.get("behaviour_tests_selected", 0) for p in pairs))
    m("vXCatch", pct(s["macro_catch"]["codetwin"], 0))
    m("vXRandom", pct(s["macro_catch"]["random_same_size"], 0))
    m("vXCost", pct(s["macro_cost"]["codetwin"], 0))
    m("vXRecall", f"{s['macro_test_recall']:.2f}")
    m("vXSilent", s["silent_test_misses"])
    m("vXCatchAb", pct(s["macro_catch"]["codetwin_abstain"], 0))
    m("vXCostAb", pct(s["macro_cost"]["codetwin_abstain"], 0))
    m("vXMissFlagged", sum(p["misses_flagged"] for p in pairs))
    m("vXMissSilent", sum(p["misses_silent"] for p in pairs))
    m("vXMissFaults", sum(p["misses_flagged"] + p["misses_silent"] for p in pairs))
    nosel = [p for p in pairs if p["cost"]["codetwin"] == 0]
    m("vXNoSelPairs", len(nosel))
    found = [p for p in pairs if p["cost"]["codetwin"] > 0]
    m("vXFoundPairs", len(found))
    m("vXFoundAllCaught", sum(1 for p in found if p["catch"]["codetwin"] is not None and p["catch"]["codetwin"] >= 0.999))
    lowcost = min(found, key=lambda p: p["cost"]["codetwin"])
    m("vXLowCostPair", lowcost["pair"].replace("-", "$\\rightarrow$", 1))
    m("vXLowCost", pct(lowcost["cost"]["codetwin"], 0))
    m("vXLowCostRand", pct(lowcost["catch"]["random_same_size"], 0))
    allflag = [p for p in pairs if p["abstention_rate"] >= 0.999]
    m("vXAlwaysWarn", len(allflag))

    if a.xdecl:
        D = {p["pair"]: p for p in json.load(open(a.xdecl))["pairs"]}
        for key, name in (("SerdeDecl", "serde-json"), ("TsupDecl", "esbuild-tsup")):
            p = D[name]
            m(f"vX{key}Catch", pct(p["catch"]["codetwin"], 0))
            m(f"vX{key}Rand", pct(p["catch"]["random_same_size"], 0))
            m(f"vX{key}Cost", pct(p["cost"]["codetwin"], 0))
            m(f"vX{key}Recall", f"{p['test_recall']:.2f}")
            m(f"vX{key}MissFlagged", p["misses_flagged"])
            m(f"vX{key}MissSilent", p["misses_silent"])
            m(f"vX{key}TestSilent", p["silent_test_misses"])

    lines = ["% generated by gen_results.py from the archived results of study v5; do not edit by hand"]
    lines += [f"\\newcommand{{\\res{k[1:]}}}{{{v}}}" for k, v in sorted(macros.items())]
    (HERE / "results_v5.tex").write_text("\n".join(lines) + "\n")
    print(f"wrote {len(macros)} macros and 5 tables")


if __name__ == "__main__":
    main()
