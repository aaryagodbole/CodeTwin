"""Writes results_robust.tex macros and tab_robust_*.tex for Online Resource 1."""
import json
import sys
from pathlib import Path

r = json.load(open(sys.argv[1])); out = Path(sys.argv[2])
p = lambda x, d=1: f"{100 * x:.{d}f}"  # noqa: E731
R1, R2, R3, R4, R5 = (r[k] for k in ("R1", "R2", "R3", "R4", "R5"))
mac = {"RelMeanR": p(R1["macro"]["mean_r"]), "RelObs": p(R1["macro"]["observed"]),
       "RelBrier": f"{R1['macro']['brier']:.3f}", "RelBrierConst": f"{R1['macro']['brier_const']:.3f}",
       "RelEce": f"{R1['macro']['ece']:.3f}", "RelAuc": f"{R1['macro']['auc']:.2f}",
       "RelOverFactor": f"{R1['macro']['mean_r'] / R1['macro']['observed']:.0f}",
       "FaultFc": p(R2["macro"]["fc"]), "FaultLine": p(R2["macro"]["line"]), "FaultAci": p(R2["macro"]["aci"]),
       "FaultAnch": p(R2["macro"]["anch"]), "FaultAbst": p(R2["macro"]["abst"])}
for a, t in (("0.05", "Five"), ("0.1", "Ten"), ("0.2", "Twenty")):
    x = R3[a]
    mac[f"Boot{t}Saved"] = p(x["saved_diff"]); mac[f"Boot{t}SavedLo"] = p(x["saved_ci"][0]); mac[f"Boot{t}SavedHi"] = p(x["saved_ci"][1])
    mac[f"Boot{t}Miss"] = p(x["miss_diff"]); mac[f"Boot{t}MissLo"] = p(x["miss_ci"][0]); mac[f"Boot{t}MissHi"] = p(x["miss_ci"][1])
over_settings = [k for k, v in R4.items() if v["aci"]["over"] or v["anch"]["over"]]
mac["SensSettings"] = str(len(R4)); mac["SensOverSettings"] = str(len(over_settings))
aci_saved = [v["aci"]["saved"] for v in R4.values()]; anch_saved = [v["anch"]["saved"] for v in R4.values()]
mac["SensAciSavedLo"] = p(min(aci_saved)); mac["SensAciSavedHi"] = p(max(aci_saved))
mac["SensAnchSavedLo"] = p(min(anch_saved)); mac["SensAnchSavedHi"] = p(max(anch_saved))
fu, sa = R5["full_universe"], R5["sampled_universe"]
mac |= {"UnivFullProj": str(fu["projects"]), "UnivSampProj": str(sa["projects"]),
        "UnivFullFc": p(fu["macro"]["fc_saved"]), "UnivSampFc": p(sa["macro"]["fc_saved"]),
        "UnivFullAnch": p(fu["macro"]["anch_saved"]), "UnivSampAnch": p(sa["macro"]["anch_saved"]),
        "UnivFullAnchMiss": p(fu["macro"]["anch_miss"]), "UnivSampAnchMiss": p(sa["macro"]["anch_miss"])}
(out / "results_robust.tex").write_text("".join(f"\\newcommand{{\\res{k}}}{{{v}}}\n" for k, v in mac.items()))
NAME = {"python": "Python", "go": "Go", "java": "Java", "javascript": "JS/TS", "rust": "Rust", "php": "PHP",
        "ruby": "Ruby", "csharp": "C\\#", "kotlin": "Kotlin", "mixed": "Mixed"}
t1 = [r"\begin{tabular}{@{}lrrrrrrr@{}}", r"\toprule",
      r"\textbf{Group} & \textbf{Changes} & \textbf{Mean $r(c)$} & \textbf{Observed} & \textbf{Brier} & \textbf{Const.} & \textbf{ECE} & \textbf{AUC} \\", r"\midrule"]
for g, v in R1["groups"].items():
    auc = "--" if v["auc"] != v["auc"] else f"{v['auc']:.2f}"
    t1.append(f"{NAME.get(g, g)} & {v['n']} & {p(v['mean_r'])} & {p(v['observed'])} & {v['brier']:.3f} & {v['brier_const']:.3f} & {v['ece']:.3f} & {auc} \\\\")
m1 = R1["macro"]
t1 += [r"\midrule", f"Macro & & {p(m1['mean_r'])} & {p(m1['observed'])} & {m1['brier']:.3f} & {m1['brier_const']:.3f} & {m1['ece']:.3f} & {m1['auc']:.2f} \\\\", r"\bottomrule", r"\end{tabular}"]
(out / "tab_robust_rel.tex").write_text("\n".join(t1) + "\n")
t2 = [r"\begin{tabular}{@{}lrrrrrr@{}}", r"\toprule",
      r"\textbf{Group} & \textbf{Changes} & \textbf{File cov.} & \textbf{Line cov.} & \textbf{ACI} & \textbf{Anchored} & \textbf{Abstention} \\", r"\midrule"]
for g, v in R2["groups"].items():
    t2.append(f"{NAME.get(g, g)} & {v['n']} & " + " & ".join(p(v[k]) for k in ("fc", "line", "aci", "anch", "abst")) + r" \\")
t2 += [r"\midrule", "Macro & & " + " & ".join(p(R2['macro'][k]) for k in ("fc", "line", "aci", "anch", "abst")) + r" \\", r"\bottomrule", r"\end{tabular}"]
(out / "tab_robust_fault.tex").write_text("\n".join(t2) + "\n")
t4 = [r"\begin{tabular}{@{}lrrrrrr@{}}", r"\toprule",
      r"\textbf{Setting} & \multicolumn{3}{c}{\textbf{ACI}} & \multicolumn{3}{c}{\textbf{Anchored}} \\",
      r" & Miss & Saved & Over & Miss & Saved & Over \\", r"\midrule"]
for k, v in R4.items():
    gam, frac = (x.split("=")[1] for x in k.split(","))
    t4.append(f"$\\gamma={gam}$, calibration {int(float(frac)*100)}\\% & {p(v['aci']['miss'])} & {p(v['aci']['saved'])} & {v['aci']['over']} & {p(v['anch']['miss'])} & {p(v['anch']['saved'])} & {v['anch']['over']} \\\\")
t4 += [r"\bottomrule", r"\end{tabular}"]
(out / "tab_robust_sens.tex").write_text("\n".join(t4) + "\n")
print(mac)
