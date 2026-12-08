"""Generate Figure 6: Execution-Order Carryover & Block-Stability Diagnostics (V2)."""
from __future__ import annotations

import csv
import sys
from pathlib import Path

import numpy as np

OUT_DIR = Path(__file__).resolve().parent
PAPER_DIR = OUT_DIR.parents[1]
STUDIO_DIR = PAPER_DIR.parent / "_SHARED_Q1_STUDIO_V2"
for cand in (OUT_DIR.parent, STUDIO_DIR):
    if (cand / "q1_figure_kit.py").exists() and str(cand) not in sys.path:
        sys.path.insert(0, str(cand))

from q1_figure_kit import OI, apply_style, export_figure, ortho_callout, style_axes

DOC_ORDER = PAPER_DIR / "experiments" / "results" / "docker_compose_order_carryover.csv"
DOC_RAW = PAPER_DIR / "experiments" / "results" / "docker_compose_results.csv"
DYN_RAW = PAPER_DIR / "experiments" / "results" / "dynamic_http_factorial_raw.csv"
PLOT_CSV = OUT_DIR / "plot_data.csv"

FAULTS = ("payment_outage", "inventory_outage", "dependency_latency", "benign_probe")
FAULT_LABELS = {
    "payment_outage": "Payment",
    "inventory_outage": "Inventory",
    "dependency_latency": "tc netem",
    "benign_probe": "Benign",
}
FAULT_COLORS = {
    "payment_outage": OI["blue"],
    "inventory_outage": OI["orange"],
    "dependency_latency": OI["green"],
    "benign_probe": OI["purple"],
}
FAULT_MARKERS = {"payment_outage": "o", "inventory_outage": "s", "dependency_latency": "^", "benign_probe": "D"}


