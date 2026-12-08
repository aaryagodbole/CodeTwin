"""Writes results_pertest.tex and tab_pertest.tex from results_pertest.json. Usage: gen_pertest_tex.py RESULTS OUTDIR"""
import json
import sys
from pathlib import Path

r = json.load(open(sys.argv[1])); out = Path(sys.argv[2])
p = lambda x: f"{100 * x:.1f}"  # noqa: E731
mac = {}
for a, t in (("0.05", "Five"), ("0.1", "Ten"), ("0.2", "Twenty")):
    for kind, K in (("per-test", "Pt"), ("per-change", "Pc")):
        x = r[f"{kind} | {a}"]
        mac[f"{K}{t}Change"] = p(x["macro"]["change_miss"]); mac[f"{K}{t}Test"] = p(x["macro"]["test_miss"])
        mac[f"{K}{t}Saved"] = p(x["macro"]["saved"]); mac[f"{K}{t}Over"] = str(len(x["over"]))
(out / "results_pertest.tex").write_text("".join(f"\\newcommand{{\\res{k}}}{{{v}}}\n" for k, v in mac.items()))
L = [r"\begin{tabular}{@{}llrrrr@{}}", r"\toprule",
     r"\textbf{Target} & \textbf{Calibration} & \textbf{Changes missed} & \textbf{Tests missed} & \textbf{Time saved} & \textbf{Groups over} \\", r"\midrule"]
for a, lab in (("0.05", "5\\%"), ("0.1", "10\\%"), ("0.2", "20\\%")):
    for kind in ("per-test", "per-change"):
        x = r[f"{kind} | {a}"]
        L.append(f"{lab} & {kind} & {p(x['macro']['change_miss'])} & {p(x['macro']['test_miss'])} & {p(x['macro']['saved'])} & {len(x['over'])} \\\\")
L += [r"\bottomrule", r"\end{tabular}"]
(out / "tab_pertest.tex").write_text("\n".join(L) + "\n")
print(mac)
