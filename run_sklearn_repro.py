#!/usr/bin/env python3
"""Lightweight CPU reproducibility & verification script for Paper #19:
Non-Circular Matched Factorial Evaluation of Cyber-Resilience Controls.

Runs offline on CPU in < 15 seconds using ONLY numpy, scipy, scikit-learn,
and matplotlib (NO PyTorch, NO Docker daemon required).

Verifies:
  1. Exact row counts, clean recovery (1,920/1,920), volume persistence
     (1,920/1,920), and HTTP 403 IAM authorization blocking (30/30).
  2. Recomputed paired full-vs-empty (1111 vs 0000) RTO contrasts, Student
     95% CIs, and 20,000-draw Rademacher sign-flip p-values across all 4
     fault regimes on both Docker Compose (+ tc netem) and Localhost HTTP.
  3. Exact 2^4 Walsh-Hadamard main/interaction contrasts cross-checked
     against sklearn.linear_model.LinearRegression on the orthogonal design
     matrix (zero-discrepancy parity) and Proposition 2 odd-order parity.
  4. Analytic 40/120 ms reference Boolean saturation (+41.44 to +80.75 ms)
     and null IAM direction contrasted against live non-circular substrates.
  5. Crisp verification plots saved into outputs_cpu/.
"""
from __future__ import annotations

import csv
import itertools
import json
import math
import time
from pathlib import Path
from typing import Dict, List, Tuple

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from scipy import stats
from sklearn.linear_model import LinearRegression

ROOT = Path(__file__).resolve().parent
RES_DIR = ROOT / "experiments" / "results"
ANALYTIC_DIR = ROOT / "reproducibility" / "frozen_analytic_baseline"
OUT_DIR = ROOT / "outputs_cpu"
OUT_DIR.mkdir(parents=True, exist_ok=True)

FAULTS = ("payment_outage", "inventory_outage", "dependency_latency", "benign_probe")
FAULT_LABELS = {
    "payment_outage": "Payment Outage\n(SIGKILL + corrupt)",
    "inventory_outage": "Inventory Outage\n(SIGKILL + corrupt)",
    "dependency_latency": "Dependency Latency\n(tc netem / join)",
    "benign_probe": "Benign Control\n(no fault)",
}
FACTORS = ("backup", "iam", "health", "runbook")


def require_file(path: Path) -> Path:
    if not path.is_file():
        raise FileNotFoundError(f"Required archived file missing: {path}")
    return path


def load_csv_strict(path: Path, required_cols: Tuple[str, ...]) -> List[Dict[str, str]]:
    require_file(path)
    with path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        if reader.fieldnames is None:
            raise ValueError(f"Empty CSV header in {path}")
        missing = [c for c in required_cols if c not in reader.fieldnames]
        if missing:
            raise KeyError(f"Missing columns {missing} in {path}")
        rows = list(reader)
    if not rows:
        raise ValueError(f"Zero data rows in {path}")
    return rows


def build_walsh_subsets() -> List[Tuple[int, ...]]:
    subsets: List[Tuple[int, ...]] = [()]
    for order in range(1, 5):
        subsets.extend(itertools.combinations(range(4), order))
    return subsets


def subset_name(subset: Tuple[int, ...]) -> str:
    if not subset:
        return "Intercept"
    return " x ".join(FACTORS[i] for i in subset)


def effect_multiplier(order: int) -> float:
    if order == 1:
        return 2.0
    if order == 2:
        return 4.0
    return 1.0


def build_walsh_design_matrix(arms_bits: np.ndarray, subsets: List[Tuple[int, ...]]) -> np.ndarray:
    """Build exact 16x16 orthogonal Walsh-Hadamard basis matrix in {-1, +1}."""
    signs = 2.0 * arms_bits - 1.0  # shape (N, 4)
    cols = []
    for subset in subsets:
        if not subset:
            cols.append(np.ones(signs.shape[0], dtype=np.float64))
        else:
            cols.append(np.prod(signs[:, list(subset)], axis=1))
    return np.column_stack(cols)


