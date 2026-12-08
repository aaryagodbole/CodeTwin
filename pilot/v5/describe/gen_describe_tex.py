"""Writes results_describe.tex, tab_wilson.tex (from results_describe.json) and fig_perproject.tex (from
results_perproject.json). Usage: gen_describe_tex.py DESCRIBE.json PERPROJECT.json OUTDIR"""
import json
import sys
from pathlib import Path

r = json.load(open(sys.argv[1])); pp = json.load(open(sys.argv[2])); out = Path(sys.argv[3])
NAME = {"python": "Python", "go": "Go", "java": "Java", "javascript": "JS/TS", "rust": "Rust", "php": "PHP", "ruby": "Ruby",
        "csharp": "C\\#", "kotlin": "Kotlin", "mixed": "Mixed"}
p = lambda x: f"{100 * x:.1f}"  # noqa: E731
W = r["wilson"]; groups = [g for g in NAME if g in W["aci 0.1"]]
lines = [r"\begin{tabular}{@{}lr" + "r" * 6 + "@{}}", r"\toprule",
         r"\textbf{Group} & \textbf{Changes} & \multicolumn{3}{c}{\textbf{ACI}} & \multicolumn{3}{c}{\textbf{Anchored ACI}} \\",
         r" & & $\alpha=0.05$ & $0.10$ & $0.20$ & $0.05$ & $0.10$ & $0.20$ \\", r"\midrule"]
for g in groups:
    cells = [f"{p(W[m][g]['miss'])} [{p(W[m][g]['ci'][0])}, {p(W[m][g]['ci'][1])}]"
             for m in ("aci 0.05", "aci 0.1", "aci 0.2", "aci anchored 0.05", "aci anchored 0.1", "aci anchored 0.2")]
    lines.append(f"{NAME[g]} & {W['aci 0.1'][g]['n']} & " + " & ".join(cells) + r" \\")
lines += [r"\bottomrule", r"\end{tabular}"]
(out / "tab_wilson.tex").write_text("\n".join(lines) + "\n")
cs = r["calib_sizes"]; u = r["useful"]
mac = {"CalMin": cs["min"], "CalMed": int(cs["median"]), "CalMax": cs["max"], "CalLeTwelve": cs["le12"], "CalGeNineteen": cs["ge19"], "CalN": cs["n"],
       "UseAciFive": u["aci 0.05"]["save_gt_10"], "UseAciFiveNone": u["aci 0.05"]["save_le_1"], "UseAnchFive": u["anchored 0.05"]["save_gt_10"],
       "UseAciTen": u["aci 0.1"]["save_gt_10"], "UseAnchTen": u["anchored 0.1"]["save_gt_10"]}
(out / "results_describe.tex").write_text("".join(f"\\newcommand{{\\res{k}}}{{{v}}}\n" for k, v in mac.items()))
order = [("file coverage", "File coverage"), ("aci 0.05", "ACI 5\\%"), ("aci 0.1", "ACI 10\\%"), ("aci 0.2", "ACI 20\\%"),
         ("anchored 0.05", "Anchored 5\\%"), ("anchored 0.1", "Anchored 10\\%"), ("anchored 0.2", "Anchored 20\\%")]
def q(v):
    v = sorted(x * 100 for x in v); n = len(v)
    def pct(f):
        k = (n - 1) * f; i = int(k); j = min(i + 1, n - 1); return v[i] + (v[j] - v[i]) * (k - i)
    return v[0], pct(.25), pct(.5), pct(.75), v[-1]
fl = [r"\begin{tikzpicture}", r"\begin{axis}[width=\linewidth, height=6.2cm, boxplot/draw direction=y, ymin=-3, ymax=103,",
      r"  ylabel={time saved per project (\%)}, ylabel style={font=\footnotesize}, xtick={" + ",".join(str(i + 1) for i in range(len(order))) + "},",
      r"  xticklabels={" + ",".join("{" + l + "}" for _, l in order) + r"}, x tick label style={font=\scriptsize, rotate=20, anchor=east}, tick label style={font=\scriptsize},",
      r"  grid=major, grid style={gray!18}, axis line style={gray!60}]"]
for i, (k, _) in enumerate(order):
    lo, q1, md, q3, hi = q(pp[k].values())
    col = "gray!70" if k == "file coverage" else ("{rgb,255:red,0;green,114;blue,178}" if k.startswith("aci") else "{rgb,255:red,213;green,94;blue,0}")
    fl.append(rf"\addplot[draw={col}, fill={col}, fill opacity=0.25, boxplot prepared={{lower whisker={lo:.1f}, lower quartile={q1:.1f}, median={md:.1f}, upper quartile={q3:.1f}, upper whisker={hi:.1f}, draw position={i + 1}}}] coordinates {{}};")
fl += [r"\end{axis}", r"\end{tikzpicture}"]
(out / "fig_perproject.tex").write_text("\n".join(fl) + "\n")
