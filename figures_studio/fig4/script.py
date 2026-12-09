"""Generate Figure 4: Walsh-Hadamard Main Effects & Second-Order Interactions (V2)."""
from __future__ import annotations

import csv
import json
import math
import sys
from itertools import combinations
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

DOC_WALSH = PAPER_DIR / "experiments" / "results" / "docker_compose_walsh_effects.csv"
DYN_WALSH = PAPER_DIR / "experiments" / "results" / "dynamic_walsh_effects.csv"
ANA_JSON = PAPER_DIR / "reproducibility" / "frozen_analytic_baseline" / "p2_causal_docker_1920.json"
PLOT_CSV = OUT_DIR / "plot_data.csv"

FACTORS = ("backup", "iam", "health", "runbook")
FACTOR_SHORT = {"backup": "$B$\n(Backup)", "iam": "$I$\n(IAM)", "health": "$H$\n(Health)", "runbook": "$R$\n(Runbook)"}
FAULTS = ("payment_outage", "inventory_outage", "dependency_latency", "benign_probe")
FAULT_LABELS = {
    "payment_outage": "Payment",
    "inventory_outage": "Inventory",
    "dependency_latency": "tc netem / Lat.",
    "benign_probe": "Benign",
}
FAULT_COLORS = {
    "payment_outage": OI["blue"],
    "inventory_outage": OI["orange"],
    "dependency_latency": OI["green"],
    "benign_probe": OI["purple"],
}
FAULT_MARKERS = {"payment_outage": "o", "inventory_outage": "s", "dependency_latency": "^", "benign_probe": "D"}
T_CRIT_29 = 2.04523


def _load_walsh_csv(path: Path) -> dict[tuple[str, str], dict]:
    out = {}
    with path.open(newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            out[(r["fault"], r["term"])] = {
                "order": int(r["order"]),
                "effect_ms": float(r["effect_ms"]),
                "ci_lo_ms": float(r["ci_lo_ms"]),
                "ci_hi_ms": float(r["ci_hi_ms"]),
            }
    return out


def build_plot_data() -> tuple[list[dict], dict]:
    doc_rows = _load_walsh_csv(DOC_WALSH)
    dyn_rows = _load_walsh_csv(DYN_WALSH)

    ana_payload = json.loads(ANA_JSON.read_text(encoding="utf-8"))
    ana_by_fb: dict[str, dict[int, dict[tuple[int, int, int, int], float]]] = {f: {} for f in FAULTS}
    for r in ana_payload["rows"]:
        a = r["arm"]
        arm = (int(a["backup"]), int(a["iam"]), int(a["health"]), int(a["runbook"]))
        ana_by_fb[r["fault"]].setdefault(int(r["replicate"]), {})[arm] = float(r["rto_seconds"]) * 1000.0

    ana_rows = {}
    for f in FAULTS:
        for order in (1, 2):
            for subset in combinations(range(4), order):
                term = " x ".join(FACTORS[i] for i in subset)
                vals = []
                for b in sorted(ana_by_fb[f]):
                    s = 0.0
                    for arm, y in ana_by_fb[f][b].items():
                        x = [2 * bit - 1 for bit in arm]
                        prod = 1
                        for idx in subset:
                            prod *= x[idx]
                        s += y * prod
                    beta = s / 16.0
                    vals.append((2.0 if order == 1 else 4.0) * beta)
                m = mean(vals)
                sd = (sum((v - m) ** 2 for v in vals) / max(len(vals) - 1, 1)) ** 0.5
                half = T_CRIT_29 * sd / math.sqrt(len(vals))
                ana_rows[(f, term)] = {"order": order, "effect_ms": m, "ci_lo_ms": m - half, "ci_hi_ms": m + half}

    terms_1 = list(FACTORS)
    terms_2 = ["health x runbook", "backup x runbook", "backup x health", "iam x runbook", "iam x health", "backup x iam"]
    plot_rows = []
    for f in FAULTS:
        for t in terms_1 + terms_2:
            dc = doc_rows[(f, t)]
            dy = dyn_rows[(f, t)]
            an = ana_rows[(f, t)]
            plot_rows.append({
                "fault": f,
                "order": dc["order"],
                "term": t,
                "docker_effect_ms": f"{dc['effect_ms']:.4f}",
                "docker_ci_lo_ms": f"{dc['ci_lo_ms']:.4f}",
                "docker_ci_hi_ms": f"{dc['ci_hi_ms']:.4f}",
                "dyn_effect_ms": f"{dy['effect_ms']:.4f}",
                "dyn_ci_lo_ms": f"{dy['ci_lo_ms']:.4f}",
                "dyn_ci_hi_ms": f"{dy['ci_hi_ms']:.4f}",
                "ana_effect_ms": f"{an['effect_ms']:.4f}",
                "ana_ci_lo_ms": f"{an['ci_lo_ms']:.4f}",
                "ana_ci_hi_ms": f"{an['ci_hi_ms']:.4f}",
            })
    with PLOT_CSV.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(plot_rows[0].keys()))
        w.writeheader()
        w.writerows(plot_rows)
    return plot_rows, {"doc": doc_rows, "dyn": dyn_rows, "ana": ana_rows, "terms_1": terms_1, "terms_2": terms_2}