def sign_flip_p_value(diffs: np.ndarray, n_draws: int = 20000, seed: int = 20261208) -> float:
    rng = np.random.default_rng(seed)
    obs = abs(float(np.mean(diffs)))
    signs = rng.choice(np.array([-1.0, 1.0]), size=(n_draws, diffs.size))
    perm_means = np.abs((signs @ diffs) / float(diffs.size))
    return float((1 + int(np.sum(perm_means >= obs - 1e-15))) / (n_draws + 1))


def analyze_substrate(
    raw_csv: Path,
    archived_paired_csv: Path,
    archived_walsh_csv: Path,
    iam_csv: Path,
    label: str,
    check_volume: bool = False,
) -> Dict:
    raw_cols = (
        "replicate", "fault", "arm_code", "backup", "iam", "health", "runbook",
        "detection_s", "restore_s", "actuation_s", "total_rto_s", "clean_recovery",
    )
    if check_volume:
        raw_cols = raw_cols + ("volume_persisted",)
    rows = load_csv_strict(raw_csv, raw_cols)
    if len(rows) != 1920:
        raise AssertionError(f"{label}: expected 1920 rows, found {len(rows)}")

    clean_true = sum(1 for r in rows if r["clean_recovery"].strip().lower() == "true")
    vol_true = sum(1 for r in rows if r["volume_persisted"].strip().lower() == "true") if check_volume else None

    # Load archived reference tables for fail-closed parity checks
    arch_paired = {
        r["fault"]: r
        for r in load_csv_strict(
            archived_paired_csv,
            ("fault", "paired_n", "paired_diff_ms", "paired_sd_ms", "student_ci_lo_ms", "student_ci_hi_ms", "sign_flip_p"),
        )
    }
    arch_walsh = {
        (r["fault"], r["term"]): r
        for r in load_csv_strict(
            archived_walsh_csv,
            ("fault", "order", "term", "beta_ms", "effect_ms", "sd_ms", "ci_lo_ms", "ci_hi_ms"),
        )
    }
    iam_rows = load_csv_strict(
        iam_csv, ("iam_flag", "probes", "unauth_blocked_count", "unauth_block_rate", "mean_gate_latency_ms")
    )
    iam_by_flag = {int(r["iam_flag"]): r for r in iam_rows}
    if int(iam_by_flag[1]["unauth_blocked_count"]) != 30 or int(iam_by_flag[0]["unauth_blocked_count"]) != 0:
        raise AssertionError(f"{label}: unexpected IAM 403 audit counts: {iam_by_flag}")

    subsets = build_walsh_subsets()
    t_crit = float(stats.t.ppf(0.975, df=29))

    paired_out: Dict[str, Dict] = {}
    walsh_out: Dict[str, Dict[str, Dict]] = {}
    max_paired_diff_err = 0.0
    max_ci_err = 0.0
    max_walsh_beta_err = 0.0
    max_sklearn_parity_err = 0.0
    max_prop2_parity_err = 0.0

    for fault in FAULTS:
        f_rows = [r for r in rows if r["fault"] == fault]
        if len(f_rows) != 480:
            raise AssertionError(f"{label}/{fault}: expected 480 rows, got {len(f_rows)}")

        # Organize by replicate block b in 0..29 and 16 binary arms
        blocks: Dict[int, Dict[Tuple[int, int, int, int], float]] = {}
        for r in f_rows:
            b = int(r["replicate"])
            arm = (int(r["backup"]), int(r["iam"]), int(r["health"]), int(r["runbook"]))
            rto_ms = float(r["total_rto_s"]) * 1000.0
            blocks.setdefault(b, {})[arm] = rto_ms

        if len(blocks) != 30:
            raise AssertionError(f"{label}/{fault}: expected 30 blocks, got {len(blocks)}")

        arm_order = list(itertools.product((0, 1), repeat=4))
        arms_bits = np.array(arm_order, dtype=np.float64)  # (16, 4)
        X_16 = build_walsh_design_matrix(arms_bits, subsets)  # (16, 16)
        # Verify exact orthogonality X^T X = 16 I
        ortho_err = float(np.max(np.abs(X_16.T @ X_16 - 16.0 * np.eye(16))))
        if ortho_err > 1e-12:
            raise AssertionError(f"Walsh design orthogonality broken: {ortho_err}")

        # Block-level matrix Y_mat shape (30, 16)
        Y_mat = np.zeros((30, 16), dtype=np.float64)
        for bi, b in enumerate(sorted(blocks.keys())):
            if len(blocks[b]) != 16:
                raise AssertionError(f"{label}/{fault}/block {b}: incomplete 16 arms")
            for ai, arm in enumerate(arm_order):
                Y_mat[bi, ai] = blocks[b][arm]

        # 1) Paired full (1111) vs empty (0000) contrast
        idx_empty = arm_order.index((0, 0, 0, 0))
        idx_full = arm_order.index((1, 1, 1, 1))
        diffs = Y_mat[:, idx_full] - Y_mat[:, idx_empty]
        mean_diff = float(np.mean(diffs))
        sd_diff = float(np.std(diffs, ddof=1))
        se_diff = sd_diff / math.sqrt(30.0)
        ci_lo = mean_diff - t_crit * se_diff
        ci_hi = mean_diff + t_crit * se_diff
        p_sf = sign_flip_p_value(diffs, n_draws=20000, seed=20261208)

        # Fail-closed check against archived paired CSV
        ap = arch_paired[fault]
        max_paired_diff_err = max(max_paired_diff_err, abs(mean_diff - float(ap["paired_diff_ms"])))
        max_ci_err = max(
            max_ci_err,
            abs(ci_lo - float(ap["student_ci_lo_ms"])),
            abs(ci_hi - float(ap["student_ci_hi_ms"])),
        )
        paired_out[fault] = {
            "paired_n": 30,
            "empty_mean_ms": float(np.mean(Y_mat[:, idx_empty])),
            "full_mean_ms": float(np.mean(Y_mat[:, idx_full])),
            "paired_diff_ms": mean_diff,
            "paired_sd_ms": sd_diff,
            "student_ci_lo_ms": ci_lo,
            "student_ci_hi_ms": ci_hi,
            "recomputed_sign_flip_p": p_sf,
            "archived_sign_flip_p": float(ap["sign_flip_p"]),
        }

        # 2) Block-level Walsh-Hadamard transform: beta_blocks = (1/16) * Y_mat @ X_16
        beta_blocks = (Y_mat @ X_16) / 16.0  # (30, 16)
        beta_means = np.mean(beta_blocks, axis=0)

        # 3) Scikit-Learn LinearRegression parity check on the full 480-row dataset
        X_full = np.vstack([X_16 for _ in range(30)])
        y_full = Y_mat.reshape(-1)
        lr = LinearRegression(fit_intercept=False)
        lr.fit(X_full, y_full)
        sk_beta = lr.coef_
        sk_err = float(np.max(np.abs(sk_beta - beta_means)))
        max_sklearn_parity_err = max(max_sklearn_parity_err, sk_err)

        # Verify Proposition 2: m(a^1) - m(a^0) == 2 * sum_{|S| odd} beta_S
        odd_idx = [idx for idx, s in enumerate(subsets) if len(s) % 2 == 1]
        prop2_rhs = 2.0 * float(np.sum(beta_means[odd_idx]))
        max_prop2_parity_err = max(max_prop2_parity_err, abs(mean_diff - prop2_rhs))

        walsh_out[fault] = {}
        for idx, subset in enumerate(subsets):
            term = subset_name(subset)
            order = len(subset)
            mult = effect_multiplier(order)
            eff_blocks = mult * beta_blocks[:, idx]
            b_mean = float(beta_means[idx])
            e_mean = float(np.mean(eff_blocks))
            e_sd = float(np.std(eff_blocks, ddof=1))
            e_se = e_sd / math.sqrt(30.0)
            e_lo = e_mean - t_crit * e_se
            e_hi = e_mean + t_crit * e_se

            aw = arch_walsh[(fault, term)]
            max_walsh_beta_err = max(max_walsh_beta_err, abs(b_mean - float(aw["beta_ms"])))
            max_ci_err = max(
                max_ci_err,
                abs(e_lo - float(aw["ci_lo_ms"])),
                abs(e_hi - float(aw["ci_hi_ms"])),
            )
            walsh_out[fault][term] = {
                "order": order,
                "beta_ms": b_mean,
                "effect_ms": e_mean,
                "sd_ms": e_sd,
                "ci_lo_ms": e_lo,
                "ci_hi_ms": e_hi,
            }

    if max_paired_diff_err > 1e-6:
        raise AssertionError(f"{label}: paired contrast mismatch {max_paired_diff_err}")
    if max_ci_err > 1e-4:
        raise AssertionError(f"{label}: Student CI mismatch {max_ci_err}")
    if max_walsh_beta_err > 1e-6:
        raise AssertionError(f"{label}: Walsh beta mismatch {max_walsh_beta_err}")
    if max_sklearn_parity_err > 1e-9:
        raise AssertionError(f"{label}: sklearn LinearRegression parity error {max_sklearn_parity_err}")
    if max_prop2_parity_err > 1e-9:
        raise AssertionError(f"{label}: Proposition 2 odd-parity identity error {max_prop2_parity_err}")

    return {
        "label": label,
        "total_rows": len(rows),
        "clean_recovery_true": clean_true,
        "volume_persisted_true": vol_true,
        "iam_unauth_blocked": f"{iam_by_flag[1]['unauth_blocked_count']}/{iam_by_flag[1]['probes']}",
        "iam_gate_latency_ms": float(iam_by_flag[1]["mean_gate_latency_ms"]),
        "max_paired_diff_err_ms": max_paired_diff_err,
        "max_walsh_beta_err_ms": max_walsh_beta_err,
        "max_sklearn_parity_err_ms": max_sklearn_parity_err,
        "max_prop2_parity_err_ms": max_prop2_parity_err,
        "paired_contrasts": paired_out,
        "walsh_effects": walsh_out,
    }


