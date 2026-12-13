#!/usr/bin/env python3
"""Generate Figure 1: Non-Circular Microservice Fault-Injection & Walsh-Hadamard Architecture with Domain Glyphs."""
import sys
from pathlib import Path

import numpy as np
import matplotlib.pyplot as plt
from matplotlib.patches import Circle, Ellipse, FancyArrowPatch, FancyBboxPatch, Polygon, Rectangle

OUT = Path(__file__).resolve().parent
PAPER_DIR = OUT.parents[1]
OVERLEAF_PDF = PAPER_DIR / "overleaf_package" / "fig1.pdf"

for cand in (OUT.parent, PAPER_DIR.parent / "_SHARED_Q1_STUDIO_V2"):
    if (cand / "q1_figure_kit.py").is_file():
        sys.path.insert(0, str(cand))
        break
import q1_figure_kit as qk

qk.apply_style(preset="ieee_journal", base_font=9.5, title_font=10.5, tick_font=9.0, legend_font=9.0)
OI = qk.OI


def rbox(ax, x, y, w, h, fc="white", ec=OI["slate"], lw=1.05, r=0.09, ls="-", zorder=2, alpha=1.0):
    p = FancyBboxPatch(
        (x, y), w, h, boxstyle=f"round,pad=0.0,rounding_size={r}",
        facecolor=fc, edgecolor=ec, linewidth=lw, linestyle=ls, zorder=zorder, alpha=alpha,
    )
    ax.add_patch(p)
    return p


def ortho_arrow(ax, pts, color=OI["slate"], lw=1.30, ls="-", arrow=True, zorder=6):
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    if len(pts) > 2:
        ax.plot(xs[:-1], ys[:-1], color=color, lw=lw, ls=ls, solid_capstyle="round", solid_joinstyle="round", zorder=zorder)
    if arrow:
        arr = FancyArrowPatch(
            pts[-2], pts[-1], arrowstyle="-|>,head_length=5.0,head_width=2.9",
            color=color, lw=lw, linestyle=ls, shrinkA=0, shrinkB=0, mutation_scale=1.0, zorder=zorder + 0.2,
        )
        ax.add_patch(arr)
    else:
        ax.plot(xs[-2:], ys[-2:], color=color, lw=lw, ls=ls, solid_capstyle="round", zorder=zorder)


def draw_db_cylinder(ax, cx, cy, w=0.38, h=0.44, fc=OI["blue_bg"], ec=OI["blue"], zorder=5):
    eh = h * 0.26
    ax.add_patch(Rectangle((cx - w / 2, cy - h / 2 + eh / 2), w, h - eh, fc=fc, ec="none", zorder=zorder))
    ax.add_patch(Ellipse((cx, cy - h / 2 + eh / 2), w, eh, fc=fc, ec=ec, lw=0.95, zorder=zorder + 0.1))
    ax.plot([cx - w / 2, cx - w / 2], [cy - h / 2 + eh / 2, cy + h / 2 - eh / 2], color=ec, lw=0.95, zorder=zorder + 0.2)
    ax.plot([cx + w / 2, cx + w / 2], [cy - h / 2 + eh / 2, cy + h / 2 - eh / 2], color=ec, lw=0.95, zorder=zorder + 0.2)
    ax.add_patch(Ellipse((cx, cy + h / 2 - eh / 2), w, eh, fc="#DBEAFE", ec=ec, lw=0.95, zorder=zorder + 0.3))


def draw_shield_check(ax, cx, cy, s=0.16, fc=OI["gold_bg"], ec=OI["gold"], zorder=5):
    pts = [
        (cx, cy + s * 0.92), (cx + s * 0.78, cy + s * 0.56), (cx + s * 0.72, cy - s * 0.12),
        (cx, cy - s * 0.90), (cx - s * 0.72, cy - s * 0.12), (cx - s * 0.78, cy + s * 0.56),
    ]
    ax.add_patch(Polygon(pts, closed=True, fc=fc, ec=ec, lw=1.05, zorder=zorder))
    ax.plot(
        [cx - s * 0.26, cx - s * 0.04, cx + s * 0.32],
        [cy - s * 0.02, cy - s * 0.22, cy + s * 0.22],
        color=ec, lw=1.45, solid_capstyle="round", solid_joinstyle="round", zorder=zorder + 0.2,
    )