def main() -> None:
    apply_style("ieee_journal", base_font=9.5, title_font=10.2, tick_font=9.0, legend_font=8.8)
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D

    _, ctx = build_plot_data()
    doc_rows, ana_rows = ctx["doc"], ctx["ana"]
    terms_1, terms_2 = ctx["terms_1"], ctx["terms_2"]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(7.16, 3.45), constrained_layout=True)
    offsets = [-0.24, -0.08, 0.08, 0.24]

    # Panel (a): Main Effects (Docker Compose solid markers vs Analytic hollow markers)
    x1 = np.arange(len(terms_1))
    for f_idx, f in enumerate(FAULTS):
        off = offsets[f_idx]
        xs = x1 + off
        ys = [doc_rows[(f, t)]["effect_ms"] for t in terms_1]
        y_lo = [doc_rows[(f, t)]["effect_ms"] - doc_rows[(f, t)]["ci_lo_ms"] for t in terms_1]
        y_hi = [doc_rows[(f, t)]["ci_hi_ms"] - doc_rows[(f, t)]["effect_ms"] for t in terms_1]
        ax1.errorbar(
            xs,
            ys,
            yerr=[y_lo, y_hi],
            fmt=FAULT_MARKERS[f],
            color=FAULT_COLORS[f],
            ecolor=FAULT_COLORS[f],
            elinewidth=1.35,
            capsize=2.8,
            markersize=5.2,
            label=FAULT_LABELS[f],
        )
        ays = [ana_rows[(f, t)]["effect_ms"] for t in terms_1]
        ax1.scatter(
            xs + 0.03,
            ays,
            marker=FAULT_MARKERS[f],
            facecolors="none",
            edgecolors=FAULT_COLORS[f],
            linewidths=1.15,
            s=30,
            zorder=3,
        )

    ax1.axhline(0.0, color=OI["slate"], linestyle="--", linewidth=1.0)
    ax1.set_xticks(x1)
    ax1.set_xticklabels([FACTOR_SHORT[t] for t in terms_1], fontsize=9.0)
    ax1.set_ylim(-152, 26)
    ax1.set_ylabel(r"Main effect $2\beta_{\{j\},f}$ (ms, 95% CI)")
    ax1.set_title("(a) Walsh Main Effects (Docker vs. Analytic)")
    style_axes(ax1, grid="major")

    # Panel (b): Second-Order Interactions (Docker Compose solid vs Analytic open)
    x2 = np.arange(len(terms_2))
    term2_labels = [
        r"$H{\times}R$",
        r"$B{\times}R$",
        r"$B{\times}H$",
        r"$I{\times}R$",
        r"$I{\times}H$",
        r"$B{\times}I$",
    ]
    for f_idx, f in enumerate(FAULTS):
        off = offsets[f_idx]
        xs = x2 + off
        ys = [doc_rows[(f, t)]["effect_ms"] for t in terms_2]
        y_lo = [doc_rows[(f, t)]["effect_ms"] - doc_rows[(f, t)]["ci_lo_ms"] for t in terms_2]
        y_hi = [doc_rows[(f, t)]["ci_hi_ms"] - doc_rows[(f, t)]["effect_ms"] for t in terms_2]
        ax2.errorbar(
            xs,
            ys,
            yerr=[y_lo, y_hi],
            fmt=FAULT_MARKERS[f],
            color=FAULT_COLORS[f],
            ecolor=FAULT_COLORS[f],
            elinewidth=1.35,
            capsize=2.8,
            markersize=5.0,
        )
        ays = [ana_rows[(f, t)]["effect_ms"] for t in terms_2]
        ax2.scatter(
            xs + 0.03,
            ays,
            marker=FAULT_MARKERS[f],
            facecolors="none",
            edgecolors=FAULT_COLORS[f],
            linewidths=1.15,
            s=30,
            zorder=3,
        )

    add_clean_lateral_callout(
        ax2,
        xy=(0 - 0.05, ana_rows[("inventory_outage", "health x runbook")]["effect_ms"]),
        xytext=(2.45, 72.0),
        text="Analytic Boolean\n" + r"saturation ($+80.8$ ms)",
        color=OI["orange"],
        side="right",
        ha="center",
        shrinkB=5.0,
        fontsize=9.0,
    )
    add_clean_lateral_callout(
        ax2,
        xy=(3 - 0.24, doc_rows[("payment_outage", "iam x runbook")]["effect_ms"]),
        xytext=(2.05, -52.0),
        text="Docker concurrency\n" + r"($I{\times}R = -21.0$ ms)",
        color=OI["blue"],
        side="left",
        ha="center",
        shrinkB=5.0,
        fontsize=9.0,
    )

    ax2.axhline(0.0, color=OI["slate"], linestyle="--", linewidth=1.0)
    ax2.set_xticks(x2)
    ax2.set_xticklabels(term2_labels, fontsize=9.0)
    ax2.set_ylim(-68, 96)
    ax2.set_ylabel(r"Interaction $4\beta_{\{j,k\},f}$ (ms, 95% CI)")
    ax2.set_title("(b) Second-Order Interactions")
    style_axes(ax2, grid="major")
    h1, l1 = ax1.get_legend_handles_labels()
    h_open = Line2D([0], [0], marker="o", color="none", markerfacecolor="none", markeredgecolor=OI["slate"], markeredgewidth=1.2, markersize=5.6, label="Analytic 40/120 ms (open)")
    place_top_legend(fig, handles=h1 + [h_open], labels=l1 + ["Analytic 40/120 ms (open)"], ncol=5, fontsize=8.5)

    export_figure(
        fig,
        OUT_DIR,
        "fig4",
        overleaf_pdf=PAPER_DIR / "overleaf_package" / "fig4.pdf",
        source_csvs=[DOC_WALSH, DYN_WALSH, ANA_JSON, PLOT_CSV],
        preset="ieee_journal",
        dpi=600,
        notes="Walsh-Hadamard main effects and 2nd-order interactions in Docker Compose + tc netem vs Analytic 40/120ms reference.",
    )


if __name__ == "__main__":
    main()