def analyze_analytic_benchmark(path: Path) -> Dict:
    rows = load_csv_strict(path, ("fault", "backup", "iam", "health", "runbook", "mean_rto_seconds"))
    subsets = build_walsh_subsets()
    arm_order = list(itertools.product((0, 1), repeat=4))
    X_16 = build_walsh_design_matrix(np.array(arm_order, dtype=np.float64), subsets)
    out: Dict[str, Dict[str, float]] = {}
    for fault in FAULTS:
        arm_map = {
            (int(r["backup"]), int(r["iam"]), int(r["health"]), int(r["runbook"])): float(r["mean_rto_seconds"]) * 1000.0
            for r in rows
            if r["fault"] == fault
        }
        if len(arm_map) != 16:
            raise AssertionError(f"Analytic benchmark/{fault}: expected 16 arms, got {len(arm_map)}")
        y = np.array([arm_map[a] for a in arm_order], dtype=np.float64)
        lr = LinearRegression(fit_intercept=False).fit(X_16, y)
        out[fault] = {
            subset_name(s): float(effect_multiplier(len(s)) * lr.coef_[i])
            for i, s in enumerate(subsets)
        }
    return out


def plot_paired_contrasts(docker_res: Dict, http_res: Dict, out_path: Path) -> None:
    fig, ax = plt.subplots(figsize=(8.2, 4.4), dpi=180)
    y_pos = np.arange(len(FAULTS))[::-1]
    offsets = [0.16, -0.16]
    configs = [
        (docker_res, "Docker Compose + tc netem (N=1,920)", "#1b6ca8", "o"),
        (http_res, "Localhost Multi-Process HTTP (N=1,920)", "#d95f02", "s"),
    ]
    ax.axvline(0.0, color="#444444", linestyle="--", linewidth=1.0, zorder=1)
    for (res, lbl, color, marker), dy in zip(configs, offsets):
        means = [res["paired_contrasts"][f]["paired_diff_ms"] for f in FAULTS]
        lo_err = [res["paired_contrasts"][f]["paired_diff_ms"] - res["paired_contrasts"][f]["student_ci_lo_ms"] for f in FAULTS]
        hi_err = [res["paired_contrasts"][f]["student_ci_hi_ms"] - res["paired_contrasts"][f]["paired_diff_ms"] for f in FAULTS]
        ax.errorbar(
            means,
            y_pos + dy,
            xerr=[lo_err, hi_err],
            fmt=marker,
            color=color,
            ecolor=color,
            elinewidth=1.8,
            capsize=4,
            markersize=6.5,
            label=lbl,
            zorder=3,
        )
        for yp, m in zip(y_pos + dy, means):
            ha = "right" if m < -20 else "left"
            dx = -10 if m < -20 else 8
            ax.annotate(
                f"{m:+.1f} ms",
                (m, yp),
                xytext=(dx, 4 if dy > 0 else -11),
                textcoords="offset points",
                fontsize=8.2,
                color=color,
                ha=ha,
                fontweight="bold",
            )
    ax.set_yticks(y_pos)
    ax.set_yticklabels([FAULT_LABELS[f] for f in FAULTS], fontsize=9.2)
    ax.set_xlabel("Paired Full-vs-Empty RTO Contrast (ms, 95% Student CI, B = 30 blocks)", fontsize=9.8)
    ax.set_title("Matched 2^4 Factorial Paired Contrasts: Non-Circular Microservice Substrates", fontsize=10.8, pad=10)
    ax.set_xlim(-310, 65)
    ax.grid(axis="x", alpha=0.28, linestyle=":")
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.legend(loc="lower left", frameon=True, framealpha=0.95, fontsize=8.8)
    fig.tight_layout()
    fig.savefig(out_path, dpi=200)
    plt.close(fig)