fig, ax = plt.subplots(figsize=(8.8, 5.75))
ax.set_xlim(0, 8.8)
ax.set_ylim(0, 5.75)
ax.axis("off")

# =====================================================================
# LAYER 1 (TOP): Live 5-Container Microservice & Fault-Injection Substrate
# =====================================================================
rbox(ax, 0.10, 3.16, 8.60, 2.48, fc=OI["blue_bg"], ec=OI["blue"], lw=1.20, ls="--", r=0.12, zorder=1, alpha=0.55)
ax.text(0.24, 5.44, "Layer 1: Live 5-Container Docker Compose (10.235.35.0/24) + tc netem & Localhost HTTP",
        ha="left", va="center", fontsize=9.8, fontweight="bold", color=OI["blue"], zorder=4)

# Card 1A: Fault-Injection Wave
rbox(ax, 0.22, 3.30, 2.18, 1.94, fc="white", ec=OI["orange"], lw=1.10, r=0.09, zorder=3)
ax.text(1.31, 5.05, r"Fault Regimes ($f$)", ha="center", va="center", fontsize=9.2, fontweight="bold", color=OI["orange"], zorder=5)
# Mini fault-injection wave glyph (step spike + tc netem jitter)
wx, wy, ww, wh = 0.36, 4.26, 1.90, 0.58
rbox(ax, wx, wy, ww, wh, fc=OI["orange_bg"], ec=OI["orange"], lw=0.85, r=0.05, zorder=4)
tt = np.linspace(0, 1, 70)
sig = np.where((tt > 0.22) & (tt < 0.42), 0.50, 0.12 + 0.14 * np.sin(18 * tt) * (tt > 0.52))
ax.plot(wx + 0.07 + tt * (ww - 0.14), wy + 0.05 + sig * (wh - 0.14), color=OI["orange"], lw=1.40, zorder=5)
ax.text(wx + 0.62, wy + wh - 0.12, "SIGKILL", fontsize=7.8, color=OI["orange"], fontweight="bold", ha="center", va="center", zorder=5.5)
ax.text(wx + 1.48, wy + wh - 0.12, "netem", fontsize=7.8, color=OI["slate"], fontweight="bold", ha="center", va="center", zorder=5.5)
ax.text(1.31, 4.02, r"$f_P, f_I$: SIGKILL + DB corrupt", ha="center", va="center", fontsize=8.3, color=OI["black"], zorder=5)
ax.text(1.31, 3.74, r"$f_L$: tc netem ($22\pm 6$ ms)", ha="center", va="center", fontsize=8.3, color=OI["slate"], zorder=5)
ax.text(1.31, 3.47, r"$f_0$: Benign probe (no fault)", ha="center", va="center", fontsize=8.3, color=OI["green"], zorder=5)

# Card 1B: 5-Container Microservice Topology Glyph
rbox(ax, 2.60, 3.30, 3.24, 1.94, fc="white", ec=OI["blue"], lw=1.10, r=0.09, zorder=3)
ax.text(4.22, 5.05, "5-Container Bridge (10.235.35.0/24)", ha="center", va="center", fontsize=9.1, fontweight="bold", color=OI["blue"], zorder=5)

# 5 authentic container nodes + DB volume cylinder
rbox(ax, 2.72, 4.18, 0.90, 0.58, fc=OI["blue_bg"], ec=OI["blue"], lw=0.95, r=0.05, zorder=5)
ax.text(3.17, 4.56, "Gateway", ha="center", va="center", fontsize=8.4, fontweight="bold", color=OI["blue"], zorder=6)
ax.text(3.17, 4.32, "18 ms SLO", ha="center", va="center", fontsize=7.8, color=OI["slate"], zorder=6)