def _load_block_diffs(csv_path: Path) -> dict[str, dict[int, float]]:
    by_fb: dict[str, dict[int, dict[str, float]]] = {f: {} for f in FAULTS}
    with csv_path.open(newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            if r["arm_code"] in ("0000", "1111"):
                by_fb[r["fault"]].setdefault(int(r["replicate"]), {})[r["arm_code"]] = float(r["total_rto_s"]) * 1000.0
    return {
        f: {b: by_fb[f][b]["1111"] - by_fb[f][b]["0000"] for b in sorted(by_fb[f])}
        for f in FAULTS
    }


def main() -> None:
    apply_style("ieee_journal", base_font=9.5, title_font=10.2, tick_font=9.0, legend_font=8.6)
    import matplotlib.pyplot as plt

    order_rows = list(csv.DictReader(DOC_ORDER.open(newline="", encoding="utf-8")))
    doc_fb = _load_block_diffs(DOC_RAW)
    dyn_fb = _load_block_diffs(DYN_RAW)

    plot_rows = []
    for r in order_rows:
        plot_rows.append({
            "series": "docker_order_residual",
            "fault": r["fault"],
            "index": r["order_index"],
            "value_ms": r["mean_residual_ms"],
            "ci_lo_ms": r["ci_lo_ms"],
            "ci_hi_ms": r["ci_hi_ms"],
        })
    for f in FAULTS:
        for b in sorted(doc_fb[f]):
            plot_rows.append({
                "series": "docker_block_contrast",
                "fault": f,
                "index": str(b),
                "value_ms": f"{doc_fb[f][b]:.4f}",
                "ci_lo_ms": "",
                "ci_hi_ms": "",
            })
    for b in sorted(dyn_fb["dependency_latency"]):
        plot_rows.append({
            "series": "localhost_latency_contrast",
            "fault": "dependency_latency",
            "index": str(b),
            "value_ms": f"{dyn_fb['dependency_latency'][b]:.4f}",
            "ci_lo_ms": "",
            "ci_hi_ms": "",
        })

    with PLOT_CSV.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(plot_rows[0].keys()))
        w.writeheader()
        w.writerows(plot_rows)

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(7.16, 3.60), constrained_layout=True)

    # Panel (a): Within-block execution order residual RTO (Docker Compose)
    offsets = [-0.18, -0.06, 0.06, 0.18]
    for f_idx, f in enumerate(FAULTS):
        sub = sorted([r for r in order_rows if r["fault"] == f], key=lambda x: int(x["order_index"]))
        xs = np.array([int(r["order_index"]) for r in sub]) + offsets[f_idx]
        ys = np.array([float(r["mean_residual_ms"]) for r in sub])
        y_lo = ys - np.array([float(r["ci_lo_ms"]) for r in sub])
        y_hi = np.array([float(r["ci_hi_ms"]) for r in sub]) - ys
        ax1.errorbar(
            xs,
            ys,
            yerr=[y_lo, y_hi],
            fmt=FAULT_MARKERS[f] + "-",
            color=FAULT_COLORS[f],
            ecolor=FAULT_COLORS[f],
            elinewidth=1.0,
            capsize=2.0,
            markersize=3.8,
            linewidth=1.1,
            alpha=0.9,
            label=FAULT_LABELS[f],
        )

    ax1.axhline(0.0, color=OI["slate"], linestyle="--", linewidth=1.0)
    ax1.set_xticks(range(0, 16, 3))
    ax1.set_ylim(-40, 62)
    ax1.set_xlabel(r"Within-block position ($o = 0\dots 15$)")
    ax1.set_ylabel("Arm-centered residual (ms, 95% CI)")
    ax1.set_title("(a) Docker Order Carryover Check")
    style_axes(ax1, grid="major")
    ax1.legend(loc="upper center", fontsize=8.5, ncol=2, frameon=True)

    # Panel (b): Blockwise stability (Docker Compose vs Localhost HTTP block-0 outlier)
    for f in FAULTS:
        bs = sorted(doc_fb[f])
        diffs = [doc_fb[f][b] for b in bs]
        ax2.plot(
            bs,
            diffs,
            marker=FAULT_MARKERS[f],
            color=FAULT_COLORS[f],
            linewidth=1.25,
            markersize=3.6,
            alpha=0.9,
            label=f"{FAULT_LABELS[f]} (Docker)",
        )

    dyn_bs = sorted(dyn_fb["dependency_latency"])
    dyn_vals = [dyn_fb["dependency_latency"][b] for b in dyn_bs]
    ax2.plot(
        dyn_bs,
        dyn_vals,
        linestyle="--",
        color=OI["grey"],
        linewidth=1.15,
        alpha=0.85,
        label="Localhost lat.",
    )
    ortho_callout(
        ax2,
        f"Localhost b=0\n(+{dyn_vals[0]:.1f} ms)",
        xy=(0, dyn_vals[0]),
        xytext=(7.2, 460.0),
        color=OI["slate"],
        mode="hv",
        fontsize=9.0,
    )

    ax2.axhline(0.0, color=OI["slate"], linestyle="--", linewidth=1.0)
    ax2.set_ylim(-360, 860)
    ax2.set_xlabel(r"Sequential block index ($b = 0\dots 29$)")
    ax2.set_ylabel("Paired contrast (ms)")
    ax2.set_title("(b) Cross-Block Contrast Stability")
    style_axes(ax2, grid="major")
    ax2.legend(loc="upper right", fontsize=8.5, ncol=1, frameon=True)

    export_figure(
        fig,
        OUT_DIR,
        "fig6",
        overleaf_pdf=PAPER_DIR / "overleaf_package" / "fig6.pdf",
        source_csvs=[DOC_ORDER, DOC_RAW, DYN_RAW, PLOT_CSV],
        preset="ieee_journal",
        dpi=600,
        notes="Docker Compose execution-order carryover residuals and blockwise contrast stability vs Localhost HTTP latency outlier.",
    )


if __name__ == "__main__":
    main()