def plot_walsh_attribution(docker_res: Dict, http_res: Dict, analytic_res: Dict, out_path: Path) -> None:
    terms = ["backup", "iam", "health", "runbook", "iam x runbook", "health x runbook"]
    term_labels = ["B\n(Backup)", "I\n(IAM)", "H\n(Health)", "R\n(Runbook)", "I x R", "H x R"]
    faults_show = ("payment_outage", "inventory_outage", "dependency_latency")
    titles = (
        "Payment Outage (SIGKILL + Corrupt)",
        "Inventory Outage (SIGKILL + Corrupt)",
        "Dependency Latency (tc netem / Join)",
    )
    fig, axes = plt.subplots(1, 3, figsize=(11.8, 4.1), dpi=180, sharey=True)
    x = np.arange(len(terms))
    w = 0.26

    for ax, fault, title in zip(axes, faults_show, titles):
        d_vals = [docker_res["walsh_effects"][fault][t]["effect_ms"] for t in terms]
        h_vals = [http_res["walsh_effects"][fault][t]["effect_ms"] for t in terms]
        a_vals = [analytic_res[fault][t] for t in terms]

        ax.axhline(0.0, color="#333333", linewidth=0.9)
        ax.bar(x - w, d_vals, width=w, color="#1b6ca8", label="Docker + tc netem")
        ax.bar(x, h_vals, width=w, color="#d95f02", label="Localhost HTTP")
        ax.bar(x + w, a_vals, width=w, color="#7570b3", alpha=0.85, label="Analytic 40/120 ms ref")
        ax.set_xticks(x)
        ax.set_xticklabels(term_labels, fontsize=8.0)
        ax.set_title(title, fontsize=9.6, pad=7)
        ax.grid(axis="y", alpha=0.28, linestyle=":")
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)

    axes[0].set_ylabel("Walsh-Hadamard Effect (ms)", fontsize=9.8)
    axes[2].legend(loc="lower right", fontsize=8.0, frameon=True, framealpha=0.95)
    fig.suptitle(
        "Orthogonal Walsh-Hadamard Attribution (Verified via sklearn.linear_model.LinearRegression)",
        fontsize=11.0,
        y=0.99,
    )
    fig.tight_layout(rect=[0, 0, 1, 0.94])
    fig.savefig(out_path, dpi=200)
    plt.close(fig)


