"""Writes tab_layer.tex (article), tab_layer_full.tex (Online Resource 1) and results_layer.tex macros."""
import json
import sys
from pathlib import Path

r = json.load(open(sys.argv[1])); out = Path(sys.argv[2])
A, L = r["all"], r["long_calib"]
BASES = [("suite", "Whole suite"), ("file coverage", "File coverage"), ("line coverage", "Line coverage"),
         ("static import", "Static import")]
AL = ["0.05", "0.1", "0.2"]
f = lambda x: f"{100 * x:.1f}"  # noqa: E731


def row(src, b, s):
    base = src[f"base | {b}"]["macro"]
    cells = [f"{f(base['miss'])}/{f(base['saved'])}"]
    for a in AL:
        m = src[f"{b} | {s} | {a}"]["macro"]
        cells.append(f"{f(m['excess'])}/{f(m['saved'])}")
    return cells


lines = [r"\begin{tabular}{@{}lrrrr@{}}", r"\toprule",
         r"\textbf{Base selection} & \textbf{Base alone} & $\alpha=0.05$ & $\alpha=0.10$ & $\alpha=0.20$ \\", r"\midrule"]
for b, name in BASES:
    lines.append(name + " & " + " & ".join(row(A, b, "model")) + r" \\")
lines += [r"\bottomrule", r"\end{tabular}"]
(out / "tab_layer.tex").write_text("\n".join(lines) + "\n")

full = [r"\begin{tabular}{@{}llrrrr@{}}", r"\toprule",
        r"\textbf{Base} & \textbf{Score} & \textbf{Base alone} & $\alpha=0.05$ & $\alpha=0.10$ & $\alpha=0.20$ \\"]
for title, src in (("All 97 history projects", A), ("Projects with at least 19 calibration changes", L)):
    full += [r"\midrule", r"\multicolumn{6}{@{}l}{\textit{" + title + r"}} \\"]
    for b, name in BASES:
        for s, sn in (("model", "learned"), ("cochange", "co-change")):
            full.append(f"{name} & {sn} & " + " & ".join(row(src, b, s)) + r" \\")
full += [r"\bottomrule", r"\end{tabular}"]
(out / "tab_layer_full.tex").write_text("\n".join(full) + "\n")

over = lambda src: sum(1 for k, v in src.items() if not k.startswith("base")  # noqa: E731
                       for g, x in v["groups"].items() if x["excess"] > float(k.split(" | ")[2]) + 1e-9)
cells = lambda src: sum(len(v["groups"]) for k, v in src.items() if not k.startswith("base"))  # noqa: E731
maxover = max([x["excess"] - float(k.split(" | ")[2]) for k, v in L.items() if not k.startswith("base")
               for g, x in v["groups"].items()] + [0])
mac = {"LayCells": cells(A), "LayOver": over(A), "LayLongCells": cells(L), "LayLongOver": over(L),
       "LayLongOverMax": f"{100 * maxover:.1f}", "LayLongProjects": sum(1 for n in r["calib_sizes"].values() if n >= 19),
       "LayLongGroups": len(L["base | file coverage"]["groups"]),
       "LayFcLongBaseSaved": f(L["base | file coverage"]["macro"]["saved"]),
       "LayFcLongFiveSaved": f(L["file coverage | model | 0.05"]["macro"]["saved"]),
       "LayFcLongFiveEx": f(L["file coverage | model | 0.05"]["macro"]["excess"]),
       "LaySuiteLongFiveSaved": f(L["suite | model | 0.05"]["macro"]["saved"]),
       "LayStaticBaseMiss": f(A["base | static import"]["macro"]["miss"]),
       "LayStaticBaseSaved": f(A["base | static import"]["macro"]["saved"]),
       "LayStaticTenSaved": f(A["static import | model | 0.1"]["macro"]["saved"]),
       "LayStaticTenEx": f(A["static import | model | 0.1"]["macro"]["excess"]),
       "LayFcTenSaved": f(A["file coverage | model | 0.1"]["macro"]["saved"]),
       "LayFcTenEx": f(A["file coverage | model | 0.1"]["macro"]["excess"]),
       "LayCoFcTenSaved": f(A["file coverage | cochange | 0.1"]["macro"]["saved"]),
       "LayLineBaseMiss": f(A["base | line coverage"]["macro"]["miss"]),
       "LayLineTenMiss": f(A["line coverage | model | 0.1"]["macro"]["miss"]),
       "LayLineTenEx": f(A["line coverage | model | 0.1"]["macro"]["excess"]),
       "LayLineTenSaved": f(A["line coverage | model | 0.1"]["macro"]["saved"]),
       "LayLineBaseSaved": f(A["base | line coverage"]["macro"]["saved"])}
(out / "results_layer.tex").write_text("".join(f"\\newcommand{{\\res{k}}}{{{v}}}\n" for k, v in mac.items()))
print(mac)
