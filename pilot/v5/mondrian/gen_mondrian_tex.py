"""Writes results_mondrian.tex and tab_mondrian.tex from results_mondrian.json. Usage: gen_mondrian_tex.py RESULTS OUTDIR"""
import json
import sys
from pathlib import Path

r = json.load(open(sys.argv[1])); out = Path(sys.argv[2])
p = lambda x: f"{100 * x:.1f}"  # noqa: E731
g = lambda meth, a, c: r[f"{meth} | {a} | {c}"]  # noqa: E731
mac = {}
for a, t in (("0.05", "Five"), ("0.1", "Ten"), ("0.2", "Twenty")):
    for meth, M in (("marginal", "Marg"), ("mondrian", "Mond")):
        for c, C in (("blind", "Blind"), ("clear", "Clear")):
            x = g(meth, a, c)
            mac[f"{M}{C}{t}Miss"] = p(x["macro"]["miss"]); mac[f"{M}{C}{t}Saved"] = p(x["macro"]["saved"]); mac[f"{M}{C}{t}Over"] = str(len(x["over"]))
mac["MondBlindN"] = str(g("marginal", "0.1", "blind")["n"]); mac["MondClearN"] = str(g("marginal", "0.1", "clear")["n"])
mac["MargOverCells"] = str(sum(len(g("marginal", a, c)["over"]) for a in ("0.05", "0.1", "0.2") for c in ("blind", "clear")))
mac["MondOverCells"] = str(sum(len(g("mondrian", a, c)["over"]) for a in ("0.05", "0.1", "0.2") for c in ("blind", "clear")))
(out / "results_mondrian.tex").write_text("".join(f"\\newcommand{{\\res{k}}}{{{v}}}\n" for k, v in mac.items()))
lines = [r"\begin{tabular}{@{}llrrrr@{}}", r"\toprule", r"\textbf{Target} & \textbf{Calibration} & \multicolumn{2}{c}{\textbf{Blind spot}} & \multicolumn{2}{c}{\textbf{No blind spot}} \\", r" & & Miss / saved & Over & Miss / saved & Over \\", r"\midrule"]
for a, lab in (("0.05", "5\\%"), ("0.1", "10\\%"), ("0.2", "20\\%")):
    for meth, ml in (("marginal", "marginal (main study)"), ("mondrian", "per class (Mondrian)")):
        b = g(meth, a, "blind"); c = g(meth, a, "clear")
        lines.append(f"{lab} & {ml} & {p(b['macro']['miss'])} / {p(b['macro']['saved'])} & {len(b['over'])} & {p(c['macro']['miss'])} / {p(c['macro']['saved'])} & {len(c['over'])} \\\\")
lines += [r"\bottomrule", r"\end{tabular}"]
(out / "tab_mondrian.tex").write_text("\n".join(lines) + "\n")
