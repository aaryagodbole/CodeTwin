"""Writes results_monitor.tex and tab_monitor.tex from results_promise_multi.json. Usage: gen_monitor_tex.py RESULTS OUTDIR"""
import json
import sys
from pathlib import Path

r = json.load(open(sys.argv[1]))["summary"]; out = Path(sys.argv[2])
mac = {"MonProjects": r["projects"], "MonGroups": r["groups"], "MonCases": r["cases"], "MonBroken": r["broken"], "MonDetected": r["detected"],
       "MonNotBroken": r["not_broken"], "MonFalse": r["false_alarms"], "MonDelayLo": min(r["delays"]), "MonDelayHi": max(r["delays"])}
(out / "results_monitor.tex").write_text("".join(f"\\newcommand{{\\res{k}}}{{{v}}}\n" for k, v in mac.items()))
NAME = {"go": "Go", "java": "Java", "javascript": "JS/TS", "rust": "Rust", "php": "PHP", "ruby": "Ruby", "csharp": "C\\#", "kotlin": "Kotlin", "mixed": "Mixed"}
L = [r"\begin{tabular}{@{}lrrrrr@{}}", r"\toprule", r"\textbf{Group} & \textbf{Projects} & \textbf{Cases} & \textbf{Broken} & \textbf{Detected} & \textbf{False alarms} \\", r"\midrule"]
for g, v in r["per_group"].items():
    L.append(f"{NAME.get(g, g)} & {r['projects_per_group'][g]} & {v['cases']} & {v['broken']} & {v['detected']} & {v['false_alarms']} \\\\")
L += [r"\midrule", f"Total & {r['projects']} & {r['cases']} & {r['broken']} & {r['detected']} & {r['false_alarms']} \\\\", r"\bottomrule", r"\end{tabular}"]
(out / "tab_monitor.tex").write_text("\n".join(L) + "\n")
