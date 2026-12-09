"""Generate Figure 2: Paired Full-vs-Empty Contrasts & Replicate Dispersion (V2)."""
from __future__ import annotations

import csv
import json
import math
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

from q1_figure_kit import OI, apply_style, export_figure, add_clean_lateral_callout, place_top_legend, style_axes

DOC_RAW = PAPER_DIR / "experiments" / "results" / "docker_compose_results.csv"
DYN_RAW = PAPER_DIR / "experiments" / "results" / "dynamic_http_factorial_raw.csv"
ANA_JSON = PAPER_DIR / "reproducibility" / "frozen_analytic_baseline" / "p2_causal_docker_1920.json"
PLOT_CSV = OUT_DIR / "plot_data.csv"

FAULTS = ("payment_outage", "inventory_outage", "dependency_latency", "benign_probe")
FAULT_LABELS = {
    "payment_outage": "Payment\nOutage",
    "inventory_outage": "Inventory\nOutage",
    "dependency_latency": "Latency /\ntc netem",
    "benign_probe": "Benign\nProbe",
}
T_CRIT_29 = 2.04523


def _load_paired_diffs(csv_path: Path) -> dict[str, list[float]]:
    by_fault: dict[str, dict[int, dict[str, float]]] = {f: {} for f in FAULTS}
    with csv_path.open(newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            if row["arm_code"] in ("0000", "1111"):
                by_fault[row["fault"]].setdefault(int(row["replicate"]), {})[row["arm_code"]] = (
                    float(row["total_rto_s"]) * 1000.0
                )
    return {
        f: [by_fault[f][b]["1111"] - by_fault[f][b]["0000"] for b in sorted(by_fault[f])]
        for f in FAULTS
    }


def build_plot_data() -> tuple[list[dict], list[dict]]:
    doc_diffs = _load_paired_diffs(DOC_RAW)
    dyn_diffs = _load_paired_diffs(DYN_RAW)

    ana_payload = json.loads(ANA_JSON.read_text(encoding="utf-8"))
    ana_by_fault: dict[str, dict[int, dict[str, float]]] = {f: {} for f in FAULTS}
    for row in ana_payload["rows"]:
        arm = row["arm"]
        code = f"{arm['backup']}{arm['iam']}{arm['health']}{arm['runbook']}"
        if code in ("0000", "1111"):
            ana_by_fault[row["fault"]].setdefault(int(row["replicate"]), {})[code] = (
                float(row["rto_seconds"]) * 1000.0
            )
    ana_diffs = {
        f: [ana_by_fault[f][b]["1111"] - ana_by_fault[f][b]["0000"] for b in sorted(ana_by_fault[f])]
        for f in FAULTS
    }

    plot_rows = []
    summary_rows = []
    for f in FAULTS:
        for b in range(len(doc_diffs[f])):
            plot_rows.append({
                "fault": f,
                "replicate": b,
                "docker_diff_ms": f"{doc_diffs[f][b]:.6f}",
                "dynamic_diff_ms": f"{dyn_diffs[f][b]:.6f}",
                "analytic_diff_ms": f"{ana_diffs[f][b]:.6f}",
            })
        for source, diffs in (
            ("docker_compose", doc_diffs[f]),
            ("dynamic_http", dyn_diffs[f]),
            ("analytic_bench", ana_diffs[f]),
        ):
            m = mean(diffs)
            sd = (sum((x - m) ** 2 for x in diffs) / max(len(diffs) - 1, 1)) ** 0.5
            half = T_CRIT_29 * sd / math.sqrt(len(diffs))
            summary_rows.append({
                "fault": f,
                "source": source,
                "mean_ms": m,
                "sd_ms": sd,
                "ci_lo_ms": m - half,
                "ci_hi_ms": m + half,
                "diffs": diffs,
            })

    with PLOT_CSV.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(
            fh,
            fieldnames=["fault", "replicate", "docker_diff_ms", "dynamic_diff_ms", "analytic_diff_ms"],
        )
        w.writeheader()
        w.writerows(plot_rows)
    return plot_rows, summary_rows


def main() -> None:
    apply_style("ieee_journal", base_font=9.5, title_font=10.2, tick_font=9.2, legend_font=8.8)
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D

    _, summary_rows = build_plot_data()
    fig, (ax1, ax2) = plt.subplots(
        1, 2, figsize=(7.16, 3.40), gridspec_kw={"width_ratios": [1.12, 1.0]}, constrained_layout=True
    )

    y_pos = np.arange(len(FAULTS))[::-1]
    src_cfg = [
        ("docker_compose", "Docker Compose + tc netem", OI["blue"], "o", 0.22),
        ("dynamic_http", "Localhost HTTP", OI["green"], "^", 0.00),
        ("analytic_bench", "Analytic 40/120 ms ref.", OI["orange"], "s", -0.22),
    ]

    for idx, f in enumerate(FAULTS):
        y = y_pos[idx]
        for src, lbl, col, mk, off in src_cfg:
            s = next(r for r in summary_rows if r["fault"] == f and r["source"] == src)
            ax1.errorbar(
                s["mean_ms"],
                y + off,
                xerr=[[s["mean_ms"] - s["ci_lo_ms"]], [s["ci_hi_ms"] - s["mean_ms"]]],
                fmt=mk,
                color=col,
                ecolor=col,
                elinewidth=1.5,
                capsize=3.2,
                markersize=5.4,
                label=lbl if idx == 0 else None,
                zorder=4,
            )

    ax1.axvline(0.0, color=OI["slate"], linestyle="--", linewidth=1.0, zorder=2)
    ax1.axvline(-80.0, color=OI["orange"], linestyle=":", linewidth=1.0, alpha=0.7, zorder=2)
    ax1.set_yticks(y_pos)
    ax1.set_yticklabels([FAULT_LABELS[f] for f in FAULTS], fontsize=9.2)
    ax1.set_xlim(-305, 65)
    ax1.set_ylim(-0.55, 3.55)
    ax1.set_xlabel(r"Full-minus-empty contrast (ms, 95% Student CI)")
    ax1.set_title("(a) Paired Contrasts Across Substrates")
    style_axes(ax1, grid="major")

    # Panel (b): Blockwise dispersion comparing Docker Compose vs Localhost HTTP
    rng = np.random.default_rng(20261208)
    for idx, f in enumerate(FAULTS):
        y = y_pos[idx]
        for src, col, mk, off in (
            ("docker_compose", OI["blue"], "o", 0.14),
            ("dynamic_http", OI["green"], "^", -0.14),
        ):
            s = next(r for r in summary_rows if r["fault"] == f and r["source"] == src)
            vals = np.array(s["diffs"])
            jit = rng.uniform(-0.08, 0.08, size=len(vals))
            ax2.scatter(
                vals,
                np.full_like(vals, y + off) + jit,
                s=18,
                alpha=0.70,
                color=col,
                marker=mk,
                edgecolors="white",
                linewidths=0.35,
                zorder=3,
            )
            ax2.plot([s["mean_ms"], s["mean_ms"]], [y + off - 0.11, y + off + 0.11], color=OI["black"], lw=2.0, zorder=5)

    # Callout for Localhost HTTP block-0 scheduling outlier (+759.1 ms)
    dyn_lat = next(r for r in summary_rows if r["fault"] == "dependency_latency" and r["source"] == "dynamic_http")
    outlier_val = max(dyn_lat["diffs"])
    add_clean_lateral_callout(
        ax2,
        xy=(outlier_val, y_pos[2] - 0.14),
        xytext=(505, y_pos[0] - 0.15),
        text=f"Localhost block-0\noutlier (+{outlier_val:.1f} ms)",
        color=OI["green"],
        side="left",
        ha="center",
        shrinkB=5.0,
        fontsize=9.0,
    )

    ax2.axvline(0.0, color=OI["slate"], linestyle="--", linewidth=1.0, zorder=2)
    ax2.set_yticks(y_pos)
    ax2.set_yticklabels(["" for _ in FAULTS])
    ax2.set_xlim(-560, 820)
    ax2.set_ylim(-0.55, 3.55)
    ax2.set_xlabel(r"Blockwise paired difference (ms, $B=30$)")
    ax2.set_title("(b) Replicate-Level Dispersion")
    style_axes(ax2, grid="major")
    h1, l1 = ax1.get_legend_handles_labels()
    h_mean = Line2D([0], [0], color=OI["black"], lw=2.0, label="Replicate mean")
    place_top_legend(fig, handles=h1 + [h_mean], labels=l1 + ["Replicate mean"], ncol=4, fontsize=8.5)

    export_figure(
        fig,
        OUT_DIR,
        "fig2",
        overleaf_pdf=PAPER_DIR / "overleaf_package" / "fig2.pdf",
        source_csvs=[DOC_RAW, DYN_RAW, ANA_JSON, PLOT_CSV],
        preset="ieee_journal",
        dpi=600,
        notes="Paired 1111-vs-0000 contrasts across Docker Compose + tc netem, Localhost HTTP, and Analytic 40/120ms reference.",
    )


if __name__ == "__main__":
    main()
