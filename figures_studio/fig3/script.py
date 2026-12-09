"""Generate Figure 3: 16-Arm Mean RTO Difference Surface Across Three Substrates (V2)."""
from __future__ import annotations

import csv
import json
import sys
from pathlib import Path
from statistics import mean

import numpy as np

OUT_DIR = Path(__file__).resolve().parent
PAPER_DIR = OUT_DIR.parents[1]
STUDIO_DIR = PAPER_DIR.parent / "_SHARED_Q1_STUDIO_V2"
for cand in (OUT_DIR.parent, STUDIO_DIR):
    if (cand / "q1_figure_kit.py").exists() and str(cand) not in sys.path:
        sys.path.insert(0, str(cand))

from q1_figure_kit import apply_style, export_figure

DOC_MEANS = PAPER_DIR / "experiments" / "results" / "docker_compose_arm_means.csv"
DYN_MEANS = PAPER_DIR / "experiments" / "results" / "dynamic_arm_means.csv"
ANA_JSON = PAPER_DIR / "reproducibility" / "frozen_analytic_baseline" / "p2_causal_docker_1920.json"
PLOT_CSV = OUT_DIR / "plot_data.csv"

ARMS = [f"{b}{i}{h}{r}" for b in (0, 1) for i in (0, 1) for h in (0, 1) for r in (0, 1)]
FAULTS = ("payment_outage", "inventory_outage", "dependency_latency", "benign_probe")
FAULT_SHORT = ["Pay", "Inv", "Lat", "Ben"]


def build_plot_data() -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    doc_map = {}
    with DOC_MEANS.open(newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            doc_map[(r["arm_code"], r["fault"])] = float(r["diff_vs_0000_ms"])

    dyn_map = {}
    with DYN_MEANS.open(newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            dyn_map[(r["arm_code"], r["fault"])] = float(r["diff_vs_0000_ms"])

    ana_payload = json.loads(ANA_JSON.read_text(encoding="utf-8"))
    ana_raw: dict[tuple[str, str], list[float]] = {}
    for r in ana_payload["rows"]:
        a = r["arm"]
        code = f"{a['backup']}{a['iam']}{a['health']}{a['runbook']}"
        ana_raw.setdefault((code, r["fault"]), []).append(float(r["rto_seconds"]) * 1000.0)
    ana_base = {f: mean(ana_raw[("0000", f)]) for f in FAULTS}
    ana_map = {(c, f): mean(ana_raw[(c, f)]) - ana_base[f] for c in ARMS for f in FAULTS}

    doc_mat = np.zeros((len(ARMS), len(FAULTS)))
    dyn_mat = np.zeros((len(ARMS), len(FAULTS)))
    ana_mat = np.zeros((len(ARMS), len(FAULTS)))
    rows = []
    for i, c in enumerate(ARMS):
        for j, f in enumerate(FAULTS):
            doc_mat[i, j] = doc_map[(c, f)]
            dyn_mat[i, j] = dyn_map[(c, f)]
            ana_mat[i, j] = ana_map[(c, f)]
            rows.append({
                "arm_code": c,
                "fault": f,
                "docker_diff_ms": f"{doc_mat[i, j]:.4f}",
                "dynamic_diff_ms": f"{dyn_mat[i, j]:.4f}",
                "analytic_diff_ms": f"{ana_mat[i, j]:.4f}",
            })
    with PLOT_CSV.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(
            fh, fieldnames=["arm_code", "fault", "docker_diff_ms", "dynamic_diff_ms", "analytic_diff_ms"]
        )
        w.writeheader()
        w.writerows(rows)
    return doc_mat, dyn_mat, ana_mat


def draw_panel(ax, mat: np.ndarray, title: str, vmin: float, vmax: float, show_y: bool):
    im = ax.imshow(mat, aspect="auto", cmap="YlGnBu_r", vmin=vmin, vmax=vmax)
    ax.set_xticks(range(len(FAULTS)))
    ax.set_xticklabels(FAULT_SHORT, fontsize=9.0)
    ax.set_yticks(range(len(ARMS)))
    ax.set_yticklabels(ARMS if show_y else ["" for _ in ARMS], fontsize=9.0)
    if show_y:
        ax.set_ylabel("Control arm (B I H R)", fontsize=9.5)
    ax.set_title(title, fontsize=10.0)
    for i in range(mat.shape[0]):
        for j in range(mat.shape[1]):
            val = mat[i, j]
            rounded = int(round(val))
            if abs(val) < 0.5 or rounded == 0:
                lbl_s = "0"
            elif rounded < 0:
                lbl_s = f"\u2212{abs(rounded)}"
            else:
                lbl_s = f"+{rounded}"
            txt_col = "white" if val <= -135.0 else "#111827"
            ax.text(j, i, lbl_s, ha="center", va="center", fontsize=8.5, color=txt_col)
    return im


def main() -> None:
    apply_style("ieee_journal", base_font=9.5, title_font=10.0, tick_font=9.0, legend_font=9.0)
    import matplotlib.pyplot as plt

    doc_mat, dyn_mat, ana_mat = build_plot_data()
    fig, (ax1, ax2, ax3) = plt.subplots(1, 3, figsize=(7.16, 4.75), constrained_layout=True)

    vmin = float(min(doc_mat.min(), dyn_mat.min(), ana_mat.min(), -10.0))
    vmax = float(max(doc_mat.max(), dyn_mat.max(), ana_mat.max(), 15.0))

    draw_panel(ax1, doc_mat, "(a) Docker + tc netem", vmin, vmax, True)
    draw_panel(ax2, dyn_mat, "(b) Localhost HTTP", vmin, vmax, False)
    im3 = draw_panel(ax3, ana_mat, "(c) Analytic 40/120 ms", vmin, vmax, False)

    cbar = fig.colorbar(im3, ax=[ax1, ax2, ax3], fraction=0.024, pad=0.02)
    cbar.ax.tick_params(labelsize=9.0)
    cbar.set_label(r"Mean difference vs. 0000 (ms)", fontsize=9.5)

    export_figure(
        fig,
        OUT_DIR,
        "fig3",
        overleaf_pdf=PAPER_DIR / "overleaf_package" / "fig3.pdf",
        source_csvs=[DOC_MEANS, DYN_MEANS, ANA_JSON, PLOT_CSV],
        preset="ieee_journal",
        dpi=600,
        notes="16-arm mean RTO difference surface across Docker Compose + tc netem, Localhost HTTP, and Analytic 40/120ms reference.",
    )


if __name__ == "__main__":
    main()