def main() -> None:
    t0 = time.perf_counter()
    docker_res = analyze_substrate(
        RES_DIR / "docker_compose_results.csv",
        RES_DIR / "docker_compose_paired_contrasts.csv",
        RES_DIR / "docker_compose_walsh_effects.csv",
        RES_DIR / "docker_compose_iam_boundary.csv",
        label="Docker_Compose_tc_netem",
        check_volume=True,
    )
    http_res = analyze_substrate(
        RES_DIR / "dynamic_http_factorial_raw.csv",
        RES_DIR / "dynamic_paired_contrasts.csv",
        RES_DIR / "dynamic_walsh_effects.csv",
        RES_DIR / "iam_auth_boundary.csv",
        label="Localhost_HTTP",
        check_volume=False,
    )
    analytic_res = analyze_analytic_benchmark(ANALYTIC_DIR / "docker_arm_means.csv")

    # Key scientific assertions matching manuscript abstract
    assert docker_res["clean_recovery_true"] == 1920
    assert docker_res["volume_persisted_true"] == 1920
    assert abs(docker_res["paired_contrasts"]["payment_outage"]["paired_diff_ms"] - (-158.42)) < 0.05
    assert abs(docker_res["paired_contrasts"]["inventory_outage"]["paired_diff_ms"] - (-180.87)) < 0.05
    assert abs(docker_res["paired_contrasts"]["dependency_latency"]["paired_diff_ms"] - (-185.29)) < 0.05
    assert abs(docker_res["paired_contrasts"]["benign_probe"]["paired_diff_ms"] - 0.14) < 0.05
    assert abs(docker_res["walsh_effects"]["payment_outage"]["iam x runbook"]["effect_ms"] - (-21.03)) < 0.05
    assert abs(docker_res["walsh_effects"]["dependency_latency"]["backup"]["effect_ms"] - (-0.17)) < 0.05
    assert analytic_res["inventory_outage"]["health x runbook"] > 75.0  # Boolean saturation artifact

    fig1 = OUT_DIR / "factorial_paired_contrasts.png"
    fig2 = OUT_DIR / "walsh_hadamard_attribution.png"
    plot_paired_contrasts(docker_res, http_res, fig1)
    plot_walsh_attribution(docker_res, http_res, analytic_res, fig2)

    elapsed = time.perf_counter() - t0
    summary = {
        "paper": "19_Matched_Factorial_Evaluation",
        "status": "PASS",
        "runtime_seconds": round(elapsed, 3),
        "docker_compose": docker_res,
        "localhost_http": http_res,
        "analytic_hr_saturation_ms": {
            f: round(analytic_res[f]["health x runbook"], 3) for f in FAULTS
        },
        "generated_files": [str(fig1.name), str(fig2.name), "cpu_repro_summary.json"],
    }
    (OUT_DIR / "cpu_repro_summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")

    print("=" * 72)
    print("PAPER #19 CPU REPRODUCIBILITY & SKLEARN WALSH PARITY CHECK: PASS")
    print("=" * 72)
    print(f"Docker Compose : {docker_res['clean_recovery_true']}/1920 clean, {docker_res['volume_persisted_true']}/1920 volume persisted, IAM HTTP 403={docker_res['iam_unauth_blocked']}")
    print(f"  Payment={docker_res['paired_contrasts']['payment_outage']['paired_diff_ms']:.2f} ms | Inventory={docker_res['paired_contrasts']['inventory_outage']['paired_diff_ms']:.2f} ms | Netem={docker_res['paired_contrasts']['dependency_latency']['paired_diff_ms']:.2f} ms | Benign={docker_res['paired_contrasts']['benign_probe']['paired_diff_ms']:+.2f} ms")
    print(f"  Docker Walsh I x R (payment) = {docker_res['walsh_effects']['payment_outage']['iam x runbook']['effect_ms']:.2f} ms | Backup (netem) = {docker_res['walsh_effects']['dependency_latency']['backup']['effect_ms']:.2f} ms")
    print(f"Localhost HTTP : Payment={http_res['paired_contrasts']['payment_outage']['paired_diff_ms']:.2f} ms | Inventory={http_res['paired_contrasts']['inventory_outage']['paired_diff_ms']:.2f} ms | Join={http_res['paired_contrasts']['dependency_latency']['paired_diff_ms']:.2f} ms | Benign={http_res['paired_contrasts']['benign_probe']['paired_diff_ms']:+.2f} ms")
    print(f"Analytic 40/120 H x R saturation: payment={analytic_res['payment_outage']['health x runbook']:+.2f} ms, inventory={analytic_res['inventory_outage']['health x runbook']:+.2f} ms, latency={analytic_res['dependency_latency']['health x runbook']:+.2f} ms")
    print(f"Max sklearn LinearRegression parity error: {max(docker_res['max_sklearn_parity_err_ms'], http_res['max_sklearn_parity_err_ms']):.3e} ms")
    print(f"Max Proposition 2 odd-order parity error : {max(docker_res['max_prop2_parity_err_ms'], http_res['max_prop2_parity_err_ms']):.3e} ms")
    print(f"Outputs saved to {OUT_DIR} in {elapsed:.2f}s")


if __name__ == "__main__":
    main()