rbox(ax, 3.84, 4.44, 0.92, 0.42, fc=OI["slate_bg"], ec=OI["slate"], lw=0.90, r=0.05, zorder=5)
ax.text(4.30, 4.65, "Payment", ha="center", va="center", fontsize=8.4, fontweight="bold", color=OI["black"], zorder=6)

rbox(ax, 3.84, 3.90, 0.92, 0.42, fc=OI["slate_bg"], ec=OI["slate"], lw=0.90, r=0.05, zorder=5)
ax.text(4.30, 4.11, "Inventory", ha="center", va="center", fontsize=8.4, fontweight="bold", color=OI["black"], zorder=6)

rbox(ax, 2.72, 3.44, 1.32, 0.42, fc=OI["gold_bg"], ec=OI["gold"], lw=0.90, r=0.05, zorder=5)
draw_shield_check(ax, 2.91, 3.65, s=0.14, fc=OI["gold_bg"], ec=OI["gold"], zorder=6)
ax.text(3.52, 3.65, "Auth HMAC", ha="center", va="center", fontsize=8.1, fontweight="bold", color=OI["gold"], zorder=6)

rbox(ax, 4.94, 4.44, 0.78, 0.42, fc=OI["purple_bg"], ec=OI["purple"], lw=0.90, r=0.05, zorder=5)
ax.text(5.33, 4.65, "Runner", ha="center", va="center", fontsize=8.3, fontweight="bold", color=OI["purple"], zorder=6)

draw_db_cylinder(ax, 5.33, 4.02, w=0.38, h=0.40, fc=OI["green_bg"], ec=OI["green"], zorder=5)
ax.text(4.92, 3.53, "service_state:/data (8k)", ha="center", va="center", fontsize=7.9, color=OI["green"], fontweight="bold", zorder=6)

# Orthogonal links between containers
ortho_arrow(ax, [(3.62, 4.56), (3.73, 4.56), (3.73, 4.65), (3.84, 4.65)], color=OI["blue"], lw=1.05)
ortho_arrow(ax, [(3.62, 4.34), (3.73, 4.34), (3.73, 4.11), (3.84, 4.11)], color=OI["blue"], lw=1.05)
ortho_arrow(ax, [(4.76, 4.65), (4.94, 4.65)], color=OI["purple"], lw=1.05)
ortho_arrow(ax, [(4.76, 4.11), (5.12, 4.11)], color=OI["green"], lw=1.05)

# Card 1C: Control Actuators (B,I,H,R) & Stage Telemetry
rbox(ax, 6.04, 3.30, 2.54, 1.94, fc="white", ec=OI["gold"], lw=1.10, r=0.09, zorder=3)
ax.text(7.31, 5.05, r"Actuators $(B,I,H,R)$ & Telemetry", ha="center", va="center", fontsize=9.1, fontweight="bold", color=OI["gold"], zorder=5)
acts = [
    (6.16, 4.52, "B", "Snapshot", OI["blue"]),
    (7.36, 4.52, "I", "HTTP 403", OI["gold"]),
    (6.16, 4.10, "H", "4ms/1-st", OI["green"]),
    (7.36, 4.10, "R", "Concurrent", OI["purple"]),
]
for ax0, ay0, key, val, col in acts:
    rbox(ax, ax0, ay0, 1.12, 0.32, fc=OI["slate_bg"], ec=col, lw=0.88, r=0.05, zorder=5)
    ax.text(ax0 + 0.14, ay0 + 0.16, key, ha="center", va="center", fontsize=8.3, fontweight="bold", color=col, zorder=6)
    ax.text(ax0 + 0.67, ay0 + 0.16, val, ha="center", va="center", fontsize=8.0, color=OI["black"], zorder=6)

