"""Fig. calibration_lang: observed miss rate against the target, per language group, for the threshold fitted once
and for adaptive conformal inference. Reads results_main_v5.json (pilot/v5/main_v5.py).

Usage: python fig_calibration_lang.py results_main_v5.json figures/calibration_lang.pdf
"""
import json
import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

R = json.load(open(sys.argv[1]))["methods"]
OUT = sys.argv[2]
GROUPS = ["python", "go", "java", "javascript", "rust", "php", "ruby", "csharp", "kotlin", "mixed"]
NAME = {"python": "Python", "go": "Go", "java": "Java", "javascript": "JS/TS", "rust": "Rust", "php": "PHP",
        "ruby": "Ruby", "csharp": "C#", "kotlin": "Kotlin", "mixed": "Mixed"}
# Okabe-Ito order (colour-blind safe); every group also has its own marker and dash, so identity never rests on colour
COLOR = ["#0072B2", "#E69F00", "#009E73", "#CC79A7", "#56B4E9", "#D55E00", "#F0E442", "#0072B2", "#D55E00", "#000000"]
MARK = ["o", "s", "^", "D", "v", "P", "X", "h", "<", "*"]
DASH = ["-", "--", "-.", ":", "-", "--", "-.", ":", ":", "-"]
ALPHAS = [0.05, 0.1, 0.2]

plt.rcParams.update({"font.size": 8, "font.family": "serif", "axes.linewidth": 0.6})
fig, axes = plt.subplots(1, 2, figsize=(6.3, 2.9), sharey=True)
for ax, (title, prefix) in zip(axes, [("Threshold fitted once", "static"), ("Adaptive conformal inference", "aci")]):
    ax.plot([0, 0.22], [0, 0.22], color="#888888", lw=0.8, ls=(0, (3, 3)), zorder=1)
    for k, g in enumerate(GROUPS):
        ys = [R[f"{prefix} {a}"][g]["miss"] for a in ALPHAS if g in R[f"{prefix} {a}"]]
        if len(ys) != len(ALPHAS):
            continue
        ax.plot(ALPHAS, [min(y, 0.34) for y in ys], color=COLOR[k], marker=MARK[k], ls=DASH[k], lw=1.2, ms=6 if MARK[k] == '*' else 4.5,
                mec="white" if COLOR[k] != "#F0E442" else "#555555", mew=0.5, label=NAME[g], zorder=3)
        for a, y in zip(ALPHAS, ys):
            if y > 0.34 and a == ALPHAS[0]:      # off the chart: give the value once, at the top edge
                ax.annotate(f"{NAME[g]}: {100 * y:.0f}% at every target", (a, 0.34), textcoords="offset points",
                            xytext=(8, -11), fontsize=6.5)
    ax.set_title(title, fontsize=8.5)
    ax.set_xticks(ALPHAS, ["5%", "10%", "20%"])
    ax.set_xlim(0.03, 0.22)
    ax.set_ylim(0, 0.27)
    ax.set_yticks([0, 0.05, 0.1, 0.15, 0.2, 0.25], ["0%", "5%", "10%", "15%", "20%", "25%"])
    ax.grid(axis="y", color="#dddddd", lw=0.5)
    ax.set_xlabel("Target miss rate $\\alpha$")
    for sp in ("top", "right"):
        ax.spines[sp].set_visible(False)
axes[0].set_ylabel("Observed miss rate")
h, lab = axes[1].get_legend_handles_labels()
fig.legend(h, lab, loc="lower center", ncol=5, frameon=False, fontsize=7, handlelength=2.4, bbox_to_anchor=(0.5, -0.02))
fig.tight_layout(rect=(0, 0.13, 1, 1))
fig.savefig(OUT, bbox_inches="tight")
fig.savefig(OUT.replace(".pdf", ".png"), dpi=200, bbox_inches="tight")
print("wrote", OUT)
