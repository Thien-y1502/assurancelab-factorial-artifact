"""Generate Figure 5: Organic Stage-Wise Breakdown & Dual-Substrate IAM Boundary (V2)."""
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

from q1_figure_kit import OI, apply_style, export_figure, place_panel_top_legend, style_axes

DOC_MEANS = PAPER_DIR / "experiments" / "results" / "docker_compose_arm_means.csv"
DOC_IAM = PAPER_DIR / "experiments" / "results" / "docker_compose_iam_boundary.csv"
DYN_IAM = PAPER_DIR / "experiments" / "results" / "iam_auth_boundary.csv"
PLOT_CSV = OUT_DIR / "plot_data.csv"

SEL_ARMS = ["0000", "1000", "0011", "1111"]
FAULTS = ["payment_outage", "inventory_outage", "dependency_latency", "benign_probe"]
FAULT_LABELS = {
    "payment_outage": "Payment",
    "inventory_outage": "Inventory",
    "dependency_latency": "tc netem",
    "benign_probe": "Benign",
}


def main() -> None:
    apply_style("ieee_journal", base_font=9.5, title_font=10.2, tick_font=9.0, legend_font=8.8)
    import matplotlib.pyplot as plt

    arm_map = {}
    with DOC_MEANS.open(newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            arm_map[(r["fault"], r["arm_code"])] = {
                "det": float(r["mean_det_ms"]),
                "rest": float(r["mean_restore_ms"]),
                "auth": float(r["mean_auth_ms"]),
                "act": float(r["mean_actuation_ms"]),
                "total": float(r["mean_rto_ms"]),
            }

    doc_iam = list(csv.DictReader(DOC_IAM.open(newline="", encoding="utf-8")))
    dyn_iam = list(csv.DictReader(DYN_IAM.open(newline="", encoding="utf-8")))

    plot_rows = []
    for f in FAULTS:
        for a in SEL_ARMS:
            d = arm_map[(f, a)]
            plot_rows.append({
                "panel": "stage_breakdown_docker",
                "fault": f,
                "arm_code": a,
                "det_ms": f"{d['det']:.4f}",
                "rest_ms": f"{d['rest']:.4f}",
                "auth_ms": f"{d['auth']:.4f}",
                "act_ms": f"{d['act']:.4f}",
                "total_ms": f"{d['total']:.4f}",
                "substrate": "docker_compose",
                "iam_flag": "",
                "unauth_block_rate": "",
                "gate_latency_ms": "",
            })
    for sub_name, iam_rows in (("docker_compose", doc_iam), ("dynamic_http", dyn_iam)):
        for ir in iam_rows:
            plot_rows.append({
                "panel": "iam_boundary",
                "fault": "auth_boundary",
                "arm_code": "",
                "det_ms": "",
                "rest_ms": "",
                "auth_ms": "",
                "act_ms": "",
                "total_ms": "",
                "substrate": sub_name,
                "iam_flag": ir["iam_flag"],
                "unauth_block_rate": ir["unauth_block_rate"],
                "gate_latency_ms": ir["mean_gate_latency_ms"],
            })

    with PLOT_CSV.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(plot_rows[0].keys()))
        w.writeheader()
        w.writerows(plot_rows)

    fig, (ax1, ax2) = plt.subplots(
        1, 2, figsize=(7.16, 3.45), gridspec_kw={"width_ratios": [1.38, 1.0]}, constrained_layout=True
    )

    # Panel (a): Stacked Stage Breakdown (Docker Compose + tc netem)
    labels = []
    det_v, rest_v, auth_v, act_v = [], [], [], []
    for f in FAULTS:
        for a in SEL_ARMS:
            labels.append(a)
            d = arm_map[(f, a)]
            det_v.append(d["det"])
            rest_v.append(d["rest"])
            auth_v.append(d["auth"])
            act_v.append(d["act"])

    x = np.arange(len(labels))
    det_v = np.array(det_v)
    rest_v = np.array(rest_v)
    auth_v = np.array(auth_v)
    act_v = np.array(act_v)

    ax1.bar(x, det_v, width=0.66, color=OI["blue"], label=r"Detection ($Y_{\mathrm{det}}$)")
    ax1.bar(x, rest_v, width=0.66, bottom=det_v, color=OI["gold"], label=r"SQLite ($Y_{\mathrm{rest}}$)")
    ax1.bar(x, auth_v, width=0.66, bottom=det_v + rest_v, color=OI["purple"], label=r"HMAC ($Y_{\mathrm{auth}}$)")
    ax1.bar(x, act_v, width=0.66, bottom=det_v + rest_v + auth_v, color=OI["green"], label=r"Restart/retry ($Y_{\mathrm{act}}$)")

    for sep in (3.5, 7.5, 11.5):
        ax1.axvline(sep, color=OI["grey"], linestyle="--", linewidth=0.9)
    for g_idx, f in enumerate(FAULTS):
        ax1.text(g_idx * 4 + 1.5, 835, FAULT_LABELS[f], ha="center", va="bottom", fontsize=9.0, fontweight="bold", color=OI["slate"])

    ax1.text(13.5, 135, "< 3 ms\n(no fault)", ha="center", va="center", fontsize=8.6, color=OI["slate"])
    ax1.set_xticks(x)
    ax1.set_xticklabels(labels, rotation=55, ha="right", fontsize=9.0)
    ax1.set_ylim(0, 910)
    ax1.set_ylabel(r"Mean stage latency (ms, $B=30$)")
    ax1.set_title("(a) Docker Compose Stage Breakdown")
    style_axes(ax1, grid="major")
    place_panel_top_legend(ax1, ncol=2, fontsize=8.5, pad=4.0)

    # Panel (b): Dual-Substrate IAM Authorization Boundary vs Gate Overhead
    x2 = np.arange(2)
    doc_blk = [float(r["unauth_block_rate"]) * 100.0 for r in doc_iam]
    doc_lat = [float(r["mean_gate_latency_ms"]) for r in doc_iam]
    dyn_lat = [float(r["mean_gate_latency_ms"]) for r in dyn_iam]

    b1 = ax2.bar(x2 - 0.22, doc_blk, width=0.22, color=OI["blue"], label="403 block (%)")
    ax2_r = ax2.twinx()
    b2 = ax2_r.bar(x2 + 0.02, doc_lat, width=0.22, color=OI["green"], hatch="//", edgecolor="white", label="Docker (ms)")
    b3 = ax2_r.bar(x2 + 0.26, dyn_lat, width=0.22, color=OI["orange"], hatch="..", edgecolor="white", label="Localhost (ms)")

    for bar, val in zip(b1, doc_blk):
        ax2.text(bar.get_x() + bar.get_width() / 2.0, val + 2.5, f"{val:.0f}%", ha="center", va="bottom", fontsize=9.0, fontweight="bold", color=OI["blue"])
    for bar, val in zip(b2, doc_lat):
        ax2_r.text(bar.get_x() + bar.get_width() / 2.0, val + 0.8, f"{val:.2f}", ha="center", va="bottom", fontsize=9.0, fontweight="bold", color=OI["green"])
    for bar, val in zip(b3, dyn_lat):
        ax2_r.text(bar.get_x() + bar.get_width() / 2.0, val + 0.8, f"{val:.2f}", ha="center", va="bottom", fontsize=9.0, fontweight="bold", color=OI["orange"])

    ax2.set_xticks(x2)
    ax2.set_xticklabels([r"$I = 0$" + "\n(Unauth.)", r"$I = 1$" + "\n(HMAC Gate)"], fontsize=9.0)
    ax2.set_xlim(-0.48, 1.48)
    ax2.set_yticks([0, 20, 40, 60, 80, 100])
    ax2.set_ylim(0, 114)
    ax2_r.set_ylim(0, 34)
    ax2.set_ylabel("Unauthorized block rate (%)", color=OI["blue"])
    ax2_r.set_ylabel("Mean gate latency (ms)", color=OI["orange"])
    ax2.set_title("(b) IAM Security Boundary")
    ax2.spines["top"].set_visible(False)
    ax2_r.spines["top"].set_visible(False)
    ax2.grid(True, axis="y", linestyle=":", alpha=0.45)

    h1, l1 = ax2.get_legend_handles_labels()
    h2, l2 = ax2_r.get_legend_handles_labels()
    place_panel_top_legend(ax2, handles=h1 + h2, labels=l1 + l2, ncol=2, fontsize=8.5, pad=4.0)

    export_figure(
        fig,
        OUT_DIR,
        "fig5",
        overleaf_pdf=PAPER_DIR / "overleaf_package" / "fig5.pdf",
        source_csvs=[DOC_MEANS, DOC_IAM, DYN_IAM, PLOT_CSV],
        preset="ieee_journal",
        dpi=600,
        notes="Stage-wise Docker Compose latency breakdown and dual-substrate IAM HTTP 403 boundary enforcement.",
    )


if __name__ == "__main__":
    main()