# Stage stacked bar glyph
rbox(ax, 6.16, 3.68, 0.62, 0.28, fc=OI["blue_bg"], ec=OI["blue"], lw=0.85, r=0.03, zorder=5)
rbox(ax, 6.82, 3.68, 0.90, 0.28, fc=OI["green_bg"], ec=OI["green"], lw=0.85, r=0.03, zorder=5)
rbox(ax, 7.76, 3.68, 0.72, 0.28, fc=OI["purple_bg"], ec=OI["purple"], lw=0.85, r=0.03, zorder=5)
ax.text(6.47, 3.82, r"$Y_{\mathrm{det}}$", ha="center", va="center", fontsize=8.3, color=OI["blue"], fontweight="bold", zorder=6)
ax.text(7.27, 3.82, r"$Y_{\mathrm{rest}}$", ha="center", va="center", fontsize=8.3, color=OI["green"], fontweight="bold", zorder=6)
ax.text(8.12, 3.82, r"$Y_{\mathrm{act}}$", ha="center", va="center", fontsize=8.3, color=OI["purple"], fontweight="bold", zorder=6)
ax.text(7.31, 3.46, r"Elapsed $Y_{bf}(a)$ & auth $U_{\mathrm{block}}(I)$", ha="center", va="center", fontsize=8.3, color=OI["slate"], zorder=5)

# =====================================================================
# OBSERVABLE TELEMETRY BOUNDARY (MID)
# =====================================================================
mid_y = 2.54
ax.plot([0.10, 8.70], [mid_y, mid_y], color=OI["orange"], lw=1.20, ls="--", zorder=2)
# Shifted cleanly right of the downward inter-layer arrow at x=0.96 so arrow NEVER cuts through banner borders
rbox(ax, 1.48, mid_y - 0.17, 7.04, 0.34, fc="white", ec=OI["orange"], lw=0.90, r=0.07, zorder=4)
ax.text(5.00, mid_y, "Observable Telemetry Boundary (Stage Latencies + HTTP 403 Rate; Zero Circular Sleeps)",
        ha="center", va="center", fontsize=8.6, fontweight="bold", color=OI["orange"], zorder=5)

# =====================================================================
# LAYER 2 (BOTTOM): Walsh-Hadamard Causal Attribution & Falsification
# =====================================================================
rbox(ax, 0.10, 0.10, 8.60, 2.12, fc=OI["green_bg"], ec=OI["green"], lw=1.20, ls="--", r=0.12, zorder=1, alpha=0.50)
ax.text(0.24, 0.28, "Layer 2: Walsh\u2013Hadamard Mechanism Attribution & Falsification Boundary",
        ha="left", va="center", fontsize=9.8, fontweight="bold", color=OI["green"], zorder=4)

# Card 2A: Matched Factorial Design
rbox(ax, 0.22, 0.50, 2.04, 1.56, fc="white", ec=OI["blue"], lw=1.10, r=0.09, zorder=3)
ax.text(1.24, 1.87, "Matched Factorial Design", ha="center", va="center", fontsize=9.1, fontweight="bold", color=OI["blue"], zorder=5)
ax.text(1.24, 1.48, r"$B=30$ blocks / fault", ha="center", va="center", fontsize=8.6, color=OI["black"], zorder=5)
ax.text(1.24, 1.14, r"$N=1{,}920$ rows / substrate", ha="center", va="center", fontsize=8.4, color=OI["slate"], zorder=5)
ax.text(1.24, 0.78, r"Shuffled arm order $\pi_{bf}$", ha="center", va="center", fontsize=8.5, color=OI["blue"], fontweight="bold", zorder=5)

# Card 2B: Walsh-Hadamard Matrix Glyph
rbox(ax, 2.46, 0.50, 3.04, 1.56, fc="white", ec=OI["purple"], lw=1.15, r=0.09, zorder=3)
ax.text(3.98, 1.87, "Walsh\u2013Hadamard Estimator ($H_4$)", ha="center", va="center", fontsize=9.1, fontweight="bold", color=OI["purple"], zorder=5)
# Authentic 4x4 Walsh-Hadamard +/-1 sign matrix glyph on left
H4 = np.array([[1, 1, 1, 1], [1, -1, 1, -1], [1, 1, -1, -1], [1, -1, -1, 1]])
mx0, my0, cell = 2.58, 0.68, 0.24
for r_i in range(4):
    for c_i in range(4):
        val = H4[r_i, c_i]
        cfc = OI["blue"] if val > 0 else OI["orange_bg"]
        tc = "white" if val > 0 else OI["orange"]
        rbox(ax, mx0 + c_i * cell, my0 + (3 - r_i) * cell, cell - 0.025, cell - 0.025, fc=cfc, ec="white", lw=0.4, r=0.02, zorder=5)
        ax.text(mx0 + c_i * cell + (cell - 0.025) / 2, my0 + (3 - r_i) * cell + (cell - 0.025) / 2,
                "+" if val > 0 else "\u2212", ha="center", va="center", fontsize=8.4, fontweight="bold", color=tc, zorder=6)
ax.text(4.52, 1.50, r"$\bar{Y}_f(a) = \sum_S\,\beta_{S,f}\,\prod_{j\in S} x_j$", ha="center", va="center", fontsize=8.7, color=OI["black"], zorder=5)
ax.text(4.52, 1.12, "Interaction parity (Prop. 1\u20133)", ha="center", va="center", fontsize=8.4, color=OI["purple"], zorder=5)
ax.text(4.52, 0.78, "Student, bootstrap, sign-flip", ha="center", va="center", fontsize=8.3, color=OI["slate"], zorder=5)

# Card 2C: Boundary, Falsification & Validity Scope
rbox(ax, 5.70, 0.50, 2.88, 1.56, fc="white", ec=OI["green"], lw=1.10, r=0.09, zorder=3)
ax.text(7.14, 1.87, "Falsification & Validity Gates", ha="center", va="center", fontsize=9.1, fontweight="bold", color=OI["green"], zorder=5)
gates = [
    (5.82, 1.38, r"$f_0$ control: $+0.14$ ms ($p=0.4619$)", OI["green_bg"], OI["green"]),
    (5.82, 0.99, r"IAM $I=1$: $30/30$ HTTP 403 ($2.28$ ms)", OI["gold_bg"], OI["gold"]),
    (5.82, 0.60, r"Non-pooled; $\tau_f^{\mathrm{enterprise}}$ unestimated", OI["slate_bg"], OI["slate"]),
]
for gx0, gy0, glbl, gfc, gec in gates:
    rbox(ax, gx0, gy0, 2.64, 0.31, fc=gfc, ec=gec, lw=0.88, r=0.05, zorder=5)
    ax.text(gx0 + 1.32, gy0 + 0.155, glbl, ha="center", va="center", fontsize=8.2, fontweight="bold", color=gec, zorder=6)

# =====================================================================
# STRICT ORTHOGONAL ROUTING ARROWS
# =====================================================================
ortho_arrow(ax, [(2.40, 4.27), (2.60, 4.27)], color=OI["orange"], lw=1.35)
ortho_arrow(ax, [(5.84, 4.27), (6.04, 4.27)], color=OI["blue"], lw=1.35)

ortho_arrow(ax, [(2.26, 1.28), (2.46, 1.28)], color=OI["purple"], lw=1.35)
ortho_arrow(ax, [(5.50, 1.28), (5.70, 1.28)], color=OI["green"], lw=1.35)

# Layer 1 telemetry down through clean orthogonal bus around left edge of orange banner to Layer 2 Design
ortho_arrow(ax, [(7.31, 3.30), (7.31, 2.94), (0.96, 2.94), (0.96, 2.06)], color=OI["slate"], lw=1.35)
ax.text(4.18, 2.94, r"Block telemetry $(Y_{bf}, C_{bf}, U_{\mathrm{block}})$", ha="center", va="center",
        fontsize=8.5, fontweight="bold", color=OI["slate"], bbox=dict(fc="white", ec="none", pad=2.0), zorder=7)

qk.export_figure(
    fig, OUT, "fig1", overleaf_pdf=OVERLEAF_PDF, source_csvs=[],
    preset="ieee_journal", dpi=300,
    notes="V5 Collision-free Graphic-Rich Domain-Glyph Matched Factorial 5-Container & Walsh-Hadamard Architecture (PrMed >= 8.4 pt).",
)
print("Generated V5 05_J35 fig1")
